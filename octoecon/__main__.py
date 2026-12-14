"""Command-line interface for the Ecowitt monitor."""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone

from . import __version__
from .config import cache_dir, settings

UNIT = "octoecon.service"


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="octoecon", description="Monitor a local Ecowitt GW3000.")
    cli.add_argument("--version", action="version", version=f"OctoECon {__version__}")
    commands = cli.add_subparsers(dest="command", required=True)

    for name, help_text in (("configure", "save per-user settings"),
                            ("run", "monitor in the foreground using optional overrides")):
        cmd = commands.add_parser(name, help=help_text, argument_default=argparse.SUPPRESS)
        cmd.add_argument("--host", help="gateway LAN IP address or hostname")
        cmd.add_argument("--port", type=int, help="HTTP port (default 80)")
        cmd.add_argument("--interval", type=int, metavar="SECONDS", help="poll interval (default 10)")
        cmd.add_argument("--timeout", type=int, metavar="SECONDS", help="HTTP timeout (default 5)")
        cmd.add_argument("--stale-after", type=int, metavar="SECONDS",
                         help="age at which readings expire (default three intervals)")
        cmd.add_argument("--raw", action=argparse.BooleanOptionalAction,
                         help="write raw.json for diagnostics (default off)")
        if name == "run":
            cmd.add_argument("--once", action="store_true", help="poll once and exit")

    for name, help_text in (("start", "start the user service"), ("stop", "stop the user service"),
                            ("restart", "restart the user service"),
                            ("status", "show service state and cached weather freshness"),
                            ("enable", "enable monitoring on login"),
                            ("disable", "disable monitoring on login"),
                            ("logs", "read the user service journal")):
        cmd = commands.add_parser(name, help=help_text)
        if name in ("enable", "disable"):
            cmd.add_argument("--now", action="store_true", help="also start or stop immediately")
        elif name == "logs":
            cmd.add_argument("-f", "--follow", action="store_true", help="follow new entries")
    return cli


def status() -> int:
    """Check the snapshot even when no systemd user session is available."""
    try:
        service = subprocess.run(["systemctl", "--user", "is-active", UNIT],
                                 capture_output=True, text=True, check=False)
        state = service.stdout.strip()
    except FileNotFoundError:
        state = ""
    print(f"User service: {state or 'unavailable'}")
    path = cache_dir() / "status.json"
    try:
        connection = json.loads(path.read_text(encoding="utf-8"))["connection"]
        last = connection["last_success_utc"]
        stale = connection["stale"] or last is None
        if last:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds()
            stale = stale or age < 0 or age >= connection["stale_after_seconds"]
        connected = connection["connected"] is True
        host, port = connection["host"], connection["port"]
    except FileNotFoundError:
        print(f"No snapshot yet. Run 'octoecon run --once' to create {path}.")
        return 1
    except (KeyError, TypeError, ValueError, RecursionError):
        print(f"Cannot read weather data from {path}.", file=sys.stderr)
        return 1
    print(f"Gateway: {host} (port {port})")
    print(f"Last poll: {'connected' if connected else 'disconnected'}")
    print(f"Last success: {last or 'never'} ({'stale' if stale else 'fresh'})")
    if connection.get("last_error"):
        print(f"Last error: {connection['last_error']}")
    return 0 if connected and not stale else 1


def main(argv=None) -> int:
    args = vars(parser().parse_args(argv))
    command = args.pop("command")
    try:
        if command == "configure":
            config = settings(args, save=True)
            print(f"Saved {config.path}. Restart an active service with 'octoecon restart'.")
            return 0
        if command == "run":
            from .monitor import run

            once = args.pop("once", False)
            return run(settings(args), once=once)
        if command == "status":
            return status()
        if command == "logs":
            options = ["--follow"] if args["follow"] else []
            return subprocess.call(["journalctl", "--user", "--unit", UNIT, *options])
        options = ["--now"] if args.get("now") else []
        return subprocess.call(["systemctl", "--user", command, *options, UNIT])
    except ValueError as exc:
        print(f"octoecon: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"octoecon: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

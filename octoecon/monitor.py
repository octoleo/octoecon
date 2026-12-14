"""Foreground polling loop for both the CLI and systemd."""

from datetime import datetime, timezone
import json
import signal
import sys
from threading import Event
import time

from .config import Config
from .gateway import PollError, poll
from .snapshot import Snapshot
from .storage import atomic_write, writer_lock


def _check(state):
    config = state.config
    state.attempt = datetime.now(timezone.utc)
    previous = state.error
    try:
        payload = poll(config)
        state.accept(payload, datetime.now(timezone.utc))
    except PollError as exc:
        state.fail(exc)
        if state.error != previous:
            print(f"OctoECon: {state.error}", file=sys.stderr, flush=True)
    else:
        if previous:
            print("Gateway connection restored.", flush=True)
        if config.raw:
            atomic_write(config.cache_dir / "raw.json", json.dumps(payload, indent=2) + "\n")
    state.publish()


def run(config: Config, *, once: bool) -> int:
    """Poll immediately, then on a monotonic clock without piling up missed polls."""
    stop = Event()
    state = Snapshot(config)
    with writer_lock(config.cache_dir):
        # Don't leave a diagnostic snapshot from another gateway or a previous run.
        (config.cache_dir / "raw.json").unlink(missing_ok=True)
        print(f"Monitoring {config.host} on port {config.port}. "
              f"Writing status.json and conky.txt in {config.cache_dir}.", flush=True)
        if once:
            _check(state)
            return 0 if state.connected else 1

        handlers = {sig: signal.signal(sig, lambda *_: stop.set())
                    for sig in (signal.SIGTERM, signal.SIGINT)}
        try:
            while not stop.is_set():
                due = time.monotonic() + config.interval
                _check(state)
                delay = due - time.monotonic()
                stop.wait(delay if delay > 0 else config.interval)
        finally:
            for sig, previous in handlers.items():
                signal.signal(sig, previous)
            state.connected = False
            state.publish()
    return 0

"""Per-user gateway settings shared by the foreground and systemd runs."""

import json
import os
import re
from dataclasses import dataclass, fields
from ipaddress import ip_address
from pathlib import Path

from .storage import atomic_write


def _xdg(variable: str, default: str) -> Path:
    base = Path(os.environ.get(variable, ""))
    if not base.is_absolute():
        base = Path.home() / default
    return base / "octoecon"


def config_path() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "config.json"


def cache_dir() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache")


def local_address(address) -> bool:
    return not (address.is_global or address.is_multicast or address.is_unspecified)


def _valid_host(host: str) -> bool:
    if not isinstance(host, str) or not host or "%" in host:
        return False
    try:
        address = ip_address(host)
    except ValueError:
        # Reject malformed dotted addresses as well as URLs and host:port pairs.
        name = host.removesuffix(".")
        return (
            len(name) <= 253
            and not re.fullmatch(r"[0-9.]+", name)
            and all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                    for label in name.split("."))
        )
    return local_address(address)


@dataclass(frozen=True)
class Config:
    host: str
    port: int = 80
    interval: int = 10
    timeout: int = 5
    stale_after: int | None = None
    raw: bool = False

    @property
    def path(self) -> Path:
        return config_path()

    @property
    def cache_dir(self) -> Path:
        return cache_dir()

    def __post_init__(self):
        if not _valid_host(self.host):
            raise ValueError("use a LAN IP address or hostname without a scheme, port or path")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("port must be an integer from 1 to 65535")
        for name in ("interval", "timeout", "stale_after"):
            value = getattr(self, name)
            if name == "stale_after" and value is None:
                object.__setattr__(self, name, self.interval * 3)
            elif type(value) is not int or value <= 0 or value > 2**31 - 1:
                raise ValueError(f"{name} must be a positive 32-bit integer in seconds")
        if not isinstance(self.raw, bool):
            raise ValueError("raw must be true or false")


def settings(overrides: dict, *, save: bool = False) -> Config:
    """Merge explicit options only, so the default stale limit tracks the interval."""
    path = config_path()
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        values = {}
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"invalid JSON in {path}") from exc

    if not isinstance(values, dict) or values.keys() - {f.name for f in fields(Config)}:
        raise ValueError(f"expected a JSON object with known gateway settings in {path}")
    values.update(overrides)
    if "host" not in values:
        if not save:
            raise ValueError("run 'octoecon configure --host HOST' first")
        try:
            values["host"] = input("GW3000 LAN IP address or hostname: ").strip()
        except EOFError:
            raise ValueError("supply the gateway with --host HOST") from None

    config = Config(**values)
    if save:
        atomic_write(path, json.dumps(values, indent=2) + "\n")
    return config

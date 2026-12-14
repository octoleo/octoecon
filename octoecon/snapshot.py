"""One weather observation, shared by the JSON and plain-text outputs."""

from datetime import datetime, timezone
import json

from .config import Config
from .gateway import PollError
from .sensors import discover, has_reading
from .storage import atomic_write
from .weather import decode


def _utc(when):
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def conky(snapshot: dict) -> str:
    """Only emit stable keys and normalized values. No markup or gateway-supplied labels."""
    status = snapshot["connection"]
    lines = [
        f"updated_utc={snapshot['timestamp_utc']}",
        f"connected={int(status['connected'])}",
        f"stale={int(status['stale'])}",
        f"last_success_utc={_text(status['last_success_utc'])}",
        f"consecutive_failures={status['consecutive_failures']}",
    ]
    current = status["connected"] and not status["stale"]
    for group, fields in snapshot["dashboard"].items():
        for name, value in fields.items():
            key = name if name == "uv_index" else f"{group}_{name}"
            lines.append(f"{key}={_text(value) if current else ''}")
    return "\n".join(lines) + "\n"


class Snapshot:
    """Keep the last complete observation separate from the most recent attempt."""

    def __init__(self, config: Config):
        self.config = config
        self.dashboard = decode({})
        self.sensors = {}
        self.model = None
        self.attempt = None
        self.success = None
        self.failures = 0
        self.error = None
        self.connected = False

    def accept(self, payload: dict, now: datetime):
        dashboard = decode(payload)
        sensors = discover(payload)
        has_weather = any(v is not None for fields in dashboard.values() for v in fields.values())
        if not has_weather and not has_reading(sensors):
            raise PollError("no usable readings in gateway response")
        self.dashboard = dashboard
        self.sensors = sensors
        model = payload.get("model")
        self.model = model if isinstance(model, str) and model.strip() else None
        self.success = now
        self.connected = True
        self.failures = 0
        self.error = None

    def fail(self, error: PollError):
        self.connected = False
        self.failures += 1
        self.error = str(error)

    def data(self, now: datetime) -> dict:
        age = (now - self.success).total_seconds() if self.success else None
        stale = age is None or age < 0 or age >= self.config.stale_after
        return {
            "schema_version": 1,
            "timestamp_utc": _utc(now),
            "connection": {
                "host": self.config.host,
                "port": self.config.port,
                "model": self.model,
                "connected": self.connected,
                "last_attempt_utc": _utc(self.attempt) if self.attempt else None,
                "last_success_utc": _utc(self.success) if self.success else None,
                "consecutive_failures": self.failures,
                "last_error": self.error,
                "stale_after_seconds": self.config.stale_after,
                "stale": stale,
            },
            "observed_utc": _utc(self.success) if self.success else None,
            "available": {
                group: any(v is not None for v in fields.values())
                for group, fields in self.dashboard.items()
            },
            "dashboard": self.dashboard,
            "sensors": self.sensors,
        }

    def publish(self):
        current = self.data(datetime.now(timezone.utc))
        cache = self.config.cache_dir
        atomic_write(cache / "conky.txt", conky(current))
        atomic_write(cache / "status.json", json.dumps(current, indent=2, allow_nan=False) + "\n")

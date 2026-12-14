"""The monitor's only network operation is a direct local live-data GET."""

from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
import json
import math
import signal
import socket

from .config import Config, local_address

MAX_BODY = 256 * 1024


class PollError(Exception):
    """A failed poll. Only static messages and HTTP status codes go into the cache."""


def _connect(config):
    # Connect to the checked address directly, without a second hostname lookup.
    addresses = socket.getaddrinfo(config.host, config.port, type=socket.SOCK_STREAM)
    error = None
    for _, _, _, _, address in sorted(addresses, key=lambda row: row[0] != socket.AF_INET):
        if not local_address(ip_address(address[0])):
            continue
        conn = HTTPConnection(address[0], config.port, timeout=config.timeout)
        try:
            conn.connect()
        except OSError as exc:
            conn.close()
            error = exc
        else:
            return conn
    if error is not None:
        raise error
    raise PollError("gateway did not resolve to a local address")


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def _timeout(signum, frame):
    raise PollError("gateway timed out")


def poll(config: Config) -> dict:
    """Read a bounded JSON object without a proxy, redirect or login."""
    # A socket timeout alone restarts whenever a few bytes arrive. Bound the
    # entire exchange so a trickling response cannot stall the next poll.
    previous = signal.signal(signal.SIGALRM, _timeout)
    try:
        signal.alarm(config.timeout)
        conn = _connect(config)
        try:
            conn.request("GET", "/get_livedata_info", headers={"Accept": "application/json"})
            with conn.getresponse() as response:
                if response.status != 200:
                    raise PollError(f"gateway returned HTTP {response.status}")
                expected = response.length
                body = response.read(MAX_BODY + 1)
                if len(body) > MAX_BODY:
                    raise PollError("gateway response too large")
                if expected is not None and len(body) != expected:
                    raise PollError("incomplete gateway response")
        finally:
            conn.close()
    except TimeoutError as exc:
        raise PollError("gateway timed out") from exc
    except socket.gaierror as exc:
        raise PollError("cannot resolve gateway hostname") from exc
    except (OSError, HTTPException, ValueError, OverflowError) as exc:
        raise PollError(f"gateway connection failed ({type(exc).__name__})") from exc
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)

    try:
        data = json.loads(body, parse_float=_number, parse_constant=_number)
    except (ValueError, RecursionError) as exc:
        raise PollError("invalid gateway JSON") from exc
    if not isinstance(data, dict):
        raise PollError("expected a live-data object")
    return data

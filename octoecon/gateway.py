"""The monitor's only network operation is a direct local live-data GET."""

from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
import json
import math
import socket

from .config import Config

MAX_BODY = 256 * 1024


class PollError(Exception):
    """A failed poll. Only static messages and HTTP status codes go into the cache."""


def _resolve(host, port):
    # Connect to the checked address directly, without a second hostname lookup.
    for _, _, _, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ip_address(address[0])
        if not (ip.is_global or ip.is_multicast or ip.is_unspecified):
            return address[0]
    raise PollError("gateway did not resolve to a local address")


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def poll(config: Config) -> dict:
    """Read a bounded JSON object without a proxy, redirect or login."""
    try:
        address = _resolve(config.host, config.port)
        conn = HTTPConnection(address, config.port, timeout=config.timeout)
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

    try:
        data = json.loads(body, parse_float=_number, parse_constant=_number)
    except (ValueError, RecursionError) as exc:
        raise PollError("invalid gateway JSON") from exc
    if not isinstance(data, dict):
        raise PollError("expected a live-data object")
    return data

"""Decode the metric weather fields from Ecowitt's local live-data API."""

import math
import re

# Some firmware sends units next to the number, some in a separate field.
_TEMPERATURE = {"c": 1, "f": 5 / 9}
_HUMIDITY = {"": 1, "%": 1}
_PRESSURE = {"hpa": 1, "mbar": 1, "inhg": 33.86388667, "mmhg": 1.33322387, "kpa": 10}
_WIND = {"km/h": 1, "kmh": 1, "kph": 1, "m/s": 3.6, "mph": 1.609344,
         "kn": 1.852, "kt": 1.852, "kts": 1.852, "knots": 1.852, "ft/s": 1.09728}
_BEARING = {"": 1, "deg": 1, "degrees": 1}
_COMPASS = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()
_RAIN = {"mm": 1, "in": 25.4}
_RATE = {"mm/h": 1, "mm/hr": 1, "in/h": 25.4, "in/hr": 25.4}
_IRRADIANCE = {"w/m2": 1}
_LIGHT = {"lx": 1, "lux": 1, "klux": 1000, "klx": 1000, "kfc": 10763.91}
_UVI = {"": 1, "uvi": 1}


def _unit(text):
    return (str(text).casefold().replace(" ", "").replace("°", "")
            .replace("²", "2").replace("^2", "2"))


def _read(row, factors, *, maximum=None):
    """Return None for missing, contradictory or unsupported measurements."""
    raw = row.get("val")
    if type(raw) not in (str, int, float) or len(str(raw)) > 64:
        return None
    match = re.fullmatch(r"([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))\s*(.*)", str(raw).strip())
    if not match:
        return None
    inline, separate = _unit(match[2]), _unit(row.get("unit") or "")
    unit = inline or separate
    if unit not in factors or (inline and separate and factors.get(separate) != factors[unit]):
        return None
    n = float(match[1])
    if factors is _TEMPERATURE:
        if unit == "f":
            n -= 32
    elif n < 0:
        return None
    n *= factors[unit]
    if not math.isfinite(n) or (maximum is not None and n > maximum):
        return None
    return round(n, 4)


def _index(rows):
    """Ecowitt decimal 3, 4 and 5 have different meanings to 0x03, 0x04 and 0x05."""
    result = {}
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = str(row.get("id", "")).lower()
            if key.isascii() and key.isdecimal() and len(key) <= 3 and key not in ("3", "4", "5"):
                key = f"0x{int(key):02x}"
            # Ambiguous duplicate readings must not silently replace each other.
            result[key] = {} if key in result else row
    return result


def _rain(rows):
    by_id = _index(rows)
    return {
        name: _read(by_id.get(key, {}), _RATE if key == "0x0e" else _RAIN)
        for key, name in (
            ("0x0d", "event_mm"), ("0x0e", "rate_mm_h"), ("0x10", "daily_mm"),
            ("0x11", "weekly_mm"), ("0x12", "monthly_mm"), ("0x13", "yearly_mm"),
            ("0x14", "total_mm"), ("0x7c", "last_24h_mm"),
        )
    }


def decode(payload: dict) -> dict:
    """Build a fresh fixed set of fields on each poll. Never carry over a lost sensor."""
    common = _index(payload.get("common_list"))
    indoor = payload.get("wh25")
    room = indoor[0] if isinstance(indoor, list) and indoor and isinstance(indoor[0], dict) else {}

    def read(key, factors, *, alternate=None, maximum=None):
        row = common.get(key, {})
        if key not in common and alternate in room:
            row = {"val": room[alternate]}
            if alternate == "intemp":
                row["unit"] = room.get("unit")
        return _read(row, factors, maximum=maximum)

    bearing = read("0x0a", _BEARING, maximum=360)
    compass = None if bearing is None else _COMPASS[int((bearing + 11.25) / 22.5) % 16]
    # Prefer the WS90's complete series. Never sum or splice two rain gauges.
    rain = _rain(payload.get("piezoRain"))
    if any(value is not None for value in rain.values()):
        rain["source"] = "piezoRain"
    else:
        rain = _rain(payload.get("rain"))
        rain["source"] = "rain" if any(value is not None for value in rain.values()) else None

    return {
        "outdoor": {
            "temperature_c": read("0x02", _TEMPERATURE),
            "humidity_percent": read("0x07", _HUMIDITY, maximum=100),
            "dew_point_c": read("0x03", _TEMPERATURE),
            "feels_like_c": read("3", _TEMPERATURE),
            "apparent_temperature_c": read("4", _TEMPERATURE),
            "wind_chill_c": read("0x04", _TEMPERATURE),
            "heat_index_c": read("0x05", _TEMPERATURE),
            "vpd_kpa": read("5", {"kpa": 1}),
        },
        "indoor": {
            "temperature_c": read("0x01", _TEMPERATURE, alternate="intemp"),
            "humidity_percent": read("0x06", _HUMIDITY, alternate="inhumi", maximum=100),
        },
        "solar": {
            "radiation_w_m2": read("0x15", _IRRADIANCE),
            "illuminance_lux": read("0x15", _LIGHT),
            "uv_index": read("0x17", _UVI),
        },
        "wind": {
            "speed_kmh": read("0x0b", _WIND),
            "gust_kmh": read("0x0c", _WIND),
            "direction_degrees": bearing,
            "direction": compass,
            "daily_max_kmh": read("0x19", _WIND),
            "direction_10min_degrees": read("0x6d", _BEARING, maximum=360),
        },
        "rain": rain,
        "pressure": {
            "absolute_hpa": read("0x08", _PRESSURE, alternate="abs"),
            "relative_hpa": read("0x09", _PRESSURE, alternate="rel"),
        },
    }

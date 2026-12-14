"""Optional sensor records from Ecowitt's get_livedata_info response."""

from math import isfinite


# The gateway's battery scale varies by sensor model. Keep its original codes.
_HEALTH = {
    "battery", "signal", "rssi", "voltage",
    "ws85_ver", "ws85cap_volt", "ws90_ver", "ws90cap_volt",
}
_PARTICLES = {
    f"PM{size}{suffix}"
    for size in ("1", "4", "10", "25")
    for suffix in ("", "_24H", "_RealAQI", "_24HAQI")
}
_FIELDS = {
    "wh25": {"intemp", "inhumi", "abs", "rel", "CO2", "CO2_24H"},
    "lightning": {"distance", "date", "timestamp", "count"},
    "console": {"console_batt_volt", "console_ext_volt"},
    "co2": {"temp", "humidity", "CO2", "CO2_24H"} | _PARTICLES,
    "ch_pm25": _PARTICLES,
    "ch_aisle": {"temp", "humidity"},
    "ch_temp": {"temp"},
    "ch_leak": {"status"},
    "ch_leaf": {"humidity"},
    "ch_soil": {"humidity"},
    "ch_ec": {"ec", "temp", "humidity"},
    "ch_lds": {"air", "depth", "total_heat", "total_height"},
    "wqt01": {"ec", "temp", "toc", "turb", "cod", "tds", "CO2", "co2", "stat", "stat1", "stat2"},
}
_CORE = {"common_list", "rain", "piezoRain"}
_MISSING = {"", "--", "---", "----", "--.-", "---.-", "--.--", "None"}


def _value(key, value):
    if isinstance(value, str):
        if key != "name" and value.strip() in _MISSING:
            return None
        return value
    if type(value) is int or (isinstance(value, float) and isfinite(value)):
        return value
    return None


def discover(payload: dict) -> dict[str, list[dict]]:
    """Return reported sensor channels in wire order, using native units.

    Only publish measurement and sensor metadata fields. For dashboard groups
    retain just the health information and the ID of the owning measurement.
    """
    groups = {}
    for group, rows in payload.items():
        if not isinstance(rows, list):
            continue
        if group in _CORE:
            fields = _HEALTH | {"id"}
        elif group in _FIELDS:
            fields = _HEALTH | _FIELDS[group] | {"channel", "name", "unit"}
        else:
            continue

        for row in rows:
            if not isinstance(row, dict):
                continue
            record = {key: _value(key, value) for key, value in row.items() if key in fields}
            if group in _CORE:
                if record.get("id") is None or not _HEALTH.intersection(record):
                    continue
            elif group.startswith("ch_") and record.get("channel") is None:
                continue
            elif not (_HEALTH | _FIELDS[group]).intersection(record):
                continue
            groups.setdefault(group, []).append(record)
    return groups


def has_reading(groups: dict) -> bool:
    """A channel number, timestamp or battery code alone is not an observation."""
    for group, rows in groups.items():
        # Indoor weather is already checked in the normalized fields.
        fields = {"CO2", "CO2_24H"} if group == "wh25" else _FIELDS.get(group, set())
        measurements = fields - {"date", "timestamp"}
        for row in rows:
            if any(row.get(key) is not None for key in measurements):
                return True
    return False

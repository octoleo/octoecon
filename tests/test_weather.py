"""Metric and imperial examples in the GW3000 local HTTP wire format."""

from datetime import datetime, timedelta, timezone
import unittest

from octoecon.config import Config
from octoecon.gateway import PollError
from octoecon.snapshot import Snapshot, conky
from octoecon.weather import decode


class WeatherTests(unittest.TestCase):
    def test_ws90_observation_and_file_keys(self):
        now = datetime.now(timezone.utc)
        state = Snapshot(Config("gw3000.local"))
        state.attempt = now
        state.accept({
            "common_list": [
                {"id": "0x02", "val": "31.4", "unit": "C"},
                {"id": "0x07", "val": "34%"},
                {"id": "3", "val": "30.2", "unit": "C"},
                {"id": "0x03", "val": "13.5", "unit": "C"},
                {"id": "4", "val": "31.1°C"},
                {"id": "0x0B", "val": "14.2 km/h"},
                {"id": "0x0C", "val": "23.1 km/h"},
                {"id": "0x0A", "val": "225"},
                {"id": "0x15", "val": "942.5 W/m²"},
                {"id": "0x17", "val": "11"},
            ],
            "wh25": [{"intemp": "24.6", "unit": "C", "inhumi": "42%",
                      "abs": "821.4 hPa", "rel": "1014.2 hPa"}],
            "piezoRain": [{"id": "0x10", "val": "0.0 mm"},
                          {"id": "0x11", "val": "32.0 mm"},
                          {"id": "0x13", "val": "261 mm", "battery": "3", "ws90_ver": "147"}],
            "rain": [{"id": "0x10", "val": "31 mm"}, {"id": "0x12", "val": "31 mm"}],
        }, now)
        snapshot = state.data(now)
        self.assertEqual(snapshot["schema_version"], 1)
        self.assertTrue(all(snapshot["available"].values()))
        self.assertEqual(snapshot["sensors"]["piezoRain"][0]["battery"], "3")
        fields = dict(line.split("=", 1) for line in conky(snapshot).splitlines())
        expected = {
            "connected": "1", "outdoor_temperature_c": "31.4", "outdoor_humidity_percent": "34",
            "outdoor_feels_like_c": "30.2", "outdoor_apparent_temperature_c": "31.1",
            "outdoor_dew_point_c": "13.5", "indoor_temperature_c": "24.6",
            "indoor_humidity_percent": "42", "solar_radiation_w_m2": "942.5", "uv_index": "11",
            "wind_speed_kmh": "14.2", "wind_gust_kmh": "23.1", "wind_direction": "SW",
            "rain_daily_mm": "0", "rain_weekly_mm": "32", "rain_monthly_mm": "",
            "pressure_relative_hpa": "1014.2",
        }
        for key, value in expected.items():
            self.assertEqual(fields[key], value, key)
        state.fail(PollError("offline"))
        failed = state.data(now + timedelta(seconds=10))
        self.assertFalse(failed["connection"]["stale"])
        self.assertEqual(failed["observed_utc"], snapshot["observed_utc"])
        self.assertIn("solar_radiation_w_m2=\n", conky(failed))
        self.assertTrue(state.data(now + timedelta(seconds=30))["connection"]["stale"])
        # A subsequent partial success must not keep the missing instruments.
        state.accept({"common_list": [{"id": "0x17", "val": "0"}]}, now + timedelta(minutes=1))
        self.assertIsNone(state.dashboard["solar"]["radiation_w_m2"])
        self.assertIsNone(state.dashboard["wind"]["direction"])
        self.assertFalse(state.sensors)

    def test_normalize_american_units_and_bearings(self):
        values = decode({
            "common_list": [
                {"id": "0x02", "val": "14", "unit": "F"},
                {"id": "0x0a", "val": "360°"},
                {"id": "0x0b", "val": "5 mph"},
                {"id": "0x0c", "val": "10 m/s"},
                {"id": "0x19", "val": "25 knots"},
            ],
            "rain": [{"id": "0x10", "val": "0.5 in"}, {"id": "0x0E", "val": "0.2 in/Hr"}],
            "wh25": [{"intemp": "68.0", "unit": "F", "rel": "29.92 inHg"}],
        })
        self.assertEqual(values["outdoor"]["temperature_c"], -10)
        self.assertEqual(values["indoor"]["temperature_c"], 20)
        self.assertAlmostEqual(values["pressure"]["relative_hpa"], 1013.21, places=2)
        self.assertAlmostEqual(values["wind"]["speed_kmh"], 8.0467)
        self.assertEqual(values["wind"]["gust_kmh"], 36)
        self.assertEqual(values["wind"]["daily_max_kmh"], 46.3)
        self.assertEqual(values["wind"]["direction"], "N")
        self.assertEqual(values["rain"]["daily_mm"], 12.7)
        self.assertEqual(values["rain"]["rate_mm_h"], 5.08)

    def test_light_is_distinct_from_radiation_and_uv_index(self):
        for row in ({"val": "123"}, {"val": "NaN"}, {"val": "16 W/m2", "unit": "lux"},
                    {"val": "80 Klux"}, {"val": "-1 w/m2"}, {"val": None}):
            with self.subTest(row=row):
                solar = decode({"common_list": [{"id": "0x15", **row}]})["solar"]
                self.assertIsNone(solar["radiation_w_m2"])
                self.assertIsNone(solar["uv_index"])
                if row["val"] == "80 Klux":
                    self.assertEqual(solar["illuminance_lux"], 80000)
        row = {"id": 21, "val": 0, "unit": "W/m^2"}
        self.assertEqual(decode({"common_list": [row]})["solar"]["radiation_w_m2"], 0)
        self.assertIsNone(decode({"common_list": [row, row]})["solar"]["radiation_w_m2"])

    def test_only_usable_observations_refresh_the_snapshot(self):
        state = Snapshot(Config("gw3000.local"))
        now = datetime.now(timezone.utc)
        for data in [
            {"ch_temp": [{"channel": "1", "temp": "--", "battery": "4"}]},
            {"common_list": [{"id": "0x07", "val": "101%", "battery": "5"}]},
            {"common_list": [{"id": "0x0A", "val": "721"}]},
            {"wh25": [{"intemp": "--", "unit": "C"}]},
            {"ch_pm25": [{"channel": "1", "battery": "0"}]},
        ]:
            with self.subTest(data=data), self.assertRaises(PollError):
                state.accept(data, now)
        for data in [
            {"wh25": [{"CO2": "459"}]},
            {"ch_leak": [{"channel": 1, "status": "Normal"}]},
            {"ch_soil": [{"channel": 7, "humidity": 0}]},
        ]:
            state.accept(data, now)
            self.assertTrue(state.connected)

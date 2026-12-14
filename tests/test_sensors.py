"""Optional sensors and radio health in gateway snapshots."""

import unittest

from octoecon.sensors import discover


class SensorTests(unittest.TestCase):
    def test_present_channels_keep_native_units_and_order(self):
        payload = {
            "ch_soil": [
                {"channel": "9", "name": "Herbs", "humidity": "0%", "battery": "0"},
                {"channel": "2", "name": "", "humidity": "69%", "voltage": "1.47"},
            ],
            "ch_temp": [{"channel": "3", "temp": "-1.0", "unit": "C"}],
            "ch_leaf": [{"channel": "6", "humidity": "0%"}],
            "ch_lds": [{"channel": "1", "air": "4 mm", "depth": "50 mm", "unit": "mm"}],
            "ch_ec": [{"channel": 7, "temp": "81", "unit": "F", "ec": "800 μS/cm"}],
            "ch_leak": [{"channel": "2", "status": "Normal", "signal": 0}],
            "lightning": [{"count": "0", "distance": "12 km", "date": "2025-03-14T14:00:10"}],
            "co2": [{"PM25": "5.4", "PM1_24HAQI": "14", "CO2": "400"}],
            "ch_pm25": [{"channel": "1", "PM25_RealAQI": "31", "PM25_24H": "7.2"}],
            "wh25": [{"intemp": "23.1", "unit": "C", "rel": "923 hPa", "CO2_24H": "689"}],
        }
        self.assertEqual(discover(payload), payload)
        self.assertEqual(discover({"ch_soil": []}), {})

    def test_radio_health_stays_attached_to_its_measurement(self):
        health = {
            "common_list": [{"id": "0x0A", "battery": "0", "signal": "3"}],
            "rain": [{"id": "0x13", "battery": 0, "rssi": -88}],
            "piezoRain": [{
                "id": "0x13", "battery": "3", "voltage": "2.70",
                "ws90cap_volt": "2.4", "ws90_ver": "147",
            }],
        }
        payload = {
            key: [{"id": "0x10", "val": "5 mm"}, dict(rows[0], val="123")]
            for key, rows in health.items()
        }
        self.assertEqual(discover(payload), health)

    def test_unrelated_gateway_data_and_malformed_rows_are_omitted(self):
        payload = {
            "debug": [{"heap": "1234"}],
            "ch_unknown": [{"password": "private"}],
            "common_list": [{"battery": "1"}],
            "co2": "error",
            "ch_soil": [False, None, {}, {"humidity": "4%"}],
            "ch_aisle": [{
                "channel": "1", "humidity": "None", "temp": "--.-",
                "voltage": {"raw": 2}, "battery": 0, "PASSKEY": "hidden",
            }],
        }
        self.assertEqual(discover(payload), {
            "ch_aisle": [{
                "channel": "1", "humidity": None, "temp": None, "voltage": None, "battery": 0,
            }],
        })

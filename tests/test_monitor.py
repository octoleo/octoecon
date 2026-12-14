"""Run the real foreground command against a loopback weather gateway."""

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest


class Gateway(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.paths.append(self.path)
        code, body = self.server.reply
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class MonitorTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(tmp / "config"),
                        XDG_CACHE_HOME=str(tmp / "cache"))
        self.cache = tmp / "cache" / "octoecon"
        self.gateway = self.enterContext(HTTPServer(("127.0.0.1", 0), Gateway))
        self.gateway.paths = []
        self.gateway.reply = 200, b'{"common_list":[{"id":"0x15","val":"0.00 W/m2"}]}'
        thread = threading.Thread(target=self.gateway.serve_forever, args=(0.05,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.gateway.shutdown)
        self.command = [sys.executable, "-m", "octoecon", "run", "--host", "127.0.0.1",
                        "--port", str(self.gateway.server_port), "--interval", "1",
                        "--timeout", "1", "--stale-after", "2"]

    def snapshot(self):
        return json.loads((self.cache / "status.json").read_text())

    def conky(self):
        lines = (self.cache / "conky.txt").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines)

    def once(self, *options, expected=0):
        result = subprocess.run([*self.command, "--once", *options], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        return self.snapshot()

    def test_zero_reading_and_opt_in_diagnostics(self):
        data = self.once()
        self.assertTrue(data["connection"]["connected"])
        self.assertEqual(data["dashboard"]["solar"]["radiation_w_m2"], 0)
        self.assertEqual(self.conky()["connected"], "1")
        self.assertEqual(self.conky()["solar_radiation_w_m2"], "0")
        raw = self.cache / "raw.json"
        self.assertFalse(raw.exists())
        self.once("--raw")
        self.assertEqual(json.loads(raw.read_text()), json.loads(self.gateway.reply[1]))
        self.once("--no-raw", "--host", "localhost")
        self.assertFalse(raw.exists())
        self.assertEqual(self.gateway.paths, ["/get_livedata_info"] * 3)

    def test_bad_gateway_replies_never_create_a_measurement(self):
        for reply in ((200, b"<html>login</html>"), (200, b"{}"), (503, b"offline"),
                      (200, b'{"common_list":[],"val":NaN}'), (302, b"moved")):
            with self.subTest(reply=reply):
                self.gateway.reply = reply
                data = self.once(expected=1)
                state = data["connection"]
                self.assertFalse(state["connected"])
                self.assertTrue(state["stale"])
                self.assertTrue(state["last_error"])
                self.assertIsNone(state["last_success_utc"])
                self.assertIsNone(data["dashboard"]["solar"]["radiation_w_m2"])
                self.assertEqual(self.conky()["connected"], "0")
                self.assertEqual(self.conky()["solar_radiation_w_m2"], "")

    def test_foreground_outage_expiry_recovery_and_stop(self):
        # Hold each gateway response until the monitor publishes the expected state.
        def wait_for(predicate):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    self.fail(f"Monitor exited early: {process.stderr.read()}")
                if (self.cache / "status.json").exists():
                    data = self.snapshot()
                    if predicate(data["connection"]):
                        return data
                time.sleep(0.05)
            self.fail(f"Monitor did not change state: {self.snapshot()['connection']}")

        with subprocess.Popen(self.command, env=self.env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True) as process:
            try:
                wait_for(lambda state: state["connected"])
                # A second foreground run must not take over the service's files.
                self.assertTrue(self.once(expected=1)["connection"]["connected"])
                self.gateway.reply = 503, b"offline"
                failed = wait_for(lambda state: state["consecutive_failures"] > 0)
                self.assertFalse(failed["connection"]["connected"])
                self.assertEqual(failed["dashboard"]["solar"]["radiation_w_m2"], 0)
                stale = wait_for(lambda state: state["stale"])
                self.assertEqual(stale["connection"]["last_success_utc"],
                                 failed["connection"]["last_success_utc"])

                self.gateway.reply = 200, b'{"common_list":[{"id":"0x15","val":"51.5 W/m2"}]}'
                recovered = wait_for(lambda state: state["connected"])
                self.assertFalse(recovered["connection"]["stale"])
                self.assertEqual(recovered["connection"]["consecutive_failures"], 0)
                self.assertIsNone(recovered["connection"]["last_error"])
                self.assertEqual(recovered["dashboard"]["solar"]["radiation_w_m2"], 51.5)
                process.terminate()
                self.assertEqual(process.wait(timeout=5), 0, process.stderr.read())
            finally:
                if process.poll() is None:
                    process.kill()
        self.assertFalse(self.snapshot()["connection"]["connected"])
        self.assertEqual(self.conky()["connected"], "0")
        self.assertEqual(set(self.gateway.paths), {"/get_livedata_info"})

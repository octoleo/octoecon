"""Exercise the real argument parser and XDG files without a running user service."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from octoecon.__main__ import main
from octoecon.config import Config, cache_dir, config_path, settings


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.config = self.home / "settings" / "octoecon" / "config.json"
        self.status = self.home / "cache" / "octoecon" / "status.json"
        env = patch.dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.config.parents[1]),
                         XDG_CACHE_HOME=str(self.status.parents[1]))
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args, code=0):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            result = main(list(args))
        self.assertEqual(result, code, stream.getvalue())
        return stream.getvalue()

    def test_first_use_and_later_updates(self):
        self.assertIn("configure", self.cli("run", "--once", code=2))
        with patch("builtins.input", return_value="gw3000.local"):
            self.cli("configure")
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(settings({}).stale_after, 30)
        self.cli("configure", "--interval", "6", "--port", "8080", "--raw")
        saved = settings({})
        self.assertEqual(saved, Config("gw3000.local", interval=6, port=8080, raw=True))
        self.assertEqual(saved.stale_after, 18)
        with patch("octoecon.monitor.run", return_value=0) as poll:
            self.cli("run", "--once", "--interval", "3", "--timeout", "1", "--no-raw")
            poll.assert_called_once_with(Config("gw3000.local", port=8080, interval=3, timeout=1),
                                         once=True)
        self.assertEqual(settings({}), saved)

    def test_relative_or_empty_xdg_variables_use_home(self):
        with patch.dict(os.environ, XDG_CONFIG_HOME="relative", XDG_CACHE_HOME=""):
            self.assertEqual(config_path(), self.home / ".config/octoecon/config.json")
            self.assertEqual(cache_dir(), self.home / ".cache/octoecon")

    def test_invalid_input_preserves_previous_settings(self):
        self.cli("configure", "--host", "192.168.1.3", "--stale-after", "75")
        initial = self.config.read_bytes()
        for key, value in (("--host", "https://gw.local/"), ("--host", "gw.local:80"),
                           ("--host", "999.1.2.3"), ("--host", "8.8.8.8"), ("--port", "65536"),
                           ("--interval", "0"), ("--timeout", "-1"), ("--stale-after", "0")):
            with self.subTest(key=key, value=value):
                self.cli("configure", key, value, code=2)
                self.assertEqual(self.config.read_bytes(), initial)
        self.assertEqual(settings({"interval": 20}).stale_after, 75)

    def test_bad_json_and_invalid_saved_types_are_not_overwritten(self):
        self.config.parent.mkdir(parents=True)
        for value in ("{", "[]", '{"timeout":true}', '{"raw":1}', '{"unknown":"invalid"}'):
            with self.subTest(value=value):
                self.config.write_text(value)
                self.cli("configure", "--host", "gw.local", code=2)
                self.assertEqual(self.config.read_text(), value)

    @patch("subprocess.run", side_effect=FileNotFoundError)
    def test_status_rechecks_age_without_systemd(self, _systemctl):
        self.assertIn("No snapshot", self.cli("status", code=1))
        self.status.parent.mkdir(parents=True)
        now = datetime.now(timezone.utc)
        snapshot = dict(host="gw.local", port=80, connected=True, stale=False,
                        last_success_utc=now.isoformat(), stale_after_seconds=30)
        self.status.write_text(json.dumps({"connection": snapshot}))
        self.assertIn("fresh", self.cli("status"))
        snapshot["last_success_utc"] = (now - timedelta(seconds=60)).isoformat()
        self.status.write_text(json.dumps({"connection": snapshot}))
        self.assertIn("stale", self.cli("status", code=1))
        snapshot.update(connected=False, last_success_utc=None, last_error="gateway timeout")
        self.status.write_text(json.dumps({"connection": snapshot}))
        self.assertIn("gateway timeout", self.cli("status", code=1))

    @patch("subprocess.call", return_value=0)
    def test_user_service_commands(self, invoke):
        for command in ("enable", "disable", "start", "restart", "stop"):
            args = ["--now"] if command in ("enable", "disable") else []
            self.cli(command, *args)
            invoke.assert_called_with(["systemctl", "--user", command, *args, "octoecon.service"])
        invoke.return_value = 1
        self.cli("logs", "--follow", code=1)
        invoke.assert_called_with(["journalctl", "--user", "--unit", "octoecon.service", "--follow"])

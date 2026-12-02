import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from alarm_clock.cli import main

NOW = datetime(2026, 12, 2, 12, 0)  # Wednesday


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = str(Path(self.tmp.name) / "alarms.json")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--file", self.file, "--no-color", *argv], now=lambda: NOW)
        return code, out.getvalue(), err.getvalue()

    def alarms(self):
        code, out, _ = self.run_cli("list", "--json")
        self.assertEqual(code, 0)
        return json.loads(out)

    def test_add_and_list(self):
        code, out, _ = self.run_cli("add", "7:30", "-l", "Wake up", "-r", "weekdays")
        self.assertEqual(code, 0)
        self.assertIn("Alarm #1 set: 07:30", out)
        self.assertIn("rings in 19h 30m", out)

        code, out, _ = self.run_cli("list")
        self.assertIn("Wake up", out)
        self.assertIn("Weekdays", out)
        self.assertIn("tomorrow 07:30", out)

    def test_add_one_shot_today_or_tomorrow(self):
        self.run_cli("add", "1pm")
        self.run_cli("add", "9am")
        a, b = self.alarms()
        self.assertEqual(a["date"], "2026-12-02")
        self.assertEqual(b["date"], "2026-12-03")

    def test_add_relative(self):
        code, out, _ = self.run_cli("add", "+25m", "-l", "Pizza")
        self.assertEqual(code, 0)
        self.assertEqual(self.alarms()[0]["next_ring"], "2026-12-02T12:25:00")

    def test_add_with_date_and_challenge(self):
        self.run_cli("add", "9pm", "--date", "2026-12-24", "-c")
        a = self.alarms()[0]
        self.assertEqual(a["next_ring"], "2026-12-24T21:00:00")
        self.assertTrue(a["challenge"])

    def test_errors_are_friendly(self):
        for argv, fragment in [
            (["add", "25:00"], "not a valid time"),
            (["add", "+10m", "-r", "daily"], "can't repeat"),
            (["add", "7:00", "--date", "2020-01-01"], "in the past"),
            (["add", "7:00", "-r", "funday"], "unknown day"),
            (["rm", "99"], "no alarm #99"),
            (["edit", "1"], "nothing to change"),
        ]:
            with self.subTest(argv=argv):
                code, _, err = self.run_cli(*argv)
                self.assertEqual(code, 1)
                self.assertIn(fragment, err)
                self.assertNotIn("Traceback", err)

    def test_duplicate_warning(self):
        self.run_cli("add", "7:00", "-r", "daily")
        _, _, err = self.run_cli("add", "7:00", "-r", "daily")
        self.assertIn("already rings", err)

    def test_on_off_remove(self):
        self.run_cli("add", "7:00", "-r", "daily")
        self.run_cli("add", "8:00", "-r", "daily")
        self.run_cli("off", "1")
        self.assertEqual([a["enabled"] for a in self.alarms()], [False, True])
        self.assertIsNone(self.alarms()[0]["next_ring"])
        self.run_cli("on", "1")
        self.assertTrue(self.alarms()[0]["enabled"])
        code, out, _ = self.run_cli("rm", "1", "2")
        self.assertEqual(code, 0)
        self.assertEqual(self.alarms(), [])

    def test_remove_all_needs_confirmation_when_not_interactive(self):
        self.run_cli("add", "7:00")
        code, _, err = self.run_cli("rm", "--all")
        self.assertEqual(code, 1)
        self.assertEqual(len(self.alarms()), 1)
        code, _, _ = self.run_cli("rm", "--all", "--yes")
        self.assertEqual(code, 0)
        self.assertEqual(self.alarms(), [])

    def test_edit(self):
        self.run_cli("add", "7:00", "-r", "daily", "-l", "Old")
        code, out, _ = self.run_cli("edit", "1", "--time", "6:15", "--label", "New",
                                    "--repeat", "weekends", "--snooze", "10", "--challenge")
        self.assertEqual(code, 0)
        a = self.alarms()[0]
        self.assertEqual((a["time"], a["label"], a["days"], a["snooze_minutes"], a["challenge"]),
                         ("06:15", "New", [5, 6], 10, True))
        self.assertEqual(a["next_ring"], "2026-12-05T06:15:00")  # Saturday

    def test_next(self):
        code, out, _ = self.run_cli("next")
        self.assertEqual(code, 1)
        self.run_cli("add", "18:00", "-l", "Gym")
        code, out, _ = self.run_cli("next")
        self.assertEqual(code, 0)
        self.assertIn("Gym", out)
        self.assertIn("in 6h", out)

    def test_overview_without_command(self):
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("Get started", out)

    def test_run_requires_terminal(self):
        code, _, err = self.run_cli("run")
        self.assertEqual(code, 1)
        self.assertIn("interactive terminal", err)


if __name__ == "__main__":
    unittest.main()

import unittest
from datetime import datetime, time, timedelta

from alarm_clock.timeparse import (
    ParseError,
    describe_days,
    format_hms,
    humanize_delta,
    parse_clock_time,
    parse_duration,
    parse_repeat,
    parse_when,
)


class ClockTimeTests(unittest.TestCase):
    def test_formats(self):
        cases = {
            "7:30": time(7, 30),
            "07:30": time(7, 30),
            "0730": time(7, 30),
            "19:45": time(19, 45),
            "7pm": time(19, 0),
            "7:30 PM": time(19, 30),
            "12am": time(0, 0),
            "12pm": time(12, 0),
            "6:05a": time(6, 5),
            "23:59:30": time(23, 59, 30),
            "noon": time(12, 0),
            "midnight": time(0, 0),
            "7": time(7, 0),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_clock_time(text), expected)

    def test_invalid(self):
        for text in ["24:00", "7:60", "13pm", "0am", "abc", "", "7:3"]:
            with self.subTest(text=text), self.assertRaises(ParseError):
                parse_clock_time(text)


class DurationTests(unittest.TestCase):
    def test_formats(self):
        cases = {
            "25": timedelta(minutes=25),
            "90s": timedelta(seconds=90),
            "10m": timedelta(minutes=10),
            "1h30m": timedelta(hours=1, minutes=30),
            "1h 30m": timedelta(hours=1, minutes=30),
            "2 hours": timedelta(hours=2),
            "1.5h": timedelta(minutes=90),
            "2:30": timedelta(minutes=2, seconds=30),
            "1:00:05": timedelta(hours=1, seconds=5),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_duration(text), expected)

    def test_invalid(self):
        for text in ["", "0", "abc", "10x", "m10", "8d", "10m junk"]:
            with self.subTest(text=text), self.assertRaises(ParseError):
                parse_duration(text)


class WhenTests(unittest.TestCase):
    NOW = datetime(2026, 12, 2, 13, 0, 0, 123456)

    def test_relative(self):
        self.assertEqual(parse_when("+10m", self.NOW), datetime(2026, 12, 2, 13, 10, 0))
        self.assertEqual(parse_when("in 1h", self.NOW), datetime(2026, 12, 2, 14, 0, 0))

    def test_absolute(self):
        self.assertEqual(parse_when("7:30", self.NOW), time(7, 30))


class RepeatTests(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(parse_repeat("once"), [])
        self.assertEqual(parse_repeat("daily"), list(range(7)))
        self.assertEqual(parse_repeat("weekdays"), [0, 1, 2, 3, 4])
        self.assertEqual(parse_repeat("weekends"), [5, 6])
        self.assertEqual(parse_repeat("mon,wed,fri"), [0, 2, 4])
        self.assertEqual(parse_repeat("Friday, monday"), [0, 4])
        self.assertEqual(parse_repeat("mon-thu"), [0, 1, 2, 3])
        self.assertEqual(parse_repeat("fri-mon"), [0, 4, 5, 6])  # wraps the weekend
        self.assertEqual(parse_repeat("tues"), [1])

    def test_invalid(self):
        for text in ["funday", "mo", "mon,xyz"]:
            with self.subTest(text=text), self.assertRaises(ParseError):
                parse_repeat(text)

    def test_describe(self):
        self.assertEqual(describe_days([0, 1, 2, 3, 4]), "Weekdays")
        self.assertEqual(describe_days([5, 6]), "Weekends")
        self.assertEqual(describe_days(list(range(7))), "Every day")
        self.assertEqual(describe_days([0, 2]), "Mon, Wed")
        self.assertEqual(describe_days([]), "Once")


class FormattingTests(unittest.TestCase):
    def test_humanize(self):
        self.assertEqual(humanize_delta(timedelta(seconds=42)), "42s")
        self.assertEqual(humanize_delta(timedelta(minutes=5, seconds=3)), "5m 3s")
        self.assertEqual(humanize_delta(timedelta(minutes=25, seconds=3)), "25m")
        self.assertEqual(humanize_delta(timedelta(hours=8, minutes=12)), "8h 12m")
        self.assertEqual(humanize_delta(timedelta(days=2, hours=3)), "2d 3h")

    def test_hms(self):
        self.assertEqual(format_hms(timedelta(seconds=125)), "02:05")
        self.assertEqual(format_hms(timedelta(hours=1, seconds=5)), "1:00:05")
        self.assertEqual(format_hms(timedelta(seconds=0.2)), "00:01")  # rounds up
        self.assertEqual(format_hms(timedelta(0)), "00:00")


if __name__ == "__main__":
    unittest.main()

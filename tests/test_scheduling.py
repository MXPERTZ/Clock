import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from alarm_clock.models import Alarm, next_occurrence
from alarm_clock.runner import AlarmEngine
from alarm_clock.store import AlarmStore, StoreError

# 2026-12-02 is a Wednesday.
WED_NOON = datetime(2026, 12, 2, 12, 0)


class NextTriggerTests(unittest.TestCase):
    def test_one_shot(self):
        a = Alarm(id=1, time="13:00", date="2026-12-02")
        self.assertEqual(a.next_trigger(WED_NOON), datetime(2026, 12, 2, 13, 0))
        self.assertIsNone(a.next_trigger(datetime(2026, 12, 2, 13, 0)))  # strictly after
        self.assertTrue(a.is_expired(datetime(2026, 12, 2, 14, 0)))

    def test_daily_rolls_to_tomorrow(self):
        a = Alarm(id=1, time="07:30", days=list(range(7)))
        self.assertEqual(a.next_trigger(WED_NOON), datetime(2026, 12, 3, 7, 30))

    def test_weekdays_skip_weekend(self):
        a = Alarm(id=1, time="07:30", days=[0, 1, 2, 3, 4])
        fri_evening = datetime(2026, 12, 4, 20, 0)
        self.assertEqual(a.next_trigger(fri_evening), datetime(2026, 12, 7, 7, 30))  # Monday

    def test_single_weekday_a_week_ahead(self):
        a = Alarm(id=1, time="09:00", days=[2])  # Wednesdays
        self.assertEqual(a.next_trigger(WED_NOON), datetime(2026, 12, 9, 9, 0))

    def test_disabled_never_rings(self):
        a = Alarm(id=1, time="13:00", days=list(range(7)), enabled=False)
        self.assertIsNone(a.next_trigger(WED_NOON))

    def test_snooze_takes_priority(self):
        a = Alarm(id=1, time="07:00", days=list(range(7)))
        until = a.snooze(WED_NOON, minutes=10)
        self.assertEqual(until, datetime(2026, 12, 2, 12, 10))
        self.assertEqual(a.next_trigger(WED_NOON), until)

    def test_dismiss_one_shot_disables(self):
        a = Alarm(id=1, time="13:00", date="2026-12-02")
        a.dismiss()
        self.assertFalse(a.enabled)
        b = Alarm(id=2, time="13:00", days=[0])
        b.dismiss()
        self.assertTrue(b.enabled)

    def test_reenable_rearms_old_one_shot(self):
        a = Alarm(id=1, time="08:00", date="2026-11-01", enabled=False)
        a.set_enabled(True, WED_NOON)
        self.assertEqual(a.next_trigger(WED_NOON), datetime(2026, 12, 3, 8, 0))

    def test_next_occurrence(self):
        self.assertEqual(next_occurrence(datetime(2000, 1, 1, 13, 0).time(), WED_NOON),
                         datetime(2026, 12, 2, 13, 0))
        self.assertEqual(next_occurrence(datetime(2000, 1, 1, 11, 0).time(), WED_NOON),
                         datetime(2026, 12, 3, 11, 0))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "sub" / "alarms.json"
        self.store = AlarmStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_roundtrip_and_ids(self):
        self.assertEqual(self.store.load(), [])
        self.store.update(lambda al, nid: al.append(Alarm(id=nid(), time="07:00", label="A")))
        self.store.update(lambda al, nid: al.append(Alarm(id=nid(), time="08:00", label="B")))
        self.store.update(lambda al, nid: al.pop(0))  # delete #1
        self.store.update(lambda al, nid: al.append(Alarm(id=nid(), time="09:00", label="C")))
        alarms = self.store.load()
        self.assertEqual([(a.id, a.label) for a in alarms], [(2, "B"), (3, "C")])  # ids never reused

    def test_corrupt_file(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(StoreError):
            self.store.load()

    def test_unknown_fields_ignored(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(
            '{"alarms": [{"id": 4, "time": "06:00", "future_field": 1}]}', encoding="utf-8")
        self.assertEqual(self.store.load()[0].id, 4)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AlarmStore(Path(self.tmp.name) / "alarms.json")

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, **kw):
        return self.store.update(lambda al, nid: al.append(Alarm(id=nid(), **kw)) or al[-1])

    def test_fires_once_at_the_right_moment(self):
        self.add(time="12:00:05", date="2026-12-02", label="Tea")
        engine = AlarmEngine(self.store, WED_NOON)
        engine.tick(WED_NOON + timedelta(seconds=4))
        self.assertIsNone(engine.pop_due(WED_NOON))
        engine.tick(WED_NOON + timedelta(seconds=5))
        fired = engine.pop_due(WED_NOON + timedelta(seconds=5))
        self.assertEqual(fired.label, "Tea")
        engine.tick(WED_NOON + timedelta(seconds=6))
        self.assertIsNone(engine.pop_due(WED_NOON))           # not twice
        self.assertIsNotNone(self.store.load()[0].last_fired)

    def test_rings_late_after_sleep(self):
        self.add(time="12:01", date="2026-12-02")
        engine = AlarmEngine(self.store, WED_NOON)
        engine.tick(WED_NOON + timedelta(hours=2))             # laptop slept
        self.assertIsNotNone(engine.pop_due(WED_NOON + timedelta(hours=2)))

    def test_does_not_fire_alarms_from_before_start(self):
        self.add(time="11:59", date="2026-12-02")
        engine = AlarmEngine(self.store, WED_NOON)
        engine.tick(WED_NOON + timedelta(seconds=1))
        self.assertIsNone(engine.pop_due(WED_NOON))

    def test_snooze_rings_again(self):
        a = self.add(time="12:00:01", date="2026-12-02")
        engine = AlarmEngine(self.store, WED_NOON)
        t = WED_NOON + timedelta(seconds=1)
        engine.tick(t)
        engine.pop_due(t)
        engine.snooze(a.id, t)                                  # 5 min default
        engine.tick(t + timedelta(minutes=4))
        self.assertIsNone(engine.pop_due(t))
        engine.tick(t + timedelta(minutes=5))
        self.assertIsNotNone(engine.pop_due(t + timedelta(minutes=5)))

    def test_dismiss_finishes_one_shot(self):
        a = self.add(time="12:00:01", date="2026-12-02")
        engine = AlarmEngine(self.store, WED_NOON)
        engine.dismiss(a.id)
        self.assertFalse(self.store.load()[0].enabled)

    def test_upcoming_sorted(self):
        self.add(time="18:00", days=list(range(7)), label="Late")
        self.add(time="13:00", days=list(range(7)), label="Soon")
        self.add(time="14:00", days=list(range(7)), label="Off", enabled=False)
        engine = AlarmEngine(self.store, WED_NOON)
        self.assertEqual([a.label for _, a in engine.upcoming(WED_NOON)], ["Soon", "Late"])


if __name__ == "__main__":
    unittest.main()

"""The Alarm model and its scheduling rules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional

from alarm_clock.timeparse import WEEKDAY_LABELS, describe_days


@dataclass
class Alarm:
    id: int
    time: str                          # "HH:MM" or "HH:MM:SS"
    label: str = "Alarm"
    days: List[int] = field(default_factory=list)   # weekdays (Mon=0); empty = one-shot
    date: Optional[str] = None         # ISO date, only for one-shot alarms
    enabled: bool = True
    snooze_minutes: int = 5
    challenge: bool = False            # require a math answer to dismiss
    snoozed_until: Optional[str] = None
    last_fired: Optional[str] = None
    created_at: str = field(
        default_factory=lambda: datetime.now().replace(microsecond=0).isoformat()
    )

    # ------------------------------------------------------------------ props
    @property
    def time_of_day(self) -> time:
        return time.fromisoformat(self.time)

    @property
    def is_recurring(self) -> bool:
        return bool(self.days)

    @property
    def snoozed_until_dt(self) -> Optional[datetime]:
        return datetime.fromisoformat(self.snoozed_until) if self.snoozed_until else None

    # -------------------------------------------------------------- schedule
    def next_trigger(self, after: datetime) -> Optional[datetime]:
        """The first moment strictly after ``after`` at which this alarm rings.

        A pending snooze always counts (it is cleared when the alarm is disabled).
        """
        candidates: List[datetime] = []

        snooze = self.snoozed_until_dt
        if snooze and snooze > after:
            candidates.append(snooze)

        if self.enabled:
            tod = self.time_of_day
            if self.days:
                start = after.date()
                for offset in range(8):
                    day = start + timedelta(days=offset)
                    if day.weekday() in self.days:
                        moment = datetime.combine(day, tod)
                        if moment > after:
                            candidates.append(moment)
                            break
            elif self.date:
                moment = datetime.combine(date.fromisoformat(self.date), tod)
                if moment > after:
                    candidates.append(moment)

        return min(candidates) if candidates else None

    def is_expired(self, now: datetime) -> bool:
        """A one-shot alarm whose moment passed without being handled."""
        return (
            self.enabled
            and not self.days
            and self.next_trigger(now) is None
        )

    # ----------------------------------------------------------- lifecycle
    def mark_fired(self, now: datetime) -> None:
        self.last_fired = now.replace(microsecond=0).isoformat()
        self.snoozed_until = None

    def snooze(self, now: datetime, minutes: Optional[int] = None) -> datetime:
        until = (now + timedelta(minutes=minutes or self.snooze_minutes)).replace(microsecond=0)
        self.snoozed_until = until.isoformat()
        return until

    def dismiss(self) -> None:
        self.snoozed_until = None
        if not self.days:
            self.enabled = False      # one-shot alarms are done once dismissed

    def set_enabled(self, enabled: bool, now: datetime) -> None:
        self.enabled = enabled
        self.snoozed_until = None
        if enabled and not self.days and self.next_trigger(now) is None:
            # Re-arm an old one-shot alarm for its next occurrence.
            self.date = next_occurrence(self.time_of_day, now).date().isoformat()

    # ------------------------------------------------------------- display
    def describe_repeat(self) -> str:
        if self.days:
            return describe_days(self.days)
        if self.date:
            d = date.fromisoformat(self.date)
            return f"Once, {WEEKDAY_LABELS[d.weekday()]} {d.day} {d.strftime('%b')}"
        return "Once"

    def display_time(self) -> str:
        t = self.time_of_day
        return t.strftime("%H:%M:%S") if t.second else t.strftime("%H:%M")

    # ---------------------------------------------------------- persistence
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Alarm":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


def next_occurrence(tod: time, now: datetime) -> datetime:
    """Today at ``tod`` if that's still ahead, otherwise tomorrow."""
    moment = datetime.combine(now.date(), tod)
    if moment <= now:
        moment += timedelta(days=1)
    return moment

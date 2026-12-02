"""Human-friendly parsing of times, durations and repeat rules.

Everything here is pure (no I/O, no clock reads) so it is easy to test.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from typing import List, Union

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

_UNIT_SECONDS = {"h": 3600, "m": 60, "s": 1}
_DURATION_PART = re.compile(
    r"(\d+(?:\.\d+)?)(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)"
)
_CLOCK_RE = re.compile(
    r"^(?P<h>\d{1,2})(?::?(?P<m>\d{2}))?(?::(?P<s>\d{2}))?\s*(?P<ampm>am|pm|a|p)?$"
)


class ParseError(ValueError):
    """Raised when user input cannot be understood. Message is user-facing."""


def parse_duration(text: str) -> timedelta:
    """Parse durations such as ``25``, ``90s``, ``1h30m``, ``1h 30m``, ``2:30``.

    A bare number means minutes. ``mm:ss`` and ``h:mm:ss`` are also accepted.
    """
    s = text.strip().lower().replace(" ", "")
    if not s:
        raise ParseError("empty duration")

    if re.fullmatch(r"\d+(\.\d+)?", s):
        result = timedelta(minutes=float(s))
    elif re.fullmatch(r"\d+:\d{2}(:\d{2})?", s):
        parts = [int(p) for p in s.split(":")]
        if len(parts) == 2:
            result = timedelta(minutes=parts[0], seconds=parts[1])
        else:
            result = timedelta(hours=parts[0], minutes=parts[1], seconds=parts[2])
    else:
        pos, total = 0, 0.0
        for m in _DURATION_PART.finditer(s):
            if m.start() != pos:
                break
            total += float(m.group(1)) * _UNIT_SECONDS[m.group(2)[0]]
            pos = m.end()
        if pos != len(s) or pos == 0:
            raise ParseError(
                f"can't understand duration '{text}' (try 10m, 90s, 1h30m or 25)"
            )
        result = timedelta(seconds=total)

    if result.total_seconds() <= 0:
        raise ParseError("duration must be greater than zero")
    if result > timedelta(days=7):
        raise ParseError("duration must be at most 7 days")
    return result


def parse_clock_time(text: str) -> time:
    """Parse wall-clock times: ``7:30``, ``07:30``, ``0730``, ``7pm``,
    ``7:30 pm``, ``19:30:15``, ``noon``, ``midnight``."""
    s = text.strip().lower().replace(".", "")
    if s == "noon":
        return time(12, 0)
    if s == "midnight":
        return time(0, 0)

    m = _CLOCK_RE.match(s)
    if not m:
        raise ParseError(
            f"can't understand time '{text}' (try 7:30, 07:30, 7pm or 19:45)"
        )
    hour = int(m.group("h"))
    minute = int(m.group("m") or 0)
    second = int(m.group("s") or 0)
    ampm = m.group("ampm")

    if ampm:
        if not 1 <= hour <= 12:
            raise ParseError(f"'{text}': hour must be 1-12 when using am/pm")
        hour = hour % 12 + (12 if ampm.startswith("p") else 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise ParseError(f"'{text}' is not a valid time of day")
    return time(hour, minute, second)


def parse_when(text: str, now: datetime) -> Union[time, datetime]:
    """Parse an alarm's ``when`` argument.

    Returns a :class:`datetime` for relative input (``+10m``, ``in 1h``)
    and a :class:`time` for a wall-clock time (``7:30``).
    """
    s = text.strip().lower()
    for prefix in ("+", "in "):
        if s.startswith(prefix):
            delta = parse_duration(s[len(prefix):])
            return (now + delta).replace(microsecond=0)
    return parse_clock_time(s)


def parse_repeat(text: str) -> List[int]:
    """Parse a repeat rule into sorted weekday numbers (Mon=0).

    ``once`` -> []; ``daily``; ``weekdays``; ``weekends``;
    ``mon,wed,fri``; ``mon-fri``; full day names also work.
    """
    s = text.strip().lower().replace(" ", "")
    if s in ("", "once", "never", "none"):
        return []
    if s in ("daily", "everyday", "always"):
        return list(range(7))
    if s in ("weekdays", "weekday", "workdays"):
        return [0, 1, 2, 3, 4]
    if s in ("weekends", "weekend"):
        return [5, 6]

    days = set()
    for chunk in s.split(","):
        if "-" in chunk:
            a, b = chunk.split("-", 1)
            start, end = _weekday(a), _weekday(b)
            i = start
            while True:
                days.add(i)
                if i == end:
                    break
                i = (i + 1) % 7
        else:
            days.add(_weekday(chunk))
    return sorted(days)


_FULL_DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday",
                   "saturday", "sunday"]


def _weekday(token: str) -> int:
    """Accept any prefix of a day name of 3+ letters: ``mon``, ``tues``, ``friday``."""
    if len(token) >= 3:
        for i, name in enumerate(_FULL_DAY_NAMES):
            if name.startswith(token):
                return i
    raise ParseError(
        f"unknown day '{token}' (use mon..sun, weekdays, weekends, daily or once)"
    )


def describe_days(days: List[int]) -> str:
    """Human label for a weekday list, the inverse of :func:`parse_repeat`."""
    d = sorted(set(days))
    if not d:
        return "Once"
    if d == list(range(7)):
        return "Every day"
    if d == [0, 1, 2, 3, 4]:
        return "Weekdays"
    if d == [5, 6]:
        return "Weekends"
    return ", ".join(WEEKDAY_LABELS[i] for i in d)


def humanize_delta(delta: timedelta) -> str:
    """``3725s`` -> ``1h 2m``; short durations keep seconds."""
    secs = int(round(delta.total_seconds()))
    if secs < 0:
        return "now"
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h" if hours else f"{days}d"
    if hours:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    if minutes:
        return f"{minutes}m {seconds}s" if minutes < 10 and seconds else f"{minutes}m"
    return f"{seconds}s"


def format_hms(delta: timedelta) -> str:
    """Countdown style: ``1:02:05`` or ``02:05``."""
    secs = max(0, int(delta.total_seconds() + 0.999))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

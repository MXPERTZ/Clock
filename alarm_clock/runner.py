"""The live, full-screen parts of Chime: the alarm clock and the timer."""

from __future__ import annotations

import random
import time as _time
from collections import deque
from datetime import datetime, timedelta
from typing import Callable, Deque, List, Optional, Tuple

from alarm_clock.models import Alarm
from alarm_clock.sound import Ringer
from alarm_clock.store import AlarmStore
from alarm_clock.term import KeyReader, Screen, Style, big_text, big_text_fits, term_size
from alarm_clock.timeparse import format_hms, humanize_delta

Clock = Callable[[], datetime]
FRAME_SECONDS = 0.1


# ======================================================================
#  Engine: decides *when* alarms ring. No I/O besides the store; testable.
# ======================================================================
class AlarmEngine:
    """Watches the store and queues alarms whose trigger time has arrived.

    Each tick looks at the window (last_check, now]. That means an alarm is
    never fired twice, and if the computer slept through an alarm it still
    rings (late) as soon as the machine wakes up instead of being lost.
    """

    def __init__(self, store: AlarmStore, start: datetime):
        self.store = store
        self.last_check = start
        self.queue: Deque[int] = deque()
        self._cache: List[Alarm] = []
        self._cache_mtime = -1.0

    def alarms(self) -> List[Alarm]:
        mtime = self.store.mtime()
        if mtime != self._cache_mtime:      # live-reload edits from other terminals
            self._cache = self.store.load()
            self._cache_mtime = mtime
        return self._cache

    def tick(self, now: datetime) -> None:
        if now < self.last_check:            # system clock moved backwards
            self.last_check = now
            return
        for alarm in self.alarms():
            when = alarm.next_trigger(self.last_check)
            if when is not None and when <= now and alarm.id not in self.queue:
                self.queue.append(alarm.id)
        self.last_check = now

    def pop_due(self, now: datetime) -> Optional[Alarm]:
        """Take the next queued alarm, record that it fired, and return it."""
        while self.queue:
            alarm_id = self.queue.popleft()

            def fire(alarms, _alloc):
                for a in alarms:
                    if a.id == alarm_id:
                        a.mark_fired(now)
                        return a
                return None

            fired = self.store.update(fire)
            if fired is not None:
                return fired
        return None

    def upcoming(self, now: datetime, limit: int = 5) -> List[Tuple[datetime, Alarm]]:
        pairs = [(a.next_trigger(now), a) for a in self.alarms()]
        pairs = [(t, a) for t, a in pairs if t is not None]
        pairs.sort(key=lambda p: p[0])
        return pairs[:limit]

    def snooze(self, alarm_id: int, now: datetime) -> Optional[datetime]:
        def apply(alarms, _alloc):
            for a in alarms:
                if a.id == alarm_id:
                    return a.snooze(now)
            return None

        return self.store.update(apply)

    def dismiss(self, alarm_id: int) -> None:
        def apply(alarms, _alloc):
            for a in alarms:
                if a.id == alarm_id:
                    a.dismiss()

        self.store.update(apply)


def make_challenge(rng: random.Random) -> Tuple[str, int]:
    a, b, c = rng.randint(3, 12), rng.randint(3, 12), rng.randint(2, 29)
    return f"{a} × {b} + {c}", a * b + c


# ======================================================================
#  Clock app: big live clock that rings alarms.
# ======================================================================
class ClockApp:
    def __init__(
        self,
        store: AlarmStore,
        style: Style,
        ringer: Ringer,
        ring_timeout: int = 60,
        clock: Clock = datetime.now,
        twelve_hour: bool = False,
    ):
        self.style = style
        self.ringer = ringer
        self.ring_timeout = ring_timeout
        self.clock = clock
        self.twelve_hour = twelve_hour
        self.engine = AlarmEngine(store, clock())
        self.rng = random.Random()

        self.ringing: Optional[Alarm] = None
        self.ring_started: Optional[datetime] = None
        self.challenge: Optional[Tuple[str, int]] = None
        self.typed = ""
        self.notice: Optional[Tuple[str, datetime]] = None

    # -------------------------------------------------------------- loop
    def run(self) -> None:
        with Screen() as screen, KeyReader() as keys:
            try:
                while True:
                    now = self.clock()
                    self.engine.tick(now)
                    if self.ringing is None:
                        self._start_next_ring(now)
                    elif (now - self.ring_started).total_seconds() >= self.ring_timeout:
                        self._snooze(now, auto=True)

                    key = keys.read()
                    while key is not None:
                        if self._handle_key(key, now) == "quit":
                            return
                        key = keys.read()

                    screen.draw(self._render(now))
                    _time.sleep(FRAME_SECONDS)
            finally:
                self.ringer.stop()

    # ----------------------------------------------------------- actions
    def _start_next_ring(self, now: datetime) -> None:
        alarm = self.engine.pop_due(now)
        if alarm is None:
            return
        self.ringing = alarm
        self.ring_started = now
        self.typed = ""
        self.challenge = make_challenge(self.rng) if alarm.challenge else None
        self.ringer.start()

    def _stop_ring(self) -> None:
        self.ringer.stop()
        self.ringing = None
        self.ring_started = None
        self.challenge = None
        self.typed = ""

    def _snooze(self, now: datetime, auto: bool = False) -> None:
        alarm = self.ringing
        until = self.engine.snooze(alarm.id, now)
        self._stop_ring()
        prefix = "No response - auto-snoozed" if auto else "Snoozed"
        self._flash(f"{prefix} '{alarm.label}' until {self._fmt_time(until)}", now)

    def _dismiss(self, now: datetime) -> None:
        alarm = self.ringing
        self.engine.dismiss(alarm.id)
        self._stop_ring()
        self._flash(f"Dismissed '{alarm.label}'. Have a great day!", now)

    def _handle_key(self, key: str, now: datetime) -> Optional[str]:
        k = key.lower()
        if self.ringing is None:
            if k in ("q", "\x1b", "\x03"):
                return "quit"
            return None

        if k == "s":
            self._snooze(now)
        elif self.challenge is None:
            if k in ("d", "\n", " "):
                self._dismiss(now)
        else:
            if key.isdigit() and len(self.typed) < 4:
                self.typed += key
            elif key in ("\x08", "\x7f"):
                self.typed = self.typed[:-1]
            elif key == "\n" and self.typed:
                if int(self.typed) == self.challenge[1]:
                    self._dismiss(now)
                else:
                    self.challenge = make_challenge(self.rng)
                    self.typed = ""
                    self._flash("Not quite - here's a new one. Wake up! :)", now)
        return None

    def _flash(self, text: str, now: datetime) -> None:
        self.notice = (text, now + timedelta(seconds=6))

    # ------------------------------------------------------------ render
    def _fmt_time(self, dt: datetime, seconds: bool = False) -> str:
        if self.twelve_hour:
            fmt = "%I:%M:%S %p" if seconds else "%I:%M %p"
            return dt.strftime(fmt).lstrip("0")
        return dt.strftime("%H:%M:%S" if seconds else "%H:%M")

    def _big_clock(self, now: datetime) -> List[str]:
        width = term_size().columns - 2
        text = now.strftime("%I:%M:%S" if self.twelve_hour else "%H:%M:%S")
        if self.twelve_hour:
            text = text.lstrip("0").rjust(8)
        if not big_text_fits(text, width):
            text = text[:-3]                   # drop seconds on narrow terminals
        scale = 2 if big_text_fits(text, width) else 1
        return big_text(text, scale)

    def _render(self, now: datetime) -> List[str]:
        s = self.style
        if self.ringing is not None:
            return self._render_ringing(now)

        lines = [s("⏰  C H I M E", "bold", "bright_cyan"), ""]
        lines += [s(row, "bright_cyan") for row in self._big_clock(now)]
        ampm = f"  {now.strftime('%p')}" if self.twelve_hour else ""
        lines += ["", s(now.strftime("%A, %d %B %Y").replace(" 0", " ") + ampm, "white"), ""]

        upcoming = self.engine.upcoming(now, limit=5)
        if upcoming:
            when, alarm = upcoming[0]
            lines.append(s("NEXT ALARM", "dim"))
            lines.append(
                s(self._fmt_time(when, bool(when.second)), "bold", "bright_yellow")
                + "  "
                + s(alarm.label, "bold")
                + s(f"  ·  in {humanize_delta(when - now)}", "yellow")
            )
            if len(upcoming) > 1:
                lines.append("")
                for when, alarm in upcoming[1:]:
                    day = "today" if when.date() == now.date() else (
                        "tomorrow" if when.date() == (now + timedelta(days=1)).date()
                        else when.strftime("%a %d %b"))
                    lines.append(s(f"{self._fmt_time(when):>8}  {alarm.label[:24]:<24} {day:>10}", "gray"))
        else:
            lines.append(s("No alarms set.", "dim"))
            lines.append(s("In another terminal:  chime add 7:30 -l \"Wake up\"", "gray"))

        lines.append("")
        if self.notice and self.notice[1] > now:
            lines.append(s(self.notice[0], "bright_green"))
        else:
            lines.append("")
        lines.append(s("[q] quit   ·   alarms added from other terminals appear live", "dim"))
        return lines

    def _render_ringing(self, now: datetime) -> List[str]:
        s = self.style
        alarm = self.ringing
        flash = int(_time.monotonic() * 2) % 2 == 0
        color = "bright_red" if flash else "bright_yellow"

        lines = [s("🔔  " + alarm.label.upper() + "  🔔", "bold", color), ""]
        lines += [s(row, color) for row in self._big_clock(now)]
        lines.append("")
        elapsed = int((now - self.ring_started).total_seconds())
        remaining = max(0, self.ring_timeout - elapsed)

        if self.challenge:
            question, _ = self.challenge
            answer = (self.typed or "").ljust(3, "_")
            lines.append(s("Solve to dismiss:", "bold"))
            lines.append(s(f"  {question} = ", "bold", "bright_white") + s(answer, "bold", "bright_cyan"))
            lines.append("")
            lines.append(s(f"[0-9] type answer   [Enter] submit   [s] snooze {alarm.snooze_minutes} min", "white"))
        else:
            lines.append(s(f"[d] / [Enter] dismiss      [s] snooze {alarm.snooze_minutes} min", "bold", "white"))
        lines.append("")
        lines.append(s(f"auto-snooze in {remaining}s", "dim"))
        if self.notice and self.notice[1] > now:
            lines.append(s(self.notice[0], "yellow"))
        return lines


# ======================================================================
#  Timer app: countdown with progress bar.
# ======================================================================
class TimerApp:
    def __init__(
        self,
        duration: timedelta,
        label: str,
        style: Style,
        ringer: Ringer,
        ring_timeout: int = 60,
    ):
        self.total = duration
        self.label = label
        self.style = style
        self.ringer = ringer
        self.ring_timeout = ring_timeout

    def run(self) -> str:
        """Returns ``"done"``, ``"cancelled"``."""
        s = self.style
        remaining = self.total.total_seconds()
        paused = False
        last = _time.monotonic()
        done_at: Optional[float] = None

        with Screen() as screen, KeyReader() as keys:
            try:
                while True:
                    tick = _time.monotonic()
                    if not paused and done_at is None:
                        remaining -= tick - last
                    last = tick

                    key = keys.read()
                    while key is not None:
                        k = key.lower()
                        if done_at is not None:
                            return "done"                 # any key silences it
                        if k in ("q", "\x1b", "\x03"):
                            return "cancelled"
                        if k in (" ", "p"):
                            paused = not paused
                        elif k in ("+", "="):
                            remaining += 60
                            self.total += timedelta(seconds=60)
                        elif k == "-":
                            remaining = max(1, remaining - 60)
                        key = keys.read()

                    if remaining <= 0 and done_at is None:
                        done_at = tick
                        self.ringer.start()
                    if done_at is not None and tick - done_at >= self.ring_timeout:
                        return "done"

                    screen.draw(self._render(max(0.0, remaining), paused, done_at is not None))
                    _time.sleep(FRAME_SECONDS)
            finally:
                self.ringer.stop()

    def _render(self, remaining: float, paused: bool, done: bool) -> List[str]:
        s = self.style
        width = term_size().columns - 2
        text = format_hms(timedelta(seconds=remaining))
        scale = 2 if big_text_fits(text, width) else 1

        if done:
            color = "bright_red" if int(_time.monotonic() * 2) % 2 == 0 else "bright_yellow"
            head = s(f"🔔  TIME'S UP: {self.label.upper()}  🔔", "bold", color)
        else:
            color = "bright_yellow" if paused else "bright_green"
            head = s(f"⏳  {self.label}", "bold", "bright_green")

        lines = [head, ""]
        lines += [s(row, color) for row in big_text(text, scale)]
        lines.append("")

        bar_width = max(10, min(50, width - 10))
        total = max(1.0, self.total.total_seconds())
        frac = 1.0 if done else min(1.0, max(0.0, 1 - remaining / total))
        filled = int(round(frac * bar_width))
        lines.append(
            s("█" * filled, color) + s("░" * (bar_width - filled), "gray") + s(f" {int(frac * 100):3d}%", "white")
        )
        lines.append("")
        if done:
            lines.append(s("press any key to stop", "bold", "white"))
        else:
            ends = datetime.now() + timedelta(seconds=remaining)
            status = s("PAUSED", "bold", "bright_yellow") + "   " if paused else ""
            lines.append(status + s(f"ends at {ends.strftime('%H:%M:%S')}", "dim"))
            lines.append("")
            lines.append(s("[space] pause/resume   [+/-] ±1 min   [q] cancel", "dim"))
        return lines

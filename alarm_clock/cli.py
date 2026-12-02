"""Command-line interface for Chime."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable, List, Optional

from alarm_clock import APP_NAME, __version__
from alarm_clock.models import Alarm, next_occurrence
from alarm_clock.store import AlarmStore, StoreError
from alarm_clock.term import Style, color_enabled, pad, setup_console, visible_len
from alarm_clock.timeparse import (
    ParseError,
    describe_days,
    humanize_delta,
    parse_clock_time,
    parse_duration,
    parse_repeat,
    parse_when,
)

EXAMPLES = f"""\
examples:
  {APP_NAME} add 7:30 -l "Wake up" -r weekdays   repeating alarm
  {APP_NAME} add 6:45am -r mon,wed,fri --challenge  solve a sum to dismiss
  {APP_NAME} add +25m -l "Pizza"                  one-off alarm, relative
  {APP_NAME} add 9pm --date 2026-12-24 -l "Wrap gifts"
  {APP_NAME} list                                  see all alarms
  {APP_NAME} edit 2 --time 8:00 --snooze 10
  {APP_NAME} off 2  /  {APP_NAME} on 2             pause / resume an alarm
  {APP_NAME} run                                   live clock that rings alarms
  {APP_NAME} timer 10m -l "Tea"                    countdown timer

Alarms are saved to ~/.chime/alarms.json (override with CHIME_HOME or --file).
"""


class CliError(Exception):
    """User-facing error; printed without a traceback."""


class Ctx:
    def __init__(self, args: argparse.Namespace, now: Callable[[], datetime]):
        self.args = args
        self.now = now
        self.store = AlarmStore(Path(args.file) if args.file else None)
        self.out = Style(color_enabled(sys.stdout) and not args.no_color)
        self.err = Style(color_enabled(sys.stderr) and not args.no_color)

    def ok(self, text: str) -> None:
        print(self.out("✔ ", "bold", "bright_green") + text)

    def warn(self, text: str) -> None:
        print(self.err("! ", "bold", "yellow") + text, file=sys.stderr)


# ===================================================================== helpers
def _time_str(tod: time) -> str:
    return tod.strftime("%H:%M:%S") if tod.second else tod.strftime("%H:%M")


def _parse_date(text: str, now: datetime) -> date:
    s = text.strip().lower()
    if s == "today":
        return now.date()
    if s == "tomorrow":
        return now.date() + timedelta(days=1)
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise CliError(f"can't understand date '{text}' (use YYYY-MM-DD, today or tomorrow)")


def _when_phrase(when: Optional[datetime], now: datetime) -> str:
    if when is None:
        return "-"
    if when.date() == now.date():
        day = "today"
    elif when.date() == (now + timedelta(days=1)).date():
        day = "tomorrow"
    else:
        day = when.strftime("%a %d %b").replace(" 0", " ")
    clock = when.strftime("%H:%M:%S" if when.second else "%H:%M")
    return f"{day} {clock}"


def _find(alarms: List[Alarm], alarm_id: int) -> Alarm:
    for a in alarms:
        if a.id == alarm_id:
            return a
    raise CliError(f"no alarm #{alarm_id} (see `{APP_NAME} list`)")


def _announce(ctx: Ctx, alarm: Alarm, verb: str) -> None:
    now = ctx.now()
    o = ctx.out
    ctx.ok(
        f"Alarm {o('#' + str(alarm.id), 'bold')} {verb}: "
        f"{o(alarm.display_time(), 'bold', 'bright_yellow')}  "
        f"{o(alarm.label, 'bold')}  {o('(' + alarm.describe_repeat() + ')', 'gray')}"
    )
    nxt = alarm.next_trigger(now)
    if nxt:
        print(f"  rings in {o(humanize_delta(nxt - now), 'bright_cyan')}  ·  {_when_phrase(nxt, now)}")
    elif not alarm.enabled:
        print(o("  (currently off)", "gray"))


# ==================================================================== commands
def cmd_add(ctx: Ctx) -> int:
    a, now = ctx.args, ctx.now()
    days = parse_repeat(a.repeat) if a.repeat else []
    when = parse_when(a.when, now)

    if isinstance(when, datetime):          # relative: "+10m", "in 1h"
        if days:
            raise CliError("relative times can't repeat - use a clock time like 7:30")
        if a.date:
            raise CliError("--date can't be combined with a relative time")
        tod, on_date = when.time(), when.date()
    else:
        tod = when
        if a.date:
            if days:
                raise CliError("--date is for one-off alarms; drop --repeat or --date")
            on_date = _parse_date(a.date, now)
            if datetime.combine(on_date, tod) <= now:
                raise CliError("that date and time is already in the past")
        else:
            on_date = None if days else next_occurrence(tod, now).date()

    if not 1 <= a.snooze <= 120:
        raise CliError("--snooze must be between 1 and 120 minutes")

    def add(alarms: List[Alarm], allocate) -> Alarm:
        for existing in alarms:
            if (existing.enabled and existing.time_of_day == tod and existing.days == days
                    and (days or existing.date == (on_date and on_date.isoformat()))):
                ctx.warn(f"alarm #{existing.id} ('{existing.label}') already rings at that time")
        alarm = Alarm(
            id=allocate(),
            time=_time_str(tod),
            label=a.label.strip() or "Alarm",
            days=days,
            date=on_date.isoformat() if on_date else None,
            snooze_minutes=a.snooze,
            challenge=a.challenge,
            created_at=now.replace(microsecond=0).isoformat(),
        )
        alarms.append(alarm)
        return alarm

    alarm = ctx.store.update(add)
    _announce(ctx, alarm, "set")
    print(ctx.out(f"  tip: keep `{APP_NAME} run` open so it can ring", "dim"))
    return 0


def _status(alarm: Alarm, now: datetime, o: Style) -> str:
    snooze = alarm.snoozed_until_dt
    if snooze and snooze > now:
        return o(f"snoozed→{snooze.strftime('%H:%M')}", "yellow")
    if not alarm.enabled:
        return o("off", "gray")
    if alarm.is_expired(now):
        return o("missed", "red")
    return o("on", "bright_green")


def cmd_list(ctx: Ctx) -> int:
    now = ctx.now()
    alarms = ctx.store.load()

    if ctx.args.json:
        payload = []
        for a in alarms:
            d = a.to_dict()
            nxt = a.next_trigger(now)
            d["next_ring"] = nxt.isoformat() if nxt else None
            payload.append(d)
        print(json.dumps(payload, indent=2))
        return 0

    o = ctx.out
    if not alarms:
        print(o("No alarms yet.", "dim") + f"  Try: {APP_NAME} add 7:30 -l \"Wake up\" -r weekdays")
        return 0

    headers = ["ID", "TIME", "LABEL", "REPEAT", "NEXT RING", "STATUS"]
    rows = []
    for a in alarms:
        nxt = a.next_trigger(now)
        next_text = f"in {humanize_delta(nxt - now)} ({_when_phrase(nxt, now)})" if nxt else "-"
        dim = not a.enabled and not (a.snoozed_until_dt and a.snoozed_until_dt > now)
        cell = (lambda t, *st: o(t, "gray") if dim else o(t, *st))
        rows.append([
            cell(f"#{a.id}", "bold"),
            cell(a.display_time(), "bold", "bright_yellow"),
            cell(a.label),
            cell(a.describe_repeat()),
            cell(next_text, "bright_cyan"),
            _status(a, now, o) + (o(" +math", "magenta") if a.challenge else ""),
        ])

    widths = [max(len(h), *(visible_len(r[i]) for r in rows)) for i, h in enumerate(headers)]
    print("  ".join(o(pad(h, w), "dim", "bold") for h, w in zip(headers, widths)))
    print(o("  ".join("─" * w for w in widths), "dim"))
    for r in rows:
        print("  ".join(pad(c, w) for c, w in zip(r, widths)).rstrip())

    active = [a for a in alarms if a.next_trigger(now)]
    print()
    print(o(f"{len(alarms)} alarm(s), {len(active)} active", "dim"))
    return 0


def cmd_next(ctx: Ctx) -> int:
    now = ctx.now()
    pairs = [(a.next_trigger(now), a) for a in ctx.store.load()]
    pairs = sorted(((t, a) for t, a in pairs if t), key=lambda p: p[0])
    if not pairs:
        print(ctx.out("No upcoming alarms.", "dim"))
        return 1
    when, alarm = pairs[0]
    o = ctx.out
    print(
        f"{o('Next:', 'dim')} {o(alarm.label, 'bold')} {o('#' + str(alarm.id), 'gray')} "
        f"at {o(_when_phrase(when, now), 'bold', 'bright_yellow')} "
        f"- in {o(humanize_delta(when - now), 'bright_cyan')}"
    )
    return 0


def cmd_remove(ctx: Ctx) -> int:
    a = ctx.args
    if a.all:
        alarms = ctx.store.load()
        if not alarms:
            print(ctx.out("Nothing to remove.", "dim"))
            return 0
        if not a.yes:
            if not sys.stdin.isatty():
                raise CliError("refusing to delete all alarms without --yes")
            try:
                reply = input(f"Delete all {len(alarms)} alarm(s)? [y/N] ").strip().lower()
            except EOFError:
                raise CliError("refusing to delete all alarms without --yes")
            if reply not in ("y", "yes"):
                print("Cancelled.")
                return 1
        ctx.store.update(lambda alarms, _: alarms.clear())
        ctx.ok(f"Removed all {len(alarms)} alarm(s)")
        return 0

    if not a.ids:
        raise CliError("give one or more alarm ids, or --all")

    def remove(alarms: List[Alarm], _alloc) -> List[Alarm]:
        targets = [_find(alarms, i) for i in a.ids]
        for t in targets:
            alarms.remove(t)
        return targets

    for t in ctx.store.update(remove):
        ctx.ok(f"Removed alarm #{t.id} ({t.display_time()} {t.label})")
    return 0


def _set_enabled(ctx: Ctx, enabled: bool) -> int:
    now = ctx.now()

    def apply(alarms: List[Alarm], _alloc) -> List[Alarm]:
        targets = [_find(alarms, i) for i in ctx.args.ids]
        for t in targets:
            t.set_enabled(enabled, now)
        return targets

    for t in ctx.store.update(apply):
        _announce(ctx, t, "on" if enabled else "off")
    return 0


def cmd_enable(ctx: Ctx) -> int:
    return _set_enabled(ctx, True)


def cmd_disable(ctx: Ctx) -> int:
    return _set_enabled(ctx, False)


def cmd_edit(ctx: Ctx) -> int:
    a, now = ctx.args, ctx.now()
    if all(v is None for v in (a.time, a.label, a.repeat, a.snooze, a.challenge)):
        raise CliError("nothing to change - pass --time, --label, --repeat, --snooze or --challenge")

    new_time = parse_clock_time(a.time) if a.time else None
    new_days = parse_repeat(a.repeat) if a.repeat is not None else None
    if a.snooze is not None and not 1 <= a.snooze <= 120:
        raise CliError("--snooze must be between 1 and 120 minutes")

    def apply(alarms: List[Alarm], _alloc) -> Alarm:
        alarm = _find(alarms, a.id)
        if new_time is not None:
            alarm.time = _time_str(new_time)
        if new_days is not None:
            alarm.days = new_days
        if a.label is not None:
            alarm.label = a.label.strip() or "Alarm"
        if a.snooze is not None:
            alarm.snooze_minutes = a.snooze
        if a.challenge is not None:
            alarm.challenge = a.challenge
        # Keep the schedule coherent after a time / repeat change.
        if new_time is not None or new_days is not None:
            alarm.snoozed_until = None
            if alarm.days:
                alarm.date = None
            else:
                alarm.date = next_occurrence(alarm.time_of_day, now).date().isoformat()
        return alarm

    _announce(ctx, ctx.store.update(apply), "updated")
    return 0


def _ringer(ctx: Ctx):
    from alarm_clock.sound import Ringer

    sound = getattr(ctx.args, "sound", None)
    if sound and not Path(sound).expanduser().is_file():
        raise CliError(f"sound file not found: {sound}")
    return Ringer(enabled=not ctx.args.no_sound, sound_file=sound)


def _need_tty() -> None:
    if not sys.stdout.isatty():
        raise CliError("this command needs an interactive terminal")


def cmd_run(ctx: Ctx) -> int:
    from alarm_clock.runner import ClockApp

    _need_tty()
    now = ctx.now()
    missed = [a for a in ctx.store.load() if a.is_expired(now)]
    app = ClockApp(
        ctx.store,
        Style(not ctx.args.no_color),
        _ringer(ctx),
        ring_timeout=ctx.args.ring_timeout,
        clock=ctx.now,
        twelve_hour=ctx.args.twelve_hour,
    )
    app.run()
    print(ctx.out("Clock stopped. Alarms will only ring while ", "dim")
          + f"`{APP_NAME} run`" + ctx.out(" is open.", "dim"))
    for a in missed:
        ctx.warn(f"alarm #{a.id} ('{a.label}') was missed while the clock wasn't running")
    return 0


def cmd_timer(ctx: Ctx) -> int:
    from alarm_clock.runner import TimerApp

    _need_tty()
    duration = parse_duration(ctx.args.duration)
    result = TimerApp(
        duration, ctx.args.label, Style(not ctx.args.no_color), _ringer(ctx),
        ring_timeout=ctx.args.ring_timeout,
    ).run()
    if result == "done":
        ctx.ok(f"Timer '{ctx.args.label}' finished ({humanize_delta(duration)})")
        return 0
    print(ctx.out(f"Timer '{ctx.args.label}' cancelled.", "dim"))
    return 1


def cmd_overview(ctx: Ctx) -> int:
    o = ctx.out
    print(o(f"⏰ Chime {__version__}", "bold", "bright_cyan") + o("  - alarm clock for your terminal", "dim"))
    print()
    if ctx.store.load():
        cmd_next(ctx)
        print()
        cmd_list(ctx)
    else:
        first = APP_NAME + ' add 7:30 -l "Wake up" -r weekdays'
        print("Get started:  " + o(first, "bold"))
        print("Then run:     " + o(APP_NAME + " run", "bold"))
    print()
    print(o(f"See `{APP_NAME} --help` for all commands.", "dim"))
    return 0


# ===================================================================== parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description="Chime - a friendly alarm clock for your terminal.",
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--file", metavar="PATH", help="alarm file to use (default: ~/.chime/alarms.json)")
    parser.add_argument("--no-color", action="store_true", help="disable colored output")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    def add_sound_opts(p: argparse.ArgumentParser) -> None:
        p.add_argument("--no-sound", action="store_true", help="silent mode (visual only)")
        p.add_argument("--sound", metavar="FILE.wav", help="play this sound file instead of beeps")
        p.add_argument("--ring-timeout", type=int, default=60, metavar="SECS",
                       help="stop ringing after this many seconds (default: 60)")

    p = sub.add_parser("add", help="set a new alarm",
                       description="Set an alarm. TIME can be 7:30, 0730, 7:30pm, 7pm, noon, "
                                   "or relative: +10m, \"in 1h30m\".")
    p.add_argument("when", metavar="TIME")
    p.add_argument("-l", "--label", default="Alarm", help="what the alarm is for")
    p.add_argument("-r", "--repeat", metavar="DAYS",
                   help="once (default), daily, weekdays, weekends, mon,wed,fri or mon-thu")
    p.add_argument("-d", "--date", help="one-off date: YYYY-MM-DD, today or tomorrow")
    p.add_argument("-s", "--snooze", type=int, default=5, metavar="MIN", help="snooze length (default: 5)")
    p.add_argument("-c", "--challenge", action="store_true",
                   help="must solve a quick sum to dismiss (no more sleeping through it)")
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser("list", aliases=["ls"], help="show all alarms")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("next", help="when does the next alarm ring?")
    p.set_defaults(fn=cmd_next)

    p = sub.add_parser("edit", help="change an alarm")
    p.add_argument("id", type=int)
    p.add_argument("-t", "--time")
    p.add_argument("-l", "--label")
    p.add_argument("-r", "--repeat", metavar="DAYS")
    p.add_argument("-s", "--snooze", type=int, metavar="MIN")
    p.add_argument("-c", "--challenge", action=argparse.BooleanOptionalAction, default=None)
    p.set_defaults(fn=cmd_edit)

    p = sub.add_parser("on", aliases=["enable"], help="turn alarm(s) on")
    p.add_argument("ids", type=int, nargs="+", metavar="ID")
    p.set_defaults(fn=cmd_enable)

    p = sub.add_parser("off", aliases=["disable"], help="turn alarm(s) off (kept for later)")
    p.add_argument("ids", type=int, nargs="+", metavar="ID")
    p.set_defaults(fn=cmd_disable)

    p = sub.add_parser("remove", aliases=["rm", "delete"], help="delete alarm(s)")
    p.add_argument("ids", type=int, nargs="*", metavar="ID")
    p.add_argument("--all", action="store_true", help="delete every alarm")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
    p.set_defaults(fn=cmd_remove)

    p = sub.add_parser("run", aliases=["start"], help="open the live clock; rings your alarms")
    p.add_argument("--12h", dest="twelve_hour", action="store_true", help="12-hour clock display")
    add_sound_opts(p)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("timer", help="countdown timer, e.g. `timer 25m`")
    p.add_argument("duration", help="25 (minutes), 90s, 10m, 1h30m or 2:30")
    p.add_argument("-l", "--label", default="Timer")
    add_sound_opts(p)
    p.set_defaults(fn=cmd_timer)

    return parser


def main(argv: Optional[List[str]] = None, now: Callable[[], datetime] = datetime.now) -> int:
    setup_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    ctx = Ctx(args, now)
    err = Style(color_enabled(sys.stderr) and not args.no_color)
    try:
        if not getattr(args, "fn", None):
            return cmd_overview(ctx)
        return args.fn(ctx)
    except (CliError, ParseError, StoreError) as exc:
        print(err("error: ", "bold", "red") + str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print()
        return 130

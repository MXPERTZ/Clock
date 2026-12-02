# ⏰ Chime: an alarm clock for your terminal

Chime is a small, dependable alarm clock that runs from the command line. You set alarms in plain language (`7:30`, `7pm`, `+25m`, `weekdays`), and a full-screen live clock rings them with sound, snooze, and an optional "solve a sum to dismiss" mode for heavy sleepers.

- **No dependencies.** Pure Python standard library, 3.9+.
- **Cross-platform.** Windows (PowerShell, cmd, Windows Terminal), macOS, Linux.
- **No database.** Alarms live in one readable JSON file, written atomically.

```
                      ⏰  C H I M E

  ██    ██████      ██████  ██████      ██████  ██████
████        ██  ██      ██  ██  ██  ██      ██  ██
  ██      ████        ████  ██████        ████  ██████
  ██        ██  ██      ██  ██  ██  ██      ██  ██  ██
██████  ██████      ██████  ██████      ██████  ██████

               Wednesday, 2 December 2026

                       NEXT ALARM
          07:30  Wake up  ·  in 17h 51m
```

## Install

```powershell
pip install .
```

That gives you the `chime` command. You can also run it without installing, using `python -m alarm_clock ...`.

## Quick start

```powershell
chime add 7:30 -l "Wake up" -r weekdays --challenge
chime add +25m -l "Pizza out of oven"
chime list
chime run
```

`chime run` opens the live clock. Leave it open and it rings your alarms. You can add, edit or remove alarms from another terminal while it runs, and the clock picks up the changes straight away.

## Commands

| Command | What it does |
|---|---|
| `chime` | Overview: the next alarm and all alarms |
| `chime add TIME [-l LABEL] [-r DAYS] [-d DATE] [-s MIN] [-c]` | Set an alarm |
| `chime list` / `ls` (`--json`) | Table of alarms, with next ring time and status |
| `chime next` | When the next alarm rings |
| `chime edit ID [--time] [--label] [--repeat] [--snooze] [--challenge/--no-challenge]` | Change an alarm |
| `chime off ID...` / `chime on ID...` | Pause or resume alarms without deleting them |
| `chime rm ID...` / `chime rm --all` | Delete alarms (`--all` asks for confirmation) |
| `chime run [--12h] [--no-sound] [--sound FILE.wav]` | Live clock that rings alarms |
| `chime timer 10m [-l Tea]` | Countdown timer with a progress bar |

### What you can type

- **Times:** `7:30`, `07:30`, `0730`, `7pm`, `7:30 pm`, `19:45`, `noon`, `midnight`
- **Relative:** `+10m`, `+1h30m`, `"in 90s"`
- **Repeat:** `once` (the default), `daily`, `weekdays`, `weekends`, `mon,wed,fri`, `mon-thu`, `fri-mon`
- **Date** (one-off alarms only): `2026-12-24`, `today`, `tomorrow`
- **Durations** (timer): `25` (minutes), `90s`, `10m`, `1h30m`, `2:30`

## When an alarm rings

- **[d] or [Enter]** dismisses it. A one-off alarm then switches off; a repeating alarm waits for its next day.
- **[s]** snoozes it for that alarm's snooze length (5 minutes by default; change it with `-s`).
- **Challenge mode** (`-c`): to dismiss, you must type the answer to a quick sum such as `7 × 8 + 3`. A wrong answer gives you a new sum.
- **No response:** after 60 seconds it snoozes itself so it never rings forever. Change the wait with `--ring-timeout`.
- **Sleep and wake:** if the computer sleeps through an alarm, the alarm rings as soon as the computer wakes up.

## Timer controls

| Key | Action |
|---|---|
| `space` | Pause or resume |
| `+` / `-` | Add or remove one minute |
| `q` | Cancel |

## Configuration

| Setting | Default |
|---|---|
| Alarm file | `~/.chime/alarms.json` (override with `CHIME_HOME=/path` or `--file`) |
| Colors | Automatic; turn off with `--no-color` or `NO_COLOR=1` |

## Design notes

```
alarm_clock/
  timeparse.py  pure parsing and formatting of times, durations and repeat rules
  models.py     Alarm dataclass: next_trigger(), snooze(), dismiss()
  store.py      JSON persistence with atomic writes and friendly errors for corrupt files
  runner.py     AlarmEngine (decides when alarms fire) + ClockApp / TimerApp (UI)
  term.py       ANSI colors, big block digits, flicker-free full-screen drawing, key input
  sound.py      background-thread ringer (winsound on Windows, afplay/paplay/aplay, or bell)
  cli.py        argparse commands
```

- **Scheduling** is one rule: `next_trigger(after)` returns the first ring time strictly after a given moment. On each tick the engine checks the window `(last_check, now]`. As a result, an alarm never fires twice, and an alarm missed during sleep still fires.
- **Time is injected** into the engine and the CLI, so the tests are deterministic and never wait on the real clock.
- **IDs are never reused**, so `chime rm 3` can never delete the wrong alarm after other changes.

## Tests

```powershell
python -m unittest discover -s tests -t .
```

There are 41 tests. They cover parsing, weekly and weekend scheduling, snooze and dismiss, sleep and wake catch-up, storage, and every CLI command, including error messages.

## Limitations

- Alarms ring only while `chime run` is open. Chime does not install a background service.
- If two terminals change the same alarm file at the same instant, the last write wins. The file itself can never be left half-written.

"""Plain JSON-file persistence (no database), with atomic writes."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple, TypeVar

from alarm_clock.models import Alarm

SCHEMA_VERSION = 1
T = TypeVar("T")


class StoreError(RuntimeError):
    pass


def default_path() -> Path:
    """``$CHIME_HOME/alarms.json``, falling back to ``~/.chime/alarms.json``."""
    home = os.environ.get("CHIME_HOME")
    base = Path(home).expanduser() if home else Path.home() / ".chime"
    return base / "alarms.json"


class AlarmStore:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else default_path()

    # ----------------------------------------------------------------- read
    def _read(self) -> Tuple[int, List[Alarm]]:
        if not self.path.exists():
            return 1, []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8") or "{}")
            alarms = [Alarm.from_dict(a) for a in raw.get("alarms", [])]
            next_id = int(raw.get("next_id", 1))
        except (ValueError, TypeError, KeyError) as exc:
            raise StoreError(
                f"alarm file is corrupted: {self.path}\n"
                f"  ({exc}) - fix or delete it to start fresh"
            ) from exc
        next_id = max([next_id] + [a.id + 1 for a in alarms])
        return next_id, alarms

    def load(self) -> List[Alarm]:
        return sorted(self._read()[1], key=lambda a: a.id)

    def mtime(self) -> float:
        try:
            return self.path.stat().st_mtime
        except FileNotFoundError:
            return 0.0

    # ---------------------------------------------------------------- write
    def _write(self, next_id: int, alarms: List[Alarm]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": SCHEMA_VERSION,
            "next_id": next_id,
            "alarms": [a.to_dict() for a in sorted(alarms, key=lambda a: a.id)],
        }
        # Write to a temp file then atomically swap, so a crash or Ctrl+C
        # can never leave a half-written alarm file behind.
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".alarms-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
                fh.write("\n")
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def update(self, fn: Callable[[List[Alarm], Callable[[], int]], T]) -> T:
        """Load, let ``fn`` mutate the list, then save. ``fn`` gets an id allocator."""
        next_id, alarms = self._read()
        counter = [next_id]

        def allocate() -> int:
            value = counter[0]
            counter[0] += 1
            return value

        result = fn(alarms, allocate)
        self._write(counter[0], alarms)
        return result

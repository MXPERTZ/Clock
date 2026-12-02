"""Alarm sound, played on a background thread so the UI stays responsive.

* Windows: a rising beep melody via ``winsound`` (or a looping .wav file).
* macOS / Linux: a looping sound file via afplay / paplay / aplay if given,
  otherwise the terminal bell.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Optional

from alarm_clock.term import IS_WINDOWS

# (frequency Hz, duration ms) - a short, attention-grabbing rising pattern.
_MELODY = [(880, 140), (0, 60), (880, 140), (0, 60), (1175, 220), (0, 520)]


class Ringer:
    def __init__(self, enabled: bool = True, sound_file: Optional[str] = None):
        self.enabled = enabled
        self.sound_file = str(Path(sound_file).expanduser()) if sound_file else None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if not self.enabled or self.active:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="chime-ringer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if IS_WINDOWS and self.sound_file:
            import winsound

            winsound.PlaySound(None, 0)
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        if self._thread:
            self._thread.join(timeout=1.5)
        self._thread = None

    # ------------------------------------------------------------------ impl
    def _run(self) -> None:
        try:
            if IS_WINDOWS:
                self._run_windows()
            else:
                self._run_posix()
        except Exception:
            # Sound is best-effort; never let it crash the clock.
            self._bell_loop()

    def _run_windows(self) -> None:
        import winsound

        if self.sound_file:
            winsound.PlaySound(
                self.sound_file,
                winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP,
            )
            self._stop.wait()
            return
        while not self._stop.is_set():
            for freq, ms in _MELODY:
                if self._stop.is_set():
                    return
                if freq:
                    winsound.Beep(freq, ms)
                else:
                    self._stop.wait(ms / 1000)

    def _run_posix(self) -> None:
        player = None
        if self.sound_file:
            for cmd in ("afplay", "paplay", "aplay"):
                if shutil.which(cmd):
                    player = cmd
                    break
        if not player:
            self._bell_loop()
            return
        while not self._stop.is_set():
            self._proc = subprocess.Popen(
                [player, self.sound_file],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            while self._proc.poll() is None and not self._stop.is_set():
                self._stop.wait(0.1)

    def _bell_loop(self) -> None:
        while not self._stop.is_set():
            sys.stdout.write("\a")
            sys.stdout.flush()
            self._stop.wait(1.0)

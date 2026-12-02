"""Terminal helpers: colors, big digits, full-screen drawing, key input.

Standard library only. Works in Windows Terminal / PowerShell / cmd
(VT mode is switched on automatically) and any POSIX terminal.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from typing import List, Optional

IS_WINDOWS = os.name == "nt"
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


# --------------------------------------------------------------------- setup
def setup_console() -> None:
    """UTF-8 output everywhere, and ANSI escape support on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if IS_WINDOWS:
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            for std in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
                handle = kernel32.GetStdHandle(std)
                mode = ctypes.c_uint32()
                if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                    kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            pass


def color_enabled(stream=None) -> bool:
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return hasattr(stream, "isatty") and stream.isatty()


# -------------------------------------------------------------------- colors
_CODES = {
    "bold": "1", "dim": "2", "italic": "3", "underline": "4", "reverse": "7",
    "red": "31", "green": "32", "yellow": "33", "blue": "34",
    "magenta": "35", "cyan": "36", "white": "37", "gray": "90",
    "bright_red": "91", "bright_green": "92", "bright_yellow": "93",
    "bright_cyan": "96", "bright_white": "97",
    "on_red": "41", "on_yellow": "43",
}


class Style:
    def __init__(self, enabled: bool):
        self.enabled = enabled

    def __call__(self, text: str, *styles: str) -> str:
        if not self.enabled or not styles:
            return text
        codes = ";".join(_CODES[s] for s in styles)
        return f"\x1b[{codes}m{text}\x1b[0m"


def visible_len(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


def pad(text: str, width: int, align: str = "<") -> str:
    gap = max(0, width - visible_len(text))
    if align == ">":
        return " " * gap + text
    if align == "^":
        return " " * (gap // 2) + text + " " * (gap - gap // 2)
    return text + " " * gap


def term_size() -> os.terminal_size:
    return shutil.get_terminal_size((80, 24))


# ---------------------------------------------------------------- big digits
_FONT = {
    "0": ["███", "█ █", "█ █", "█ █", "███"],
    "1": [" █ ", "██ ", " █ ", " █ ", "███"],
    "2": ["███", "  █", "███", "█  ", "███"],
    "3": ["███", "  █", " ██", "  █", "███"],
    "4": ["█ █", "█ █", "███", "  █", "  █"],
    "5": ["███", "█  ", "███", "  █", "███"],
    "6": ["███", "█  ", "███", "█ █", "███"],
    "7": ["███", "  █", " █ ", " █ ", " █ "],
    "8": ["███", "█ █", "███", "█ █", "███"],
    "9": ["███", "█ █", "███", "  █", "███"],
    ":": [" ", "█", " ", "█", " "],
    " ": [" ", " ", " ", " ", " "],
}


def big_text(text: str, scale: int = 2) -> List[str]:
    """Render digits and colons as 5 rows of block characters.

    ``scale`` widens each pixel horizontally; terminal cells are tall, so
    scale=2 gives nicely proportioned digits.
    """
    rows = ["", "", "", "", ""]
    for i, ch in enumerate(text):
        glyph = _FONT.get(ch, _FONT[" "])
        for r in range(5):
            if i:
                rows[r] += " " * scale
            rows[r] += "".join(px * scale for px in glyph[r])
    return rows


def big_text_fits(text: str, width: int, scale: int = 2) -> bool:
    return visible_len(big_text(text, scale)[0]) <= width


# ------------------------------------------------------------- screen frames
class Screen:
    """Alternate-screen, flicker-free full-screen renderer."""

    def __init__(self, out=None):
        self.out = out or sys.stdout

    def __enter__(self) -> "Screen":
        self.out.write("\x1b[?1049h\x1b[?25l\x1b[2J")
        self.out.flush()
        return self

    def __exit__(self, *exc) -> None:
        self.out.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        self.out.flush()

    def draw(self, lines: List[str]) -> None:
        size = term_size()
        lines = lines[: size.lines - 1]
        top = max(0, (size.lines - len(lines)) // 2)
        buf = ["\x1b[H"]
        buf.extend("\x1b[K\n" for _ in range(top))
        for line in lines:
            left = max(0, (size.columns - visible_len(line)) // 2)
            buf.append(" " * left + line + "\x1b[0m\x1b[K\n")
        buf.append("\x1b[J")
        self.out.write("".join(buf))
        self.out.flush()


# ----------------------------------------------------------------- key input
class KeyReader:
    """Non-blocking single-key reads (msvcrt on Windows, cbreak+select elsewhere)."""

    def __init__(self):
        self._saved = None
        self._fd: Optional[int] = None

    def __enter__(self) -> "KeyReader":
        if not IS_WINDOWS and sys.stdin.isatty():
            import termios
            import tty

            self._fd = sys.stdin.fileno()
            self._saved = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        return self

    def __exit__(self, *exc) -> None:
        if self._saved is not None:
            import termios

            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)

    def read(self) -> Optional[str]:
        """Return one pending key, or None. Enter comes back as ``"\\n"``."""
        if IS_WINDOWS:
            import msvcrt

            if not msvcrt.kbhit():
                return None
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):  # arrow / function key prefix
                msvcrt.getwch()
                return None
            return "\n" if ch == "\r" else ch
        if self._fd is None:
            return None
        import select

        ready, _, _ = select.select([self._fd], [], [], 0)
        if not ready:
            return None
        ch = os.read(self._fd, 1).decode("utf-8", "ignore")
        return "\n" if ch == "\r" else ch

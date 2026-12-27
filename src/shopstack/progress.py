"""Terminal progress reporting for long-running commands."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TextIO

ProgressCallback = Callable[[int, str], None]


@dataclass
class ProgressReporter:
    """Report percent progress to a stream.

    On interactive terminals this renders a single rewritten progress bar. On
    non-interactive streams it emits plain lines at stage changes and at ten
    percent intervals, so CI logs show advancement without flooding output.
    """

    stream: TextIO = field(default_factory=lambda: sys.stderr)
    bar_width: int = 24
    _interactive: bool = field(init=False, repr=False)
    _last_percent: int = field(default=-1, init=False, repr=False)
    _last_message: str = field(default="", init=False, repr=False)
    _last_logged_percent: int = field(default=-10, init=False, repr=False)
    _rendered: bool = field(default=False, init=False, repr=False)
    _line_length: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self._interactive = bool(getattr(self.stream, "isatty", lambda: False)())

    def __call__(self, percent: int, message: str) -> None:
        percent = max(0, min(100, int(percent)))
        if percent == self._last_percent and message == self._last_message:
            return

        if self._interactive:
            self._render_bar(percent, message)
        elif (
            message != self._last_message
            or percent >= self._last_logged_percent + 10
            or percent == 100
        ):
            self.stream.write(f"{percent:3d}% {message}\n")
            self.stream.flush()
            self._last_logged_percent = percent

        self._last_percent = percent
        self._last_message = message

    def _render_bar(self, percent: int, message: str) -> None:
        filled = self.bar_width * percent // 100
        bar = "#" * filled + "-" * (self.bar_width - filled)
        line = f"[{bar}] {percent:3d}% {message}"
        padding = max(0, self._line_length - len(line))
        self.stream.write("\r" + line + " " * padding)
        self.stream.flush()
        self._line_length = len(line)
        self._rendered = True

    def finish(self) -> None:
        """Terminate an interactive progress line, if one was rendered."""
        if self._interactive and self._rendered:
            self.stream.write("\n")
            self.stream.flush()
            self._rendered = False

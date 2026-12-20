"""Structured configuration diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Diagnostic:
    """A single configuration error with source and field context."""

    message: str
    source: Path | None = None
    field: str | None = None

    def format(self) -> str:
        """Render the diagnostic without including configuration values."""
        parts: list[str] = []
        if self.source is not None:
            parts.append(str(self.source))
        if self.field:
            parts.append(self.field)
        location = ": ".join(parts)
        if location:
            return f"{location}: {self.message}"
        return self.message


class ConfigurationError(Exception):
    """Raised when configuration cannot be loaded or validated safely."""

    def __init__(self, diagnostics: Diagnostic | list[Diagnostic] | tuple[Diagnostic, ...]):
        items: tuple[Diagnostic, ...] = (
            (diagnostics,) if isinstance(diagnostics, Diagnostic) else tuple(diagnostics)
        )
        if not items:
            msg = "ConfigurationError requires at least one diagnostic"
            raise ValueError(msg)
        self.diagnostics = items
        super().__init__("\n".join(item.format() for item in items))

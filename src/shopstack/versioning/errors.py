"""Versioning, catalog and lock-file errors."""

from __future__ import annotations


class VersioningError(Exception):
    """Base error with one or more actionable versioning diagnostics."""

    def __init__(self, messages: str | list[str] | tuple[str, ...]):
        items: tuple[str, ...] = (messages,) if isinstance(messages, str) else tuple(messages)
        if not items:
            msg = "VersioningError requires at least one message"
            raise ValueError(msg)
        self.messages = items
        super().__init__("\n".join(items))


class CatalogError(VersioningError):
    """Raised when compatibility metadata is invalid."""


class LockError(VersioningError):
    """Raised when a deployment lock is invalid or cannot be used."""

"""Backup and restore errors."""

from __future__ import annotations


class BackupError(Exception):
    """Base error for backup and restore operations."""


class RestoreError(BackupError):
    """Raised when a restore cannot be completed safely."""


class VerifyError(BackupError):
    """Raised when a backup cannot be verified."""

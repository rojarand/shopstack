"""Backup destination repository URL construction."""

from __future__ import annotations

from shopstack.backup.errors import BackupError
from shopstack.backup.models import DestinationType


def repository_url(destination_type: DestinationType, **params: str) -> str:
    """Build a Restic repository URL for a destination type."""
    if destination_type == "local":
        return params["path"]
    if destination_type == "sftp":
        return f"sftp:{params['user']}@{params['host']}:{params['path']}"
    if destination_type == "google-drive":
        return f"rclone:{params['remote']}:{params['path']}"
    raise BackupError(f"unsupported backup destination type '{destination_type}'")

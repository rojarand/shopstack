"""Backup destination repository URL construction."""

from __future__ import annotations

from shopstack.backup.errors import BackupError
from shopstack.backup.models import DestinationType
from shopstack.config.models import BackupDestinationSettings


def repository_url(destination_type: DestinationType, **params: str) -> str:
    """Build a Restic repository URL for a destination type."""
    if destination_type == "local":
        return params["path"]
    if destination_type == "sftp":
        return f"sftp:{params['user']}@{params['host']}:{params['path']}"
    if destination_type == "google-drive":
        return f"rclone:{params['remote']}:{params['path']}"
    raise BackupError(f"unsupported backup destination type '{destination_type}'")


def destination_repository_url(destination: BackupDestinationSettings) -> str:
    """Build the Restic repository URL from a validated configured destination."""
    if destination.type == "google-drive":
        if destination.remote is None or destination.path is None:
            raise BackupError(f"backup destination '{destination.name}' is missing remote or path")
        return repository_url(
            "google-drive",
            remote=destination.remote,
            path=destination.path,
        )
    if destination.type == "sftp":
        if destination.user is None or destination.host is None or destination.path is None:
            raise BackupError(
                f"backup destination '{destination.name}' is missing user, host or path"
            )
        return repository_url(
            "sftp",
            user=destination.user,
            host=destination.host,
            path=destination.path,
        )
    raise BackupError(f"unsupported backup destination type '{destination.type}'")

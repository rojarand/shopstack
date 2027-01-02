"""Materialization of base64-encoded rclone configuration for Restic."""

from __future__ import annotations

import base64
import binascii
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from shopstack.backup.errors import BackupError


def decode_rclone_config(encoded: str) -> bytes:
    """Decode and validate a base64-encoded rclone configuration file."""
    value = encoded.strip()
    if not value:
        raise BackupError("GOOGLE_DRIVE_CREDENTIALS is empty")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BackupError(
            "GOOGLE_DRIVE_CREDENTIALS must be a single-line base64-encoded rclone config"
        ) from exc
    try:
        text = decoded.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BackupError("GOOGLE_DRIVE_CREDENTIALS must decode to UTF-8 rclone config") from exc
    if not text.strip() or "[" not in text:
        raise BackupError("GOOGLE_DRIVE_CREDENTIALS does not look like an rclone config file")
    return decoded


def rclone_config_remotes(encoded: str) -> list[str]:
    """Return the configured rclone remote section names from the secret."""
    content = decode_rclone_config(encoded).decode("utf-8")
    remotes: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            name = stripped[1:-1].strip()
            if name and name not in remotes:
                remotes.append(name)
    return remotes


@contextmanager
def rclone_config_material(encoded: str) -> Iterator[Path]:
    """Write decoded rclone configuration to a temporary mode-0600 file."""
    content = decode_rclone_config(encoded)
    directory = Path(tempfile.mkdtemp(prefix="shopstack-rclone-"))
    os.chmod(directory, 0o700)
    path = directory / "rclone.conf"
    try:
        path.write_bytes(content)
        os.chmod(path, 0o600)
        yield path
    finally:
        shutil.rmtree(directory, ignore_errors=True)

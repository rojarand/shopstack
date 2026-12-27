"""Materialization of base64-encoded SFTP SSH private keys for Restic."""

from __future__ import annotations

import base64
import binascii
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from shopstack.backup.errors import BackupError


def decode_sftp_private_key(encoded: str) -> bytes:
    """Decode and validate a base64-encoded SSH private key secret value."""
    value = encoded.strip()
    if not value:
        raise BackupError("BACKUP_SFTP_PRIVATE_KEY is empty")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BackupError(
            "BACKUP_SFTP_PRIVATE_KEY must be a single-line base64-encoded SSH private key"
        ) from exc
    if b"-----BEGIN " not in decoded or b"PRIVATE KEY-----" not in decoded:
        raise BackupError("BACKUP_SFTP_PRIVATE_KEY does not decode to a PEM/OpenSSH private key")
    return decoded


@dataclass(frozen=True)
class SftpKeyMaterial:
    """Temporary mode-0600 SSH key and known-hosts material for one backup run."""

    directory: Path
    key_path: Path
    known_hosts_path: Path

    def restic_options(self) -> list[str]:
        args = (
            f"-i {self.key_path} "
            "-o IdentitiesOnly=yes "
            "-o StrictHostKeyChecking=accept-new "
            f"-o UserKnownHostsFile={self.known_hosts_path}"
        )
        return ["-o", f"sftp.args={args}"]

    def cleanup(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)


def materialize_sftp_private_key(encoded: str) -> SftpKeyMaterial:
    """Write a decoded private key to a temporary mode-0600 file."""
    private_key = decode_sftp_private_key(encoded)
    directory = Path(tempfile.mkdtemp(prefix="shopstack-sftp-key-"))
    os.chmod(directory, 0o700)
    key_path = directory / "id_key"
    key_path.write_bytes(private_key)
    os.chmod(key_path, 0o600)
    known_hosts_path = directory / "known_hosts"
    known_hosts_path.write_text("", encoding="utf-8")
    os.chmod(known_hosts_path, 0o600)
    return SftpKeyMaterial(
        directory=directory,
        key_path=key_path,
        known_hosts_path=known_hosts_path,
    )


@contextmanager
def sftp_key_material(encoded: str | None) -> Iterator[SftpKeyMaterial | None]:
    """Yield materialized SFTP key material when a key secret is present."""
    if encoded is None:
        yield None
        return
    material = materialize_sftp_private_key(encoded)
    try:
        yield material
    finally:
        material.cleanup()

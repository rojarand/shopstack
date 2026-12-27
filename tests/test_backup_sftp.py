from __future__ import annotations

import base64
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from shopstack.backup import (
    BackupError,
    ResticEngine,
    decode_sftp_private_key,
    materialize_sftp_private_key,
    sftp_key_material,
)

_PEM = b"-----BEGIN OPENSSH PRIVATE KEY-----\nFAKEKEY\n-----END OPENSSH PRIVATE KEY-----\n"


def _encoded() -> str:
    return base64.b64encode(_PEM).decode("ascii")


def test_decode_sftp_private_key_accepts_base64_pem() -> None:
    assert decode_sftp_private_key(_encoded()) == _PEM


def test_decode_sftp_private_key_rejects_path_or_invalid_payload() -> None:
    with pytest.raises(BackupError, match="single-line base64-encoded SSH private key"):
        decode_sftp_private_key("~/.ssh/shopstack_backup_ed25519")
    with pytest.raises(BackupError, match="does not decode to a PEM/OpenSSH private key"):
        decode_sftp_private_key(base64.b64encode(b"not a key").decode("ascii"))


def test_materialize_sftp_private_key_creates_secure_temporary_files() -> None:
    material = materialize_sftp_private_key(_encoded())
    try:
        assert material.key_path.read_bytes() == _PEM
        assert material.key_path.stat().st_mode & 0o777 == 0o600
        assert material.directory.stat().st_mode & 0o777 == 0o700
        assert material.known_hosts_path.stat().st_mode & 0o777 == 0o600
        options = material.restic_options()
        assert options[0] == "-o"
        assert "sftp.args=" in options[1]
        assert str(material.key_path) in options[1]
        assert "IdentitiesOnly=yes" in options[1]
        assert "StrictHostKeyChecking=accept-new" in options[1]
    finally:
        directory = material.directory
        material.cleanup()
    assert not directory.exists()


def test_sftp_key_material_cleans_up_after_context() -> None:
    directory: Path | None = None
    with sftp_key_material(_encoded()) as material:
        assert material is not None
        directory = material.directory
        assert directory.exists()
    assert directory is not None
    assert not directory.exists()


def test_restic_engine_passes_extended_options(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        calls.append(list(argv))
        return subprocess.CompletedProcess(
            [],
            0,
            '{"message_type":"summary","snapshot_id":"s1"}\n',
            "",
        )

    engine = ResticEngine(
        "sftp:backup@example.test:/backups",
        options=["-o", "sftp.args=-i /tmp/id_key"],
        runner=runner,
    )
    assert engine.backup([str(tmp_path)]) == "s1"
    assert calls[0][:5] == [
        "restic",
        "-r",
        "sftp:backup@example.test:/backups",
        "-o",
        "sftp.args=-i /tmp/id_key",
    ]

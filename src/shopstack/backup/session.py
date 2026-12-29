"""Shared creation of Restic engines with project backup secrets."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager

from shopstack.backup.engine import ResticEngine
from shopstack.backup.rclone import rclone_config_material
from shopstack.backup.sftp import sftp_key_material
from shopstack.config.loader import LoadedConfiguration


def restic_password(loaded: LoadedConfiguration) -> str | None:
    """Return the project Restic password secret when one is declared."""
    secret_file = loaded.secret_file
    if secret_file is None:
        return None
    for name in ("RESTIC_PASSWORD", "BACKUP_ENCRYPTION_KEY"):
        if name in secret_file.names:
            return secret_file.get(name)
    return None


def secret_value(loaded: LoadedConfiguration, name: str) -> str | None:
    """Return a declared project secret value, if present."""
    secret_file = loaded.secret_file
    if secret_file is None or name not in secret_file.names:
        return None
    return secret_file.get(name)


@contextmanager
def project_backup_engine(
    repository: str,
    loaded: LoadedConfiguration,
    *,
    restic_bin: str = "restic",
) -> Iterator[ResticEngine]:
    """Yield a Restic engine configured with project password and SFTP key material."""
    password = restic_password(loaded)
    encoded_key = (
        secret_value(loaded, "BACKUP_SFTP_PRIVATE_KEY") if repository.startswith("sftp:") else None
    )
    with ExitStack() as stack:
        material = stack.enter_context(sftp_key_material(encoded_key))
        options = material.restic_options() if material is not None else []
        environment: dict[str, str] = {}
        if repository.startswith("rclone:"):
            encoded_config = secret_value(loaded, "GOOGLE_DRIVE_CREDENTIALS")
            if encoded_config is not None:
                config_path = stack.enter_context(rclone_config_material(encoded_config))
                environment["RCLONE_CONFIG"] = str(config_path)
        yield ResticEngine(
            repository,
            restic_bin=restic_bin,
            password=password,
            options=options,
            environment=environment,
        )

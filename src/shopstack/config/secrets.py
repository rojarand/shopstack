"""Secret-file parsing and permission checks.

Secret values are intentionally never included in diagnostics, exceptions or repr output.
"""

from __future__ import annotations

import os
import re
import secrets
import stat
import string
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType

from shopstack.config.errors import ConfigurationError, Diagnostic
from shopstack.config.models import SECRET_NAME_PATTERN

SECRET_FILE_NAME = "secrets.env"

SECRET_PURPOSES: dict[str, str] = {
    "DATABASE_PASSWORD": "Password for the application database user",
    "ADMIN_PASSWORD": "Initial PrestaShop administrator password; use 8 to 72 characters",
    "RESTIC_PASSWORD": (
        "Encryption password for Restic backup repositories; keep it to restore backups"
    ),
    "BACKUP_ENCRYPTION_KEY": (
        "Encryption key for Restic backup repositories; keep it to restore backups"
    ),
    "BACKUP_SFTP_PRIVATE_KEY": (
        "SSH private key for authenticating the SFTP user to the backup server "
        "(not the Restic repository encryption password)"
    ),
    "GOOGLE_DRIVE_CREDENTIALS": (
        "Base64-encoded rclone configuration file content used to access the Google Drive "
        "backup remote"
    ),
}


def secret_purpose(name: str) -> str:
    """Return a human-readable purpose for a known secret name."""
    return SECRET_PURPOSES.get(name, f"Secret value for {name}")


class SecretFile:
    """Loaded secret values with a representation that never exposes values."""

    def __init__(self, path: Path, values: Mapping[str, str]) -> None:
        self.path = path
        self._values = MappingProxyType(dict(values))

    @property
    def names(self) -> tuple[str, ...]:
        """Return secret names in sorted order."""
        return tuple(sorted(self._values))

    def get(self, name: str) -> str:
        """Return a secret value by name."""
        return self._values[name]

    def __repr__(self) -> str:
        return f"SecretFile(path={self.path!r}, names={self.names!r})"

    def __str__(self) -> str:
        return repr(self)


def check_secret_file_permissions(path: Path) -> None:
    """Require a secret file to have no group or other permissions."""
    try:
        file_stat = path.stat()
    except OSError as exc:
        reason = exc.strerror or exc.__class__.__name__
        raise ConfigurationError(
            Diagnostic(message=f"cannot inspect secret file: {reason}", source=path)
        ) from exc

    if not stat.S_ISREG(file_stat.st_mode):
        raise ConfigurationError(
            Diagnostic(message="secret path must be a regular file", source=path)
        )

    mode = stat.S_IMODE(file_stat.st_mode)
    if mode & 0o077:
        raise ConfigurationError(
            Diagnostic(
                message=(
                    f"secret file permissions {mode:04o} are too open; "
                    "expected 0600 or stricter with no group or other access"
                ),
                source=path,
            )
        )


def _parse_secret_file(path: Path, text: str) -> tuple[dict[str, str], list[Diagnostic]]:
    values: dict[str, str] = {}
    diagnostics: list[Diagnostic] = []

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            diagnostics.append(
                Diagnostic(
                    message=f"line {line_number}: expected KEY=VALUE",
                    source=path,
                )
            )
            continue

        raw_key, raw_value = line.split("=", 1)
        key = raw_key.strip()
        if not _is_valid_secret_name(key):
            diagnostics.append(
                Diagnostic(
                    message=(
                        f"line {line_number}: invalid secret name; "
                        "use uppercase letters, digits and underscores"
                    ),
                    source=path,
                )
            )
            continue
        if key in values:
            diagnostics.append(
                Diagnostic(
                    message=f"line {line_number}: duplicate secret name '{key}'",
                    source=path,
                )
            )
            continue

        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value

    return values, diagnostics


def _is_valid_secret_name(name: str) -> bool:
    return re.fullmatch(SECRET_NAME_PATTERN, name) is not None


def _read_secret_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else "file is not valid UTF-8"
        raise ConfigurationError(
            Diagnostic(
                message=f"cannot read secret file: {reason or exc.__class__.__name__}",
                source=path,
            )
        ) from exc


def resolve_secrets(
    path: Path,
    required_names: Iterable[str],
    environment: Mapping[str, str] | None = None,
) -> SecretFile:
    """Resolve declared secrets from the project secret file and environment.

    The project secret file, when present, is validated for permissions and
    content. Environment variables named exactly after a declared secret supply
    values for secrets that are absent from the file. File values take
    precedence over environment values. Secret values are never included in
    diagnostics.
    """
    env = dict(os.environ if environment is None else environment)
    required = set(required_names)
    diagnostics: list[Diagnostic] = []

    file_values: dict[str, str] = {}
    if path.exists() or path.is_symlink():
        check_secret_file_permissions(path)
        file_values, parse_diagnostics = _parse_secret_file(path, _read_secret_text(path))
        diagnostics.extend(parse_diagnostics)

    resolved: dict[str, str] = {}
    for name in sorted(required):
        if name in file_values:
            value = file_values[name]
            if value == "":
                diagnostics.append(Diagnostic(message=f"secret '{name}' is empty", source=path))
            else:
                resolved[name] = value
        elif name in env:
            value = env[name]
            if value == "":
                diagnostics.append(
                    Diagnostic(message=f"secret '{name}' is empty in the environment", source=path)
                )
            else:
                resolved[name] = value
        else:
            diagnostics.append(
                Diagnostic(
                    message=(
                        f"missing required secret '{name}'; provide it in "
                        f"{SECRET_FILE_NAME} or the environment"
                    ),
                    source=path,
                )
            )

    for extra_name in sorted(set(file_values) - required):
        diagnostics.append(
            Diagnostic(
                message=f"secret '{extra_name}' is not declared in project configuration",
                source=path,
            )
        )

    if diagnostics:
        raise ConfigurationError(diagnostics)

    return SecretFile(path, resolved)


def load_secret_file(path: Path, required_names: Iterable[str]) -> SecretFile:
    """Load and validate a project secret file without exposing values."""
    check_secret_file_permissions(path)
    return resolve_secrets(path, required_names, environment={})


def generate_secret_value(length: int = 32) -> str:
    """Return a generated alphanumeric secret value safe for TOML and shell env files."""
    if length < 8:
        raise ValueError("secret length must be at least 8")
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))

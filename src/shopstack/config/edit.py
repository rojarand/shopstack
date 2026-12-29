"""Helpers for editing project TOML settings from guided workflows."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from shopstack.config.errors import ConfigurationError, Diagnostic
from shopstack.config.loader import load_configuration
from shopstack.config.models import EMAIL_PATTERN
from shopstack.config.secrets import secret_purpose


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def _remove_sections(lines: list[str], headers: set[str]) -> list[str]:
    result: list[str] = []
    skip = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            skip = stripped in headers
            if skip:
                continue
        if not skip:
            result.append(line)
    return result


def _replace_or_append_section(lines: list[str], header: str, body: list[str]) -> list[str]:
    output: list[str] = []
    replaced = False
    skipping = False
    for line in lines:
        stripped = line.strip()
        is_header = stripped.startswith("[") and stripped.endswith("]")
        if skipping:
            if is_header:
                skipping = False
            else:
                continue
        if is_header and stripped == header:
            output.append(header)
            output.extend(body)
            replaced = True
            skipping = True
            continue
        output.append(line)
    if not replaced:
        while output and not output[-1].strip():
            output.pop()
        if output:
            output.append("")
        output.append(header)
        output.extend(body)
    return output


def _ensure_secret_blocks(lines: list[str], secrets: list[tuple[str, str]]) -> list[str]:
    document = tomllib.loads("\n".join(lines) + "\n")
    existing = {
        str(item.get("name")) for item in document.get("secrets", []) if isinstance(item, dict)
    }
    output = list(lines)
    for name, purpose in secrets:
        if name in existing:
            continue
        if output and output[-1].strip():
            output.append("")
        output.extend(
            [
                "[[secrets]]",
                f"name = {_toml_string(name)}",
                f"purpose = {_toml_string(purpose)}",
            ]
        )
    return output


def _write_project(path: Path, lines: list[str]) -> Path:
    text = "\n".join(lines).rstrip() + "\n"
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigurationError(
            Diagnostic(source=path, message=f"generated project TOML is invalid: {exc}")
        ) from exc
    path.write_text(text, encoding="utf-8")
    return path


def enable_tls(root: Path, project_id: str, *, email: str) -> Path:
    """Enable Let's Encrypt HTTP-01 TLS settings in a project configuration."""
    root = Path(root)
    project_path = root / "projects" / project_id / "project.toml"
    if re.fullmatch(EMAIL_PATTERN, email) is None:
        raise ConfigurationError(
            Diagnostic(
                source=project_path,
                field="settings.tls.email",
                message="must be a valid email address, for example admin@example.com",
            )
        )
    original_text = project_path.read_text(encoding="utf-8")
    lines = original_text.splitlines()
    lines = _replace_or_append_section(
        lines,
        "[settings.tls]",
        [
            "enabled = true",
            'provider = "letsencrypt"',
            'challenge = "http-01"',
            f"email = {_toml_string(email)}",
        ],
    )
    path = _write_project(project_path, lines)
    try:
        load_configuration(root, project_id=project_id)
    except ConfigurationError:
        project_path.write_text(original_text, encoding="utf-8")
        raise
    return path


@dataclass(frozen=True)
class BackupDestinationEdit:
    """One backup destination to write into project configuration."""

    name: str
    destination_type: str
    path: str
    required_secrets: tuple[str, ...]
    remote: str | None = None
    user: str | None = None
    host: str | None = None


def configure_backup_destinations(
    root: Path,
    project_id: str,
    *,
    destinations: Sequence[BackupDestinationEdit],
    schedule: str,
    timezone: str,
) -> Path:
    """Write backup schedule and one or more destinations into project configuration."""
    root = Path(root)
    project_path = root / "projects" / project_id / "project.toml"
    lines = project_path.read_text(encoding="utf-8").splitlines()
    lines = _remove_sections(
        lines,
        {"[settings.backup]", "[[settings.backup.destinations]]"},
    )
    secret_blocks: list[tuple[str, str]] = []
    seen_secret_names: set[str] = set()
    for destination in destinations:
        for name in destination.required_secrets:
            if name in seen_secret_names:
                continue
            seen_secret_names.add(name)
            secret_blocks.append((name, secret_purpose(name)))
    lines = _ensure_secret_blocks(lines, secret_blocks)
    lines = _replace_or_append_section(
        lines,
        "[settings.backup]",
        [
            "enabled = true",
            f"schedule = {_toml_string(schedule)}",
            f"timezone = {_toml_string(timezone)}",
        ],
    )
    # Append destinations after the backup settings block. The section helper
    # rewrites only the single settings section, so construct the array tables here.
    for destination in destinations:
        lines.extend(
            [
                "",
                "[[settings.backup.destinations]]",
                f"name = {_toml_string(destination.name)}",
                f"type = {_toml_string(destination.destination_type)}",
            ]
        )
        if destination.destination_type == "google-drive":
            assert destination.remote is not None
            lines.append(f"remote = {_toml_string(destination.remote)}")
            lines.append(f"path = {_toml_string(destination.path)}")
        else:
            assert destination.user is not None and destination.host is not None
            lines.append(f"user = {_toml_string(destination.user)}")
            lines.append(f"host = {_toml_string(destination.host)}")
            lines.append(f"path = {_toml_string(destination.path)}")
        lines.append(
            "required_secrets = ["
            + ", ".join(_toml_string(name) for name in destination.required_secrets)
            + "]"
        )
    return _write_project(project_path, lines)


def disable_backup(root: Path, project_id: str) -> Path:
    """Disable periodic backups and remove configured destinations from project settings."""
    root = Path(root)
    project_path = root / "projects" / project_id / "project.toml"
    lines = project_path.read_text(encoding="utf-8").splitlines()
    lines = _remove_sections(
        lines,
        {"[settings.backup]", "[[settings.backup.destinations]]"},
    )
    lines = _replace_or_append_section(
        lines,
        "[settings.backup]",
        ["enabled = false"],
    )
    return _write_project(project_path, lines)


def configure_backup(
    root: Path,
    project_id: str,
    *,
    destination_name: str,
    destination_type: str,
    remote: str | None,
    user: str | None,
    host: str | None,
    path: str,
    schedule: str,
    timezone: str,
    required_secrets: list[str],
) -> Path:
    """Write a single backup destination and required secrets into project configuration."""
    return configure_backup_destinations(
        root,
        project_id,
        destinations=[
            BackupDestinationEdit(
                name=destination_name,
                destination_type=destination_type,
                path=path,
                required_secrets=tuple(required_secrets),
                remote=remote,
                user=user,
                host=host,
            )
        ],
        schedule=schedule,
        timezone=timezone,
    )

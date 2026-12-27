"""Deterministic configuration loading and precedence resolution."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ValidationError

from shopstack.config.errors import ConfigurationError, Diagnostic
from shopstack.config.models import (
    IDENTIFIER_PATTERN,
    GlobalConfig,
    OrganisationConfig,
    ProjectConfig,
    ResolvedConfiguration,
    Settings,
)
from shopstack.config.secrets import SECRET_FILE_NAME, SecretFile, resolve_secrets
from shopstack.ports import project_upstream_port
from shopstack.scheduling import validate_cron_expression

_IDENTIFIER_RE = re.compile(IDENTIFIER_PATTERN)


@dataclass(frozen=True)
class LoadedConfiguration:
    """A resolved project configuration and the files that produced it."""

    config: ResolvedConfiguration
    sources: tuple[Path, ...]
    secret_file: SecretFile | None


def _format_validation_error(source: Path, error: ValidationError) -> ConfigurationError:
    diagnostics: list[Diagnostic] = []
    for item in error.errors(include_url=False, include_input=False):
        field = ".".join(str(part) for part in item["loc"]) or None
        diagnostics.append(Diagnostic(source=source, field=field, message=item["msg"]))
    return ConfigurationError(diagnostics)


def _read_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigurationError(Diagnostic(message="configuration file is missing", source=path))
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else "file is not valid UTF-8"
        raise ConfigurationError(
            Diagnostic(
                message=f"cannot read configuration file: {reason or exc.__class__.__name__}",
                source=path,
            )
        ) from exc

    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigurationError(Diagnostic(message=f"invalid TOML: {exc}", source=path)) from exc


def _load_model[ModelT: BaseModel](path: Path, model: type[ModelT]) -> ModelT:
    data = _read_toml(path)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise _format_validation_error(path, exc) from exc


def _deep_merge(base: Mapping[str, Any], overlay: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, overlay_value in overlay.items():
        base_value = merged.get(key)
        if isinstance(base_value, Mapping) and isinstance(overlay_value, Mapping):
            merged[key] = _deep_merge(
                cast(Mapping[str, Any], base_value),
                cast(Mapping[str, Any], overlay_value),
            )
        else:
            merged[key] = overlay_value
    return merged


def _settings_overlay(settings: Settings) -> dict[str, Any]:
    return settings.model_dump(exclude_unset=True, mode="python")


def _merge_settings(
    global_defaults: Settings,
    organisation_defaults: Settings,
    project_settings: Settings,
) -> Settings:
    merged = Settings().model_dump(mode="python")
    for overlay_model in (global_defaults, organisation_defaults, project_settings):
        merged = _deep_merge(merged, _settings_overlay(overlay_model))
    return Settings.model_validate(merged)


def _validate_version_selection(
    prefix: str,
    version_policy: str,
    version: str | None,
    diagnostics: list[Diagnostic],
    source: Path,
) -> None:
    if version_policy == "pinned":
        if version is None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field=f"{prefix}.version",
                    message="is required when version_policy is 'pinned'",
                )
            )
    elif version is not None:
        diagnostics.append(
            Diagnostic(
                source=source,
                field=f"{prefix}.version",
                message=f"must not be set when version_policy is '{version_policy}'",
            )
        )


def _validate_resolved(
    config: ResolvedConfiguration,
    source: Path,
) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []

    seen_domains: dict[str, int] = {}
    for index, domain in enumerate(config.domains):
        if domain in seen_domains:
            first = seen_domains[domain]
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field=f"domains[{index}]",
                    message=f"duplicates domains[{first}] ('{domain}')",
                )
            )
        else:
            seen_domains[domain] = index

    declared_secret_names: set[str] = set()
    seen_secrets: dict[str, int] = {}
    for index, secret in enumerate(config.secrets):
        if secret.name in seen_secrets:
            first = seen_secrets[secret.name]
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field=f"secrets[{index}].name",
                    message=f"duplicates secrets[{first}].name ('{secret.name}')",
                )
            )
        else:
            seen_secrets[secret.name] = index
            declared_secret_names.add(secret.name)

    settings = config.settings
    _validate_version_selection(
        "settings.application",
        settings.application.version_policy,
        settings.application.version,
        diagnostics,
        source,
    )
    _validate_version_selection(
        "settings.database",
        settings.database.version_policy,
        settings.database.version,
        diagnostics,
        source,
    )

    mail = settings.services.mail
    if mail.enabled:
        if mail.provider is None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.services.mail.provider",
                    message="is required when mail is enabled",
                )
            )
        if mail.host is None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.services.mail.host",
                    message="is required when mail is enabled",
                )
            )
    else:
        if mail.provider is not None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.services.mail.provider",
                    message="must not be set when mail is disabled",
                )
            )
        if mail.host is not None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.services.mail.host",
                    message="must not be set when mail is disabled",
                )
            )

    tls = settings.tls
    if tls.enabled:
        if tls.provider is None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.tls.provider",
                    message="is required when TLS is enabled",
                )
            )
        if tls.challenge is None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.tls.challenge",
                    message="is required when TLS is enabled",
                )
            )
        if tls.email is None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.tls.email",
                    message="is required when TLS is enabled",
                )
            )
        if tls.challenge == "dns-01" and tls.dns_provider is None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.tls.dns_provider",
                    message="is required when challenge is 'dns-01'",
                )
            )
        if tls.challenge == "http-01" and tls.dns_provider is not None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.tls.dns_provider",
                    message="must not be set when challenge is 'http-01'",
                )
            )
    else:
        for field_name, field_value in (
            ("provider", tls.provider),
            ("challenge", tls.challenge),
            ("email", tls.email),
            ("dns_provider", tls.dns_provider),
        ):
            if field_value is not None:
                diagnostics.append(
                    Diagnostic(
                        source=source,
                        field=f"settings.tls.{field_name}",
                        message="must not be set when TLS is disabled",
                    )
                )

    backup = settings.backup
    if backup.enabled:
        if backup.schedule is None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.backup.schedule",
                    message="is required when backup is enabled",
                )
            )
        else:
            try:
                validate_cron_expression(backup.schedule)
            except ValueError as exc:
                diagnostics.append(
                    Diagnostic(
                        source=source,
                        field="settings.backup.schedule",
                        message=f"is not a valid five-field cron expression: {exc}",
                    )
                )
        if backup.timezone is not None:
            try:
                ZoneInfo(backup.timezone)
            except (ZoneInfoNotFoundError, ValueError):
                diagnostics.append(
                    Diagnostic(
                        source=source,
                        field="settings.backup.timezone",
                        message=f"unknown timezone '{backup.timezone}'",
                    )
                )
        if not backup.destinations:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.backup.destinations",
                    message="at least one destination is required when backup is enabled",
                )
            )
    else:
        if backup.schedule is not None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.backup.schedule",
                    message="must not be set when backup is disabled",
                )
            )
        if backup.timezone is not None:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.backup.timezone",
                    message="must not be set when backup is disabled",
                )
            )
        if backup.destinations:
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field="settings.backup.destinations",
                    message="must be empty when backup is disabled",
                )
            )

    seen_destination_names: dict[str, int] = {}
    for destination_index, destination in enumerate(backup.destinations):
        if destination.name in seen_destination_names:
            first_destination = seen_destination_names[destination.name]
            diagnostics.append(
                Diagnostic(
                    source=source,
                    field=f"settings.backup.destinations[{destination_index}].name",
                    message=(
                        f"duplicates settings.backup.destinations[{first_destination}].name "
                        f"('{destination.name}')"
                    ),
                )
            )
        else:
            seen_destination_names[destination.name] = destination_index

        for secret_index, secret_name in enumerate(destination.required_secrets):
            if secret_name not in declared_secret_names:
                diagnostics.append(
                    Diagnostic(
                        source=source,
                        field=(
                            f"settings.backup.destinations[{destination_index}]"
                            f".required_secrets[{secret_index}]"
                        ),
                        message=(f"secret '{secret_name}' is not declared in project secrets"),
                    )
                )

        destination_prefix = f"settings.backup.destinations[{destination_index}]"
        required_fields: tuple[str, ...]
        forbidden_fields: tuple[str, ...]
        if destination.type == "google-drive":
            required_fields = ("remote", "path")
            forbidden_fields = ("user", "host")
        else:
            required_fields = ("user", "host", "path")
            forbidden_fields = ("remote",)
        for field_name in required_fields:
            if getattr(destination, field_name) is None:
                diagnostics.append(
                    Diagnostic(
                        source=source,
                        field=f"{destination_prefix}.{field_name}",
                        message=f"is required when destination type is '{destination.type}'",
                    )
                )
        for field_name in forbidden_fields:
            if getattr(destination, field_name) is not None:
                diagnostics.append(
                    Diagnostic(
                        source=source,
                        field=f"{destination_prefix}.{field_name}",
                        message=f"must not be set when destination type is '{destination.type}'",
                    )
                )

    return diagnostics


def _select_project_directories(
    projects_dir: Path,
    project_id: str | None,
) -> list[Path]:
    if not projects_dir.is_dir():
        raise ConfigurationError(
            Diagnostic(
                source=projects_dir,
                message="projects directory is missing",
            )
        )

    if project_id is not None:
        if _IDENTIFIER_RE.fullmatch(project_id) is None:
            raise ConfigurationError(
                Diagnostic(message=f"invalid project identifier '{project_id}'")
            )
        candidate = projects_dir / project_id
        if not candidate.is_dir():
            available = sorted(
                entry.name
                for entry in projects_dir.iterdir()
                if entry.is_dir() and not entry.name.startswith(".")
            )
            available_text = ", ".join(available) if available else "none"
            raise ConfigurationError(
                Diagnostic(
                    message=(
                        f"project '{project_id}' was not found under {projects_dir}; "
                        f"available projects: {available_text}"
                    )
                )
            )
        return [candidate]

    directories = sorted(
        entry
        for entry in projects_dir.iterdir()
        if entry.is_dir() and not entry.name.startswith(".")
    )
    if not directories:
        raise ConfigurationError(
            Diagnostic(
                source=projects_dir,
                message="no project directories were found",
            )
        )
    return directories


def _load_project(
    project_dir: Path,
    organisation: OrganisationConfig,
    global_defaults: Settings,
    *,
    require_secrets: bool,
    load_secrets: bool,
) -> LoadedConfiguration:
    if _IDENTIFIER_RE.fullmatch(project_dir.name) is None:
        raise ConfigurationError(
            Diagnostic(
                message=(
                    "project directory name is not a valid identifier; "
                    "use lowercase letters, digits and hyphens"
                ),
                source=project_dir,
            )
        )

    project_path = project_dir / "project.toml"
    project = _load_model(project_path, ProjectConfig)

    diagnostics: list[Diagnostic] = []
    if project.id != project_dir.name:
        diagnostics.append(
            Diagnostic(
                source=project_path,
                field="id",
                message=f"must match project directory name '{project_dir.name}'",
            )
        )
    if project.organisation != organisation.id:
        diagnostics.append(
            Diagnostic(
                source=project_path,
                field="organisation",
                message=(f"must match organisation id '{organisation.id}' from organisation.toml"),
            )
        )
    if diagnostics:
        raise ConfigurationError(diagnostics)

    settings = _merge_settings(global_defaults, organisation.defaults, project.settings)
    config = ResolvedConfiguration(
        schema_version=project.schema_version,
        organisation_id=organisation.id,
        organisation_name=organisation.name,
        project_id=project.id,
        project_name=project.name,
        domains=project.domains,
        secrets=project.secrets,
        settings=settings,
    )

    semantic_diagnostics = _validate_resolved(config, project_path)
    if semantic_diagnostics:
        raise ConfigurationError(semantic_diagnostics)

    secret_path = project_dir / SECRET_FILE_NAME
    secret_file: SecretFile | None = None
    if load_secrets and (secret_path.exists() or secret_path.is_symlink() or require_secrets):
        secret_file = resolve_secrets(
            secret_path,
            (secret.name for secret in config.secrets),
        )

    sources = [
        path
        for path in (
            project_dir.parent.parent / "global.toml",
            project_dir.parent.parent / "organisation.toml",
            project_path,
        )
        if path.exists()
    ]
    return LoadedConfiguration(
        config=config,
        sources=tuple(sources),
        secret_file=secret_file,
    )


def load_configuration(
    root: Path,
    *,
    project_id: str | None = None,
    require_secrets: bool = False,
    load_secrets: bool = True,
) -> tuple[LoadedConfiguration, ...]:
    """Load and validate configuration under a deployment repository root.

    Precedence is built-in framework defaults, then ``global.toml`` defaults,
    then ``organisation.toml`` defaults, then the project's ``settings``.
    When ``load_secrets`` is false, secret files are neither read nor validated
    and ``secret_file`` is left unset. Destructive cleanup uses this mode so
    missing or invalid secrets cannot block removing a deployment.
    """
    root = Path(root)
    if not root.is_dir():
        raise ConfigurationError(
            Diagnostic(
                source=root,
                message="configuration root does not exist or is not a directory",
            )
        )

    global_path = root / "global.toml"
    if global_path.exists():
        global_config = _load_model(global_path, GlobalConfig)
        global_defaults = global_config.defaults
    else:
        global_defaults = Settings()

    organisation_path = root / "organisation.toml"
    organisation = _load_model(organisation_path, OrganisationConfig)

    project_dirs = _select_project_directories(root / "projects", project_id)

    loaded: list[LoadedConfiguration] = []
    diagnostics: list[Diagnostic] = []
    for project_dir in project_dirs:
        try:
            loaded.append(
                _load_project(
                    project_dir,
                    organisation,
                    global_defaults,
                    require_secrets=require_secrets,
                    load_secrets=load_secrets,
                )
            )
        except ConfigurationError as exc:
            diagnostics.extend(exc.diagnostics)

    if diagnostics:
        raise ConfigurationError(diagnostics)

    domain_owners: dict[str, tuple[str, int]] = {}
    for item in loaded:
        project_path = item.sources[-1]
        for index, domain in enumerate(item.config.domains):
            previous = domain_owners.get(domain)
            if previous is not None:
                previous_project, _previous_index = previous
                diagnostics.append(
                    Diagnostic(
                        source=project_path,
                        field=f"domains[{index}]",
                        message=(
                            f"domain '{domain}' is already used by project '{previous_project}'"
                        ),
                    )
                )
            else:
                domain_owners[domain] = (item.config.project_id, index)

    port_owners: dict[int, str] = {}
    for item in loaded:
        project_path = item.sources[-1]
        port = project_upstream_port(
            item.config.organisation_id,
            item.config.project_id,
        )
        port_owner = port_owners.get(port)
        if port_owner is not None:
            diagnostics.append(
                Diagnostic(
                    source=project_path,
                    field="settings.web",
                    message=(
                        f"loopback ingress port {port} is already used by project '{port_owner}'"
                    ),
                )
            )
        else:
            port_owners[port] = item.config.project_id

    if diagnostics:
        raise ConfigurationError(diagnostics)

    return tuple(loaded)

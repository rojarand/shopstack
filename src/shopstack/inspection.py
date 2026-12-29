"""Live, read-only inspection of a deployed shop for menus and diagnostics."""

from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from shopstack.application.prestashop_inspection import (
    PRESTASHOP_PROBE_SCRIPT,
    PrestashopLiveFields,
    parse_prestashop_probe,
)
from shopstack.config.models import ResolvedConfiguration
from shopstack.infrastructure import DockerComposeProvider, InfrastructureError, ObservedStack
from shopstack.state import DeploymentState, StateError, StateStore
from shopstack.versioning import DeploymentLock, VersioningError, load_lock

PROBE_COMMAND = (
    "php",
    "-d",
    "display_errors=0",
    "-r",
    PRESTASHOP_PROBE_SCRIPT,
)


class InspectionProvider(Protocol):
    """Provider operations needed for live inspection."""

    def observe(self, *, all: bool = False) -> ObservedStack:
        """Return the observed services."""

    def exec_readonly(self, service: str, command: Sequence[str]) -> str:
        """Run a read-only command inside a running service and return stdout."""


class LiveInspection(BaseModel):
    """Result of observing a deployment and probing the running application."""

    model_config = ConfigDict(frozen=True)

    available: bool
    unavailable_reason: str | None = None
    services: dict[str, str] = Field(default_factory=dict)
    prestashop: PrestashopLiveFields | None = None


class DeploymentInspection(BaseModel):
    """Configured, recorded and live details for one project."""

    model_config = ConfigDict(frozen=True)

    configuration: ResolvedConfiguration
    lock: DeploymentLock | None = None
    lock_error: str | None = None
    state: DeploymentState | None = None
    state_error: str | None = None
    live: LiveInspection


def _default_provider(compose_file: Path, project_name: str) -> InspectionProvider:
    return DockerComposeProvider(compose_file, project_name=project_name)


def _write_temp_compose(yaml_text: str) -> Path:
    fd, name = tempfile.mkstemp(prefix="shopstack-inspect-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(yaml_text)
    return Path(name)


def _observe_live(
    state: DeploymentState,
    compose_text: str,
    provider_factory: Callable[[Path, str], InspectionProvider],
) -> LiveInspection:
    compose_file = _write_temp_compose(compose_text)
    try:
        provider = provider_factory(compose_file, state.compose_project_name)
        try:
            observed = provider.observe(all=True)
        except InfrastructureError as exc:
            return LiveInspection(
                available=False,
                unavailable_reason=f"cannot observe containers: {exc}",
            )
        services = {name: service.state for name, service in sorted(observed.services.items())}
        app_state = services.get("app")
        if app_state is None:
            return LiveInspection(
                available=False,
                unavailable_reason="app container is not observed",
                services=services,
            )
        if app_state != "running":
            return LiveInspection(
                available=False,
                unavailable_reason=f"app container is not running (state: {app_state})",
                services=services,
            )
        try:
            output = provider.exec_readonly("app", PROBE_COMMAND)
        except InfrastructureError as exc:
            return LiveInspection(
                available=False,
                unavailable_reason=f"application probe failed: {exc}",
                services=services,
            )
        try:
            prestashop = parse_prestashop_probe(output)
        except ValueError as exc:
            return LiveInspection(
                available=False,
                unavailable_reason=str(exc),
                services=services,
            )
        return LiveInspection(
            available=True,
            services=services,
            prestashop=prestashop,
        )
    finally:
        compose_file.unlink(missing_ok=True)


def inspect_deployment(
    configuration: ResolvedConfiguration,
    *,
    root: Path,
    state_dir: Path,
    provider_factory: Callable[[Path, str], InspectionProvider] = _default_provider,
) -> DeploymentInspection:
    """Collect configured, recorded and live details for one project.

    Configuration and recorded state are read from disk. Live data is queried
    from Docker and the running application container on every call; nothing
    observed is persisted.
    """
    root = Path(root)
    state_dir = Path(state_dir)

    lock: DeploymentLock | None = None
    lock_error: str | None = None
    lock_path = root / "locks" / f"{configuration.project_id}.lock.json"
    if lock_path.is_file():
        try:
            lock = load_lock(lock_path)
        except VersioningError as exc:
            lock_error = str(exc)

    store = StateStore(state_dir)
    state: DeploymentState | None = None
    state_error: str | None = None
    try:
        state = store.load(configuration.organisation_id, configuration.project_id)
    except StateError as exc:
        state_error = str(exc)

    if state_error is not None:
        live = LiveInspection(
            available=False,
            unavailable_reason=f"recorded deployment state is invalid: {state_error}",
        )
    elif state is None:
        live = LiveInspection(
            available=False,
            unavailable_reason="no recorded deployment",
        )
    else:
        try:
            compose_text = store.load_compose(
                configuration.organisation_id,
                configuration.project_id,
            )
        except StateError as exc:
            compose_text = None
            live = LiveInspection(
                available=False,
                unavailable_reason=f"recorded compose file is invalid: {exc}",
            )
        else:
            if compose_text is None:
                live = LiveInspection(
                    available=False,
                    unavailable_reason="recorded compose file is missing",
                )
            else:
                live = _observe_live(
                    state,
                    compose_text,
                    provider_factory,
                )

    return DeploymentInspection(
        configuration=configuration,
        lock=lock,
        lock_error=lock_error,
        state=state,
        state_error=state_error,
        live=live,
    )


def _display_absolute(
    path: Path,
    *,
    root: Path,
    host_workspace_root: str | None,
) -> str:
    if host_workspace_root:
        try:
            relative = Path(path).resolve().relative_to(Path(root).resolve())
        except ValueError:
            pass
        else:
            return str(Path(host_workspace_root) / relative)
    return str(path)


def _display_relative(
    relative: Path,
    *,
    root: Path,
    host_workspace_root: str | None,
) -> str:
    return _display_absolute(
        Path(root) / relative,
        root=root,
        host_workspace_root=host_workspace_root,
    )


def _secret_file_status(path: Path) -> str:
    if not path.exists():
        return "missing"
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        return "exists; permissions unavailable"
    if mode & 0o077:
        return f"exists; permissions {mode:04o} are too open"
    return f"exists; mode {mode:04o}"


def _yes_no(value: bool | None) -> str:
    if value is True:
        return "yes"
    if value is False:
        return "no"
    return "unknown"


def _optional(value: object | None) -> str:
    if value is None or value == "":
        return "unknown"
    return str(value)


def admin_url(inspection: DeploymentInspection) -> str | None:
    """Return the observed admin URL, or None when it cannot be determined."""
    configuration = inspection.configuration
    fields = inspection.live.prestashop
    if (
        not inspection.live.available
        or fields is None
        or not fields.installed
        or not fields.admin_dir
        or fields.admin_dir == "admin"
    ):
        return None
    scheme = "https" if configuration.settings.tls.enabled else "http"
    return f"{scheme}://{configuration.domains[0]}/{fields.admin_dir}/"


def render_access_lines(
    inspection: DeploymentInspection,
    *,
    root: Path,
    host_workspace_root: str | None = None,
) -> list[str]:
    """Render shop access, admin URL and admin credential location."""
    configuration = inspection.configuration
    scheme = "https" if configuration.settings.tls.enabled else "http"
    lines = [f"  Shop: {scheme}://{domain}/" for domain in configuration.domains]

    url = admin_url(inspection)
    fields = inspection.live.prestashop
    if url is not None:
        lines.append(f"  Admin: {url}")
    elif not inspection.live.available:
        reason = inspection.live.unavailable_reason or "live inspection unavailable"
        lines.append(f"  Admin: unavailable ({reason})")
    elif fields is not None and not fields.database_reachable:
        lines.append("  Admin: unavailable (database is not reachable)")
    elif fields is not None and not fields.installed:
        lines.append("  Admin: not available (PrestaShop installation is not complete)")
    elif fields is not None and fields.admin_dir == "admin":
        lines.append(
            "  Admin: unavailable (default admin directory is still named 'admin'; "
            "PrestaShop blocks back-office login until it is renamed)"
        )
        lines.append(
            "  Admin fix: rebuild and apply the deployment to use a secure admin directory"
        )
    else:
        lines.append("  Admin: could not determine the admin directory automatically")

    if inspection.live.available and fields is not None and fields.admin_email:
        lines.append(f"  Admin email: {fields.admin_email}")
    else:
        lines.append(f"  Admin email: admin@{configuration.domains[0]} (configured; not observed)")

    secrets_path = _display_relative(
        Path("projects") / configuration.project_id / "secrets.env",
        root=root,
        host_workspace_root=host_workspace_root,
    )
    declared = {secret.name for secret in configuration.secrets}
    if "ADMIN_PASSWORD" in declared:
        lines.append(f"  Admin password: stored as ADMIN_PASSWORD in {secrets_path}")
    else:
        lines.append(
            "  Admin password: ADMIN_PASSWORD is not declared in project configuration "
            f"({secrets_path})"
        )
    return lines


def _admin_directory_label(admin_dir: str | None) -> str:
    if not admin_dir:
        return "unknown"
    if admin_dir == "admin":
        return "admin (default; PrestaShop blocks login until renamed)"
    return admin_dir


def _prestashop_rows(fields: PrestashopLiveFields, indent: str) -> list[str]:
    rows = [
        f"{indent}database reachable: {_yes_no(fields.database_reachable)}",
        f"{indent}installed: {_yes_no(fields.installed)}",
        f"{indent}installer present: {_yes_no(fields.installer_present)}",
        f"{indent}admin directory: {_admin_directory_label(fields.admin_dir)}",
        f"{indent}admin email: {_optional(fields.admin_email)}",
        f"{indent}shop domain: {_optional(fields.shop_domain)}",
        f"{indent}shop SSL domain: {_optional(fields.shop_domain_ssl)}",
        f"{indent}SSL enabled: {_yes_no(fields.ssl_enabled)}",
        f"{indent}SSL everywhere: {_yes_no(fields.ssl_enabled_everywhere)}",
        f"{indent}database prefix: {_optional(fields.db_prefix)}",
        f"{indent}application version: {_optional(fields.application_version)}",
        f"{indent}theme: {_optional(fields.theme)}",
        f"{indent}employee count: {_optional(fields.employee_count)}",
        f"{indent}disabled employees: {_optional(fields.employee_disabled_count)}",
        f"{indent}enabled modules: {_optional(fields.module_enabled_count)}",
    ]
    if fields.database_error:
        rows.append(f"{indent}database error: {fields.database_error}")
    return rows


def render_prestashop_field_lines(inspection: DeploymentInspection) -> list[str]:
    """Render only the live PrestaShop inspection fields."""
    lines = ["prestashop:"]
    if not inspection.live.available or inspection.live.prestashop is None:
        reason = inspection.live.unavailable_reason or "live inspection unavailable"
        lines.append(f"  unavailable: {reason}")
        return lines
    lines.extend(_prestashop_rows(inspection.live.prestashop, "  "))
    return lines


def render_inspection_lines(
    inspection: DeploymentInspection,
    *,
    root: Path,
    state_dir: Path,
    host_workspace_root: str | None = None,
) -> list[str]:
    """Render the full overview for a project."""
    configuration = inspection.configuration
    lines = [
        f"project: {configuration.organisation_id}/{configuration.project_id}",
        f"name: {configuration.project_name}",
        "",
        "access:",
        *render_access_lines(
            inspection,
            root=root,
            host_workspace_root=host_workspace_root,
        ),
        "",
        "configured:",
        f"  tls: {'enabled' if configuration.settings.tls.enabled else 'not enabled'}",
        f"  backup: {'configured' if configuration.settings.backup.enabled else 'not configured'}",
    ]

    if inspection.lock is not None:
        components = inspection.lock.components
        lines.extend(
            [
                f"  application: {components.application.type} {components.application.version}",
                f"  php: {components.php.version}",
                f"  database: {components.database.engine} {components.database.version}",
            ]
        )
        if components.services.redis is not None:
            lines.append(f"  redis: {components.services.redis.version}")
    elif inspection.lock_error is not None:
        lines.append(f"  lock: unreadable ({inspection.lock_error})")
    else:
        lines.append("  lock: missing")

    project_relative = Path("projects") / configuration.project_id
    lock_relative = Path("locks") / f"{configuration.project_id}.lock.json"
    secrets_path = Path(root) / project_relative / "secrets.env"
    lines.extend(
        [
            "",
            "paths:",
            "  configuration: "
            + _display_relative(
                project_relative / "project.toml",
                root=root,
                host_workspace_root=host_workspace_root,
            ),
            "  deployment lock: "
            + _display_relative(
                lock_relative,
                root=root,
                host_workspace_root=host_workspace_root,
            ),
            "  secrets: "
            + _display_relative(
                project_relative / "secrets.env",
                root=root,
                host_workspace_root=host_workspace_root,
            )
            + f" ({_secret_file_status(secrets_path)})",
            "  state: "
            + _display_absolute(
                Path(state_dir),
                root=root,
                host_workspace_root=host_workspace_root,
            ),
        ]
    )

    lines.extend(["", "recorded:"])
    if inspection.state_error is not None:
        lines.append(f"  unavailable: {inspection.state_error}")
    elif inspection.state is None:
        lines.append("  none")
    else:
        state = inspection.state
        lines.extend(
            [
                f"  applied at: {state.applied_at}",
                f"  platform: {state.platform}",
                f"  lock sha256: {state.lock_sha256}",
            ]
        )
        if state.ingress is not None:
            ingress = state.ingress
            lines.append(
                f"  ingress: {ingress.server} {ingress.version} -> "
                f"{ingress.upstream_host}:{ingress.upstream_port}"
            )

    lines.extend(["", "live:"])
    if not inspection.live.available:
        reason = inspection.live.unavailable_reason or "live inspection unavailable"
        lines.append(f"  unavailable: {reason}")
        if inspection.live.services:
            services = ", ".join(
                f"{name}={state_name}" for name, state_name in inspection.live.services.items()
            )
            lines.append(f"  services: {services}")
    else:
        services = ", ".join(
            f"{name}={state_name}" for name, state_name in inspection.live.services.items()
        )
        lines.append(f"  services: {services or 'none'}")
        lines.append("  prestashop:")
        if inspection.live.prestashop is not None:
            lines.extend(_prestashop_rows(inspection.live.prestashop, "    "))
    return lines

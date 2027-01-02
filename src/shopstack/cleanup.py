"""Planned, confirmed cleanup of a project's deployment resources."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shopstack.config import ConfigurationError, Diagnostic
from shopstack.config.models import IDENTIFIER_PATTERN
from shopstack.infrastructure.errors import InfrastructureError
from shopstack.ingress import desired_ingress_dir
from shopstack.ingress.render import project_key
from shopstack.logging import log_command_finish, log_command_start
from shopstack.state import StateStore

_IDENTIFIER_RE = re.compile(IDENTIFIER_PATTERN)

CompletedProcess = subprocess.CompletedProcess[str]
Runner = Callable[[Sequence[str], dict[str, str]], CompletedProcess]


def _subprocess_runner(argv: Sequence[str], env: dict[str, str]) -> CompletedProcess:
    started = log_command_start(argv)
    try:
        completed = subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
    except OSError as exc:
        completed = CompletedProcess(list(argv), 127, "", str(exc))
    error = (completed.stderr or completed.stdout or "").strip() or None
    log_command_finish(
        argv,
        completed.returncode,
        started,
        error=error if completed.returncode != 0 else None,
    )
    return completed


@dataclass(frozen=True)
class CleanupIdentity:
    """Project identity derived without requiring valid configuration or secrets."""

    organisation_id: str
    project_id: str

    @property
    def project(self) -> str:
        return f"{self.organisation_id}/{self.project_id}"


@dataclass(frozen=True)
class CleanupPlan:
    """Everything `shopstack destroy` will remove for one project."""

    project: str
    organisation_id: str
    project_id: str
    root: Path
    state_root: Path
    compose_project_name: str
    compose_file: Path | None
    volumes: list[str]
    image: str | None
    nginx_files: list[Path]
    state_dir: Path
    project_dir: Path
    lock_path: Path
    organisation_path: Path


def _valid_identifier(value: object) -> str | None:
    if isinstance(value, str) and _IDENTIFIER_RE.fullmatch(value):
        return value
    return None


def _read_toml(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def _lock_identities(root: Path) -> list[CleanupIdentity]:
    identities: list[CleanupIdentity] = []
    for path in sorted((root / "locks").glob("*.lock.json")):
        data = _read_json(path)
        project = data.get("project") if isinstance(data, dict) else None
        if not isinstance(project, dict):
            continue
        organisation_id = _valid_identifier(project.get("organisation_id"))
        project_id = _valid_identifier(project.get("project_id"))
        if organisation_id and project_id:
            identities.append(CleanupIdentity(organisation_id, project_id))
    return identities


def _state_identities(state_root: Path) -> list[CleanupIdentity]:
    identities: list[CleanupIdentity] = []
    if not state_root.is_dir():
        return identities
    for state_file in sorted(state_root.glob("*/*/state.json")):
        data = _read_json(state_file)
        project = data.get("project") if isinstance(data, dict) else None
        if isinstance(project, str) and project.count("/") == 1:
            raw_organisation, raw_project = project.split("/")
            organisation_id = _valid_identifier(raw_organisation)
            project_id = _valid_identifier(raw_project)
            if organisation_id and project_id:
                identities.append(CleanupIdentity(organisation_id, project_id))
                continue
        organisation_id = _valid_identifier(state_file.parent.parent.name)
        project_id = _valid_identifier(state_file.parent.name)
        if organisation_id and project_id:
            identities.append(CleanupIdentity(organisation_id, project_id))
    for organisation_dir in sorted(state_root.iterdir()):
        if not organisation_dir.is_dir():
            continue
        organisation_id = _valid_identifier(organisation_dir.name)
        if organisation_id is None or organisation_dir.name == "host-nginx":
            continue
        for project_dir in sorted(organisation_dir.iterdir()):
            if not project_dir.is_dir():
                continue
            project_id = _valid_identifier(project_dir.name)
            if project_id is None:
                continue
            if any(
                (project_dir / marker).exists()
                for marker in ("state.json", "compose.yaml", "provenance.json", "tls")
            ):
                identities.append(CleanupIdentity(organisation_id, project_id))
    return identities


def _project_directory_identities(
    root: Path,
    *,
    state_root: Path,
) -> list[CleanupIdentity]:
    projects_dir = root / "projects"
    if not projects_dir.is_dir():
        return []
    organisation_toml = _read_toml(root / "organisation.toml") or {}
    configured_organisation = _valid_identifier(organisation_toml.get("id"))
    locks = _lock_identities(root)
    states = _state_identities(state_root)
    identities: list[CleanupIdentity] = []
    for project_dir in sorted(projects_dir.iterdir()):
        if not project_dir.is_dir() or project_dir.name.startswith("."):
            continue
        project_id = _valid_identifier(project_dir.name)
        if project_id is None:
            continue
        project_toml = _read_toml(project_dir / "project.toml") or {}
        project_organisation = _valid_identifier(project_toml.get("organisation"))
        organisation_id = project_organisation or configured_organisation
        if organisation_id is None:
            matching = {item.organisation_id for item in locks if item.project_id == project_id}
            if len(matching) == 1:
                organisation_id = matching.pop()
        if organisation_id is None:
            matching = {item.organisation_id for item in states if item.project_id == project_id}
            if len(matching) == 1:
                organisation_id = matching.pop()
        if organisation_id is None:
            organisation_id = configured_organisation
        if organisation_id is not None:
            identities.append(CleanupIdentity(organisation_id, project_id))
    return identities


def known_cleanup_identities(
    root: Path,
    *,
    state_root: Path | None = None,
) -> list[CleanupIdentity]:
    """Return cleanup identities known from the repository and deployment state.

    This discovery is deliberately independent of project configuration
    validity and secrets so cleanup remains possible when files are missing or
    broken.
    """
    root = Path(root)
    resolved_state_root = Path(state_root) if state_root is not None else root / ".shopstack-state"
    candidates = [
        *_project_directory_identities(root, state_root=resolved_state_root),
        *_lock_identities(root),
        *_state_identities(resolved_state_root),
    ]
    unique = {(item.organisation_id, item.project_id): item for item in candidates}
    return [unique[key] for key in sorted(unique)]


def resolve_cleanup_identity(
    root: Path,
    project_id: str | None,
    *,
    state_root: Path | None = None,
) -> CleanupIdentity:
    """Resolve the target project for cleanup without loading configuration."""
    if project_id is not None and _valid_identifier(project_id) is None:
        raise ConfigurationError(Diagnostic(message=f"invalid project identifier '{project_id}'"))
    identities = known_cleanup_identities(root, state_root=state_root)
    if project_id is None:
        if len(identities) == 1:
            return identities[0]
        available = ", ".join(item.project for item in identities) if identities else "none"
        if not identities:
            raise ConfigurationError(
                Diagnostic(
                    source=root,
                    message=f"no projects found; available projects: {available}",
                )
            )
        raise ConfigurationError(
            Diagnostic(
                message=(
                    "cleanup requires exactly one project; specify --project "
                    f"(available projects: {available})"
                )
            )
        )
    matches = [item for item in identities if item.project_id == project_id]
    if len(matches) == 1:
        return matches[0]
    available = ", ".join(item.project for item in identities) if identities else "none"
    if not matches:
        raise ConfigurationError(
            Diagnostic(
                source=Path(root) / "projects",
                message=(f"project '{project_id}' was not found; available projects: {available}"),
            )
        )
    options = ", ".join(item.project for item in matches)
    raise ConfigurationError(
        Diagnostic(
            message=(
                f"project '{project_id}' exists under multiple organisations ({options}); "
                "refusing to guess which deployment to remove"
            )
        )
    )


def plan_cleanup(
    root: Path,
    *,
    organisation_id: str,
    project_id: str,
    state_root: Path | None = None,
) -> CleanupPlan:
    """Build a deterministic cleanup plan from project identity and recorded state."""
    root = Path(root)
    state_root = Path(state_root) if state_root is not None else root / ".shopstack-state"
    store = StateStore(state_root)
    state = store.load(organisation_id, project_id)
    project_state_dir = store.project_dir(organisation_id, project_id)
    compose_path = project_state_dir / "compose.yaml"
    compose_file = compose_path if compose_path.is_file() else None

    key = project_key(organisation_id, project_id)
    ingress_root = desired_ingress_dir(state_root)
    nginx_files = [
        ingress_root / "conf.d" / f"{key}.conf",
        ingress_root / "tls" / f"{key}.crt",
        ingress_root / "tls" / f"{key}.key",
    ]
    image = None
    volumes: list[str] = []
    compose_project_name = f"{organisation_id}-{project_id}"
    if state is not None:
        compose_project_name = state.compose_project_name
        volumes = list(state.volumes)
        app = state.services.get("app")
        if app is not None:
            image = app.image

    return CleanupPlan(
        project=f"{organisation_id}/{project_id}",
        organisation_id=organisation_id,
        project_id=project_id,
        root=root,
        state_root=state_root,
        compose_project_name=compose_project_name,
        compose_file=compose_file,
        volumes=volumes,
        image=image,
        nginx_files=nginx_files,
        state_dir=project_state_dir,
        project_dir=root / "projects" / project_id,
        lock_path=root / "locks" / f"{project_id}.lock.json",
        organisation_path=root / "organisation.toml",
    )


def cleanup_commands(plan: CleanupPlan) -> list[list[str]]:
    """Return Docker commands needed to remove runtime resources."""
    commands: list[list[str]] = []
    if plan.compose_file is not None:
        commands.append(
            [
                "docker",
                "compose",
                "-f",
                str(plan.compose_file),
                "-p",
                plan.compose_project_name,
                "down",
                "--volumes",
                "--remove-orphans",
            ]
        )
    else:
        for volume in plan.volumes:
            commands.append(["docker", "volume", "rm", volume])
    if plan.image is not None:
        commands.append(["docker", "image", "rm", plan.image])
    return commands


def _remaining_projects(projects_dir: Path) -> list[Path]:
    if not projects_dir.is_dir():
        return []
    return [
        entry
        for entry in projects_dir.iterdir()
        if entry.is_dir() and not entry.name.startswith(".")
    ]


def _run_cleanup_command(
    argv: Sequence[str],
    *,
    runner: Runner,
    removed: list[str],
) -> None:
    result = runner(argv, dict(os.environ))
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        if argv[:3] == ["docker", "image", "rm"] and "No such image" in detail:
            return
        if argv[:3] == ["docker", "volume", "rm"] and "no such volume" in detail.lower():
            return
        command = " ".join(argv)
        raise InfrastructureError(
            f"cleanup command failed ({command}): {detail or 'command failed'}"
        )
    removed.append("command: " + " ".join(argv))


def _associated_container_ids(plan: CleanupPlan, *, runner: Runner) -> list[str]:
    argv = [
        "docker",
        "ps",
        "-aq",
        "--filter",
        f"label=com.docker.compose.project={plan.compose_project_name}",
    ]
    result = runner(argv, dict(os.environ))
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        command = " ".join(argv)
        raise InfrastructureError(
            f"cleanup command failed ({command}): {detail or 'command failed'}"
        )
    return sorted({line.strip() for line in result.stdout.splitlines() if line.strip()})


def execute_cleanup(
    plan: CleanupPlan,
    *,
    runner: Runner = _subprocess_runner,
) -> list[str]:
    """Execute a cleanup plan and return human-readable removal records."""
    removed: list[str] = []
    commands = cleanup_commands(plan)
    if plan.compose_file is not None and commands:
        _run_cleanup_command(commands.pop(0), runner=runner, removed=removed)

    container_ids = _associated_container_ids(plan, runner=runner)
    if container_ids:
        _run_cleanup_command(
            ["docker", "rm", "-f", *container_ids],
            runner=runner,
            removed=removed,
        )

    for argv in commands:
        _run_cleanup_command(argv, runner=runner, removed=removed)

    ingress_root = desired_ingress_dir(plan.state_root)
    conf_dir = ingress_root / "conf.d"
    tls_dir = ingress_root / "tls"
    conf_dir.mkdir(parents=True, exist_ok=True)
    tls_dir.mkdir(parents=True, exist_ok=True)
    removed_nginx = False
    for path in plan.nginx_files:
        if path.exists():
            path.unlink()
            removed.append(f"removed {path}")
            removed_nginx = True
    pending = ingress_root / ".pending"
    pending.write_text(f"cleanup:{plan.organisation_id}/{plan.project_id}\n", encoding="utf-8")
    removed.append(f"staged host ingress removal: {', '.join(str(p) for p in plan.nginx_files)}")
    if removed_nginx:
        removed.append(f"updated host ingress staging in {ingress_root}")

    if plan.state_dir.exists():
        shutil.rmtree(plan.state_dir)
        removed.append(f"removed {plan.state_dir}")
    if plan.project_dir.exists():
        shutil.rmtree(plan.project_dir)
        removed.append(f"removed {plan.project_dir}")
    if plan.lock_path.exists():
        plan.lock_path.unlink()
        removed.append(f"removed {plan.lock_path}")

    projects_dir = plan.root / "projects"
    if not _remaining_projects(projects_dir) and plan.organisation_path.exists():
        plan.organisation_path.unlink()
        removed.append(f"removed {plan.organisation_path}")
    return removed

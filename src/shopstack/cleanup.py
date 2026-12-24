"""Planned, confirmed cleanup of a project's deployment resources."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from shopstack.config import LoadedConfiguration
from shopstack.infrastructure.errors import InfrastructureError
from shopstack.ingress import desired_ingress_dir
from shopstack.ingress.render import project_key
from shopstack.state import StateStore

CompletedProcess = subprocess.CompletedProcess[str]
Runner = Callable[[Sequence[str], dict[str, str]], CompletedProcess]


def _subprocess_runner(argv: Sequence[str], env: dict[str, str]) -> CompletedProcess:
    try:
        return subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
    except OSError as exc:
        return CompletedProcess(list(argv), 127, "", str(exc))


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
    env_file: Path | None
    volumes: list[str]
    image: str | None
    nginx_files: list[Path]
    state_dir: Path
    project_dir: Path
    lock_path: Path
    organisation_path: Path


def plan_cleanup(
    root: Path,
    loaded: LoadedConfiguration,
    *,
    state_root: Path | None = None,
) -> CleanupPlan:
    """Build a deterministic cleanup plan from configuration and recorded state."""
    root = Path(root)
    config = loaded.config
    state_root = Path(state_root) if state_root is not None else root / ".shopstack-state"
    store = StateStore(state_root)
    state = store.load(config.organisation_id, config.project_id)
    project_state_dir = store.project_dir(config.organisation_id, config.project_id)
    compose_path = project_state_dir / "compose.yaml"
    compose_file = compose_path if compose_path.is_file() else None

    key = project_key(config.organisation_id, config.project_id)
    ingress_root = desired_ingress_dir(state_root)
    nginx_files = [
        ingress_root / "conf.d" / f"{key}.conf",
        ingress_root / "tls" / f"{key}.crt",
        ingress_root / "tls" / f"{key}.key",
    ]
    image = None
    volumes: list[str] = []
    compose_project_name = f"{config.organisation_id}-{config.project_id}"
    if state is not None:
        compose_project_name = state.compose_project_name
        volumes = list(state.volumes)
        app = state.services.get("app")
        if app is not None:
            image = app.image

    project_dir = root / "projects" / config.project_id
    secrets_path = project_dir / "secrets.env"
    return CleanupPlan(
        project=f"{config.organisation_id}/{config.project_id}",
        organisation_id=config.organisation_id,
        project_id=config.project_id,
        root=root,
        state_root=state_root,
        compose_project_name=compose_project_name,
        compose_file=compose_file,
        env_file=secrets_path if secrets_path.is_file() else None,
        volumes=volumes,
        image=image,
        nginx_files=nginx_files,
        state_dir=project_state_dir,
        project_dir=project_dir,
        lock_path=root / "locks" / f"{config.project_id}.lock.json",
        organisation_path=root / "organisation.toml",
    )


def cleanup_commands(plan: CleanupPlan) -> list[list[str]]:
    """Return Docker commands needed to remove runtime resources."""
    commands: list[list[str]] = []
    if plan.compose_file is not None:
        argv = ["docker", "compose"]
        if plan.env_file is not None:
            argv.extend(["--env-file", str(plan.env_file)])
        argv.extend(
            [
                "-f",
                str(plan.compose_file),
                "-p",
                plan.compose_project_name,
                "down",
                "--volumes",
                "--remove-orphans",
            ]
        )
        commands.append(argv)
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


def execute_cleanup(
    plan: CleanupPlan,
    *,
    runner: Runner = _subprocess_runner,
) -> list[str]:
    """Execute a cleanup plan and return human-readable removal records."""
    removed: list[str] = []
    for argv in cleanup_commands(plan):
        result = runner(argv, dict(os.environ))
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            if argv[:3] == ["docker", "image", "rm"] and "No such image" in detail:
                continue
            command = " ".join(argv)
            raise InfrastructureError(
                f"cleanup command failed ({command}): {detail or 'command failed'}"
            )
        removed.append("command: " + " ".join(argv))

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

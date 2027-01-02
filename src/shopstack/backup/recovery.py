"""Apply a restored backup snapshot to a live deployment."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from shopstack.backup.errors import RestoreError
from shopstack.backup.live import (
    archive_filename,
    compose_exec_argv,
    database_restore_command,
)
from shopstack.backup.models import RecoveryPlan, VolumeRestoreItem
from shopstack.logging import log_command_finish, log_command_start
from shopstack.state.models import DeploymentState

CompletedProcess = subprocess.CompletedProcess[bytes]
InputSource = bytes | Path | None
Runner = Callable[[Sequence[str], dict[str, str], InputSource], CompletedProcess]

_VOLUME_RESTORE_SCRIPT = (
    "find /restore -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +; tar -xzf - -C /restore"
)
_VOLUME_CLEAR_SCRIPT = "find /restore -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +"


def _subprocess_runner(
    argv: Sequence[str],
    env: dict[str, str],
    input_data: InputSource,
) -> CompletedProcess:
    started = log_command_start(argv)
    try:
        if isinstance(input_data, Path):
            with input_data.open("rb") as handle:
                completed = subprocess.run(
                    list(argv),
                    stdin=handle,
                    capture_output=True,
                    check=False,
                    env=env,
                )
        elif input_data is not None:
            completed = subprocess.run(
                list(argv),
                input=input_data,
                capture_output=True,
                check=False,
                env=env,
            )
        else:
            completed = subprocess.run(
                list(argv),
                capture_output=True,
                check=False,
                env=env,
            )
    except OSError as exc:
        completed = CompletedProcess(
            list(argv),
            127,
            b"",
            str(exc).encode("utf-8", errors="replace"),
        )
    error = completed.stderr.decode("utf-8", errors="replace").strip() or None
    log_command_finish(
        argv,
        completed.returncode,
        started,
        error=error if completed.returncode != 0 else None,
    )
    return completed


def _find_staging_dir(restored_target: Path) -> Path:
    if not restored_target.is_dir():
        raise RestoreError(f"restored target directory does not exist: {restored_target}")
    candidates: list[Path] = []
    for path in restored_target.rglob("staging"):
        if not path.is_dir() or path.parent.name != "backup":
            continue
        if (path / "database.sql").is_file() or (path / "database.dump").is_file():
            candidates.append(path)
    if not candidates:
        raise RestoreError(
            "restored snapshot does not contain backup staging data "
            "(database dump and application volume archives)"
        )
    if len(candidates) > 1:
        raise RestoreError(
            "restored snapshot contains multiple backup staging directories; "
            "cannot choose one automatically"
        )
    return candidates[0]


def _volume_mapping(mapping: str) -> tuple[str, str]:
    parts = mapping.split(":", 2)
    if len(parts) < 2:
        raise RestoreError(f"invalid recorded volume mapping '{mapping}'")
    return parts[0], parts[1]


def _snapshot_app_volume_targets(restored_target: Path, project: str) -> set[str] | None:
    if "/" not in project:
        return None
    organisation_id, project_id = project.split("/", 1)
    state_file = restored_target / ".shopstack-state" / organisation_id / project_id / "state.json"
    if not state_file.is_file():
        return None
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    services = data.get("services")
    app = services.get("app") if isinstance(services, dict) else None
    mappings = app.get("volumes") if isinstance(app, dict) else None
    if not isinstance(mappings, list):
        return None
    targets: set[str] = set()
    for mapping in mappings:
        if not isinstance(mapping, str):
            continue
        parts = mapping.split(":", 2)
        if len(parts) >= 2:
            targets.add(parts[1])
    return targets


def build_recovery_plan(
    *,
    snapshot_id: str,
    project: str,
    restored_target: Path,
    state: DeploymentState,
    database_engine: str,
) -> RecoveryPlan:
    """Build a destructive plan to restore database and app volumes into a live stack."""
    restored_path = Path(restored_target)
    staging = _find_staging_dir(restored_path)
    dump_name = "database.sql" if database_engine in {"mariadb", "mysql"} else "database.dump"
    dump = staging / dump_name
    if not dump.is_file():
        raise RestoreError(f"restored snapshot is missing database dump: {dump_name}")

    app_service = state.services.get("app")
    if app_service is None:
        raise RestoreError("recorded deployment does not have an application service")

    snapshot_targets = _snapshot_app_volume_targets(restored_path, project)
    volumes: list[VolumeRestoreItem] = []
    for mapping in app_service.volumes:
        volume_name, volume_target = _volume_mapping(mapping)
        archive = staging / archive_filename(volume_target)
        if not archive.is_file():
            if snapshot_targets is not None and volume_target not in snapshot_targets:
                volumes.append(
                    VolumeRestoreItem(
                        target=volume_target,
                        volume=f"{state.compose_project_name}_{volume_name}",
                        archive=None,
                    )
                )
                continue
            raise RestoreError(
                f"restored snapshot is missing archive for {volume_target}: {archive.name}"
            )
        volumes.append(
            VolumeRestoreItem(
                target=volume_target,
                volume=f"{state.compose_project_name}_{volume_name}",
                archive=str(archive),
            )
        )

    return RecoveryPlan(
        snapshot_id=snapshot_id,
        project=project,
        database_engine=database_engine,
        database_dump=str(dump),
        volumes=volumes,
    )


@dataclass(frozen=True)
class LiveRecoveryService:
    """Stops the app, restores database and volumes, then recreates the app."""

    compose_file: Path
    project_name: str
    app_image: str
    env_file: Path | None = None
    runner: Runner = _subprocess_runner

    def _compose_argv(self, *args: str) -> list[str]:
        argv = ["docker", "compose"]
        if self.env_file is not None:
            argv.extend(["--env-file", str(self.env_file)])
        argv.extend(
            [
                "-f",
                str(self.compose_file),
                "-p",
                self.project_name,
                *args,
            ]
        )
        return argv

    def _run(
        self,
        argv: Sequence[str],
        *,
        input_data: InputSource = None,
        action: str,
    ) -> None:
        completed = self.runner(argv, dict(os.environ), input_data)
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", errors="replace").strip()
            raise RestoreError(f"{action}: {detail or 'command failed'}")

    def apply(
        self,
        plan: RecoveryPlan,
        *,
        approve: bool = False,
        confirm: Callable[[RecoveryPlan], bool] | None = None,
    ) -> None:
        if plan.destructive and not approve and not (confirm is not None and confirm(plan)):
            raise RestoreError(
                "live recovery is destructive and requires explicit confirmation; "
                "re-run with --approve after reviewing the plan"
            )

        self._run(
            self._compose_argv("stop", "app"),
            action="cannot stop application service",
        )
        self._run(
            self._compose_argv("up", "-d", "db"),
            action="cannot start database service",
        )
        self._run(
            compose_exec_argv(
                self.compose_file,
                self.project_name,
                "db",
                database_restore_command(plan.database_engine),
                env_file=self.env_file,
            ),
            input_data=Path(plan.database_dump),
            action="cannot restore database",
        )
        for item in plan.volumes:
            if item.archive is None:
                self._run(
                    [
                        "docker",
                        "run",
                        "--rm",
                        "-v",
                        f"{item.volume}:/restore",
                        "--entrypoint",
                        "sh",
                        self.app_image,
                        "-c",
                        _VOLUME_CLEAR_SCRIPT,
                    ],
                    action=f"cannot reset application volume {item.target}",
                )
                continue
            self._run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-i",
                    "-v",
                    f"{item.volume}:/restore",
                    "--entrypoint",
                    "sh",
                    self.app_image,
                    "-c",
                    _VOLUME_RESTORE_SCRIPT,
                ],
                input_data=Path(item.archive),
                action=f"cannot restore application volume {item.target}",
            )
        self._run(
            self._compose_argv("up", "-d", "--force-recreate", "app"),
            action="cannot restart application service",
        )

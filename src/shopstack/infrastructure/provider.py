"""Docker Compose infrastructure provider."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from shopstack.infrastructure.components import ObservedService, ObservedStack
from shopstack.infrastructure.errors import InfrastructureError, ObserveError
from shopstack.infrastructure.plan import ActionKind, Plan
from shopstack.logging import log_command_finish, log_command_start

CompletedProcess = subprocess.CompletedProcess[str]
Runner = Callable[[Sequence[str]], CompletedProcess]


def _subprocess_runner(argv: Sequence[str]) -> CompletedProcess:
    started = log_command_start(argv)
    try:
        completed = subprocess.run(list(argv), capture_output=True, text=True, check=False)
    except OSError as exc:
        completed = subprocess.CompletedProcess(list(argv), 127, "", str(exc))
    error = (completed.stderr or completed.stdout or "").strip() or None
    log_command_finish(
        argv,
        completed.returncode,
        started,
        error=error if completed.returncode != 0 else None,
    )
    return completed


def parse_ps_lines(output: str) -> list[dict[str, str]]:
    """Parse ``docker compose ps --format json`` line-oriented JSON output."""
    entries: list[dict[str, str]] = []
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            entries.append(
                {str(key): str(value) for key, value in data.items() if value is not None}
            )
    return entries


def apply_commands(
    compose_file: Path,
    project_name: str,
    plan: Plan,
    *,
    env_file: Path | None = None,
) -> list[list[str]]:
    """Translate a plan into ordered ``docker compose`` commands."""
    commands: list[list[str]] = []
    base = ["docker", "compose"]
    if env_file is not None:
        base.extend(["--env-file", str(env_file)])
    base.extend(["-f", str(compose_file), "-p", project_name])

    for action in plan.actions:
        if action.kind == ActionKind.NOOP:
            continue
        if action.kind == ActionKind.UNKNOWN:
            raise InfrastructureError(
                f"cannot apply: observed state for '{action.service}' is unknown"
            )
        if action.kind in (ActionKind.CREATE, ActionKind.UPDATE):
            commands.append([*base, "up", "-d", "--no-deps", action.service])
        elif action.kind == ActionKind.REPLACE:
            commands.append([*base, "up", "-d", "--no-deps", "--force-recreate", action.service])
        elif action.kind == ActionKind.DELETE:
            commands.append([*base, "rm", "-sf", action.service])

    return commands


@dataclass
class DockerComposeProvider:
    """Observes and applies infrastructure state through Docker Compose."""

    compose_file: Path
    project_name: str
    runner: Runner = _subprocess_runner
    env_file: Path | None = None

    def observe(self, *, all: bool = False) -> ObservedStack:
        argv: list[str] = [
            "docker",
            "compose",
            "-f",
            str(self.compose_file),
            "-p",
            self.project_name,
            "ps",
        ]
        if all:
            argv.append("--all")
        argv.extend(["--format", "json"])
        completed = self.runner(argv)
        if completed.returncode != 0:
            detail = (completed.stderr or "").strip() or "docker compose ps failed"
            raise ObserveError(f"cannot observe state: {detail}")

        services: dict[str, ObservedService] = {}
        for data in parse_ps_lines(completed.stdout):
            name = data.get("Service") or data.get("Name") or ""
            if not name:
                continue
            image = data.get("Image", "")
            state = data.get("State", "")
            container_id = data.get("ID") or data.get("Name") or ""

            config_digest: str | None = None
            if container_id:
                inspected = self.runner(
                    [
                        "docker",
                        "inspect",
                        "--format",
                        '{{ index .Config.Labels "shopstack.config-digest" }}',
                        container_id,
                    ]
                )
                if inspected.returncode == 0:
                    raw = inspected.stdout.strip()
                    if raw and raw != "<no value>":
                        config_digest = raw

            services[name] = ObservedService(
                name=name,
                image=image,
                config_digest=config_digest,
                state=state,
            )

        return ObservedStack(services=services)

    def verify_volumes(self, names: Sequence[str]) -> dict[str, bool]:
        """Return whether each named Docker volume exists."""
        result: dict[str, bool] = {}
        for name in names:
            completed = self.runner(["docker", "volume", "inspect", name])
            result[name] = completed.returncode == 0
        return result

    def verify_networks(self, names: Sequence[str]) -> dict[str, bool]:
        """Return whether each named Docker network exists."""
        result: dict[str, bool] = {}
        for name in names:
            completed = self.runner(["docker", "network", "inspect", name])
            result[name] = completed.returncode == 0
        return result

    def exec_readonly(self, service: str, command: Sequence[str]) -> str:
        """Run a read-only command inside a running service container."""
        argv: list[str] = [
            "docker",
            "compose",
            "-f",
            str(self.compose_file),
            "-p",
            self.project_name,
        ]
        if self.env_file is not None:
            argv.extend(["--env-file", str(self.env_file)])
        argv.extend(["exec", "-T", service, *command])
        completed = self.runner(argv)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip() or "command failed"
            raise InfrastructureError(
                f"cannot run inspection command in service '{service}': {detail}"
            )
        return completed.stdout

    def apply(self, plan: Plan) -> list[str]:
        """Apply a plan and return the commands that were executed."""
        results: list[str] = []
        for command in apply_commands(
            self.compose_file,
            self.project_name,
            plan,
            env_file=self.env_file,
        ):
            completed = self.runner(command)
            if completed.returncode != 0:
                detail = (completed.stderr or "").strip() or "command failed"
                raise InfrastructureError(f"apply failed ({' '.join(command)}): {detail}")
            results.append(" ".join(command))
        return results

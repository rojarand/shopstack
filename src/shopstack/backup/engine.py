"""Backup engine interface and Restic implementation."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol

from shopstack.backup.errors import BackupError, VerifyError
from shopstack.backup.models import SnapshotInfo
from shopstack.logging import log_command_finish, log_command_start

CompletedProcess = subprocess.CompletedProcess[str]
Runner = Callable[[Sequence[str], dict[str, str]], CompletedProcess]


def _subprocess_runner(argv: Sequence[str], env: dict[str, str]) -> CompletedProcess:
    started = log_command_start(argv)
    try:
        completed = subprocess.run(list(argv), capture_output=True, text=True, check=False, env=env)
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


class BackupEngine(Protocol):
    """A common backup engine (replaceable in tests)."""

    def init(self) -> None: ...

    def backup(self, paths: list[str], *, tags: list[str] | None = None) -> str: ...

    def snapshots(self) -> list[SnapshotInfo]: ...

    def check(self) -> None: ...

    def restore(self, snapshot_id: str, target: str) -> None: ...

    def forget(self, snapshot_id: str, *, keep_daily: int) -> None: ...


class ResticEngine:
    """Restic-backed backup engine."""

    def __init__(
        self,
        repository: str,
        *,
        restic_bin: str = "restic",
        password: str | None = None,
        options: Sequence[str] = (),
        environment: Mapping[str, str] | None = None,
        runner: Runner = _subprocess_runner,
    ) -> None:
        self.repository = repository
        self.restic_bin = restic_bin
        self.password = password
        self.options = list(options)
        self.environment = dict(environment or {})
        self._runner = runner

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        # RCLONE_VERSION is a build argument that rclone interprets as the
        # boolean --version flag when inherited by a child process.
        env.pop("RCLONE_VERSION", None)
        env.update(self.environment)
        if self.password is not None:
            env["RESTIC_PASSWORD"] = self.password
        return env

    def _restic(self, *args: str) -> CompletedProcess:
        return self._runner(
            [self.restic_bin, "-r", self.repository, *self.options, *args],
            self._env(),
        )

    def init(self) -> None:
        result = self._restic("init")
        if result.returncode != 0:
            detail = (result.stderr or "").strip() or "init failed"
            raise BackupError(f"cannot initialize backup repository: {detail}")

    def backup(self, paths: list[str], *, tags: list[str] | None = None) -> str:
        argv = ["backup", "--json"]
        if tags:
            argv.extend(["--tag", ",".join(tags)])
        argv.extend(paths)
        result = self._restic(*argv)
        if result.returncode != 0:
            detail = (result.stderr or "").strip() or "backup failed"
            raise BackupError(f"backup failed: {detail}")

        snapshot_id: str | None = None
        for line in result.stdout.splitlines():
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if data.get("message_type") == "summary":
                snapshot_id = data.get("snapshot_id")
        if snapshot_id is None:
            raise BackupError("backup did not report a snapshot id")
        return snapshot_id

    def snapshots(self) -> list[SnapshotInfo]:
        result = self._restic("snapshots", "--json")
        if result.returncode != 0:
            detail = (result.stderr or "").strip() or "snapshots failed"
            raise BackupError(f"cannot list snapshots: {detail}")
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise BackupError(f"cannot parse snapshots output: {exc}") from exc
        return [
            SnapshotInfo(
                id=item.get("id", ""),
                time=item.get("time", ""),
                hostname=item.get("hostname", ""),
                paths=list(item.get("paths", [])),
                tags=list(item.get("tags", [])),
            )
            for item in data
            if isinstance(item, dict)
        ]

    def check(self) -> None:
        result = self._restic("check", "--read-data")
        if result.returncode != 0:
            detail = (result.stderr or "").strip() or "check failed"
            raise VerifyError(f"backup verification failed: {detail}")

    def restore(self, snapshot_id: str, target: str) -> None:
        result = self._restic("restore", snapshot_id, "--target", target)
        if result.returncode != 0:
            detail = (result.stderr or "").strip() or "restore failed"
            raise BackupError(f"restore failed: {detail}")

    def forget(self, snapshot_id: str, *, keep_daily: int) -> None:
        result = self._restic("forget", snapshot_id, "--keep-daily", str(keep_daily), "--prune")
        if result.returncode != 0:
            detail = (result.stderr or "").strip() or "forget failed"
            raise BackupError(f"retention pruning failed: {detail}")

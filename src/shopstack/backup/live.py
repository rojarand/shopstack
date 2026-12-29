"""Collection of live database and application data for backups."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from shopstack.backup.errors import BackupError
from shopstack.logging import log_command_finish, log_command_start

CompletedProcess = subprocess.CompletedProcess[bytes]
Runner = Callable[[Sequence[str], dict[str, str]], CompletedProcess]


def _subprocess_runner(argv: Sequence[str], env: dict[str, str]) -> CompletedProcess:
    started = log_command_start(argv)
    try:
        completed = subprocess.run(
            list(argv),
            capture_output=True,
            check=False,
            env=env,
        )
    except OSError as exc:
        completed = CompletedProcess(list(argv), 127, b"", str(exc).encode("utf-8"))
    error = completed.stderr.decode("utf-8", errors="replace").strip() or None
    log_command_finish(
        argv,
        completed.returncode,
        started,
        error=error if completed.returncode != 0 else None,
    )
    return completed


def compose_exec_argv(
    compose_file: Path,
    project_name: str,
    service: str,
    command: Sequence[str],
    *,
    env_file: Path | None = None,
) -> list[str]:
    """Build a deterministic `docker compose exec` command."""
    argv = ["docker", "compose"]
    if env_file is not None:
        argv.extend(["--env-file", str(env_file)])
    argv.extend(
        [
            "-f",
            str(compose_file),
            "-p",
            project_name,
            "exec",
            "-T",
            service,
            *command,
        ]
    )
    return argv


def database_dump_command(engine: str) -> list[str]:
    """Return the in-container command producing a consistent SQL dump on stdout."""
    if engine == "mariadb":
        return [
            "sh",
            "-c",
            "exec mariadb-dump --single-transaction --routines --triggers "
            '-uroot -p"$MARIADB_ROOT_PASSWORD" "$MARIADB_DATABASE"',
        ]
    if engine == "mysql":
        return [
            "sh",
            "-c",
            "exec mysqldump --single-transaction --routines --triggers "
            '-uroot -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"',
        ]
    if engine == "postgresql":
        return [
            "sh",
            "-c",
            'export PGPASSWORD="$POSTGRES_PASSWORD"; '
            'exec pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"',
        ]
    raise BackupError(f"unsupported database engine for backup dump: '{engine}'")


def database_restore_command(engine: str) -> list[str]:
    """Return the in-container command consuming a SQL dump on stdin."""
    if engine == "mariadb":
        return [
            "sh",
            "-c",
            (
                "set -eu; "
                'export MYSQL_PWD="$MARIADB_ROOT_PASSWORD"; '
                'mariadb -uroot -e "DROP DATABASE IF EXISTS \\`$MARIADB_DATABASE\\`; '
                "CREATE DATABASE \\`$MARIADB_DATABASE\\` CHARACTER SET utf8mb4 "
                'COLLATE utf8mb4_unicode_ci;"; '
                'exec mariadb -uroot "$MARIADB_DATABASE"'
            ),
        ]
    if engine == "mysql":
        return [
            "sh",
            "-c",
            (
                "set -eu; "
                'export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"; '
                'mysql -uroot -e "DROP DATABASE IF EXISTS \\`$MYSQL_DATABASE\\`; '
                "CREATE DATABASE \\`$MYSQL_DATABASE\\` CHARACTER SET utf8mb4 "
                'COLLATE utf8mb4_unicode_ci;"; '
                'exec mysql -uroot "$MYSQL_DATABASE"'
            ),
        ]
    if engine == "postgresql":
        return [
            "sh",
            "-c",
            (
                "set -eu; "
                'export PGPASSWORD="$POSTGRES_PASSWORD"; '
                'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres '
                '-c "DROP DATABASE IF EXISTS \\"$POSTGRES_DB\\" WITH (FORCE);" '
                '-c "CREATE DATABASE \\"$POSTGRES_DB\\";"; '
                'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
            ),
        ]
    raise BackupError(f"unsupported database engine for backup restore: '{engine}'")


def _dump_filename(engine: str) -> str:
    return "database.sql" if engine in {"mariadb", "mysql"} else "database.dump"


def _volume_target(volume_mapping: str) -> str:
    parts = volume_mapping.split(":", 2)
    if len(parts) < 2:
        raise BackupError(f"invalid recorded volume mapping '{volume_mapping}'")
    return parts[1]


def archive_filename(target: str) -> str:
    safe = target.strip("/").replace("/", "_") or "root"
    return f"app-{safe}.tar.gz"


@dataclass(frozen=True)
class LiveDataCollector:
    """Collects database dumps and persistent application data from a live stack."""

    compose_file: Path
    project_name: str
    env_file: Path | None = None
    runner: Runner = _subprocess_runner

    def _exec(self, service: str, command: Sequence[str]) -> bytes:
        argv = compose_exec_argv(
            self.compose_file,
            self.project_name,
            service,
            command,
            env_file=self.env_file,
        )
        result = self.runner(argv, dict(os.environ))
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise BackupError(
                f"live data collection failed for service '{service}': {detail or 'command failed'}"
            )
        return result.stdout

    def dump_database(self, engine: str, destination_dir: Path) -> Path:
        """Write a database dump into ``destination_dir`` and return its path."""
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / _dump_filename(engine)
        content = self._exec("db", database_dump_command(engine))
        destination.write_bytes(content)
        os.chmod(destination, 0o600)
        return destination

    def archive_app_volumes(
        self,
        volumes: Sequence[str],
        destination_dir: Path,
    ) -> list[Path]:
        """Archive each recorded application volume target and return archive paths."""
        destination_dir.mkdir(parents=True, exist_ok=True)
        archives: list[Path] = []
        for volume in volumes:
            target = _volume_target(volume)
            archive = destination_dir / archive_filename(target)
            content = self._exec("app", ["tar", "-czf", "-", "-C", target, "."])
            archive.write_bytes(content)
            os.chmod(archive, 0o600)
            archives.append(archive)
        return archives

    def collect(
        self,
        *,
        engine: str,
        app_volumes: Sequence[str],
        destination_dir: Path,
    ) -> list[Path]:
        """Collect database and application data into ``destination_dir``."""
        paths = [self.dump_database(engine, destination_dir)]
        paths.extend(self.archive_app_volumes(app_volumes, destination_dir))
        return paths

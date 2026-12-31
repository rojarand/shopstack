from __future__ import annotations

import base64
import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from shopstack.backup import (
    BackupError,
    BackupService,
    LiveDataCollector,
    ResticEngine,
    RestoreError,
    RestoreService,
    SnapshotInfo,
    build_manifest,
    compose_exec_argv,
    database_dump_command,
    destination_repository_url,
    load_manifest,
    repository_url,
    serialize_manifest,
    write_manifest,
)


class _FakeEngine:
    def __init__(self) -> None:
        self.snapshot_id = "snap-1"
        self.calls: list[object] = []

    def init(self) -> None:
        self.calls.append("init")

    def backup(self, paths: list[str], *, tags: list[str] | None = None) -> str:
        self.calls.append(("backup", paths, tags))
        return self.snapshot_id

    def snapshots(self) -> list[SnapshotInfo]:
        return [SnapshotInfo(id=self.snapshot_id, time="2026-01-01T00:00:00Z")]

    def check(self) -> None:
        self.calls.append("check")

    def restore(self, snapshot_id: str, target: str) -> None:
        self.calls.append(("restore", snapshot_id, target))

    def forget(self, snapshot_id: str, *, keep_daily: int) -> None:
        self.calls.append(("forget", snapshot_id, keep_daily))


def test_repository_url_construction() -> None:
    assert repository_url("local", path="/tmp/repo") == "/tmp/repo"
    assert repository_url("sftp", user="u", host="h", path="/p") == "sftp:u@h:/p"
    assert repository_url("google-drive", remote="gdrive", path="backup") == "rclone:gdrive:backup"


def test_manifest_round_trip(tmp_path: Path) -> None:
    manifest = build_manifest(
        project="org/shop",
        snapshot_id="snap-1",
        repository="/tmp/repo",
        created_at="2026-01-01T00:00:00+00:00",
        lock_sha256="sha256:" + "a" * 64,
        config_revision="rev",
        components={"prestashop": "8.2.0"},
        datasets=["db", "files"],
    )

    path = write_manifest(manifest, tmp_path)

    loaded = load_manifest(path)
    assert loaded == manifest
    assert serialize_manifest(manifest) == serialize_manifest(loaded)


def test_backup_service_create(tmp_path: Path) -> None:
    engine = _FakeEngine()
    service = BackupService(engine)

    manifest = service.create(
        project="org/shop",
        paths=["/data"],
        repository="/tmp/repo",
        lock_sha256="sha256:" + "a" * 64,
        components={"prestashop": "8.2.0"},
        datasets=["db"],
        created_at="2026-01-01T00:00:00+00:00",
    )

    assert manifest.snapshot_id == "snap-1"
    assert manifest.components == {"prestashop": "8.2.0"}
    assert engine.calls[0] == ("backup", ["/data"], None)


def test_restore_requires_confirmation(tmp_path: Path) -> None:
    engine = _FakeEngine()
    service = RestoreService(engine)
    (tmp_path / "marker").write_text("x", encoding="utf-8")

    with pytest.raises(RestoreError, match="requires explicit confirmation"):
        service.restore("snap-1", str(tmp_path))

    provenance = service.restore("snap-1", str(tmp_path), approve=True)
    assert provenance.verified is True
    assert "check" in engine.calls
    assert ("restore", "snap-1", str(tmp_path)) in engine.calls


def test_restore_verifies_before_restoring(tmp_path: Path) -> None:
    engine = _FakeEngine()
    service = RestoreService(engine)

    with pytest.raises(RestoreError):
        service.restore("snap-1", str(tmp_path), approve=False)

    assert engine.calls[0] == "check"


def test_restic_engine_parses_snapshot_id() -> None:
    output = (
        '{"message_type":"status"}\n'
        '{"message_type":"summary","snapshot_id":"abc123","total_files_processed":1}\n'
    )

    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 0, output, "")

    engine = ResticEngine("/tmp/repo", runner=runner)

    assert engine.backup(["/data"]) == "abc123"


def test_restic_engine_parses_snapshots() -> None:
    output = json.dumps([{"id": "snap-1", "time": "2026-01-01T00:00:00Z", "paths": ["/data"]}])

    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 0, output, "")

    engine = ResticEngine("/tmp/repo", runner=runner)

    snapshots = engine.snapshots()
    assert snapshots[0].id == "snap-1"
    assert snapshots[0].paths == ["/data"]


def test_restic_engine_raises_on_check_failure() -> None:
    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 1, "", "check failed")

    engine = ResticEngine("/tmp/repo", runner=runner)

    with pytest.raises(Exception, match="verification failed"):
        engine.check()


def test_compose_exec_argv_includes_env_file() -> None:
    argv = compose_exec_argv(
        Path("/tmp/compose.yaml"),
        "org-shop",
        "db",
        ["true"],
        env_file=Path("/tmp/secrets.env"),
    )

    assert argv[:6] == [
        "docker",
        "compose",
        "--env-file",
        "/tmp/secrets.env",
        "-f",
        "/tmp/compose.yaml",
    ]
    assert argv[-4:] == ["exec", "-T", "db", "true"]


def test_database_dump_commands_are_engine_specific() -> None:
    mariadb = " ".join(database_dump_command("mariadb"))
    mysql = " ".join(database_dump_command("mysql"))
    postgres = " ".join(database_dump_command("postgresql"))

    assert "mariadb-dump" in mariadb
    assert "MARIADB_ROOT_PASSWORD" in mariadb
    assert "mysqldump" in mysql
    assert "pg_dump" in postgres


def test_live_data_collector_writes_database_and_app_archives(tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[bytes]:
        calls.append(list(argv))
        if "db" in argv:
            return subprocess.CompletedProcess(list(argv), 0, b"SQL DUMP", b"")
        return subprocess.CompletedProcess(list(argv), 0, b"TAR DATA", b"")

    collector = LiveDataCollector(
        tmp_path / "compose.yaml",
        "org-shop",
        env_file=tmp_path / "secrets.env",
        runner=runner,
    )
    destination = tmp_path / "staging"

    paths = collector.collect(
        engine="mariadb",
        app_volumes=[
            "shopstack-shop-app-var-data:/var/www/html/var",
            "shopstack-shop-app-img-data:/var/www/html/img",
        ],
        destination_dir=destination,
    )

    assert [path.name for path in paths] == [
        "database.sql",
        "app-var_www_html_var.tar.gz",
        "app-var_www_html_img.tar.gz",
    ]
    assert (destination / "database.sql").read_bytes() == b"SQL DUMP"
    assert (destination / "database.sql").stat().st_mode & 0o777 == 0o600
    assert (destination / "app-var_www_html_var.tar.gz").read_bytes() == b"TAR DATA"
    assert "--env-file" in calls[0]
    db_exec_index = calls[0].index("exec")
    assert calls[0][db_exec_index : db_exec_index + 4] == ["exec", "-T", "db", "sh"]
    app_exec_index = calls[1].index("exec")
    assert calls[1][app_exec_index : app_exec_index + 10] == [
        "exec",
        "-T",
        "app",
        "tar",
        "-czf",
        "-",
        "-C",
        "/var/www/html/var",
        ".",
    ]


def test_live_data_collector_reports_command_failure(tmp_path: Path) -> None:
    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(list(argv), 1, b"", b"dump failed")

    collector = LiveDataCollector(tmp_path / "compose.yaml", "org-shop", runner=runner)

    with pytest.raises(BackupError, match="dump failed"):
        collector.dump_database("mariadb", tmp_path / "staging")

    with pytest.raises(BackupError, match="unsupported database engine"):
        database_dump_command("sqlite")


def test_destination_repository_url_builds_from_configuration() -> None:
    from shopstack.config.models import BackupDestinationSettings

    sftp = BackupDestinationSettings(
        name="remote",
        type="sftp",
        user="backup",
        host="backup.example.com",
        path="/srv/backups/shop",
        required_secrets=["BACKUP_KEY"],
    )
    drive = BackupDestinationSettings(
        name="cloud",
        type="google-drive",
        remote="gdrive",
        path="shopstack/shop",
        required_secrets=["BACKUP_KEY"],
    )

    assert destination_repository_url(sftp) == "sftp:backup@backup.example.com:/srv/backups/shop"
    assert destination_repository_url(drive) == "rclone:gdrive:shopstack/shop"


def test_cli_backup_create_resolves_configured_destination(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from shopstack.cli import main
    from shopstack.versioning import resolve_lock, write_lock
    from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config

    write_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "BACKUP_KEY"
purpose = "Backup encryption"

[settings.backup]
enabled = true
schedule = "0 2 * * *"

[[settings.backup.destinations]]
name = "remote"
type = "sftp"
user = "backup"
host = "backup.example.com"
path = "/srv/backups/shop"
required_secrets = ["BACKUP_KEY"]
""",
        encoding="utf-8",
    )

    from shopstack.config import load_configuration

    config = load_configuration(tmp_path, project_id="shop")[0].config
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    lock_path = tmp_path / "locks" / "shop.lock.json"
    write_lock(lock, lock_path)
    restic = tmp_path / "fake-restic"
    restic.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' \'{"message_type":"summary","snapshot_id":"snap-1"}\'\n',
        encoding="utf-8",
    )
    restic.chmod(0o755)

    assert (
        main(
            [
                "backup",
                "create",
                str(tmp_path),
                "--project",
                "shop",
                "--lock",
                str(lock_path),
                "--restic-bin",
                str(restic),
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert "destination: remote" in captured.out
    assert "backup created: snap-1" in captured.out
    assert (
        tmp_path / ".shopstack-state" / "org" / "shop" / "backup" / "backup-manifest.json"
    ).is_file()


def test_cli_scheduled_backup_runs_due_project_once(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from shopstack.cli import main
    from shopstack.config import load_configuration
    from shopstack.versioning import resolve_lock, write_lock
    from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config

    write_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "BACKUP_KEY"
purpose = "Backup encryption"

[settings.backup]
enabled = true
schedule = "0 2 * * *"
timezone = "UTC"

[[settings.backup.destinations]]
name = "remote"
type = "sftp"
user = "backup"
host = "backup.example.com"
path = "/srv/backups/shop"
required_secrets = ["BACKUP_KEY"]
""",
        encoding="utf-8",
    )
    config = load_configuration(tmp_path, project_id="shop")[0].config
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    write_lock(lock, tmp_path / "locks" / "shop.lock.json")
    restic = tmp_path / "fake-restic"
    restic.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' "
        '\'{"message_type":"summary","snapshot_id":"snap-scheduled"}\'\n',
        encoding="utf-8",
    )
    restic.chmod(0o755)

    args = [
        "backup",
        "run-scheduled",
        str(tmp_path),
        "--restic-bin",
        str(restic),
        "--now",
        "2026-01-01T02:00:00Z",
    ]
    assert main(args) == 0
    captured = capsys.readouterr()
    assert "scheduled backup: org/shop -> remote: snap-scheduled" in captured.out
    assert (
        tmp_path / ".shopstack-state" / "org" / "shop" / "backup" / "backup-manifest.json"
    ).is_file()
    schedule_state = tmp_path / ".shopstack-state" / "org" / "shop" / "backup" / "schedule.json"
    assert "2026-01-01T02:00+00:00" in schedule_state.read_text(encoding="utf-8")

    assert main(args) == 0
    assert capsys.readouterr().out == ""

    assert (
        main(
            [
                "backup",
                "run-scheduled",
                str(tmp_path),
                "--restic-bin",
                str(restic),
                "--now",
                "2026-01-01T09:00:00Z",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out == ""


def test_cli_backup_init_uses_configured_destination(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from shopstack.cli import main
    from shopstack.config import load_configuration
    from tests.support import write_config

    write_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "BACKUP_KEY"
purpose = "Backup encryption"

[settings.backup]
enabled = true
schedule = "0 2 * * *"
timezone = "UTC"

[[settings.backup.destinations]]
name = "remote"
type = "sftp"
user = "backup"
host = "backup.example.com"
path = "/srv/backups/shop"
required_secrets = ["BACKUP_KEY"]
""",
        encoding="utf-8",
    )
    load_configuration(tmp_path, project_id="shop")
    restic = tmp_path / "fake-restic"
    restic.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    restic.chmod(0o755)

    assert (
        main(
            [
                "backup",
                "init",
                str(tmp_path),
                "--project",
                "shop",
                "--destination",
                "remote",
                "--restic-bin",
                str(restic),
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "destination: remote" in captured.out
    assert (
        "initialized repository: sftp:backup@backup.example.com:/srv/backups/shop" in captured.out
    )


def _sftp_backup_config(tmp_path: Path) -> None:
    import base64

    from tests.support import write_config

    write_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "RESTIC_PASSWORD"
purpose = "Backup encryption"

[[secrets]]
name = "BACKUP_SFTP_PRIVATE_KEY"
purpose = "SFTP SSH key"

[settings.backup]
enabled = true
schedule = "0 2 * * *"
timezone = "UTC"

[[settings.backup.destinations]]
name = "remote"
type = "sftp"
user = "backup"
host = "backup.example.test"
path = "/srv/backups/shop"
required_secrets = ["RESTIC_PASSWORD", "BACKUP_SFTP_PRIVATE_KEY"]
""",
        encoding="utf-8",
    )
    key = base64.b64encode(
        b"-----BEGIN OPENSSH PRIVATE KEY-----\nFAKEKEY\n-----END OPENSSH PRIVATE KEY-----\n"
    ).decode("ascii")
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text(
        f"RESTIC_PASSWORD=repo-secret\nBACKUP_SFTP_PRIVATE_KEY={key}\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)


def test_cli_sftp_snapshots_and_verify_use_project_secrets_and_key(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from shopstack.cli import main

    _sftp_backup_config(tmp_path)
    capture = tmp_path / "restic-capture.txt"
    restic = tmp_path / "fake-restic"
    restic.write_text(
        "#!/bin/sh\n"
        "{\n"
        '  printf "env=%s\\n" "${RESTIC_PASSWORD:-}"\n'
        '  printf "args="\n'
        '  for arg in "$@"; do printf "[%s]" "$arg"; done\n'
        '  printf "\\n"\n'
        f"}} > {capture}\n"
        "printf '[]\\n'\n",
        encoding="utf-8",
    )
    restic.chmod(0o755)

    assert (
        main(
            [
                "backup",
                "snapshots",
                str(tmp_path),
                "--project",
                "shop",
                "--destination",
                "remote",
                "--restic-bin",
                str(restic),
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "snapshots: 0" in captured.out
    restic_call = capture.read_text(encoding="utf-8")
    assert "env=repo-secret" in restic_call
    assert "sftp:backup@backup.example.test:/srv/backups/shop" in restic_call
    assert "sftp.args=-i " in restic_call
    assert "IdentitiesOnly=yes" in restic_call
    assert "StrictHostKeyChecking=accept-new" in restic_call

    assert (
        main(
            [
                "backup",
                "verify",
                str(tmp_path),
                "--project",
                "shop",
                "--destination",
                "remote",
                "--restic-bin",
                str(restic),
            ]
        )
        == 0
    )
    assert "backup verified" in capsys.readouterr().out


def test_cli_restore_with_project_context_uses_secret_password(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from shopstack.cli import main
    from tests.support import write_config

    write_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "RESTIC_PASSWORD"
purpose = "Backup encryption"
""",
        encoding="utf-8",
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    secrets_path.write_text("RESTIC_PASSWORD=restore-secret\n", encoding="utf-8")
    secrets_path.chmod(0o600)
    capture = tmp_path / "restore-env.txt"
    restic = tmp_path / "fake-restic"
    restic.write_text(
        "#!/bin/sh\n"
        f'printf "%s" "${{RESTIC_PASSWORD:-}}" > {capture}\n'
        'case "$*" in\n'
        '  *" snapshots --json"*) printf \'[{"id":"snap-1","time":"t","hostname":"h"}]\' ;;\n'
        '  *" restore "*) \n'
        '    prev=""\n'
        '    for arg in "$@"; do\n'
        '      if [ "$prev" = "--target" ]; then\n'
        '        mkdir -p "$arg"\n'
        '        printf ok > "$arg/restored.txt"\n'
        "      fi\n"
        '      prev="$arg"\n'
        "    done\n"
        "    ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    restic.chmod(0o755)
    target = tmp_path / "restored"

    assert (
        main(
            [
                "restore",
                str(tmp_path),
                "--project",
                "shop",
                "--repository",
                "/tmp/repo",
                "--snapshot",
                "snap-1",
                "--target",
                str(target),
                "--approve",
                "--restic-bin",
                str(restic),
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert "verified=True" in captured.out
    assert capture.read_text(encoding="utf-8") == "restore-secret"
    assert (target / "restored.txt").read_text(encoding="utf-8") == "ok"


def test_cli_backup_create_stores_in_all_configured_destinations(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from shopstack.cli import main
    from shopstack.config import load_configuration
    from shopstack.versioning import resolve_lock, write_lock
    from tests.support import TEST_NGINX_VERSION, fixture_catalog

    _sftp_backup_config(tmp_path)
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    project_path.write_text(
        project_path.read_text(encoding="utf-8")
        + """
[[secrets]]
name = "GOOGLE_DRIVE_CREDENTIALS"
purpose = "Google Drive rclone credentials"

[[settings.backup.destinations]]
name = "google-drive"
type = "google-drive"
remote = "gdrive"
path = "shopstack/shop"
required_secrets = ["RESTIC_PASSWORD", "GOOGLE_DRIVE_CREDENTIALS"]
""",
        encoding="utf-8",
    )
    secrets_path = tmp_path / "projects" / "shop" / "secrets.env"
    rclone_config = base64.b64encode(b"[gdrive]\ntype = drive\n").decode("ascii")
    secrets_path.write_text(
        secrets_path.read_text(encoding="utf-8") + f"GOOGLE_DRIVE_CREDENTIALS={rclone_config}\n",
        encoding="utf-8",
    )
    secrets_path.chmod(0o600)
    config = load_configuration(tmp_path, project_id="shop")[0].config
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    lock_path = tmp_path / "locks" / "shop.lock.json"
    write_lock(lock, lock_path)
    capture = tmp_path / "restic-args.txt"
    restic = tmp_path / "fake-restic"
    restic.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$*" >> {capture}\n'
        'printf \'{"message_type":"summary","snapshot_id":"snap-1"}\\n\'\n',
        encoding="utf-8",
    )
    restic.chmod(0o755)

    assert (
        main(
            [
                "backup",
                "create",
                str(tmp_path),
                "--project",
                "shop",
                "--lock",
                str(lock_path),
                "--restic-bin",
                str(restic),
            ]
        )
        == 0
    )

    calls = capture.read_text(encoding="utf-8").splitlines()
    assert len(calls) == 2
    assert any("sftp:backup@backup.example.test:/srv/backups/shop" in call for call in calls)
    assert any("rclone:gdrive:shopstack/shop" in call for call in calls)
    backup_dir = tmp_path / ".shopstack-state" / "org" / "shop" / "backup"
    assert (backup_dir / "backup-manifest-remote.json").is_file()
    assert (backup_dir / "backup-manifest-google-drive.json").is_file()
    captured = capsys.readouterr()
    assert "destination: remote" in captured.out
    assert "destination: google-drive" in captured.out


def test_restic_engine_removes_rclone_version_from_child_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RCLONE_VERSION", "1.76.1")
    monkeypatch.setenv("RCLONE_CONFIG", "/tmp/rclone.conf")
    captured: dict[str, str] = {}

    def runner(argv: Sequence[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        captured.update(env)
        return subprocess.CompletedProcess([], 0, "[]", "")

    engine = ResticEngine("/tmp/repo", runner=runner)
    assert engine.snapshots() == []
    assert "RCLONE_VERSION" not in captured
    assert captured["RCLONE_CONFIG"] == "/tmp/rclone.conf"

from __future__ import annotations

import json
import shlex
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from shopstack.backup import (
    LiveRecoveryService,
    RecoveryPlan,
    RestoreError,
    VolumeRestoreItem,
    archive_filename,
    build_recovery_plan,
    database_restore_command,
)
from shopstack.backup.recovery import InputSource
from shopstack.cli import main
from shopstack.state import DeploymentState, RecordedService, StateStore
from shopstack.versioning import resolve_lock, write_lock
from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config


def _state(tmp_path: Path) -> DeploymentState:
    return DeploymentState(
        project="org/shop",
        compose_project_name="org-shop",
        platform="linux/amd64",
        shopstack_version="0.1.0",
        config_revision="rev",
        lock_sha256="sha256:" + "a" * 64,
        applied_at="2026-01-01T00:00:00+00:00",
        services={
            "app": RecordedService(
                name="app",
                image="shopstack-app-org-shop:8.2.0",
                config_digest="sha256:" + "b" * 64,
                stateful=True,
                volumes=[
                    "shopstack-shop-app-config-data:/var/www/html/app/config",
                    "shopstack-shop-app-var-data:/var/www/html/var",
                ],
            )
        },
        volumes=[
            "org-shop_shopstack-shop-app-config-data",
            "org-shop_shopstack-shop-app-var-data",
        ],
        networks=[],
    )


def test_database_restore_commands_are_engine_specific() -> None:
    mariadb = " ".join(database_restore_command("mariadb"))
    mysql = " ".join(database_restore_command("mysql"))
    postgres = " ".join(database_restore_command("postgresql"))

    assert "DROP DATABASE" in mariadb
    assert "MARIADB_ROOT_PASSWORD" in mariadb
    assert "mysql -uroot" in mysql
    assert "psql" in postgres
    assert "POSTGRES_PASSWORD" in postgres
    with pytest.raises(Exception, match="unsupported database engine"):
        database_restore_command("sqlite")


def test_build_recovery_plan_maps_staging_and_volumes(tmp_path: Path) -> None:
    restored = tmp_path / "restored"
    staging = restored / ".shopstack-state" / "org" / "shop" / "backup" / "staging"
    staging.mkdir(parents=True)
    (staging / "database.sql").write_text("SQL\n", encoding="utf-8")
    for target in ("/var/www/html/app/config", "/var/www/html/var"):
        (staging / archive_filename(target)).write_text("ARCHIVE\n", encoding="utf-8")

    plan = build_recovery_plan(
        snapshot_id="snap-1",
        project="org/shop",
        restored_target=restored,
        state=_state(tmp_path),
        database_engine="mariadb",
    )

    assert plan.database_dump == str(staging / "database.sql")
    assert [(item.target, item.volume) for item in plan.volumes] == [
        (
            "/var/www/html/app/config",
            "org-shop_shopstack-shop-app-config-data",
        ),
        ("/var/www/html/var", "org-shop_shopstack-shop-app-var-data"),
    ]
    assert all(item.archive is not None and Path(item.archive).is_file() for item in plan.volumes)


def test_build_recovery_plan_reports_missing_archive(tmp_path: Path) -> None:
    restored = tmp_path / "restored"
    staging = restored / ".shopstack-state" / "org" / "shop" / "backup" / "staging"
    staging.mkdir(parents=True)
    (staging / "database.sql").write_text("SQL\n", encoding="utf-8")

    with pytest.raises(RestoreError, match="missing archive"):
        build_recovery_plan(
            snapshot_id="snap-1",
            project="org/shop",
            restored_target=restored,
            state=_state(tmp_path),
            database_engine="mariadb",
        )


def test_live_recovery_service_requires_confirmation(tmp_path: Path) -> None:
    dump = tmp_path / "database.sql"
    dump.write_text("SQL\n", encoding="utf-8")
    plan = RecoveryPlan(
        snapshot_id="snap-1",
        project="org/shop",
        database_engine="mariadb",
        database_dump=str(dump),
    )
    service = LiveRecoveryService(
        tmp_path / "compose.yaml",
        "org-shop",
        "shopstack-app-org-shop:8.2.0",
        runner=lambda _argv, _env, _input: subprocess.CompletedProcess([], 0, b"", b""),
    )

    with pytest.raises(RestoreError, match="requires explicit confirmation"):
        service.apply(plan)


def test_live_recovery_service_restores_database_and_volumes(tmp_path: Path) -> None:
    dump = tmp_path / "database.sql"
    dump.write_text("SQL\n", encoding="utf-8")
    archive = tmp_path / "archive.tar.gz"
    archive.write_text("ARCHIVE\n", encoding="utf-8")
    plan = RecoveryPlan(
        snapshot_id="snap-1",
        project="org/shop",
        database_engine="mariadb",
        database_dump=str(dump),
        volumes=[
            VolumeRestoreItem(
                target="/var/www/html/var",
                volume="org-shop_shopstack-shop-app-var-data",
                archive=str(archive),
            )
        ],
    )
    calls: list[tuple[list[str], InputSource]] = []

    def runner(
        argv: Sequence[str],
        _env: dict[str, str],
        input_data: InputSource,
    ) -> subprocess.CompletedProcess[bytes]:
        calls.append((list(argv), input_data))
        return subprocess.CompletedProcess(list(argv), 0, b"", b"")

    service = LiveRecoveryService(
        tmp_path / "compose.yaml",
        "org-shop",
        "shopstack-app-org-shop:8.2.0",
        env_file=tmp_path / "secrets.env",
        runner=runner,
    )

    service.apply(plan, approve=True)

    assert len(calls) == 5
    assert calls[0][0][-2:] == ["stop", "app"]
    assert calls[1][0][-3:] == ["up", "-d", "db"]
    assert calls[2][0][-2:] == ["-c", database_restore_command("mariadb")[-1]]
    assert calls[2][0][calls[2][0].index("exec") : calls[2][0].index("exec") + 4] == [
        "exec",
        "-T",
        "db",
        "sh",
    ]
    assert "--env-file" in calls[2][0]
    assert calls[2][1] == dump
    assert calls[3][0][:4] == ["docker", "run", "--rm", "-i"]
    assert "org-shop_shopstack-shop-app-var-data:/restore" in calls[3][0]
    assert calls[3][1] == archive
    assert calls[4][0][-4:] == ["up", "-d", "--force-recreate", "app"]


def test_cli_restore_apply_uses_snapshot_lock_and_live_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_config(tmp_path)
    root = tmp_path
    from shopstack.config import load_configuration

    config = load_configuration(root, project_id="shop")[0].config
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    write_lock(lock, root / "locks" / "shop.lock.json")
    StateStore(root / ".shopstack-state").save(
        "org",
        "shop",
        _state(root),
        "services: {}\n",
    )
    target = tmp_path / "restored"
    restored_locks = target / "locks"
    staging = target / ".shopstack-state" / "org" / "shop" / "backup" / "staging"
    restic = tmp_path / "fake-restic"
    var_archive = shlex.quote(str(staging / archive_filename("/var/www/html/var")))
    config_archive = shlex.quote(str(staging / archive_filename("/var/www/html/app/config")))
    restic.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *" snapshots --json"*) printf \'[{"id":"snap-1","time":"t","hostname":"h"}]\' ;;\n'
        '  *" check --read-data"*) exit 0 ;;\n'
        '  *" restore "*)\n'
        f"    mkdir -p {shlex.quote(str(staging))}\n"
        f"    mkdir -p {shlex.quote(str(restored_locks))}\n"
        f"    printf SQL > {shlex.quote(str(staging / 'database.sql'))}\n"
        f"    printf ARCH > {var_archive}\n"
        f"    printf ARCH > {config_archive}\n"
        f"    printf restored > {shlex.quote(str(target / 'marker'))}\n"
        f"    cp {shlex.quote(str(root / 'locks' / 'shop.lock.json'))} "
        f"{shlex.quote(str(restored_locks / 'shop.lock.json'))}\n"
        "    ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    restic.chmod(0o755)
    applied: list[tuple[RecoveryPlan, bool]] = []

    class _FakeRecoveryService:
        def __init__(
            self,
            _compose_file: Path,
            _project_name: str,
            _app_image: str,
            *,
            env_file: Path | None = None,
        ) -> None:
            self.env_file = env_file

        def apply(
            self,
            plan: RecoveryPlan,
            *,
            approve: bool = False,
            confirm: object = None,
        ) -> None:
            applied.append((plan, approve))

    monkeypatch.setattr("shopstack.cli.LiveRecoveryService", _FakeRecoveryService)

    assert (
        main(
            [
                "restore",
                str(root),
                "--project",
                "shop",
                "--repository",
                "/tmp/repo",
                "--snapshot",
                "snap-1",
                "--target",
                str(target),
                "--approve",
                "--apply",
                "--restic-bin",
                str(restic),
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert "live recovery plan:" in captured.out
    assert "recovered: database and 2 application volumes replaced" in captured.out
    assert len(applied) == 1
    plan, approve = applied[0]
    assert approve is True
    assert plan.database_engine == "mariadb"
    assert [item.volume for item in plan.volumes] == [
        "org-shop_shopstack-shop-app-config-data",
        "org-shop_shopstack-shop-app-var-data",
    ]


def test_cli_restore_apply_requires_restored_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write_config(tmp_path)
    root = tmp_path
    from shopstack.config import load_configuration

    config = load_configuration(root, project_id="shop")[0].config
    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    write_lock(lock, root / "locks" / "shop.lock.json")
    StateStore(root / ".shopstack-state").save(
        "org",
        "shop",
        _state(root),
        "services: {}\n",
    )
    target = tmp_path / "restored"
    staging = target / ".shopstack-state" / "org" / "shop" / "backup" / "staging"
    restic = tmp_path / "fake-restic"
    restic.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  *" snapshots --json"*) printf \'[{"id":"snap-1","time":"t","hostname":"h"}]\' ;;\n'
        '  *" check --read-data"*) exit 0 ;;\n'
        '  *" restore "*)\n'
        f"    mkdir -p {shlex.quote(str(staging))}\n"
        f"    printf SQL > {shlex.quote(str(staging / 'database.sql'))}\n"
        f"    printf restored > {shlex.quote(str(target / 'marker'))}\n"
        "    ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    restic.chmod(0o755)

    assert (
        main(
            [
                "restore",
                str(root),
                "--project",
                "shop",
                "--repository",
                "/tmp/repo",
                "--snapshot",
                "snap-1",
                "--target",
                str(target),
                "--approve",
                "--apply",
                "--restic-bin",
                str(restic),
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert "restored snapshot does not contain a deployment lock" in captured.err


def test_build_recovery_plan_resets_modules_volume_missing_from_old_snapshot(
    tmp_path: Path,
) -> None:
    restored = tmp_path / "restored"
    staging = restored / ".shopstack-state" / "org" / "shop" / "backup" / "staging"
    staging.mkdir(parents=True)
    (staging / "database.sql").write_text("SQL\n", encoding="utf-8")
    state_file = restored / ".shopstack-state" / "org" / "shop" / "state.json"
    state_file.write_text(
        json.dumps(
            {
                "services": {
                    "app": {
                        "volumes": [
                            "shopstack-shop-app-config-data:/var/www/html/app/config",
                            "shopstack-shop-app-var-data:/var/www/html/var",
                        ]
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    for target in ("/var/www/html/app/config", "/var/www/html/var"):
        (staging / archive_filename(target)).write_text("ARCHIVE\n", encoding="utf-8")
    original_state = _state(tmp_path)
    state = original_state.model_copy(
        update={
            "services": {
                "app": original_state.services["app"].model_copy(
                    update={
                        "volumes": [
                            "shopstack-shop-app-config-data:/var/www/html/app/config",
                            "shopstack-shop-app-var-data:/var/www/html/var",
                            "shopstack-shop-app-modules-data:/var/www/html/modules",
                            "shopstack-shop-app-override-data:/var/www/html/override",
                        ]
                    }
                )
            }
        }
    )

    plan = build_recovery_plan(
        snapshot_id="snap-1",
        project="org/shop",
        restored_target=restored,
        state=state,
        database_engine="mariadb",
    )

    for target, volume in (
        ("/var/www/html/modules", "org-shop_shopstack-shop-app-modules-data"),
        ("/var/www/html/override", "org-shop_shopstack-shop-app-override-data"),
    ):
        item = next(item for item in plan.volumes if item.target == target)
        assert item.archive is None
        assert item.volume == volume


def test_live_recovery_service_resets_volume_without_archive(tmp_path: Path) -> None:
    dump = tmp_path / "database.sql"
    dump.write_text("SQL\n", encoding="utf-8")
    plan = RecoveryPlan(
        snapshot_id="snap-1",
        project="org/shop",
        database_engine="mariadb",
        database_dump=str(dump),
        volumes=[
            VolumeRestoreItem(
                target="/var/www/html/modules",
                volume="org-shop_shopstack-shop-app-modules-data",
                archive=None,
            )
        ],
    )
    calls: list[tuple[list[str], InputSource]] = []

    def runner(
        argv: Sequence[str],
        _env: dict[str, str],
        input_data: InputSource,
    ) -> subprocess.CompletedProcess[bytes]:
        calls.append((list(argv), input_data))
        return subprocess.CompletedProcess(list(argv), 0, b"", b"")

    service = LiveRecoveryService(
        tmp_path / "compose.yaml",
        "org-shop",
        "shopstack-app-org-shop:8.2.0",
        runner=runner,
    )
    service.apply(plan, approve=True)

    assert calls[3][0][:3] == ["docker", "run", "--rm"]
    assert "-i" not in calls[3][0]
    assert "find /restore -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +" in calls[3][0]
    assert calls[3][1] is None

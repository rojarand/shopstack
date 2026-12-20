from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from shopstack.backup import (
    BackupService,
    ResticEngine,
    RestoreError,
    RestoreService,
    SnapshotInfo,
    build_manifest,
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

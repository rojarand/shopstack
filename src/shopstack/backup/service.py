"""Backup and restore orchestration."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from shopstack.backup.engine import BackupEngine
from shopstack.backup.errors import RestoreError
from shopstack.backup.manifest import build_manifest
from shopstack.backup.models import (
    BackupManifest,
    RestorePlan,
    RestoreProvenance,
    SnapshotInfo,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class BackupService:
    """Creates, verifies and lists backups through a backup engine."""

    def __init__(self, engine: BackupEngine) -> None:
        self.engine = engine

    def create(
        self,
        *,
        project: str,
        paths: list[str],
        repository: str,
        lock_sha256: str | None = None,
        config_revision: str | None = None,
        components: dict[str, str] | None = None,
        datasets: list[str] | None = None,
        tags: list[str] | None = None,
        created_at: str | None = None,
    ) -> BackupManifest:
        snapshot_id = self.engine.backup(paths, tags=tags)
        return build_manifest(
            project=project,
            snapshot_id=snapshot_id,
            repository=repository,
            created_at=created_at if created_at is not None else _now_iso(),
            lock_sha256=lock_sha256,
            config_revision=config_revision,
            components=components,
            datasets=datasets,
        )

    def verify(self) -> None:
        self.engine.check()

    def snapshots(self) -> list[SnapshotInfo]:
        return self.engine.snapshots()


class RestoreService:
    """Plans and performs guarded restores using exact recorded versions."""

    def __init__(self, engine: BackupEngine) -> None:
        self.engine = engine

    def plan(
        self,
        snapshot_id: str,
        target: str,
        *,
        manifest: BackupManifest | None = None,
    ) -> RestorePlan:
        snapshots = self.engine.snapshots()
        snapshot = next((item for item in snapshots if item.id == snapshot_id), None)
        return RestorePlan(
            snapshot_id=snapshot_id,
            snapshot_time=snapshot.time if snapshot is not None else "",
            project=manifest.project if manifest is not None else None,
            target=target,
            components=manifest.components if manifest is not None else {},
            datasets=manifest.datasets if manifest is not None else [],
            destructive=True,
        )

    def restore(
        self,
        snapshot_id: str,
        target: str,
        *,
        manifest: BackupManifest | None = None,
        approve: bool = False,
        confirm: Callable[[RestorePlan], bool] | None = None,
    ) -> RestoreProvenance:
        # Verify the repository and snapshot before modifying anything.
        self.engine.check()
        plan = self.plan(snapshot_id, target, manifest=manifest)
        if plan.destructive and not approve and not (confirm is not None and confirm(plan)):
            raise RestoreError(
                "restore is destructive and requires explicit confirmation; "
                "re-run with --approve after reviewing the plan"
            )

        self.engine.restore(snapshot_id, target)
        verified = _target_is_restored(Path(target))
        return RestoreProvenance(
            schema_version=1,
            snapshot_id=snapshot_id,
            target=target,
            restored_at=_now_iso(),
            project=manifest.project if manifest is not None else None,
            verified=verified,
        )


def _target_is_restored(target: Path) -> bool:
    if not target.exists():
        return False
    return any(target.iterdir())

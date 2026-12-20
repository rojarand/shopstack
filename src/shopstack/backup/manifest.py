"""Backup manifest building and loading."""

from __future__ import annotations

import json
from pathlib import Path

from shopstack.backup.errors import BackupError
from shopstack.backup.models import BackupManifest

MANIFEST_FILE = "backup-manifest.json"


def build_manifest(
    *,
    project: str,
    snapshot_id: str,
    repository: str,
    created_at: str,
    lock_sha256: str | None,
    config_revision: str | None,
    components: dict[str, str] | None = None,
    datasets: list[str] | None = None,
) -> BackupManifest:
    """Build a backup manifest recording exact versions and datasets."""
    return BackupManifest(
        schema_version=1,
        project=project,
        created_at=created_at,
        snapshot_id=snapshot_id,
        repository=repository,
        lock_sha256=lock_sha256,
        config_revision=config_revision,
        components=components or {},
        datasets=datasets or [],
    )


def serialize_manifest(manifest: BackupManifest) -> str:
    return json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


def write_manifest(manifest: BackupManifest, directory: Path) -> Path:
    """Write a manifest into a directory (included in the backup set)."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / MANIFEST_FILE
    path.write_text(serialize_manifest(manifest), encoding="utf-8")
    return path


def load_manifest(path: Path) -> BackupManifest:
    """Load a backup manifest from disk."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BackupError(f"cannot read backup manifest {path}: {exc}") from exc
    return BackupManifest.model_validate(data)

"""Backup, manifest and restore models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DestinationType = Literal["local", "sftp", "google-drive"]


class SnapshotInfo(BaseModel):
    """A single backup snapshot."""

    model_config = ConfigDict(frozen=True)

    id: str
    time: str
    hostname: str = ""
    paths: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class BackupManifest(BaseModel):
    """Metadata recording exactly what a backup contains."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    project: str
    created_at: str
    snapshot_id: str
    repository: str
    engine: str = "restic"
    lock_sha256: str | None = None
    config_revision: str | None = None
    components: dict[str, str] = Field(default_factory=dict)
    datasets: list[str] = Field(default_factory=list)
    checksums: dict[str, str] = Field(default_factory=dict)


class RestorePlan(BaseModel):
    """A reviewable restore plan."""

    model_config = ConfigDict(frozen=True)

    snapshot_id: str
    snapshot_time: str = ""
    project: str | None = None
    target: str
    components: dict[str, str] = Field(default_factory=dict)
    datasets: list[str] = Field(default_factory=list)
    destructive: bool = True


class VolumeRestoreItem(BaseModel):
    """One application persistent volume archive to restore."""

    model_config = ConfigDict(frozen=True)

    target: str
    volume: str
    archive: str


class RecoveryPlan(BaseModel):
    """A destructive plan to replace live database and application volume data."""

    model_config = ConfigDict(frozen=True)

    snapshot_id: str
    project: str
    database_engine: str
    database_dump: str
    volumes: list[VolumeRestoreItem] = Field(default_factory=list)
    destructive: bool = True


class RestoreProvenance(BaseModel):
    """Recorded result of a restore."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    snapshot_id: str
    target: str
    restored_at: str
    project: str | None = None
    verified: bool

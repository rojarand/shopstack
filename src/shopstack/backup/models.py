"""Backup and restore models."""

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


class RestorePlan(BaseModel):
    """A reviewable restore plan."""

    model_config = ConfigDict(frozen=True)

    snapshot_id: str
    snapshot_time: str = ""
    target: str
    destructive: bool = True


class VolumeRestoreItem(BaseModel):
    """One application persistent volume archive to restore."""

    model_config = ConfigDict(frozen=True)

    target: str
    volume: str
    archive: str | None = None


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
    verified: bool

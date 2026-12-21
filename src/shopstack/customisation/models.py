"""Customisation baseline, change and capture models."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChangeKind(StrEnum):
    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"


class Change(BaseModel):
    """A single file change relative to the upstream baseline."""

    model_config = ConfigDict(frozen=True)

    path: str
    kind: ChangeKind
    old_digest: str | None = None
    new_digest: str | None = None


class Rename(BaseModel):
    """A detected rename between an added and a deleted file."""

    model_config = ConfigDict(frozen=True)

    old_path: str
    new_path: str
    digest: str


class ChangeReport(BaseModel):
    """All changes detected relative to a baseline."""

    model_config = ConfigDict(frozen=True)

    added: list[Change] = Field(default_factory=list)
    modified: list[Change] = Field(default_factory=list)
    deleted: list[Change] = Field(default_factory=list)
    renames: list[Rename] = Field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.added or self.modified or self.deleted or self.renames)


class BaselineManifest(BaseModel):
    """The upstream baseline a workspace was created from."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    application_type: str
    application_version: str
    upstream_sha256: str
    files: dict[str, str]


class Classification(StrEnum):
    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    EXCLUDED = "excluded"


class ClassifiedChange(BaseModel):
    """A change together with its suggested classification."""

    model_config = ConfigDict(frozen=True)

    change: Change
    classification: Classification
    reason: str


class CaptureProposal(BaseModel):
    """A reviewable capture proposal split into included and excluded changes."""

    model_config = ConfigDict(frozen=True)

    included: list[ClassifiedChange] = Field(default_factory=list)
    excluded: list[ClassifiedChange] = Field(default_factory=list)


class PatchEntry(BaseModel):
    """Metadata for one stored patch: source path, checksum and application order."""

    model_config = ConfigDict(frozen=True)

    name: str
    path: str
    sha256: str
    order: int


class CustomisationMetadata(BaseModel):
    """Metadata describing a project customisation repository."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    baseline_version: str
    baseline_sha256: str
    source_revision: str | None = None
    files: list[str] = Field(default_factory=list)
    patches: list[PatchEntry] = Field(default_factory=list)
    deletions: list[str] = Field(default_factory=list)
    renames: list[Rename] = Field(default_factory=list)


class Conflict(BaseModel):
    """A single reconciliation conflict for one file."""

    model_config = ConfigDict(frozen=True)

    path: str
    base_lines: list[str]
    ours_lines: list[str]
    theirs_lines: list[str]


class ReconcileResult(BaseModel):
    """Result of reconciling customisations against a new baseline."""

    model_config = ConfigDict(frozen=True)

    applied: list[str] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.conflicts

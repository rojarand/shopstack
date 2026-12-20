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


class CustomisationMetadata(BaseModel):
    """Metadata describing a project customisation repository."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    baseline_version: str
    baseline_sha256: str
    files: list[str] = Field(default_factory=list)
    patches: list[str] = Field(default_factory=list)
    deletions: list[str] = Field(default_factory=list)
    renames: list[Rename] = Field(default_factory=list)

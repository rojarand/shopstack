"""Application build provenance and health-check result models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class BuildProvenance(BaseModel):
    """Recorded provenance for an immutable application artifact."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    application_type: str
    application_version: str
    upstream_url: str
    upstream_sha256: str
    base_image: str
    artifact_image: str
    artifact_digest: str | None = None
    customisation_revision: str | None = None
    shopstack_version: str
    built_at: str


class HealthResult(BaseModel):
    """Result of an application-level health probe."""

    model_config = ConfigDict(frozen=True)

    ok: bool
    status_code: int | None = None
    detail: str

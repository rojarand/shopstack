"""Infrastructure component interfaces and desired/observed state models."""

from __future__ import annotations

import hashlib
import json
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from shopstack.ingress.models import DesiredIngress


class ServiceKind(StrEnum):
    """Provider-agnostic component kinds."""

    APPLICATION = "application"
    DATABASE = "database"
    WEB = "web"
    CACHE = "cache"


class DesiredService(BaseModel):
    """A desired infrastructure service rendered from configuration and a lock."""

    model_config = ConfigDict(frozen=True)

    name: str
    image: str
    kind: ServiceKind
    command: list[str] = Field(default_factory=list)
    environment: dict[str, str] = Field(default_factory=dict)
    ports: list[str] = Field(default_factory=list)
    volumes: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    networks: list[str] = Field(default_factory=list)
    stateful: bool = False

    def config_digest(self) -> str:
        """Return a deterministic digest of the mutable service configuration.

        The digest intentionally excludes the image reference (tracked separately
        for replace classification) and labels (which carry the digest itself).
        """
        payload = {
            "name": self.name,
            "command": self.command,
            "environment": sorted(self.environment.items()),
            "ports": self.ports,
            "volumes": self.volumes,
            "depends_on": self.depends_on,
            "networks": self.networks,
        }
        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


class DesiredStack(BaseModel):
    """The full desired infrastructure for one project."""

    model_config = ConfigDict(frozen=True)

    project: str
    compose_project_name: str
    platform: str
    catalog_sha256: str
    configuration_schema_version: int
    shopstack_version: str
    services: dict[str, DesiredService]
    ingress: DesiredIngress | None = None


class ObservedService(BaseModel):
    """A service observed in the live infrastructure."""

    model_config = ConfigDict(frozen=True)

    name: str
    image: str
    config_digest: str | None = None
    state: str = "running"


class ObservedStack(BaseModel):
    """The observed infrastructure for one project."""

    model_config = ConfigDict(frozen=True)

    services: dict[str, ObservedService]

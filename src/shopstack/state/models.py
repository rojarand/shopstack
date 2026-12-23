"""Deployment state, drift and verification models."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from shopstack.application.models import HealthResult


class RecordedService(BaseModel):
    """A service recorded as applied in the deployment state."""

    model_config = ConfigDict(frozen=True)

    name: str
    image: str
    config_digest: str
    stateful: bool = False
    volumes: list[str] = Field(default_factory=list)


class RecordedIngress(BaseModel):
    """Recorded host reverse-proxy configuration for one project."""

    model_config = ConfigDict(frozen=True)

    server: str
    version: str
    domains: list[str]
    upstream_host: str
    upstream_port: int
    config_path: str
    config_digest: str


class DeploymentState(BaseModel):
    """Recorded applied configuration, lock and service identities."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    project: str
    compose_project_name: str
    platform: str
    shopstack_version: str
    config_revision: str
    lock_sha256: str
    applied_at: str
    services: dict[str, RecordedService]
    ingress: RecordedIngress | None = None
    volumes: list[str] = Field(default_factory=list)
    networks: list[str] = Field(default_factory=list)


class DriftKind(StrEnum):
    """Kinds of discrepancy between recorded and observed state."""

    MISSING = "missing"
    UNMANAGED = "unmanaged"
    IMAGE_CHANGED = "image-changed"
    CONFIG_CHANGED = "config-changed"
    NOT_RUNNING = "not-running"
    UNKNOWN = "unknown"


class DriftEntry(BaseModel):
    """A single drift discrepancy for one service."""

    model_config = ConfigDict(frozen=True)

    service: str
    kind: DriftKind
    detail: str


class ServiceHealth(BaseModel):
    """Verification result for one service."""

    model_config = ConfigDict(frozen=True)

    name: str
    running: bool
    status: str
    matches: bool
    drift: DriftKind | None = None


class VerificationReport(BaseModel):
    """Result of verifying containers, volumes, networks and application health."""

    model_config = ConfigDict(frozen=True)

    services: list[ServiceHealth]
    volumes: dict[str, bool]
    networks: dict[str, bool]
    application_health: HealthResult | None = None

    @property
    def healthy(self) -> bool:
        services_ok = all(service.running and service.matches for service in self.services)
        volumes_ok = all(self.volumes.values()) if self.volumes else True
        networks_ok = all(self.networks.values()) if self.networks else True
        health_ok = self.application_health.ok if self.application_health is not None else True
        return services_ok and volumes_ok and networks_ok and health_ok

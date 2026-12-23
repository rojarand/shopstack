"""Host ingress models."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DesiredIngress(BaseModel):
    """Desired host reverse-proxy route for one project."""

    model_config = ConfigDict(frozen=True)

    server: str
    version: str
    domains: list[str] = Field(min_length=1)
    upstream_host: str = "127.0.0.1"
    upstream_port: int = Field(ge=1024, le=65535)
    config_path: str
    config_digest: str
    config_text: str

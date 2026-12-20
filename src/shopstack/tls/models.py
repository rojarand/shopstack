"""TLS certificate and challenge models."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChallengeType(StrEnum):
    HTTP_01 = "http-01"
    DNS_01 = "dns-01"


class CertificateInfo(BaseModel):
    """Parsed metadata from an issued certificate."""

    model_config = ConfigDict(frozen=True)

    not_before: str
    not_after: str
    issuer: str
    serial_number: str
    domains: list[str]


class CertificateState(BaseModel):
    """Recorded issued certificate state."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal[1] = 1
    domains: list[str]
    not_before: str
    not_after: str
    issuer: str
    serial_number: str
    cert_path: str = "cert.pem"
    key_path: str = "private_key.pem"
    account_key_path: str = "account_key.pem"


class IssueResult(BaseModel):
    """Result of issuing a certificate."""

    model_config = ConfigDict(frozen=True)

    fullchain_pem: str
    private_key_pem: str
    info: CertificateInfo


class TlsStatus(BaseModel):
    """Reported TLS certificate status."""

    model_config = ConfigDict(frozen=True)

    present: bool
    domains: list[str] = Field(default_factory=list)
    not_after: str | None = None
    days_remaining: int | None = None
    issuer: str | None = None

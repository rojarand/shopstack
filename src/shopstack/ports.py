"""Deterministic project ingress port allocation."""

from __future__ import annotations

import hashlib

PORT_MIN = 20000
PORT_SPAN = 10000


def project_upstream_port(organisation_id: str, project_id: str) -> int:
    """Return a deterministic loopback port for a project's application service."""
    digest = hashlib.sha256(f"{organisation_id}/{project_id}".encode()).digest()
    return PORT_MIN + int.from_bytes(digest[:2], "big") % PORT_SPAN

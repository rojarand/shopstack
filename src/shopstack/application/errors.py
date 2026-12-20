"""Application build, retrieval and health-check errors."""

from __future__ import annotations


class ApplicationError(Exception):
    """Base error for application integrations."""


class RetrievalError(ApplicationError):
    """Raised when an upstream distribution cannot be retrieved."""


class ChecksumError(ApplicationError):
    """Raised when a retrieved distribution fails checksum verification."""


class BuildError(ApplicationError):
    """Raised when an application artifact cannot be built."""


class HealthCheckError(ApplicationError):
    """Raised when an application health check cannot be performed."""

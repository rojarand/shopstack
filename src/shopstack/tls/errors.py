"""TLS and ACME lifecycle errors."""

from __future__ import annotations


class TlsError(Exception):
    """Base error for TLS certificate management."""


class AcmeError(TlsError):
    """Raised when the ACME protocol or server fails."""


class ChallengeError(TlsError):
    """Raised when an ACME challenge cannot be presented or cleaned up."""


class RenewalError(TlsError):
    """Raised when a certificate renewal fails."""

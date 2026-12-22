"""Host ingress errors."""

from __future__ import annotations


class IngressError(Exception):
    """Raised when host ingress state is invalid or cannot be managed."""

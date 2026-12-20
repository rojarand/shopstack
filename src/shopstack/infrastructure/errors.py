"""Infrastructure rendering, planning and application errors."""

from __future__ import annotations


class InfrastructureError(Exception):
    """Base error for infrastructure rendering, planning and application."""


class RenderError(InfrastructureError):
    """Raised when the desired infrastructure stack cannot be rendered."""


class PlanError(InfrastructureError):
    """Raised when a plan requires confirmation or cannot be applied safely."""


class ObserveError(InfrastructureError):
    """Raised when observed infrastructure state cannot be determined."""

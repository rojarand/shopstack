"""Deployment state recording, drift reporting and verification."""

from shopstack.state.drift import compare_state
from shopstack.state.models import (
    DeploymentState,
    DriftEntry,
    DriftKind,
    RecordedIngress,
    RecordedService,
    ServiceHealth,
    VerificationReport,
)
from shopstack.state.record import lock_sha256, record_deployment_state
from shopstack.state.store import StateError, StateStore
from shopstack.state.verify import verify_state

__all__ = [
    "DeploymentState",
    "DriftEntry",
    "DriftKind",
    "RecordedIngress",
    "RecordedService",
    "ServiceHealth",
    "StateError",
    "StateStore",
    "VerificationReport",
    "compare_state",
    "lock_sha256",
    "record_deployment_state",
    "verify_state",
]

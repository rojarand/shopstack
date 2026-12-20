"""Health verification for a recorded deployment."""

from __future__ import annotations

from shopstack.application.models import HealthResult
from shopstack.infrastructure.components import ObservedStack
from shopstack.state.drift import compare_state
from shopstack.state.models import (
    DeploymentState,
    DriftKind,
    ServiceHealth,
    VerificationReport,
)


def verify_state(
    recorded: DeploymentState,
    observed: ObservedStack,
    *,
    volumes: dict[str, bool],
    networks: dict[str, bool],
    application_health: HealthResult | None = None,
) -> VerificationReport:
    """Verify services, volumes, networks and application health."""
    drift = {entry.service: entry for entry in compare_state(recorded, observed)}

    services: list[ServiceHealth] = []
    for name in sorted(recorded.services):
        observed_service = observed.services.get(name)
        running = observed_service is not None and observed_service.state == "running"
        status = observed_service.state if observed_service is not None else "missing"
        entry = drift.get(name)
        services.append(
            ServiceHealth(
                name=name,
                running=running,
                status=status,
                matches=entry is None,
                drift=entry.kind if entry is not None else None,
            )
        )

    for name in sorted(set(observed.services) - set(recorded.services)):
        observed_service = observed.services[name]
        services.append(
            ServiceHealth(
                name=name,
                running=observed_service.state == "running",
                status=observed_service.state,
                matches=False,
                drift=DriftKind.UNMANAGED,
            )
        )

    return VerificationReport(
        services=services,
        volumes=volumes,
        networks=networks,
        application_health=application_health,
    )

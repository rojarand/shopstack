"""Drift comparison between recorded and observed state."""

from __future__ import annotations

from shopstack.infrastructure.components import ObservedStack
from shopstack.infrastructure.plan import _images_match
from shopstack.state.models import DeploymentState, DriftEntry, DriftKind


def compare_state(
    recorded: DeploymentState,
    observed: ObservedStack,
) -> list[DriftEntry]:
    """Compare recorded state against live state and report discrepancies."""
    entries: list[DriftEntry] = []
    names = sorted(set(recorded.services) | set(observed.services))

    for name in names:
        recorded_service = recorded.services.get(name)
        observed_service = observed.services.get(name)

        if recorded_service is None:
            entries.append(
                DriftEntry(
                    service=name,
                    kind=DriftKind.UNMANAGED,
                    detail="observed but not recorded in deployment state",
                )
            )
        elif observed_service is None:
            entries.append(
                DriftEntry(
                    service=name,
                    kind=DriftKind.MISSING,
                    detail="recorded but not observed",
                )
            )
        elif observed_service.config_digest is None:
            entries.append(
                DriftEntry(
                    service=name,
                    kind=DriftKind.UNKNOWN,
                    detail="observed configuration is unknown",
                )
            )
        elif not _images_match(observed_service.image, recorded_service.image):
            entries.append(
                DriftEntry(
                    service=name,
                    kind=DriftKind.IMAGE_CHANGED,
                    detail=f"image changed to {observed_service.image}",
                )
            )
        elif observed_service.config_digest != recorded_service.config_digest:
            entries.append(
                DriftEntry(
                    service=name,
                    kind=DriftKind.CONFIG_CHANGED,
                    detail="configuration differs from recorded state",
                )
            )
        elif observed_service.state != "running":
            entries.append(
                DriftEntry(
                    service=name,
                    kind=DriftKind.NOT_RUNNING,
                    detail=f"container state is '{observed_service.state}'",
                )
            )

    return entries

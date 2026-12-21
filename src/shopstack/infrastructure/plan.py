"""Desired-vs-observed planning and action classification."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from shopstack.infrastructure.components import DesiredStack, ObservedStack
from shopstack.infrastructure.errors import PlanError


class ActionKind(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    REPLACE = "replace"
    DELETE = "delete"
    NOOP = "noop"
    UNKNOWN = "unknown"


_DESTRUCTIVE_KINDS = frozenset({ActionKind.DELETE, ActionKind.REPLACE})


class Action(BaseModel):
    """A single classified change for one service."""

    model_config = ConfigDict(frozen=True)

    service: str
    kind: ActionKind
    detail: str

    @property
    def destructive(self) -> bool:
        return self.kind in _DESTRUCTIVE_KINDS


class Plan(BaseModel):
    """A set of classified actions comparing desired and observed state."""

    model_config = ConfigDict(frozen=True)

    actions: list[Action] = Field(default_factory=list)

    @property
    def destructive(self) -> bool:
        return any(action.destructive for action in self.actions)

    @property
    def has_unknown(self) -> bool:
        return any(action.kind == ActionKind.UNKNOWN for action in self.actions)

    @property
    def is_noop(self) -> bool:
        return not self.actions or all(action.kind == ActionKind.NOOP for action in self.actions)

    def summary(self) -> dict[ActionKind, int]:
        counts = {kind: 0 for kind in ActionKind}
        for action in self.actions:
            counts[action.kind] += 1
        return counts

    def format_lines(self) -> list[str]:
        return [
            f"  {action.kind.value:<8} {action.service:<16} {action.detail}"
            for action in self.actions
        ]


def _image_key(image: str) -> tuple[str, str]:
    """Return a normalized (repository/tag, digest) tuple for comparison."""
    reference = image.strip()
    if "@" in reference:
        base, digest = reference.rsplit("@", 1)
    else:
        base, digest = reference, ""
    return (base.lower(), digest)


def _images_match(observed_image: str, desired_image: str) -> bool:
    observed_base, observed_digest = _image_key(observed_image)
    desired_base, desired_digest = _image_key(desired_image)
    if observed_base != desired_base:
        return False
    if observed_digest and desired_digest:
        return observed_digest == desired_digest
    return True


def plan_stack(desired: DesiredStack, observed: ObservedStack) -> Plan:
    """Compare desired and observed services and classify required actions."""
    actions: list[Action] = []
    names = sorted(set(desired.services) | set(observed.services))

    for name in names:
        desired_service = desired.services.get(name)
        observed_service = observed.services.get(name)

        if desired_service is None:
            actions.append(
                Action(
                    service=name,
                    kind=ActionKind.DELETE,
                    detail="not present in desired state",
                )
            )
        elif observed_service is None:
            actions.append(
                Action(
                    service=name,
                    kind=ActionKind.CREATE,
                    detail=f"new service using {desired_service.image}",
                )
            )
        elif observed_service.config_digest is None:
            actions.append(
                Action(
                    service=name,
                    kind=ActionKind.UNKNOWN,
                    detail="observed configuration is unknown",
                )
            )
        elif not _images_match(observed_service.image, desired_service.image):
            actions.append(
                Action(
                    service=name,
                    kind=ActionKind.REPLACE,
                    detail=(
                        f"image changed from {observed_service.image} to {desired_service.image}"
                    ),
                )
            )
        elif observed_service.config_digest != desired_service.config_digest():
            actions.append(
                Action(
                    service=name,
                    kind=ActionKind.UPDATE,
                    detail="service configuration changed",
                )
            )
        else:
            actions.append(Action(service=name, kind=ActionKind.NOOP, detail="up to date"))

    return Plan(actions=actions)


def require_approval(
    plan: Plan,
    *,
    auto_approve: bool,
    confirm: Callable[[Plan], bool] | None = None,
) -> None:
    """Require explicit approval before applying destructive actions."""
    if not plan.destructive:
        return
    if auto_approve:
        return
    if confirm is not None and confirm(plan):
        return

    destructive = [action for action in plan.actions if action.destructive]
    rendered = "; ".join(f"{action.kind.value} {action.service}" for action in destructive)
    raise PlanError(
        f"plan includes destructive actions ({rendered}); "
        "review the plan and re-run with --auto-approve to confirm"
    )

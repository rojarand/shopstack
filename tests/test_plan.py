from __future__ import annotations

import pytest

from shopstack.infrastructure import (
    ActionKind,
    DesiredService,
    DesiredStack,
    ObservedService,
    ObservedStack,
    PlanError,
    ServiceKind,
    plan_stack,
    require_approval,
)


def _desired(**overrides: object) -> DesiredStack:
    services = {
        "web": DesiredService(
            name="web", image="nginx:1.28@sha256:" + "a" * 64, kind=ServiceKind.WEB
        ),
        "db": DesiredService(
            name="db",
            image="mariadb:11.4@sha256:" + "b" * 64,
            kind=ServiceKind.DATABASE,
            environment={"MARIADB_DATABASE": "shop"},
            stateful=True,
        ),
    }
    return DesiredStack(
        project="org/shop",
        compose_project_name="org-shop",
        platform="linux/amd64",
        catalog_sha256="sha256:" + "a" * 64,
        configuration_schema_version=1,
        shopstack_version="0.1.0",
        services=services,
    )


def _observed(
    service: DesiredService,
    *,
    image: str | None = None,
    digest: str | None = None,
) -> ObservedService:
    return ObservedService(
        name=service.name,
        image=image if image is not None else service.image,
        config_digest=digest if digest is not None else service.config_digest(),
    )


def test_create_and_delete_are_classified() -> None:
    desired = _desired()
    observed = ObservedStack(services={"web": _observed(desired.services["web"])})

    plan = plan_stack(desired, observed)

    kinds = {action.service: action.kind for action in plan.actions}
    assert kinds["web"] == ActionKind.NOOP
    assert kinds["db"] == ActionKind.CREATE


def test_delete_is_classified_and_destructive() -> None:
    desired = _desired()
    observed = ObservedStack(
        services={
            "web": _observed(desired.services["web"]),
            "db": _observed(desired.services["db"]),
            "stale": ObservedService(name="stale", image="redis:7@sha256:" + "c" * 64),
        }
    )

    plan = plan_stack(desired, observed)

    action = next(a for a in plan.actions if a.service == "stale")
    assert action.kind == ActionKind.DELETE
    assert action.destructive is True
    assert plan.destructive is True


def test_image_change_is_replace_and_config_change_is_update() -> None:
    desired = _desired()
    changed_image = _observed(
        desired.services["web"],
        image="nginx:1.29@sha256:" + "d" * 64,
    )
    changed_config = _observed(
        desired.services["db"],
        digest="sha256:" + "e" * 64,
    )

    plan = plan_stack(
        desired,
        ObservedStack(services={"web": changed_image, "db": changed_config}),
    )

    kinds = {action.service: action.kind for action in plan.actions}
    assert kinds["web"] == ActionKind.REPLACE
    assert kinds["db"] == ActionKind.UPDATE


def test_unknown_configuration_is_reported_not_silently_treated_as_safe() -> None:
    desired = _desired()
    unknown = ObservedService(
        name="db",
        image=desired.services["db"].image,
        config_digest=None,
    )

    plan = plan_stack(desired, ObservedStack(services={"db": unknown}))

    action = next(a for a in plan.actions if a.service == "db")
    assert action.kind == ActionKind.UNKNOWN
    assert plan.has_unknown is True


def test_tag_only_observed_image_matching_base_is_not_replaced() -> None:
    desired = _desired()
    tag_only = _observed(desired.services["web"], image="nginx:1.28")

    plan = plan_stack(desired, ObservedStack(services={"web": tag_only}))

    assert next(a for a in plan.actions if a.service == "web").kind == ActionKind.NOOP


def test_idempotent_plan_is_all_noop() -> None:
    desired = _desired()
    observed = ObservedStack(
        services={name: _observed(service) for name, service in desired.services.items()}
    )

    plan = plan_stack(desired, observed)

    assert plan.is_noop is True
    assert plan.destructive is False
    assert {action.kind for action in plan.actions} == {ActionKind.NOOP}


def test_require_approval_allows_non_destructive_and_gates_destructive() -> None:
    noop_plan = plan_stack(_desired(), ObservedStack(services={}))
    # noop_plan is create-only, which is not destructive
    require_approval(noop_plan, auto_approve=False)  # does not raise

    destructive_plan = plan_stack(
        _desired(), ObservedStack(services={"stale": ObservedService(name="stale", image="x:1")})
    )
    with pytest.raises(PlanError, match="destructive actions"):
        require_approval(destructive_plan, auto_approve=False)

    require_approval(destructive_plan, auto_approve=True)
    require_approval(destructive_plan, auto_approve=False, confirm=lambda _plan: True)

    with pytest.raises(PlanError, match="destructive actions"):
        require_approval(destructive_plan, auto_approve=False, confirm=lambda _plan: False)

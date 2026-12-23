from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.infrastructure import (
    DesiredStack,
    ObservedService,
    ObservedStack,
    render_stack,
)
from shopstack.state import (
    DriftKind,
    StateError,
    StateStore,
    compare_state,
    lock_sha256,
    record_deployment_state,
    verify_state,
)
from shopstack.versioning import DeploymentLock, resolve_lock
from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config


def _stack_and_lock(
    root: Path,
    **config_kwargs: object,
) -> tuple[DesiredStack, DeploymentLock]:
    loaded = write_config(root, **config_kwargs)  # type: ignore[arg-type]
    lock = resolve_lock(
        loaded.config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="test-revision",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    return render_stack(loaded.config, lock), lock


def _observed(stack: DesiredStack, *, state: str = "running") -> ObservedStack:
    return ObservedStack(
        services={
            name: ObservedService(
                name=name,
                image=service.image,
                config_digest=service.config_digest(),
                state=state,
            )
            for name, service in stack.services.items()
        }
    )


def test_record_state_captures_revision_lock_and_services(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(
        stack,
        lock,
        config_revision="abc123",
        applied_at="2026-01-01T00:00:00+00:00",
    )

    assert state.project == "org/shop"
    assert state.compose_project_name == "org-shop"
    assert state.platform == "linux/amd64"
    assert state.config_revision == "abc123"
    assert state.shopstack_version == "0.1.0"
    assert state.lock_sha256 == lock_sha256(lock)
    assert state.lock_sha256.startswith("sha256:")
    assert set(state.services) == {"app", "cache", "db"}
    assert state.services["db"].stateful is True
    assert state.ingress is not None
    assert state.ingress.server == "nginx"
    assert state.ingress.version == TEST_NGINX_VERSION
    assert state.ingress.upstream_port == stack.ingress.upstream_port  # type: ignore[union-attr]
    assert "org-shop_shopstack-shop-db-data" in state.volumes
    assert "org-shop_shopstack-shop-cache-data" in state.volumes


def test_lock_sha256_is_deterministic(tmp_path: Path) -> None:
    _stack, lock = _stack_and_lock(tmp_path)
    assert lock_sha256(lock) == lock_sha256(lock)


def test_state_store_round_trip(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(
        stack, lock, config_revision="abc", applied_at="2026-01-01T00:00:00+00:00"
    )
    store = StateStore(tmp_path / "state")

    store.save("org", "shop", state, "services: {}\n")

    assert store.load("org", "shop") == state
    assert store.load_compose("org", "shop") == "services: {}\n"
    assert store.load("org", "missing") is None


def test_state_store_rejects_invalid_json(tmp_path: Path) -> None:
    directory = tmp_path / "state" / "org" / "shop"
    directory.mkdir(parents=True)
    (directory / "state.json").write_text("{", encoding="utf-8")

    with pytest.raises(StateError, match="invalid state JSON"):
        StateStore(tmp_path / "state").load("org", "shop")


def test_compare_state_is_clean_when_matching(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(stack, lock, config_revision="abc")

    assert compare_state(state, _observed(stack)) == []


def test_compare_state_detects_missing_and_unmanaged(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(stack, lock, config_revision="abc")

    services = {
        name: ObservedService(name=name, image=service.image, config_digest=service.config_digest())
        for name, service in stack.services.items()
        if name != "db"
    }
    services["rogue"] = ObservedService(
        name="rogue", image="x:1", config_digest="sha256:" + "a" * 64
    )

    drift = compare_state(state, ObservedStack(services=services))
    kinds = {entry.service: entry.kind for entry in drift}

    assert kinds["db"] == DriftKind.MISSING
    assert kinds["rogue"] == DriftKind.UNMANAGED


def test_compare_state_detects_not_running_container(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(stack, lock, config_revision="abc")

    observed = _observed(stack, state="exited")

    drift = compare_state(state, observed)
    assert {entry.kind for entry in drift} == {DriftKind.NOT_RUNNING}


def test_compare_state_detects_image_and_config_change(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(stack, lock, config_revision="abc")

    services = {
        name: ObservedService(name=name, image=service.image, config_digest=service.config_digest())
        for name, service in stack.services.items()
    }
    services["app"] = ObservedService(
        name="app",
        image="shopstack-app-org-shop:9.9.9",
        config_digest=state.services["app"].config_digest,
    )
    services["db"] = ObservedService(
        name="db",
        image=state.services["db"].image,
        config_digest="sha256:" + "c" * 64,
    )

    drift = compare_state(state, ObservedStack(services=services))
    kinds = {entry.service: entry.kind for entry in drift}

    assert kinds["app"] == DriftKind.IMAGE_CHANGED
    assert kinds["db"] == DriftKind.CONFIG_CHANGED


def test_verify_state_reports_healthy(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(stack, lock, config_revision="abc")

    report = verify_state(
        state,
        _observed(stack),
        volumes={"v": True},
        networks={"n": True},
    )

    assert report.healthy is True
    assert all(service.running and service.matches for service in report.services)


def test_verify_state_detects_unhealthy_container(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(stack, lock, config_revision="abc")

    services = {
        name: ObservedService(
            name=name,
            image=service.image,
            config_digest=service.config_digest(),
            state="exited" if name == "db" else "running",
        )
        for name, service in stack.services.items()
    }

    report = verify_state(
        state,
        ObservedStack(services=services),
        volumes={"v": True},
        networks={"n": True},
    )

    assert report.healthy is False
    db = next(service for service in report.services if service.name == "db")
    assert db.running is False


def test_verify_state_detects_missing_volume(tmp_path: Path) -> None:
    stack, lock = _stack_and_lock(tmp_path)
    state = record_deployment_state(stack, lock, config_revision="abc")

    report = verify_state(
        state,
        _observed(stack),
        volumes={"v": False},
        networks={"n": True},
    )

    assert report.healthy is False

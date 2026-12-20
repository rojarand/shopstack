from __future__ import annotations

from pathlib import Path

from shopstack.config import ResolvedConfiguration
from shopstack.infrastructure import (
    DesiredStack,
    ServiceKind,
    compose_document,
    render_compose_yaml,
    render_stack,
)
from shopstack.infrastructure import render as render_module
from shopstack.versioning import DeploymentLock, resolve_lock
from tests.support import fixture_catalog, write_config


def _render(
    root: Path,
    **config_kwargs: object,
) -> tuple[ResolvedConfiguration, DeploymentLock, DesiredStack]:
    loaded = write_config(root, **config_kwargs)  # type: ignore[arg-type]
    lock = resolve_lock(
        loaded.config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="test-revision",
    )
    return loaded.config, lock, render_stack(loaded.config, lock)


def test_render_produces_database_application_web_and_cache_services(tmp_path: Path) -> None:
    _, _, stack = _render(tmp_path, redis_enabled=True)

    assert set(stack.services) == {"app", "cache", "db", "web"}
    assert stack.services["db"].kind == ServiceKind.DATABASE
    assert stack.services["db"].stateful is True
    assert stack.services["db"].volumes == ["shopstack-shop-db-data:/var/lib/mysql"]
    assert stack.services["db"].environment["MARIADB_DATABASE"] == "shop"
    assert stack.services["db"].environment["MARIADB_PASSWORD"] == "${DATABASE_PASSWORD}"

    assert stack.services["app"].kind == ServiceKind.APPLICATION
    assert stack.services["app"].depends_on == ["db"]
    assert stack.services["app"].environment["DB_HOST"] == "db"

    assert stack.services["web"].kind == ServiceKind.WEB
    assert stack.services["web"].ports == ["80:80"]
    assert stack.services["web"].depends_on == ["app"]

    assert stack.services["cache"].kind == ServiceKind.CACHE
    assert stack.services["cache"].stateful is True


def test_render_omits_cache_when_redis_disabled(tmp_path: Path) -> None:
    _, _, stack = _render(tmp_path, redis_enabled=False)

    assert "cache" not in stack.services


def test_render_uses_immutable_image_references(tmp_path: Path) -> None:
    _, lock, stack = _render(tmp_path)

    assert stack.services["db"].image == lock.components.database.image.reference
    assert stack.services["app"].image == lock.components.php.image.reference
    assert stack.services["web"].image == lock.components.web.image.reference
    assert "@sha256:" in stack.services["db"].image


def test_compose_yaml_is_deterministic(tmp_path: Path) -> None:
    config, lock, _ = _render(tmp_path, redis_enabled=True)

    first = render_compose_yaml(config, lock)
    second = render_compose_yaml(config, lock)

    assert first == second
    assert first.startswith("x-shopstack:")
    assert "shopstack.config-digest:" in first
    assert "shopstack-shop-db-data:" in first
    assert "volumes:" in first


def test_compose_document_is_sorted_and_traceable(tmp_path: Path) -> None:
    _config, _lock, stack = _render(tmp_path, redis_enabled=True)

    document = compose_document(stack)

    assert document["x-shopstack"]["project"] == "org/shop"
    assert document["x-shopstack"]["catalog-sha256"].startswith("sha256:")
    assert document["x-shopstack"]["configuration-schema-version"] == 1
    assert list(document["services"]) == sorted(document["services"])
    web_labels = document["services"]["web"]["labels"]
    assert web_labels["shopstack.project"] == "org/shop"
    assert web_labels["shopstack.component"] == "web"
    assert web_labels["shopstack.config-digest"] == stack.services["web"].config_digest()
    assert document["volumes"] == {
        "shopstack-shop-cache-data": None,
        "shopstack-shop-db-data": None,
    }


def test_config_digest_changes_with_environment_and_not_with_image(
    tmp_path: Path,
) -> None:
    _, _, stack = _render(tmp_path)
    service = stack.services["db"]

    changed = service.model_copy(update={"environment": {**service.environment, "EXTRA": "x"}})
    same_image = service.model_copy(update={"image": "other:1@sha256:" + "a" * 64})

    assert service.config_digest() != changed.config_digest()
    assert service.config_digest() == same_image.config_digest()


def test_mysql_renders_mysql_environment(tmp_path: Path) -> None:
    _, _, stack = _render(tmp_path, database_engine="mysql")

    environment = stack.services["db"].environment
    assert environment["MYSQL_DATABASE"] == "shop"
    assert environment["MYSQL_USER"] == "shopstack"
    assert environment["MYSQL_PASSWORD"] == "${DATABASE_PASSWORD}"
    assert stack.services["db"].volumes == ["shopstack-shop-db-data:/var/lib/mysql"]


def test_postgresql_environment_and_data_path_are_defined() -> None:
    environment = render_module._database_environment("postgresql", "shop")

    assert environment["POSTGRES_DB"] == "shop"
    assert environment["POSTGRES_USER"] == "shopstack"
    assert environment["POSTGRES_PASSWORD"] == "${DATABASE_PASSWORD}"
    assert render_module._DB_DATA_PATHS["postgresql"] == "/var/lib/postgresql/data"

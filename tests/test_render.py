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
from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config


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
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    return loaded.config, lock, render_stack(loaded.config, lock)


def test_render_produces_database_application_and_cache_services(tmp_path: Path) -> None:
    _, _, stack = _render(tmp_path, redis_enabled=True)

    assert set(stack.services) == {"app", "cache", "db"}
    assert stack.services["db"].kind == ServiceKind.DATABASE
    assert stack.services["db"].stateful is True
    assert stack.services["db"].volumes == ["shopstack-shop-db-data:/var/lib/mysql"]
    assert stack.services["db"].environment["MARIADB_DATABASE"] == "shop"
    assert stack.services["db"].environment["MARIADB_PASSWORD"] == "${DATABASE_PASSWORD}"

    assert stack.services["app"].kind == ServiceKind.APPLICATION
    assert stack.services["app"].depends_on == ["db"]
    assert stack.services["app"].environment["DB_HOST"] == "db"
    assert stack.services["app"].ports == [
        f"127.0.0.1:{stack.ingress.upstream_port}:80"  # type: ignore[union-attr]
    ]
    assert stack.services["app"].environment["PS_DOMAIN"] == "shop.example.com"
    assert stack.services["app"].environment["PS_SHOP_NAME"] == "Example Shop"
    assert stack.services["app"].environment["PS_ENABLE_SSL"] == "0"
    assert "PS_ADMIN_PASSWORD" not in stack.services["app"].environment
    assert stack.services["app"].volumes == [
        "shopstack-shop-app-config-data:/var/www/html/app/config",
        "shopstack-shop-app-var-data:/var/www/html/var",
        "shopstack-shop-app-img-data:/var/www/html/img",
        "shopstack-shop-app-upload-data:/var/www/html/upload",
        "shopstack-shop-app-download-data:/var/www/html/download",
        "shopstack-shop-app-modules-data:/var/www/html/modules",
        "shopstack-shop-app-override-data:/var/www/html/override",
        "shopstack-shop-app-themes-data:/var/www/html/themes",
        "shopstack-shop-app-translations-data:/var/www/html/translations",
        "shopstack-shop-app-mails-data:/var/www/html/mails",
        "shopstack-shop-app-config-themes-data:/var/www/html/config/themes",
    ]
    assert stack.services["app"].stateful is True
    assert stack.ingress is not None
    assert stack.ingress.server == "nginx"
    assert stack.ingress.version == TEST_NGINX_VERSION
    assert "proxy_pass http://127.0.0.1:" in stack.ingress.config_text

    assert stack.services["cache"].kind == ServiceKind.CACHE
    assert stack.services["cache"].stateful is True


def test_render_omits_cache_when_redis_disabled(tmp_path: Path) -> None:
    _, _, stack = _render(tmp_path, redis_enabled=False)

    assert "cache" not in stack.services


def test_render_uses_immutable_image_references(tmp_path: Path) -> None:
    _, lock, stack = _render(tmp_path)

    assert stack.services["db"].image == lock.components.database.image.reference
    assert stack.services["app"].image == "shopstack-app-org-shop:8.2.0"
    assert "@sha256:" in stack.services["db"].image
    assert stack.ingress is not None
    assert stack.ingress.version == lock.components.web.version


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
    app_labels = document["services"]["app"]["labels"]
    assert app_labels["shopstack.project"] == "org/shop"
    assert app_labels["shopstack.component"] == "app"
    assert app_labels["shopstack.config-digest"] == stack.services["app"].config_digest()
    assert "web" not in document["services"]
    assert document["volumes"] == {
        "shopstack-shop-app-config-data": None,
        "shopstack-shop-app-download-data": None,
        "shopstack-shop-app-img-data": None,
        "shopstack-shop-app-modules-data": None,
        "shopstack-shop-app-override-data": None,
        "shopstack-shop-app-themes-data": None,
        "shopstack-shop-app-translations-data": None,
        "shopstack-shop-app-mails-data": None,
        "shopstack-shop-app-config-themes-data": None,
        "shopstack-shop-app-upload-data": None,
        "shopstack-shop-app-var-data": None,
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


def test_render_includes_admin_password_when_declared(tmp_path: Path) -> None:
    root = tmp_path / "with-admin"
    root.mkdir()
    (root / "organisation.toml").write_text(
        'schema_version = 1\nid = "org"\nname = "Example Organisation"\n',
        encoding="utf-8",
    )
    project_dir = root / "projects" / "shop"
    project_dir.mkdir(parents=True)
    (project_dir / "project.toml").write_text(
        """
schema_version = 1
id = "shop"
name = "Example Shop"
organisation = "org"
domains = ["shop.example.com"]

[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"

[[secrets]]
name = "ADMIN_PASSWORD"
purpose = "Initial admin password"

[settings.application]
version_policy = "pinned"
version = "8.2.0"
""".lstrip(),
        encoding="utf-8",
    )
    from shopstack.config import load_configuration

    config = load_configuration(root, project_id="shop")[0].config
    from tests.support import TEST_NGINX_VERSION, fixture_catalog

    lock = resolve_lock(
        config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="rev",
        installed_web_server_version=TEST_NGINX_VERSION,
    )
    stack = render_stack(config, lock)
    assert stack.services["app"].environment["PS_ADMIN_PASSWORD"] == "${ADMIN_PASSWORD}"

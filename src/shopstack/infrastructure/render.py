"""Deterministic Docker Compose rendering from configuration and a deployment lock."""

from __future__ import annotations

from typing import Any

import yaml

from shopstack.application.prestashop import artifact_image_name
from shopstack.config.models import ResolvedConfiguration
from shopstack.infrastructure.components import DesiredService, DesiredStack, ServiceKind
from shopstack.ingress import render_ingress
from shopstack.versioning.models import DeploymentLock

_DB_DATA_PATHS = {
    "mariadb": "/var/lib/mysql",
    "mysql": "/var/lib/mysql",
    "postgresql": "/var/lib/postgresql/data",
}
_DB_PORTS = {"mariadb": "3306", "mysql": "3306", "postgresql": "5432"}
_APP_DB_USER = "shopstack"
_APP_PERSISTENT_PATHS = {
    "config": "/var/www/html/app/config",
    "var": "/var/www/html/var",
    "img": "/var/www/html/img",
    "upload": "/var/www/html/upload",
    "download": "/var/www/html/download",
    "modules": "/var/www/html/modules",
    "override": "/var/www/html/override",
    "themes": "/var/www/html/themes",
    "translations": "/var/www/html/translations",
    "mails": "/var/www/html/mails",
    "config-themes": "/var/www/html/config/themes",
}


def _database_name(project_id: str) -> str:
    return project_id.replace("-", "_")


def _volume_name(project_id: str, component: str) -> str:
    return f"shopstack-{project_id}-{component}-data"


def _database_environment(engine: str, project_id: str) -> dict[str, str]:
    db_name = _database_name(project_id)
    if engine == "mariadb":
        return {
            "MARIADB_DATABASE": db_name,
            "MARIADB_USER": _APP_DB_USER,
            "MARIADB_PASSWORD": "${DATABASE_PASSWORD}",
            "MARIADB_ROOT_PASSWORD": "${DATABASE_PASSWORD}",
        }
    if engine == "mysql":
        return {
            "MYSQL_DATABASE": db_name,
            "MYSQL_USER": _APP_DB_USER,
            "MYSQL_PASSWORD": "${DATABASE_PASSWORD}",
            "MYSQL_ROOT_PASSWORD": "${DATABASE_PASSWORD}",
        }
    return {
        "POSTGRES_DB": db_name,
        "POSTGRES_USER": _APP_DB_USER,
        "POSTGRES_PASSWORD": "${DATABASE_PASSWORD}",
    }


def render_stack(config: ResolvedConfiguration, lock: DeploymentLock) -> DesiredStack:
    """Render the desired infrastructure services for a resolved project."""
    components = lock.components
    project_id = config.project_id
    services: dict[str, DesiredService] = {}

    engine = components.database.engine
    database_environment = _database_environment(engine, project_id)
    services["db"] = DesiredService(
        name="db",
        image=components.database.image.reference,
        kind=ServiceKind.DATABASE,
        environment=database_environment,
        volumes=[f"{_volume_name(project_id, 'db')}:{_DB_DATA_PATHS[engine]}"],
        stateful=True,
    )

    ingress = render_ingress(config, lock)
    declared_secrets = {secret.name for secret in config.secrets}
    app_environment = {
        "APP_ENV": "production",
        "DB_HOST": "db",
        "DB_PORT": _DB_PORTS[engine],
        "DB_NAME": _database_name(project_id),
        "DB_USER": _APP_DB_USER,
        "DB_PASSWORD": "${DATABASE_PASSWORD}",
        "PS_DOMAIN": config.domains[0],
        "PS_SHOP_NAME": config.project_name,
        "PS_ADMIN_EMAIL": f"admin@{config.domains[0]}",
        "PS_ENABLE_SSL": "1" if config.settings.tls.enabled else "0",
    }
    if "ADMIN_PASSWORD" in declared_secrets:
        app_environment["PS_ADMIN_PASSWORD"] = "${ADMIN_PASSWORD}"
    app_volumes = [
        f"{_volume_name(project_id, f'app-{component}')}:{path}"
        for component, path in _APP_PERSISTENT_PATHS.items()
    ]
    services["app"] = DesiredService(
        name="app",
        image=artifact_image_name(
            config.organisation_id,
            config.project_id,
            components.application.version,
        ),
        kind=ServiceKind.APPLICATION,
        environment=app_environment,
        ports=[f"{ingress.upstream_host}:{ingress.upstream_port}:80"],
        volumes=app_volumes,
        depends_on=["db"],
        stateful=True,
    )

    if components.services.redis is not None:
        services["cache"] = DesiredService(
            name="cache",
            image=components.services.redis.image.reference,
            kind=ServiceKind.CACHE,
            volumes=[f"{_volume_name(project_id, 'cache')}:/data"],
            stateful=True,
        )

    return DesiredStack(
        project=f"{lock.project.organisation_id}/{lock.project.project_id}",
        compose_project_name=f"{lock.project.organisation_id}-{lock.project.project_id}",
        platform=lock.platform,
        catalog_sha256=lock.compatibility.catalog_sha256,
        configuration_schema_version=lock.configuration_schema_version,
        shopstack_version=lock.shopstack.version,
        services=services,
        ingress=ingress,
    )


def compose_document(stack: DesiredStack) -> dict[str, Any]:
    """Build a deterministic Compose document from a desired stack."""
    services: dict[str, Any] = {}
    volumes: set[str] = set()

    for name in sorted(stack.services):
        service = stack.services[name]
        entry: dict[str, Any] = {"image": service.image}
        if service.command:
            entry["command"] = list(service.command)
        if service.environment:
            entry["environment"] = dict(sorted(service.environment.items()))
        if service.ports:
            entry["ports"] = list(service.ports)
        if service.volumes:
            entry["volumes"] = list(service.volumes)
            for volume in service.volumes:
                volumes.add(volume.split(":", 1)[0])
        if service.depends_on:
            entry["depends_on"] = list(service.depends_on)
        entry["labels"] = {
            "shopstack.project": stack.project,
            "shopstack.component": name,
            "shopstack.config-digest": service.config_digest(),
        }
        services[name] = entry

    document: dict[str, Any] = {
        "x-shopstack": {
            "project": stack.project,
            "platform": stack.platform,
            "catalog-sha256": stack.catalog_sha256,
            "configuration-schema-version": stack.configuration_schema_version,
            "shopstack-version": stack.shopstack_version,
        },
        "services": services,
    }
    if volumes:
        document["volumes"] = {name: None for name in sorted(volumes)}
    return document


def compose_yaml(document: dict[str, Any]) -> str:
    """Serialize a Compose document to deterministic YAML."""
    return yaml.safe_dump(
        document,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=False,
    )


def render_compose_yaml(config: ResolvedConfiguration, lock: DeploymentLock) -> str:
    """Render a project's Compose definition to deterministic YAML."""
    return compose_yaml(compose_document(render_stack(config, lock)))

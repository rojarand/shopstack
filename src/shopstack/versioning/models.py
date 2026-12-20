"""Schemas for compatibility metadata, deployment locks and locked images."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from shopstack.config.models import (
    ApplicationType,
    DatabaseEngine,
    Domain,
    Identifier,
    MailProvider,
    SchemaBase,
    WebServer,
)

Sha256Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
ArchiveUrl = Annotated[str, Field(min_length=1, max_length=2048, pattern=r"^https://")]
VersionString = Annotated[
    str,
    Field(pattern=r"^[0-9]+(?:\.[0-9]+){1,3}(?:-[0-9A-Za-z.-]+)?$", max_length=64),
]
MinorVersion = Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+$")]
PlatformName = Annotated[str, Field(pattern=r"^linux/(?:amd64|arm64)$")]
ImageRepository = Annotated[
    str,
    Field(
        pattern=r"^[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)*(?::[0-9]+)?$",
        max_length=255,
    ),
]
ImageTag = Annotated[
    str,
    Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$"),
]
NonEmptyText = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S(?:.*\S)?$")]


class CatalogRelease(SchemaBase):
    """A pinned container image release available in the compatibility catalog."""

    version: VersionString
    repository: ImageRepository
    tag: ImageTag
    digest: Sha256Digest
    platforms: Annotated[list[PlatformName], Field(min_length=1)]


class ComponentCatalog(SchemaBase):
    """Available releases for one infrastructure component."""

    releases: Annotated[list[CatalogRelease], Field(min_length=1)]


class ComponentsCatalog(SchemaBase):
    """Container image components managed by the initial Docker Compose backend."""

    php: ComponentCatalog
    mariadb: ComponentCatalog
    mysql: ComponentCatalog
    postgresql: ComponentCatalog
    nginx: ComponentCatalog
    redis: ComponentCatalog


class ApplicationReleaseMetadata(SchemaBase):
    """Compatibility metadata for one application release."""

    version: VersionString
    supported_php: Annotated[list[MinorVersion], Field(min_length=1)]
    supported_database_engines: Annotated[list[DatabaseEngine], Field(min_length=1)]
    supported_database_minors: dict[
        DatabaseEngine, Annotated[list[MinorVersion], Field(min_length=1)]
    ]
    supported_web_servers: Annotated[list[WebServer], Field(min_length=1)]
    archive_url: ArchiveUrl | None = None
    archive_sha256: Sha256Digest | None = None

    def compatibility_problem(
        self,
        *,
        php_minor: str,
        database_engine: DatabaseEngine,
        web_server: WebServer,
        database_minor: str | None = None,
    ) -> str | None:
        """Return the first compatibility problem, or None when compatible."""
        if php_minor not in self.supported_php:
            return f"PHP {php_minor} is not supported"
        if database_engine not in self.supported_database_engines:
            return f"database engine '{database_engine}' is not supported"
        supported_minors = self.supported_database_minors.get(database_engine)
        if supported_minors is None or not supported_minors:
            return f"no supported versions are declared for database engine '{database_engine}'"
        if database_minor is not None and database_minor not in supported_minors:
            return (
                f"database version minor '{database_minor}' for engine "
                f"'{database_engine}' is not supported"
            )
        if web_server not in self.supported_web_servers:
            return f"web server '{web_server}' is not supported"
        return None


class ApplicationCatalog(SchemaBase):
    """Available releases for one application integration."""

    releases: Annotated[list[ApplicationReleaseMetadata], Field(min_length=1)]


class ApplicationsCatalog(SchemaBase):
    """Application integrations known to version resolution."""

    prestashop: ApplicationCatalog


class CatalogPlatformMetadata(SchemaBase):
    """Supported target platforms and Docker Compose compatibility range."""

    supported: Annotated[list[PlatformName], Field(min_length=1)]
    compose_compatibility: NonEmptyText


class CompatibilityCatalog(SchemaBase):
    """Version compatibility metadata supplied with Shopstack."""

    schema_version: Literal[1]
    platforms: CatalogPlatformMetadata
    applications: ApplicationsCatalog
    components: ComponentsCatalog


class LockedImage(SchemaBase):
    """An immutable container image reference and digest."""

    repository: ImageRepository
    tag: ImageTag
    digest: Sha256Digest

    @property
    def reference(self) -> str:
        """Return the fully qualified immutable image reference."""
        return f"{self.repository}:{self.tag}@{self.digest}"


class LockedShopstack(SchemaBase):
    """Shopstack release metadata recorded in a lock."""

    version: NonEmptyText
    revision: NonEmptyText


class LockedProject(SchemaBase):
    """Project identity recorded in a lock."""

    organisation_id: Identifier
    project_id: Identifier
    customisation_revision: NonEmptyText | None = None


class LockedCompatibility(SchemaBase):
    """Compatibility metadata identity recorded in a lock."""

    catalog_schema_version: Literal[1]
    catalog_sha256: Sha256Digest
    compose_compatibility: NonEmptyText


class LockedApplication(SchemaBase):
    """Exact resolved application version."""

    type: ApplicationType
    version: VersionString
    checksum: Sha256Digest | None = None


class LockedComponent(SchemaBase):
    """Exact version and immutable container image for a component."""

    version: VersionString
    image: LockedImage


class LockedDatabase(LockedComponent):
    """Exact resolved database engine and version."""

    engine: DatabaseEngine


class LockedWeb(LockedComponent):
    """Exact resolved web server and version."""

    server: WebServer


class LockedMail(SchemaBase):
    """Configured external mail integration."""

    provider: MailProvider
    host: Domain


class LockedServices(SchemaBase):
    """Resolved optional services."""

    redis: LockedComponent | None = None
    mail: LockedMail | None = None


class LockedComponents(SchemaBase):
    """All resolved components for a project."""

    application: LockedApplication
    php: LockedComponent
    database: LockedDatabase
    web: LockedWeb
    services: LockedServices = Field(default_factory=LockedServices)


class DeploymentLock(SchemaBase):
    """Generated deployment lock recorded for exact reproducibility."""

    schema_version: Literal[1]
    configuration_schema_version: Literal[1]
    shopstack: LockedShopstack
    project: LockedProject
    platform: PlatformName
    compatibility: LockedCompatibility
    components: LockedComponents

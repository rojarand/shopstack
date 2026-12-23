"""Schema models for global, organisation and project configuration."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

IDENTIFIER_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
SECRET_NAME_PATTERN = r"^[A-Z][A-Z0-9_]*$"
DOMAIN_PATTERN = r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
COMPONENT_VERSION_PATTERN = r"^[0-9]+(?:\.[0-9]+){1,3}$"
PHP_VERSION_PATTERN = r"^[0-9]+\.[0-9]+$"
MEMORY_PATTERN = r"^[1-9][0-9]*[KMG]$"
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

Identifier = Annotated[str, Field(min_length=1, max_length=63, pattern=IDENTIFIER_PATTERN)]
DisplayName = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^\S(?:.*\S)?$")]
Description = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S(?:.*\S)?$")]
Domain = Annotated[str, Field(pattern=DOMAIN_PATTERN, max_length=253)]
SecretName = Annotated[str, Field(pattern=SECRET_NAME_PATTERN)]
ComponentVersion = Annotated[str, Field(pattern=COMPONENT_VERSION_PATTERN)]
VersionPolicy = Literal["latest-stable", "latest-patch", "pinned"]
ApplicationType = Literal["prestashop"]
DatabaseEngine = Literal["mariadb", "mysql", "postgresql"]
WebServer = Literal["nginx"]
MailProvider = Literal["mailcow"]
TlsProvider = Literal["letsencrypt"]
TlsChallenge = Literal["http-01", "dns-01"]
DnsProvider = Annotated[
    str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=1, max_length=63)
]
BackupDestinationType = Literal["google-drive", "sftp"]
BackupHost = Annotated[
    str,
    Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?$"),
]
BackupRemote = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"),
]
BackupPath = Annotated[str, Field(min_length=1, max_length=1024, pattern=r"^\S(?:.*\S)?$")]
BackupUser = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$"),
]
DeploymentEnvironment = Literal["development", "staging", "production"]


class SchemaBase(BaseModel):
    """Strict, immutable base model for all configuration schemas."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ApplicationSettings(SchemaBase):
    """Application integration selection and version policy."""

    type: ApplicationType = "prestashop"
    version_policy: VersionPolicy = "latest-stable"
    version: ComponentVersion | None = None


class RuntimeSettings(SchemaBase):
    """Application runtime requirements. This is independent of Shopstack's Python."""

    php: Annotated[str, Field(pattern=PHP_VERSION_PATTERN)] = "8.2"
    memory_limit: Annotated[str, Field(pattern=MEMORY_PATTERN)] = "512M"


class DatabaseSettings(SchemaBase):
    """Database engine selection and version policy."""

    engine: DatabaseEngine = "mariadb"
    version_policy: VersionPolicy = "latest-stable"
    version: ComponentVersion | None = None


class WebSettings(SchemaBase):
    """Web server or reverse proxy selection."""

    server: WebServer = "nginx"


class RedisSettings(SchemaBase):
    """Optional Redis/cache service."""

    enabled: bool = False
    maxmemory: Annotated[str, Field(pattern=MEMORY_PATTERN)] = "256M"


class MailSettings(SchemaBase):
    """Optional external mail integration."""

    enabled: bool = False
    provider: MailProvider | None = None
    host: Domain | None = None


class ServicesSettings(SchemaBase):
    """Optional services. All are disabled unless explicitly enabled."""

    redis: RedisSettings = Field(default_factory=RedisSettings)
    mail: MailSettings = Field(default_factory=MailSettings)


class TlsSettings(SchemaBase):
    """TLS certificate strategy."""

    enabled: bool = False
    provider: TlsProvider | None = None
    challenge: TlsChallenge | None = None
    email: Annotated[str, Field(pattern=EMAIL_PATTERN)] | None = None
    dns_provider: DnsProvider | None = None


class BackupDestinationSettings(SchemaBase):
    """A configured backup destination, its location and secret references."""

    name: Identifier
    type: BackupDestinationType
    remote: BackupRemote | None = None
    user: BackupUser | None = None
    host: BackupHost | None = None
    path: BackupPath | None = None
    required_secrets: Annotated[list[SecretName], Field(min_length=1)]


class BackupSettings(SchemaBase):
    """Backup scheduling, retention, destinations and encryption references."""

    enabled: bool = False
    schedule: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    timezone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    retention_days: Annotated[int, Field(ge=1, le=3650)] = 30
    destinations: list[BackupDestinationSettings] = Field(default_factory=list)


class ResourceSettings(SchemaBase):
    """Resource limits for project workloads."""

    cpu_limit: Annotated[float, Field(gt=0)] | None = None
    memory_limit: Annotated[str, Field(pattern=MEMORY_PATTERN)] | None = None


class DeploymentSettings(SchemaBase):
    """Deployment safety and retention policy."""

    environment: DeploymentEnvironment = "production"
    keep_releases: Annotated[int, Field(ge=1, le=100)] = 3
    require_destructive_confirmation: bool = True


class Settings(SchemaBase):
    """Settings shared by global defaults, organisation defaults and projects."""

    application: ApplicationSettings = Field(default_factory=ApplicationSettings)
    runtime: RuntimeSettings = Field(default_factory=RuntimeSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    web: WebSettings = Field(default_factory=WebSettings)
    services: ServicesSettings = Field(default_factory=ServicesSettings)
    tls: TlsSettings = Field(default_factory=TlsSettings)
    backup: BackupSettings = Field(default_factory=BackupSettings)
    resources: ResourceSettings = Field(default_factory=ResourceSettings)
    deployment: DeploymentSettings = Field(default_factory=DeploymentSettings)


class GlobalConfig(SchemaBase):
    """Global defaults layer."""

    schema_version: Literal[1]
    defaults: Settings = Field(default_factory=Settings)


class OrganisationConfig(SchemaBase):
    """Organisation identity and defaults layer."""

    schema_version: Literal[1]
    id: Identifier
    name: DisplayName
    defaults: Settings = Field(default_factory=Settings)


class SecretReference(SchemaBase):
    """An explicit declared secret requirement."""

    name: SecretName
    purpose: Description


class ProjectConfig(SchemaBase):
    """Project identity, domains, secret declarations and settings layer."""

    schema_version: Literal[1]
    id: Identifier
    name: DisplayName
    organisation: Identifier
    domains: Annotated[list[Domain], Field(min_length=1)]
    secrets: list[SecretReference] = Field(default_factory=list)
    settings: Settings = Field(default_factory=Settings)


class ResolvedConfiguration(SchemaBase):
    """Fully merged and validated project configuration."""

    schema_version: Literal[1] = 1
    organisation_id: Identifier
    organisation_name: DisplayName
    project_id: Identifier
    project_name: DisplayName
    domains: Annotated[list[Domain], Field(min_length=1)]
    secrets: list[SecretReference]
    settings: Settings

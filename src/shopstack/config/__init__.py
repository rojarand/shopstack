"""Configuration schemas, deterministic loading and secret-file validation."""

from shopstack.config.edit import (
    BackupDestinationEdit,
    configure_backup,
    configure_backup_destinations,
    disable_backup,
    enable_tls,
)
from shopstack.config.errors import ConfigurationError, Diagnostic
from shopstack.config.loader import LoadedConfiguration, load_configuration
from shopstack.config.models import (
    GlobalConfig,
    OrganisationConfig,
    ProjectConfig,
    ResolvedConfiguration,
    Settings,
)
from shopstack.config.scaffold import init_project
from shopstack.config.secrets import (
    SecretFile,
    generate_secret_value,
    load_secret_file,
    resolve_secrets,
    secret_purpose,
)

__all__ = [
    "BackupDestinationEdit",
    "ConfigurationError",
    "Diagnostic",
    "GlobalConfig",
    "LoadedConfiguration",
    "OrganisationConfig",
    "ProjectConfig",
    "ResolvedConfiguration",
    "SecretFile",
    "Settings",
    "configure_backup",
    "configure_backup_destinations",
    "disable_backup",
    "enable_tls",
    "generate_secret_value",
    "init_project",
    "load_configuration",
    "load_secret_file",
    "resolve_secrets",
    "secret_purpose",
]

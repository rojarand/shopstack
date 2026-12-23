"""Configuration schemas, deterministic loading and secret-file validation."""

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
from shopstack.config.secrets import SecretFile, load_secret_file, resolve_secrets

__all__ = [
    "ConfigurationError",
    "Diagnostic",
    "GlobalConfig",
    "LoadedConfiguration",
    "OrganisationConfig",
    "ProjectConfig",
    "ResolvedConfiguration",
    "SecretFile",
    "Settings",
    "init_project",
    "load_configuration",
    "load_secret_file",
    "resolve_secrets",
]

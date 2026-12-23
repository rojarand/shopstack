"""Compatibility metadata loading and validation."""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any, get_args

from pydantic import ValidationError

from shopstack.config.models import WebServer
from shopstack.versioning.errors import CatalogError
from shopstack.versioning.models import (
    ApplicationCatalog,
    ApplicationReleaseMetadata,
    CatalogRelease,
    CompatibilityCatalog,
    ComponentCatalog,
)
from shopstack.versioning.versions import parse_version


@dataclass(frozen=True)
class LoadedCatalog:
    """Validated compatibility metadata together with its content digest."""

    catalog: CompatibilityCatalog
    sha256: str
    source: str


def _format_validation_error(source: str, error: ValidationError) -> CatalogError:
    messages: list[str] = []
    for item in error.errors(include_url=False, include_input=False):
        field = ".".join(str(part) for part in item["loc"]) or "<root>"
        messages.append(f"{source}: {field}: {item['msg']}")
    return CatalogError(messages)


def _component_map(catalog: CompatibilityCatalog) -> dict[str, ComponentCatalog]:
    components = catalog.components
    return {
        "php": components.php,
        "mariadb": components.mariadb,
        "mysql": components.mysql,
        "postgresql": components.postgresql,
        "redis": components.redis,
    }


def _check_releases(
    source: str,
    label: str,
    releases: list[CatalogRelease],
    supported_platforms: set[str],
    errors: list[str],
) -> None:
    seen_versions: set[str] = set()
    for index, release in enumerate(releases):
        if release.version in seen_versions:
            errors.append(
                f"{source}: {label}.releases[{index}].version: "
                f"duplicate release '{release.version}'"
            )
        seen_versions.add(release.version)

        seen_platforms: set[str] = set()
        for platform_index, platform in enumerate(release.platforms):
            if platform in seen_platforms:
                errors.append(
                    f"{source}: {label}.releases[{index}].platforms[{platform_index}]: "
                    f"duplicate platform '{platform}'"
                )
            seen_platforms.add(platform)
            if platform not in supported_platforms:
                errors.append(
                    f"{source}: {label}.releases[{index}].platforms[{platform_index}]: "
                    f"platform '{platform}' is not listed in platforms.supported"
                )


def _check_application_releases(
    source: str,
    catalog: CompatibilityCatalog,
    applications: list[ApplicationReleaseMetadata],
    component_map: dict[str, ComponentCatalog],
    errors: list[str],
) -> None:
    php_minors = {
        parse_version(release.version).major_minor for release in catalog.components.php.releases
    }
    seen_versions: set[str] = set()

    for index, release in enumerate(applications):
        label = f"applications.prestashop.releases[{index}]"
        if release.version in seen_versions:
            errors.append(f"{source}: {label}.version: duplicate release '{release.version}'")
        seen_versions.add(release.version)

        if (release.archive_url is None) != (release.archive_sha256 is None):
            errors.append(
                f"{source}: {label}: archive_url and archive_sha256 must both be set or both unset"
            )

        for php_index, php_minor in enumerate(release.supported_php):
            if php_minor not in php_minors:
                errors.append(
                    f"{source}: {label}.supported_php[{php_index}]: "
                    f"no PHP releases exist for minor '{php_minor}'"
                )

        engines = set(release.supported_database_engines)
        minor_engines = set(release.supported_database_minors)
        if engines != minor_engines:
            errors.append(
                f"{source}: {label}.supported_database_minors: "
                "keys must match supported_database_engines"
            )
        for engine in sorted(engines):
            minors = release.supported_database_minors.get(engine, [])
            component = component_map.get(engine)
            if component is None:
                errors.append(
                    f"{source}: {label}.supported_database_engines: "
                    f"unknown database engine '{engine}'"
                )
                continue
            available_minors = {
                parse_version(item.version).major_minor for item in component.releases
            }
            for minor_index, minor in enumerate(minors):
                if minor not in available_minors:
                    errors.append(
                        f"{source}: {label}.supported_database_minors.{engine}[{minor_index}]: "
                        f"no releases exist for minor '{minor}'"
                    )

        supported_web_servers = set(get_args(WebServer))
        for server_index, server in enumerate(release.supported_web_servers):
            if server not in supported_web_servers:
                errors.append(
                    f"{source}: {label}.supported_web_servers[{server_index}]: "
                    f"unknown web server '{server}'"
                )


def _validate_catalog(catalog: CompatibilityCatalog, source: str) -> None:
    errors: list[str] = []

    seen_platforms: set[str] = set()
    for index, platform in enumerate(catalog.platforms.supported):
        if platform in seen_platforms:
            errors.append(
                f"{source}: platforms.supported[{index}]: duplicate platform '{platform}'"
            )
        seen_platforms.add(platform)
    supported_platforms = seen_platforms

    component_map = _component_map(catalog)
    for component_name, component in component_map.items():
        _check_releases(
            source,
            f"components.{component_name}",
            component.releases,
            supported_platforms,
            errors,
        )

    _check_application_releases(
        source,
        catalog,
        catalog.applications.prestashop.releases,
        component_map,
        errors,
    )

    if errors:
        raise CatalogError(errors)


def _parse_catalog(raw: bytes, source: str) -> CompatibilityCatalog:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CatalogError(f"{source}: compatibility catalog is not valid UTF-8") from exc

    try:
        data: dict[str, Any] = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise CatalogError(f"{source}: invalid TOML: {exc}") from exc

    try:
        return CompatibilityCatalog.model_validate(data)
    except ValidationError as exc:
        raise _format_validation_error(source, exc) from exc


def find_application_release(
    catalog: CompatibilityCatalog,
    application_type: str,
    version: str,
) -> ApplicationReleaseMetadata | None:
    """Find an application release in the catalog by type and exact version."""
    application_catalog: ApplicationCatalog = getattr(catalog.applications, application_type)
    for release in application_catalog.releases:
        if release.version == version:
            return release
    return None


def load_compatibility_catalog(path: Path | None = None) -> LoadedCatalog:
    """Load and validate the built-in or an explicit compatibility catalog."""
    if path is None:
        resource = resources.files("shopstack.data").joinpath("compatibility.toml")
        source = "shopstack/data/compatibility.toml"
        try:
            raw = resource.read_bytes()
        except OSError as exc:
            raise CatalogError(f"{source}: cannot read compatibility catalog") from exc
    else:
        source = str(path)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            reason = exc.strerror or exc.__class__.__name__
            raise CatalogError(f"{source}: cannot read compatibility catalog: {reason}") from exc

    catalog = _parse_catalog(raw, source)
    _validate_catalog(catalog, source)
    sha256 = f"sha256:{hashlib.sha256(raw).hexdigest()}"
    return LoadedCatalog(catalog=catalog, sha256=sha256, source=source)

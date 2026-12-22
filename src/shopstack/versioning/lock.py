"""Deployment lock serialization, validation and restore-mode handling."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, get_args

from pydantic import ValidationError

from shopstack.config.models import ApplicationType, ResolvedConfiguration, WebServer
from shopstack.versioning.catalog import LoadedCatalog
from shopstack.versioning.errors import LockError
from shopstack.versioning.models import (
    ApplicationCatalog,
    ApplicationReleaseMetadata,
    CatalogRelease,
    DeploymentLock,
    LockedImage,
)
from shopstack.versioning.versions import parse_version


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key '{key}'")
        result[key] = value
    return result


def serialize_lock(lock: DeploymentLock) -> str:
    """Serialize a deployment lock deterministically."""
    data = lock.model_dump(mode="json")
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def write_lock(lock: DeploymentLock, path: Path) -> None:
    """Write a deterministic deployment lock to disk atomically."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(serialize_lock(lock), encoding="utf-8")
    os.replace(tmp, path)


def _format_lock_validation_error(source: str, error: ValidationError) -> LockError:
    messages: list[str] = []
    for item in error.errors(include_url=False, include_input=False):
        field = ".".join(str(part) for part in item["loc"]) or "<root>"
        messages.append(f"{source}: {field}: {item['msg']}")
    return LockError(messages)


def validate_lock_target(
    lock: DeploymentLock,
    *,
    organisation_id: str,
    project_id: str,
    platform: str,
) -> DeploymentLock:
    """Validate that a lock belongs to the selected project and target platform."""
    errors: list[str] = []
    if (lock.project.organisation_id, lock.project.project_id) != (
        organisation_id,
        project_id,
    ):
        errors.append(
            f"lock belongs to project '{lock.project.organisation_id}/"
            f"{lock.project.project_id}' but configuration is for "
            f"'{organisation_id}/{project_id}'"
        )
    if lock.platform != platform:
        errors.append(f"lock targets platform '{lock.platform}' but '{platform}' was requested")
    if errors:
        raise LockError(errors)
    return lock


def load_lock(path: Path) -> DeploymentLock:
    """Load and schema-validate an existing deployment lock."""
    path = Path(path)
    source = str(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else "file is not valid UTF-8"
        raise LockError(
            f"{source}: cannot read lock file: {reason or exc.__class__.__name__}"
        ) from exc

    try:
        data = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
    except (json.JSONDecodeError, ValueError) as exc:
        raise LockError(f"{source}: invalid lock JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise LockError(f"{source}: lock file root must be a JSON object")

    try:
        return DeploymentLock.model_validate(data)
    except ValidationError as exc:
        raise _format_lock_validation_error(source, exc) from exc


def _find_application_release(
    catalog: LoadedCatalog,
    application_type: ApplicationType,
    version: str,
) -> ApplicationReleaseMetadata | None:
    application_catalog: ApplicationCatalog = getattr(
        catalog.catalog.applications, application_type
    )
    for release in application_catalog.releases:
        if release.version == version:
            return release
    return None


def _find_component_release(
    releases: list[CatalogRelease],
    version: str,
) -> CatalogRelease | None:
    for release in releases:
        if release.version == version:
            return release
    return None


def _check_component(
    *,
    catalog: LoadedCatalog,
    label: str,
    version: str,
    image: LockedImage,
    releases: list[CatalogRelease],
    target_platform: str,
    errors: list[str],
) -> None:
    release = _find_component_release(releases, version)
    if release is None:
        errors.append(
            f"recorded {label} version '{version}' is unavailable in the compatibility catalog"
        )
        return
    if target_platform not in release.platforms:
        errors.append(
            f"recorded {label} version '{version}' is not available for platform "
            f"'{target_platform}'"
        )
    if (
        image.repository != release.repository
        or image.tag != release.tag
        or image.digest != release.digest
    ):
        errors.append(
            f"recorded image for {label} version '{version}' does not match the "
            "compatibility catalog"
        )


def validate_lock_for_restore(
    lock: DeploymentLock,
    catalog: LoadedCatalog,
    *,
    target_platform: str,
    config: ResolvedConfiguration | None = None,
    installed_web_server_version: str | None = None,
) -> DeploymentLock:
    """Validate an existing lock for restore without resolving newer versions."""
    errors: list[str] = []

    if target_platform not in catalog.catalog.platforms.supported:
        supported = ", ".join(catalog.catalog.platforms.supported)
        errors.append(
            f"restore target platform '{target_platform}' is not supported by the "
            f"compatibility catalog; supported platforms: {supported}"
        )
    if lock.platform != target_platform:
        errors.append(
            f"lock targets platform '{lock.platform}' but restore target platform "
            f"is '{target_platform}'"
        )
    if lock.compatibility.catalog_schema_version != catalog.catalog.schema_version:
        errors.append(
            f"lock uses compatibility catalog schema version "
            f"{lock.compatibility.catalog_schema_version} but loaded catalog is "
            f"schema version {catalog.catalog.schema_version}"
        )
    if (
        installed_web_server_version is not None
        and lock.components.web.version != installed_web_server_version
    ):
        errors.append(
            f"lock records web server version '{lock.components.web.version}' but "
            f"installed web server version is '{installed_web_server_version}'"
        )
    if config is not None and (
        lock.project.organisation_id != config.organisation_id
        or lock.project.project_id != config.project_id
    ):
        errors.append(
            f"lock belongs to project '{lock.project.organisation_id}/"
            f"{lock.project.project_id}' but configuration is for "
            f"'{config.organisation_id}/{config.project_id}'"
        )

    components = lock.components
    application_release = _find_application_release(
        catalog,
        components.application.type,
        components.application.version,
    )
    if application_release is None:
        errors.append(
            f"recorded application '{components.application.type}' version "
            f"'{components.application.version}' is unavailable in the compatibility catalog"
        )

    _check_component(
        catalog=catalog,
        label="PHP runtime",
        version=components.php.version,
        image=components.php.image,
        releases=catalog.catalog.components.php.releases,
        target_platform=target_platform,
        errors=errors,
    )

    database_catalog = getattr(catalog.catalog.components, components.database.engine)
    _check_component(
        catalog=catalog,
        label=f"database engine '{components.database.engine}'",
        version=components.database.version,
        image=components.database.image,
        releases=database_catalog.releases,
        target_platform=target_platform,
        errors=errors,
    )

    supported_web_servers = set(get_args(WebServer))
    if components.web.server not in supported_web_servers:
        errors.append(f"recorded web server '{components.web.server}' is not supported")

    if components.services.redis is not None:
        _check_component(
            catalog=catalog,
            label="Redis",
            version=components.services.redis.version,
            image=components.services.redis.image,
            releases=catalog.catalog.components.redis.releases,
            target_platform=target_platform,
            errors=errors,
        )

    if application_release is not None:
        php_minor = parse_version(components.php.version).major_minor
        database_minor = parse_version(components.database.version).major_minor
        problem = application_release.compatibility_problem(
            php_minor=php_minor,
            database_engine=components.database.engine,
            database_minor=database_minor,
            web_server=components.web.server,
        )
        if problem is not None:
            errors.append(
                f"recorded application '{components.application.type}' version "
                f"'{components.application.version}' is incompatible with locked "
                f"components: {problem}"
            )
        if (
            components.application.checksum is not None
            and application_release.archive_sha256 is not None
            and components.application.checksum != application_release.archive_sha256
        ):
            errors.append(
                f"recorded checksum for application '{components.application.type}' "
                f"version '{components.application.version}' does not match the "
                "compatibility catalog"
            )

    if errors:
        raise LockError(errors)
    return lock


def load_lock_for_restore(
    path: Path,
    catalog: LoadedCatalog,
    *,
    target_platform: str,
    config: ResolvedConfiguration | None = None,
    installed_web_server_version: str | None = None,
) -> DeploymentLock:
    """Load and validate an existing lock for restore mode."""
    lock = load_lock(path)
    return validate_lock_for_restore(
        lock,
        catalog,
        target_platform=target_platform,
        config=config,
        installed_web_server_version=installed_web_server_version,
    )

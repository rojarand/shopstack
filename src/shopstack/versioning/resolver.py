"""Deterministic version selection and deployment lock generation."""

from __future__ import annotations

from shopstack.config.models import ResolvedConfiguration, VersionPolicy
from shopstack.versioning.catalog import LoadedCatalog
from shopstack.versioning.errors import VersioningError
from shopstack.versioning.models import (
    ApplicationReleaseMetadata,
    CatalogRelease,
    DeploymentLock,
    LockedApplication,
    LockedCompatibility,
    LockedComponent,
    LockedComponents,
    LockedDatabase,
    LockedImage,
    LockedMail,
    LockedProject,
    LockedServices,
    LockedShopstack,
    LockedWeb,
)
from shopstack.versioning.versions import parse_version, version_sort_key


def _validate_existing_lock(
    config: ResolvedConfiguration,
    existing_lock: DeploymentLock | None,
) -> None:
    if existing_lock is None:
        return
    if (
        existing_lock.project.organisation_id != config.organisation_id
        or existing_lock.project.project_id != config.project_id
    ):
        previous = f"{existing_lock.project.organisation_id}/{existing_lock.project.project_id}"
        current = f"{config.organisation_id}/{config.project_id}"
        raise VersioningError(
            f"existing lock belongs to project '{previous}', cannot update '{current}'"
        )


def _select_application_candidates(
    releases: list[ApplicationReleaseMetadata],
    *,
    policy: VersionPolicy,
    pinned_version: str | None,
    existing_version: str | None,
) -> list[ApplicationReleaseMetadata]:
    if policy == "pinned":
        if pinned_version is None:
            raise VersioningError("pinned application version is missing")
        for release in releases:
            if release.version == pinned_version:
                return [release]
        available = ", ".join(sorted(r.version for r in releases))
        raise VersioningError(
            f"pinned application version '{pinned_version}' was not found in the "
            f"compatibility catalog; available versions: {available}"
        )

    stable = [release for release in releases if parse_version(release.version).stable]
    if policy == "latest-patch" and existing_version is not None:
        baseline_minor = parse_version(existing_version).major_minor
        stable = [
            release
            for release in stable
            if parse_version(release.version).major_minor == baseline_minor
        ]
        if not stable:
            raise VersioningError(
                f"no stable application releases are available for the existing "
                f"minor '{baseline_minor}'"
            )

    return sorted(stable, key=lambda release: version_sort_key(release.version), reverse=True)


def _select_component_candidates(
    releases: list[CatalogRelease],
    *,
    label: str,
    policy: VersionPolicy,
    pinned_version: str | None,
    existing_version: str | None,
    platform: str,
    required_minor: str | None = None,
    allowed_minors: set[str] | None = None,
) -> list[CatalogRelease]:
    platform_releases = [release for release in releases if platform in release.platforms]
    if not platform_releases:
        raise VersioningError(f"no releases for {label} are available for platform '{platform}'")

    if policy == "pinned":
        if pinned_version is None:
            raise VersioningError(f"pinned version for {label} is missing")
        exact = [release for release in platform_releases if release.version == pinned_version]
        if exact:
            pinned_release = exact[0]
            pinned_minor = parse_version(pinned_release.version).major_minor
            if required_minor is not None and pinned_minor != required_minor:
                raise VersioningError(
                    f"pinned version '{pinned_version}' for {label} does not match "
                    f"required minor '{required_minor}'"
                )
            if allowed_minors is not None and pinned_minor not in allowed_minors:
                raise VersioningError(
                    f"pinned version '{pinned_version}' for {label} is incompatible; "
                    f"supported minors are {sorted(allowed_minors)}"
                )
            return exact
        version_exists = any(release.version == pinned_version for release in releases)
        if version_exists:
            raise VersioningError(
                f"pinned version '{pinned_version}' for {label} is not available "
                f"for platform '{platform}'"
            )
        available = ", ".join(sorted(r.version for r in platform_releases))
        raise VersioningError(
            f"pinned version '{pinned_version}' for {label} was not found in the "
            f"compatibility catalog; available versions for {platform}: {available}"
        )

    stable = [release for release in platform_releases if parse_version(release.version).stable]
    if policy == "latest-patch" and existing_version is not None:
        baseline_minor = parse_version(existing_version).major_minor
        stable = [
            release
            for release in stable
            if parse_version(release.version).major_minor == baseline_minor
        ]
        if not stable:
            raise VersioningError(
                f"no stable releases for {label} are available for the existing "
                f"minor '{baseline_minor}' on platform '{platform}'"
            )

    if required_minor is not None:
        stable = [
            release
            for release in stable
            if parse_version(release.version).major_minor == required_minor
        ]
    if allowed_minors is not None:
        stable = [
            release
            for release in stable
            if parse_version(release.version).major_minor in allowed_minors
        ]

    if not stable:
        criteria: list[str] = [f"platform '{platform}'"]
        if required_minor is not None:
            criteria.append(f"minor '{required_minor}'")
        if allowed_minors is not None:
            criteria.append(f"supported minors {sorted(allowed_minors)}")
        raise VersioningError(
            f"no compatible stable release for {label} matches " + ", ".join(criteria)
        )

    return sorted(stable, key=lambda release: version_sort_key(release.version), reverse=True)


def _select_application(
    config: ResolvedConfiguration,
    catalog: LoadedCatalog,
    existing_lock: DeploymentLock | None,
) -> ApplicationReleaseMetadata:
    settings = config.settings
    application_catalog = getattr(catalog.catalog.applications, settings.application.type)
    existing_version: str | None = None
    if (
        existing_lock is not None
        and existing_lock.components.application.type == settings.application.type
    ):
        existing_version = existing_lock.components.application.version

    candidates = _select_application_candidates(
        application_catalog.releases,
        policy=settings.application.version_policy,
        pinned_version=settings.application.version,
        existing_version=existing_version,
    )

    problems: list[str] = []
    for candidate in candidates:
        problem = candidate.compatibility_problem(
            php_minor=settings.runtime.php,
            database_engine=settings.database.engine,
            web_server=settings.web.server,
        )
        if problem is None:
            return candidate
        problems.append(f"{candidate.version}: {problem}")

    raise VersioningError(
        [
            f"no compatible release for application '{settings.application.type}' "
            f"under policy '{settings.application.version_policy}'",
            *problems,
        ]
    )


def _locked_image(release: CatalogRelease) -> LockedImage:
    return LockedImage(
        repository=release.repository,
        tag=release.tag,
        digest=release.digest,
    )


def _locked_component(release: CatalogRelease) -> LockedComponent:
    return LockedComponent(version=release.version, image=_locked_image(release))


def resolve_lock(
    config: ResolvedConfiguration,
    catalog: LoadedCatalog,
    *,
    platform: str,
    shopstack_version: str,
    shopstack_revision: str,
    existing_lock: DeploymentLock | None = None,
) -> DeploymentLock:
    """Resolve an exact deployment lock from configuration and compatibility metadata."""
    if platform not in catalog.catalog.platforms.supported:
        supported = ", ".join(catalog.catalog.platforms.supported)
        raise VersioningError(
            f"target platform '{platform}' is not supported by the compatibility "
            f"catalog; supported platforms: {supported}"
        )

    _validate_existing_lock(config, existing_lock)

    settings = config.settings
    components = catalog.catalog.components

    php_release = _select_component_candidates(
        components.php.releases,
        label=f"PHP runtime '{settings.runtime.php}'",
        policy="latest-stable",
        pinned_version=None,
        existing_version=None,
        platform=platform,
        required_minor=settings.runtime.php,
    )[0]

    web_catalog = getattr(components, settings.web.server)
    web_release = _select_component_candidates(
        web_catalog.releases,
        label=f"web server '{settings.web.server}'",
        policy="latest-stable",
        pinned_version=None,
        existing_version=None,
        platform=platform,
    )[0]

    application_release = _select_application(config, catalog, existing_lock)

    allowed_database_minors = set(
        application_release.supported_database_minors[settings.database.engine]
    )
    existing_database_version: str | None = None
    if (
        existing_lock is not None
        and existing_lock.components.database.engine == settings.database.engine
    ):
        existing_database_version = existing_lock.components.database.version

    database_catalog = getattr(components, settings.database.engine)
    database_release = _select_component_candidates(
        database_catalog.releases,
        label=f"database engine '{settings.database.engine}'",
        policy=settings.database.version_policy,
        pinned_version=settings.database.version,
        existing_version=existing_database_version,
        platform=platform,
        allowed_minors=allowed_database_minors,
    )[0]

    redis_lock: LockedComponent | None = None
    if settings.services.redis.enabled:
        redis_release = _select_component_candidates(
            components.redis.releases,
            label="Redis",
            policy="latest-stable",
            pinned_version=None,
            existing_version=None,
            platform=platform,
        )[0]
        redis_lock = _locked_component(redis_release)

    mail_lock: LockedMail | None = None
    mail = settings.services.mail
    if mail.enabled:
        assert mail.provider is not None  # Configuration validation guarantees this.
        assert mail.host is not None
        mail_lock = LockedMail(provider=mail.provider, host=mail.host)

    return DeploymentLock(
        schema_version=1,
        configuration_schema_version=config.schema_version,
        shopstack=LockedShopstack(
            version=shopstack_version,
            revision=shopstack_revision,
        ),
        project=LockedProject(
            organisation_id=config.organisation_id,
            project_id=config.project_id,
        ),
        platform=platform,
        compatibility=LockedCompatibility(
            catalog_schema_version=catalog.catalog.schema_version,
            catalog_sha256=catalog.sha256,
            compose_compatibility=catalog.catalog.platforms.compose_compatibility,
        ),
        components=LockedComponents(
            application=LockedApplication(
                type=settings.application.type,
                version=application_release.version,
                checksum=application_release.archive_sha256,
            ),
            php=_locked_component(php_release),
            database=LockedDatabase(
                engine=settings.database.engine,
                version=database_release.version,
                image=_locked_image(database_release),
            ),
            web=LockedWeb(
                server=settings.web.server,
                version=web_release.version,
                image=_locked_image(web_release),
            ),
            services=LockedServices(redis=redis_lock, mail=mail_lock),
        ),
    )

from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.versioning import DeploymentLock, VersioningError, resolve_lock
from tests.support import TEST_NGINX_VERSION, fixture_catalog, write_config


def _resolve(
    root: Path,
    *,
    project_id: str = "shop",
    platform: str = "linux/amd64",
    existing_lock: DeploymentLock | None = None,
    app_policy: str = "pinned",
    app_version: str | None = "8.2.0",
    php: str = "8.2",
    database_engine: str = "mariadb",
    database_policy: str = "latest-patch",
    database_version: str | None = None,
    redis_enabled: bool = True,
    mail_enabled: bool = False,
) -> DeploymentLock:
    loaded = write_config(
        root,
        project_id=project_id,
        app_policy=app_policy,
        app_version=app_version,
        php=php,
        database_engine=database_engine,
        database_policy=database_policy,
        database_version=database_version,
        redis_enabled=redis_enabled,
        mail_enabled=mail_enabled,
    )
    return resolve_lock(
        loaded.config,
        fixture_catalog(),
        platform=platform,
        shopstack_version="0.1.0",
        shopstack_revision="test-revision",
        installed_web_server_version=TEST_NGINX_VERSION,
        existing_lock=existing_lock,
    )


def test_pinned_resolution_records_exact_versions_and_images(tmp_path: Path) -> None:
    lock = _resolve(tmp_path, app_policy="pinned", app_version="8.2.0", redis_enabled=True)

    assert lock.components.application.version == "8.2.0"
    assert lock.components.application.checksum is None
    assert lock.components.php.version == "8.2.11"
    assert lock.components.php.image.reference == (
        "php:8.2.11-apache@sha256:2222222222222222222222222222222222222222222222222222222222222222"
    )
    assert lock.components.database.engine == "mariadb"
    assert lock.components.database.version == "11.4.2"
    assert lock.components.web.server == "nginx"
    assert lock.components.web.version == "1.28.0"
    assert lock.components.services.redis is not None
    assert lock.components.services.redis.version == "7.2.2"
    assert lock.components.services.mail is None
    assert lock.platform == "linux/amd64"
    assert lock.shopstack.revision == "test-revision"


def test_latest_stable_excludes_prereleases_and_incompatible_app_versions(
    tmp_path: Path,
) -> None:
    lock = _resolve(
        tmp_path,
        app_policy="latest-stable",
        app_version=None,
        php="8.2",
        database_policy="latest-stable",
    )

    assert lock.components.application.version == "8.2.0"
    assert lock.components.php.version == "8.2.11"
    assert lock.components.database.version == "11.4.2"


def test_latest_stable_selects_compatible_php_8_3_application(tmp_path: Path) -> None:
    lock = _resolve(
        tmp_path,
        app_policy="latest-stable",
        app_version=None,
        php="8.3",
        database_policy="latest-stable",
    )

    assert lock.components.application.version == "8.3.0"
    assert lock.components.php.version == "8.3.0"


def test_latest_patch_uses_existing_lock_minor_as_baseline(tmp_path: Path) -> None:
    base_lock = _resolve(
        tmp_path,
        app_policy="pinned",
        app_version="8.1.7",
        database_policy="pinned",
        database_version="11.4.1",
    )

    updated = _resolve(
        tmp_path,
        app_policy="latest-patch",
        app_version=None,
        database_policy="latest-patch",
        existing_lock=base_lock,
    )

    assert updated.components.application.version == "8.1.8"
    assert updated.components.database.version == "11.4.2"


def test_latest_patch_without_existing_lock_resolves_latest_stable(tmp_path: Path) -> None:
    lock = _resolve(
        tmp_path,
        app_policy="latest-patch",
        app_version=None,
        database_policy="latest-patch",
    )

    assert lock.components.application.version == "8.2.0"
    assert lock.components.database.version == "11.4.2"


def test_resolution_is_deterministic(tmp_path: Path) -> None:
    first = _resolve(tmp_path, app_policy="latest-stable", app_version=None)
    second = _resolve(tmp_path, app_policy="latest-stable", app_version=None)

    assert first.model_dump(mode="json") == second.model_dump(mode="json")


def test_pinned_missing_version_is_actionable(tmp_path: Path) -> None:
    with pytest.raises(VersioningError, match=r"pinned application version '9\.9\.9'"):
        _resolve(tmp_path, app_policy="pinned", app_version="9.9.9")


def test_pinned_database_must_be_compatible_with_application(tmp_path: Path) -> None:
    with pytest.raises(VersioningError, match=r"pinned version '11\.5\.0' for database engine"):
        _resolve(
            tmp_path,
            app_policy="pinned",
            app_version="8.2.0",
            database_policy="pinned",
            database_version="11.5.0",
        )


def test_unsupported_platform_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(VersioningError, match="target platform 'windows/amd64'"):
        _resolve(tmp_path, platform="windows/amd64")


def test_arm64_platform_is_recorded(tmp_path: Path) -> None:
    lock = _resolve(tmp_path, platform="linux/arm64")
    assert lock.platform == "linux/arm64"


def test_enabled_mail_is_recorded_without_image(tmp_path: Path) -> None:
    lock = _resolve(tmp_path, mail_enabled=True)
    assert lock.components.services.mail is not None
    assert lock.components.services.mail.provider == "mailcow"
    assert lock.components.services.mail.host == "mail.example.com"


def test_existing_lock_for_other_project_is_rejected(tmp_path: Path) -> None:
    base_lock = _resolve(tmp_path, project_id="other")
    with pytest.raises(VersioningError, match="existing lock belongs to project 'org/other'"):
        _resolve(tmp_path, existing_lock=base_lock)

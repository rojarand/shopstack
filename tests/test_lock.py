from __future__ import annotations

import json
from pathlib import Path

import pytest

from shopstack.versioning import (
    DeploymentLock,
    LockError,
    load_compatibility_catalog,
    load_lock,
    load_lock_for_restore,
    resolve_lock,
    serialize_lock,
    validate_lock_for_restore,
    validate_lock_target,
    write_lock,
)
from tests.support import FIXTURE_CATALOG, TEST_NGINX_VERSION, fixture_catalog, write_config


def _make_lock(
    root: Path,
    *,
    app_policy: str = "pinned",
    app_version: str | None = "8.2.0",
    database_policy: str = "latest-patch",
    database_version: str | None = None,
) -> DeploymentLock:
    loaded = write_config(
        root,
        app_policy=app_policy,
        app_version=app_version,
        database_policy=database_policy,
        database_version=database_version,
    )
    return resolve_lock(
        loaded.config,
        fixture_catalog(),
        platform="linux/amd64",
        shopstack_version="0.1.0",
        shopstack_revision="test-revision",
        installed_web_server_version=TEST_NGINX_VERSION,
    )


def test_validate_lock_target_accepts_matching_project_and_platform(
    tmp_path: Path,
) -> None:
    lock = _make_lock(tmp_path)

    result = validate_lock_target(
        lock,
        organisation_id="org",
        project_id="shop",
        platform="linux/amd64",
    )

    assert result is lock


def test_validate_lock_target_rejects_mismatched_project(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)

    with pytest.raises(LockError, match="lock belongs to project 'org/shop'"):
        validate_lock_target(
            lock,
            organisation_id="org",
            project_id="other",
            platform="linux/amd64",
        )


def test_validate_lock_target_rejects_mismatched_platform(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)

    with pytest.raises(LockError, match="lock targets platform 'linux/amd64'"):
        validate_lock_target(
            lock,
            organisation_id="org",
            project_id="shop",
            platform="linux/arm64",
        )


def test_lock_serialization_round_trip_and_byte_determinism(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)
    first = serialize_lock(lock)
    second = serialize_lock(lock)
    assert first == second
    assert first.endswith("\n")

    path = tmp_path / "lock.json"
    write_lock(lock, path)
    loaded = load_lock(path)

    assert loaded.model_dump(mode="json") == lock.model_dump(mode="json")
    assert path.read_text(encoding="utf-8") == first


def test_load_lock_rejects_invalid_json_and_duplicate_keys(tmp_path: Path) -> None:
    path = tmp_path / "lock.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(LockError, match="invalid lock JSON"):
        load_lock(path)

    path.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
    with pytest.raises(LockError, match="duplicate JSON key 'schema_version'"):
        load_lock(path)


def test_load_lock_validates_schema_and_reports_field(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)
    data = lock.model_dump(mode="json")
    data["components"]["php"]["image"]["digest"] = "not-a-digest"
    path = tmp_path / "lock.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(LockError) as exc_info:
        load_lock(path)

    message = str(exc_info.value)
    assert "components.php.image.digest" in message
    assert "not-a-digest" not in message


def test_load_lock_rejects_unknown_field(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)
    data = lock.model_dump(mode="json")
    data["components"]["application"]["unexpected"] = "value"
    path = tmp_path / "lock.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(LockError, match="Extra inputs are not permitted"):
        load_lock(path)


def test_restore_mode_consumes_old_lock_without_upgrading(tmp_path: Path) -> None:
    old_lock = _make_lock(
        tmp_path / "old",
        app_version="8.1.7",
        database_policy="pinned",
        database_version="11.4.1",
    )
    lock_path = tmp_path / "old.lock.json"
    write_lock(old_lock, lock_path)

    updated_config = write_config(
        tmp_path / "current",
        app_policy="latest-stable",
        app_version=None,
        database_policy="latest-stable",
    ).config
    restored = load_lock_for_restore(
        lock_path,
        fixture_catalog(),
        target_platform="linux/amd64",
        config=updated_config,
    )

    assert restored.components.application.version == "8.1.7"
    assert restored.components.database.version == "11.4.1"
    assert restored.components.php.version == "8.2.11"


def test_restore_mode_rejects_unavailable_recorded_version(tmp_path: Path) -> None:
    old_lock = _make_lock(tmp_path, app_version="8.1.7")
    lock_path = tmp_path / "old.lock.json"
    write_lock(old_lock, lock_path)

    text = FIXTURE_CATALOG.read_text(encoding="utf-8")
    text = text.replace('version = "8.1.7"', 'version = "0.0.1"', 1)
    changed_catalog_path = tmp_path / "catalog.toml"
    changed_catalog_path.write_text(text, encoding="utf-8")
    changed_catalog = load_compatibility_catalog(changed_catalog_path)

    with pytest.raises(LockError, match=r"version '8.1.7' is unavailable"):
        load_lock_for_restore(
            lock_path,
            changed_catalog,
            target_platform="linux/amd64",
        )


def test_restore_mode_rejects_platform_mismatch(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)

    with pytest.raises(LockError, match="lock targets platform 'linux/amd64'"):
        validate_lock_for_restore(
            lock,
            fixture_catalog(),
            target_platform="linux/arm64",
        )


def test_restore_mode_rejects_tampered_image_digest(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)
    tampered_image = lock.components.php.image.model_copy(update={"digest": "sha256:" + "f" * 64})
    tampered_php = lock.components.php.model_copy(update={"image": tampered_image})
    tampered_components = lock.components.model_copy(update={"php": tampered_php})
    tampered = lock.model_copy(update={"components": tampered_components})

    with pytest.raises(LockError, match="does not match the compatibility catalog"):
        validate_lock_for_restore(
            tampered,
            fixture_catalog(),
            target_platform="linux/amd64",
        )


def test_restore_mode_rejects_other_project_config(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)
    other_config = write_config(
        tmp_path / "other",
        project_id="other",
        app_policy="latest-stable",
        app_version=None,
    ).config

    with pytest.raises(LockError, match="lock belongs to project 'org/shop'"):
        validate_lock_for_restore(
            lock,
            fixture_catalog(),
            target_platform="linux/amd64",
            config=other_config,
        )


def test_restore_mode_rejects_installed_nginx_version_mismatch(tmp_path: Path) -> None:
    lock = _make_lock(tmp_path)

    with pytest.raises(LockError, match=r"installed web server version is '1\.29\.0'"):
        validate_lock_for_restore(
            lock,
            fixture_catalog(),
            target_platform="linux/amd64",
            installed_web_server_version="1.29.0",
        )

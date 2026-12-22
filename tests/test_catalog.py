from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.versioning import CatalogError, load_compatibility_catalog

FIXTURE_CATALOG = Path(__file__).resolve().parent / "fixtures" / "compatibility.toml"


def test_builtin_catalog_loads_and_has_stable_digest() -> None:
    first = load_compatibility_catalog()
    second = load_compatibility_catalog()

    assert first.sha256 == second.sha256
    assert first.sha256.startswith("sha256:")
    assert first.catalog.schema_version == 2
    assert "linux/amd64" in first.catalog.platforms.supported
    assert first.catalog.applications.prestashop.releases
    assert first.catalog.components.php.releases


def test_catalog_errors_report_file_and_field(tmp_path: Path) -> None:
    path = tmp_path / "catalog.toml"
    path.write_text("schema_version = 1\nunknown = true\n", encoding="utf-8")

    with pytest.raises(CatalogError) as exc_info:
        load_compatibility_catalog(path)

    message = str(exc_info.value)
    assert str(path) in message
    assert "Extra inputs are not permitted" in message


def test_catalog_rejects_duplicate_release_versions(tmp_path: Path) -> None:
    text = FIXTURE_CATALOG.read_text(encoding="utf-8")
    duplicate = """
[[components.php.releases]]
version = "8.2.11"
repository = "php"
tag = "8.2.11-apache"
digest = "sha256:1111111111111111111111111111111111111111111111111111111111111111"
platforms = ["linux/amd64"]
"""
    path = tmp_path / "catalog.toml"
    path.write_text(text + duplicate, encoding="utf-8")

    with pytest.raises(CatalogError, match=r"duplicate release '8.2.11'"):
        load_compatibility_catalog(path)


def test_catalog_rejects_platform_not_declared_globally(tmp_path: Path) -> None:
    text = FIXTURE_CATALOG.read_text(encoding="utf-8")
    text = text.replace(
        'supported = ["linux/amd64", "linux/arm64"]',
        'supported = ["linux/amd64"]',
        1,
    )
    path = tmp_path / "catalog.toml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(CatalogError, match=r"not listed in platforms\.supported"):
        load_compatibility_catalog(path)

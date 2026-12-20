from __future__ import annotations

import pytest

from shopstack.versioning.versions import parse_version, version_sort_key


def test_parse_version_extracts_minor_stability_and_order() -> None:
    stable = parse_version("8.2.11")
    prerelease = parse_version("8.2.12-rc1")

    assert stable.stable is True
    assert stable.major_minor == "8.2"
    assert prerelease.stable is False
    assert prerelease.major_minor == "8.2"
    assert version_sort_key("8.2.11") > version_sort_key("8.2.10")
    assert version_sort_key("8.10.0") > version_sort_key("8.2.99")
    assert version_sort_key("8.2.12") > version_sort_key("8.2.12-rc1")


def test_parse_version_rejects_invalid_text() -> None:
    with pytest.raises(ValueError, match="invalid version"):
        parse_version("not-a-version")

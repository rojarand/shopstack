from __future__ import annotations

from pathlib import Path

from shopstack.customisation import (
    CustomisationMetadata,
    PatchEntry,
    apply_patch,
    reconcile_customisations,
    three_way_merge,
    unified_patch,
)

_DIGEST = "sha256:" + "a" * 64


def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def test_apply_patch_clean() -> None:
    base = _lines("a\nb\nc\n")
    patch = unified_patch("a\nb\nc\n", "a\nX\nc\n", "f.txt")

    result = apply_patch(base, patch)

    assert result == _lines("a\nX\nc\n")


def test_apply_patch_fails_on_changed_context() -> None:
    patch = unified_patch("a\nb\nc\n", "a\nX\nc\n", "f.txt")
    target = _lines("a\nCHANGED\nc\n")

    assert apply_patch(target, patch) is None


def test_three_way_merge_non_overlapping_changes() -> None:
    base = _lines("1\n2\n3\n")
    ours = _lines("1\n2\n3\nO\n")
    theirs = _lines("T\n1\n2\n3\n")

    merged, conflicts = three_way_merge(base, ours, theirs)

    assert conflicts == []
    assert merged == _lines("T\n1\n2\n3\nO\n")


def test_three_way_merge_ours_only_change() -> None:
    merged, conflicts = three_way_merge(
        _lines("1\n2\n3\n"), _lines("1\nX\n3\n"), _lines("1\n2\n3\n")
    )

    assert conflicts == []
    assert merged == _lines("1\nX\n3\n")


def test_three_way_merge_theirs_only_change() -> None:
    merged, conflicts = three_way_merge(
        _lines("1\n2\n3\n"), _lines("1\n2\n3\n"), _lines("1\nY\n3\n")
    )

    assert conflicts == []
    assert merged == _lines("1\nY\n3\n")


def test_three_way_merge_identical_change_no_conflict() -> None:
    merged, conflicts = three_way_merge(
        _lines("1\n2\n3\n"), _lines("1\nX\n3\n"), _lines("1\nX\n3\n")
    )

    assert conflicts == []
    assert merged == _lines("1\nX\n3\n")


def test_three_way_merge_reports_conflict() -> None:
    merged, conflicts = three_way_merge(
        _lines("1\n2\n3\n"), _lines("1\nX\n3\n"), _lines("1\nY\n3\n")
    )

    assert len(conflicts) == 1
    _base, ours, theirs = conflicts[0]
    assert ours == ["X\n"]
    assert theirs == ["Y\n"]
    assert "<<<<<<< ours" in "".join(merged)
    assert ">>>>>>> theirs" in "".join(merged)


def _reconcile_setup(
    tmp_path: Path,
    *,
    base_text: str,
    ours_text: str,
    theirs_text: str,
) -> tuple[Path, Path, Path, CustomisationMetadata]:
    old = tmp_path / "old"
    new = tmp_path / "new"
    patches = tmp_path / "patches"
    old.mkdir()
    new.mkdir()
    patches.mkdir()
    (old / "f.txt").write_text(base_text, encoding="utf-8")
    (new / "f.txt").write_text(theirs_text, encoding="utf-8")
    (patches / "f.patch").write_text(unified_patch(base_text, ours_text, "f.txt"), encoding="utf-8")
    metadata = CustomisationMetadata(
        baseline_version="8.2.0",
        baseline_sha256=_DIGEST,
        patches=[PatchEntry(name="f.patch", path="f.txt", sha256=_DIGEST, order=0)],
    )
    return old, new, patches, metadata


def test_reconcile_customisations_clean_when_patch_applies(tmp_path: Path) -> None:
    old, new, patches, metadata = _reconcile_setup(
        tmp_path,
        base_text="1\n2\n3\n",
        ours_text="1\nX\n3\n",
        theirs_text="1\n2\n3\n4\n",
    )

    result = reconcile_customisations(metadata, patches, old, new)

    assert result.clean is True
    assert result.applied == ["f.txt"]
    assert result.conflicts == []


def test_reconcile_customisations_reports_conflict(tmp_path: Path) -> None:
    old, new, patches, metadata = _reconcile_setup(
        tmp_path,
        base_text="1\n2\n3\n",
        ours_text="1\nX\n3\n",
        theirs_text="1\nY\n3\n",
    )

    result = reconcile_customisations(metadata, patches, old, new)

    assert result.clean is False
    assert result.conflicts[0].path == "f.txt"
    assert result.conflicts[0].ours_lines == ["X\n"]
    assert result.conflicts[0].theirs_lines == ["Y\n"]

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from shopstack.customisation import (
    BaselineManifest,
    CaptureProposal,
    Change,
    ChangeKind,
    Classification,
    ClassifiedChange,
    CustomisationError,
    build_baseline_manifest,
    build_proposal,
    detect_changes,
    require_capture_approval,
    unified_patch,
    write_baseline_manifest,
    write_capture,
)

_DIGEST = "sha256:" + "a" * 64


def _make_workspace(
    tmp_path: Path,
    *,
    modified: dict[str, str] | None = None,
    added: dict[str, str] | None = None,
    deleted: list[str] | None = None,
) -> tuple[Path, BaselineManifest]:
    workspace = tmp_path / "workspace"
    baseline_dir = workspace / ".shopstack-baseline"
    baseline_dir.mkdir(parents=True)
    (baseline_dir / "index.php").write_text("<?php echo 'hello';\n", encoding="utf-8")
    (baseline_dir / "app").mkdir()
    (baseline_dir / "app" / "App.php").write_text("<?php\n", encoding="utf-8")

    shutil.copytree(baseline_dir, workspace, dirs_exist_ok=True)

    manifest = build_baseline_manifest(
        baseline_dir,
        application_type="prestashop",
        application_version="8.2.0",
        upstream_sha256=_DIGEST,
    )
    write_baseline_manifest(workspace, manifest)

    for path, content in (modified or {}).items():
        (workspace / path).write_text(content, encoding="utf-8")
    for path, content in (added or {}).items():
        target = workspace / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    for path in deleted or []:
        (workspace / path).unlink()

    return workspace, manifest


def test_detect_changes_identifies_added_modified_deleted(tmp_path: Path) -> None:
    workspace, manifest = _make_workspace(
        tmp_path,
        modified={"app/App.php": "<?php\n// changed\n"},
        added={"modules/mymodule.php": "<?php\n"},
        deleted=["index.php"],
    )

    report = detect_changes(workspace, manifest)

    assert {change.path for change in report.modified} == {"app/App.php"}
    assert {change.path for change in report.added} == {"modules/mymodule.php"}
    assert {change.path for change in report.deleted} == {"index.php"}


def test_detect_changes_reports_no_changes_for_clean_workspace(tmp_path: Path) -> None:
    workspace, manifest = _make_workspace(tmp_path)

    report = detect_changes(workspace, manifest)

    assert report.empty is True


def test_detect_changes_identifies_rename(tmp_path: Path) -> None:
    workspace, manifest = _make_workspace(tmp_path)
    shutil.move(workspace / "app" / "App.php", workspace / "app" / "Renamed.php")

    report = detect_changes(workspace, manifest)

    assert len(report.renames) == 1
    assert report.renames[0].old_path == "app/App.php"
    assert report.renames[0].new_path == "app/Renamed.php"
    assert report.renames[0].digest.startswith("sha256:")
    assert report.added == []
    assert report.deleted == []


def test_build_proposal_classifies_and_excludes(tmp_path: Path) -> None:
    changes = [
        Change(path="var/cache/x.php", kind=ChangeKind.ADDED, new_digest=_DIGEST),
        Change(
            path="config/settings.inc.php",
            kind=ChangeKind.ADDED,
            new_digest=_DIGEST,
        ),
        Change(path="modules/mymod.php", kind=ChangeKind.ADDED, new_digest=_DIGEST),
        Change(
            path="app/App.php",
            kind=ChangeKind.MODIFIED,
            old_digest=_DIGEST,
            new_digest="sha256:" + "b" * 64,
        ),
    ]

    proposal = build_proposal(changes)

    included = {item.change.path for item in proposal.included}
    excluded = {item.change.path for item in proposal.excluded}
    assert "modules/mymod.php" in included
    assert "app/App.php" in included
    assert "var/cache/x.php" in excluded
    assert "config/settings.inc.php" in excluded
    assert all(item.classification == Classification.EXCLUDED for item in proposal.excluded)


def test_unified_patch_contains_diff() -> None:
    patch = unified_patch("a\nb\n", "a\nc\n", "f.txt")

    assert "-b" in patch
    assert "+c" in patch
    assert "a/f.txt" in patch


def test_write_capture_writes_files_patches_deletions(tmp_path: Path) -> None:
    workspace, manifest = _make_workspace(
        tmp_path,
        modified={"app/App.php": "<?php\n// changed\n"},
        added={"modules/mymod.php": "<?php\n"},
        deleted=["index.php"],
    )
    report = detect_changes(workspace, manifest)
    proposal = build_proposal([*report.added, *report.modified, *report.deleted])
    custom_dir = tmp_path / "custom"

    metadata = write_capture(proposal, report.renames, workspace, custom_dir, manifest)

    assert (custom_dir / "files" / "modules" / "mymod.php").exists()
    assert "index.php" in metadata.deletions
    assert metadata.files == ["modules/mymod.php"]
    assert len(metadata.patches) == 1
    entry = metadata.patches[0]
    assert entry.path == "app/App.php"
    assert entry.name.endswith(".patch")
    patch_path = custom_dir / "patches" / entry.name
    assert "// changed" in patch_path.read_text(encoding="utf-8")
    assert entry.sha256.startswith("sha256:")
    assert (custom_dir / "customisation.json").exists()


def test_write_capture_never_commits(tmp_path: Path) -> None:
    workspace, manifest = _make_workspace(tmp_path, added={"x.php": "<?php\n"})
    report = detect_changes(workspace, manifest)
    proposal = build_proposal([*report.added, *report.modified, *report.deleted])
    custom_dir = tmp_path / "custom"

    write_capture(proposal, report.renames, workspace, custom_dir, manifest)

    assert not (custom_dir / ".git").exists()


def test_require_capture_approval_gates_capture() -> None:
    proposal = CaptureProposal(
        included=[
            ClassifiedChange(
                change=Change(path="x.php", kind=ChangeKind.ADDED, new_digest=_DIGEST),
                classification=Classification.ADDED,
                reason="new",
            )
        ]
    )

    require_capture_approval(proposal, auto_approve=True)
    require_capture_approval(proposal, auto_approve=False, confirm=lambda _proposal: True)

    with pytest.raises(CustomisationError, match="review and re-run"):
        require_capture_approval(proposal, auto_approve=False)


def test_empty_proposal_needs_no_approval() -> None:
    require_capture_approval(CaptureProposal(), auto_approve=False)

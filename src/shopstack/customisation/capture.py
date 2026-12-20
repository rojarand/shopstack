"""Capture review and writing of project customisations."""

from __future__ import annotations

import difflib
import json
import shutil
from collections.abc import Callable
from pathlib import Path

from shopstack.customisation.baseline import BASELINE_DIR
from shopstack.customisation.errors import CustomisationError
from shopstack.customisation.models import (
    BaselineManifest,
    CaptureProposal,
    ChangeKind,
    CustomisationMetadata,
    Rename,
)

METADATA_FILE = "customisation.json"


def _patch_name(path: str) -> str:
    safe = "".join(
        character if character.isalnum() or character in "._-" else "_"
        for character in path.replace("/", "__")
    )
    return safe + ".patch"


def _baseline_path(workspace: Path, path: str) -> Path:
    return workspace / BASELINE_DIR / path


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def unified_patch(old_text: str, new_text: str, path: str) -> str:
    """Return a unified diff for a modified file."""
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )


def write_capture(
    proposal: CaptureProposal,
    renames: list[Rename],
    workspace: Path,
    customisation_dir: Path,
    baseline: BaselineManifest,
) -> CustomisationMetadata:
    """Write approved deltas into a customisation repository and return metadata."""
    files_dir = customisation_dir / "files"
    patches_dir = customisation_dir / "patches"

    files: list[str] = []
    patches: list[str] = []
    deletions: list[str] = []

    for classified in proposal.included:
        change = classified.change
        if change.kind == ChangeKind.ADDED:
            source = workspace / change.path
            if not source.is_file():
                raise CustomisationError(f"added file no longer exists: {change.path}")
            destination = files_dir / change.path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            files.append(change.path)
        elif change.kind == ChangeKind.MODIFIED:
            old_path = _baseline_path(workspace, change.path)
            if not old_path.is_file():
                raise CustomisationError(f"baseline file is missing: {change.path}")
            patch = unified_patch(
                _read_text(old_path),
                _read_text(workspace / change.path),
                change.path,
            )
            name = _patch_name(change.path)
            patches_dir.mkdir(parents=True, exist_ok=True)
            (patches_dir / name).write_text(patch, encoding="utf-8")
            patches.append(name)
        elif change.kind == ChangeKind.DELETED:
            deletions.append(change.path)

    for rename in renames:
        source = workspace / rename.new_path
        if source.is_file():
            destination = files_dir / rename.new_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            files.append(rename.new_path)
        deletions.append(rename.old_path)

    metadata = CustomisationMetadata(
        schema_version=1,
        baseline_version=baseline.application_version,
        baseline_sha256=baseline.upstream_sha256,
        files=sorted(set(files)),
        patches=sorted(set(patches)),
        deletions=sorted(set(deletions)),
        renames=renames,
    )
    customisation_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(metadata.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    (customisation_dir / METADATA_FILE).write_text(text, encoding="utf-8")
    return metadata


def require_capture_approval(
    proposal: CaptureProposal,
    *,
    auto_approve: bool,
    confirm: Callable[[CaptureProposal], bool] | None = None,
) -> None:
    """Require explicit approval before writing a capture."""
    if not proposal.included:
        return
    if auto_approve:
        return
    if confirm is not None and confirm(proposal):
        return
    count = len(proposal.included)
    raise CustomisationError(
        f"capture includes {count} change(s); review and re-run with --approve to write"
    )

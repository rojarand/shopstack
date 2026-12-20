"""Change detection relative to an upstream baseline."""

from __future__ import annotations

from pathlib import Path

from shopstack.application.retrieve import sha256_file
from shopstack.customisation.baseline import BASELINE_DIR, BASELINE_FILE
from shopstack.customisation.models import (
    BaselineManifest,
    Change,
    ChangeKind,
    ChangeReport,
    Rename,
)


def _current_files(directory: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(directory).as_posix()
        if (
            relative in (BASELINE_FILE, BASELINE_DIR)
            or relative.startswith(BASELINE_DIR + "/")
            or relative.startswith(".git/")
        ):
            continue
        files[relative] = sha256_file(path)
    return files


def detect_changes(directory: Path, baseline: BaselineManifest) -> ChangeReport:
    """Detect added, modified, deleted and renamed files relative to a baseline."""
    current = _current_files(directory)

    added: list[Change] = []
    modified: list[Change] = []
    deleted: list[Change] = []
    for path in sorted(set(baseline.files) | set(current)):
        old_digest = baseline.files.get(path)
        new_digest = current.get(path)
        if old_digest is None and new_digest is not None:
            added.append(Change(path=path, kind=ChangeKind.ADDED, new_digest=new_digest))
        elif old_digest is not None and new_digest is None:
            deleted.append(Change(path=path, kind=ChangeKind.DELETED, old_digest=old_digest))
        elif old_digest is not None and new_digest is not None and old_digest != new_digest:
            modified.append(
                Change(
                    path=path,
                    kind=ChangeKind.MODIFIED,
                    old_digest=old_digest,
                    new_digest=new_digest,
                )
            )

    renames, remaining_deleted = _detect_renames(added, deleted)
    remaining_added = [
        change for change in added if not any(rename.new_path == change.path for rename in renames)
    ]

    return ChangeReport(
        added=remaining_added,
        modified=modified,
        deleted=remaining_deleted,
        renames=renames,
    )


def _detect_renames(
    added: list[Change],
    deleted: list[Change],
) -> tuple[list[Rename], list[Change]]:
    """Pair deleted files with added files that share the same content digest."""
    renames: list[Rename] = []
    remaining_deleted: list[Change] = []
    matched_paths: set[str] = set()

    for deleted_change in deleted:
        match = next(
            (
                change
                for change in added
                if change.new_digest == deleted_change.old_digest
                and change.path not in matched_paths
            ),
            None,
        )
        if match is not None and match.path != deleted_change.path:
            renames.append(
                Rename(
                    old_path=deleted_change.path,
                    new_path=match.path,
                    digest=deleted_change.old_digest or "",
                )
            )
            matched_paths.add(match.path)
        else:
            remaining_deleted.append(deleted_change)

    return renames, remaining_deleted

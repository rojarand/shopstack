"""Patch application and three-way reconciliation."""

from __future__ import annotations

import shutil
from difflib import SequenceMatcher
from pathlib import Path

from shopstack.customisation.capture import load_customisation_metadata
from shopstack.customisation.models import (
    Conflict,
    CustomisationMetadata,
    ReconcileResult,
)

_CONFLICT_OURS = "<<<<<<< ours\n"
_CONFLICT_SEPARATOR = "=======\n"
_CONFLICT_THEIRS = ">>>>>>> theirs\n"


def _parse_hunks(patch_text: str) -> list[dict[str, list[str]]]:
    hunks: list[dict[str, list[str]]] = []
    current: dict[str, list[str]] | None = None
    for line in patch_text.splitlines(keepends=True):
        if line.startswith("@@"):
            if current is not None:
                hunks.append(current)
            current = {"old": [], "new": []}
        elif line.startswith(("---", "+++")):
            continue
        elif current is not None:
            if line.startswith(" "):
                current["old"].append(line[1:])
                current["new"].append(line[1:])
            elif line.startswith("-"):
                current["old"].append(line[1:])
            elif line.startswith("+"):
                current["new"].append(line[1:])
            # "\ No newline at end of file" markers are ignored.
    if current is not None:
        hunks.append(current)
    return hunks


def _find_sublist(lines: list[str], needle: list[str], start: int) -> int:
    if not needle:
        return start
    for index in range(start, len(lines) - len(needle) + 1):
        if lines[index : index + len(needle)] == needle:
            return index
    return -1


def apply_patch(target_lines: list[str], patch_text: str) -> list[str] | None:
    """Apply a unified diff to ``target_lines``, returning None on failure."""
    result = list(target_lines)
    offset = 0
    for hunk in _parse_hunks(patch_text):
        old_lines = hunk["old"]
        new_lines = hunk["new"]
        index = _find_sublist(result, old_lines, offset)
        if index == -1:
            return None
        result[index : index + len(old_lines)] = new_lines
        offset = index + len(new_lines)
    return result


def _changed_base_intervals(
    base: list[str],
    other: list[str],
    other_start: int,
    other_end: int,
) -> list[tuple[int, int]]:
    intervals: list[tuple[int, int]] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, base, other).get_opcodes():
        if tag != "equal" and j2 > other_start and j1 < other_end:
            intervals.append((i1, i2))
    return intervals


def _union_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _conflict_markers(
    base_chunk: list[str],
    ours_chunk: list[str],
    theirs_chunk: list[str],
) -> list[str]:
    return [
        _CONFLICT_OURS,
        *ours_chunk,
        _CONFLICT_SEPARATOR,
        *theirs_chunk,
        _CONFLICT_THEIRS,
    ]


def three_way_merge(
    base: list[str],
    ours: list[str],
    theirs: list[str],
) -> tuple[list[str], list[tuple[list[str], list[str], list[str]]]]:
    """Merge ``ours`` and ``theirs`` against the common ancestor ``base``.

    Returns the merged lines and a list of ``(base, ours, theirs)`` conflict chunks.
    """
    merged: list[str] = []
    conflicts: list[tuple[list[str], list[str], list[str]]] = []

    matcher = SequenceMatcher(None, ours, theirs)
    ours_pos = 0
    theirs_pos = 0

    for match_i, match_j, size in matcher.get_matching_blocks():
        ours_chunk = ours[ours_pos:match_i]
        theirs_chunk = theirs[theirs_pos:match_j]

        if ours_chunk or theirs_chunk:
            intervals = _changed_base_intervals(base, ours, ours_pos, match_i)
            intervals += _changed_base_intervals(base, theirs, theirs_pos, match_j)
            base_chunk: list[str] = []
            for start, end in _union_intervals(intervals):
                base_chunk.extend(base[start:end])

            if ours_chunk == theirs_chunk:
                merged.extend(ours_chunk)
            elif ours_chunk == base_chunk:
                merged.extend(theirs_chunk)
            elif theirs_chunk == base_chunk:
                merged.extend(ours_chunk)
            else:
                conflicts.append((base_chunk, ours_chunk, theirs_chunk))
                merged.extend(_conflict_markers(base_chunk, ours_chunk, theirs_chunk))

        merged.extend(ours[match_i : match_i + size])
        ours_pos = match_i + size
        theirs_pos = match_j + size

    return merged, conflicts


def _write_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")


def reconcile_customisations(
    metadata: CustomisationMetadata,
    patches_dir: Path,
    old_baseline_dir: Path,
    new_baseline_dir: Path,
) -> ReconcileResult:
    """Reconcile all recorded patches against a new baseline.

    Cleanly merged patches are written back into ``new_baseline_dir`` so the
    result can be built. Conflicted patches are reported and left unmodified.
    """
    applied: list[str] = []
    conflicts: list[Conflict] = []

    for entry in sorted(metadata.patches, key=lambda item: item.order):
        patch_path = patches_dir / entry.name
        patch_text = patch_path.read_text(encoding="utf-8")

        old_path = old_baseline_dir / entry.path
        new_path = new_baseline_dir / entry.path

        if not old_path.is_file():
            conflicts.append(
                Conflict(
                    path=entry.path,
                    base_lines=[],
                    ours_lines=[],
                    theirs_lines=["<old baseline file missing>\n"],
                )
            )
            continue

        base_lines = old_path.read_text(encoding="utf-8").splitlines(keepends=True)
        if not new_path.is_file():
            theirs_lines: list[str] = []
        else:
            theirs_lines = new_path.read_text(encoding="utf-8").splitlines(keepends=True)

        ours_lines = apply_patch(base_lines, patch_text)
        if ours_lines is None:
            conflicts.append(
                Conflict(
                    path=entry.path,
                    base_lines=base_lines,
                    ours_lines=["<patch could not be reconstructed>\n"],
                    theirs_lines=theirs_lines,
                )
            )
            continue

        # Fast path: the patch applies directly to the new baseline.
        direct = apply_patch(theirs_lines, patch_text)
        if direct is not None:
            _write_lines(new_path, direct)
            applied.append(entry.path)
            continue

        merged, chunks = three_way_merge(base_lines, ours_lines, theirs_lines)
        for base_chunk, ours_chunk, theirs_chunk in chunks:
            conflicts.append(
                Conflict(
                    path=entry.path,
                    base_lines=base_chunk,
                    ours_lines=ours_chunk,
                    theirs_lines=theirs_chunk,
                )
            )
        if not chunks:
            _write_lines(new_path, merged)
            applied.append(entry.path)

    return ReconcileResult(applied=sorted(applied), conflicts=conflicts)


def apply_customisations(
    customisation_dir: Path,
    old_baseline_dir: Path,
    context_dir: Path,
) -> ReconcileResult:
    """Apply a customisation repository onto a build context.

    Patches are reconciled against ``old_baseline_dir`` and written into
    ``context_dir``; new files are copied and deletions applied. Conflicts are
    returned without modifying the conflicting files.
    """
    metadata = load_customisation_metadata(customisation_dir)
    patches_dir = customisation_dir / "patches"
    result = reconcile_customisations(metadata, patches_dir, old_baseline_dir, context_dir)
    if result.conflicts:
        return result

    files_dir = customisation_dir / "files"
    for relative in metadata.files:
        source = files_dir / relative
        destination = context_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    for relative in metadata.deletions:
        target = context_dir / relative
        if target.exists():
            target.unlink()

    return result

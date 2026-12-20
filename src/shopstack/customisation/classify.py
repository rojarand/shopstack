"""Change classification and default exclusion rules."""

from __future__ import annotations

import fnmatch
from pathlib import Path

from shopstack.customisation.models import (
    CaptureProposal,
    Change,
    ChangeKind,
    Classification,
    ClassifiedChange,
)

DEFAULT_EXCLUDED_PATTERNS = [
    ".git/",
    ".shopstack-baseline.json",
    ".shopstack-baseline/",
    "var/",
    "cache/",
    "logs/",
    "img/",
    "download/",
    "upload/",
    "config/settings.inc.php",
    "app/config/parameters.php",
    ".env",
    "*.env",
    "*.log",
]


def is_excluded(path: str, patterns: list[str]) -> bool:
    """Return whether ``path`` matches an exclusion pattern."""
    normalized = path.replace("\\", "/")
    for pattern in patterns:
        candidate = pattern.replace("\\", "/")
        if candidate.endswith("/"):
            if normalized == candidate.rstrip("/") or normalized.startswith(candidate):
                return True
        elif "/" not in candidate:
            if fnmatch.fnmatch(Path(normalized).name, candidate):
                return True
        elif fnmatch.fnmatch(normalized, candidate):
            return True
    return False


def classify_change(
    change: Change,
    excluded_patterns: list[str],
) -> ClassifiedChange:
    """Suggest a classification for a single change."""
    if is_excluded(change.path, excluded_patterns):
        return ClassifiedChange(
            change=change,
            classification=Classification.EXCLUDED,
            reason="runtime, cache, upload or secret path",
        )
    if change.kind == ChangeKind.ADDED:
        return ClassifiedChange(
            change=change,
            classification=Classification.ADDED,
            reason="new project-owned file",
        )
    if change.kind == ChangeKind.MODIFIED:
        return ClassifiedChange(
            change=change,
            classification=Classification.MODIFIED,
            reason="modification to an upstream file",
        )
    return ClassifiedChange(
        change=change,
        classification=Classification.DELETED,
        reason="deletion of an upstream file",
    )


def build_proposal(
    changes: list[Change],
    *,
    excluded_patterns: list[str] | None = None,
) -> CaptureProposal:
    """Classify a list of changes into an included/excluded capture proposal."""
    patterns = excluded_patterns if excluded_patterns is not None else DEFAULT_EXCLUDED_PATTERNS
    included: list[ClassifiedChange] = []
    excluded: list[ClassifiedChange] = []

    for change in changes:
        classified = classify_change(change, patterns)
        if classified.classification == Classification.EXCLUDED:
            excluded.append(classified)
        else:
            included.append(classified)

    return CaptureProposal(included=included, excluded=excluded)

"""Project customisation workspaces, change detection and capture."""

from shopstack.customisation.baseline import (
    build_baseline_manifest,
    load_baseline_manifest,
    write_baseline_manifest,
)
from shopstack.customisation.capture import (
    require_capture_approval,
    unified_patch,
    write_capture,
)
from shopstack.customisation.changes import detect_changes
from shopstack.customisation.classify import (
    DEFAULT_EXCLUDED_PATTERNS,
    build_proposal,
    classify_change,
    is_excluded,
)
from shopstack.customisation.errors import CustomisationError
from shopstack.customisation.models import (
    BaselineManifest,
    CaptureProposal,
    Change,
    ChangeKind,
    ChangeReport,
    Classification,
    ClassifiedChange,
    CustomisationMetadata,
    Rename,
)

__all__ = [
    "DEFAULT_EXCLUDED_PATTERNS",
    "BaselineManifest",
    "CaptureProposal",
    "Change",
    "ChangeKind",
    "ChangeReport",
    "Classification",
    "ClassifiedChange",
    "CustomisationError",
    "CustomisationMetadata",
    "Rename",
    "build_baseline_manifest",
    "build_proposal",
    "classify_change",
    "detect_changes",
    "is_excluded",
    "load_baseline_manifest",
    "require_capture_approval",
    "unified_patch",
    "write_baseline_manifest",
    "write_capture",
]

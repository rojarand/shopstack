"""Project customisation workspaces, change detection and capture."""

from shopstack.customisation.baseline import (
    build_baseline_manifest,
    load_baseline_manifest,
    write_baseline_manifest,
)
from shopstack.customisation.capture import (
    load_customisation_metadata,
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
    Conflict,
    CustomisationMetadata,
    PatchEntry,
    ReconcileResult,
    Rename,
)
from shopstack.customisation.reconcile import (
    apply_customisations,
    apply_patch,
    reconcile_customisations,
    three_way_merge,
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
    "Conflict",
    "CustomisationError",
    "CustomisationMetadata",
    "PatchEntry",
    "ReconcileResult",
    "Rename",
    "apply_customisations",
    "apply_patch",
    "build_baseline_manifest",
    "build_proposal",
    "classify_change",
    "detect_changes",
    "is_excluded",
    "load_baseline_manifest",
    "load_customisation_metadata",
    "reconcile_customisations",
    "require_capture_approval",
    "three_way_merge",
    "unified_patch",
    "write_baseline_manifest",
    "write_capture",
]

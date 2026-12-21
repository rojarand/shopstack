"""Upstream baseline tracking for a development workspace."""

from __future__ import annotations

import json
from pathlib import Path

from shopstack.application.retrieve import sha256_file
from shopstack.customisation.errors import CustomisationError
from shopstack.customisation.models import BaselineManifest

BASELINE_FILE = ".shopstack-baseline.json"
BASELINE_DIR = ".shopstack-baseline"


def _relative_files(directory: Path) -> list[Path]:
    return [
        path
        for path in sorted(directory.rglob("*"))
        if path.is_file()
        and path.relative_to(directory).as_posix() not in {BASELINE_FILE}
        and not path.relative_to(directory).as_posix().startswith(".git/")
    ]


def build_baseline_manifest(
    directory: Path,
    *,
    application_type: str,
    application_version: str,
    upstream_sha256: str,
) -> BaselineManifest:
    """Build a baseline manifest of every file under ``directory``."""
    files = {
        path.relative_to(directory).as_posix(): sha256_file(path)
        for path in _relative_files(directory)
    }
    return BaselineManifest(
        schema_version=1,
        application_type=application_type,
        application_version=application_version,
        upstream_sha256=upstream_sha256,
        files=files,
    )


def write_baseline_manifest(directory: Path, manifest: BaselineManifest) -> Path:
    """Write the baseline manifest into the workspace directory."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / BASELINE_FILE
    text = json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")
    return path


def load_baseline_manifest(directory: Path) -> BaselineManifest:
    """Load the baseline manifest from a workspace directory."""
    path = directory / BASELINE_FILE
    if not path.exists():
        raise CustomisationError(
            f"workspace has no {BASELINE_FILE}; run `shopstack workspace` first"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CustomisationError(f"cannot read {path}: {exc}") from exc
    return BaselineManifest.model_validate(data)

"""Deterministic deployment state persistence."""

from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import ValidationError

from shopstack.application.models import BuildProvenance
from shopstack.state.models import DeploymentState

STATE_FILE = "state.json"
COMPOSE_FILE = "compose.yaml"
PROVENANCE_FILE = "provenance.json"


class StateError(Exception):
    """Raised when deployment state cannot be loaded or saved."""


class StateStore:
    """Loads and saves recorded deployment state under a state directory."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def project_dir(self, organisation_id: str, project_id: str) -> Path:
        return self.root / organisation_id / project_id

    def load(self, organisation_id: str, project_id: str) -> DeploymentState | None:
        path = self.project_dir(organisation_id, project_id) / STATE_FILE
        if not path.exists():
            return None
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise StateError(f"cannot read state file {path}: {exc}") from exc
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise StateError(f"invalid state JSON in {path}: {exc}") from exc
        try:
            return DeploymentState.model_validate(data)
        except ValidationError as exc:
            fields = ", ".join(".".join(str(part) for part in item["loc"]) for item in exc.errors())
            raise StateError(f"invalid deployment state in {path}: {fields}") from exc

    def load_compose(self, organisation_id: str, project_id: str) -> str | None:
        path = self.project_dir(organisation_id, project_id) / COMPOSE_FILE
        if not path.exists():
            return None
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            raise StateError(f"cannot read recorded compose file {path}: {exc}") from exc

    def save(
        self,
        organisation_id: str,
        project_id: str,
        state: DeploymentState,
        compose_yaml: str,
    ) -> Path:
        directory = self.project_dir(organisation_id, project_id)
        directory.mkdir(parents=True, exist_ok=True)
        state_text = json.dumps(state.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
        self._atomic_write(directory / STATE_FILE, state_text)
        self._atomic_write(directory / COMPOSE_FILE, compose_yaml)
        return directory

    def save_provenance(
        self,
        organisation_id: str,
        project_id: str,
        provenance: BuildProvenance,
    ) -> Path:
        directory = self.project_dir(organisation_id, project_id)
        directory.mkdir(parents=True, exist_ok=True)
        text = json.dumps(provenance.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
        self._atomic_write(directory / PROVENANCE_FILE, text)
        return directory

    def load_provenance(self, organisation_id: str, project_id: str) -> BuildProvenance | None:
        path = self.project_dir(organisation_id, project_id) / PROVENANCE_FILE
        if not path.exists():
            return None
        try:
            text = path.read_text(encoding="utf-8")
            data = json.loads(text)
        except (OSError, json.JSONDecodeError) as exc:
            raise StateError(f"cannot read provenance file {path}: {exc}") from exc
        try:
            return BuildProvenance.model_validate(data)
        except ValidationError as exc:
            fields = ", ".join(".".join(str(part) for part in item["loc"]) for item in exc.errors())
            raise StateError(f"invalid build provenance in {path}: {fields}") from exc

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, path)

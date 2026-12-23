"""Immutable application artifact build orchestration."""

from __future__ import annotations

import subprocess
import urllib.request
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from shopstack.application.errors import BuildError
from shopstack.application.models import BuildProvenance
from shopstack.application.prestashop import (
    artifact_image_name,
    extract_distribution,
    render_artifact_dockerfile,
    render_entrypoint_script,
)
from shopstack.application.retrieve import UrlOpener, retrieve_archive

CompletedProcess = subprocess.CompletedProcess[str]
Runner = Callable[[Sequence[str]], CompletedProcess]


def _subprocess_runner(argv: Sequence[str]) -> CompletedProcess:
    try:
        return subprocess.run(list(argv), capture_output=True, text=True, check=False)
    except OSError as exc:
        return subprocess.CompletedProcess(list(argv), 127, "", str(exc))


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def build_artifact(
    *,
    application_type: str,
    organisation_id: str,
    project_id: str,
    version: str,
    upstream_url: str,
    upstream_sha256: str,
    base_image: str,
    shopstack_version: str,
    build_dir: Path,
    customisation_revision: str | None = None,
    built_at: str | None = None,
    runner: Runner = _subprocess_runner,
    urlopen: UrlOpener = urllib.request.urlopen,
    post_extract: Callable[[Path], None] | None = None,
) -> BuildProvenance:
    """Retrieve, verify and build an immutable application artifact image."""
    build_dir = Path(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)

    archive = retrieve_archive(
        upstream_url, upstream_sha256, build_dir / "release.zip", urlopen=urlopen
    )

    context_dir = build_dir / "context"
    extract_distribution(archive, context_dir)
    if post_extract is not None:
        post_extract(context_dir)

    (context_dir / "Dockerfile").write_text(
        render_artifact_dockerfile(base_image), encoding="utf-8"
    )
    (context_dir / ".shopstack-entrypoint.sh").write_text(
        render_entrypoint_script(), encoding="utf-8"
    )

    image = artifact_image_name(organisation_id, project_id, version)
    completed = runner(["docker", "build", "-t", image, str(context_dir)])
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip() or "docker build failed"
        raise BuildError(f"docker build failed: {detail}")

    inspected = runner(["docker", "inspect", "--format", "{{.Id}}", image])
    if inspected.returncode != 0:
        detail = (inspected.stderr or "").strip() or "docker inspect failed"
        raise BuildError(f"docker inspect failed: {detail}")

    return BuildProvenance(
        schema_version=1,
        application_type=application_type,
        application_version=version,
        upstream_url=upstream_url,
        upstream_sha256=upstream_sha256,
        base_image=base_image,
        artifact_image=image,
        artifact_digest=inspected.stdout.strip() or None,
        customisation_revision=customisation_revision,
        shopstack_version=shopstack_version,
        built_at=built_at if built_at is not None else _now_iso(),
    )

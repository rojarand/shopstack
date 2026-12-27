"""Immutable application artifact build orchestration."""

from __future__ import annotations

import re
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
from shopstack.logging import log_command_finish, log_command_start, log_event

CompletedProcess = subprocess.CompletedProcess[str]
Runner = Callable[[Sequence[str]], CompletedProcess]
LineHandler = Callable[[str], None]
ProgressCallback = Callable[[int, str], None]

_STEP_PATTERN = re.compile(r"^#(\d+) \[(\d+)/(\d+)\](?:\s+(.*))?$")
_DONE_PATTERN = re.compile(r"^#(\d+)\s+DONE\b")


def _streaming_runner(
    argv: Sequence[str], *, on_line: LineHandler | None = None
) -> CompletedProcess:
    started = log_command_start(argv)
    try:
        process = subprocess.Popen(
            list(argv),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except OSError as exc:
        log_command_finish(argv, 127, started, error=str(exc))
        return subprocess.CompletedProcess(list(argv), 127, "", str(exc))

    lines: list[str] = []
    assert process.stdout is not None
    for line in process.stdout:
        lines.append(line)
        if on_line is not None:
            on_line(line.rstrip("\r\n"))
    returncode = process.wait()
    output = "".join(lines)
    log_command_finish(
        argv,
        returncode,
        started,
        error=output.strip()[-1000:] if returncode != 0 else None,
    )
    return subprocess.CompletedProcess(list(argv), returncode, output, "")


class _DockerBuildProgress:
    """Translate BuildKit plain progress steps into percent updates."""

    def __init__(self, report: ProgressCallback, start: int, end: int) -> None:
        self._report = report
        self._start = start
        self._end = end
        self._total = 0
        self._steps: set[int] = set()
        self._completed: set[int] = set()

    def line(self, line: str) -> None:
        stripped = line.strip()
        step = _STEP_PATTERN.match(stripped)
        if step is not None:
            step_id, index, total, description = step.groups()
            self._total = int(total)
            self._steps.add(int(step_id))
            log_event(
                "build.step",
                step=int(step_id),
                index=int(index),
                total=int(total),
                description=description or "",
            )
            percent = self._start + (self._end - self._start) * (int(index) - 1) // self._total
            label = f"build image ({index}/{total})"
            if description:
                label = f"{label}: {description}"
            self._report(min(percent, self._end), label)
            return

        done = _DONE_PATTERN.match(stripped)
        if done is not None:
            step_id = int(done.group(1))
            if step_id in self._steps:
                self._completed.add(step_id)
                log_event("build.step.done", step=step_id)
                percent = self._start + (self._end - self._start) * len(self._completed) // max(
                    self._total, 1
                )
                self._report(min(percent, self._end), "build image")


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
    runner: Runner | None = None,
    urlopen: UrlOpener = urllib.request.urlopen,
    post_extract: Callable[[Path], None] | None = None,
    progress: ProgressCallback | None = None,
) -> BuildProvenance:
    """Retrieve, verify and build an immutable application artifact image."""
    build_dir = Path(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)

    last_report: tuple[int, str] | None = None

    def report(percent: int, message: str) -> None:
        nonlocal last_report
        if last_report != (percent, message):
            last_report = (percent, message)
            log_event("build.progress", percent=percent, message=message)
        if progress is not None:
            progress(percent, message)

    def download_progress(downloaded: int, total: int | None) -> None:
        if total is not None and total > 0:
            report(min(30, downloaded * 30 // total), "retrieve archive")
        elif downloaded == 0:
            report(0, "retrieve archive")

    report(0, "retrieve archive")
    archive = retrieve_archive(
        upstream_url,
        upstream_sha256,
        build_dir / "release.zip",
        urlopen=urlopen,
        progress=download_progress,
    )
    report(30, "extract archive")

    context_dir = build_dir / "context"
    extract_distribution(archive, context_dir)
    if post_extract is not None:
        report(40, "apply customisations")
        post_extract(context_dir)

    report(46, "prepare build context")
    (context_dir / "Dockerfile").write_text(
        render_artifact_dockerfile(base_image), encoding="utf-8"
    )
    (context_dir / ".shopstack-entrypoint.sh").write_text(
        render_entrypoint_script(), encoding="utf-8"
    )

    image = artifact_image_name(organisation_id, project_id, version)
    report(50, "build image")
    build_command = ["docker", "build", "-t", image, str(context_dir)]
    if runner is None:
        build_progress = _DockerBuildProgress(report, 50, 95)
        completed = _streaming_runner(build_command, on_line=build_progress.line)
    else:
        completed = runner(build_command)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip() or "docker build failed"
        raise BuildError(f"docker build failed: {detail}")
    report(95, "inspect image")

    inspect_command = ["docker", "inspect", "--format", "{{.Id}}", image]
    inspected = _streaming_runner(inspect_command) if runner is None else runner(inspect_command)
    if inspected.returncode != 0:
        detail = (inspected.stderr or inspected.stdout or "").strip() or "docker inspect failed"
        raise BuildError(f"docker inspect failed: {detail}")
    report(98, "artifact image built")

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

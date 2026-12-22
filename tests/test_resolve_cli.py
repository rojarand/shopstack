from __future__ import annotations

import json
from pathlib import Path

import pytest

from shopstack.cli import main

EXAMPLES_ROOT = Path(__file__).resolve().parent.parent / "examples" / "config"


def test_resolve_cli_emits_deterministic_lock(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["resolve", str(EXAMPLES_ROOT), "--project", "example-shop"]) == 0
    first_out = capsys.readouterr().out

    assert main(["resolve", str(EXAMPLES_ROOT), "--project", "example-shop"]) == 0
    second_out = capsys.readouterr().out

    assert first_out == second_out
    data = json.loads(first_out)
    assert data["components"]["application"]["version"] == "8.2.0"
    assert data["platform"] == "linux/amd64"
    assert data["schema_version"] == 2


def test_resolve_cli_writes_output_file_deterministically(tmp_path: Path) -> None:
    output = tmp_path / "locks" / "example-shop.json"
    assert (
        main(
            [
                "resolve",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--output",
                str(output),
            ]
        )
        == 0
    )
    first = output.read_text(encoding="utf-8")
    assert (
        main(
            [
                "resolve",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--output",
                str(output),
            ]
        )
        == 0
    )
    assert output.read_text(encoding="utf-8") == first


def test_resolve_cli_restore_mode_returns_existing_lock(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lock_path = tmp_path / "lock.json"
    assert (
        main(
            [
                "resolve",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--output",
                str(lock_path),
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert (
        main(
            [
                "resolve",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--restore-lock",
                str(lock_path),
            ]
        )
        == 0
    )
    restored = json.loads(capsys.readouterr().out)
    assert restored == json.loads(lock_path.read_text(encoding="utf-8"))


def test_resolve_cli_reports_write_errors_cleanly(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("i am a file", encoding="utf-8")
    output = blocker / "lock.json"

    assert (
        main(
            [
                "resolve",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--output",
                str(output),
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error: cannot write lock" in captured.err


def test_resolve_cli_reports_errors_to_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        main(
            [
                "resolve",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--platform",
                "windows/amd64",
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error: target platform 'windows/amd64'" in captured.err


def test_resolve_cli_requires_project_selection_for_multiple_projects(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "organisation.toml").write_text(
        'schema_version = 1\nid = "org"\nname = "Example Organisation"\n',
        encoding="utf-8",
    )
    for project_id in ("one", "two"):
        project_dir = tmp_path / "projects" / project_id
        project_dir.mkdir(parents=True)
        (project_dir / "project.toml").write_text(
            f"""
schema_version = 1
id = "{project_id}"
name = "Shop {project_id}"
organisation = "org"
domains = ["{project_id}.example.com"]
""".lstrip(),
            encoding="utf-8",
        )

    assert main(["resolve", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "command requires exactly one project" in captured.err
    assert "one, two" in captured.err

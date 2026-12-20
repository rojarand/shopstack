from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.cli import main
from tests.support import write_config


def _config_root(tmp_path: Path) -> Path:
    write_config(tmp_path)
    return tmp_path


def test_status_reports_no_recorded_deployment(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _config_root(tmp_path)

    assert main(["status", str(root)]) == 0

    captured = capsys.readouterr()
    assert captured.err == ""
    assert "no recorded deployment for org/shop" in captured.out


def test_verify_reports_no_recorded_deployment(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _config_root(tmp_path)

    assert main(["verify", str(root)]) == 1

    captured = capsys.readouterr()
    assert "no recorded deployment" in captured.err


def test_status_requires_single_project(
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

    assert main(["status", str(tmp_path)]) == 1

    captured = capsys.readouterr()
    assert "command requires exactly one project" in captured.err

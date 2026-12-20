from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.cli import main

EXAMPLES_ROOT = Path(__file__).resolve().parent.parent / "examples" / "config"


def _write_example_lock(tmp_path: Path) -> Path:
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
    return lock_path


def test_plan_reports_clean_error_for_missing_lock(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        main(
            [
                "plan",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--lock",
                str(tmp_path / "missing.json"),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err
    assert "cannot read lock file" in captured.err


def test_plan_with_valid_lock_fails_cleanly_without_docker(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lock_path = _write_example_lock(tmp_path)

    assert (
        main(
            [
                "plan",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--lock",
                str(lock_path),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert "cannot observe state" in captured.err


def test_apply_reports_clean_error_for_missing_lock(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        main(
            [
                "apply",
                str(EXAMPLES_ROOT),
                "--project",
                "example-shop",
                "--lock",
                str(tmp_path / "missing.json"),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    assert "cannot read lock file" in captured.err

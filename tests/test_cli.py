from __future__ import annotations

import subprocess
import sys

import pytest

from shopstack import __version__
from shopstack.cli import main


def test_version_command_prints_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0

    captured = capsys.readouterr()
    assert captured.out == f"shopstack {__version__}\n"
    assert captured.err == ""


def test_module_entry_point_runs_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "shopstack", "version"],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert result.stdout == f"shopstack {__version__}\n"
    assert result.stderr == ""


def test_missing_command_fails(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main([])

    assert exc_info.value.code == 2
    assert "usage:" in capsys.readouterr().err


def test_unknown_command_fails(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["not-a-command"])

    assert exc_info.value.code == 2
    assert "invalid choice" in capsys.readouterr().err

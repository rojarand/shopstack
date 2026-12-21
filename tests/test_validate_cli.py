from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.cli import main

EXAMPLES_ROOT = Path(__file__).resolve().parent.parent / "examples" / "config"


def test_validate_cli_accepts_examples(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(EXAMPLES_ROOT)]) == 0

    captured = capsys.readouterr()
    assert captured.out == "valid: example-org/example-shop\n"
    assert captured.err == ""


def test_validate_cli_reports_errors_without_printing_secret_values(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project_dir = tmp_path / "projects" / "shop"
    project_dir.mkdir(parents=True)
    (tmp_path / "organisation.toml").write_text(
        'schema_version = 1\nid = "org"\nname = "Example Organisation"\n',
        encoding="utf-8",
    )
    (project_dir / "project.toml").write_text(
        """
schema_version = 1
id = "shop"
name = "Example Shop"
organisation = "org"
domains = ["shop.example.com"]

[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"
""".lstrip(),
        encoding="utf-8",
    )
    secret_value = "cli-must-not-print-this"
    secret_path = project_dir / "secrets.env"
    secret_path.write_text(f"DATABASE_PASSWORD={secret_value}\n", encoding="utf-8")
    secret_path.chmod(0o644)

    assert main(["validate", str(tmp_path)]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err
    assert "permissions 0644 are too open" in captured.err
    assert secret_value not in captured.err


def test_validate_cli_require_secrets(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project_dir = tmp_path / "projects" / "shop"
    project_dir.mkdir(parents=True)
    (tmp_path / "organisation.toml").write_text(
        'schema_version = 1\nid = "org"\nname = "Example Organisation"\n',
        encoding="utf-8",
    )
    (project_dir / "project.toml").write_text(
        """
schema_version = 1
id = "shop"
name = "Example Shop"
organisation = "org"
domains = ["shop.example.com"]

[[secrets]]
name = "DATABASE_PASSWORD"
purpose = "Database password"
""".lstrip(),
        encoding="utf-8",
    )

    assert main(["validate", "--require-secrets", str(tmp_path)]) == 1

    captured = capsys.readouterr()
    assert "missing required secret 'DATABASE_PASSWORD'" in captured.err

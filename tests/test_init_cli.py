from __future__ import annotations

from pathlib import Path

import pytest

from shopstack.cli import main
from shopstack.config import load_configuration


def test_init_creates_organisation_project_and_secret_template(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "config"

    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "shop",
                "--name",
                "Example Shop",
                "--domain",
                "shop.example.com",
                "--domain",
                "www.example.com",
            ]
        )
        == 0
    )

    captured = capsys.readouterr()
    assert "created:" in captured.out
    assert (root / "organisation.toml").is_file()
    project_path = root / "projects" / "shop" / "project.toml"
    assert project_path.is_file()
    example_path = root / "projects" / "shop" / "secrets.env.example"
    assert "DATABASE_PASSWORD=" in example_path.read_text(encoding="utf-8")
    assert "ADMIN_PASSWORD=" in example_path.read_text(encoding="utf-8")

    loaded = load_configuration(root, project_id="shop")[0]
    assert loaded.config.organisation_id == "org"
    assert loaded.config.project_id == "shop"
    assert loaded.config.domains == ["shop.example.com", "www.example.com"]
    assert [secret.name for secret in loaded.config.secrets] == [
        "DATABASE_PASSWORD",
        "ADMIN_PASSWORD",
    ]
    assert loaded.config.settings.web.server == "nginx"


def test_init_reuses_existing_organisation_and_adds_project(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "config"
    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "one",
                "--name",
                "Shop One",
                "--domain",
                "one.example.com",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert (
        main(
            [
                "init",
                str(root),
                "--project",
                "two",
                "--name",
                "Shop Two",
                "--domain",
                "two.example.com",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    assert load_configuration(root, project_id="two")[0].config.organisation_id == "org"


def test_init_rejects_existing_project_and_mismatched_organisation(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "config"
    base = [
        "init",
        str(root),
        "--organisation",
        "org",
        "--organisation-name",
        "Example Organisation",
        "--project",
        "shop",
        "--name",
        "Example Shop",
        "--domain",
        "shop.example.com",
    ]
    assert main(base) == 0
    capsys.readouterr()

    assert main(base) == 1
    assert "project directory already exists" in capsys.readouterr().err

    assert (
        main(
            [
                "init",
                str(root),
                "--project",
                "other",
                "--name",
                "Other Shop",
                "--domain",
                "other.example.com",
                "--organisation",
                "other-org",
            ]
        )
        == 1
    )
    assert "does not match requested" in capsys.readouterr().err


def test_init_rejects_invalid_domain_without_leaving_partial_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "config"

    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "shop",
                "--name",
                "Example Shop",
                "--domain",
                "not a domain",
            ]
        )
        == 1
    )
    assert "error:" in capsys.readouterr().err
    assert not (root / "projects" / "shop").exists()


def test_init_rejects_invalid_identifier_without_creating_root(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "new-root"

    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "bad.project",
                "--name",
                "Example Shop",
                "--domain",
                "shop.example.com",
            ]
        )
        == 1
    )
    assert "error:" in capsys.readouterr().err
    assert not root.exists()


def test_init_reports_root_creation_error_cleanly(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")

    assert (
        main(
            [
                "init",
                str(blocker),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "shop",
                "--name",
                "Example Shop",
                "--domain",
                "shop.example.com",
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert "cannot create deployment repository root" in captured.err
    assert "Traceback" not in captured.err


def test_config_edit_helpers_update_tls_and_backup(tmp_path: Path) -> None:
    from shopstack.config import configure_backup, enable_tls, init_project, load_configuration

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    enable_tls(tmp_path, "shop", email="ops@example.test")
    configure_backup(
        tmp_path,
        "shop",
        destination_name="cloud",
        destination_type="google-drive",
        remote="gdrive",
        user=None,
        host=None,
        path="shopstack/shop",
        schedule="0 3 * * *",
        timezone="UTC",
        required_secrets=["RESTIC_PASSWORD", "GOOGLE_DRIVE_CREDENTIALS"],
    )

    config = load_configuration(tmp_path, project_id="shop")[0].config
    assert config.settings.tls.enabled is True
    assert config.settings.tls.email == "ops@example.test"
    assert config.settings.tls.challenge == "http-01"
    assert config.settings.backup.enabled is True
    assert config.settings.backup.schedule == "0 3 * * *"
    assert config.settings.backup.timezone == "UTC"
    destination = config.settings.backup.destinations[0]
    assert destination.name == "cloud"
    assert destination.type == "google-drive"
    assert destination.remote == "gdrive"
    assert destination.path == "shopstack/shop"
    assert {secret.name for secret in config.secrets} >= {
        "DATABASE_PASSWORD",
        "ADMIN_PASSWORD",
        "RESTIC_PASSWORD",
        "GOOGLE_DRIVE_CREDENTIALS",
    }


def test_enable_tls_rejects_invalid_email_without_modifying_project(tmp_path: Path) -> None:
    from shopstack.config import ConfigurationError, enable_tls, init_project

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    project_path = tmp_path / "projects" / "shop" / "project.toml"
    original = project_path.read_text(encoding="utf-8")

    with pytest.raises(ConfigurationError, match=r"settings\.tls\.email"):
        enable_tls(tmp_path, "shop", email="rojarand.ddns.net")

    assert project_path.read_text(encoding="utf-8") == original


def test_config_edit_helpers_support_multiple_backup_destinations(tmp_path: Path) -> None:
    from shopstack.config import (
        BackupDestinationEdit,
        configure_backup_destinations,
        init_project,
        load_configuration,
    )

    init_project(
        tmp_path,
        organisation_id="org",
        organisation_name="Example Organisation",
        project_id="shop",
        project_name="Example Shop",
        domains=["shop.example.test"],
    )
    configure_backup_destinations(
        tmp_path,
        "shop",
        destinations=[
            BackupDestinationEdit(
                name="remote-sftp",
                destination_type="sftp",
                user="backup",
                host="backup.example.test",
                path="/srv/backups/shop",
                required_secrets=("RESTIC_PASSWORD", "BACKUP_SFTP_PRIVATE_KEY"),
            ),
            BackupDestinationEdit(
                name="google-drive",
                destination_type="google-drive",
                remote="gdrive",
                path="shopstack/shop",
                required_secrets=("RESTIC_PASSWORD", "GOOGLE_DRIVE_CREDENTIALS"),
            ),
        ],
        schedule="0 3 * * *",
        timezone="UTC",
    )

    config = load_configuration(tmp_path, project_id="shop")[0].config
    destinations = config.settings.backup.destinations
    assert [destination.name for destination in destinations] == [
        "remote-sftp",
        "google-drive",
    ]
    assert [destination.type for destination in destinations] == ["sftp", "google-drive"]
    assert {secret.name for secret in config.secrets} >= {
        "RESTIC_PASSWORD",
        "BACKUP_SFTP_PRIVATE_KEY",
        "GOOGLE_DRIVE_CREDENTIALS",
    }


def test_init_creates_gitignore_for_secrets_and_generated_state(tmp_path: Path) -> None:
    root = tmp_path / "config"
    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "shop",
                "--name",
                "Example Shop",
                "--domain",
                "shop.example.com",
            ]
        )
        == 0
    )

    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".shopstack-state/" in gitignore
    assert "restore-*/" in gitignore
    assert "secrets.env" in gitignore
    assert "*.secrets.env" in gitignore
    assert "*.secrets.toml" in gitignore
    assert "!.env.example" in gitignore


def test_init_preserves_existing_gitignore_and_adds_missing_secret_rules(
    tmp_path: Path,
) -> None:
    root = tmp_path / "config"
    root.mkdir()
    (root / ".gitignore").write_text("# custom rule\ncustom-file\nsecrets.env\n", encoding="utf-8")
    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "shop",
                "--name",
                "Example Shop",
                "--domain",
                "shop.example.com",
            ]
        )
        == 0
    )

    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert "# custom rule" in gitignore
    assert "custom-file" in gitignore
    assert gitignore.splitlines().count("secrets.env") == 1
    assert ".shopstack-state/" in gitignore
    assert "*.secrets.env" in gitignore


def test_init_creates_readme_scaffold(tmp_path: Path) -> None:
    root = tmp_path / "config"
    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "shop",
                "--name",
                "Example Shop",
                "--domain",
                "shop.example.com",
            ]
        )
        == 0
    )

    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "# Shopstack deployment: Example Shop" in readme
    assert "`org/shop`" in readme
    assert "`shop.example.com`" in readme
    assert "secrets.env" in readme
    assert "$SHOPSTACK menu" in readme
    assert "/path/to/" not in readme
    assert "backup create . --project shop" in readme


def test_init_preserves_existing_readme(tmp_path: Path) -> None:
    root = tmp_path / "config"
    root.mkdir()
    (root / "README.md").write_text("# Custom deployment notes\n", encoding="utf-8")
    assert (
        main(
            [
                "init",
                str(root),
                "--organisation",
                "org",
                "--organisation-name",
                "Example Organisation",
                "--project",
                "shop",
                "--name",
                "Example Shop",
                "--domain",
                "shop.example.com",
            ]
        )
        == 0
    )

    assert (root / "README.md").read_text(encoding="utf-8") == "# Custom deployment notes\n"

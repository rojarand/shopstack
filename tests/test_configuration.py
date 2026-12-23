from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from shopstack.config import ConfigurationError, load_configuration

EXAMPLES_ROOT = Path(__file__).resolve().parent.parent / "examples" / "config"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")


def _organisation(path: Path, *, organisation_id: str = "org") -> None:
    _write(
        path / "organisation.toml",
        f"""
        schema_version = 1
        id = "{organisation_id}"
        name = "Example Organisation"
        """,
    )


def _project(
    path: Path,
    *,
    project_id: str = "shop",
    organisation_id: str = "org",
    extra: str = "",
) -> Path:
    project_dir = path / "projects" / project_id
    _write(
        project_dir / "project.toml",
        f"""
        schema_version = 1
        id = "{project_id}"
        name = "Example Shop"
        organisation = "{organisation_id}"
        domains = ["shop.example.com"]

        [settings.application]
        version_policy = "pinned"
        version = "8.2.0"

        {extra}
        """,
    )
    return project_dir


def test_example_configuration_validates() -> None:
    loaded = load_configuration(EXAMPLES_ROOT)

    assert len(loaded) == 1
    config = loaded[0].config
    assert config.organisation_id == "example-org"
    assert config.project_id == "example-shop"
    assert config.domains == ["shop.example.com", "www.example.com"]
    assert config.settings.application.version == "8.2.0"
    assert config.settings.backup.enabled is True
    assert loaded[0].secret_file is None


def test_precedence_is_defaults_then_global_then_organisation_then_project(
    tmp_path: Path,
) -> None:
    _write(
        tmp_path / "global.toml",
        """
        schema_version = 1

        [defaults.application]
        version_policy = "pinned"
        version = "8.0.0"

        [defaults.deployment]
        keep_releases = 7

        [defaults.services.redis]
        enabled = false
        """,
    )
    _write(
        tmp_path / "organisation.toml",
        """
        schema_version = 1
        id = "org"
        name = "Example Organisation"

        [defaults.application]
        version = "8.1.0"

        [defaults.deployment]
        keep_releases = 9
        """,
    )
    _write(
        tmp_path / "projects" / "shop" / "project.toml",
        """
        schema_version = 1
        id = "shop"
        name = "Example Shop"
        organisation = "org"
        domains = ["shop.example.com"]

        [settings.deployment]
        keep_releases = 11

        [settings.runtime]
        php = "8.3"
        """,
    )

    loaded = load_configuration(tmp_path)
    settings = loaded[0].config.settings

    assert settings.application.version_policy == "pinned"
    assert settings.application.version == "8.1.0"
    assert settings.deployment.keep_releases == 11
    assert settings.runtime.php == "8.3"
    assert settings.web.server == "nginx"
    assert settings.services.redis.enabled is False


def test_global_configuration_is_optional(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _project(tmp_path)

    loaded = load_configuration(tmp_path)

    assert loaded[0].config.settings.web.server == "nginx"
    assert loaded[0].config.settings.deployment.environment == "production"


def test_unknown_field_is_rejected_with_field_path(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _project(tmp_path, extra="unknown_setting = true")

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "project.toml" in message
    assert "Extra inputs are not permitted" in message
    assert "unknown_setting" in message


def test_invalid_field_type_is_rejected_with_actionable_diagnostic(tmp_path: Path) -> None:
    _organisation(tmp_path)
    project_dir = tmp_path / "projects" / "shop"
    _write(
        project_dir / "project.toml",
        """
        schema_version = 1
        id = "shop"
        name = "Example Shop"
        organisation = "org"
        domains = "shop.example.com"
        """,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    diagnostic = exc_info.value.diagnostics[0]
    assert diagnostic.field == "domains"
    assert "valid list" in diagnostic.message


def test_invalid_toml_reports_file_without_traceback(tmp_path: Path) -> None:
    _organisation(tmp_path)
    project_dir = _project(tmp_path)
    (project_dir / "project.toml").write_text("schema_version = [", encoding="utf-8")

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "invalid TOML" in message
    assert "project.toml" in message


@pytest.mark.parametrize(
    ("project_toml", "expected_field", "expected_message"),
    [
        (
            """
            schema_version = 1
            id = "shop"
            name = "Example Shop"
            organisation = "org"
            domains = ["shop.example.com"]

            [settings.application]
            version_policy = "pinned"
            """,
            "settings.application.version",
            "is required when version_policy is 'pinned'",
        ),
        (
            """
            schema_version = 1
            id = "shop"
            name = "Example Shop"
            organisation = "org"
            domains = ["shop.example.com"]

            [settings.application]
            version_policy = "latest-stable"
            version = "8.2.0"
            """,
            "settings.application.version",
            "must not be set when version_policy is 'latest-stable'",
        ),
        (
            """
            schema_version = 1
            id = "shop"
            name = "Example Shop"
            organisation = "org"
            domains = ["shop.example.com"]

            [settings.tls]
            enabled = true
            provider = "letsencrypt"
            challenge = "http-01"
            """,
            "settings.tls.email",
            "is required when TLS is enabled",
        ),
        (
            """
            schema_version = 1
            id = "shop"
            name = "Example Shop"
            organisation = "org"
            domains = ["shop.example.com"]

            [settings.services.mail]
            enabled = true
            provider = "mailcow"
            """,
            "settings.services.mail.host",
            "is required when mail is enabled",
        ),
        (
            """
            schema_version = 1
            id = "shop"
            name = "Example Shop"
            organisation = "org"
            domains = ["shop.example.com"]

            [settings.backup]
            enabled = true
            """,
            "settings.backup.schedule",
            "is required when backup is enabled",
        ),
    ],
)
def test_cross_field_constraints_report_precise_errors(
    tmp_path: Path,
    project_toml: str,
    expected_field: str,
    expected_message: str,
) -> None:
    _organisation(tmp_path)
    project_dir = tmp_path / "projects" / "shop"
    _write(project_dir / "project.toml", project_toml)

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    matching = [item for item in exc_info.value.diagnostics if item.field == expected_field]
    assert matching
    assert expected_message in matching[0].message


def test_duplicate_domains_are_rejected(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _write(
        tmp_path / "projects" / "shop" / "project.toml",
        """
        schema_version = 1
        id = "shop"
        name = "Example Shop"
        organisation = "org"
        domains = ["shop.example.com", "shop.example.com"]
        """,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "domains[1]" in message
    assert "duplicates domains[0]" in message


def test_project_id_must_match_directory(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _write(
        tmp_path / "projects" / "shop" / "project.toml",
        """
        schema_version = 1
        id = "different-shop"
        name = "Example Shop"
        organisation = "org"
        domains = ["shop.example.com"]
        """,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "must match project directory name 'shop'" in message


def test_project_organisation_must_match_organisation_file(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _project(tmp_path, organisation_id="other-org")

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "must match organisation id 'org'" in message


def test_duplicate_domains_across_projects_are_rejected(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _project(tmp_path, project_id="shop")
    _project(tmp_path, project_id="second-shop")

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "domain 'shop.example.com' is already used by project 'second-shop'" in message
    assert "projects/shop/project.toml" in message


def test_unknown_project_selection_lists_available_projects(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _project(tmp_path)

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path, project_id="missing")

    message = str(exc_info.value)
    assert "available projects: shop" in message


def test_backup_destination_secret_must_be_declared(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _write(
        tmp_path / "projects" / "shop" / "project.toml",
        """
        schema_version = 1
        id = "shop"
        name = "Example Shop"
        organisation = "org"
        domains = ["shop.example.com"]

        [[secrets]]
        name = "BACKUP_KEY"
        purpose = "Backup encryption"

        [settings.backup]
        enabled = true
        schedule = "0 2 * * *"

        [[settings.backup.destinations]]
        name = "remote"
        type = "sftp"
        user = "backup"
        host = "backup.example.com"
        path = "/srv/backups/shop"
        required_secrets = ["BACKUP_KEY", "BACKUP_SSH_KEY"]
        """,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "BACKUP_SSH_KEY" in message
    assert "is not declared in project secrets" in message


def test_backup_destination_location_fields_are_validated(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _write(
        tmp_path / "projects" / "shop" / "project.toml",
        """
        schema_version = 1
        id = "shop"
        name = "Example Shop"
        organisation = "org"
        domains = ["shop.example.com"]

        [[secrets]]
        name = "BACKUP_KEY"
        purpose = "Backup encryption"

        [settings.backup]
        enabled = true
        schedule = "0 2 * * *"

        [[settings.backup.destinations]]
        name = "remote"
        type = "sftp"
        required_secrets = ["BACKUP_KEY"]
        """,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "settings.backup.destinations[0].user: is required" in message
    assert "settings.backup.destinations[0].host: is required" in message
    assert "settings.backup.destinations[0].path: is required" in message


def test_backup_destination_google_drive_location_fields_are_validated(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _write(
        tmp_path / "projects" / "shop" / "project.toml",
        """
        schema_version = 1
        id = "shop"
        name = "Example Shop"
        organisation = "org"
        domains = ["shop.example.com"]

        [[secrets]]
        name = "BACKUP_KEY"
        purpose = "Backup encryption"

        [settings.backup]
        enabled = true
        schedule = "0 2 * * *"

        [[settings.backup.destinations]]
        name = "cloud"
        type = "google-drive"
        remote = "gdrive"
        path = "backups/shop"
        user = "not-allowed"
        required_secrets = ["BACKUP_KEY"]
        """,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "settings.backup.destinations[0].user: must not be set" in message


def test_backup_schedule_and_timezone_are_validated(tmp_path: Path) -> None:
    _organisation(tmp_path)
    _write(
        tmp_path / "projects" / "shop" / "project.toml",
        """
        schema_version = 1
        id = "shop"
        name = "Example Shop"
        organisation = "org"
        domains = ["shop.example.com"]

        [[secrets]]
        name = "BACKUP_KEY"
        purpose = "Backup encryption"

        [settings.backup]
        enabled = true
        schedule = "not-a-cron"
        timezone = "Mars/Olympus"

        [[settings.backup.destinations]]
        name = "remote"
        type = "sftp"
        user = "backup"
        host = "backup.example.com"
        path = "/srv/backups/shop"
        required_secrets = ["BACKUP_KEY"]
        """,
    )

    with pytest.raises(ConfigurationError) as exc_info:
        load_configuration(tmp_path)

    message = str(exc_info.value)
    assert "settings.backup.schedule: is not a valid five-field cron expression" in message
    assert "settings.backup.timezone: unknown timezone 'Mars/Olympus'" in message

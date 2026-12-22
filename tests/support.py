from __future__ import annotations

from pathlib import Path

from shopstack.config import LoadedConfiguration, load_configuration
from shopstack.versioning import LoadedCatalog, load_compatibility_catalog

FIXTURE_CATALOG = Path(__file__).resolve().parent / "fixtures" / "compatibility.toml"
TEST_NGINX_VERSION = "1.28.0"


def fixture_catalog() -> LoadedCatalog:
    return load_compatibility_catalog(FIXTURE_CATALOG)


def write_config(
    root: Path,
    *,
    project_id: str = "shop",
    app_policy: str = "pinned",
    app_version: str | None = "8.2.0",
    php: str = "8.2",
    database_engine: str = "mariadb",
    database_policy: str = "latest-patch",
    database_version: str | None = None,
    redis_enabled: bool = True,
    mail_enabled: bool = False,
) -> LoadedConfiguration:
    root.mkdir(parents=True, exist_ok=True)
    project_dir = root / "projects" / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    (root / "organisation.toml").write_text(
        'schema_version = 1\nid = "org"\nname = "Example Organisation"\n',
        encoding="utf-8",
    )

    application_lines = [
        "[settings.application]",
        f'version_policy = "{app_policy}"',
    ]
    if app_version is not None and app_policy == "pinned":
        application_lines.append(f'version = "{app_version}"')

    database_lines = [
        "[settings.database]",
        f'engine = "{database_engine}"',
        f'version_policy = "{database_policy}"',
    ]
    if database_version is not None and database_policy == "pinned":
        database_lines.append(f'version = "{database_version}"')

    mail_lines = ["[settings.services.mail]", f"enabled = {str(mail_enabled).lower()}"]
    if mail_enabled:
        mail_lines.extend(['provider = "mailcow"', 'host = "mail.example.com"'])

    project_toml = "\n".join(
        [
            "schema_version = 1",
            f'id = "{project_id}"',
            'name = "Example Shop"',
            'organisation = "org"',
            f'domains = ["{project_id}.example.com"]',
            "",
            *application_lines,
            "",
            "[settings.runtime]",
            f'php = "{php}"',
            "",
            *database_lines,
            "",
            "[settings.web]",
            'server = "nginx"',
            "",
            "[settings.services.redis]",
            f"enabled = {str(redis_enabled).lower()}",
            "",
            *mail_lines,
            "",
        ]
    )
    (project_dir / "project.toml").write_text(project_toml, encoding="utf-8")
    return load_configuration(root, project_id=project_id)[0]

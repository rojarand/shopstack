"""Deterministic configuration scaffolding for new shop projects."""

from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

from pydantic import ValidationError

from shopstack.config.errors import ConfigurationError, Diagnostic
from shopstack.config.loader import load_configuration
from shopstack.config.models import OrganisationConfig, ProjectConfig


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def _organisation_text(config: OrganisationConfig) -> str:
    return (
        f"schema_version = 1\nid = {_toml_string(config.id)}\nname = {_toml_string(config.name)}\n"
    )


def _project_text(config: ProjectConfig) -> str:
    domains = ", ".join(_toml_string(domain) for domain in config.domains)
    return (
        "schema_version = 1\n"
        f"id = {_toml_string(config.id)}\n"
        f"name = {_toml_string(config.name)}\n"
        f"organisation = {_toml_string(config.organisation)}\n"
        f"domains = [{domains}]\n"
        "\n"
        "[[secrets]]\n"
        'name = "DATABASE_PASSWORD"\n'
        'purpose = "Password for the application database user"\n'
        "\n"
        "[[secrets]]\n"
        'name = "ADMIN_PASSWORD"\n'
        'purpose = "Initial PrestaShop administrator password"\n'
        "\n"
        "[settings.application]\n"
        'type = "prestashop"\n'
        'version_policy = "latest-stable"\n'
        "\n"
        "[settings.runtime]\n"
        'php = "8.2"\n'
        "\n"
        "[settings.database]\n"
        'engine = "mariadb"\n'
        'version_policy = "latest-patch"\n'
        "\n"
        "[settings.web]\n"
        'server = "nginx"\n'
    )


def _validation_error(source: Path, exc: ValidationError) -> ConfigurationError:
    diagnostics = [
        Diagnostic(
            source=source,
            field=".".join(str(part) for part in item["loc"]) or None,
            message=item["msg"],
        )
        for item in exc.errors(include_url=False, include_input=False)
    ]
    return ConfigurationError(diagnostics)


def init_project(
    root: Path,
    *,
    organisation_id: str | None,
    organisation_name: str | None,
    project_id: str,
    project_name: str,
    domains: list[str],
) -> tuple[Path, Path]:
    """Create organisation and project configuration files for a new shop.

    Existing organisation configuration is reused and must match supplied
    identity flags. Existing target files are never overwritten.
    """
    root = Path(root)
    org_path = root / "organisation.toml"
    created_org = False

    if org_path.exists():
        try:
            org_config = OrganisationConfig.model_validate(
                tomllib.loads(org_path.read_text(encoding="utf-8"))
            )
        except Exception as exc:
            raise ConfigurationError(
                Diagnostic(source=org_path, message=f"existing organisation is invalid: {exc}")
            ) from exc
        if organisation_id is not None and organisation_id != org_config.id:
            raise ConfigurationError(
                Diagnostic(
                    source=org_path,
                    field="id",
                    message=(
                        f"existing organisation id '{org_config.id}' does not match "
                        f"requested '{organisation_id}'"
                    ),
                )
            )
        if organisation_name is not None and organisation_name != org_config.name:
            raise ConfigurationError(
                Diagnostic(
                    source=org_path,
                    field="name",
                    message=(
                        f"existing organisation name '{org_config.name}' does not match "
                        f"requested '{organisation_name}'"
                    ),
                )
            )
    else:
        if organisation_id is None or organisation_name is None:
            raise ConfigurationError(
                Diagnostic(
                    source=org_path,
                    message=(
                        "'--organisation' and '--organisation-name' are required when "
                        "organisation.toml does not exist"
                    ),
                )
            )
        try:
            org_config = OrganisationConfig.model_validate(
                {
                    "schema_version": 1,
                    "id": organisation_id,
                    "name": organisation_name,
                }
            )
        except ValidationError as exc:
            raise _validation_error(org_path, exc) from exc
        created_org = True

    project_dir = root / "projects" / project_id
    project_path = project_dir / "project.toml"
    if project_dir.exists():
        raise ConfigurationError(
            Diagnostic(source=project_dir, message="project directory already exists")
        )

    try:
        project_config = ProjectConfig.model_validate(
            {
                "schema_version": 1,
                "id": project_id,
                "name": project_name,
                "organisation": org_config.id,
                "domains": domains,
            }
        )
    except ValidationError as exc:
        raise _validation_error(project_path, exc) from exc

    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        reason = exc.strerror or exc.__class__.__name__
        raise ConfigurationError(
            Diagnostic(
                source=root,
                message=f"cannot create deployment repository root: {reason}",
            )
        ) from exc

    try:
        if created_org:
            org_path.write_text(_organisation_text(org_config), encoding="utf-8")
        project_dir.mkdir(parents=True)
        project_path.write_text(_project_text(project_config), encoding="utf-8")
        example_path = project_dir / "secrets.env.example"
        example_path.write_text(
            "# Copy to secrets.env, fill in values and run: chmod 600 secrets.env\n"
            "# Password for the application database user.\n"
            "DATABASE_PASSWORD=\n"
            "# PrestaShop administrator password; use 8 to 72 characters.\n"
            "ADMIN_PASSWORD=\n",
            encoding="utf-8",
        )
        load_configuration(root, project_id=project_id)
    except ConfigurationError:
        shutil.rmtree(project_dir, ignore_errors=True)
        if created_org:
            org_path.unlink(missing_ok=True)
        raise
    except OSError as exc:
        shutil.rmtree(project_dir, ignore_errors=True)
        if created_org:
            org_path.unlink(missing_ok=True)
        reason = exc.strerror or exc.__class__.__name__
        raise ConfigurationError(
            Diagnostic(
                source=root,
                message=f"cannot write project configuration: {reason}",
            )
        ) from exc
    return org_path, project_path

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


_GITIGNORE_PATTERNS = (
    "# Shopstack generated state and scratch directories",
    ".shopstack-state/",
    "restore-*/",
    ".shopstack-workspaces/",
    "",
    "# Secrets (keep .example templates tracked)",
    "secrets.env",
    "secrets.env.*",
    "!secrets.env.example",
    "*.secrets.env",
    "*.secrets.toml",
    ".env",
    ".env.*",
    "!.env.example",
)


def _ensure_gitignore(root: Path) -> tuple[Path, bool, str | None]:
    path = root / ".gitignore"
    if not path.exists():
        path.write_text("\n".join(_GITIGNORE_PATTERNS) + "\n", encoding="utf-8")
        return path, True, None
    original = path.read_text(encoding="utf-8")
    existing_lines = {line.strip() for line in original.splitlines()}
    missing = [
        line
        for line in _GITIGNORE_PATTERNS
        if line and not line.startswith("#") and line not in existing_lines
    ]
    if not missing:
        return path, False, original
    updated = original
    if updated and not updated.endswith("\n"):
        updated += "\n"
    if updated and not updated.endswith("\n\n"):
        updated += "\n"
    updated += "\n".join(missing) + "\n"
    path.write_text(updated, encoding="utf-8")
    return path, True, original


def _readme_text(org: OrganisationConfig, project: ProjectConfig) -> str:
    domains = ", ".join(f"`{domain}`" for domain in project.domains)
    return (
        f"# Shopstack deployment: {project.name}\n"
        "\n"
        f"This repository is a Shopstack deployment for `{org.id}/{project.id}`.\n"
        "\n"
        "## Project\n"
        "\n"
        f"- Organisation: `{org.id}` ({org.name})\n"
        f"- Project: `{project.id}` ({project.name})\n"
        f"- Domains: {domains}\n"
        "\n"
        "## Safety rules\n"
        "\n"
        "- Secret values belong in `projects/<project-id>/secrets.env`, never in Git.\n"
        "- Keep `secrets.env` mode `0600` and preserve a separate encrypted recovery copy.\n"
        "- `.shopstack-state/`, `restore-*/` and local environment files are generated\n"
        "  state or secrets and are excluded by `.gitignore`.\n"
        "- Review plans before applying changes. Backups are required before destructive\n"
        "  operations and restores.\n"
        "\n"
        "## Common commands\n"
        "\n"
        "Run commands from this deployment directory through your Shopstack launcher.\n"
        "In the examples below, `$SHOPSTACK` means the path to that launcher, such as\n"
        "the `bin/shopstack` script inside your Shopstack framework checkout. Open the\n"
        "interactive menu with:\n"
        "\n"
        "```sh\n"
        "$SHOPSTACK menu\n"
        "```\n"
        "\n"
        "Typical lifecycle commands:\n"
        "\n"
        "```sh\n"
        f"$SHOPSTACK validate . --project {project.id}\n"
        f"$SHOPSTACK resolve . --project {project.id} --output locks/{project.id}.lock.json\n"
        f"$SHOPSTACK build . --project {project.id} --lock locks/{project.id}.lock.json\n"
        f"$SHOPSTACK plan . --project {project.id} --lock locks/{project.id}.lock.json\n"
        f"$SHOPSTACK apply . --project {project.id} --lock locks/{project.id}.lock.json\n"
        f"$SHOPSTACK verify . --project {project.id}\n"
        f"$SHOPSTACK inspect . --project {project.id}\n"
        "```\n"
        "\n"
        "Backup and recovery commands:\n"
        "\n"
        "```sh\n"
        f"$SHOPSTACK backup create . --project {project.id} --lock locks/{project.id}.lock.json\n"
        f"$SHOPSTACK backup snapshots . --project {project.id}\n"
        f"$SHOPSTACK backup verify . --project {project.id}\n"
        f"$SHOPSTACK restore . --project {project.id} --snapshot <snapshot-id> --target <folder>\n"
        "```\n"
        "\n"
        "Use the interactive menu for destination selection, snapshot selection and live\n"
        "recovery. Keep the recovery kit described in Shopstack `BACKUP.md` outside this\n"
        "repository and outside the production host.\n"
        "\n"
        "## Documentation\n"
        "\n"
        "Shopstack operational runbooks, configuration reference, backup and restore\n"
        "procedures and TLS guidance are maintained in the Shopstack framework\n"
        "documentation (`README.md`, `OPERATIONS.md`, `CONFIGURATION.md`, `BACKUP.md`,\n"
        "`TLS.md`, `INFRASTRUCTURE.md`).\n"
    )


def _ensure_readme(
    root: Path,
    org: OrganisationConfig,
    project: ProjectConfig,
) -> tuple[Path, bool]:
    path = root / "README.md"
    if path.exists():
        return path, False
    path.write_text(_readme_text(org, project), encoding="utf-8")
    return path, True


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

    gitignore_path: Path | None = None
    gitignore_changed = False
    gitignore_original: str | None = None
    readme_path: Path | None = None
    readme_created = False

    def rollback_files() -> None:
        if gitignore_changed and gitignore_path is not None:
            if gitignore_original is None:
                gitignore_path.unlink(missing_ok=True)
            else:
                gitignore_path.write_text(gitignore_original, encoding="utf-8")
        if readme_created and readme_path is not None:
            readme_path.unlink(missing_ok=True)
        shutil.rmtree(project_dir, ignore_errors=True)
        if created_org:
            org_path.unlink(missing_ok=True)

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
        gitignore_path, gitignore_changed, gitignore_original = _ensure_gitignore(root)
        readme_path, readme_created = _ensure_readme(root, org_config, project_config)
        load_configuration(root, project_id=project_id)
    except ConfigurationError:
        rollback_files()
        raise
    except OSError as exc:
        rollback_files()
        reason = exc.strerror or exc.__class__.__name__
        raise ConfigurationError(
            Diagnostic(
                source=root,
                message=f"cannot write project configuration: {reason}",
            )
        ) from exc
    return org_path, project_path

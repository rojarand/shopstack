"""Interactive menu layered over the existing Shopstack CLI commands."""

from __future__ import annotations

import getpass
import json
import os
import re
from collections.abc import Callable, Sequence
from pathlib import Path

from shopstack.backup import (
    BackupError,
    decode_rclone_config,
    decode_sftp_private_key,
    destination_repository_url,
    project_backup_engine,
    rclone_config_remotes,
)
from shopstack.cleanup import CleanupIdentity, known_cleanup_identities
from shopstack.config import (
    BackupDestinationEdit,
    ConfigurationError,
    ResolvedConfiguration,
    configure_backup_destinations,
    disable_backup,
    enable_tls,
    generate_secret_value,
    load_configuration,
    secret_purpose,
)
from shopstack.config.models import (
    EMAIL_PATTERN,
    IDENTIFIER_PATTERN,
    BackupDestinationSettings,
)
from shopstack.inspection import inspect_deployment, render_access_lines


class MenuApp:
    """Interactive menu that delegates every action to the existing CLI."""

    def __init__(
        self,
        runner: Callable[[Sequence[str]], int],
        *,
        root: Path,
        input_func: Callable[[str], str] = input,
        output: Callable[[str], None] = print,
        secret_input: Callable[[str], str] = getpass.getpass,
    ) -> None:
        self._runner = runner
        self.root = Path(root)
        self._workspace_root = self.root.resolve()
        self._host_workspace_root = os.environ.get("SHOPSTACK_HOST_WORKSPACE_ROOT")
        self._active_config: ResolvedConfiguration | None = None
        self._host_sync_pending = False
        self._backup_timer_pending = os.environ.get("SHOPSTACK_HOST_BACKUP_TIMER_PENDING") == "1"
        self._tls_timer_pending = os.environ.get("SHOPSTACK_HOST_TLS_TIMER_PENDING") == "1"
        self._host_sync_kind = "ingress"
        self._exit_requested = False
        self._return_code = 0
        self._resume_after_sync = False
        self._input = input_func
        self._output = output
        self._secret_input = secret_input

    @staticmethod
    def _looks_like_framework_repo(path: Path) -> bool:
        return (
            (path / "src" / "shopstack").is_dir()
            and (path / "pyproject.toml").is_file()
            and (path / "compose.yaml").is_file()
        )

    def _warn_if_framework_repo(self) -> None:
        if self._looks_like_framework_repo(self.root):
            self._output(
                "Warning: the current directory looks like the Shopstack framework repository."
            )
            self._output(
                "For setting up a new shop, create a separate deployment directory on the "
                "host, cd into it, then run the Shopstack launcher from there "
                "(for example /path/to/shopstack/bin/shopstack menu)."
            )

    def run(self) -> int:
        """Run the main menu, resuming guided setup after a host sync if needed."""
        self._warn_if_framework_repo()
        try:
            wizard_state = self._take_wizard_state()
            if wizard_state is not None:
                self._continue_guided_setup(wizard_state)
                if self._host_sync_pending:
                    self._finish_host_sync_prompt()
                    self._host_sync_pending = False
                if self._exit_requested:
                    return self._return_code
            return self._run_loop()
        except (EOFError, KeyboardInterrupt):
            self._output("")
            self._output("Cancelled.")
            return 0

    def _run_loop(self) -> int:
        while True:
            choice = self._choose(
                "Shopstack menu",
                [
                    (
                        "Set up a new shop",
                        "initialise configuration, secrets, validate, resolve, build and deploy",
                        self._setup_new_shop,
                    ),
                    (
                        "Deploy or update a shop",
                        "validate, resolve, build, plan, apply and verify an existing project",
                        self._deploy_shop,
                    ),
                    (
                        "Inspect or check a shop",
                        "show access URLs, health, PrestaShop fields and TLS status",
                        self._inspect_menu,
                    ),
                    (
                        "Manage TLS certificates",
                        "issue, renew, show status or renew all TLS-enabled projects",
                        self._tls_menu,
                    ),
                    (
                        "Back up or restore a shop",
                        "create backup, list snapshots, verify, restore or run due schedules",
                        self._backup_menu,
                    ),
                    (
                        "Work on customisations",
                        "create workspace, detect changes, capture changes or reconcile patches",
                        self._customisation_menu,
                    ),
                    (
                        "Change deployment repository root",
                        "show or switch the directory containing organisation.toml and projects/",
                        self._change_root,
                    ),
                    (
                        "Show host prerequisites and version",
                        "show Shopstack version, nginx version summary and project count",
                        self._show_host,
                    ),
                    (
                        "Clean up a shop deployment",
                        "remove containers, volumes, network, image, nginx route, state and config",
                        self._cleanup_deployment,
                    ),
                    ("Exit", "leave the interactive menu", lambda: self._exit()),
                ],
                notice=self._host_pending_notice(),
            )
            if self._host_sync_pending:
                self._finish_host_sync_prompt()
                self._host_sync_pending = False
            if choice is None or self._exit_requested:
                return self._return_code

    def _exit(self) -> None:
        return None

    def _ask(self, label: str, *, default: str | None = None, required: bool = True) -> str:
        suffix = f" [{default}]" if default is not None else ""
        while True:
            answer = self._input(f"{label}{suffix}: ").strip()
            if not answer and default is not None:
                answer = default
            if answer or not required:
                return answer
            self._output("A value is required.")

    def _confirm(self, label: str, *, default: bool = False) -> bool:
        suffix = "[Y/n]" if default else "[y/N]"
        while True:
            answer = self._input(f"{label} {suffix}: ").strip().lower()
            if not answer:
                return default
            if answer in {"y", "yes"}:
                return True
            if answer in {"n", "no"}:
                return False
            self._output("Please answer yes or no.")

    def _resolve_workspace_path(self, raw: str) -> Path | None:
        path = Path(raw).expanduser()
        host_root = self._host_workspace_root
        if path.is_absolute():
            if host_root:
                host_root_path = Path(host_root).resolve()
                try:
                    relative = path.resolve().relative_to(host_root_path)
                    return self._workspace_root / relative
                except ValueError:
                    pass
            try:
                resolved = path.resolve()
                resolved.relative_to(self._workspace_root)
                return resolved
            except ValueError:
                pass
        else:
            return (self._workspace_root / path).resolve()
        location = (
            f"The host directory mounted for this session is {host_root}."
            if host_root
            else f"This session only exposes {self._workspace_root}."
        )
        self._output(f"Path is outside the directory you launched Shopstack from: {raw}")
        self._output(location)
        self._output(
            "Create or cd into the deployment directory on the host, then run the "
            "Shopstack launcher from there."
        )
        return None

    def _ask_identifier(self, label: str, *, default: str | None = None) -> str:
        while True:
            value = self._ask(label, default=default)
            if re.fullmatch(IDENTIFIER_PATTERN, value):
                return value
            self._output(
                "Use lowercase letters, digits and single hyphens only; no dots or spaces."
            )

    def _workspace_has_enabled_backup(self) -> bool:
        try:
            projects = load_configuration(self.root, load_secrets=False)
        except ConfigurationError:
            return True
        return any(
            item.config.settings.backup.enabled and item.config.settings.backup.destinations
            for item in projects
        )

    def _mark_backup_config_changed(
        self,
        previous: ResolvedConfiguration,
        updated: ResolvedConfiguration,
    ) -> None:
        was_enabled = previous.settings.backup.enabled
        is_enabled = updated.settings.backup.enabled
        if is_enabled and not was_enabled:
            self._backup_timer_pending = True
        elif was_enabled and not is_enabled and not self._workspace_has_enabled_backup():
            self._backup_timer_pending = False

    def _host_pending_notice(self) -> str | None:
        if self._host_sync_pending or self._backup_timer_pending or self._tls_timer_pending:
            return (
                "Pending host changes: to take effect, you will be asked for your sudo "
                "password when you exit the menu."
            )
        return None

    def _choose(
        self,
        title: str,
        options: list[tuple[str, str, Callable[[], object]]],
        *,
        notice: str | None = None,
    ) -> object | None:
        self._output("")
        self._output(title)
        for index, (label, description, _handler) in enumerate(options, start=1):
            self._output(f"  {index}. {label} ({description})")
        if notice is not None:
            self._output("")
            self._output(notice)
        while True:
            raw = self._ask("Choose an option")
            try:
                selected = int(raw)
            except ValueError:
                self._output("Enter a number from the list.")
                continue
            if 1 <= selected <= len(options):
                _label, _description, handler = options[selected - 1]
                return handler()
            self._output("Enter a number from the list.")

    def _run(self, argv: Sequence[str]) -> bool:
        self._output("")
        self._output(f"$ shopstack {' '.join(argv)}")
        code = self._runner(argv)
        if code != 0:
            self._output(f"Command failed with exit code {code}.")
            return False
        if argv and argv[0] == "destroy":
            self._host_sync_kind = "cleanup"
            self._host_sync_pending = True
        elif argv and (
            argv[0] == "apply"
            or (argv[0] == "tls" and len(argv) > 1 and argv[1] in {"issue", "renew"})
        ):
            self._host_sync_kind = "ingress"
            self._host_sync_pending = True
        return True

    def _step(self, index: int, total: int, title: str, detail: str) -> None:
        self._output("")
        self._output(f"Step {index}/{total}: {title}")
        self._output(f"  {detail}")

    def _finish_host_sync_prompt(self) -> None:
        self._output("")
        if self._host_sync_kind == "cleanup":
            self._output("Project deployment resources and configuration have been removed.")
            self._output(
                "Host nginx route removal is staged but is not active yet. The host "
                "launcher removes the managed nginx config, reloads nginx and stops "
                "backup/TLS timers that are no longer needed only after this menu exits."
            )
            if self._confirm(
                "Exit the menu now so host nginx can remove the route and reload?",
                default=True,
            ):
                self._output("Exiting menu so the host launcher can apply the ingress removal.")
                self._exit_requested = True
            else:
                self._output(
                    "Reminder: the old host nginx route remains until you exit the menu "
                    "(option 10)."
                )
            return
        self._output("Host nginx configuration has been staged but is not active yet.")
        config = self._active_config
        if config is not None:
            scheme = "https" if config.settings.tls.enabled else "http"
            for domain in config.domains:
                self._output(f"Shop address after nginx reload: {scheme}://{domain}/")
            self._output(
                f"Check that DNS for {', '.join(config.domains)} points at this host's "
                "public IP address."
            )
        self._output("Check that the router/firewall allows TCP 80 and TCP 443 to this host.")
        self._output(
            "The first application start runs the PrestaShop installer; if the page is "
            "not ready immediately, wait a minute and retry."
        )
        self._output(
            "The host launcher synchronizes /etc/nginx/conf.d and reloads nginx only "
            "after this menu exits."
        )
        if self._confirm(
            "Exit the menu now so host nginx can be synchronized and reloaded?",
            default=True,
        ):
            self._output("Exiting menu so the host launcher can apply the ingress changes.")
            self._exit_requested = True
            self._return_code = 42 if self._resume_after_sync else 0
        self._output(
            "Reminder: host nginx will not be reloaded until you exit the menu (option 10)."
        )

    def _load_projects(
        self,
        *,
        load_secrets: bool = True,
    ) -> tuple[ResolvedConfiguration, ...]:
        try:
            loaded = load_configuration(self.root, load_secrets=load_secrets)
        except ConfigurationError as exc:
            self._output(f"error: {exc}")
            return ()
        return tuple(item.config for item in loaded)

    def _select_project(self, *, load_secrets: bool = True) -> ResolvedConfiguration | None:
        projects = self._load_projects(load_secrets=load_secrets)
        if not projects:
            self._output(f"No projects found under {self.root}.")
            return None
        if len(projects) == 1:
            config = projects[0]
            self._active_config = config
            self._output(f"Using project {config.organisation_id}/{config.project_id}.")
            return config
        self._output("Projects:")
        for index, config in enumerate(projects, start=1):
            self._output(
                f"  {index}. {config.organisation_id}/{config.project_id} "
                f"({config.project_name}; {', '.join(config.domains)})"
            )
        while True:
            raw = self._ask("Select project number or id")
            for index, config in enumerate(projects, start=1):
                if raw == str(index) or raw == config.project_id:
                    self._active_config = config
                    return config
            self._output("Select a listed project number or id.")

    def _lock_path(self, config: ResolvedConfiguration, *, must_exist: bool = False) -> Path:
        default = self.root / "locks" / f"{config.project_id}.lock.json"
        if must_exist and default.is_file():
            return default
        if must_exist and not default.is_file():
            self._output(
                f"No lock found at {default}; resolve will be required before this action."
            )
        value = self._ask("Deployment lock path", default=str(default))
        return Path(value).expanduser()

    def _project_config(self, project_id: str) -> ResolvedConfiguration | None:
        try:
            loaded = load_configuration(self.root, project_id=project_id)
        except ConfigurationError as exc:
            self._output(f"error: {exc}")
            return None
        return loaded[0].config

    @staticmethod
    def _is_generatable_secret(name: str) -> bool:
        return name in {
            "DATABASE_PASSWORD",
            "ADMIN_PASSWORD",
            "RESTIC_PASSWORD",
            "BACKUP_ENCRYPTION_KEY",
        }

    def _doc_path(self, filename: str) -> str:
        framework = os.environ.get("SHOPSTACK_HOST_FRAMEWORK_ROOT")
        if framework:
            return str(Path(framework) / filename)
        return filename

    def _print_secret_guidance(self, name: str) -> None:
        if name == "BACKUP_SFTP_PRIVATE_KEY":
            self._output(
                "  Provide the private key for ~/.ssh/shopstack_backup_ed25519 as a "
                "single-line base64 value, not a path and not the public .pub key."
            )
            self._output(
                "  Generate the value on the host with: base64 -w0 ~/.ssh/shopstack_backup_ed25519"
            )
            self._output(
                f"  Instructions: see {self._doc_path('BACKUP.md')} section "
                "'Backup secrets -> SFTP SSH key'."
            )
        elif name == "GOOGLE_DRIVE_CREDENTIALS":
            self._output("  Provide the rclone config file content as a single-line base64 value.")
            self._output("  Generate it on the host with: base64 -w0 ~/.config/rclone/rclone.conf")
            self._output(
                "  The config must contain the rclone remote name selected for Google Drive."
            )
            self._output(
                f"  Instructions: see {self._doc_path('BACKUP.md')} section "
                "'Google Drive rclone remote'."
            )
        elif name in {"RESTIC_PASSWORD", "BACKUP_ENCRYPTION_KEY"}:
            self._output(
                f"  Instructions: see {self._doc_path('BACKUP.md')} section 'Backup secrets'."
            )

    def _prompt_secret_value(
        self,
        name: str,
        purpose: str,
        *,
        current: str = "",
        required_rclone_remote: str | None = None,
    ) -> str:
        if current:
            return current
        self._output(f"{name}: {purpose}")
        self._print_secret_guidance(name)
        if self._is_generatable_secret(name) and self._confirm(
            f"Generate a safe random value for {name}?",
            default=True,
        ):
            length = 24 if name == "ADMIN_PASSWORD" else 32
            value = generate_secret_value(length)
            self._output(
                f"Generated {name} ({len(value)} characters); it is stored only in secrets.env."
            )
            return value
        if name == "ADMIN_PASSWORD":
            self._output("  Use 8 to 72 characters; this becomes the PrestaShop admin password.")
        while True:
            value = self._secret_input(f"{name}: ")
            if not value:
                self._output("A value is required.")
                continue
            if name == "ADMIN_PASSWORD" and not (8 <= len(value) <= 72):
                self._output("ADMIN_PASSWORD must be between 8 and 72 characters for PrestaShop.")
                continue
            if name == "BACKUP_SFTP_PRIVATE_KEY":
                try:
                    decode_sftp_private_key(value)
                except BackupError as exc:
                    self._output(f"error: {exc}")
                    continue
            if name == "GOOGLE_DRIVE_CREDENTIALS":
                try:
                    decode_rclone_config(value)
                except BackupError as exc:
                    self._output(f"error: {exc}")
                    continue
                if required_rclone_remote is not None:
                    remotes = rclone_config_remotes(value)
                    if required_rclone_remote not in remotes:
                        available = ", ".join(remotes) if remotes else "none"
                        self._output(
                            f"error: GOOGLE_DRIVE_CREDENTIALS does not contain rclone "
                            f"remote '{required_rclone_remote}' "
                            f"(configured remotes: {available})."
                        )
                        self._output(
                            f"Enter a base64 rclone config containing a "
                            f"[{required_rclone_remote}] section."
                        )
                        continue
            return value

    def _ensure_secrets(self, config: ResolvedConfiguration) -> bool:
        project_dir = self.root / "projects" / config.project_id
        secrets_path = project_dir / "secrets.env"
        if secrets_path.exists():
            return True
        if not config.secrets:
            return True
        if not self._confirm("Create secrets.env now and enter secret values?", default=True):
            self._output(
                f"Create {secrets_path} later from secrets.env.example, then use "
                "Deploy or update a shop."
            )
            return False
        self._output(
            f"Secret values are written only to {secrets_path} with mode 0600 and are "
            "never committed to Git."
        )
        lines: list[str] = []
        for secret in config.secrets:
            value = self._prompt_secret_value(secret.name, secret.purpose)
            lines.append(f"{secret.name}={value}\n")
        secrets_path.write_text("".join(lines), encoding="utf-8")
        os.chmod(secrets_path, 0o600)
        self._output(f"Created {secrets_path} with mode 0600.")
        return True

    def _setup_new_shop(self) -> int:
        if self._looks_like_framework_repo(self.root):
            self._output("Cannot set up a new shop inside the Shopstack framework repository.")
            self._output(
                "Create a separate deployment directory on the host, cd into it, then run "
                "the Shopstack launcher from there (for example "
                "/path/to/shopstack/bin/shopstack menu)."
            )
            return 0
        self._step(
            1,
            7,
            "Choose the deployment repository and create configuration",
            "Shopstack writes organisation.toml, projects/<id>/project.toml and a "
            "secrets template in this directory.",
        )
        if self._host_workspace_root:
            self._output(
                f"Current host workspace directory: {self._host_workspace_root} "
                "(use '.' or a relative path inside it)."
            )
        root_raw = self._ask("Deployment repository root", default=str(self.root))
        root = self._resolve_workspace_path(root_raw)
        if root is None:
            return 0
        if self._looks_like_framework_repo(root):
            self._output("Cannot set up a new shop inside the Shopstack framework repository.")
            return 0
        self.root = root
        organisation_exists = (root / "organisation.toml").exists()
        project_id = self._ask_identifier("Project id")
        project_name = self._ask("Shop name")
        domains_text = self._ask("Shop domains (comma-separated)")
        domains = [item.strip() for item in domains_text.split(",") if item.strip()]

        argv = [
            "init",
            str(root),
            "--project",
            project_id,
            "--name",
            project_name,
        ]
        for domain in domains:
            argv.extend(["--domain", domain])
        if not organisation_exists:
            argv.extend(
                [
                    "--organisation",
                    self._ask_identifier("Organisation id"),
                    "--organisation-name",
                    self._ask("Organisation name"),
                ]
            )
        if not self._run(argv):
            return 0

        config = self._project_config(project_id)
        if config is None:
            return 0
        self._active_config = config
        self._step(
            2,
            7,
            "Provide project secrets",
            "Secrets are entered without echoing and stored only in the local secrets file.",
        )
        if not self._ensure_secrets(config):
            return 0
        self._step(
            3,
            7,
            "Validate configuration and secrets",
            "Checks schema, identifiers, domains, duplicate domains and secret file permissions.",
        )
        if not self._run(
            [
                "validate",
                str(root),
                "--project",
                project_id,
                "--require-secrets",
            ]
        ):
            return 0

        self._step(
            4,
            7,
            "Resolve the deployment lock",
            "Selects compatible PrestaShop, PHP and database versions and records the "
            "installed host nginx version.",
        )
        lock_path = root / "locks" / f"{project_id}.lock.json"
        if not self._run(
            [
                "resolve",
                str(root),
                "--project",
                project_id,
                "--output",
                str(lock_path),
            ]
        ):
            return 0
        self._step(
            5,
            7,
            "Build the immutable application artifact",
            "Downloads and checksum-verifies PrestaShop, then builds the application "
            "image. This can take a few minutes.",
        )
        if not self._run(
            [
                "build",
                str(root),
                "--project",
                project_id,
                "--lock",
                str(lock_path),
            ]
        ):
            return 0
        if self._confirm("Deploy the new shop now?", default=True):
            self._step(
                6,
                7,
                "Plan and apply the deployment",
                "Shows the required Docker Compose changes, applies them after confirmation, "
                "and starts the database and application containers.",
            )
            if not self._run(
                [
                    "plan",
                    str(root),
                    "--project",
                    project_id,
                    "--lock",
                    str(lock_path),
                ]
            ):
                return 0
            if self._confirm("Apply this plan?", default=True) and self._run(
                [
                    "apply",
                    str(root),
                    "--project",
                    project_id,
                    "--lock",
                    str(lock_path),
                ]
            ):
                self._step(
                    7,
                    7,
                    "Verify the deployment",
                    "Checks containers, configuration digests, named volumes and networks. "
                    "The first application start runs the PrestaShop installer.",
                )
                if self._run(["verify", str(root), "--project", project_id]):
                    self._save_wizard_state("after_apply", config)
                    self._resume_after_sync = True
        return 0

    def _wizard_state_path(self) -> Path:
        return self.root / ".shopstack-state" / "wizard.json"

    def _save_wizard_state(self, stage: str, config: ResolvedConfiguration) -> None:
        path = self._wizard_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "stage": stage,
                    "organisation_id": config.organisation_id,
                    "project_id": config.project_id,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )

    def _take_wizard_state(self) -> dict[str, str] | None:
        path = self._wizard_state_path()
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self._output(f"warning: ignoring invalid guided setup state: {exc}")
            path.unlink(missing_ok=True)
            return None
        path.unlink(missing_ok=True)
        if not isinstance(raw, dict):
            return None
        return {str(key): str(value) for key, value in raw.items()}

    def _ensure_named_secrets(
        self,
        config: ResolvedConfiguration,
        names: list[str],
        *,
        force: set[str] | None = None,
        google_drive_remote: str | None = None,
    ) -> bool:
        project_dir = self.root / "projects" / config.project_id
        secrets_path = project_dir / "secrets.env"
        lines = (
            secrets_path.read_text(encoding="utf-8").splitlines() if secrets_path.exists() else []
        )
        existing: dict[str, int] = {}
        for index, line in enumerate(lines):
            if "=" in line and not line.lstrip().startswith("#"):
                existing[line.split("=", 1)[0].strip()] = index
        purposes = {secret.name: secret.purpose for secret in config.secrets}
        forced = set(force or ())
        for name in names:
            current = ""
            if name in existing:
                current = lines[existing[name]].split("=", 1)[1].strip()
            if current and name not in forced:
                if name == "GOOGLE_DRIVE_CREDENTIALS" and google_drive_remote is not None:
                    try:
                        remotes = rclone_config_remotes(current)
                    except BackupError:
                        remotes = []
                    if google_drive_remote not in remotes:
                        available = ", ".join(remotes) if remotes else "none"
                        self._output(
                            f"GOOGLE_DRIVE_CREDENTIALS does not contain rclone remote "
                            f"'{google_drive_remote}' (configured remotes: {available})."
                        )
                        self._output(
                            "Enter updated GOOGLE_DRIVE_CREDENTIALS for the configured remote."
                        )
                        current = ""
                if current:
                    continue
            value = self._prompt_secret_value(
                name,
                purposes.get(name, secret_purpose(name)),
                required_rclone_remote=google_drive_remote
                if name == "GOOGLE_DRIVE_CREDENTIALS"
                else None,
            )
            new_line = f"{name}={value}"
            if name in existing:
                lines[existing[name]] = new_line
            else:
                lines.append(new_line)
        secrets_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.chmod(secrets_path, 0o600)
        return True

    def _guided_enable_tls(self, config: ResolvedConfiguration) -> bool | None:
        """Run the guided HTTPS step.

        Returns True when changes were staged and the menu must exit for host nginx
        synchronization, False when the step was intentionally skipped, and None when
        setup failed. A failure must not fall through to backup configuration with TLS
        enabled but unapplied.
        """
        self._step(
            1,
            3,
            "Enable HTTPS",
            "The shop is currently reachable over HTTP. Let's Encrypt can issue a "
            "certificate using an HTTP-01 challenge served by host nginx.",
        )
        project_path = self.root / "projects" / config.project_id / "project.toml"
        original_text = project_path.read_text(encoding="utf-8")
        config_changed = False
        state_dir = self.root / ".shopstack-state"
        cert_path = state_dir / config.organisation_id / config.project_id / "tls" / "cert.pem"
        key_path = cert_path.with_name("private_key.pem")
        if config.settings.tls.enabled:
            self._output("HTTPS is already enabled in project configuration.")
            if cert_path.is_file() and key_path.is_file():
                return False
            self._output("No issued certificate is present yet; continuing HTTPS setup.")
        else:
            if not self._confirm("Enable HTTPS now using Let's Encrypt?", default=True):
                self._output("Skipped HTTPS for now; the shop remains HTTP-only.")
                return False
            default_email = f"admin@{config.domains[0]}"
            while True:
                email = self._ask("TLS contact email", default=default_email)
                if re.fullmatch(EMAIL_PATTERN, email) is not None:
                    break
                self._output("Enter a valid email address, for example admin@example.com.")
            try:
                enable_tls(self.root, config.project_id, email=email)
            except ConfigurationError as exc:
                self._output(f"error: {exc}")
                return None
            config_changed = True
            updated = self._project_config(config.project_id)
            if updated is None:
                project_path.write_text(original_text, encoding="utf-8")
                return None
            config = updated
            self._active_config = config
            self._output(f"Updated {self.root / 'projects' / config.project_id / 'project.toml'}.")

        def fail() -> None:
            if config_changed:
                project_path.write_text(original_text, encoding="utf-8")
                restored = self._project_config(config.project_id)
                if restored is not None:
                    self._active_config = restored

        validate_argv = ["validate", str(self.root), "--project", config.project_id]
        secrets_path = self.root / "projects" / config.project_id / "secrets.env"
        if secrets_path.exists():
            validate_argv.append("--require-secrets")
        if not self._run(validate_argv):
            fail()
            return None
        if (not cert_path.is_file() or not key_path.is_file()) and not self._run(
            ["tls", "issue", str(self.root), "--project", config.project_id]
        ):
            fail()
            return None
        lock_path = self.root / "locks" / f"{config.project_id}.lock.json"
        if not lock_path.is_file():
            self._output(f"Lock file is missing: {lock_path}")
            fail()
            return None
        if not self._run(
            [
                "apply",
                str(self.root),
                "--project",
                config.project_id,
                "--lock",
                str(lock_path),
            ]
        ):
            fail()
            return None
        self._output(
            "HTTPS configuration staged. Exit the menu to synchronize nginx; "
            "guided setup continues automatically."
        )
        self._save_wizard_state("after_tls", config)
        self._tls_timer_pending = True
        self._resume_after_sync = True
        return True

    @staticmethod
    def _destination_edit(destination: BackupDestinationSettings) -> BackupDestinationEdit:
        return BackupDestinationEdit(
            name=destination.name,
            destination_type=destination.type,
            path=destination.path or "",
            required_secrets=tuple(destination.required_secrets),
            remote=destination.remote,
            user=destination.user,
            host=destination.host,
        )

    def _manage_backup_destinations(
        self,
        config: ResolvedConfiguration,
    ) -> ResolvedConfiguration | None:
        current = config
        while True:
            destinations = current.settings.backup.destinations
            self._output("")
            self._output("Current backup storage:")
            if destinations:
                for index, destination in enumerate(destinations, start=1):
                    self._output(
                        f"  {index}. {destination.name} ({destination.type}) -> "
                        f"{destination_repository_url(destination)}"
                    )
            else:
                self._output("  none configured (backups disabled)")
            self._output("What do you want to do?")
            self._output("  1. Add or update an SFTP destination")
            self._output("  2. Add or update a Google Drive destination")
            self._output("  3. Remove a destination")
            self._output("  4. Done")
            while True:
                action = self._ask(
                    "Choose 1, 2, 3 or 4",
                    default="4" if destinations else "1",
                )
                if action in {"1", "sftp"}:
                    updated = self._add_or_update_backup_destination(current, "sftp")
                    break
                if action in {"2", "google-drive", "google"}:
                    updated = self._add_or_update_backup_destination(current, "google-drive")
                    break
                if action in {"3", "remove"}:
                    updated = self._remove_backup_destination(current)
                    break
                if action in {"4", "done"}:
                    return current
                self._output("Enter 1, 2, 3 or 4.")
            if updated is not None:
                self._mark_backup_config_changed(current, updated)
                current = updated

    def _add_or_update_backup_destination(
        self,
        config: ResolvedConfiguration,
        destination_type: str,
    ) -> ResolvedConfiguration | None:
        force_secrets: set[str] = set()
        current = config
        while True:
            existing = list(current.settings.backup.destinations)
            default_name = "remote-sftp" if destination_type == "sftp" else "google-drive"
            same_type = [d for d in existing if d.type == destination_type]
            reference = same_type[0] if same_type else None
            name_default: str | None = reference.name if reference is not None else default_name
            while True:
                if name_default is None:
                    name = self._ask_identifier("Destination name")
                else:
                    name = self._ask_identifier("Destination name", default=name_default)
                collision = next(
                    (d for d in existing if d.name == name and d.type != destination_type),
                    None,
                )
                if collision is None:
                    break
                self._output(
                    f"Destination name '{name}' already exists as {collision.type}. "
                    "Choose another name."
                )
                name_default = None
            same = next((d for d in existing if d.name == name), None)
            previous = same if same is not None else reference
            remote: str | None = None
            user: str | None = None
            host: str | None = None
            if destination_type == "sftp":
                user = self._ask(
                    "SFTP user",
                    default=previous.user if previous and previous.user else "backup",
                )
                host = self._ask(
                    "SFTP host",
                    default=previous.host if previous and previous.host else None,
                )
                path = self._ask(
                    "SFTP backup path",
                    default=(
                        previous.path
                        if previous and previous.path
                        else f"/srv/backups/{current.project_id}"
                    ),
                )
                required_secrets = ["RESTIC_PASSWORD", "BACKUP_SFTP_PRIVATE_KEY"]
            else:
                self._output(
                    "An rclone remote name is the saved name of a storage connection, "
                    "not a folder or URL."
                )
                self._output("For example, if 'rclone listremotes' prints 'gdrive:', enter: gdrive")
                self._output(
                    "If no Google Drive remote exists yet, create one with 'rclone config'."
                )
                remote = self._ask(
                    "rclone remote name (without colon)",
                    default=previous.remote if previous and previous.remote else "gdrive",
                )
                path = self._ask(
                    "Google Drive backup path",
                    default=(
                        previous.path
                        if previous and previous.path
                        else f"shopstack/{current.project_id}"
                    ),
                )
                required_secrets = ["RESTIC_PASSWORD", "GOOGLE_DRIVE_CREDENTIALS"]
            edit = BackupDestinationEdit(
                name=name,
                destination_type=destination_type,
                path=path,
                required_secrets=tuple(required_secrets),
                remote=remote,
                user=user,
                host=host,
            )
            edits = [self._destination_edit(d) for d in existing]
            if same is not None:
                edits = [edit if item.name == same.name else item for item in edits]
            else:
                edits.append(edit)
            schedule = current.settings.backup.schedule or "0 2 * * *"
            timezone = current.settings.backup.timezone or "UTC"
            try:
                configure_backup_destinations(
                    self.root,
                    current.project_id,
                    destinations=edits,
                    schedule=schedule,
                    timezone=timezone,
                )
            except ConfigurationError as exc:
                self._output(f"error: {exc}")
                return None
            self._ensure_named_secrets(
                current,
                required_secrets,
                force=force_secrets,
                google_drive_remote=remote if destination_type == "google-drive" else None,
            )
            force_secrets = set()
            updated = self._project_config(current.project_id)
            if updated is None:
                return None
            self._active_config = updated
            if not self._run(
                [
                    "validate",
                    str(self.root),
                    "--project",
                    updated.project_id,
                    "--require-secrets",
                ]
            ):
                self._output("Correct the backup destination settings and try again.")
                current = updated
                continue
            if self._run(
                [
                    "backup",
                    "init",
                    str(self.root),
                    "--project",
                    updated.project_id,
                    "--destination",
                    name,
                ]
            ):
                self._output(f"Backup repository initialized for destination '{name}'.")
                return updated
            self._output(
                "Backup repository initialization failed. Check the SFTP/rclone destination "
                "settings and credentials."
            )
            if not self._confirm(
                "Retry this destination configuration with corrected values?",
                default=True,
            ):
                self._output(
                    "Backup configuration saved, but repository initialization failed. "
                    "Check destination credentials and run `shopstack backup init` later."
                )
                self._mark_backup_config_changed(config, updated)
                return updated
            current = updated
            force_secrets = {
                secret_name
                for secret_name in required_secrets
                if secret_name in {"BACKUP_SFTP_PRIVATE_KEY", "GOOGLE_DRIVE_CREDENTIALS"}
            }

    def _remove_backup_destination(
        self,
        config: ResolvedConfiguration,
    ) -> ResolvedConfiguration | None:
        destinations = list(config.settings.backup.destinations)
        if not destinations:
            self._output("No backup destinations are configured.")
            return config
        self._output("Backup destinations:")
        for index, destination in enumerate(destinations, start=1):
            self._output(f"  {index}. {destination.name} ({destination.type})")
        while True:
            raw = self._ask("Select destination number or name to remove")
            selected = next(
                (
                    destination
                    for index, destination in enumerate(destinations, start=1)
                    if raw == str(index) or raw == destination.name
                ),
                None,
            )
            if selected is not None:
                break
            self._output("Select a listed destination number or name.")
        self._output(
            f"Removing destination '{selected.name}' ({selected.type}) does not delete "
            "remote backup data."
        )
        if not self._confirm(
            f"Remove backup destination '{selected.name}' ({selected.type})?",
            default=True,
        ):
            self._output("No destination removed.")
            return config
        remaining = [self._destination_edit(d) for d in destinations if d.name != selected.name]
        if remaining:
            configure_backup_destinations(
                self.root,
                config.project_id,
                destinations=remaining,
                schedule=config.settings.backup.schedule or "0 2 * * *",
                timezone=config.settings.backup.timezone or "UTC",
            )
        else:
            disable_backup(self.root, config.project_id)
        updated = self._project_config(config.project_id)
        if updated is None:
            return None
        self._active_config = updated
        if not self._run(
            [
                "validate",
                str(self.root),
                "--project",
                updated.project_id,
            ]
        ):
            self._output("Backup configuration could not be validated.")
            return None
        self._output(f"Removed backup destination '{selected.name}' ({selected.type}).")
        if not remaining:
            self._output("No destinations remain; periodic backups are disabled.")
        return updated

    def _guided_configure_backup(
        self,
        config: ResolvedConfiguration,
    ) -> ResolvedConfiguration | None:
        if config.settings.backup.destinations:
            return self._manage_backup_destinations(config)
        previous_choice: str | None = None
        previous: dict[str, dict[str, str]] = {}
        for existing_destination in config.settings.backup.destinations:
            entry = {
                "name": existing_destination.name,
                "path": existing_destination.path or "",
            }
            if existing_destination.type == "sftp":
                entry["user"] = existing_destination.user or "backup"
                entry["host"] = existing_destination.host or ""
            else:
                entry["remote"] = existing_destination.remote or "gdrive"
            previous[existing_destination.type] = entry
        existing_types = set(previous)
        if {"sftp", "google-drive"} <= existing_types:
            previous_choice = "3"
        elif "google-drive" in existing_types:
            previous_choice = "2"
        elif "sftp" in existing_types:
            previous_choice = "1"
        previous_schedule = config.settings.backup.schedule
        previous_timezone = config.settings.backup.timezone
        force_secrets: set[str] = set()
        while True:
            self._output("Choose where backups should be stored:")
            self._output("  1. sftp only (remote Linux host over SSH)")
            self._output("  2. google-drive only (Google Drive through rclone)")
            self._output("  3. both sftp and google-drive")
            default_choice = previous_choice or "1"
            while True:
                choice = self._ask("Backup storage", default=default_choice)
                if choice in {"1", "sftp"}:
                    destination_types = ["sftp"]
                    break
                if choice in {"2", "google-drive", "google"}:
                    destination_types = ["google-drive"]
                    break
                if choice in {"3", "both"}:
                    destination_types = ["sftp", "google-drive"]
                    break
                self._output("Enter 1, 2 or 3.")
            previous_choice = (
                "3"
                if len(destination_types) == 2
                else ("2" if destination_types[0] == "google-drive" else "1")
            )
            edits: list[BackupDestinationEdit] = []
            required_secrets_all: list[str] = []
            google_drive_remote: str | None = None
            for destination_type in destination_types:
                prev = previous.get(destination_type, {})
                default_name = "remote-sftp" if destination_type == "sftp" else "google-drive"
                name = self._ask_identifier(
                    "Destination name",
                    default=prev.get("name", default_name),
                )
                remote: str | None = None
                user: str | None = None
                host: str | None = None
                if destination_type == "sftp":
                    user = self._ask("SFTP user", default=prev.get("user", "backup"))
                    host = self._ask("SFTP host", default=prev.get("host"))
                    path = self._ask(
                        "SFTP backup path",
                        default=prev.get("path", f"/srv/backups/{config.project_id}"),
                    )
                    required_secrets = ["RESTIC_PASSWORD", "BACKUP_SFTP_PRIVATE_KEY"]
                    previous[destination_type] = {
                        "name": name,
                        "user": user,
                        "host": host,
                        "path": path,
                    }
                else:
                    self._output(
                        "An rclone remote name is the saved name of a storage connection, "
                        "not a folder or URL."
                    )
                    self._output(
                        "For example, if 'rclone listremotes' prints 'gdrive:', enter: gdrive"
                    )
                    self._output(
                        "If no Google Drive remote exists yet, create one with 'rclone config'."
                    )
                    remote = self._ask(
                        "rclone remote name (without colon)",
                        default=prev.get("remote", "gdrive"),
                    )
                    path = self._ask(
                        "Google Drive backup path",
                        default=prev.get("path", f"shopstack/{config.project_id}"),
                    )
                    required_secrets = ["RESTIC_PASSWORD", "GOOGLE_DRIVE_CREDENTIALS"]
                    google_drive_remote = remote
                    previous[destination_type] = {
                        "name": name,
                        "remote": remote,
                        "path": path,
                    }
                edits.append(
                    BackupDestinationEdit(
                        name=name,
                        destination_type=destination_type,
                        path=path,
                        required_secrets=tuple(required_secrets),
                        remote=remote,
                        user=user,
                        host=host,
                    )
                )
                for secret_name in required_secrets:
                    if secret_name not in required_secrets_all:
                        required_secrets_all.append(secret_name)
            schedule = self._ask(
                "Backup cron schedule",
                default=previous_schedule or "0 2 * * *",
            )
            timezone = self._ask(
                "Backup timezone",
                default=previous_timezone or "UTC",
            )
            previous_schedule = schedule
            previous_timezone = timezone
            try:
                configure_backup_destinations(
                    self.root,
                    config.project_id,
                    destinations=edits,
                    schedule=schedule,
                    timezone=timezone,
                )
            except ConfigurationError as exc:
                self._output(f"error: {exc}")
                return None
            self._ensure_named_secrets(
                config,
                required_secrets_all,
                force=force_secrets,
                google_drive_remote=google_drive_remote,
            )
            force_secrets = set()
            updated = self._project_config(config.project_id)
            if updated is None:
                return None
            self._active_config = updated
            if not self._run(
                [
                    "validate",
                    str(self.root),
                    "--project",
                    updated.project_id,
                    "--require-secrets",
                ]
            ):
                self._output("Correct the backup settings and try again.")
                continue
            failed: list[str] = []
            for destination in edits:
                if self._run(
                    [
                        "backup",
                        "init",
                        str(self.root),
                        "--project",
                        updated.project_id,
                        "--destination",
                        destination.name,
                    ]
                ):
                    self._output(
                        f"Backup repository initialized for destination '{destination.name}'."
                    )
                else:
                    failed.append(destination.name)
            if not failed:
                self._mark_backup_config_changed(config, updated)
                return updated
            self._output(
                "Backup repository initialization failed. Check the SFTP/rclone destination "
                "settings and credentials."
            )
            if len(failed) > 1:
                self._output(f"  Failed destinations: {', '.join(failed)}")
            if not self._confirm(
                "Retry backup configuration with corrected values?",
                default=True,
            ):
                self._output(
                    "Backup configuration saved, but repository initialization failed. "
                    "Check destination credentials and run `shopstack backup init` later."
                )
                return updated
            force_secrets = {
                secret_name
                for secret_name in required_secrets_all
                if secret_name in {"BACKUP_SFTP_PRIVATE_KEY", "GOOGLE_DRIVE_CREDENTIALS"}
            }

    def _guided_backup_and_finish(self, config: ResolvedConfiguration) -> None:
        self._step(
            2,
            3,
            "Configure backups",
            "Backups capture configuration, lock, state, a database dump and persistent "
            "application data, and can run on a schedule.",
        )
        if config.settings.backup.enabled:
            destinations = ", ".join(
                destination.name for destination in config.settings.backup.destinations
            )
            self._output(f"Backups are already enabled ({destinations or 'no destinations'}).")
        elif self._confirm("Configure periodic backups now?", default=True):
            updated = self._guided_configure_backup(config)
            if updated is None:
                self._output("Backup configuration was not completed.")
            else:
                config = updated
        else:
            self._output("Skipped backups. Configure them later in project.toml.")

        refreshed = self._project_config(config.project_id) or config
        self._active_config = refreshed
        self._step(
            3,
            3,
            "Final checks and summary",
            "Review the shop address, admin access and next host maintenance steps.",
        )
        self._print_guided_summary(refreshed)
        if self._confirm("Guided setup finished. Exit the menu now?", default=True):
            self._exit_requested = True
            self._return_code = 0

    def _host_path(self, relative: Path) -> str:
        if self._host_workspace_root:
            return str(Path(self._host_workspace_root) / relative)
        return str(self.root / relative)

    def _display_workspace_path(self, path: Path) -> str:
        try:
            relative = path.resolve().relative_to(self._workspace_root)
        except ValueError:
            return str(path)
        return self._host_path(relative)

    def _print_guided_summary(self, config: ResolvedConfiguration) -> None:
        inspection = inspect_deployment(
            config,
            root=self.root,
            state_dir=self.root / ".shopstack-state",
        )
        self._output("")
        self._output(f"Guided setup complete for {config.organisation_id}/{config.project_id}.")
        for line in render_access_lines(
            inspection,
            root=self.root,
            host_workspace_root=self._host_workspace_root,
        ):
            self._output(line)
        project_relative = Path("projects") / config.project_id / "project.toml"
        lock_relative = Path("locks") / f"{config.project_id}.lock.json"
        self._output(f"  Configuration: {self._host_path(project_relative)}")
        self._output(f"  Deployment lock: {self._host_path(lock_relative)}")
        self._output(
            f"  TLS: {'enabled' if config.settings.tls.enabled else 'not enabled'}; "
            f"Backup: {'configured' if config.settings.backup.enabled else 'not configured'}"
        )
        if config.settings.tls.enabled:
            self._output("  Host TLS renewal timer: installed automatically by the host launcher")
        if config.settings.backup.enabled:
            self._output("  Host backup timer: installed automatically by the host launcher")
        notice = self._host_pending_notice()
        if notice is not None:
            self._output(f"  {notice}")
        self._output(
            "  Network: confirm DNS points at this host and TCP 80/443 are forwarded/allowed."
        )

    def _continue_guided_setup(self, state: dict[str, str]) -> None:
        project_id = state.get("project_id")
        if not project_id:
            return
        config = self._project_config(project_id)
        if config is None:
            return
        self._active_config = config
        self._output(
            f"Continuing guided setup for {config.organisation_id}/{config.project_id} "
            f"(stage: {state.get('stage', 'unknown')})."
        )
        stage = state.get("stage")
        if stage == "after_apply":
            tls_result = self._guided_enable_tls(config)
            if tls_result is True:
                return
            if tls_result is None:
                current = self._project_config(project_id) or config
                self._save_wizard_state("after_apply", current)
                self._output(
                    "HTTPS setup did not complete. Guided setup paused; fix the error "
                    "above and run the menu again to resume."
                )
                return
            refreshed = self._project_config(project_id) or config
            self._guided_backup_and_finish(refreshed)
            return
        if stage == "after_tls":
            self._guided_backup_and_finish(config)

    def _deploy_shop(self) -> int:
        config = self._select_project()
        if config is None:
            return 0
        self._step(
            1,
            6,
            "Validate project configuration",
            "Checks the selected project's schema, domains and secret file.",
        )
        validate_argv = ["validate", str(self.root), "--project", config.project_id]
        secrets_path = self.root / "projects" / config.project_id / "secrets.env"
        if secrets_path.exists():
            validate_argv.append("--require-secrets")
        if not self._run(validate_argv):
            return 0
        lock_path = self._lock_path(config)
        if self._confirm("Resolve or update the deployment lock?", default=True):
            self._step(
                2,
                6,
                "Resolve the deployment lock",
                "Selects compatible versions and records the installed host nginx version.",
            )
            resolve_argv = [
                "resolve",
                str(self.root),
                "--project",
                config.project_id,
                "--output",
                str(lock_path),
            ]
            if lock_path.exists():
                resolve_argv.extend(["--existing-lock", str(lock_path)])
            if not self._run(resolve_argv):
                return 0
        if not lock_path.is_file():
            self._output(f"Lock file is missing: {lock_path}")
            return 0
        self._step(
            3,
            6,
            "Build the immutable application artifact",
            "Downloads and checksum-verifies PrestaShop and builds the application image.",
        )
        if not self._run(
            [
                "build",
                str(self.root),
                "--project",
                config.project_id,
                "--lock",
                str(lock_path),
            ]
        ):
            return 0
        self._step(
            4,
            6,
            "Generate and review the deployment plan",
            "Compares desired and observed services and reports create, update, replace, "
            "delete, no-op or unknown actions.",
        )
        if not self._run(
            [
                "plan",
                str(self.root),
                "--project",
                config.project_id,
                "--lock",
                str(lock_path),
            ]
        ):
            return 0
        if self._confirm("Apply this plan?", default=True):
            self._step(
                5,
                6,
                "Apply the deployment plan",
                "Runs the required Docker Compose changes. Destructive changes still require "
                "confirmation.",
            )
            if self._run(
                [
                    "apply",
                    str(self.root),
                    "--project",
                    config.project_id,
                    "--lock",
                    str(lock_path),
                ]
            ):
                self._step(
                    6,
                    6,
                    "Verify the deployment",
                    "Checks containers, configuration, volumes and networks.",
                )
                self._run(["verify", str(self.root), "--project", config.project_id])
        return 0

    def _inspect_menu(self) -> int:
        config = self._select_project(load_secrets=False)
        if config is None:
            return 0
        self._choose(
            f"Inspect {config.organisation_id}/{config.project_id}",
            [
                (
                    "Overview and login access",
                    "show shop/admin URLs, live state, paths and versions",
                    lambda: self._inspect_command(config, fields_only=False),
                ),
                (
                    "Status and health",
                    "show drift, service status, volumes, networks and optional HTTP health",
                    lambda: self._check_status(config),
                ),
                (
                    "Inspect PrestaShop fields",
                    "show live installation, SSL, theme, employee and module fields",
                    lambda: self._inspect_command(config, fields_only=True),
                ),
                (
                    "Show certificate status",
                    "show domains and expiry for this project",
                    lambda: self._tls_project_action("status", config),
                ),
                ("Back", "return to the main menu", lambda: None),
            ],
        )
        return 0

    def _inspect_command(self, config: ResolvedConfiguration, *, fields_only: bool) -> int:
        argv = ["inspect", str(self.root), "--project", config.project_id]
        if fields_only:
            argv.append("--fields-only")
        self._run(argv)
        return 0

    def _check_status(self, config: ResolvedConfiguration | None = None) -> int:
        if config is None:
            config = self._select_project()
            if config is None:
                return 0
        self._run(["status", str(self.root), "--project", config.project_id])
        verify_argv = ["verify", str(self.root), "--project", config.project_id]
        health_url = self._ask("Optional HTTP health URL", required=False)
        if health_url:
            verify_argv.extend(["--health-url", health_url])
        self._run(verify_argv)
        return 0

    def _tls_extra_args(self, config: ResolvedConfiguration) -> list[str]:
        if config.settings.tls.challenge == "dns-01":
            dns_file = self._ask("DNS TXT record file path")
            return ["--dns-file", dns_file]
        return []

    def _tls_project_action(
        self,
        action: str,
        config: ResolvedConfiguration | None = None,
    ) -> int:
        if config is None:
            config = self._select_project()
            if config is None:
                return 0
        argv = ["tls", action, str(self.root), "--project", config.project_id]
        if action in {"issue", "renew"}:
            argv.extend(self._tls_extra_args(config))
        self._run(argv)
        return 0

    def _tls_menu(self) -> int:
        self._choose(
            "TLS certificates",
            [
                (
                    "Issue a certificate",
                    "request and stage a certificate",
                    lambda: self._tls_project_action("issue"),
                ),
                (
                    "Renew a certificate",
                    "renew when due and stage it for host nginx",
                    lambda: self._tls_project_action("renew"),
                ),
                (
                    "Show certificate status",
                    "show domains and expiry for a project",
                    lambda: self._tls_project_action("status"),
                ),
                (
                    "Renew all due projects",
                    "run renewal for every TLS-enabled project in this repository",
                    lambda: self._run(["tls", "renew", "--all", str(self.root)]) and 0,
                ),
                ("Back", "return to the main menu", lambda: None),
            ],
        )
        return 0

    def _select_repository(
        self,
        config: ResolvedConfiguration | None = None,
    ) -> tuple[str, str | None, ResolvedConfiguration | None] | None:
        if config is None:
            if not self._confirm("Use a project's configured destination?", default=True):
                return self._ask("Restic repository URL"), None, None
            config = self._select_project()
            if config is None:
                return None
        destinations = config.settings.backup.destinations
        if destinations:
            if len(destinations) == 1:
                destination = destinations[0]
                return destination_repository_url(destination), destination.name, config
            self._output("Backup destinations:")
            for index, destination in enumerate(destinations, start=1):
                self._output(f"  {index}. {destination.name} ({destination.type})")
            while True:
                raw = self._ask("Select destination number or name")
                for index, destination in enumerate(destinations, start=1):
                    if raw == str(index) or raw == destination.name:
                        return destination_repository_url(destination), destination.name, config
                self._output("Select a listed destination number or name.")
        return self._ask("Restic repository URL"), None, config

    def _backup_create(self) -> int:
        config = self._select_project()
        if config is None:
            return 0
        lock_path = self._lock_path(config, must_exist=True)
        argv = [
            "backup",
            "create",
            str(self.root),
            "--project",
            config.project_id,
            "--lock",
            str(lock_path),
        ]
        destinations = config.settings.backup.destinations
        if not destinations:
            repository = self._ask("Restic repository URL")
            argv.extend(["--repository", repository])
        elif len(destinations) == 1:
            argv.extend(["--destination", destinations[0].name])
        else:
            names = ", ".join(destination.name for destination in destinations)
            self._output("Where should the backup be stored?")
            self._output(f"  1. All configured destinations ({names})")
            for index, destination in enumerate(destinations, start=2):
                self._output(f"  {index}. {destination.name} ({destination.type})")
            while True:
                raw = self._ask("Select destination number or name", default="1")
                if raw in {"1", "all"}:
                    break
                matched = next(
                    (
                        destination
                        for index, destination in enumerate(destinations, start=2)
                        if raw == str(index) or raw == destination.name
                    ),
                    None,
                )
                if matched is not None:
                    argv.extend(["--destination", matched.name])
                    break
                self._output(
                    "Select 1 for all destinations, or a listed destination number or name."
                )
        self._run(argv)
        return 0

    def _backup_snapshots(self, *, verify: bool) -> int:
        selected = self._select_repository()
        if selected is None:
            return 0
        repository, destination_name, config = selected
        command = "verify" if verify else "snapshots"
        argv = ["backup", command]
        if config is not None:
            argv.extend([str(self.root), "--project", config.project_id])
            if destination_name is not None:
                argv.extend(["--destination", destination_name])
            else:
                argv.extend(["--repository", repository])
        else:
            argv.extend(["--repository", repository])
        self._run(argv)
        return 0

    def _select_snapshot(
        self,
        repository: str,
        config: ResolvedConfiguration | None,
    ) -> str | None:
        if config is None:
            self._output(
                "List snapshot ids with: shopstack backup snapshots --repository <repository>"
            )
            return self._ask("Snapshot id")
        try:
            loaded = load_configuration(self.root, project_id=config.project_id)[0]
            with project_backup_engine(repository, loaded) as engine:
                snapshots = engine.snapshots()
        except (ConfigurationError, BackupError) as exc:
            self._output(f"error: {exc}")
            self._output(
                "Could not list snapshots automatically. Run "
                "`shopstack backup snapshots` from the deployment repository to see snapshot ids."
            )
            return None
        if not snapshots:
            self._output("No snapshots found in this backup repository.")
            return None
        self._output("Available snapshots (saved backup points):")
        for index, snapshot in enumerate(snapshots, start=1):
            details = [snapshot.time]
            if snapshot.hostname:
                details.append(snapshot.hostname)
            if snapshot.tags:
                details.append(f"tags={','.join(snapshot.tags)}")
            self._output(f"  {index}. {snapshot.id}  {'  '.join(details)}")
        self._output("Enter a snapshot number or snapshot id from the list above.")
        while True:
            raw = self._ask("Snapshot number or id")
            if raw.isdigit():
                index = int(raw)
                if 1 <= index <= len(snapshots):
                    return snapshots[index - 1].id
            matches = [snapshot.id for snapshot in snapshots if snapshot.id == raw]
            if not matches and len(raw) >= 8:
                matches = [snapshot.id for snapshot in snapshots if snapshot.id.startswith(raw)]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                self._output("That snapshot prefix matches more than one snapshot.")
            else:
                self._output("Select a listed snapshot number or id.")

    def _backup_restore(self) -> int:
        self._output("")
        self._output("What do you want to do?")
        self._output("  1. Save backup files to a folder (safe; does not change the running shop)")
        self._output(
            "  2. Recover the running shop now (replaces the live database and application files)"
        )
        while True:
            mode = self._ask("Choose 1 or 2", default="1")
            if mode in {"1", "files"}:
                recover_live = False
                break
            if mode in {"2", "recover"}:
                recover_live = True
                break
            self._output("Enter 1 or 2.")

        selected = self._select_repository()
        if selected is None:
            return 0
        repository, destination_name, config = selected
        snapshot = self._select_snapshot(repository, config)
        if snapshot is None:
            return 0
        self._output("")
        self._output(f"Selected snapshot: {snapshot}")
        if recover_live:
            self._output("Shopstack will first save the backup files to a folder for safety.")
            self._output("It will then replace the running shop with this backup:")
            self._output("  - the live database")
            self._output(
                "  - the live PrestaShop application files (configuration, images, "
                "uploads and runtime data)"
            )
            self._output("Changes made after this backup was created will be lost.")
        else:
            self._output("Where should Shopstack write the restored files?")
            self._output("  A restore copies the backup contents into a folder on the host.")
            self._output("  It does NOT overwrite or change the running shop.")
        safe_snapshot = re.sub(r"[^A-Za-z0-9_-]", "", snapshot)[:8] or "snapshot"
        project_part = config.project_id if config is not None else "shop"
        default_relative = Path(f"restore-{project_part}-{safe_snapshot}")
        default_display = self._host_path(default_relative)
        while True:
            raw_target = self._ask(
                "Restore folder (press Enter for the suggested folder)",
                default=default_display,
            )
            target_path = self._resolve_workspace_path(raw_target)
            if target_path is None:
                continue
            if target_path.exists() and any(target_path.iterdir()):
                self._output(
                    "That folder already exists and is not empty. Choose a new or empty folder "
                    "so restored files are not mixed with existing files."
                )
                continue
            break
        if recover_live:
            self._output("")
            self._output("WARNING: live shop recovery is destructive.")
            self._output(
                "This will replace the running shop's database and application files with "
                f"snapshot {snapshot}."
            )
            if not self._confirm(
                "Proceed with live recovery from this backup?",
                default=False,
            ):
                self._output("Recovery cancelled; the running shop was not changed.")
                return 0
        argv = ["restore"]
        if config is not None:
            argv.extend([str(self.root), "--project", config.project_id])
            if destination_name is not None:
                argv.extend(["--destination", destination_name])
            else:
                argv.extend(["--repository", repository])
        else:
            argv.extend(["--repository", repository])
        argv.extend(["--snapshot", snapshot, "--target", str(target_path)])
        if recover_live:
            argv.extend(["--apply", "--approve"])
        if self._run(argv):
            self._output(f"Restored files are in: {self._display_workspace_path(target_path)}")
            if recover_live:
                self._output("Recovery applied to the running shop.")
                self._output("Use 'Inspect or check a shop' to verify the shop and admin login.")
            else:
                self._output("The running shop was not changed.")
                self._output(
                    "The restored folder contains the database dump and application volume "
                    "archives needed to repair or rebuild the shop."
                )
        return 0

    def _configure_backup_menu(self) -> int:
        config = self._select_project()
        if config is None:
            return 0
        updated = self._guided_configure_backup(config)
        if updated is None:
            self._output("Backup configuration was not completed.")
        else:
            names = ", ".join(
                destination.name for destination in updated.settings.backup.destinations
            )
            self._output(f"Backup storage configured: {names}")
        return 0

    def _backup_menu(self) -> int:
        self._choose(
            "Backup and restore",
            [
                ("Create backup now", "run a manual backup for one project", self._backup_create),
                (
                    "List snapshots",
                    "list Restic snapshots for a repository",
                    lambda: self._backup_snapshots(verify=False),
                ),
                (
                    "Verify repository",
                    "run Restic repository integrity verification",
                    lambda: self._backup_snapshots(verify=True),
                ),
                (
                    "Restore or recover from a backup",
                    "save backup files to a folder, or replace the running shop with a backup",
                    self._backup_restore,
                ),
                (
                    "Run due scheduled backups",
                    "check schedules and back up projects that are due now",
                    lambda: self._run(["backup", "run-scheduled", str(self.root)]) and 0,
                ),
                (
                    "Configure backup storage",
                    "choose sftp, google-drive or both and initialize repositories",
                    self._configure_backup_menu,
                ),
                ("Back", "return to the main menu", lambda: None),
            ],
        )
        return 0

    def _customisation_menu(self) -> int:
        self._choose(
            "Customisations",
            [
                (
                    "Create workspace",
                    "extract a workspace for a project lock",
                    self._workspace_create,
                ),
                (
                    "Detect changes",
                    "list changes in a workspace relative to its baseline",
                    self._changes,
                ),
                (
                    "Capture changes",
                    "review classifications and write approved deltas",
                    self._capture,
                ),
                (
                    "Reconcile patches",
                    "apply a customisation repository to a new baseline",
                    self._reconcile,
                ),
                ("Back", "return to the main menu", lambda: None),
            ],
        )
        return 0

    def _workspace_create(self) -> int:
        config = self._select_project()
        if config is None:
            return 0
        lock_path = self._lock_path(config, must_exist=True)
        workspace = self._ask(
            "Workspace directory",
            default=str(self.root / ".shopstack-workspaces" / config.project_id),
        )
        self._run(
            [
                "workspace",
                str(self.root),
                "--project",
                config.project_id,
                "--lock",
                str(lock_path),
                "--workspace-dir",
                workspace,
            ]
        )
        return 0

    def _changes(self) -> int:
        workspace = self._ask("Workspace directory")
        self._run(["changes", "--workspace-dir", workspace])
        return 0

    def _capture(self) -> int:
        workspace = self._ask("Workspace directory")
        customisation = self._ask("Customisation repository directory")
        self._run(
            [
                "capture",
                "--workspace-dir",
                workspace,
                "--customisation-dir",
                customisation,
            ]
        )
        return 0

    def _reconcile(self) -> int:
        customisation = self._ask("Customisation repository directory")
        old_baseline = self._ask("Old baseline directory")
        new_baseline = self._ask("New baseline directory")
        self._run(
            [
                "reconcile",
                "--customisation-dir",
                customisation,
                "--old-baseline-dir",
                old_baseline,
                "--new-baseline-dir",
                new_baseline,
            ]
        )
        return 0

    def _change_root(self) -> int:
        self._output(f"Current deployment repository root: {self.root}")
        if self._host_workspace_root:
            self._output(f"Current host workspace directory: {self._host_workspace_root}")
        value = self._ask("Deployment repository root", default=str(self.root))
        path = self._resolve_workspace_path(value)
        if path is None:
            return 0
        if not path.is_dir():
            self._output(f"Directory does not exist: {path}")
            return 0
        self.root = path
        self._output(f"Deployment repository root set to {self.root}.")
        return 0

    def _select_cleanup_identity(self) -> CleanupIdentity | None:
        projects = self._load_projects(load_secrets=False)
        if projects:
            if len(projects) == 1:
                config = projects[0]
                self._output(f"Using project {config.organisation_id}/{config.project_id}.")
                return CleanupIdentity(config.organisation_id, config.project_id)
            self._output("Projects:")
            for index, config in enumerate(projects, start=1):
                self._output(
                    f"  {index}. {config.organisation_id}/{config.project_id} "
                    f"({config.project_name}; {', '.join(config.domains)})"
                )
            while True:
                raw = self._ask("Select project number or id")
                for index, config in enumerate(projects, start=1):
                    identity = CleanupIdentity(config.organisation_id, config.project_id)
                    if raw in {str(index), config.project_id, identity.project}:
                        self._active_config = config
                        return identity
                self._output("Select a listed project number or id.")
        identities = known_cleanup_identities(self.root)
        if not identities:
            self._output(f"No projects found under {self.root}.")
            return None
        if len(identities) == 1:
            identity = identities[0]
            self._output(f"Using project {identity.project} discovered from deployment files.")
            return identity
        self._output("Projects discovered from deployment files:")
        for index, identity in enumerate(identities, start=1):
            self._output(f"  {index}. {identity.project}")
        while True:
            raw = self._ask("Select project number or id")
            for index, identity in enumerate(identities, start=1):
                if raw in {str(index), identity.project_id, identity.project}:
                    return identity
            self._output("Select a listed project number or id.")

    def _cleanup_deployment(self) -> int:
        identity = self._select_cleanup_identity()
        if identity is None:
            return 0
        self._output("")
        self._output("WARNING: destructive cleanup.")
        self._output(
            f"This will permanently remove containers, volumes, network, artifact image, "
            f"host nginx route, deployment state and project configuration for "
            f"{identity.project}."
        )
        typed = self._ask(f"Type the project id '{identity.project_id}' to confirm full cleanup")
        if typed != identity.project_id:
            self._output("Cleanup cancelled.")
            return 0
        if not self._confirm("Proceed with permanent cleanup?", default=False):
            self._output("Cleanup cancelled.")
            return 0
        self._active_config = None
        self._run(
            [
                "destroy",
                str(self.root),
                "--project",
                identity.project_id,
                "--approve",
            ]
        )
        return 0

    def _show_host(self) -> int:
        self._output(f"Deployment repository root: {self.root}")
        nginx_version = os.environ.get("SHOPSTACK_NGINX_VERSION", "not reported")
        self._output(f"Installed host nginx version: {nginx_version}")
        self._run(["version"])
        projects = self._load_projects()
        if projects:
            self._output(f"Projects in this repository: {len(projects)}")
        else:
            self._output("Projects in this repository: none")
        self._output(
            "Host prerequisites are installed by the host bootstrap; run "
            "`./bin/shopstack install` on the host if they are missing."
        )
        return 0


def run_menu(
    runner: Callable[[Sequence[str]], int],
    *,
    root: Path,
    input_func: Callable[[str], str] = input,
    output: Callable[[str], None] = print,
    secret_input: Callable[[str], str] = getpass.getpass,
) -> int:
    """Run the interactive Shopstack menu."""
    return MenuApp(
        runner,
        root=root,
        input_func=input_func,
        output=output,
        secret_input=secret_input,
    ).run()

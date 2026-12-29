"""Command-line interface for Shopstack."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from shopstack import __version__
from shopstack.application import (
    ApplicationError,
    BuildError,
    build_artifact,
    check_http_health,
    extract_distribution,
    retrieve_archive,
)
from shopstack.backup import (
    BackupError,
    BackupManifest,
    BackupService,
    LiveDataCollector,
    LiveRecoveryService,
    RecoveryPlan,
    ResticEngine,
    RestoreError,
    RestorePlan,
    RestoreService,
    build_recovery_plan,
    destination_repository_url,
    load_manifest,
    project_backup_engine,
    serialize_manifest,
)
from shopstack.cleanup import (
    CleanupPlan,
    execute_cleanup,
    plan_cleanup,
    resolve_cleanup_identity,
)
from shopstack.config import (
    ConfigurationError,
    LoadedConfiguration,
    ResolvedConfiguration,
    init_project,
    load_configuration,
)
from shopstack.customisation import (
    CaptureProposal,
    ChangeReport,
    CustomisationError,
    Rename,
    apply_customisations,
    build_baseline_manifest,
    build_proposal,
    detect_changes,
    load_baseline_manifest,
    load_customisation_metadata,
    reconcile_customisations,
    require_capture_approval,
    write_baseline_manifest,
    write_capture,
)
from shopstack.infrastructure import (
    DesiredStack,
    DockerComposeProvider,
    InfrastructureError,
    Plan,
    compose_document,
    compose_yaml,
    plan_stack,
    render_stack,
    require_approval,
)
from shopstack.ingress import (
    ACME_WEBROOT,
    IngressError,
    detect_installed_nginx_version,
    stage_tls_material,
    validate_installed_nginx_version,
    write_ingress_files,
)
from shopstack.inspection import (
    inspect_deployment,
    render_inspection_lines,
    render_prestashop_field_lines,
)
from shopstack.logging import (
    host_resources,
    log_command_finish,
    log_command_start,
    log_event,
)
from shopstack.progress import ProgressReporter
from shopstack.scheduling import due_slot
from shopstack.state import (
    DeploymentState,
    DriftEntry,
    StateError,
    StateStore,
    VerificationReport,
    compare_state,
    lock_sha256,
    record_deployment_state,
    verify_state,
)
from shopstack.tls import (
    CertificateManager,
    CertificateStorage,
    Dns01Solver,
    FileDNSProvider,
    Http01Solver,
    LetEncryptClient,
    TlsError,
)
from shopstack.versioning import (
    DeploymentLock,
    VersioningError,
    find_application_release,
    load_compatibility_catalog,
    load_lock,
    load_lock_for_restore,
    resolve_lock,
    serialize_lock,
    validate_lock_target,
    write_lock,
)

_CLI_ERRORS = (
    ConfigurationError,
    VersioningError,
    InfrastructureError,
    StateError,
    ApplicationError,
    CustomisationError,
    TlsError,
    BackupError,
    IngressError,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level Shopstack argument parser."""
    parser = argparse.ArgumentParser(
        prog="shopstack",
        description="Declarative, reproducible infrastructure and application deployment.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("version", help="Show the Shopstack version.")

    menu_parser = subparsers.add_parser(
        "menu",
        help="Launch the interactive menu over existing commands.",
    )
    menu_parser.add_argument(
        "--root",
        default=Path("."),
        type=Path,
        help="Initial deployment repository root (default: current directory).",
    )

    init_parser = subparsers.add_parser(
        "init",
        help="Create configuration files for a new shop project.",
    )
    init_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    init_parser.add_argument(
        "--organisation",
        dest="organisation_id",
        help="Organisation identifier (required when organisation.toml is new).",
    )
    init_parser.add_argument(
        "--organisation-name",
        help="Display name for a new organisation.",
    )
    init_parser.add_argument(
        "--project",
        dest="project_id",
        required=True,
        help="Project identifier to create.",
    )
    init_parser.add_argument(
        "--name",
        dest="project_name",
        required=True,
        help="Display name for the new project.",
    )
    init_parser.add_argument(
        "--domain",
        dest="domains",
        action="append",
        required=True,
        help="Project domain (repeat for multiple domains).",
    )

    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate a configuration repository.",
    )
    validate_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    validate_parser.add_argument(
        "--project",
        dest="project_id",
        help="Validate only the selected project identifier.",
    )
    validate_parser.add_argument(
        "--require-secrets",
        action="store_true",
        help="Require each project secret file to exist and pass validation.",
    )

    resolve_parser = subparsers.add_parser(
        "resolve",
        help="Resolve and record a deterministic deployment lock.",
    )
    resolve_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    resolve_parser.add_argument(
        "--project",
        dest="project_id",
        help="Project identifier to resolve. Required when the repository has multiple projects.",
    )
    resolve_parser.add_argument(
        "--platform",
        default="linux/amd64",
        help="Target platform in OS/architecture form (default: linux/amd64).",
    )
    resolve_parser.add_argument(
        "--output",
        type=Path,
        help="Write the lock to this path instead of standard output.",
    )
    resolve_parser.add_argument(
        "--existing-lock",
        type=Path,
        help="Existing lock used as the minor-version baseline for latest-patch policies.",
    )
    resolve_parser.add_argument(
        "--restore-lock",
        type=Path,
        help="Validate an existing lock for restore mode without resolving upgrades.",
    )

    for command_name, help_text in (
        ("plan", "Generate a deployment plan."),
        ("apply", "Apply a reviewed deployment plan."),
    ):
        subparser = subparsers.add_parser(command_name, help=help_text)
        subparser.add_argument(
            "root",
            nargs="?",
            default=Path("."),
            type=Path,
            help="Configuration repository root (default: current directory).",
        )
        subparser.add_argument(
            "--project",
            dest="project_id",
            help="Project identifier. Required when the repository has multiple projects.",
        )
        subparser.add_argument(
            "--lock",
            required=True,
            type=Path,
            help="Existing deployment lock produced by `shopstack resolve`.",
        )
        subparser.add_argument(
            "--platform",
            default="linux/amd64",
            help="Target platform in OS/architecture form (default: linux/amd64).",
        )
        subparser.add_argument(
            "--compose-file",
            type=Path,
            help="Also write the generated Compose file to this path for review.",
        )
        if command_name == "apply":
            subparser.add_argument(
                "--auto-approve",
                action="store_true",
                help="Confirm destructive actions without an interactive prompt.",
            )
            subparser.add_argument(
                "--state-dir",
                type=Path,
                help="State directory (default: <root>/.shopstack-state).",
            )

    for command_name, help_text in (
        ("status", "Inspect recorded deployment state and report drift."),
        ("verify", "Verify containers, volumes, networks and health."),
    ):
        subparser = subparsers.add_parser(command_name, help=help_text)
        subparser.add_argument(
            "root",
            nargs="?",
            default=Path("."),
            type=Path,
            help="Configuration repository root (default: current directory).",
        )
        subparser.add_argument(
            "--project",
            dest="project_id",
            help="Project identifier. Required when the repository has multiple projects.",
        )
        subparser.add_argument(
            "--state-dir",
            type=Path,
            help="State directory (default: <root>/.shopstack-state).",
        )
        if command_name == "verify":
            subparser.add_argument(
                "--health-url",
                help="Application HTTP endpoint to probe as part of verification.",
            )

    inspect_parser = subparsers.add_parser(
        "inspect",
        help="Inspect a shop using live discovery and recorded deployment context.",
    )
    inspect_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    inspect_parser.add_argument(
        "--project",
        dest="project_id",
        help="Project identifier. Required when the repository has multiple projects.",
    )
    inspect_parser.add_argument(
        "--state-dir",
        type=Path,
        help="State directory (default: <root>/.shopstack-state).",
    )
    inspect_parser.add_argument(
        "--fields-only",
        action="store_true",
        help="Show only the live PrestaShop inspection fields.",
    )

    destroy_parser = subparsers.add_parser(
        "destroy",
        help="Remove a project's deployment resources, ingress route and configuration.",
    )
    destroy_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    destroy_parser.add_argument(
        "--project",
        dest="project_id",
        help="Project identifier to remove.",
    )
    destroy_parser.add_argument(
        "--state-dir",
        type=Path,
        help="State directory (default: <root>/.shopstack-state).",
    )
    destroy_parser.add_argument(
        "--approve",
        action="store_true",
        help="Confirm destructive cleanup without an interactive prompt.",
    )

    build_parser = subparsers.add_parser(
        "build",
        help="Retrieve, verify and build the immutable application artifact.",
    )
    build_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    build_parser.add_argument(
        "--project",
        dest="project_id",
        help="Project identifier. Required when the repository has multiple projects.",
    )
    build_parser.add_argument(
        "--lock",
        required=True,
        type=Path,
        help="Existing deployment lock produced by `shopstack resolve`.",
    )
    build_parser.add_argument(
        "--platform",
        default="linux/amd64",
        help="Target platform in OS/architecture form (default: linux/amd64).",
    )
    build_parser.add_argument(
        "--state-dir",
        type=Path,
        help="State directory for build provenance (default: <root>/.shopstack-state).",
    )
    build_parser.add_argument(
        "--build-dir",
        type=Path,
        help="Build workspace directory (default: a temporary directory).",
    )
    build_parser.add_argument(
        "--customisation-dir",
        type=Path,
        help="Apply this customisation repository to the artifact before building.",
    )

    reconcile_parser = subparsers.add_parser(
        "reconcile",
        help="Reconcile a customisation repository against a new upstream baseline.",
    )
    reconcile_parser.add_argument(
        "--customisation-dir",
        required=True,
        type=Path,
        help="Customisation repository directory.",
    )
    reconcile_parser.add_argument(
        "--old-baseline-dir",
        required=True,
        type=Path,
        help="Extracted baseline the customisations were made against.",
    )
    reconcile_parser.add_argument(
        "--new-baseline-dir",
        required=True,
        type=Path,
        help="Extracted baseline to reconcile customisations into.",
    )

    workspace_parser = subparsers.add_parser(
        "workspace",
        help="Create a development workspace with the upstream baseline.",
    )
    workspace_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    workspace_parser.add_argument(
        "--project",
        dest="project_id",
        help="Project identifier. Required when the repository has multiple projects.",
    )
    workspace_parser.add_argument(
        "--lock",
        required=True,
        type=Path,
        help="Existing deployment lock produced by `shopstack resolve`.",
    )
    workspace_parser.add_argument(
        "--platform",
        default="linux/amd64",
        help="Target platform in OS/architecture form (default: linux/amd64).",
    )
    workspace_parser.add_argument(
        "--workspace-dir",
        required=True,
        type=Path,
        help="Workspace directory to create.",
    )

    changes_parser = subparsers.add_parser(
        "changes",
        help="Detect changes in a workspace relative to the upstream baseline.",
    )
    changes_parser.add_argument(
        "--workspace-dir",
        required=True,
        type=Path,
        help="Workspace directory.",
    )

    capture_parser = subparsers.add_parser(
        "capture",
        help="Review and write workspace changes into a customisation repository.",
    )
    capture_parser.add_argument(
        "--workspace-dir",
        required=True,
        type=Path,
        help="Workspace directory.",
    )
    capture_parser.add_argument(
        "--customisation-dir",
        required=True,
        type=Path,
        help="Customisation repository directory.",
    )
    capture_parser.add_argument(
        "--approve",
        action="store_true",
        help="Approve the capture proposal without an interactive prompt.",
    )

    tls_parser = subparsers.add_parser("tls", help="Manage TLS certificates.")
    tls_subparsers = tls_parser.add_subparsers(dest="tls_command", required=True)
    for name, help_text in (
        ("issue", "Issue a new TLS certificate."),
        ("renew", "Renew the TLS certificate when due."),
        ("status", "Report TLS certificate status."),
    ):
        sub = tls_subparsers.add_parser(name, help=help_text)
        sub.add_argument(
            "root",
            nargs="?",
            default=Path("."),
            type=Path,
            help="Configuration repository root (default: current directory).",
        )
        sub.add_argument(
            "--project",
            dest="project_id",
            help="Project identifier. Required when the repository has multiple projects.",
        )
        sub.add_argument(
            "--state-dir",
            type=Path,
            help="State directory (default: <root>/.shopstack-state).",
        )
        sub.add_argument(
            "--directory",
            help="ACME directory URL (default: Let's Encrypt production).",
        )
        sub.add_argument(
            "--email",
            help="ACME account email (default: from configuration).",
        )
        sub.add_argument(
            "--challenge",
            choices=["http-01", "dns-01"],
            help="Challenge type (default: from configuration).",
        )
        sub.add_argument(
            "--webroot",
            type=Path,
            help="Webroot for HTTP-01 challenges.",
        )
        sub.add_argument(
            "--dns-file",
            type=Path,
            help="DNS TXT record file for the file DNS provider.",
        )
        sub.add_argument(
            "--reload-command",
            help="Command to run after certificate deployment.",
        )
        if name != "status":
            sub.add_argument(
                "--insecure",
                action="store_true",
                help="Do not verify the ACME server TLS certificate (local test servers).",
            )
        if name == "renew":
            sub.add_argument(
                "--force",
                action="store_true",
                help="Renew even if the certificate is not yet due.",
            )
            sub.add_argument(
                "--all",
                action="store_true",
                help="Renew certificates for all TLS-enabled projects in the repository.",
            )

    backup_parser = subparsers.add_parser("backup", help="Manage backups.")
    backup_subparsers = backup_parser.add_subparsers(dest="backup_command", required=True)

    init_parser = backup_subparsers.add_parser("init", help="Initialize a backup repository.")
    init_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    init_parser.add_argument("--project", dest="project_id", help="Project identifier.")
    init_parser.add_argument(
        "--destination",
        help="Configured backup destination name to initialize.",
    )
    init_parser.add_argument(
        "--repository",
        help="Explicit Restic repository URL instead of a configured destination.",
    )
    init_parser.add_argument("--restic-bin", default="restic", help="Restic binary path.")

    create_parser = backup_subparsers.add_parser("create", help="Create a backup.")
    create_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    create_parser.add_argument("--project", dest="project_id", help="Project identifier.")
    create_parser.add_argument(
        "--lock", required=True, type=Path, help="Deployment lock produced by resolve."
    )
    create_parser.add_argument(
        "--destination",
        help="Configured backup destination name to use.",
    )
    create_parser.add_argument(
        "--repository",
        help="Override the configured destination with an explicit Restic repository URL.",
    )
    create_parser.add_argument("--restic-bin", default="restic", help="Restic binary path.")
    create_parser.add_argument("--state-dir", type=Path, help="State directory.")
    create_parser.add_argument("--paths", nargs="*", type=Path, help="Additional paths to back up.")

    scheduled_parser = backup_subparsers.add_parser(
        "run-scheduled",
        help="Create backups for projects whose configured schedule is due.",
    )
    scheduled_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    scheduled_parser.add_argument("--state-dir", type=Path, help="State directory.")
    scheduled_parser.add_argument("--restic-bin", default="restic", help="Restic binary path.")
    scheduled_parser.add_argument(
        "--now",
        help="Override current time for scheduling (ISO 8601, useful for testing).",
    )
    scheduled_parser.add_argument(
        "--window-minutes",
        type=int,
        default=5,
        help="Lookback window for due cron slots (default: 5).",
    )
    scheduled_parser.add_argument(
        "--force",
        action="store_true",
        help="Run scheduled backups immediately regardless of schedule.",
    )

    for command_name, help_text in (
        ("verify", "Verify a backup repository."),
        ("snapshots", "List backup snapshots."),
    ):
        subparser = backup_subparsers.add_parser(command_name, help=help_text)
        subparser.add_argument(
            "root",
            nargs="?",
            default=Path("."),
            type=Path,
            help="Configuration repository root (default: current directory).",
        )
        subparser.add_argument(
            "--project",
            dest="project_id",
            help="Project identifier. Required when the repository has multiple projects.",
        )
        subparser.add_argument(
            "--destination",
            help="Configured backup destination name to use.",
        )
        subparser.add_argument("--repository", help="Restic repository URL.")
        subparser.add_argument("--restic-bin", default="restic", help="Restic binary path.")

    restore_parser = subparsers.add_parser("restore", help="Restore a backup.")
    restore_parser.add_argument(
        "root",
        nargs="?",
        default=Path("."),
        type=Path,
        help="Configuration repository root (default: current directory).",
    )
    restore_parser.add_argument(
        "--project",
        dest="project_id",
        help="Project identifier. Required when the repository has multiple projects.",
    )
    restore_parser.add_argument(
        "--destination",
        help="Configured backup destination name to use.",
    )
    restore_parser.add_argument("--repository", help="Restic repository URL.")
    restore_parser.add_argument("--snapshot", required=True, help="Snapshot identifier.")
    restore_parser.add_argument(
        "--target", required=True, type=Path, help="Restore target directory."
    )
    restore_parser.add_argument("--manifest", type=Path, help="Backup manifest path.")
    restore_parser.add_argument("--restic-bin", default="restic", help="Restic binary path.")
    restore_parser.add_argument(
        "--approve", action="store_true", help="Confirm the destructive restore."
    )
    restore_parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "After restoring files, replace the running project's database and "
            "application volume data from the backup."
        ),
    )

    return parser


def _print_configuration_error(exc: ConfigurationError) -> None:
    for diagnostic in exc.diagnostics:
        print(f"error: {diagnostic.format()}", file=sys.stderr)


def _print_versioning_error(exc: VersioningError) -> None:
    for message in exc.messages:
        print(f"error: {message}", file=sys.stderr)


def _print_error(exc: BaseException) -> None:
    if isinstance(exc, ConfigurationError):
        _print_configuration_error(exc)
    elif isinstance(exc, VersioningError):
        _print_versioning_error(exc)
    else:
        print(f"error: {exc}", file=sys.stderr)


def _load_single(root: Path, project_id: str | None) -> LoadedConfiguration:
    loaded = load_configuration(root, project_id=project_id)
    if len(loaded) != 1:
        available = ", ".join(item.config.project_id for item in loaded)
        raise VersioningError(
            "command requires exactly one project; specify --project "
            f"(available projects: {available})"
        )
    return loaded[0]


def _load_single_config(root: Path, project_id: str | None) -> ResolvedConfiguration:
    return _load_single(root, project_id).config


def _load_single_config_without_secrets(
    root: Path, project_id: str | None
) -> ResolvedConfiguration:
    loaded = load_configuration(root, project_id=project_id, load_secrets=False)
    if len(loaded) != 1:
        available = ", ".join(item.config.project_id for item in loaded)
        raise VersioningError(
            "command requires exactly one project; specify --project "
            f"(available projects: {available})"
        )
    return loaded[0].config


def _detect_shopstack_revision() -> str:
    configured = os.environ.get("SHOPSTACK_REVISION")
    if configured:
        return configured
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    revision = result.stdout.strip()
    return revision if result.returncode == 0 and revision else "unknown"


def _detect_config_revision(root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    revision = result.stdout.strip()
    return revision if result.returncode == 0 and revision else "unknown"


def _state_dir(args: argparse.Namespace) -> Path:
    configured = getattr(args, "state_dir", None)
    if configured is not None:
        return Path(configured)
    return Path(args.root) / ".shopstack-state"


def _write_temp_compose(yaml_text: str) -> Path:
    fd, name = tempfile.mkstemp(prefix="shopstack-state-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(yaml_text)
    return Path(name)


def _print_status(state: DeploymentState, drift: list[DriftEntry]) -> None:
    print(f"project: {state.project}")
    print(f"platform: {state.platform}")
    print(f"applied at: {state.applied_at}")
    print(f"config revision: {state.config_revision}")
    print(f"lock: {state.lock_sha256}")
    print(f"services ({len(state.services)}):")
    for name in sorted(state.services):
        service = state.services[name]
        stateful = " (stateful)" if service.stateful else ""
        print(f"  {name}{stateful}")
    if state.ingress is not None:
        ingress = state.ingress
        print(
            f"ingress: {ingress.server} {ingress.version} -> "
            f"{ingress.upstream_host}:{ingress.upstream_port}"
        )
        print(f"  config: {ingress.config_path}")
    if drift:
        print("drift:")
        for entry in drift:
            print(f"  {entry.service:<16} {entry.kind.value:<14} {entry.detail}")
    else:
        print("drift: none")
    print(f"status: {'drifted' if drift else 'clean'}")


def _print_verify_report(report: VerificationReport) -> None:
    for service in report.services:
        ok = service.running and service.matches
        mark = "ok" if ok else "FAIL"
        drift = f" ({service.drift.value})" if service.drift else ""
        print(f"  {service.name:<16} {service.status:<12} {mark}{drift}")
    if report.application_health is not None:
        mark = "ok" if report.application_health.ok else "FAIL"
        print(f"  application      {report.application_health.detail:<12} {mark}")
    print("volumes:")
    for name in sorted(report.volumes):
        print(f"  {name}: {'present' if report.volumes[name] else 'MISSING'}")
    print("networks:")
    for name in sorted(report.networks):
        print(f"  {name}: {'present' if report.networks[name] else 'MISSING'}")
    print(f"verification: {'healthy' if report.healthy else 'failed'}")


def _run_menu(args: argparse.Namespace) -> int:
    from shopstack.menu import run_menu

    return run_menu(lambda argv: main(list(argv)), root=args.root)


def _run_init(args: argparse.Namespace) -> int:
    try:
        organisation_path, project_path = init_project(
            args.root,
            organisation_id=args.organisation_id,
            organisation_name=args.organisation_name,
            project_id=args.project_id,
            project_name=args.project_name,
            domains=list(args.domains),
        )
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    print(f"created: {organisation_path}")
    print(f"created: {project_path}")
    print(f"created: {project_path.parent / 'secrets.env.example'}")
    print("next: create secrets.env from secrets.env.example, set chmod 600, then run validate")
    return 0


def _run_validate(args: argparse.Namespace) -> int:
    try:
        loaded = load_configuration(
            args.root,
            project_id=args.project_id,
            require_secrets=args.require_secrets,
        )
    except ConfigurationError as exc:
        _print_configuration_error(exc)
        return 1

    for item in loaded:
        print(f"valid: {item.config.organisation_id}/{item.config.project_id}")
    return 0


def _run_resolve(args: argparse.Namespace) -> int:
    try:
        configuration = _load_single_config(args.root, args.project_id)
        catalog = load_compatibility_catalog()
        installed_nginx_version = detect_installed_nginx_version()

        if args.restore_lock is not None:
            if args.existing_lock is not None:
                raise VersioningError("--restore-lock and --existing-lock cannot be used together")
            lock = load_lock_for_restore(
                args.restore_lock,
                catalog,
                target_platform=args.platform,
                config=configuration,
                installed_web_server_version=installed_nginx_version,
            )
        else:
            existing_lock = (
                load_lock(args.existing_lock) if args.existing_lock is not None else None
            )
            lock = resolve_lock(
                configuration,
                catalog,
                platform=args.platform,
                shopstack_version=__version__,
                shopstack_revision=_detect_shopstack_revision(),
                installed_web_server_version=installed_nginx_version,
                existing_lock=existing_lock,
            )
    except ConfigurationError as exc:
        _print_configuration_error(exc)
        return 1
    except VersioningError as exc:
        _print_versioning_error(exc)
        return 1

    if args.output is not None:
        try:
            write_lock(lock, args.output)
        except OSError as exc:
            reason = exc.strerror or exc.__class__.__name__
            print(f"error: cannot write lock to {args.output}: {reason}", file=sys.stderr)
            return 1
    else:
        sys.stdout.write(serialize_lock(lock))
    return 0


def _write_compose_file(stack: DesiredStack, compose_file: Path | None) -> Path:
    document = compose_document(stack)
    yaml_text = compose_yaml(document)
    if compose_file is not None:
        path = Path(compose_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml_text, encoding="utf-8")
        return path

    fd, name = tempfile.mkstemp(prefix="shopstack-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(yaml_text)
    return Path(name)


def _print_plan(stack: DesiredStack, plan: Plan) -> None:
    print(f"plan: {stack.project} (platform {stack.platform})")
    for line in plan.format_lines():
        print(line)
    summary = plan.summary()
    print(
        "summary: " + ", ".join(f"{kind.value}={count}" for kind, count in summary.items() if count)
    )
    print(f"destructive: {'yes' if plan.destructive else 'no'}")
    if plan.has_unknown:
        print("unknown state present: review manually before applying")


def _interactive_confirm() -> Callable[[Plan], bool] | None:
    if not sys.stdin.isatty():
        return None

    def confirm(plan: Plan) -> bool:
        sys.stderr.write("destructive actions planned:\n")
        for action in plan.actions:
            if action.destructive:
                sys.stderr.write(f"  {action.kind.value} {action.service}\n")
        sys.stderr.write("Proceed? [y/N] ")
        sys.stderr.flush()
        answer = sys.stdin.readline().strip().lower()
        return answer in ("y", "yes")

    return confirm


def _run_plan(args: argparse.Namespace) -> int:
    try:
        configuration = _load_single_config(args.root, args.project_id)
        lock = validate_lock_target(
            load_lock(args.lock),
            organisation_id=configuration.organisation_id,
            project_id=configuration.project_id,
            platform=args.platform,
        )
        validate_installed_nginx_version(lock, detect_installed_nginx_version())
        stack = render_stack(configuration, lock)
        compose_file = _write_compose_file(stack, args.compose_file)
        provider = DockerComposeProvider(compose_file, project_name=stack.compose_project_name)
        try:
            observed = provider.observe()
        finally:
            if args.compose_file is None:
                compose_file.unlink(missing_ok=True)
        plan = plan_stack(stack, observed)
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    _print_plan(stack, plan)
    return 1 if plan.has_unknown else 0


def _run_apply(args: argparse.Namespace) -> int:
    try:
        loaded = _load_single(args.root, args.project_id)
        configuration = loaded.config
        lock = validate_lock_target(
            load_lock(args.lock),
            organisation_id=configuration.organisation_id,
            project_id=configuration.project_id,
            platform=args.platform,
        )
        validate_installed_nginx_version(lock, detect_installed_nginx_version())
        stack = render_stack(configuration, lock)
        if stack.ingress is None:
            raise IngressError("desired ingress configuration is missing")
        if configuration.settings.tls.enabled:
            tls_dir = (
                _state_dir(args) / configuration.organisation_id / configuration.project_id / "tls"
            )
            if not (tls_dir / "cert.pem").is_file() or not (tls_dir / "private_key.pem").is_file():
                raise IngressError(
                    "TLS is enabled but no issued certificate is available; "
                    "run `shopstack tls issue` before applying"
                )
        yaml_text = compose_yaml(compose_document(stack))
        compose_file = _write_compose_file(stack, args.compose_file)
        env_file = loaded.secret_file.path if loaded.secret_file is not None else None
        provider = DockerComposeProvider(
            compose_file,
            project_name=stack.compose_project_name,
            env_file=env_file,
        )
        try:
            observed = provider.observe()
            plan = plan_stack(stack, observed)
            require_approval(
                plan,
                auto_approve=args.auto_approve,
                confirm=_interactive_confirm(),
            )
            results = provider.apply(plan)
        finally:
            if args.compose_file is None:
                compose_file.unlink(missing_ok=True)

        write_ingress_files(_state_dir(args), configuration, stack.ingress)
        state = record_deployment_state(
            stack,
            lock,
            config_revision=_detect_config_revision(args.root),
        )
        state_dir = StateStore(_state_dir(args)).save(
            configuration.organisation_id,
            configuration.project_id,
            state,
            yaml_text,
        )
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    for result in results:
        print(f"applied: {result}")
    print(f"state recorded: {state_dir}")
    print("apply complete")
    return 0


def _run_status(args: argparse.Namespace) -> int:
    try:
        configuration = _load_single_config(args.root, args.project_id)
        store = StateStore(_state_dir(args))
        state = store.load(configuration.organisation_id, configuration.project_id)
        if state is None:
            print(
                f"no recorded deployment for "
                f"{configuration.organisation_id}/{configuration.project_id}"
            )
            return 0
        compose_text = store.load_compose(configuration.organisation_id, configuration.project_id)
        if compose_text is None:
            raise StateError("recorded compose file is missing")
        compose_file = _write_temp_compose(compose_text)
        provider = DockerComposeProvider(compose_file, project_name=state.compose_project_name)
        try:
            observed = provider.observe(all=True)
        finally:
            compose_file.unlink(missing_ok=True)
        drift = compare_state(state, observed)
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    _print_status(state, drift)
    return 1 if drift else 0


def _run_inspect(args: argparse.Namespace) -> int:
    try:
        configuration = _load_single_config_without_secrets(
            args.root,
            args.project_id,
        )
        inspection = inspect_deployment(
            configuration,
            root=Path(args.root),
            state_dir=_state_dir(args),
        )
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    host_workspace_root = os.environ.get("SHOPSTACK_HOST_WORKSPACE_ROOT")
    if args.fields_only:
        lines = render_prestashop_field_lines(inspection)
    else:
        lines = render_inspection_lines(
            inspection,
            root=Path(args.root),
            state_dir=_state_dir(args),
            host_workspace_root=host_workspace_root,
        )
    print("\n".join(lines))
    return 0


def _run_verify(args: argparse.Namespace) -> int:
    try:
        configuration = _load_single_config(args.root, args.project_id)
        store = StateStore(_state_dir(args))
        state = store.load(configuration.organisation_id, configuration.project_id)
        if state is None:
            raise StateError(
                f"no recorded deployment for "
                f"{configuration.organisation_id}/{configuration.project_id}"
            )
        compose_text = store.load_compose(configuration.organisation_id, configuration.project_id)
        if compose_text is None:
            raise StateError("recorded compose file is missing")
        compose_file = _write_temp_compose(compose_text)
        provider = DockerComposeProvider(compose_file, project_name=state.compose_project_name)
        try:
            observed = provider.observe(all=True)
            volumes = provider.verify_volumes(state.volumes)
            networks = provider.verify_networks(
                [f"{state.compose_project_name}_default", *state.networks]
            )
        finally:
            compose_file.unlink(missing_ok=True)
        application_health = (
            check_http_health(args.health_url)
            if getattr(args, "health_url", None) is not None
            else None
        )
        report = verify_state(
            state,
            observed,
            volumes=volumes,
            networks=networks,
            application_health=application_health,
        )
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    _print_verify_report(report)
    return 0 if report.healthy else 1


def _print_cleanup_plan(plan: CleanupPlan) -> None:
    print("destroy plan:")
    print(f"  project: {plan.project}")
    print(f"  compose project: {plan.compose_project_name}")
    print(f"  volumes ({len(plan.volumes)}):")
    for volume in plan.volumes:
        print(f"    {volume}")
    print(f"  artifact image: {plan.image or 'none'}")
    print("  host ingress staged files:")
    for path in plan.nginx_files:
        print(f"    {path}")
    print(f"  deployment state: {plan.state_dir}")
    print(f"  project configuration: {plan.project_dir}")
    print(f"  deployment lock: {plan.lock_path}")
    print("  destructive: yes")


def _interactive_destroy_confirm(project_id: str) -> bool:
    if not sys.stdin.isatty():
        return False
    sys.stderr.write(
        f"This permanently deletes project '{project_id}' resources and configuration.\n"
        f"Type the project id '{project_id}' to confirm: "
    )
    sys.stderr.flush()
    return sys.stdin.readline().strip() == project_id


def _run_destroy(args: argparse.Namespace) -> int:
    try:
        state_root = _state_dir(args)
        identity = resolve_cleanup_identity(
            args.root,
            args.project_id,
            state_root=state_root,
        )
        plan = plan_cleanup(
            args.root,
            organisation_id=identity.organisation_id,
            project_id=identity.project_id,
            state_root=state_root,
        )
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    _print_cleanup_plan(plan)
    if not args.approve and not _interactive_destroy_confirm(plan.project_id):
        _print_error(
            InfrastructureError(
                "destructive cleanup requires explicit confirmation; "
                "re-run with --approve after reviewing the plan"
            )
        )
        return 1

    try:
        removed = execute_cleanup(plan)
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    for item in removed:
        print(f"removed: {item}")
    print("destroy complete")
    return 0


def _run_build(args: argparse.Namespace) -> int:
    build_dir: Path | None = None
    old_baseline_tmp: Path | None = None
    temporary = args.build_dir is None
    reporter = ProgressReporter()
    progress_base = 0
    try:
        loaded = _load_single(args.root, args.project_id)
        configuration = loaded.config
        lock = validate_lock_target(
            load_lock(args.lock),
            organisation_id=configuration.organisation_id,
            project_id=configuration.project_id,
            platform=args.platform,
        )
        catalog = load_compatibility_catalog()
        application = lock.components.application
        release = find_application_release(catalog.catalog, application.type, application.version)
        if release is None or release.archive_url is None or release.archive_sha256 is None:
            raise BuildError(
                f"application '{application.type}' version "
                f"'{application.version}' has no upstream distribution metadata"
            )

        if args.build_dir is not None:
            build_dir = Path(args.build_dir)
        else:
            build_dir = Path(tempfile.mkdtemp(prefix="shopstack-build-"))

        old_baseline_dir: Path | None = None
        if args.customisation_dir is not None:
            metadata = load_customisation_metadata(args.customisation_dir)
            if metadata.baseline_version != application.version:
                old_release = find_application_release(
                    catalog.catalog, application.type, metadata.baseline_version
                )
                if (
                    old_release is None
                    or old_release.archive_url is None
                    or old_release.archive_sha256 is None
                ):
                    raise BuildError(
                        f"cannot find upstream baseline {metadata.baseline_version} "
                        "for customisations"
                    )
                old_baseline_tmp = Path(tempfile.mkdtemp(prefix="shopstack-old-baseline-"))
                progress_base = 10
                reporter(0, "retrieve customisation baseline")

                last_baseline_report: tuple[int, str] | None = None

                def baseline_progress(downloaded: int, total: int | None) -> None:
                    nonlocal last_baseline_report
                    if total is not None and total > 0:
                        percent = min(10, downloaded * 10 // total)
                        message = "retrieve customisation baseline"
                        reporter(percent, message)
                        if last_baseline_report != (percent, message):
                            last_baseline_report = (percent, message)
                            log_event(
                                "progress",
                                command="build",
                                percent=percent,
                                message=message,
                            )
                    elif downloaded == 0:
                        message = "retrieve customisation baseline"
                        reporter(0, message)
                        if last_baseline_report != (0, message):
                            last_baseline_report = (0, message)
                            log_event(
                                "progress",
                                command="build",
                                percent=0,
                                message=message,
                            )

                archive = retrieve_archive(
                    old_release.archive_url,
                    old_release.archive_sha256,
                    old_baseline_tmp / "release.zip",
                    progress=baseline_progress,
                )
                reporter(10, "extract customisation baseline")
                extract_distribution(archive, old_baseline_tmp / "baseline")
                old_baseline_dir = old_baseline_tmp / "baseline"

        def post_extract(context_dir: Path) -> None:
            if args.customisation_dir is None:
                return
            old_dir = old_baseline_dir if old_baseline_dir is not None else context_dir
            result = apply_customisations(args.customisation_dir, old_dir, context_dir)
            if result.conflicts:
                paths = ", ".join(conflict.path for conflict in result.conflicts)
                raise BuildError(f"customisation conflicts block the build: {paths}")

        last_build_report: tuple[int, str] | None = None

        def build_progress(percent: int, message: str) -> None:
            nonlocal last_build_report
            scaled = progress_base + percent * (100 - progress_base) // 100
            reporter(scaled, message)
            if last_build_report != (scaled, message):
                last_build_report = (scaled, message)
                log_event(
                    "progress",
                    command="build",
                    percent=scaled,
                    message=message,
                    resources=host_resources(),
                )

        provenance = build_artifact(
            application_type=application.type,
            organisation_id=configuration.organisation_id,
            project_id=configuration.project_id,
            version=application.version,
            upstream_url=release.archive_url,
            upstream_sha256=release.archive_sha256,
            base_image=lock.components.php.image.reference,
            shopstack_version=__version__,
            build_dir=build_dir,
            post_extract=post_extract,
            progress=build_progress,
        )
        reporter(99, "record build provenance")
        state_dir = StateStore(_state_dir(args)).save_provenance(
            configuration.organisation_id,
            configuration.project_id,
            provenance,
        )
        reporter(100, "build complete")
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1
    finally:
        reporter.finish()
        if temporary and build_dir is not None:
            shutil.rmtree(build_dir, ignore_errors=True)
        if old_baseline_tmp is not None:
            shutil.rmtree(old_baseline_tmp, ignore_errors=True)

    print(f"artifact: {provenance.artifact_image}")
    print(f"digest: {provenance.artifact_digest}")
    print(f"provenance recorded: {state_dir}")
    return 0


def _run_workspace(args: argparse.Namespace) -> int:
    try:
        loaded = _load_single(args.root, args.project_id)
        configuration = loaded.config
        lock = validate_lock_target(
            load_lock(args.lock),
            organisation_id=configuration.organisation_id,
            project_id=configuration.project_id,
            platform=args.platform,
        )
        catalog = load_compatibility_catalog()
        application = lock.components.application
        release = find_application_release(catalog.catalog, application.type, application.version)
        if release is None or release.archive_url is None or release.archive_sha256 is None:
            raise BuildError(
                f"application '{application.type}' version "
                f"'{application.version}' has no upstream distribution metadata"
            )

        workspace_dir = Path(args.workspace_dir)
        if workspace_dir.exists() and any(workspace_dir.iterdir()):
            raise CustomisationError(f"workspace directory is not empty: {workspace_dir}")

        with tempfile.TemporaryDirectory(prefix="shopstack-workspace-") as tmp:
            archive = retrieve_archive(
                release.archive_url,
                release.archive_sha256,
                Path(tmp) / "release.zip",
            )
            context = Path(tmp) / "context"
            extract_distribution(archive, context)
            workspace_dir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(context, workspace_dir, dirs_exist_ok=True)
            baseline_dir = workspace_dir / ".shopstack-baseline"
            shutil.copytree(context, baseline_dir, dirs_exist_ok=True)

        manifest = build_baseline_manifest(
            baseline_dir,
            application_type=application.type,
            application_version=application.version,
            upstream_sha256=release.archive_sha256,
        )
        write_baseline_manifest(workspace_dir, manifest)
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    print(f"workspace: {workspace_dir}")
    print(f"baseline: {application.type} {application.version} ({len(manifest.files)} files)")
    return 0


def _print_change_report(report: ChangeReport) -> None:
    if report.empty:
        print("no changes detected")
        return
    for rename in report.renames:
        print(f"  renamed  {rename.old_path} -> {rename.new_path}")
    for change in [*report.added, *report.modified, *report.deleted]:
        print(f"  {change.kind.value:<9} {change.path}")


def _run_changes(args: argparse.Namespace) -> int:
    try:
        workspace_dir = Path(args.workspace_dir)
        baseline = load_baseline_manifest(workspace_dir)
        report = detect_changes(workspace_dir, baseline)
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    _print_change_report(report)
    return 0


def _print_capture_proposal(
    proposal: CaptureProposal,
    renames: list[Rename],
) -> None:
    for rename in renames:
        print(f"  rename   {rename.old_path} -> {rename.new_path}")
    for item in proposal.included:
        print(f"  include  {item.classification.value:<9} {item.change.path}")
    for item in proposal.excluded:
        print(f"  exclude  {item.change.path:<40} ({item.reason})")


def _interactive_capture_confirm() -> Callable[[CaptureProposal], bool] | None:
    if not sys.stdin.isatty():
        return None

    def confirm(proposal: CaptureProposal) -> bool:
        sys.stderr.write(f"Capture {len(proposal.included)} change(s)? [y/N] ")
        sys.stderr.flush()
        answer = sys.stdin.readline().strip().lower()
        return answer in ("y", "yes")

    return confirm


def _print_git_status(customisation_dir: Path) -> None:
    if (customisation_dir / ".git").exists():
        result = subprocess.run(
            ["git", "-C", str(customisation_dir), "status", "--short"],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.stdout.strip():
            print("git status (review and commit):")
            print(result.stdout, end="")
        else:
            print("git status: clean")
    else:
        print("note: customisation directory is not a git repository; review and commit the diff")


def _run_capture(args: argparse.Namespace) -> int:
    try:
        workspace_dir = Path(args.workspace_dir)
        customisation_dir = Path(args.customisation_dir)
        baseline = load_baseline_manifest(workspace_dir)
        report = detect_changes(workspace_dir, baseline)
        changes = [*report.added, *report.modified, *report.deleted]
        proposal = build_proposal(changes)

        _print_capture_proposal(proposal, report.renames)
        require_capture_approval(
            proposal,
            auto_approve=args.approve,
            confirm=_interactive_capture_confirm(),
        )
        metadata = write_capture(
            proposal,
            report.renames,
            workspace_dir,
            customisation_dir,
            baseline,
        )
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    print(
        f"captured: {len(metadata.files)} file(s), "
        f"{len(metadata.patches)} patch(es), {len(metadata.deletions)} deletion(s)"
    )
    _print_git_status(customisation_dir)
    return 0


def _run_reconcile(args: argparse.Namespace) -> int:
    try:
        customisation_dir = Path(args.customisation_dir)
        old_baseline_dir = Path(args.old_baseline_dir)
        new_baseline_dir = Path(args.new_baseline_dir)
        metadata = load_customisation_metadata(customisation_dir)
        result = reconcile_customisations(
            metadata,
            customisation_dir / "patches",
            old_baseline_dir,
            new_baseline_dir,
        )
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    for path in result.applied:
        print(f"  applied  {path}")
    for conflict in result.conflicts:
        print(f"  conflict {conflict.path}")
        for label, lines in (
            ("base", conflict.base_lines),
            ("ours", conflict.ours_lines),
            ("theirs", conflict.theirs_lines),
        ):
            for line in lines:
                print(f"      {label}: {line.rstrip()}")
    print(
        f"reconcile: {'clean' if result.clean else 'conflicted'} "
        f"({len(result.applied)} applied, {len(result.conflicts)} conflicts)"
    )
    return 0 if result.clean else 1


_LETSENCRYPT_DIRECTORY = "https://acme-v02.api.letsencrypt.org/directory"


def _tls_project(args: argparse.Namespace, configuration: ResolvedConfiguration) -> str | None:
    domains = list(configuration.domains)
    tls_settings = configuration.settings.tls

    email = args.email or tls_settings.email
    if email is None:
        raise TlsError("ACME account email is required (set settings.tls.email or --email)")
    directory = args.directory or _LETSENCRYPT_DIRECTORY
    challenge = args.challenge or tls_settings.challenge

    state_dir = _state_dir(args)
    storage = CertificateStorage(
        state_dir / configuration.organisation_id / configuration.project_id / "tls"
    )

    def client_factory(account_key_pem: str) -> LetEncryptClient:
        return LetEncryptClient(
            directory,
            email,
            account_key_pem,
            verify_ssl=not getattr(args, "insecure", False),
        )

    def reload() -> None:
        if args.reload_command:
            subprocess.run(args.reload_command, shell=True, check=True)

    manager = CertificateManager(client_factory, storage, reload=reload)

    http01: Http01Solver | None = None
    dns01: Dns01Solver | None = None
    if challenge == "http-01":
        http01 = Http01Solver(args.webroot or Path(ACME_WEBROOT))
    elif challenge == "dns-01":
        if args.dns_file is None:
            raise TlsError("--dns-file is required for the file DNS provider")
        dns01 = Dns01Solver(FileDNSProvider(args.dns_file))

    if args.tls_command == "issue":
        state = manager.issue(domains, http01=http01, dns01=dns01)
        stage_tls_material(state_dir, configuration)
        return f"issued: {', '.join(domains)} (expires {state.not_after})"
    if args.tls_command == "renew":
        result = manager.renew(domains, http01=http01, dns01=dns01, force=args.force)
        if result is None:
            return "renew: not due"
        stage_tls_material(state_dir, configuration)
        return f"renewed: {', '.join(domains)} (expires {result.not_after})"

    status = manager.status()
    if not status.present:
        return "tls: no certificate issued"
    return (
        f"tls: {', '.join(status.domains)} expires {status.not_after} "
        f"({status.days_remaining} days)"
    )


def _run_tls(args: argparse.Namespace) -> int:
    try:
        if getattr(args, "all", False):
            if args.project_id is not None:
                raise TlsError("--all cannot be combined with --project")
            loaded = load_configuration(args.root)
            for item in loaded:
                if not item.config.settings.tls.enabled:
                    continue
                message = _tls_project(args, item.config)
                if message is not None:
                    print(f"{item.config.organisation_id}/{item.config.project_id}: {message}")
            return 0

        configuration = _load_single_config(args.root, args.project_id)
        message = _tls_project(args, configuration)
        if message is not None:
            print(message)
        return 0
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1


def _backup_engine(args: argparse.Namespace) -> ResticEngine:
    return ResticEngine(args.repository, restic_bin=args.restic_bin)


def _resolve_backup_destination(
    configuration: ResolvedConfiguration,
    destination_name: str,
) -> tuple[str, str]:
    for destination in configuration.settings.backup.destinations:
        if destination.name == destination_name:
            return destination_repository_url(destination), destination.name
    available = ", ".join(
        destination.name for destination in configuration.settings.backup.destinations
    )
    raise BackupError(
        f"backup destination '{destination_name}' is not configured; available: {available}"
    )


def _resolve_backup_repository(
    configuration: ResolvedConfiguration,
    args: argparse.Namespace,
) -> tuple[str, str | None]:
    if args.repository is not None and args.destination is not None:
        raise BackupError("--repository and --destination cannot be used together")
    if args.repository is not None:
        return str(args.repository), None

    destinations = configuration.settings.backup.destinations
    if not destinations:
        raise BackupError(
            "no backup destination is configured; pass --repository or configure "
            "settings.backup.destinations"
        )
    if args.destination is not None:
        return _resolve_backup_destination(configuration, args.destination)
    if len(destinations) == 1:
        destination = destinations[0]
        return destination_repository_url(destination), destination.name
    available = ", ".join(destination.name for destination in destinations)
    raise BackupError(
        f"multiple backup destinations are configured; select one with --destination "
        f"(available: {available})"
    )


def _resolve_backup_destinations(
    configuration: ResolvedConfiguration,
    args: argparse.Namespace,
) -> list[tuple[str, str | None]]:
    if args.repository is not None and args.destination is not None:
        raise BackupError("--repository and --destination cannot be used together")
    if args.repository is not None:
        return [(str(args.repository), None)]

    destinations = configuration.settings.backup.destinations
    if not destinations:
        raise BackupError(
            "no backup destination is configured; pass --repository or configure "
            "settings.backup.destinations"
        )
    if args.destination is not None:
        return [_resolve_backup_destination(configuration, args.destination)]
    return [
        (destination_repository_url(destination), destination.name) for destination in destinations
    ]


@contextmanager
def _project_backup_engine(
    args: argparse.Namespace,
    repository: str,
    loaded: LoadedConfiguration,
) -> Iterator[ResticEngine]:
    with project_backup_engine(
        repository,
        loaded,
        restic_bin=args.restic_bin,
    ) as engine:
        yield engine


@contextmanager
def _resolved_backup_engine(
    args: argparse.Namespace,
) -> Iterator[tuple[ResticEngine, str | None]]:
    """Yield an engine with project secrets and destination resolution when configured."""
    repository = getattr(args, "repository", None)
    destination = getattr(args, "destination", None)
    project_id = getattr(args, "project_id", None)
    root = Path(getattr(args, "root", Path(".")))
    use_project_context = project_id is not None or destination is not None or repository is None
    if not use_project_context:
        yield _backup_engine(args), None
        return
    loaded = _load_single(root, project_id)
    resolved_repository, destination_name = _resolve_backup_repository(loaded.config, args)
    with _project_backup_engine(args, resolved_repository, loaded) as engine:
        yield engine, destination_name


def _backup_paths(
    args: argparse.Namespace,
    configuration: ResolvedConfiguration,
    lock_path: Path,
    state_dir: Path,
) -> list[str]:
    paths = [str(lock_path)]
    if state_dir.exists():
        paths.append(str(state_dir))
    for candidate in (
        args.root / "global.toml",
        args.root / "organisation.toml",
        args.root / "projects" / configuration.project_id / "project.toml",
    ):
        if candidate.exists():
            paths.append(str(candidate))
    extra_paths = getattr(args, "paths", None)
    if extra_paths:
        paths.extend(str(path) for path in extra_paths)
    return paths


@contextmanager
def _backup_live_data(
    args: argparse.Namespace,
    loaded: LoadedConfiguration,
    configuration: ResolvedConfiguration,
    lock: DeploymentLock,
    state_dir: Path,
) -> Iterator[list[str]]:
    datasets = ["config", "lock", "state"]
    temp_compose: Path | None = None
    staging = state_dir / "backup" / "staging"
    store = StateStore(_state_dir(args))
    state = store.load(configuration.organisation_id, configuration.project_id)
    try:
        if state is not None:
            compose_text = store.load_compose(
                configuration.organisation_id,
                configuration.project_id,
            )
            if compose_text is None:
                raise BackupError("recorded compose file is missing; cannot collect live data")
            temp_compose = _write_temp_compose(compose_text)
            if staging.exists():
                shutil.rmtree(staging)
            staging.mkdir(parents=True)
            app_volumes = state.services["app"].volumes if "app" in state.services else []
            env_file = loaded.secret_file.path if loaded.secret_file is not None else None
            collector = LiveDataCollector(
                temp_compose,
                state.compose_project_name,
                env_file=env_file,
            )
            collector.collect(
                engine=lock.components.database.engine,
                app_volumes=app_volumes,
                destination_dir=staging,
            )
            datasets.extend(["database", "application-data"])
        yield datasets
    finally:
        if temp_compose is not None:
            temp_compose.unlink(missing_ok=True)
        shutil.rmtree(staging, ignore_errors=True)


def _create_backup_snapshot(
    args: argparse.Namespace,
    loaded: LoadedConfiguration,
    configuration: ResolvedConfiguration,
    lock: DeploymentLock,
    lock_path: Path,
    state_dir: Path,
    repository: str,
    manifest_filename: str,
    datasets: list[str],
) -> tuple[BackupManifest, Path]:
    project = f"{configuration.organisation_id}/{configuration.project_id}"
    components = {
        "application": (
            f"{lock.components.application.type} {lock.components.application.version}"
        ),
        "php": lock.components.php.version,
        "database": (f"{lock.components.database.engine} {lock.components.database.version}"),
        "web": f"{lock.components.web.server} {lock.components.web.version}",
    }
    with _project_backup_engine(args, repository, loaded) as engine:
        manifest = BackupService(engine).create(
            project=project,
            paths=_backup_paths(args, configuration, lock_path, state_dir),
            repository=repository,
            lock_sha256=lock_sha256(lock),
            config_revision=_detect_config_revision(args.root),
            components=components,
            datasets=datasets,
        )
    manifest_dir = state_dir / "backup"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / manifest_filename
    manifest_path.write_text(serialize_manifest(manifest), encoding="utf-8")
    return manifest, manifest_path


def _scheduled_moment(now_value: str | None, configuration: ResolvedConfiguration) -> datetime:
    if now_value is None:
        moment = datetime.now(UTC)
    else:
        text = now_value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError as exc:
            raise BackupError(f"invalid --now value '{now_value}': {exc}") from exc
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
    timezone_name = configuration.settings.backup.timezone
    if timezone_name is not None:
        return moment.astimezone(ZoneInfo(timezone_name))
    local_zone = datetime.now().astimezone().tzinfo or UTC
    return moment.astimezone(local_zone)


def _schedule_state_path(state_dir: Path) -> Path:
    return state_dir / "backup" / "schedule.json"


def _read_schedule_slot(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BackupError(f"cannot read backup schedule state {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise BackupError(f"invalid backup schedule state in {path}")
    value = data.get("last_slot")
    return str(value) if value is not None else None


def _write_schedule_slot(path: Path, slot: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps({"last_slot": slot}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def _run_backup_scheduled(args: argparse.Namespace) -> int:
    try:
        loaded_projects = load_configuration(args.root)
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    status = 0
    for item in loaded_projects:
        configuration = item.config
        backup_settings = configuration.settings.backup
        if not backup_settings.enabled:
            continue
        schedule = backup_settings.schedule
        if schedule is None:
            continue
        try:
            moment = _scheduled_moment(args.now, configuration)
            slot = due_slot(
                schedule,
                moment,
                window_minutes=args.window_minutes,
            )
        except (BackupError, ValueError) as exc:
            _print_error(exc)
            status = 1
            continue
        if slot is None and not args.force:
            continue
        effective_slot = slot if slot is not None else moment.replace(second=0, microsecond=0)
        slot_key = effective_slot.isoformat(timespec="minutes")
        state_dir = _state_dir(args) / configuration.organisation_id / configuration.project_id
        schedule_path = _schedule_state_path(state_dir)
        try:
            if not args.force and _read_schedule_slot(schedule_path) == slot_key:
                continue
            lock_path = args.root / "locks" / f"{configuration.project_id}.lock.json"
            if not lock_path.is_file():
                raise VersioningError(
                    f"lock file for project '{configuration.project_id}' not found at "
                    f"{lock_path}; resolve the project first"
                )
            lock = load_lock(lock_path)
            if (
                lock.project.organisation_id != configuration.organisation_id
                or lock.project.project_id != configuration.project_id
            ):
                raise VersioningError("lock does not match the selected project")
            destinations = backup_settings.destinations
            all_ok = True
            with _backup_live_data(args, item, configuration, lock, state_dir) as datasets:
                for destination in destinations:
                    manifest_filename = (
                        "backup-manifest.json"
                        if len(destinations) == 1
                        else f"backup-manifest-{destination.name}.json"
                    )
                    try:
                        manifest, _manifest_path = _create_backup_snapshot(
                            args,
                            item,
                            configuration,
                            lock,
                            lock_path,
                            state_dir,
                            destination_repository_url(destination),
                            manifest_filename,
                            datasets,
                        )
                        print(
                            f"scheduled backup: {configuration.organisation_id}/"
                            f"{configuration.project_id} -> {destination.name}: "
                            f"{manifest.snapshot_id}"
                        )
                    except _CLI_ERRORS as exc:
                        _print_error(exc)
                        status = 1
                        all_ok = False
            if all_ok:
                _write_schedule_slot(schedule_path, slot_key)
        except _CLI_ERRORS as exc:
            _print_error(exc)
            status = 1
    return status


def _run_backup(args: argparse.Namespace) -> int:
    try:
        if args.backup_command == "run-scheduled":
            return _run_backup_scheduled(args)
        if args.backup_command in ("init", "verify", "snapshots"):
            with _resolved_backup_engine(args) as (engine, destination_name):
                if args.backup_command == "init":
                    engine.init()
                    if destination_name is not None:
                        print(f"destination: {destination_name}")
                    print(f"initialized repository: {engine.repository}")
                    return 0
                if args.backup_command == "verify":
                    engine.check()
                    print("backup verified")
                    return 0
                snapshots = engine.snapshots()
                for snapshot in snapshots:
                    print(f"  {snapshot.id}  {snapshot.time}  {snapshot.hostname}")
                print(f"snapshots: {len(snapshots)}")
                return 0

        loaded = _load_single(args.root, args.project_id)
        configuration = loaded.config
        destinations = _resolve_backup_destinations(configuration, args)
        lock = load_lock(args.lock)
        if (lock.project.organisation_id, lock.project.project_id) != (
            configuration.organisation_id,
            configuration.project_id,
        ):
            raise VersioningError("lock does not match the selected project")

        state_dir = _state_dir(args) / configuration.organisation_id / configuration.project_id
        created: list[tuple[str | None, BackupManifest, Path]] = []
        status = 0
        with _backup_live_data(args, loaded, configuration, lock, state_dir) as datasets:
            for repository, destination_name in destinations:
                manifest_filename = (
                    "backup-manifest.json"
                    if len(destinations) == 1
                    else f"backup-manifest-{destination_name or 'repository'}.json"
                )
                try:
                    manifest, manifest_path = _create_backup_snapshot(
                        args,
                        loaded,
                        configuration,
                        lock,
                        args.lock,
                        state_dir,
                        repository,
                        manifest_filename,
                        datasets,
                    )
                except _CLI_ERRORS as exc:
                    _print_error(exc)
                    status = 1
                    continue
                created.append((destination_name, manifest, manifest_path))
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    for destination_name, manifest, manifest_path in created:
        if destination_name is not None:
            print(f"destination: {destination_name}")
        print(f"backup created: {manifest.snapshot_id}")
        print(f"datasets: {', '.join(manifest.datasets)}")
        print(f"manifest recorded: {manifest_path}")
    return status


def _print_restore_plan(plan: RestorePlan) -> None:
    print("restore plan:")
    print(f"  snapshot: {plan.snapshot_id} ({plan.snapshot_time})")
    print(f"  project: {plan.project}")
    print(f"  target: {plan.target}")
    for key, value in sorted(plan.components.items()):
        print(f"  component {key}: {value}")
    print(f"  destructive: {'yes' if plan.destructive else 'no'}")


def _interactive_restore_confirm() -> Callable[[RestorePlan], bool] | None:
    if not sys.stdin.isatty():
        return None

    def confirm(plan: RestorePlan) -> bool:
        sys.stderr.write("Restore is destructive. Proceed? [y/N] ")
        sys.stderr.flush()
        answer = sys.stdin.readline().strip().lower()
        return answer in ("y", "yes")

    return confirm


def _print_recovery_plan(plan: RecoveryPlan) -> None:
    print("live recovery plan:")
    print(f"  project: {plan.project}")
    print(f"  snapshot: {plan.snapshot_id}")
    print(f"  database: replace {plan.database_engine} data from {plan.database_dump}")
    print(f"  application volumes ({len(plan.volumes)}):")
    for item in plan.volumes:
        print(f"    {item.target} <- {item.archive} (volume {item.volume})")
    print("  application service: stopped during restore and started again")
    print(f"  destructive: {'yes' if plan.destructive else 'no'}")


def _interactive_recovery_confirm() -> Callable[[RecoveryPlan], bool] | None:
    if not sys.stdin.isatty():
        return None

    def confirm(plan: RecoveryPlan) -> bool:
        sys.stderr.write(
            "Replace the running shop database and application files with this backup? [y/N] "
        )
        sys.stderr.flush()
        answer = sys.stdin.readline().strip().lower()
        return answer in ("y", "yes")

    return confirm


def _apply_live_recovery(
    args: argparse.Namespace,
    manifest: BackupManifest | None,
    restored_target: Path,
) -> RecoveryPlan:
    if manifest is None:
        raise RestoreError(
            "--apply requires --manifest to verify the backup matches the running deployment"
        )
    loaded = _load_single(args.root, args.project_id)
    configuration = loaded.config
    project = f"{configuration.organisation_id}/{configuration.project_id}"
    if manifest.project != project:
        raise RestoreError(f"backup manifest belongs to '{manifest.project}', not '{project}'")
    lock_path = Path(args.root) / "locks" / f"{configuration.project_id}.lock.json"
    if not lock_path.is_file():
        raise RestoreError(f"deployment lock is missing: {lock_path}")
    lock = load_lock(lock_path)
    current_lock_sha = lock_sha256(lock)
    restored_locks = sorted(restored_target.rglob(f"{configuration.project_id}.lock.json"))
    restored_lock_sha: str | None = None
    if restored_locks:
        try:
            restored_lock = load_lock(restored_locks[0])
        except VersioningError as exc:
            raise RestoreError(f"restored snapshot lock is invalid: {exc}") from exc
        restored_lock_sha = lock_sha256(restored_lock)
    if restored_lock_sha is not None:
        if restored_lock_sha != current_lock_sha:
            raise RestoreError(
                "snapshot lock does not match the running deployment lock; "
                "refusing to restore data across versions"
            )
    elif manifest.lock_sha256 != current_lock_sha:
        raise RestoreError(
            "backup lock does not match the running deployment lock; "
            "refusing to restore data across versions"
        )
    store = StateStore(_state_dir(args))
    state = store.load(configuration.organisation_id, configuration.project_id)
    if state is None:
        raise RestoreError(
            f"no recorded deployment for {project}; deploy the preserved configuration first"
        )
    compose_text = store.load_compose(configuration.organisation_id, configuration.project_id)
    if compose_text is None:
        raise RestoreError("recorded compose file is missing; cannot recover the running shop")
    app_service = state.services.get("app")
    if app_service is None:
        raise RestoreError("recorded deployment has no application service")
    recovery_plan = build_recovery_plan(
        snapshot_id=args.snapshot,
        project=project,
        restored_target=restored_target,
        state=state,
        database_engine=lock.components.database.engine,
    )
    _print_recovery_plan(recovery_plan)
    compose_file = _write_temp_compose(compose_text)
    try:
        service = LiveRecoveryService(
            compose_file,
            state.compose_project_name,
            app_service.image,
            env_file=loaded.secret_file.path if loaded.secret_file is not None else None,
        )
        service.apply(
            recovery_plan,
            approve=args.approve,
            confirm=_interactive_recovery_confirm(),
        )
    finally:
        compose_file.unlink(missing_ok=True)
    return recovery_plan


def _run_restore(args: argparse.Namespace) -> int:
    recovery_plan: RecoveryPlan | None = None
    try:
        with _resolved_backup_engine(args) as (engine, _destination_name):
            service = RestoreService(engine)
            manifest = load_manifest(Path(args.manifest)) if args.manifest else None
            if args.apply and manifest is None:
                raise RestoreError(
                    "--apply requires --manifest to verify the backup matches the "
                    "running deployment"
                )
            plan = service.plan(args.snapshot, str(args.target), manifest=manifest)
            _print_restore_plan(plan)
            if args.apply:
                print("  apply to running shop: yes (database and application volumes)")
            provenance = service.restore(
                args.snapshot,
                str(args.target),
                manifest=manifest,
                approve=args.approve,
                confirm=_interactive_restore_confirm(),
            )
            if args.apply:
                recovery_plan = _apply_live_recovery(
                    args,
                    manifest,
                    Path(provenance.target),
                )
    except _CLI_ERRORS as exc:
        _print_error(exc)
        return 1

    print(
        f"restored: snapshot {provenance.snapshot_id} -> {provenance.target} "
        f"(verified={provenance.verified})"
    )
    if recovery_plan is not None:
        print(
            f"recovered: database and {len(recovery_plan.volumes)} application "
            f"volumes replaced from snapshot {recovery_plan.snapshot_id}"
        )
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Shopstack CLI and return the process exit code."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    log_argv = ["shopstack", *arguments]
    started = log_command_start(log_argv)
    log_event("cli.start", argv=arguments, resources=host_resources())
    try:
        code = _dispatch(argv)
    except BaseException as exc:
        log_command_finish(
            log_argv,
            1,
            started,
            error=f"{type(exc).__name__}: {exc}",
        )
        raise
    log_event("cli.finish", exit_code=code, resources=host_resources())
    log_command_finish(
        log_argv,
        code,
        started,
        error=None if code == 0 else f"exit code {code}",
    )
    return code


def _dispatch(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "version":
        print(f"shopstack {__version__}")
        return 0
    if args.command == "menu":
        return _run_menu(args)
    if args.command == "init":
        return _run_init(args)
    if args.command == "validate":
        return _run_validate(args)
    if args.command == "resolve":
        return _run_resolve(args)
    if args.command == "plan":
        return _run_plan(args)
    if args.command == "apply":
        return _run_apply(args)
    if args.command == "status":
        return _run_status(args)
    if args.command == "inspect":
        return _run_inspect(args)
    if args.command == "verify":
        return _run_verify(args)
    if args.command == "build":
        return _run_build(args)
    if args.command == "destroy":
        return _run_destroy(args)
    if args.command == "workspace":
        return _run_workspace(args)
    if args.command == "changes":
        return _run_changes(args)
    if args.command == "capture":
        return _run_capture(args)
    if args.command == "reconcile":
        return _run_reconcile(args)
    if args.command == "tls":
        return _run_tls(args)
    if args.command == "backup":
        return _run_backup(args)
    if args.command == "restore":
        return _run_restore(args)

    parser.error(f"unknown command: {args.command}")
    return 2

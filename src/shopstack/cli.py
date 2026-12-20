"""Command-line interface for Shopstack."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

from shopstack import __version__
from shopstack.config import ConfigurationError, ResolvedConfiguration, load_configuration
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
from shopstack.versioning import (
    VersioningError,
    load_compatibility_catalog,
    load_lock,
    load_lock_for_restore,
    resolve_lock,
    serialize_lock,
    validate_lock_target,
    write_lock,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level Shopstack argument parser."""
    parser = argparse.ArgumentParser(
        prog="shopstack",
        description="Declarative, reproducible infrastructure and application deployment.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("version", help="Show the Shopstack version.")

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

    return parser


def _print_configuration_error(exc: ConfigurationError) -> None:
    for diagnostic in exc.diagnostics:
        print(f"error: {diagnostic.format()}", file=sys.stderr)


def _print_versioning_error(exc: VersioningError) -> None:
    for message in exc.messages:
        print(f"error: {message}", file=sys.stderr)


def _print_infrastructure_error(exc: BaseException) -> None:
    if isinstance(exc, ConfigurationError):
        _print_configuration_error(exc)
    elif isinstance(exc, VersioningError):
        _print_versioning_error(exc)
    else:
        print(f"error: {exc}", file=sys.stderr)


def _load_single_config(root: Path, project_id: str | None) -> ResolvedConfiguration:
    loaded = load_configuration(root, project_id=project_id)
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

        if args.restore_lock is not None:
            if args.existing_lock is not None:
                raise VersioningError("--restore-lock and --existing-lock cannot be used together")
            lock = load_lock_for_restore(
                args.restore_lock,
                catalog,
                target_platform=args.platform,
                config=configuration,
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
        stack = render_stack(configuration, lock)
        compose_file = _write_compose_file(stack, args.compose_file)
        provider = DockerComposeProvider(compose_file, project_name=stack.compose_project_name)
        try:
            observed = provider.observe()
        finally:
            if args.compose_file is None:
                compose_file.unlink(missing_ok=True)
        plan = plan_stack(stack, observed)
    except (ConfigurationError, VersioningError, InfrastructureError) as exc:
        _print_infrastructure_error(exc)
        return 1

    _print_plan(stack, plan)
    return 1 if plan.has_unknown else 0


def _run_apply(args: argparse.Namespace) -> int:
    try:
        configuration = _load_single_config(args.root, args.project_id)
        lock = validate_lock_target(
            load_lock(args.lock),
            organisation_id=configuration.organisation_id,
            project_id=configuration.project_id,
            platform=args.platform,
        )
        stack = render_stack(configuration, lock)
        compose_file = _write_compose_file(stack, args.compose_file)
        provider = DockerComposeProvider(compose_file, project_name=stack.compose_project_name)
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
    except (ConfigurationError, VersioningError, InfrastructureError) as exc:
        _print_infrastructure_error(exc)
        return 1

    for result in results:
        print(f"applied: {result}")
    print("apply complete")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Shopstack CLI and return the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "version":
        print(f"shopstack {__version__}")
        return 0
    if args.command == "validate":
        return _run_validate(args)
    if args.command == "resolve":
        return _run_resolve(args)
    if args.command == "plan":
        return _run_plan(args)
    if args.command == "apply":
        return _run_apply(args)

    parser.error(f"unknown command: {args.command}")
    return 2

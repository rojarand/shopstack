"""Command-line interface for Shopstack."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from shopstack import __version__
from shopstack.config import ConfigurationError, load_configuration
from shopstack.versioning import (
    VersioningError,
    load_compatibility_catalog,
    load_lock,
    load_lock_for_restore,
    resolve_lock,
    serialize_lock,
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

    return parser


def _print_configuration_error(exc: ConfigurationError) -> None:
    for diagnostic in exc.diagnostics:
        print(f"error: {diagnostic.format()}", file=sys.stderr)


def _print_versioning_error(exc: VersioningError) -> None:
    for message in exc.messages:
        print(f"error: {message}", file=sys.stderr)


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
        loaded = load_configuration(args.root, project_id=args.project_id)
        if len(loaded) != 1:
            available = ", ".join(item.config.project_id for item in loaded)
            raise VersioningError(
                "resolve requires exactly one project; specify --project "
                f"(available projects: {available})"
            )
        configuration = loaded[0].config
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

    parser.error(f"unknown command: {args.command}")
    return 2

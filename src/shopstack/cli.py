"""Command-line interface for Shopstack."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from shopstack import __version__
from shopstack.config import ConfigurationError, load_configuration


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

    return parser


def _run_validate(args: argparse.Namespace) -> int:
    try:
        loaded = load_configuration(
            args.root,
            project_id=args.project_id,
            require_secrets=args.require_secrets,
        )
    except ConfigurationError as exc:
        for diagnostic in exc.diagnostics:
            print(f"error: {diagnostic.format()}", file=sys.stderr)
        return 1

    for item in loaded:
        print(f"valid: {item.config.organisation_id}/{item.config.project_id}")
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

    parser.error(f"unknown command: {args.command}")
    return 2

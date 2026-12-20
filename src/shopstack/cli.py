"""Command-line interface for Shopstack."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from shopstack import __version__


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level Shopstack argument parser."""
    parser = argparse.ArgumentParser(
        prog="shopstack",
        description="Declarative, reproducible infrastructure and application deployment.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("version", help="Show the Shopstack version.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Shopstack CLI and return the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command != "version":
        parser.error(f"unknown command: {args.command}")

    print(f"shopstack {__version__}")
    return 0

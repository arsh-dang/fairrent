"""`fairrent` command line. Prints to stdout/stderr; the MCP server never imports this module."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from fairrent.fetch import run
from fairrent.fetch.errors import SourceConfigError
from fairrent.fetch.sources import load_sources
from fairrent.fetch.store import Store
from fairrent.redact import Redactor, install_logging_redaction

DEFAULT_CONFIG = Path("config/sources.toml")
DEFAULT_DATA = Path("data")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fairrent")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="download the latest source files into quarantine")
    fetch.add_argument("--source", help="fetch only this source name")
    fetch.add_argument(
        "--load", action="store_true", help="load after a clean fetch (needs an adapter)"
    )
    fetch.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    fetch.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    return parser


def _fetch(args: argparse.Namespace) -> int:
    try:
        redactor = Redactor.from_env(os.environ)
    except ValueError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return SourceConfigError.exit_code
    restore = install_logging_redaction(redactor)
    try:
        return _fetch_with(args, redactor)
    finally:
        restore()


def _fetch_with(args: argparse.Namespace, redactor: Redactor) -> int:
    try:
        sources = load_sources(args.config)
    except SourceConfigError as exc:
        print(f"config error: {redactor.scrub(str(exc))}", file=sys.stderr)
        return exc.exit_code
    if args.source is not None:
        if args.source not in sources:
            print(f"unknown source: {args.source!r}; known: {', '.join(sources)}", file=sys.stderr)
            return SourceConfigError.exit_code
        sources = {args.source: sources[args.source]}
    results = run.fetch_sources(sources, Store(args.data_dir), today=date.today(), load=args.load)
    for result in results:
        print(
            redactor.scrub(
                f"{result.source}: {result.status} (exit {result.exit_code}) {result.message}"
            )
        )
    return run.exit_code(results)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if args.command == "fetch":
        return _fetch(args)
    return SourceConfigError.exit_code  # pragma: no cover - argparse requires a command


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

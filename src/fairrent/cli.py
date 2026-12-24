"""`fairrent` command line. Prints to stdout/stderr; the MCP server never imports this module."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

import psycopg

from fairrent import dbconfig, envfile
from fairrent.config import ConfigError
from fairrent.fetch import run
from fairrent.fetch.errors import FetchError, SourceConfigError
from fairrent.fetch.sources import load_sources
from fairrent.fetch.store import Store
from fairrent.loaders import geo, nsw_bond
from fairrent.loaders.nsw_bond import LoadError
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
    fetch.add_argument(
        "--backfill",
        type=int,
        choices=range(1, run.MAX_BACKFILL + 1),
        metavar="N",
        default=0,
        help="fetch the newest N monthly files (1-24), oldest first, instead of only the latest",
    )
    fetch.add_argument(
        "--reload",
        action="store_true",
        help="load the files already in raw/ again (needs --source; no network)",
    )
    fetch.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    fetch.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    manual = commands.add_parser(
        "import", help="import a file you obtained by hand for a manual source"
    )
    manual.add_argument("--source", required=True, help="a source with mode = manual")
    manual.add_argument("--file", required=True, type=Path, help="the .xlsx file to import")
    manual.add_argument(
        "--load", action="store_true", help="load after a clean import (needs an adapter)"
    )
    manual.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    manual.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    ask = commands.add_parser("ask", help="check one rent request; you approve the report")
    ask.add_argument("text", help="for example: 2-bed unit in postcode 2300, asking $520/week")
    ask.add_argument("--live", action="store_true", help="make real, throttled, recorded calls")
    ask.add_argument("--synthetic", action="store_true", help="confirm the request is synthetic")
    ask.add_argument("--approver", help="name stamped on an approved report")
    ask.add_argument("--recordings", type=Path, default=Path("evals/recordings"))
    migrate = commands.add_parser(
        "migrate", help="apply migrations and set the role passwords (local superuser)"
    )
    migrate.add_argument("--admin-user", required=True, help="the superuser role to connect as")
    migrate.add_argument(
        "--ask-admin-password",
        action="store_true",
        help="prompt for the admin password (otherwise trust, ~/.pgpass or PGPASSWORD apply)",
    )
    commands.add_parser("coverage", help="write the data figures the landing page shows")
    purge = commands.add_parser(
        "purge", help="delete runs and reports older than 30 days (a dry run without --apply)"
    )
    purge.add_argument("--apply", action="store_true", help="really delete (use this in cron)")
    serve = commands.add_parser("serve", help="run the HTTP API on 127.0.0.1 (ADR-0017)")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--live", action="store_true", help="make real, throttled model calls")
    front = commands.add_parser("web", help="run the frontend on 127.0.0.1 (ADR-0019)")
    front.add_argument("--port", type=int, default=3000)
    front.add_argument("--api-port", type=int, default=8000, help="where `fairrent serve` is")
    host = commands.add_parser(
        "hosted-setup", help="make the hosted database for public mode (ADR-0026)"
    )
    host.add_argument("--admin-user", required=True, help="the database owner (not a superuser)")
    commands.add_parser(
        "doctor", help="check the settings and database access; never prints a value"
    )
    return parser


def _with_redaction(
    args: argparse.Namespace, body: Callable[[argparse.Namespace, Redactor], int]
) -> int:
    try:
        redactor = Redactor.from_env(args.env)
    except ValueError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return SourceConfigError.exit_code
    restore = install_logging_redaction(redactor)
    try:
        return body(args, redactor)
    finally:
        restore()


def _loaders(args: argparse.Namespace) -> dict[str, run.Loader]:
    """Loaders by source name; only built (and only need DB settings) when --load is given."""
    if not args.load:
        return {}
    geography = geo.loader_from_env(args.env)
    return {
        "nsw_bonds": nsw_bond.loader_from_env(args.env),
        "abs_poa_2021": geography,
        "abs_sal_2021": geography,
    }


def _import_with(args: argparse.Namespace, redactor: Redactor) -> int:
    try:
        sources = load_sources(args.config)
        if args.source not in sources:
            print(f"unknown source: {args.source!r}; known: {', '.join(sources)}", file=sys.stderr)
            return SourceConfigError.exit_code
        result = run.import_file(
            sources[args.source],
            Store(args.data_dir),
            args.file,
            date.today(),
            load=args.load,
            loaders=_loaders(args),
        )
    except LoadError as exc:
        print(f"config error: {redactor.scrub(str(exc))}", file=sys.stderr)
        return SourceConfigError.exit_code
    except SourceConfigError as exc:
        print(f"config error: {redactor.scrub(str(exc))}", file=sys.stderr)
        return exc.exit_code
    except FetchError as exc:
        print(redactor.scrub(f"{args.source}: error (exit {exc.exit_code}) {exc}"), file=sys.stderr)
        return exc.exit_code
    print(
        redactor.scrub(
            f"{result.source}: {result.status} (exit {result.exit_code}) {result.message}"
        )
    )
    return result.exit_code


def _fetch(args: argparse.Namespace) -> int:
    return _with_redaction(args, _fetch_with)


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
    if args.reload and (args.source is None or args.backfill):
        print("--reload needs --source and cannot be combined with --backfill", file=sys.stderr)
        return run.EXIT_USAGE
    if args.reload:
        args.load = True  # a reload is a load
    try:
        loaders = _loaders(args)
    except LoadError as exc:
        print(f"config error: {redactor.scrub(str(exc))}", file=sys.stderr)
        return SourceConfigError.exit_code
    results = run.fetch_sources(
        sources,
        Store(args.data_dir),
        today=date.today(),
        load=args.load,
        loaders=loaders,
        backfill=args.backfill,
        reload=args.reload,
    )
    for result in results:
        print(
            redactor.scrub(
                f"{result.source}: {result.status} (exit {result.exit_code}) {result.message}"
            )
        )
    return run.exit_code(results)


def _purge_with(args: argparse.Namespace, redactor: Redactor) -> int:
    from fairrent import checkpoints

    try:
        result = checkpoints.PostgresStore.from_env(args.env).purge(apply=args.apply)
    except dbconfig.DbConfigError as exc:
        print(f"config error: {redactor.scrub(str(exc))}", file=sys.stderr)
        return SourceConfigError.exit_code
    except psycopg.Error as exc:  # the text can carry host or user: classify, never print it
        print(f"purge: FAILED, {dbconfig.classify_error(exc)}", file=sys.stderr)
        return 1
    days = checkpoints.RETENTION_DAYS
    if not args.apply:
        print(f"purge: dry run, {len(result.due)} run(s) older than {days} days; use --apply")
    else:
        print(
            f"purge: deleted {len(result.deleted)} run(s) older than {days} days, "
            f"skipped {len(result.busy)} busy"
        )
    for run_id in result.due:
        print(f"  {redactor.scrub(run_id)}")
    return 0


def _doctor() -> int:
    """Settings report from one read of the file. An unsafe file is reported, not fatal."""
    from fairrent import doctor

    seen = envfile.inspect(os.environ)
    keys = {k: doctor.KeyInfo(*v) for k, v in seen.keys.items()}
    return doctor.run_doctor(
        file_ok=seen.file_ok, file_state=seen.file_state, keys=keys, env=seen.merged, say=print
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if args.command == "doctor":
        return _doctor()
    try:
        args.env = envfile.load(os.environ)
    except envfile.EnvFileError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return SourceConfigError.exit_code
    if args.command == "migrate":
        from fairrent import migrate as migrate_module

        return migrate_module.run_migrate(
            args.env, admin_user=args.admin_user, ask_password=args.ask_admin_password, say=print
        )
    if args.command == "serve":
        from fairrent import api, public

        try:
            chosen = public.mode(os.environ)  # the real environment only, never the file (AC-125)
        except ConfigError as exc:
            print(f"config error: {exc}", file=sys.stderr)
            return 2
        if chosen == "public":
            try:
                held = envfile.contents()
            except envfile.EnvFileError as exc:  # names a line or a key, never a value
                print(f"config error: {exc}", file=sys.stderr)
                return 2
            from fairrent import public_api

            return public_api.serve(os.environ, port=args.port, live=args.live, from_file=held)

        return api.serve(args.env, port=args.port, live=args.live)
    if args.command == "hosted-setup":
        from fairrent import hosted

        # the real environment only: the settings file holds the local database's passwords
        return hosted.run_hosted_setup(os.environ, admin_user=args.admin_user, say=print)
    if args.command == "web":
        from fairrent import public, web

        try:
            chosen = public.mode(os.environ)  # AC-125
        except ConfigError as exc:
            print(f"config error: {exc}", file=sys.stderr)
            return 2
        if chosen == "public":
            try:
                held = envfile.contents()  # looked at to refuse, never to take a value (AC-126)
            except envfile.EnvFileError as exc:  # names a line or a key, never a value
                print(f"config error: {exc}", file=sys.stderr)
                return 2
            return web.run_web(os.environ, port=args.port, api_port=args.api_port, from_file=held)
        return web.run_web(args.env, port=args.port, api_port=args.api_port)
    if args.command == "coverage":
        from fairrent import coverage, db

        try:
            return coverage.write(db.tools_connector(args.env), say=print)
        except dbconfig.DbConfigError as exc:
            print(f"config error: {exc}", file=sys.stderr)
            return 2
        except psycopg.Error as exc:  # the text can carry host or user: classify, never print it
            print(f"coverage: FAILED, {dbconfig.classify_error(exc)}", file=sys.stderr)
            return 1
    if args.command == "purge":
        return _with_redaction(args, _purge_with)
    if args.command == "fetch":
        return _fetch(args)
    if args.command == "import":
        return _with_redaction(args, _import_with)
    if args.command == "ask":
        from fairrent import ask as ask_module

        return ask_module.run_ask(
            args.text,
            args.env,
            live=args.live,
            synthetic=args.synthetic,
            approver=args.approver,
            recordings=args.recordings,
        )
    return SourceConfigError.exit_code  # pragma: no cover - argparse requires a command


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

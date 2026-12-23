"""`fairrent hosted-setup`: make the hosted database for public mode (ADR-0026, AC-135).

Admin only and never imported by a running server. Unlike `migrate` it works against a remote host
(`verify-full`) with an admin that is not a superuser.
"""

from __future__ import annotations

import getpass
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from fairrent import dbconfig, migrate
from fairrent.redact import Redactor, install_logging_redaction

DIRECTORY = migrate.MIGRATIONS_DIR / "hosted"
ROLE_PASSWORD_VARS = {
    "fairrent_api": "FAIRRENT_API_PASSWORD",
    "fairrent_tools": "FAIRRENT_TOOLS_PASSWORD",
    "fairrent_purge": "FAIRRENT_PURGE_PASSWORD",
}


def apply_hosted(
    conn: psycopg.Connection[Any], env: Mapping[str, str], directory: Path = DIRECTORY
) -> list[str]:
    """Apply pending hosted files, set the role passwords, make the checkpoint tables."""
    passwords = migrate.role_passwords(env, ROLE_PASSWORD_VARS)  # before touching the database
    files = migrate.migration_files(directory)
    if not files:
        raise migrate.MigrationError(f"no hosted files found in {directory}")
    if not conn.autocommit:
        raise migrate.MigrationError("use an autocommit admin connection")
    row = conn.execute("SELECT pg_try_advisory_lock(%s)", (migrate.LOCK_KEY,)).fetchone()
    if row != (True,):
        raise migrate.MigrationError("another setup is running")
    previous = conn.row_factory
    try:
        applied = migrate.apply_files(conn, files, passwords, directory)
        conn.row_factory = dict_row  # what the library's setup reads
        conn.execute("SET search_path = checkpoints")
        try:
            PostgresSaver(conn).setup()
        finally:
            conn.execute("RESET search_path")
        return applied
    finally:
        conn.row_factory = previous
        conn.execute("SELECT pg_advisory_unlock(%s)", (migrate.LOCK_KEY,))


def run_hosted_setup(
    settings: Mapping[str, str],
    *,
    admin_user: str,
    say: Callable[[str], None],
    prompt: Callable[[str], str] = getpass.getpass,
    connect: Callable[..., Any] = psycopg.connect,
    directory: Path = DIRECTORY,
) -> int:
    """Exit 0 done, 2 refused or misconfigured, 1 failed. Output names versions and roles only."""
    try:
        redactor = Redactor.from_env(settings)
    except ValueError as exc:
        say(f"hosted-setup: refused: {exc}")
        return 2

    def out(message: str) -> None:
        say(redactor.scrub(message))

    restore = install_logging_redaction(redactor)
    try:
        try:
            migrate.role_passwords(settings, ROLE_PASSWORD_VARS)
            args = dbconfig.hosted_admin_args(settings, user=admin_user)
            try:
                typed = prompt("Admin password: ")
            except EOFError:
                out("hosted-setup: refused: no admin password was entered")
                return 2
            redactor.register(typed)
            if typed:
                args["password"] = typed
        except (migrate.MigrationError, dbconfig.DbConfigError) as exc:
            out(f"hosted-setup: refused: {exc}")
            return 2
        try:
            with connect(**args, connect_timeout=10, autocommit=True) as conn:
                applied = apply_hosted(conn, settings, directory)
        except migrate.MigrationError as exc:
            out(f"hosted-setup: FAILED, {exc}")
            return 1
        except psycopg.Error as exc:  # driver text can name host and user: classify only
            out(f"hosted-setup: FAILED, {exc.sqlstate or dbconfig.classify_error(exc)}")
            return 1
        out(f"applied: {', '.join(applied)}" if applied else "already up to date")
        out(f"passwords set: {', '.join(ROLE_PASSWORD_VARS)}")
        return 0
    finally:
        restore()

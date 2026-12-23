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
from psycopg import sql
from psycopg.rows import dict_row

from fairrent import dbconfig, migrate
from fairrent.redact import Redactor, install_logging_redaction

DIRECTORY = migrate.MIGRATIONS_DIR / "hosted"
ROLE_PASSWORD_VARS = {
    "fairrent_api": "FAIRRENT_API_PASSWORD",
    "fairrent_tools": "FAIRRENT_TOOLS_PASSWORD",
    "fairrent_purge": "FAIRRENT_PURGE_PASSWORD",
}


def plain_text_allowed(conn: Any) -> bool:
    """Whether the role passwords travel as plain text. A hosted service such as Neon takes nothing
    else, and they may only over `verify-full` TLS with a named root certificate. A local server
    gets the hash, as `migrate` sends it. Any other remote connection is refused."""
    if dbconfig.is_local(conn.info.host):
        return False
    used = conn.info.get_parameters()
    if not (
        conn.pgconn.ssl_in_use and used.get("sslmode") == "verify-full" and used.get("sslrootcert")
    ):
        raise migrate.MigrationError(
            "passwords are sent only over verify-full TLS with a root certificate"
        )
    return True


# What would put the statement, password included, in the server's log.
_QUIET = (
    ("log_statement", "none"),
    ("log_min_duration_statement", "-1"),
    ("log_min_duration_sample", "-1"),
    ("log_transaction_sample_rate", "0"),
)


def set_plain_passwords(conn: psycopg.Connection[Any], passwords: dict[str, str]) -> None:
    """`ALTER ROLE` with the password itself. Refused unless the server will not log it; nothing
    of the statement or the driver's words is kept in the error."""
    failure: migrate.MigrationError | None = None
    role_in_error = ""
    try:
        with conn.transaction():
            for name, value in _QUIET:
                try:  # only a superuser, or a role granted the setting, may change it
                    with conn.transaction():
                        conn.execute(
                            sql.SQL("SET LOCAL {} = {}").format(
                                sql.Identifier(name), sql.Literal(value)
                            )
                        )
                except psycopg.errors.InsufficientPrivilege:
                    pass
                row = conn.execute("SELECT current_setting(%s)", (name,)).fetchone()
                found = next(iter(row.values())) if isinstance(row, dict) else row and row[0]
                if found != value:
                    raise migrate.MigrationError(
                        f"the server would log the passwords: {name} must be {value}"
                    )
            for role, password in passwords.items():
                role_in_error = role
                conn.execute(
                    sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(password)
                    )
                )
    except psycopg.Error as exc:
        failure = migrate.MigrationError(
            f"setting the password for role {role_in_error} failed ({type(exc).__name__})"
        )
    if failure is not None:  # outside the except block: no cause or context to read it from
        raise failure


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
        plain = set_plain_passwords if plain_text_allowed(conn) else None
        applied = migrate.apply_files(conn, files, passwords, directory, plain)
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

"""Admin-only migration runner: apply the SQL migrations and set the three role passwords.

SPEC section 9. This is a CLI/admin step, never imported by the API or MCP processes (runtime
connections will live in db.py). Each runtime process gets only its own role's credentials.

Migrations in `migrations/NNN_name.sql` are applied in order, each in one transaction, and
recorded with a checksum of the file bytes. Rules: an applied file must still exist and be
unchanged; new files must sort after every applied one; numeric prefixes are unique; symlinks and
files that manage transactions or switch roles are refused. A session advisory lock stops two
runs from applying the same file.

Passwords come from the caller's mapping (normalised like the redactor does), never from SQL
files, and are sent as SCRAM verifiers computed client-side, so the plaintext never reaches the
server. The verifier is still a statement on the wire: run as a superuser, logging of statements
is switched off for that transaction; a non-superuser admin cannot do that, so keep
`log_statement` at `none` for the admin session. Errors from that step never include statement
text. Roles are created NOLOGIN and given LOGIN together with the password.
"""

from __future__ import annotations

import getpass
import hashlib
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from fairrent import checkpoints, dbconfig
from fairrent.dbconfig import MIN_DISTINCT_CHARACTERS, MIN_PASSWORD_LENGTH
from fairrent.redact import Redactor, install_logging_redaction, normalise_secret

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
LOCK_KEY = 7_461_234  # advisory lock so two concurrent runs cannot apply the same file
ROLE_PASSWORD_VARS = {
    "fairrent_loader": "FAIRRENT_LOADER_PASSWORD",
    "fairrent_tools": "FAIRRENT_TOOLS_PASSWORD",
    "fairrent_api": "FAIRRENT_API_PASSWORD",
}
FILE_PATTERN = re.compile(r"(\d{3})_[a-z0-9_]+\.sql")
FORBIDDEN_TEXT = re.compile(
    r"^\s*(begin|commit|rollback|end|start\s+transaction|set\s+role|set\s+session\s+authorization"
    r"|reset\s+role)\b",
    re.IGNORECASE | re.MULTILINE,
)

DOLLAR_QUOTED = re.compile(r"\$([A-Za-z_]*)\$.*?\$\1\$", re.DOTALL)

_BOOTSTRAP = """
CREATE SCHEMA IF NOT EXISTS migrations;
CREATE TABLE IF NOT EXISTS migrations.applied (
    version text PRIMARY KEY,
    checksum text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);
"""


class MigrationError(Exception):
    """A migration problem. Messages name files and variables, never secret values."""


class AdminRefused(MigrationError):
    """The admin session is not allowed to run migrations (nothing was changed)."""


def role_passwords(
    env: Mapping[str, str], variables: Mapping[str, str] = ROLE_PASSWORD_VARS
) -> dict[str, str]:
    found: dict[str, str] = {}
    problems = []
    for role, var in variables.items():
        value = normalise_secret(env.get(var, ""))
        if len(value) < MIN_PASSWORD_LENGTH:
            problems.append(f"{var} must be set to at least {MIN_PASSWORD_LENGTH} characters")
        elif len(set(value)) < MIN_DISTINCT_CHARACTERS or "\x00" in value:
            problems.append(f"{var} is too repetitive or contains a NUL byte")
        else:
            found[role] = value
    if len(set(found.values())) < len(found):
        problems.append("the three role passwords must differ from each other")
    if problems:
        raise MigrationError("; ".join(problems))
    return found


def migration_files(directory: Path) -> list[tuple[Path, bytes]]:
    """Valid migration files with their bytes. Refuses odd names, symlinks and duplicates."""
    found: list[tuple[Path, bytes]] = []
    prefixes: set[str] = set()
    for path in sorted(directory.glob("*.sql")):
        match = FILE_PATTERN.fullmatch(path.name)
        if not match:
            raise MigrationError(f"{path.name}: migration files must be named NNN_name.sql")
        if path.is_symlink() or not path.is_file():
            raise MigrationError(f"{path.name}: must be a regular file, not a link")
        if match.group(1) in prefixes:
            raise MigrationError(f"{path.name}: duplicate number {match.group(1)}")
        prefixes.add(match.group(1))
        raw = path.read_bytes()
        # Best effort: ignore dollar-quoted bodies (DO blocks legitimately use BEGIN/END).
        if FORBIDDEN_TEXT.search(DOLLAR_QUOTED.sub("", raw.decode("utf-8"))):
            raise MigrationError(f"{path.name}: must not manage transactions or switch roles")
        found.append((path, raw))
    return found


def apply_migrations(
    conn: psycopg.Connection[Any],
    env: Mapping[str, str],
    directory: Path = MIGRATIONS_DIR,
) -> list[str]:
    """Apply pending migrations, then (re)set role passwords. Returns the versions applied now."""
    passwords = role_passwords(env)  # fail before touching the database
    files = migration_files(directory)
    if not files:
        raise MigrationError(f"no migration files found in {directory}")
    if not conn.autocommit:
        raise MigrationError("use an autocommit admin connection")
    if conn.execute("SHOW is_superuser").fetchone() != ("on",):
        raise AdminRefused("the admin session must be a superuser (ADR-0013)")
    row = conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()
    if row != (True,):
        raise MigrationError("another migrate is running")
    try:
        return apply_files(conn, files, passwords, directory)
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))


def apply_files(
    conn: psycopg.Connection[Any],
    files: list[tuple[Path, bytes]],
    passwords: dict[str, str],
    directory: Path,
    set_passwords: Callable[[psycopg.Connection[Any], dict[str, str]], None] | None = None,
) -> list[str]:
    with conn.transaction():
        conn.execute(_BOOTSTRAP)
        done = dict(conn.execute("SELECT version, checksum FROM migrations.applied").fetchall())
    names = {path.stem for path, _ in files}
    missing = sorted(set(done) - names)
    if missing:
        raise MigrationError(f"applied migration file(s) missing: {', '.join(missing)}")
    highest = max(done, default="")
    applied_now: list[str] = []
    for path, raw in files:
        checksum = hashlib.sha256(raw).hexdigest()
        if path.stem in done:
            if done[path.stem] != checksum:
                raise MigrationError(
                    f"{path.name} was already applied but has changed; add a new migration instead"
                )
            continue
        if path.stem < highest:
            raise MigrationError(f"{path.name} sorts before an applied migration; renumber it")
        with conn.transaction():
            conn.execute(raw.decode("utf-8"))  # repo file text
            conn.execute(
                "INSERT INTO migrations.applied (version, checksum) VALUES (%s, %s)",
                (path.stem, checksum),
            )
        applied_now.append(path.stem)
    if _postgis_setup(conn, directory):
        applied_now.append("geo/postgis_setup")
    (set_passwords or _set_passwords)(conn, passwords)
    return applied_now


def _has_postgis(conn: Any) -> bool:
    try:
        row = conn.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'postgis'")
        return bool(row.fetchone())
    except Exception:  # noqa: BLE001 - a note only; never fail a finished migrate over it
        return True


def _postgis_setup(conn: psycopg.Connection[Any], directory: Path) -> bool:
    """Run migrations/geo/postgis_setup.sql (idempotent) when the server has PostGIS (ADR-0014).

    It sits beside the numbered migrations, not in them: only a PostGIS server can run it, and the
    numbered ones must work anywhere. A server without PostGIS skips it; the geography load then
    fails with a clear message and nothing else is affected.
    """
    path = directory / "geo" / "postgis_setup.sql"
    if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
        return False
    available = conn.execute(
        "SELECT 1 FROM pg_available_extensions WHERE name = 'postgis'"
    ).fetchone()
    if available is None:
        return False
    placed = conn.execute(
        "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
        "WHERE e.extname = 'postgis'"
    ).fetchone()
    if placed is not None and placed[0] != "geo":
        raise MigrationError(
            f"PostGIS is installed in schema {placed[0]}; ADR-0014 needs it in schema geo only. "
            "Drop that extension (and any that depend on it) from this database and run again"
        )
    with conn.transaction():
        conn.execute(path.read_bytes().decode("utf-8"))  # repo file text
    return True


def _set_passwords(conn: psycopg.Connection[Any], passwords: dict[str, str]) -> None:
    role_in_error = ""
    failure: MigrationError | None = None
    try:
        with conn.transaction():
            if conn.execute("SHOW is_superuser").fetchone() == ("on",):
                conn.execute("SET LOCAL log_statement = 'none'")
                conn.execute("SET LOCAL log_min_error_statement = 'panic'")
                conn.execute("SET LOCAL log_min_duration_statement = -1")
                conn.execute("SET LOCAL log_statement_sample_rate = 0")
                conn.execute("SET LOCAL log_min_duration_sample = -1")
            for role, password in passwords.items():
                role_in_error = role
                verifier = conn.pgconn.encrypt_password(
                    password.encode(), role.encode(), b"scram-sha-256"
                ).decode()
                conn.execute(
                    sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(verifier)
                    )
                )
    except psycopg.Error as exc:
        failure = MigrationError(
            f"setting the password for role {role_in_error} failed ({type(exc).__name__})"
        )
    if failure is not None:
        # Raised outside the except block: no cause or context, so the statement (which carries
        # the verifier) cannot be reached from the exception.
        raise failure


def run_migrate(
    settings: Mapping[str, str],
    *,
    admin_user: str,
    say: Callable[[str], None],
    ask_password: bool = False,
    prompt: Callable[[str], str] = getpass.getpass,
    connect: Callable[..., Any] = psycopg.connect,
    directory: Path = MIGRATIONS_DIR,
) -> int:
    """`fairrent migrate` (SPEC AC-67, ADR-0013). Exit 0 done, 2 refused or misconfigured, 1 failed.

    The role passwords are checked and the connection arguments built before any connection. The
    admin credential is only what libpq finds itself or what is typed at the prompt (which is
    added to the redactor). Output names versions and roles, never a value or driver text.
    """
    try:
        redactor = Redactor.from_env(settings)  # the role passwords are never printed either
    except ValueError as exc:
        say(f"migrate: refused: {exc}")
        return 2

    def out(message: str) -> None:
        say(redactor.scrub(message))

    restore = install_logging_redaction(redactor)
    try:
        return _run(settings, admin_user, ask_password, prompt, connect, directory, redactor, out)
    finally:
        restore()


def _run(
    settings: Mapping[str, str],
    admin_user: str,
    ask_password: bool,
    prompt: Callable[[str], str],
    connect: Callable[..., Any],
    directory: Path,
    redactor: Redactor,
    out: Callable[[str], None],
) -> int:

    try:
        passwords = role_passwords(settings)  # fail before touching the database
        args = dbconfig.admin_args(settings, user=admin_user)
        if ask_password:
            try:
                typed = prompt("Admin password: ")
            except EOFError:
                out("migrate: refused: no admin password was entered")
                return 2
            redactor.register(typed)
            if typed:
                args["password"] = typed
    except (MigrationError, dbconfig.DbConfigError) as exc:
        out(f"migrate: refused: {exc}")
        return 2
    try:
        conn = connect(**args, connect_timeout=5, autocommit=True)
    except psycopg.Error as exc:  # the text can carry host or user: classify, never print it
        out(f"migrate: FAILED, {dbconfig.classify_error(exc)}")
        return 1
    except (UnicodeError, ValueError):
        out("migrate: FAILED, a setting has characters the driver cannot send")
        return 1
    with conn:
        try:
            applied = apply_migrations(conn, settings, directory)
        except AdminRefused as exc:
            out(f"migrate: refused: {exc}")
            return 2
        except MigrationError as exc:
            out(f"migrate: FAILED, {exc}")
            return 1
        except psycopg.Error as exc:
            out(f"migrate: FAILED, database error {exc.sqlstate or type(exc).__name__}")
            return 1
        if (directory / "geo" / "postgis_setup.sql").is_file() and not _has_postgis(conn):
            out("note: PostGIS is not available on this server; the geography load is disabled")
    out(f"applied: {', '.join(applied)}" if applied else "already up to date")
    out(f"passwords set: {', '.join(passwords)}")
    # the checkpoint library's own tables, made by the role that owns their schema (ADR-0016)
    try:
        checkpoints.PostgresStore.from_env(settings).setup()
    except (checkpoints.SetupBusy, dbconfig.DbConfigError) as exc:
        out(f"migrate: FAILED, {exc}")
        return 1
    except psycopg.Error as exc:
        out(f"migrate: FAILED, checkpoint setup, {dbconfig.classify_error(exc)}")
        return 1
    return 0

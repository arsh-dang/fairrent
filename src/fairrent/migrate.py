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

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from fairrent.dbconfig import MIN_DISTINCT_CHARACTERS, MIN_PASSWORD_LENGTH
from fairrent.redact import normalise_secret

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


def _passwords(env: Mapping[str, str]) -> dict[str, str]:
    found: dict[str, str] = {}
    problems = []
    for role, var in ROLE_PASSWORD_VARS.items():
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


def _files(directory: Path) -> list[tuple[Path, bytes]]:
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
    passwords = _passwords(env)  # fail before touching the database
    files = _files(directory)
    if not files:
        raise MigrationError(f"no migration files found in {directory}")
    if not conn.autocommit:
        raise MigrationError("use an autocommit admin connection")
    conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
    try:
        return _apply(conn, files, passwords)
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))


def _apply(
    conn: psycopg.Connection[Any], files: list[tuple[Path, bytes]], passwords: dict[str, str]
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
    _set_passwords(conn, passwords)
    return applied_now


def _set_passwords(conn: psycopg.Connection[Any], passwords: dict[str, str]) -> None:
    role_in_error = ""
    failure: MigrationError | None = None
    try:
        with conn.transaction():
            if conn.execute("SHOW is_superuser").fetchone() == ("on",):
                conn.execute("SET LOCAL log_statement = 'none'")
                conn.execute("SET LOCAL log_min_error_statement = 'panic'")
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

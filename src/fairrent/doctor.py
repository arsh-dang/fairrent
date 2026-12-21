"""`fairrent doctor`: say what is wrong with the settings without ever printing a value.

It prints, per allowed key, absent / empty / ok / too short (and where it came from), whether the
settings file passed its mode and owner checks, and whether each database role can connect. The
person runs it and pastes the output; nobody has to open the file. Only `cli.py` calls this; it
receives plain data and never imports the settings-file module.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

import psycopg

from fairrent import dbconfig

PASSWORD_KEYS = (
    "FAIRRENT_LOADER_PASSWORD",
    "FAIRRENT_TOOLS_PASSWORD",
    "FAIRRENT_API_PASSWORD",
)
REQUIRED_KEYS = ("MODEL_NAME", "FAIRRENT_DB_HOST", *PASSWORD_KEYS)
ROLES = (
    ("fairrent_loader", "FAIRRENT_LOADER_PASSWORD"),
    ("fairrent_tools", "FAIRRENT_TOOLS_PASSWORD"),
    ("fairrent_api", "FAIRRENT_API_PASSWORD"),
)
CONNECT_TIMEOUT_SECONDS = 3
AUTH_FAILED = {"28P01", "28000"}


class KeyInfo(NamedTuple):
    origin: str  # "environment", "file" or "-"
    length: int | None  # None when the key is absent
    distinct: int  # distinct characters, never the characters


def key_status(key: str, info: KeyInfo) -> str:
    """absent / empty / too short / too few distinct characters / ok."""
    if info.length is None:
        return "absent"
    if info.length == 0:
        return "empty"
    if key in PASSWORD_KEYS:
        return dbconfig.password_problem(info.length, info.distinct) or "ok"
    return "ok"


def _database(
    env: Mapping[str, str],
    connect: Callable[..., Any],
    say: Callable[[str], None],
) -> bool:
    all_ok = True
    tls_note_printed = False
    for role, credential in ROLES:
        try:
            args = dbconfig.connection_args(env, role=role, credential_var=credential)
        except dbconfig.DbConfigError as exc:  # names a setting, never a value
            say(f"postgres {role}: not configured ({exc})")
            all_ok = False
            continue
        if args.get("sslmode") == "disable" and not tls_note_printed:
            say("TLS off: allowed for loopback only")
            say(
                "  (an SSH tunnel is encrypted; a plain port forward to a remote server "
                "is not loopback)"
            )
            tls_note_printed = True
        try:
            with connect(
                **args,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
                options=f"-c statement_timeout={CONNECT_TIMEOUT_SECONDS * 1000}",
            ) as conn:
                conn.execute("SELECT 1")
        except psycopg.Error as exc:  # the text can carry host or user: classify, never print it
            code = getattr(exc, "sqlstate", None)
            if code in AUTH_FAILED:
                reason = "the server rejected the role or its password"
            elif code == "3D000":
                reason = "the database does not exist"
            else:
                reason = "cannot reach the server (not running, wrong host or port, or TLS)"
            say(f"postgres {role}: FAILED, {reason}")
            all_ok = False
            continue
        except (UnicodeError, ValueError):  # a setting the driver cannot encode; no text printed
            say(f"postgres {role}: FAILED, a setting has characters the driver cannot send")
            all_ok = False
            continue
        say(f"postgres {role}: connected")
    return all_ok


def run_doctor(
    *,
    file_ok: bool,
    file_state: str,
    keys: Mapping[str, KeyInfo],
    env: Mapping[str, str],
    say: Callable[[str], None],
    connect: Callable[..., Any] | None = None,
) -> int:
    """Print the report. Exit 0 when everything the live run needs is in place, else 1."""
    say(f"settings file: {file_state}")
    healthy = file_ok
    for key in sorted(keys):
        info = keys[key]
        status = key_status(key, info)
        origin = "" if info.origin == "-" else f" (from {info.origin})"
        say(f"{key}: {status}{origin}")
        if key in REQUIRED_KEYS and status != "ok":
            healthy = False
    if not _database(env, connect or psycopg.connect, say):
        healthy = False
    say("doctor: all good" if healthy else "doctor: something needs fixing (see above)")
    return 0 if healthy else 1

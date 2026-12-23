"""Connection settings for one database role, read from the environment (SPEC 9 and 5.6).

One place owns the host, port, name and TLS rules so the loader and the MCP server cannot drift.
Each process passes only its own role and password variable; passwords are never logged.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import psycopg

# Role password rules, shared by the migration step and `fairrent doctor`.
MIN_PASSWORD_LENGTH = 16
MIN_DISTINCT_CHARACTERS = 6


def password_problem(length: int, distinct: int) -> str | None:
    """What is wrong with a role password of this length and variety, or None. Never the value."""
    if length < MIN_PASSWORD_LENGTH:
        return f"too short (needs at least {MIN_PASSWORD_LENGTH} characters)"
    if distinct < MIN_DISTINCT_CHARACTERS:
        return f"too few distinct characters (needs at least {MIN_DISTINCT_CHARACTERS})"
    return None


# The settings the MCP data server (and only it) is given; the agent passes just these to the child.
TOOLS_ENV = (
    "FAIRRENT_DB_HOST",
    "FAIRRENT_DB_PORT",
    "FAIRRENT_DB_NAME",
    "FAIRRENT_DB_SSLMODE",
    "FAIRRENT_DB_SSLROOTCERT",
    "FAIRRENT_TOOLS_PASSWORD",
)
ALLOWED_SSLMODES = ("require", "verify-ca", "verify-full")
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# TLS may be switched off (sslmode=disable) only for these exact strings or a socket path
# (DECISION K9, ADR-0012). No DNS: a name that resolves to loopback is not loopback. With TLS off
# the connection is pinned to the literal IP, so `localhost` is never looked up.
LOOPBACK_IP = {"localhost": "127.0.0.1", "127.0.0.1": "127.0.0.1", "::1": "::1"}
# libpq reads these from the real environment and can send a "local" connection elsewhere.
REDIRECT_VARIABLES = ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE")


class DbConfigError(Exception):
    """A setting is missing or invalid. The message names the variable, never its value."""


def _base_args(env: Mapping[str, str], credential_var: str | None) -> dict[str, Any]:
    host = env.get("FAIRRENT_DB_HOST", "").strip()
    if not host:
        raise DbConfigError("FAIRRENT_DB_HOST is not set")
    password = ""
    if credential_var is not None:
        password = env.get(credential_var, "")
        if not password:
            raise DbConfigError(f"{credential_var} is not set")
    port_text = env.get("FAIRRENT_DB_PORT", "5432").strip()
    if not (port_text.isascii() and port_text.isdigit() and 0 < int(port_text) < 65536):
        raise DbConfigError("FAIRRENT_DB_PORT must be a port number")
    if "," in host:
        raise DbConfigError("FAIRRENT_DB_HOST must be a single host")
    args: dict[str, Any] = {
        "host": host,
        "port": int(port_text),
        "dbname": env.get("FAIRRENT_DB_NAME", "fairrent").strip() or "fairrent",
    }
    if credential_var is not None:
        args["password"] = password
    return args


def is_local(host: str) -> bool:
    return host.startswith("/") or host in LOCAL_HOSTS


def _apply_tls(env: Mapping[str, str], args: dict[str, Any]) -> dict[str, Any]:
    """The one host and TLS rule (SPEC 5.6, ADR-0012). Adds sslmode and hostaddr to `args`."""
    host = args["host"]
    local = is_local(host)
    sslmode = env.get("FAIRRENT_DB_SSLMODE", "").strip()
    if sslmode == "disable":
        if not local:
            raise DbConfigError(
                "FAIRRENT_DB_SSLMODE=disable is allowed only when FAIRRENT_DB_HOST is exactly "
                "127.0.0.1, ::1, localhost or a socket path"
            )
        for variable in REDIRECT_VARIABLES:
            if env.get(variable, "").strip():
                raise DbConfigError(
                    f"{variable} must not be set when FAIRRENT_DB_SSLMODE=disable "
                    "(it can redirect the connection to another server)"
                )
        if host in LOOPBACK_IP:
            args["hostaddr"] = LOOPBACK_IP[host]
        args["sslmode"] = "disable"
        return args
    if sslmode and sslmode not in ALLOWED_SSLMODES:
        raise DbConfigError(
            f"FAIRRENT_DB_SSLMODE must be one of {', '.join(ALLOWED_SSLMODES)} "
            "(or disable, for a loopback host only)"
        )
    if not local and sslmode not in ("", "verify-full"):
        # require/verify-ca do not check the host name: a forged server could feed us rent rows
        raise DbConfigError(
            "a remote database host needs FAIRRENT_DB_SSLMODE=verify-full (or unset)"
        )
    if sslmode or not local:
        args["sslmode"] = sslmode or "verify-full"
    if not local and (root := env.get("FAIRRENT_DB_SSLROOTCERT", "").strip()):
        args["sslrootcert"] = root  # `system`, or a CA file the data-tool child can read too
    return args


def connection_args(env: Mapping[str, str], *, role: str, credential_var: str) -> dict[str, Any]:
    args = _base_args(env, credential_var)
    args["user"] = role
    return _apply_tls(env, args)


# libpq reads these from the real environment; the admin connection refuses all of them.
ADMIN_REFUSED_VARIABLES = (*REDIRECT_VARIABLES, "PGOPTIONS")
MAX_ROLE_NAME_LENGTH = 63


def _admin_name(user: str) -> str:
    user = user.strip()
    if not user or len(user) > MAX_ROLE_NAME_LENGTH or "\x00" in user:
        raise DbConfigError("--admin-user must name the admin role (1 to 63 characters)")
    return user


def _refuse_redirects(env: Mapping[str, str]) -> None:
    for variable in ADMIN_REFUSED_VARIABLES:
        if env.get(variable, "").strip():
            raise DbConfigError(
                f"{variable} must not be set for the admin connection "
                "(it can redirect or change the connection)"
            )


def admin_args(env: Mapping[str, str], *, user: str, password: str | None = None) -> dict[str, Any]:
    """Connection arguments for `fairrent migrate` (DECISION K10, ADR-0013).

    Same host, port, name and TLS rule as every role, but stricter: only literal loopback or a
    socket path; the redirect variables and PGOPTIONS are refused in every mode; an unset mode is
    sent as `prefer` so PGSSLMODE cannot leak in; loopback names are pinned to the literal IP.
    The password is only what the person typed at the prompt. Otherwise libpq's own sources
    (trust, ~/.pgpass, PGPASSWORD) apply. Nothing admin-related is read from the settings file.
    """
    user = _admin_name(user)
    args = _base_args(env, None)
    if not is_local(args["host"]):
        raise DbConfigError(
            "the admin connection is allowed only when FAIRRENT_DB_HOST is exactly 127.0.0.1, "
            "::1, localhost or a socket path (a loopback host, never a remote one)"
        )
    _refuse_redirects(env)
    args["user"] = user
    if password:
        args["password"] = password
    _apply_tls(env, args)
    args.setdefault("sslmode", "prefer")
    # never send the admin password in the clear or as an MD5 hash to a server that asks for it
    # (libpq 16 or later); trust, scram and peer still work
    args["require_auth"] = "!password,!md5"
    if args["host"] in LOOPBACK_IP:
        args["hostaddr"] = LOOPBACK_IP[args["host"]]
    return args


def hosted_admin_args(env: Mapping[str, str], *, user: str) -> dict[str, Any]:
    """Connection arguments for `fairrent hosted-setup` (ADR-0026): the admin rules, except that
    the host may be remote, then only over `verify-full` with a named root certificate."""
    args = _base_args(env, None)
    if is_local(args["host"]):
        return admin_args(env, user=user)
    user = _admin_name(user)
    _refuse_redirects(env)
    if "-pooler" in args["host"]:
        raise DbConfigError("FAIRRENT_DB_HOST must be the direct host, not a pooler")
    if not env.get("FAIRRENT_DB_SSLROOTCERT", "").strip():
        raise DbConfigError("FAIRRENT_DB_SSLROOTCERT is not set (use `system` or a CA file)")
    args["user"] = user
    _apply_tls(env, args)
    args["require_auth"] = "!password,!md5"
    return args


# psycopg gives no SQLSTATE for failures while connecting, so the driver text is matched against
# fixed phrases (libpq, English). Quoted parts (role, database, host, socket path) are cut out
# first so a name like "ssl_admin" cannot change the label. The text itself is never printed.
_QUOTED = re.compile(r'"[^"]*"')
_PHRASES: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    # (label, needles, all_needles_required)
    ("authentication failed", ("authentication failed",), False),
    ("database missing", ("database", "does not exist"), True),
    ("role missing", ("role", "does not exist"), True),
    ("role missing", ("not permitted to log in",), False),
    (
        "TLS mismatch",
        (
            "server does not support ssl",
            "ssl is required",
            "ssl error",
            "ssl connection",
            "sslmode",
            "no encryption",
            "ssl encryption",
            "certificate",
            "tlsv",
            " tls ",
        ),
        False,
    ),
    ("authentication failed", ("no pg_hba.conf entry",), False),
    (
        "server unreachable",
        (
            "connection refused",
            "timeout expired",
            "timed out",
            "could not translate host name",
            "name or service not known",
            "no route to host",
            "network is unreachable",
            "is the server running",
            "could not connect",
        ),
        False,
    ),
)
_SQLSTATES = {"28P01": "authentication failed", "3D000": "database missing"}


def classify_error(exc: psycopg.Error) -> str:
    """One label for a connection failure: SQLSTATE first, then fixed phrases; never the text."""
    state = getattr(exc, "sqlstate", None)
    if state in _SQLSTATES:
        return _SQLSTATES[state]
    text = " ".join(_QUOTED.sub("", str(exc)).lower().split())
    for label, needles, every in _PHRASES:
        if (all if every else any)(n in text for n in needles):
            return label
    return "reason not recognised"

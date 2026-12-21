"""Connection settings for one database role, read from the environment (SPEC 9 and 5.6).

One place owns the host, port, name and TLS rules so the loader and the MCP server cannot drift.
Each process passes only its own role and password variable; passwords are never logged.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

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


def connection_args(env: Mapping[str, str], *, role: str, credential_var: str) -> dict[str, Any]:
    host = env.get("FAIRRENT_DB_HOST", "").strip()
    if not host:
        raise DbConfigError("FAIRRENT_DB_HOST is not set")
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
        "user": role,
        "password": password,
    }
    local = host.startswith("/") or host in LOCAL_HOSTS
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
    return args

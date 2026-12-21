"""Runtime connections for the MCP server: only the SELECT-only `fairrent_tools` role."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import psycopg

from fairrent import dbconfig

TOOLS_ROLE = "fairrent_tools"
TOOLS_ENV = (
    "FAIRRENT_DB_HOST",
    "FAIRRENT_DB_PORT",
    "FAIRRENT_DB_NAME",
    "FAIRRENT_DB_SSLMODE",
    "FAIRRENT_TOOLS_PASSWORD",
)


def tools_connector(env: Mapping[str, str]) -> Callable[[], psycopg.Connection[Any]]:
    """Validate the settings now (fail at startup) and return a function that opens a connection.

    Raises `DbConfigError`. The role's own statement and lock timeouts apply (SPEC 9).
    """
    args = dbconfig.connection_args(env, role=TOOLS_ROLE, credential_var="FAIRRENT_TOOLS_PASSWORD")

    def connect() -> psycopg.Connection[Any]:
        return psycopg.connect(**args, connect_timeout=5, autocommit=True)

    return connect

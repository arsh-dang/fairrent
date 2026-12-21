"""Shared helpers and fixtures for the tests that need a throwaway local Postgres.

The cluster runs its own initdb + pg_ctl in a temp directory on a unix socket only, with no TCP, so
nothing touches any Postgres already on the machine. Skipped if initdb is missing
(REQUIRE_PG=1 turns that skip into a failure).
"""

from __future__ import annotations

import glob
import shutil
from pathlib import Path
from typing import Any

import psycopg

DBNAME = "fairrent_test"
ENV = {
    "FAIRRENT_LOADER_PASSWORD": "loader-pass-0123456789",
    "FAIRRENT_TOOLS_PASSWORD": "tools-pass-0123456789x",
    "FAIRRENT_API_PASSWORD": "api-pass-0123456789xyz",
}
ROLES = ("fairrent_loader", "fairrent_tools", "fairrent_api")


def find_binary(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidates = sorted(glob.glob(f"/opt/homebrew/opt/postgresql@*/bin/{name}"), reverse=True)
    return candidates[0] if candidates else None


def connect(
    socket_dir: Path, user: str, dbname: str = DBNAME, **kw: Any
) -> psycopg.Connection[Any]:
    return psycopg.connect(host=str(socket_dir), dbname=dbname, user=user, autocommit=True, **kw)

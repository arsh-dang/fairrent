"""Shared helpers and fixtures for the tests that need a throwaway local Postgres.

The cluster runs its own initdb + pg_ctl in a temp directory on a unix socket only, with no TCP, so
nothing touches any Postgres already on the machine. Skipped if initdb is missing
(REQUIRE_PG=1 turns that skip into a failure).
"""

from __future__ import annotations

import glob
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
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


@contextmanager
def throwaway_cluster(prefix: str) -> Iterator[Path]:
    """A running cluster with an empty test database; yields its unix socket directory. It is
    stopped and removed however the block ends, including a stop signal while it starts."""
    initdb, pg_ctl = find_binary("initdb"), find_binary("pg_ctl")
    assert initdb and pg_ctl
    base = Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))  # short: unix socket path limit
    data = base / "data"

    def run(*command: str) -> None:
        subprocess.run(  # noqa: S603
            list(command), check=True, capture_output=True, text=True, timeout=120
        )

    try:
        run(initdb, "-D", str(data), "-U", "admin", "-A", "trust", "-E", "UTF8", "--no-sync")
        options = f"-c listen_addresses='' -c unix_socket_directories={base} -c fsync=off"
        try:
            run(pg_ctl, "-D", str(data), "-o", options, "-l", str(base / "log"), "-w", "start")
            with psycopg.connect(
                host=str(base), dbname="postgres", user="admin", autocommit=True
            ) as c:
                c.execute(f"CREATE DATABASE {DBNAME}")
            yield base
        finally:
            subprocess.run(  # noqa: S603
                [pg_ctl, "-D", str(data), "-m", "immediate", "-w", "stop"],
                check=False, capture_output=True, timeout=60,
            )  # fmt: skip
    finally:
        shutil.rmtree(base, ignore_errors=True)

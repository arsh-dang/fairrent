"""Fixtures for the throwaway local Postgres (see pgsupport.py)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from fairrent import envfile
from fairrent.migrate import apply_migrations
from pgsupport import DBNAME, ENV, connect, find_binary


@pytest.fixture(scope="module")
def socket_dir() -> Iterator[Path]:
    initdb, pg_ctl = find_binary("initdb"), find_binary("pg_ctl")
    if not initdb or not pg_ctl:
        message = "PostgreSQL server binaries (initdb, pg_ctl) are not installed"
        if os.environ.get("REQUIRE_PG") == "1":  # CI: the privilege tests must not skip silently
            pytest.fail(message)
        pytest.skip(message)
    base = Path(tempfile.mkdtemp(prefix="frpg", dir="/tmp"))  # short: unix socket path limit
    data = base / "data"
    run = lambda *cmd: subprocess.run(  # noqa: E731, S603
        cmd, check=True, capture_output=True, text=True, timeout=120
    )
    try:
        run(initdb, "-D", str(data), "-U", "admin", "-A", "trust", "-E", "UTF8", "--no-sync")
        options = f"-c listen_addresses='' -c unix_socket_directories={base} -c fsync=off"
        run(pg_ctl, "-D", str(data), "-o", options, "-l", str(base / "log"), "-w", "start")
        try:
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


@pytest.fixture(scope="module")
def migrated(socket_dir: Path) -> Path:
    with connect(socket_dir, "admin") as admin:
        apply_migrations(admin, ENV)
        admin.execute("DROP ROLE IF EXISTS outsider")
        admin.execute("CREATE ROLE outsider LOGIN")  # a role nobody granted anything
    return socket_dir


@pytest.fixture
def clean(migrated: Path) -> Path:
    with connect(migrated, "admin") as admin:
        admin.execute(
            "TRUNCATE rent.nsw_bond_lodgements, rent.vic_rent_medians, "
            "rent.suburb_postcode, rent.postcode_adjacency"
        )
        admin.execute("DROP TABLE IF EXISTS checkpoints.probe")
    return migrated


@pytest.fixture(autouse=True)
def _no_real_settings_file(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests never read the real settings file: the loader looks in an empty directory instead.
    The loader's own tests point it at their own fake file."""
    empty = tmp_path_factory.mktemp("no_settings")
    monkeypatch.setattr(envfile, "_default_directory", lambda: empty)

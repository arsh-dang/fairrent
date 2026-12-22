"""Fixtures for the throwaway local Postgres (see pgsupport.py)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from fairrent import envfile
from fairrent.migrate import apply_migrations
from pgsupport import ENV, connect, find_binary, throwaway_cluster


@pytest.fixture(scope="module")
def socket_dir() -> Iterator[Path]:
    initdb, pg_ctl = find_binary("initdb"), find_binary("pg_ctl")
    if not initdb or not pg_ctl:
        message = "PostgreSQL server binaries (initdb, pg_ctl) are not installed"
        if os.environ.get("REQUIRE_PG") == "1":  # CI: the privilege tests must not skip silently
            pytest.fail(message)
        pytest.skip(message)
    with throwaway_cluster("frpg") as base:
        yield base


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

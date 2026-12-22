"""Behaviour of the pinned langgraph-checkpoint-postgres that FairRent relies on (ADR-0016).

These run against the real library and a throwaway Postgres. A version bump that changes any of
them must fail here before it can change what a purge deletes.
"""

from __future__ import annotations

from collections.abc import Iterator
from importlib.metadata import version
from pathlib import Path
from typing import Any

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from pgsupport import connect

TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")


def api(socket_dir: Path) -> psycopg.Connection[Any]:
    return connect(socket_dir, "fairrent_api", row_factory=dict_row, prepare_threshold=0)


@pytest.fixture
def saver(migrated: Path) -> Iterator[PostgresSaver]:
    with api(migrated) as conn:
        PostgresSaver(conn).setup()
        conn.execute("TRUNCATE checkpoints, checkpoint_blobs, checkpoint_writes")
        yield PostgresSaver(conn)


def seed(conn: Any, thread: str) -> None:
    conn.execute(
        "INSERT INTO checkpoints (thread_id, checkpoint_id, checkpoint) VALUES (%s, 'c', '{}')",
        (thread,),
    )
    conn.execute(
        "INSERT INTO checkpoint_blobs (thread_id, channel, version, type) "
        "VALUES (%s, 'x', '1', 'null')",
        (thread,),
    )
    conn.execute(
        "INSERT INTO checkpoint_writes (thread_id, checkpoint_id, task_id, idx, channel, blob) "
        "VALUES (%s, 'c', 't', 0, 'x', '')",
        (thread,),
    )


def counts(conn: Any, thread: str) -> list[int]:
    return [
        conn.execute(
            f"SELECT count(*) AS n FROM {table} WHERE thread_id = %s",  # noqa: S608 - constants
            (thread,),
        ).fetchone()["n"]
        for table in TABLES
    ]


def test_the_library_is_pinned_to_the_tested_version() -> None:
    pyproject = (Path(__file__).parents[1] / "pyproject.toml").read_text()
    # the strict loader uses private names from langgraph-checkpoint, so it is pinned too
    for name, pinned in (
        ("langgraph-checkpoint", "4.4.1"),
        ("langgraph-checkpoint-postgres", "3.3.0"),
    ):
        assert version(name) == pinned
        assert f'"{name}=={pinned}"' in pyproject


def test_setup_works_as_the_api_role_and_can_run_again(saver: PostgresSaver) -> None:
    saver.setup()
    conn: Any = saver.conn
    found = {
        row["tablename"]
        for row in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='checkpoints'")
    }
    assert set(TABLES) <= found
    invalid = conn.execute("SELECT count(*) AS n FROM pg_index WHERE NOT indisvalid").fetchone()
    assert invalid["n"] == 0


def test_delete_thread_deletes_only_that_thread(saver: PostgresSaver) -> None:
    seed(saver.conn, "old")
    seed(saver.conn, "keep")
    saver.delete_thread("old")
    assert counts(saver.conn, "old") == [0, 0, 0]
    assert counts(saver.conn, "keep") == [1, 1, 1]


def break_last_delete(socket_dir: Path, on: bool) -> None:
    """Make the third of delete_thread's three statements fail."""
    with connect(socket_dir, "admin") as admin:
        verb = "REVOKE" if on else "GRANT"
        direction = "FROM" if on else "TO"
        admin.execute(f"{verb} DELETE ON checkpoints.checkpoint_writes {direction} fairrent_api")


@pytest.mark.parametrize("outer_transaction", [False, True])
def test_a_failing_delete_thread_leaves_the_thread_whole(
    saver: PostgresSaver, migrated: Path, outer_transaction: bool
) -> None:
    conn: Any = saver.conn
    seed(conn, "old")
    break_last_delete(migrated, True)
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            if outer_transaction:
                with conn.transaction():
                    saver.delete_thread("old")
            else:
                saver.delete_thread("old")
    finally:
        break_last_delete(migrated, False)
    assert counts(conn, "old") == [1, 1, 1]

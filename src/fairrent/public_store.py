"""The hosted database as public mode uses it (ADR-0026, AC-130, AC-131, AC-135).

`PublicStore` connects as `fairrent_api`, which can neither create nor delete. `PurgeStore` connects
as `fairrent_purge`, which can only select and delete.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import psycopg

from fairrent.checkpoints import PostgresStore

RUN_LIFE = timedelta(hours=24)  # approval included
HITS_PER_HOUR = 20  # run requests from one address (AC-132)
# Runs from everyone together. A run keeps about 90 KB (load test), and runs live 24 hours: this
# holds them to about 260 MB of the database's 1 GB.
RUNS_PER_HOUR_ALL = 120
# Run requests from everyone together: each is a row, and many addresses must not fill the database.
HITS_PER_HOUR_ALL = 10_000  # busy retries count too, so far above the ceiling on runs
HIT_LIFE = timedelta(hours=1)  # a count older than the limit's window is of no use
BUSY_FOR = timedelta(minutes=5)  # a run still `running` after this no longer blocks its address
HIT_LOCK_KEY = 7_461_238  # one caller at a time counts and inserts

_GET_SQL = (
    "SELECT status, created_at, finished_at, owner_hash FROM checkpoints.runs "
    "WHERE thread_id = %s AND created_at > now() - make_interval(secs => %s)"
)


class PublicStore(PostgresStore):
    def get_run(self, run_id: str) -> dict[str, Any] | None:
        """An expired run is not found, whether or not it has been purged yet."""
        with self._connect() as conn:
            row: Any = conn.execute(_GET_SQL, (run_id, RUN_LIFE.total_seconds())).fetchone()
        return dict(row) if row else None

    def hit(self, address_hash: str) -> tuple[str, int] | None:
        """Count one run request. None if it fits; else whose limit is reached (`address` or
        `all`) and the seconds until one will fit."""
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (HIT_LOCK_KEY,))
            oldest: Any = conn.execute(
                "SELECT ceil(extract(epoch FROM at + interval '1 hour' - now())) AS s "
                "FROM checkpoints.rate_hits WHERE key = %s AND at > now() - interval '1 hour' "
                "ORDER BY at DESC OFFSET %s LIMIT 1",
                (address_hash, HITS_PER_HOUR - 1),
            ).fetchone()
            if oldest:
                return "address", max(int(oldest["s"]), 1)
            oldest = conn.execute(
                "SELECT ceil(extract(epoch FROM at + interval '1 hour' - now())) AS s "
                "FROM checkpoints.rate_hits WHERE at > now() - interval '1 hour' "
                "ORDER BY at DESC OFFSET %s LIMIT 1",
                (HITS_PER_HOUR_ALL - 1,),
            ).fetchone()
            if oldest:
                return "all", max(int(oldest["s"]), 1)
            conn.execute("INSERT INTO checkpoints.rate_hits (key) VALUES (%s)", (address_hash,))
        return None

    def room_in_s(self) -> int:
        """Seconds until a new run fits under the ceiling for everyone."""
        with self._connect() as conn:
            row: Any = conn.execute(
                "SELECT ceil(extract(epoch FROM created_at + interval '1 hour' - now())) AS s "
                "FROM checkpoints.runs WHERE created_at > now() - interval '1 hour' "
                "ORDER BY created_at DESC OFFSET %s LIMIT 1",
                (RUNS_PER_HOUR_ALL - 1,),
            ).fetchone()
        return max(int(row["s"]), 1) if row else 1

    def working_for(self, owner_hash: str, address_hash: str) -> str | None:
        """This owner's run still working from this address, if any (AC-142)."""
        with self._connect() as conn:
            row: Any = conn.execute(
                "SELECT thread_id FROM checkpoints.runs "
                "WHERE address_hash = %s AND owner_hash = %s AND status = 'running' "
                "AND created_at > now() - make_interval(secs => %s)",
                (address_hash, owner_hash, BUSY_FOR.total_seconds()),
            ).fetchone()
        return str(row["thread_id"]) if row else None

    def admit_owned(
        self, run_id: str, owner_hash: str, address_hash: str
    ) -> tuple[str, str | None]:
        """Record a new run for its owner: `new`, `exists`, `busy` if this address already has
        one working, or `full` if everyone together has had the hour's runs. With `busy` comes the
        working run's id, only if it is this owner's (AC-142)."""
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (HIT_LOCK_KEY,))
            if conn.execute(
                "SELECT 1 FROM checkpoints.runs WHERE thread_id = %s", (run_id,)
            ).fetchone():
                return "exists", None
            working: Any = conn.execute(
                "SELECT thread_id, owner_hash FROM checkpoints.runs "
                "WHERE address_hash = %s AND status = 'running' "
                "AND created_at > now() - make_interval(secs => %s)",
                (address_hash, BUSY_FOR.total_seconds()),
            ).fetchone()
            if working:
                mine = working["owner_hash"] == owner_hash
                return "busy", str(working["thread_id"]) if mine else None
            recent: Any = conn.execute(
                "SELECT count(*) AS n FROM checkpoints.runs "
                "WHERE created_at > now() - interval '1 hour'"
            ).fetchone()
            if recent["n"] >= RUNS_PER_HOUR_ALL:
                return "full", None
            conn.execute(
                "INSERT INTO checkpoints.runs (thread_id, owner_hash, address_hash) "
                "VALUES (%s, %s, %s)",
                (run_id, owner_hash, address_hash),
            )
        return "new", None

    def settle_spend(self, reservation: int, cost: float) -> None:
        """There is no model and no money, so nothing was reserved."""


class PurgeStore(PostgresStore):
    role, credential_var = "fairrent_purge", "FAIRRENT_PURGE_PASSWORD"
    retention = RUN_LIFE

    def _purge_more(self, conn: psycopg.Connection[Any]) -> None:
        conn.execute(
            "DELETE FROM checkpoints.rate_hits WHERE at < now() - make_interval(secs => %s)",
            (HIT_LIFE.total_seconds(),),
        )


_ATTRIBUTES_SQL = (
    "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
    "FROM pg_roles WHERE rolname = current_user"
)
_MEMBER_SQL = (
    "SELECT EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member "
    "WHERE r.rolname = current_user)"
)
_CREATE_SQL = "SELECT has_schema_privilege(current_user, 'checkpoints', 'CREATE')"
_ATTRIBUTES = ("SUPERUSER", "CREATEDB", "CREATEROLE", "REPLICATION", "BYPASSRLS")


def role_problems(conn: psycopg.Connection[Any]) -> list[str]:
    """What the connected role has that a runtime role must not, by name (AC-135)."""

    def row(sql: str) -> tuple[Any, ...]:
        found = conn.execute(sql.encode()).fetchone()  # one of the constants above
        values = found.values() if isinstance(found, dict) else found
        return tuple(values or ())

    who = row("SELECT current_user")[0]
    problems = [
        f"role {who} has {name}"
        for name, held in zip(_ATTRIBUTES, row(_ATTRIBUTES_SQL), strict=True)
        if held
    ]
    if row(_MEMBER_SQL)[0]:
        problems.append(f"role {who} is a member of another role")
    if row(_CREATE_SQL)[0]:
        problems.append(f"role {who} can create in the checkpoints schema")
    return problems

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

    def admit_owned(self, run_id: str, owner_hash: str) -> bool:
        """Record a new run for its owner; False if the id is taken."""
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO checkpoints.runs (thread_id, owner_hash) VALUES (%s, %s) "
                "ON CONFLICT (thread_id) DO NOTHING RETURNING thread_id",
                (run_id, owner_hash),
            ).fetchone()
        return row is not None

    def settle_spend(self, reservation: int, cost: float) -> None:
        """There is no model and no money, so nothing was reserved."""


class PurgeStore(PostgresStore):
    role, credential_var = "fairrent_purge", "FAIRRENT_PURGE_PASSWORD"
    retention = RUN_LIFE

    def _purge_more(self, conn: psycopg.Connection[Any]) -> None:
        conn.execute(
            "DELETE FROM checkpoints.rate_hits WHERE at < now() - make_interval(secs => %s)",
            (self.retention.total_seconds(),),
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

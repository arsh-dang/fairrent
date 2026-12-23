"""The Postgres checkpoint store: strict loading, one lock per run, 30-day purge (ADR-0016).

Everything here connects as `fairrent_api`, which owns the `checkpoints` schema.
"""

from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Self

import ormsgpack
import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import EXT_CONSTRUCTOR_KW_ARGS, JsonPlusSerializer
from langgraph.types import Interrupt
from psycopg.rows import dict_row

from fairrent import dbconfig

RETENTION_DAYS = 30
ROLE = "fairrent_api"
CREDENTIAL_VAR = "FAIRRENT_API_PASSWORD"
LOCK_NAMESPACE = 7_461_235  # first key of the two-key advisory locks on a run
SETUP_LOCK_KEY = 7_461_236
ADMIT_LOCK_KEY = 7_461_237  # one caller at a time counts and inserts
RUNS_PER_HOUR = 10
PLAIN_ENCODINGS = ("null", "bytes", "bytearray")
# The only class stored state may rebuild. Agent state is plain JSON-able data (agent/state.py);
# the one object LangGraph itself adds for us is the approval Interrupt.
ALLOWED_TYPE = ("langgraph.types", "Interrupt")


class UnknownStoredType(Exception):
    """Stored state holds something outside the allowlist. It is not loaded."""


class SetupBusy(Exception):
    """Another process is running the checkpoint setup."""


def _ext_hook(code: int, data: bytes) -> Any:
    if code == EXT_CONSTRUCTOR_KW_ARGS:
        module, name, kwargs = ormsgpack.unpackb(
            data, ext_hook=_ext_hook, option=ormsgpack.OPT_NON_STR_KEYS
        )
        if (module, name) == ALLOWED_TYPE:
            return Interrupt(**kwargs)
    raise UnknownStoredType("stored state holds a type that is not on the allowlist")


class StrictSerializer(JsonPlusSerializer):
    """The library serializer with loading restricted to plain data and `Interrupt`.

    The library's own strict mode returns the raw payload of a blocked type and carries on; this
    raises instead. JSON and pickle encodings are refused outright: we never write them.
    """

    def __init__(self) -> None:
        super().__init__(
            pickle_fallback=False,
            allowed_json_modules=None,
            allowed_msgpack_modules=None,
            __unpack_ext_hook__=_ext_hook,
        )

    def loads_typed(self, data: tuple[str, bytes]) -> Any:
        kind = data[0]
        if kind != "msgpack" and kind not in PLAIN_ENCODINGS:
            raise UnknownStoredType("stored state uses an encoding that is not allowed")
        try:
            return super().loads_typed(data)
        except ormsgpack.MsgpackDecodeError:
            raise UnknownStoredType(
                "stored state holds a type that is not on the allowlist, or is damaged"
            ) from None


@dataclass
class PurgeResult:
    due: list[str] = field(default_factory=list)  # older than the retention period
    deleted: list[str] = field(default_factory=list)
    busy: list[str] = field(default_factory=list)  # locked by a resume; the next purge takes them


def _lock_key(run_id: str) -> int:
    return int.from_bytes(hashlib.sha256(run_id.encode()).digest()[:4], "big", signed=True)


class PostgresStore:
    role, credential_var = ROLE, CREDENTIAL_VAR
    retention = timedelta(days=RETENTION_DAYS)

    def __init__(self, args: Mapping[str, Any]) -> None:
        self._args = dict(args)

    @property
    def args(self) -> dict[str, Any]:
        return dict(self._args)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self:
        return cls(dbconfig.connection_args(env, role=cls.role, credential_var=cls.credential_var))

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection[Any]]:
        with psycopg.connect(
            **self._args,
            connect_timeout=5,
            autocommit=True,
            prepare_threshold=0,
            row_factory=dict_row,
        ) as conn:
            yield conn

    def connect(self) -> psycopg.Connection[Any]:
        """A plain connection as this store's role, for the startup checks."""
        return psycopg.connect(**self._args, connect_timeout=10, autocommit=True)

    def setup(self) -> None:
        """Create or upgrade the library's tables. Not transactional (it builds indexes
        concurrently), so one runner at a time; a second one fails rather than waits."""
        with self._connect() as conn:
            row: Any = conn.execute(
                "SELECT pg_try_advisory_lock(%s) AS held", (SETUP_LOCK_KEY,)
            ).fetchone()
            if not row["held"]:
                raise SetupBusy("another checkpoint setup is running")
            try:
                PostgresSaver(conn).setup()
            finally:  # as in `lock`: the server may finish a closed connection late
                with contextlib.suppress(psycopg.Error):
                    conn.execute("SELECT pg_advisory_unlock(%s)", (SETUP_LOCK_KEY,))

    @contextmanager
    def saver(self) -> Iterator[PostgresSaver]:
        with self._connect() as conn:
            yield PostgresSaver(conn, serde=StrictSerializer())

    @contextmanager
    def lock(self, run_id: str) -> Iterator[bool]:
        """Try to lock one run; yields False if someone else holds it. Never waits."""
        keys = (LOCK_NAMESPACE, _lock_key(run_id))
        with self._connect() as conn:
            row: Any = conn.execute("SELECT pg_try_advisory_lock(%s, %s) AS held", keys).fetchone()
            held = bool(row["held"])
            try:
                yield held
            finally:
                # released here, not by closing: the server may finish a closed connection late.
                # If the connection has failed, closing still releases it.
                if held:
                    with contextlib.suppress(psycopg.Error):
                        conn.execute("SELECT pg_advisory_unlock(%s, %s)", keys)

    def started(self, run_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO checkpoints.runs (thread_id) VALUES (%s) "
                "ON CONFLICT (thread_id) DO NOTHING",
                (run_id,),
            )

    def settled(self, run_id: str, status: str, *, finished: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE checkpoints.runs SET status = %s, "
                "finished_at = CASE WHEN %s THEN COALESCE(finished_at, now()) END "
                "WHERE thread_id = %s",
                (status, finished, run_id),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row: Any = conn.execute(
                "SELECT status, created_at, finished_at FROM checkpoints.runs WHERE thread_id = %s",
                (run_id,),
            ).fetchone()
        return dict(row) if row else None

    def admit(self, run_id: str, *, amount: float, cap: float) -> tuple[str, int | None]:
        """Record a new API run if the hourly and daily limits allow it.

        Returns `new` with the reservation's id, or `exists`, `rate` or `spend` with None.
        Counting and inserting happen under one lock.
        """
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (ADMIT_LOCK_KEY,))
            if conn.execute(
                "SELECT 1 FROM checkpoints.runs WHERE thread_id = %s", (run_id,)
            ).fetchone():
                return "exists", None
            recent: Any = conn.execute(
                "SELECT count(*) AS n FROM checkpoints.runs "
                "WHERE created_at > now() - interval '1 hour'"
            ).fetchone()
            if recent["n"] >= RUNS_PER_HOUR:
                return "rate", None
            held = self._hold(conn, run_id, amount, cap)
            if held is None:
                return "spend", None
            conn.execute("INSERT INTO checkpoints.runs (thread_id) VALUES (%s)", (run_id,))
        return "new", held

    def retry_after_s(self) -> int:
        """Seconds until a new run fits under the hourly limit."""
        with self._connect() as conn:
            row: Any = conn.execute(
                "SELECT ceil(extract(epoch FROM created_at + interval '1 hour' - now())) AS s "
                "FROM checkpoints.runs WHERE created_at > now() - interval '1 hour' "
                "ORDER BY created_at DESC OFFSET %s LIMIT 1",
                (RUNS_PER_HOUR - 1,),
            ).fetchone()
        return max(int(row["s"]), 1) if row else 1

    def next_day_s(self) -> int:
        """Seconds until the spend cap's day (UTC) turns."""
        with self._connect() as conn:
            row: Any = conn.execute(
                "SELECT ceil(extract(epoch FROM date_trunc('day', now() AT TIME ZONE 'UTC') "
                "+ interval '1 day' - (now() AT TIME ZONE 'UTC'))) AS s"
            ).fetchone()
        return max(int(row["s"]), 1)

    def reserve(self, run_id: str, *, amount: float, cap: float) -> int | None:
        """Hold money for another job of an existing run; None if the day's cap forbids it."""
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (ADMIT_LOCK_KEY,))
            return self._hold(conn, run_id, amount, cap)

    @staticmethod
    def _hold(conn: psycopg.Connection[Any], run_id: str, amount: float, cap: float) -> int | None:
        today: Any = conn.execute(
            "SELECT coalesce(sum(usd), 0) AS usd FROM checkpoints.spend "
            "WHERE day = (now() AT TIME ZONE 'UTC')::date"
        ).fetchone()
        if today["usd"] + amount > cap:
            return None
        row: Any = conn.execute(
            "INSERT INTO checkpoints.spend (thread_id, usd) VALUES (%s, %s) RETURNING id",
            (run_id, amount),
        ).fetchone()
        return int(row["id"])

    def settle_spend(self, reservation: int, cost: float) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE checkpoints.spend SET usd = %s, is_open = false WHERE id = %s AND is_open",
                (cost, reservation),
            )

    def unfinished(self) -> list[str]:
        with self._connect() as conn:
            found = conn.execute(
                "SELECT thread_id FROM checkpoints.runs WHERE finished_at IS NULL "
                "ORDER BY created_at"
            ).fetchall()
        return [str(row["thread_id"]) for row in found]

    def _purge_more(self, conn: psycopg.Connection[Any]) -> None:
        """What a purge deletes besides runs."""
        conn.execute(
            "DELETE FROM checkpoints.spend WHERE day < (now() AT TIME ZONE 'UTC')::date - %s::int",
            (self.retention.days,),
        )

    def purge(self, *, apply: bool) -> PurgeResult:
        """Delete whole threads older than the retention period, whatever their status.

        Approved reports go too, by design. Without `apply` nothing is changed.
        """
        result = PurgeResult()
        with self._connect() as conn:
            found = conn.execute(
                "SELECT thread_id FROM checkpoints.runs "
                "WHERE created_at < now() - make_interval(secs => %s) ORDER BY created_at",
                (self.retention.total_seconds(),),
            ).fetchall()
            result.due = [str(row["thread_id"]) for row in found]
            if not apply:
                return result
            self._purge_more(conn)
            saver = PostgresSaver(conn, serde=StrictSerializer())
            for run_id in result.due:
                with conn.transaction():  # the thread and its runs row go together or not at all
                    row: Any = conn.execute(
                        "SELECT pg_try_advisory_xact_lock(%s, %s) AS held",
                        (LOCK_NAMESPACE, _lock_key(run_id)),
                    ).fetchone()
                    if not row["held"]:
                        result.busy.append(run_id)
                        continue
                    saver.delete_thread(run_id)
                    conn.execute("DELETE FROM checkpoints.runs WHERE thread_id = %s", (run_id,))
                result.deleted.append(run_id)
        return result

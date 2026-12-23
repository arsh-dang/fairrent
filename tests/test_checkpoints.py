"""Postgres checkpoint store, strict deserialisation, run lock and 30-day purge (ADR-0016).

Throwaway local Postgres, a stubbed model and stubbed tools: no network.
"""

from __future__ import annotations

import contextlib
import logging
import pathlib
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.types import Interrupt
from psycopg import errors

from fairrent import checkpoints, cli, migrate
from fairrent.agent import graph as agent_graph
from fairrent.agent.llm import MissingRecording
from pgsupport import DBNAME, ENV, connect
from test_graph import AS_OF, ASK, FakeTools, Model, client, comparison, parse_reply


def settings(socket_dir: Path) -> dict[str, str]:
    return {**ENV, "FAIRRENT_DB_HOST": str(socket_dir), "FAIRRENT_DB_NAME": DBNAME}


@pytest.fixture
def store(migrated: Path) -> Iterator[checkpoints.PostgresStore]:
    made = checkpoints.PostgresStore.from_env(settings(migrated))
    made.setup()
    with connect(migrated, "admin") as admin:
        admin.execute(
            "TRUNCATE checkpoints.checkpoints, checkpoints.checkpoint_blobs, "
            "checkpoints.checkpoint_writes, checkpoints.runs"
        )
    yield made


def tools() -> FakeTools:
    return FakeTools(
        {
            "compare_rent": comparison(),
            "nearby_areas": {"nearby": [], "reason": "no_adjacency_data", "source": "nsw_bonds"},
            "rent_stats": {"error": {"code": "INTERNAL", "message": "x", "retryable": False}},
        }
    )


def agent(store: checkpoints.PostgresStore, saver: Any, model: Model | None = None) -> Any:
    return agent_graph.build_graph(
        client(model or Model()), tools(), checkpointer=saver, store=store
    )


def start(store: checkpoints.PostgresStore, run_id: str) -> None:
    with store.saver() as saver:
        out = agent_graph.start_run(agent(store, saver), ASK, as_of=AS_OF, run_id=run_id)
    assert out["awaiting"] is True


def resume(
    store: checkpoints.PostgresStore, run_id: str, answer: dict[str, Any], model: Any = None
) -> dict[str, Any]:
    with store.saver() as saver:
        made = agent(store, saver, model)
        return agent_graph.resume_run(
            made,
            run_id,
            answer,
            approver="Sam Reviewer",
            draft_version=current_version(made, run_id),
        )


def current_version(made: Any, run_id: str) -> int | None:
    config = {"configurable": {"thread_id": run_id}}
    return made.graph.get_state(config).values.get("draft_version")  # type: ignore[no-any-return]


def rows(socket_dir: Path, query: str) -> list[tuple[Any, ...]]:
    with connect(socket_dir, "admin") as admin:
        return admin.execute(query).fetchall()  # type: ignore[arg-type]


def age(socket_dir: Path, run_id: str, days: int) -> None:
    with connect(socket_dir, "admin") as admin:
        admin.execute(
            "UPDATE checkpoints.runs SET created_at = now() - make_interval(days => %s) "
            "WHERE thread_id = %s",
            (days, run_id),
        )


def threads(socket_dir: Path) -> set[str]:
    return {
        r[0]
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "runs")
        for r in rows(socket_dir, f"SELECT thread_id FROM checkpoints.{table}")  # noqa: S608
    }


def stored_bytes(socket_dir: Path) -> bytes:
    found = b""
    for table in ("checkpoint_blobs", "checkpoint_writes"):
        for (blob,) in rows(socket_dir, f"SELECT blob FROM checkpoints.{table}"):  # noqa: S608
            found += bytes(blob or b"")
    for (text,) in rows(
        socket_dir, "SELECT checkpoint::text || metadata::text FROM checkpoints.checkpoints"
    ):
        found += text.encode()
    return found


# ---- persistence --------------------------------------------------------------------------------


def test_a_paused_run_survives_a_new_process_and_records_its_status(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    start(store, "r1")
    query = "SELECT status, finished_at IS NULL, created_at IS NOT NULL FROM checkpoints.runs"
    assert rows(migrated, query) == [("awaiting_approval", True, True)]
    out = resume(store, "r1", {"decision": "approve"})
    assert out["status"] == "approved" and "Approved by Sam Reviewer" in out["final_report"]
    assert rows(migrated, query) == [("approved", False, True)]


def test_the_api_role_cannot_set_created_at(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    with connect(migrated, "fairrent_api") as api:
        with pytest.raises(errors.InsufficientPrivilege):
            api.execute("INSERT INTO runs (thread_id, created_at) VALUES ('x', now())")
        api.execute("INSERT INTO runs (thread_id) VALUES ('x')")
        with pytest.raises(errors.InsufficientPrivilege):
            api.execute("UPDATE runs SET created_at = now()")
    for role in ("fairrent_tools", "fairrent_loader"):
        with connect(migrated, role) as conn, pytest.raises(errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM checkpoints.runs")


# ---- strict deserialisation ---------------------------------------------------------------------


@dataclass
class Unknown:
    value: int


@pytest.mark.parametrize(
    "value",
    [
        Unknown(1),
        pathlib.Path("/x"),
        {"nested": [Unknown(1)]},
        Interrupt(value=Unknown(1), id="i"),
    ],
)
def test_an_unknown_type_fails_to_load(value: Any) -> None:
    written = JsonPlusSerializer().dumps_typed(value)
    with pytest.raises(checkpoints.UnknownStoredType):
        checkpoints.StrictSerializer().loads_typed(written)


@pytest.mark.parametrize("kind", ["json", "pickle", "other"])
def test_other_encodings_fail_to_load(kind: str) -> None:
    with pytest.raises(checkpoints.UnknownStoredType):
        checkpoints.StrictSerializer().loads_typed((kind, b"{}"))


def test_plain_data_and_interrupts_load() -> None:
    serde = checkpoints.StrictSerializer()
    value = {"a": [1, 2.5, None, "x", True], "b": Interrupt(value={"run_id": "r"}, id="i")}
    assert serde.loads_typed(serde.dumps_typed(value)) == value


def test_the_store_uses_the_strict_serializer(store: checkpoints.PostgresStore) -> None:
    with store.saver() as saver:
        assert isinstance(saver.serde, checkpoints.StrictSerializer)


# ---- the per-run lock ---------------------------------------------------------------------------


def test_two_resumes_at_the_same_moment_deliver_one_decision(
    store: checkpoints.PostgresStore,
) -> None:
    """The race is between the "is it awaiting?" check and the graph run: hold both callers there.

    Without the lock both pass the check and both deliver. With it the second never gets that far,
    so the first one's wait times out and it carries on alone.
    """
    start(store, "r1")
    checked = threading.Barrier(2)
    delivered: list[str] = []
    refused: list[str] = []

    def attempt() -> None:
        with store.saver() as saver:
            made = agent(store, saver)
            look, seen = made.graph.get_state, []

            def look_then_wait(config: Any) -> Any:
                snapshot = look(config)
                if not seen:  # only the check before delivering, not later reads
                    seen.append(True)
                    try:
                        checked.wait(2)
                    except threading.BrokenBarrierError:
                        pass
                return snapshot

            made.graph.get_state = look_then_wait
            try:
                out = agent_graph.resume_run(
                    made, "r1", {"decision": "approve"}, approver="A", draft_version=1
                )
            except agent_graph.NotAwaiting:
                refused.append("r1")
            else:
                delivered.append(out["status"])

    workers = [threading.Thread(target=attempt) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(30)
    assert delivered == ["approved"] and refused == ["r1"]


def test_a_run_being_resumed_is_refused_to_others_and_skipped_by_purge(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    start(store, "r1")
    inside, release = threading.Event(), threading.Event()

    class Slow(Model):
        def __call__(self, prompt: str) -> str:
            inside.set()
            assert release.wait(20)
            return super().__call__(prompt)

    first: list[dict[str, Any]] = []
    worker = threading.Thread(
        target=lambda: first.append(
            resume(store, "r1", {"decision": "revise", "notes": "shorter"}, Slow())
        )
    )
    worker.start()
    try:
        assert inside.wait(20)  # the first resume is mid-run and holds the lock
        with pytest.raises(agent_graph.NotAwaiting):
            resume(store, "r1", {"decision": "approve"})
        age(migrated, "r1", 31)
        result = store.purge(apply=True)
        assert result.busy == ["r1"] and result.deleted == []
    finally:
        release.set()
        worker.join(30)
    assert first[0]["revise_count"] == 1 and first[0]["awaiting"] is True


def test_the_lock_is_per_run_and_is_released(store: checkpoints.PostgresStore) -> None:
    with store.lock("a") as a, store.lock("b") as b, store.lock("a") as again:
        assert (a, b, again) == (True, True, False)
    with store.lock("a") as a:
        assert a


def free_within(store: checkpoints.PostgresStore, run_id: str, seconds: float = 2.0) -> bool:
    """Polls for the lock, so a server that is a moment behind does not fail the test."""
    deadline = time.monotonic() + seconds
    while True:
        with store.lock(run_id) as held:
            if held:
                return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)


@pytest.mark.parametrize("fails", [False, True])
def test_the_lock_is_released_before_its_connection_closes(
    store: checkpoints.PostgresStore, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    """The server may finish a closed connection late, so closing must not be the release."""
    real = store._connect
    kept: list[Any] = []

    @contextmanager
    def never_closed_yet() -> Iterator[Any]:
        kept.append(real())
        yield kept[-1].__enter__()

    monkeypatch.setattr(store, "_connect", never_closed_yet)
    try:
        with contextlib.suppress(KeyError), store.lock("a") as held:
            assert held
            if fails:
                raise KeyError("the work failed")
        monkeypatch.setattr(store, "_connect", real)
        assert free_within(store, "a")
    finally:
        for open_one in kept:
            open_one.__exit__(None, None, None)


def test_a_lock_that_was_not_taken_is_not_released(
    store: checkpoints.PostgresStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = store._connect
    sent: list[str] = []

    @contextmanager
    def listened() -> Iterator[Any]:
        with real() as conn:
            execute = conn.execute

            def record(query: Any, *args: Any, **kwargs: Any) -> Any:
                sent.append(str(query))
                return execute(query, *args, **kwargs)

            conn.execute = record  # type: ignore[method-assign]
            yield conn

    with store.lock("a") as first:
        monkeypatch.setattr(store, "_connect", listened)
        with store.lock("a") as second:
            assert first and not second
    assert sent and not any("unlock" in query for query in sent)


@pytest.mark.parametrize("fails", [False, True])
def test_the_setup_lock_is_released_before_its_connection_closes(
    store: checkpoints.PostgresStore,
    migrated: Path,
    monkeypatch: pytest.MonkeyPatch,
    fails: bool,
) -> None:
    real = store._connect
    kept: list[Any] = []

    @contextmanager
    def never_closed_yet() -> Iterator[Any]:
        kept.append(real())
        yield kept[-1].__enter__()

    def broken(_saver: Any) -> None:
        raise KeyError("the upgrade failed")

    monkeypatch.setattr(store, "_connect", never_closed_yet)
    if fails:
        monkeypatch.setattr(checkpoints.PostgresSaver, "setup", broken)
    try:
        with contextlib.suppress(KeyError):
            store.setup()
        # another session can take it, while ours is still connected
        with connect(migrated, "admin") as other:
            deadline = time.monotonic() + 2.0
            while not (held := _take(other)) and time.monotonic() < deadline:
                time.sleep(0.02)
            assert held
            # given back here, or the next test's setup could find it still taken
            other.execute("SELECT pg_advisory_unlock(%s)", (checkpoints.SETUP_LOCK_KEY,))
    finally:
        for open_one in kept:
            open_one.__exit__(None, None, None)


def _take(conn: Any) -> bool:
    row = conn.execute("SELECT pg_try_advisory_lock(%s)", (checkpoints.SETUP_LOCK_KEY,)).fetchone()
    return bool(row[0])


# ---- revise notes (SPEC 12) ---------------------------------------------------------------------


def test_revise_notes_are_capped_and_redacted_before_anything_is_stored(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    start(store, "r1")
    key = "AIza" + "Q7b2" * 9  # the shape of a provider key; not a real one
    notes = f"use {key} please " + "word " * 200 + "TAILMARKER"
    out = resume(store, "r1", {"decision": "revise", "notes": notes, "extra": "EXTRAMARKER"})
    assert len(out["revise_notes"]) <= 500
    stored = stored_bytes(migrated)
    assert key.encode() not in stored
    assert b"TAILMARKER" not in stored and b"EXTRAMARKER" not in stored


def test_an_unknown_decision_is_not_stored_verbatim(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    start(store, "r1")
    out = resume(store, "r1", {"decision": "JUNKMARKER" * 100})
    assert out["approval_error"] == "INVALID_DECISION"
    assert b"JUNKMARKER" not in stored_bytes(migrated)


# ---- purge (AC-35) ------------------------------------------------------------------------------


def test_purge_is_a_dry_run_unless_applied_and_takes_whole_old_threads(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    for run_id in ("waiting", "approved", "young"):
        start(store, run_id)
    resume(store, "approved", {"decision": "approve"})
    age(migrated, "waiting", 31)
    age(migrated, "approved", 31)
    age(migrated, "young", 29)
    before = threads(migrated)

    dry = store.purge(apply=False)
    assert sorted(dry.due) == ["approved", "waiting"] and dry.deleted == []
    assert threads(migrated) == before == {"waiting", "approved", "young"}

    done = store.purge(apply=True)
    assert sorted(done.deleted) == ["approved", "waiting"] and done.busy == []
    assert threads(migrated) == {"young"}
    with pytest.raises(agent_graph.NotAwaiting):
        resume(store, "waiting", {"decision": "approve"})


def test_purge_command_defaults_to_a_dry_run(
    store: checkpoints.PostgresStore,
    migrated: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    start(store, "old")
    age(migrated, "old", 31)
    for name, value in settings(migrated).items():
        monkeypatch.setenv(name, value)
    assert cli.main(["purge"]) == 0
    assert "dry run" in capsys.readouterr().out and threads(migrated) == {"old"}
    assert cli.main(["purge", "--apply"]) == 0
    assert "deleted 1" in capsys.readouterr().out and threads(migrated) == set()


@pytest.mark.parametrize("flag", ["--days=1", "--older-than=1"])
def test_purge_has_no_age_option(flag: str) -> None:
    with pytest.raises(SystemExit):
        cli.main(["purge", flag])


def test_migrate_runs_the_library_setup(socket_dir: Path, tmp_path: Path) -> None:
    with connect(socket_dir, "admin") as admin:
        admin.execute("CREATE DATABASE migrate_setup")
    env = {**settings(socket_dir), "FAIRRENT_DB_NAME": "migrate_setup"}
    said: list[str] = []
    assert migrate.run_migrate(env, admin_user="admin", say=said.append) == 0, said
    with connect(socket_dir, "admin", dbname="migrate_setup") as admin:
        found = admin.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'checkpoints'"
        ).fetchone()
    assert found == (6,)  # runs and spend, plus the library's four


# ---- failures part-way through a run (AC-83) ----------------------------------------------------


STATUS = "SELECT status, finished_at IS NOT NULL FROM checkpoints.runs"


class Gap(Model):
    """A failure that escapes the graph: a replay gap is raised, not turned into state."""

    def __call__(self, prompt: str) -> str:
        raise MissingRecording("no recording")


def test_a_start_that_fails_part_way_is_recorded_as_error(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    with store.saver() as saver, pytest.raises(MissingRecording):
        agent_graph.start_run(agent(store, saver, Gap()), ASK, as_of=AS_OF, run_id="r1")
    assert rows(migrated, STATUS) == [("error", True)]


@pytest.mark.parametrize("settles", [True, False])
def test_a_run_stuck_after_a_consumed_decision_ends_as_error_for_good(
    store: checkpoints.PostgresStore,
    migrated: Path,
    monkeypatch: pytest.MonkeyPatch,
    settles: bool,
) -> None:
    """`settles=False` is a killed process: nothing is written until someone tries the run again."""
    start(store, "r1")
    with monkeypatch.context() as patch:
        if not settles:
            patch.setattr(store, "settled", lambda *a, **k: None)
        with pytest.raises(MissingRecording):
            resume(store, "r1", {"decision": "revise", "notes": "shorter"}, Gap())
    if settles:
        assert rows(migrated, STATUS) == [("error", True)]
    with pytest.raises(agent_graph.NotAwaiting):
        resume(store, "r1", {"decision": "approve"})
    assert rows(migrated, STATUS) == [("error", True)]


# ---- the store cannot be left out, and an id cannot be reused (AC-84) ---------------------------


def test_a_persistent_checkpointer_needs_a_run_store(store: checkpoints.PostgresStore) -> None:
    with store.saver() as saver, pytest.raises(ValueError, match="run store"):
        agent_graph.build_graph(client(Model()), tools(), checkpointer=saver)
    agent_graph.build_graph(client(Model()), tools(), checkpointer=InMemorySaver())


def test_a_run_id_cannot_be_started_twice(store: checkpoints.PostgresStore) -> None:
    start(store, "r1")
    resume(store, "r1", {"decision": "approve"})
    with store.saver() as saver:
        made = agent(store, saver)
        with pytest.raises(agent_graph.RunExists):
            agent_graph.start_run(made, ASK, as_of=AS_OF, run_id="r1")


# ---- the raw message and unexpected errors (AC-85) ----------------------------------------------


MARKER_KEY = "AIza" + "Zk9d" * 9  # the shape of a provider key; not a real one


class Echo(Model):
    """A model that copies any key it is shown into the area it extracts."""

    def __init__(self) -> None:
        super().__init__()
        self.parse = lambda p: parse_reply(area=MARKER_KEY if MARKER_KEY in p else "2300")


# the second padding starts the key 20 characters before the 500-character cut
@pytest.mark.parametrize("padding", [0, 480 - len(ASK) - 2])
def test_a_key_in_the_message_reaches_neither_the_model_nor_a_checkpoint(
    store: checkpoints.PostgresStore, migrated: Path, padding: int
) -> None:
    model = Echo()
    message = f"{ASK} {'x' * padding} {MARKER_KEY}"
    with store.saver() as saver:
        agent_graph.start_run(agent(store, saver, model), message, as_of=AS_OF, run_id="r1")
    assert not any(MARKER_KEY[:12] in prompt for prompt in model.prompts)
    assert MARKER_KEY[:12].encode() not in stored_bytes(migrated)


def test_a_key_straddling_the_cap_in_revise_notes_is_not_stored_in_part(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    start(store, "r1")
    resume(store, "r1", {"decision": "revise", "notes": "x" * 480 + " " + MARKER_KEY})
    assert MARKER_KEY[:12].encode() not in stored_bytes(migrated)


def test_the_raw_message_is_never_stored(store: checkpoints.PostgresStore, migrated: Path) -> None:
    with store.saver() as saver:
        agent_graph.start_run(agent(store, saver), ASK + " RAWMARKER", as_of=AS_OF, run_id="r1")
    assert b"RAWMARKER" not in stored_bytes(migrated)


@pytest.mark.parametrize("tool", ["compare_rent", "nearby_areas"])
def test_an_unexpected_error_leaves_a_fixed_text_and_logs_redacted(
    store: checkpoints.PostgresStore,
    migrated: Path,
    caplog: pytest.LogCaptureFixture,
    tool: str,
) -> None:
    def explode(_args: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError(f"BOOMMARKER {MARKER_KEY}")

    broken = tools()
    broken.responses[tool] = explode
    with store.saver() as saver, caplog.at_level(logging.ERROR):
        made = agent_graph.build_graph(client(Model()), broken, checkpointer=saver, store=store)
        out = agent_graph.start_run(made, ASK, as_of=AS_OF, run_id="r1")
    assert (out["status"], out["reason"]) == ("error", agent_graph.INTERNAL_ERROR)
    assert out["awaiting"] is False and out["draft"] is None
    stored = stored_bytes(migrated)
    assert b"BOOMMARKER" not in stored and MARKER_KEY.encode() not in stored
    assert "BOOMMARKER" in caplog.text and MARKER_KEY not in caplog.text
    assert rows(migrated, STATUS) == [("error", True)]


def test_setup_fails_rather_than_waits_while_another_runs(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    with connect(migrated, "fairrent_api") as other:
        other.execute("SELECT pg_advisory_lock(%s)", (checkpoints.SETUP_LOCK_KEY,))
        with pytest.raises(checkpoints.SetupBusy):
            store.setup()
        # released before closing, which the server may finish late
        other.execute("SELECT pg_advisory_unlock(%s)", (checkpoints.SETUP_LOCK_KEY,))
    store.setup()


def test_migrate_reports_what_it_committed_when_the_checkpoint_setup_fails(
    socket_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with connect(socket_dir, "admin") as admin:
        admin.execute("CREATE DATABASE migrate_busy")

    def busy(_self: object) -> None:
        raise checkpoints.SetupBusy("another checkpoint setup is running")

    monkeypatch.setattr(checkpoints.PostgresStore, "setup", busy)
    env = {**settings(socket_dir), "FAIRRENT_DB_NAME": "migrate_busy"}
    said: list[str] = []
    assert migrate.run_migrate(env, admin_user="admin", say=said.append) == 1
    assert any(line.startswith("applied: ") for line in said), said
    assert any(line.startswith("passwords set: ") for line in said), said
    assert said[-1].startswith("migrate: FAILED")


# ---- cut off between a node's saved writes and the next checkpoint (AC-83) ----------------------


def cut_after_writes(monkeypatch: pytest.MonkeyPatch, saver: Any, channel: str) -> None:
    """A process that dies once a node's `channel` write lands: nothing is written after it."""
    put, put_writes = saver.put, saver.put_writes
    dead = threading.Event()

    def writes(config: Any, items: Any, *args: Any) -> Any:
        if dead.is_set():
            raise psycopg.OperationalError("connection lost")
        if any(name == channel for name, _ in items):
            dead.set()
        return put_writes(config, items, *args)

    def checkpoint(*args: Any) -> Any:
        if dead.is_set():
            raise psycopg.OperationalError("connection lost")
        return put(*args)

    monkeypatch.setattr(saver, "put_writes", writes)
    monkeypatch.setattr(saver, "put", checkpoint)


@pytest.mark.parametrize("settles", [True, False])
@pytest.mark.parametrize(
    "answer,channel",
    [({"decision": "revise", "notes": "shorter"}, "draft"), ({"decision": "approve"}, "approval")],
)
def test_a_cut_between_writes_and_checkpoint_is_an_error_not_a_finish(
    store: checkpoints.PostgresStore,
    migrated: Path,
    monkeypatch: pytest.MonkeyPatch,
    answer: dict[str, Any],
    channel: str,
    settles: bool,
) -> None:
    start(store, "r1")
    with monkeypatch.context() as patch:
        if not settles:
            patch.setattr(store, "settled", lambda *a, **k: None)
        with store.saver() as saver, pytest.raises(psycopg.OperationalError):
            cut_after_writes(patch, saver, channel)
            agent_graph.resume_run(agent(store, saver), "r1", answer, approver="A", draft_version=1)
    with pytest.raises(agent_graph.NotAwaiting):
        resume(store, "r1", {"decision": "approve"})
    assert rows(migrated, STATUS) == [("error", True)]


# ---- model failures (AC-85) ---------------------------------------------------------------------


@pytest.mark.parametrize("step", ["parse", "writer"])
def test_provider_error_text_never_enters_state(
    store: checkpoints.PostgresStore,
    migrated: Path,
    caplog: pytest.LogCaptureFixture,
    step: str,
) -> None:
    def echo(prompt: str) -> str:
        raise RuntimeError("400 bad request, you sent: PROVIDERMARKER")

    model = Model()
    setattr(model, step, echo)
    with store.saver() as saver, caplog.at_level(logging.ERROR):
        out = agent_graph.start_run(agent(store, saver, model), ASK, as_of=AS_OF, run_id="r1")
    assert out["status"] == "error"
    assert out["reason"] == "language model unavailable (LLM_CALL_FAILED)"
    assert b"PROVIDERMARKER" not in stored_bytes(migrated)
    assert "PROVIDERMARKER" in caplog.text


def test_a_cut_during_start_is_an_error_not_a_finish(
    store: checkpoints.PostgresStore, migrated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with store.saver() as saver, pytest.raises(psycopg.OperationalError):
        cut_after_writes(monkeypatch, saver, "comparison")
        agent_graph.start_run(agent(store, saver), ASK, as_of=AS_OF, run_id="r1")
    assert rows(migrated, STATUS) == [("error", True)]


def test_a_later_refused_decision_leaves_finished_at_alone(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    start(store, "r1")
    resume(store, "r1", {"decision": "approve"})
    query = "SELECT finished_at FROM checkpoints.runs"
    first = rows(migrated, query)
    with pytest.raises(agent_graph.NotAwaiting):
        resume(store, "r1", {"decision": "approve"})
    assert rows(migrated, query) == first and first[0][0] is not None


def test_a_failure_that_leaves_the_run_paused_keeps_it_awaiting(
    store: checkpoints.PostgresStore, migrated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start(store, "r1")

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise psycopg.OperationalError("connection lost")

    with store.saver() as saver, pytest.raises(psycopg.OperationalError):
        made = agent(store, saver)
        monkeypatch.setattr(made.graph, "invoke", fail)  # the decision is never delivered
        agent_graph.resume_run(made, "r1", {"decision": "approve"}, approver="A", draft_version=1)
    assert rows(migrated, STATUS) == [("awaiting_approval", False)]
    assert resume(store, "r1", {"decision": "approve"})["status"] == "approved"


def test_purge_removes_a_thread_and_its_row_together_or_not_at_all(
    store: checkpoints.PostgresStore, migrated: Path
) -> None:
    start(store, "old")
    age(migrated, "old", 31)
    with connect(migrated, "admin") as admin:
        admin.execute("REVOKE DELETE ON checkpoints.runs FROM fairrent_api")
    try:
        with pytest.raises(errors.InsufficientPrivilege):
            store.purge(apply=True)
        assert rows(migrated, "SELECT count(*) > 0 FROM checkpoints.checkpoints") == [(True,)]
    finally:
        with connect(migrated, "admin") as admin:
            admin.execute("GRANT DELETE ON checkpoints.runs TO fairrent_api")

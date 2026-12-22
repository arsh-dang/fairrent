# ruff: noqa: F811  (tests take the `store` fixture by name)
"""The HTTP API (SPEC 14, AC-91, ADR-0017). Throwaway Postgres, stubbed model and tools.

No network: the app is driven in process.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fairrent import api
from fairrent.agent.llm import UNMETERED, LLMClient, MissingRecording
from fairrent.checkpoints import PostgresStore
from fairrent.config import load_config
from fairrent.redact import Redactor
from test_checkpoints import (  # noqa: F401  (store is a fixture)
    age,
    rows,
    settings,
    store,
    stored_bytes,
)
from test_graph import ASK, FakeTools, Model, comparison

TOKEN = "t0ken-" + "abcdefgh" * 4
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CONFIG = {"MODEL_NAME": "m1", "GEMINI_API_KEY": "AIza" + "x" * 35}


class Jobs:
    """Background work, run when the test says so."""

    def __init__(self) -> None:
        self.waiting: list[Callable[[], None]] = []

    def __call__(self, job: Callable[[], None]) -> None:
        self.waiting.append(job)

    def run(self) -> None:
        while self.waiting:
            self.waiting.pop(0)()


class Harness:
    def __init__(self, made_store: PostgresStore, **over: Any) -> None:
        self.model = Model()
        self.jobs = Jobs()
        redactor = over.pop("redactor", None) or Redactor()
        self.tools = tools = FakeTools(
            {
                "compare_rent": over.pop("cmp", None) or comparison(),
                "nearby_areas": {"nearby": [], "reason": "no_adjacency_data", "source": "nsw"},
                "rent_stats": {"error": {"code": "INTERNAL", "message": "x", "retryable": False}},
            }
        )
        values: dict[str, Any] = {"token": TOKEN, "approver": "Ada Approver"}
        values.update(over.pop("settings", {}))
        self.service = api.Service(
            load_config({**CONFIG, **over.pop("config", {})}),
            api.ApiSettings(**values),
            made_store,
            redactor,
            make_client=lambda: LLMClient(self.model, "m1", redactor, UNMETERED),
            make_tools=lambda: tools,
            submit=self.jobs,
            **over,
        )
        self.client = TestClient(api.create_app(self.service), base_url="http://127.0.0.1")

    def create(self, run_id: str | None = None, **body: Any) -> Any:
        payload = {"message": ASK, "synthetic": True, **body}
        key = run_id or str(uuid.uuid4())
        return self.client.post("/runs", json=payload, headers={**AUTH, "Idempotency-Key": key})

    def paused(self) -> str:
        run_id = str(uuid.uuid4())
        assert self.create(run_id).status_code == 202
        self.jobs.run()
        return run_id

    def get(self, run_id: str) -> dict[str, Any]:
        found = self.client.get(f"/runs/{run_id}", headers=AUTH)
        assert found.status_code == 200, found.text
        return found.json()  # type: ignore[no-any-return]

    def decide(self, run_id: str, decision: str, version: int, **body: Any) -> Any:
        return self.client.post(
            f"/runs/{run_id}/decision",
            json={"decision": decision, "draft_version": version, **body},
            headers=AUTH,
        )


@pytest.fixture
def web(store: PostgresStore, migrated: Path) -> Iterator[Harness]:  # noqa: F811
    with_admin_truncate(migrated)
    yield Harness(store)


def with_admin_truncate(socket_dir: Path) -> None:
    from pgsupport import connect

    with connect(socket_dir, "admin") as admin:
        admin.execute("TRUNCATE checkpoints.spend")


def code(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


# ---- settings -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "env,named",
    [
        ({"FAIRRENT_APPROVER": "A"}, "FAIRRENT_API_TOKEN"),
        ({"FAIRRENT_API_TOKEN": "short", "FAIRRENT_APPROVER": "A"}, "FAIRRENT_API_TOKEN"),
        ({"FAIRRENT_API_TOKEN": TOKEN}, "FAIRRENT_APPROVER"),
        ({"FAIRRENT_API_TOKEN": TOKEN, "FAIRRENT_APPROVER": "A",
          "FAIRRENT_CORS_ORIGIN": "*"}, "FAIRRENT_CORS_ORIGIN"),
        ({"FAIRRENT_API_TOKEN": TOKEN, "FAIRRENT_APPROVER": "A",
          "FAIRRENT_DAILY_SPEND_USD": "nan"}, "FAIRRENT_DAILY_SPEND_USD"),
    ],
)  # fmt: skip
def test_startup_refuses_missing_or_unsafe_settings(env: dict[str, str], named: str) -> None:
    with pytest.raises(api.ApiConfigError, match=named) as caught:
        api.load_api_settings(env)
    assert TOKEN not in str(caught.value)


def test_the_token_is_a_registered_secret_and_the_keys_load_from_the_file() -> None:
    from fairrent import envfile

    assert {"FAIRRENT_API_TOKEN", "FAIRRENT_APPROVER"} <= envfile.ALLOWED_KEYS
    assert TOKEN not in Redactor.from_env({"FAIRRENT_API_TOKEN": TOKEN}).scrub(f"x {TOKEN} y")


def test_doctor_reports_a_short_token() -> None:
    from fairrent import doctor

    assert doctor.key_status("FAIRRENT_API_TOKEN", doctor.KeyInfo("file", 8, 8)) == "too short"
    assert doctor.key_status("FAIRRENT_API_TOKEN", doctor.KeyInfo("file", 40, 20)) == "ok"


def test_serve_binds_loopback_only() -> None:
    assert api.HOST == "127.0.0.1"
    from fairrent import cli

    with pytest.raises(SystemExit):
        cli.main(["serve", "--host", "0.0.0.0"])  # noqa: S104


# ---- the door ------------------------------------------------------------------------------------


@pytest.mark.parametrize("header", [{}, {"Authorization": "Bearer nope"}, {"Authorization": TOKEN}])
def test_every_endpoint_needs_the_token(web: Harness, header: dict[str, str]) -> None:
    run_id = str(uuid.uuid4())
    for method, path in (
        ("get", f"/runs/{run_id}"),
        ("get", f"/runs/{run_id}/events"),
        ("post", "/runs"),
        ("post", f"/runs/{run_id}/decision"),
        ("get", "/openapi.json"),
    ):
        assert code(getattr(web.client, method)(path, headers=header)) == (401, "UNAUTHORIZED")


def test_a_foreign_host_name_is_refused(web: Harness) -> None:
    found = web.client.get("/runs/x", headers={**AUTH, "Host": "evil.example"})
    assert code(found) == (400, "BAD_HOST")


def test_large_and_non_json_bodies_are_refused(web: Harness) -> None:
    big = web.client.post("/runs", content=b"x" * 5000, headers=AUTH)
    assert code(big) == (413, "TOO_LARGE")
    text = web.client.post("/runs", content=b"hi", headers={**AUTH, "Content-Type": "text/plain"})
    assert code(text) == (415, "UNSUPPORTED_MEDIA_TYPE")


def test_invalid_requests_name_fields_and_never_echo_values(web: Harness) -> None:
    found = web.create(approver="VALUEMARKER", message="")
    assert code(found) == (422, "INVALID")
    assert set(found.json()["error"]["fields"]) == {"approver", "message"}
    assert "VALUEMARKER" not in found.text
    missing = web.client.post("/runs", json={"message": ASK, "synthetic": True}, headers=AUTH)
    assert missing.json()["error"]["fields"] == ["Idempotency-Key"]


def test_docs_are_off_and_unknown_paths_are_plain(web: Harness) -> None:
    for path in ("/docs", "/openapi.json", "/redoc"):
        assert code(web.client.get(path, headers=AUTH)) == (404, "NOT_FOUND")


def test_cors_is_off_unless_one_origin_is_set(web: Harness, store: PostgresStore) -> None:  # noqa: F811
    preflight = {
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": "POST",
    }
    off = web.client.options("/runs", headers=preflight)
    assert "access-control-allow-origin" not in off.headers
    on = Harness(store, settings={"cors_origin": "http://localhost:3000"})
    allowed = on.client.options("/runs", headers=preflight)
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    other = on.client.options("/runs", headers={**preflight, "Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in other.headers


# ---- a run from start to report ------------------------------------------------------------------


def test_create_review_and_approve(web: Harness, migrated: Path) -> None:
    run_id = str(uuid.uuid4())
    made = web.create(run_id)
    assert made.status_code == 202 and made.json() == {"run_id": run_id, "status": "running"}
    before = web.get(run_id)
    assert before["status"] == "running" and before["draft"] is None

    web.jobs.run()
    paused = web.get(run_id)
    assert paused["status"] == "awaiting_approval" and paused["draft_version"] == 1
    assert "$520" in paused["draft"] and paused["report"] is None and paused["expires_at"]

    done = web.decide(run_id, "approve", 1)
    assert (done.status_code, done.json()["status"]) == (200, "approved")
    final = web.get(run_id)
    assert "Approved by Ada Approver" in final["report"] and final["draft"] is None
    again = web.decide(run_id, "approve", 1)
    assert code(again) == (409, "NOT_AWAITING") and again.json()["error"]["status"] == "approved"


def test_a_repeated_key_returns_the_same_run_and_starts_nothing(web: Harness) -> None:
    run_id = web.paused()
    calls = len(web.model.prompts)
    again = web.create(run_id, message="something else entirely")
    assert (again.status_code, again.json()["status"]) == (202, "awaiting_approval")
    assert web.jobs.waiting == [] and len(web.model.prompts) == calls


def test_revise_redrafts_in_the_background_and_old_versions_are_stale(web: Harness) -> None:
    run_id = web.paused()
    assert code(web.decide(run_id, "revise", 7, notes="x")) == (409, "STALE_DRAFT")
    assert code(web.decide(run_id, "revise", 1)) == (422, "INVALID")
    accepted = web.decide(run_id, "revise", 1, notes="shorter")
    assert (accepted.status_code, accepted.json()["status"]) == (202, "running")
    assert web.get(run_id)["draft"] is None
    assert code(web.decide(run_id, "approve", 1)) == (409, "BUSY")
    web.jobs.run()
    assert web.get(run_id)["draft_version"] == 2
    assert code(web.decide(run_id, "approve", 1)) == (409, "STALE_DRAFT")
    assert web.decide(run_id, "revise", 2, notes="again").status_code == 202
    web.jobs.run()
    assert code(web.decide(run_id, "revise", 3, notes="more")) == (409, "REVISE_LIMIT")
    assert web.decide(run_id, "reject", 3).json()["status"] == "rejected_by_human"


def test_a_draft_without_points_offers_no_revision(store: PostgresStore) -> None:  # noqa: F811
    web = Harness(store, cmp=comparison(band="within"))
    run_id = web.paused()
    found = web.get(run_id)
    assert found["revisions_left"] == 0
    assert code(web.decide(run_id, "revise", 1, notes="shorter")) == (409, "REVISE_LIMIT")
    assert web.decide(run_id, "approve", 1).json()["status"] == "approved"


def test_an_expired_approval_is_refused(web: Harness) -> None:
    from datetime import UTC, datetime, timedelta

    run_id = web.paused()
    web.service.clock = lambda: datetime.now(UTC) + timedelta(days=8)
    for _ in range(2):  # the one that finds it, and one after it is recorded
        assert code(web.decide(run_id, "approve", 1)) == (409, "EXPIRED")
    found = web.get(run_id)
    assert found["status"] == "expired" and found["reason_code"] == "EXPIRED"
    assert found["report"] is None and found["draft"] is None


def later() -> Any:
    from datetime import UTC, datetime, timedelta

    return datetime.now(UTC) + timedelta(days=8)


def recorded(migrated: Path, run_id: str) -> Any:
    query = "SELECT status, finished_at IS NOT NULL FROM checkpoints.runs WHERE thread_id = %s"
    return rows(migrated, query.replace("%s", f"'{uuid.UUID(run_id)}'"))


@pytest.mark.parametrize("finder", ["get", "events", "sweep"])
def test_whatever_finds_an_expired_run_records_it(
    web: Harness, migrated: Path, finder: str
) -> None:
    run_id = web.paused()
    assert web.service.sweep() == [run_id]  # not yet due: still waiting
    assert recorded(migrated, run_id) == [("awaiting_approval", False)]
    web.service.clock = later
    if finder == "get":
        assert web.get(run_id)["status"] == "expired"
    elif finder == "events":
        assert '"status": "expired"' in events(web, run_id)
    else:
        web.service.sweep()
    assert recorded(migrated, run_id) == [("expired", True)]
    assert web.get(run_id)["status"] == "expired"


def test_unknown_runs_are_not_found(web: Harness) -> None:
    run_id = str(uuid.uuid4())
    assert code(web.client.get(f"/runs/{run_id}", headers=AUTH)) == (404, "NOT_FOUND")
    assert code(web.client.get(f"/runs/{run_id}/events", headers=AUTH)) == (404, "NOT_FOUND")
    assert code(web.decide(run_id, "approve", 1)) == (404, "NOT_FOUND")


# ---- synthetic, limits, failures -----------------------------------------------------------------


def test_synthetic_must_be_stated_unless_real_data_is_allowed(
    web: Harness,
    store: PostgresStore,  # noqa: F811
) -> None:
    assert code(web.create(synthetic=False)) == (403, "SYNTHETIC_REQUIRED")
    local = Harness(
        store,
        config={"MODEL_PROVIDER": "ollama", "ALLOW_REAL_USER_DATA": "true"},
    )
    assert local.create(synthetic=False).status_code == 202


def test_at_most_two_runs_are_active(web: Harness) -> None:
    assert [web.create().status_code for _ in range(2)] == [202, 202]
    assert code(web.create()) == (429, "SERVER_BUSY")
    web.jobs.run()
    assert web.create().status_code == 202


def test_ten_new_runs_an_hour(web: Harness, migrated: Path) -> None:
    for _ in range(10):
        web.paused()
    assert code(web.create()) == (429, "RATE_LIMITED")
    from pgsupport import connect

    with connect(migrated, "admin") as admin:
        admin.execute("UPDATE checkpoints.runs SET created_at = now() - interval '61 minutes'")
    assert web.create().status_code == 202


def test_the_daily_spend_cap_counts_reservations_and_survives_a_restart(
    web: Harness,
    store: PostgresStore,  # noqa: F811
) -> None:
    outcome, a = store.admit("a", amount=1.5, cap=2.0)
    assert outcome == "new"
    assert store.admit("b", amount=1.0, cap=2.0) == ("spend", None)  # a's still counts
    store.settle_spend(a, 0.25)
    outcome, b = PostgresStore(store.args).admit("b", amount=1.0, cap=2.0)
    assert outcome == "new"
    store.settle_spend(b, 2.0)
    assert code(Harness(store).create()) == (429, "SPEND_LIMIT")


def test_the_model_quota_stops_new_runs(web: Harness, store: PostgresStore) -> None:  # noqa: F811
    used = Harness(store, quota_exhausted=lambda: True)
    assert code(used.create()) == (503, "MODEL_QUOTA")


def test_a_database_failure_is_503_without_driver_text(
    web: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg

    def down(*_a: Any) -> None:
        raise psycopg.OperationalError("DRIVERMARKER host=secret")

    monkeypatch.setattr(web.service.store, "get_run", down)
    found = web.client.get(f"/runs/{uuid.uuid4()}", headers=AUTH)
    assert code(found) == (503, "DB_UNAVAILABLE") and "DRIVERMARKER" not in found.text


def test_an_unexpected_failure_is_a_plain_500(
    web: Harness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_a: Any) -> None:
        raise RuntimeError("BOOMMARKER")

    monkeypatch.setattr(web.service.store, "get_run", broken)
    found = web.client.get(f"/runs/{uuid.uuid4()}", headers=AUTH)
    assert code(found) == (500, "INTERNAL") and "BOOMMARKER" not in found.text
    assert "BOOMMARKER" in caplog.text


def test_a_job_that_dies_leaves_the_run_in_error_and_frees_its_slot(web: Harness) -> None:
    def broken() -> Any:
        raise RuntimeError("no tools")

    web.service.make_tools = broken
    ids = [str(uuid.uuid4()) for _ in range(3)]
    for run_id in ids:
        assert web.create(run_id).status_code == 202
        web.jobs.run()
        assert web.get(run_id)["status"] == "error"


def test_a_failed_run_reports_a_code_not_text(web: Harness) -> None:
    def echo(prompt: str) -> str:
        raise RuntimeError("PROVIDERMARKER")

    web.model.parse = echo
    run_id = web.paused()
    found = web.get(run_id)
    assert (found["status"], found["reason_code"]) == ("error", "MODEL_UNAVAILABLE")
    assert "PROVIDERMARKER" not in json.dumps(found)


# ---- events --------------------------------------------------------------------------------------


def events(web: Harness, run_id: str) -> str:
    found = web.client.get(f"/runs/{run_id}/events", headers=AUTH)
    assert found.status_code == 200
    assert found.headers["content-type"].startswith("text/event-stream")
    return found.text


def test_events_carry_status_step_and_code_built_facts(web: Harness) -> None:
    run_id = str(uuid.uuid4())
    web.create(run_id, message=ASK + " RAWMARKER")
    web.service.sleep = lambda _s: web.jobs.run()  # the run moves while the stream is open
    web.service.poll_s = 0.01
    text = events(web, run_id)
    sent = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]
    assert [e["status"] for e in sent] == ["running", "awaiting_approval"]
    keys = {"status", "step", "subject", "asking", "records", "widening", "range"}
    assert all(set(e) == keys | {"rewriting", "checks"} for e in sent)
    assert sent[-1]["step"] == "human_approval"
    assert sent[-1]["asking"] == "$520" and sent[-1]["checks"]["figures"] is True
    # nothing the renter or the model wrote (AC-91)
    assert "RAWMARKER" not in text
    draft_lines = [s for s in web.get(run_id)["view"]["sections"] for s in s["lines"]]
    assert draft_lines and not any(line in text for line in draft_lines)


def test_too_many_streams_are_refused(web: Harness) -> None:
    run_id = web.paused()
    web.service.streams = api.MAX_STREAMS
    found = web.client.get(f"/runs/{run_id}/events", headers=AUTH)
    assert code(found) == (429, "TOO_MANY_STREAMS")


# ---- housekeeping --------------------------------------------------------------------------------


def test_purge_also_drops_old_spend_rows(
    web: Harness, store: PostgresStore, migrated: Path
) -> None:  # noqa: F811
    from pgsupport import connect

    store.admit("old", amount=0.0, cap=2.0)
    age(migrated, "old", 31)
    with connect(migrated, "admin") as admin:
        admin.execute("UPDATE checkpoints.spend SET day = (now() AT TIME ZONE 'UTC')::date - 31")
    store.purge(apply=True)
    assert rows(migrated, "SELECT count(*) FROM checkpoints.spend") == [(0,)]


def test_serve_refuses_to_start_without_a_token() -> None:
    said: list[str] = []
    env = {**CONFIG, **settings(Path("/nonexistent"))}
    assert api.serve(env, port=0, live=False, say=said.append) == 2
    assert any("FAIRRENT_API_TOKEN" in line for line in said)


# ---- review findings -----------------------------------------------------------------------------


SECRET = "Abcd_efgh_(ijkl)_mnop_#qrst"


def test_a_secret_in_revise_notes_is_redacted_before_it_is_cleaned(
    store: PostgresStore, migrated: Path
) -> None:
    web = Harness(store, redactor=Redactor.from_env({"FAIRRENT_API_PASSWORD": SECRET}))
    run_id = web.paused()
    assert web.decide(run_id, "revise", 1, notes=f"use {SECRET} please").status_code == 202
    web.jobs.run()
    seen = "".join(web.model.prompts) + stored_bytes(migrated).decode("latin-1")
    for piece in ("Abcd", "efgh", "ijkl", "mnop", "qrst"):
        assert piece not in seen
    assert "[REDACTED]" in seen or "REDACTED" in seen


def test_serve_redacts_logs_quiets_libraries_and_sweeps(
    store: PostgresStore,
    migrated: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import uvicorn

    store.started("left-behind")
    env = {**CONFIG, **settings(migrated), "FAIRRENT_API_TOKEN": TOKEN, "FAIRRENT_APPROVER": "A"}
    logging.getLogger("httpx").setLevel(logging.NOTSET)
    seen: dict[str, Any] = {}

    def fake_run(app: Any, **kw: Any) -> None:
        seen.update(kw, quiet=logging.getLogger("httpx").level)
        logging.getLogger("uvicorn.error").error("boom %s", TOKEN)

    monkeypatch.setattr(uvicorn, "run", fake_run)
    said: list[str] = []
    with caplog.at_level(logging.ERROR):
        assert api.serve(env, port=1234, live=False, say=said.append, log_file=tmp_path / "l") == 0
    assert seen["host"] == "127.0.0.1" and seen["quiet"] >= logging.WARNING
    assert "boom" in caplog.text and TOKEN not in caplog.text
    assert rows(migrated, "SELECT status FROM checkpoints.runs") == [("error",)]


def test_settling_one_job_leaves_a_dead_jobs_reservation(web: Harness, migrated: Path) -> None:
    web.service.store.admit("r", amount=0.2, cap=2.0)  # this job dies and is never settled
    second = web.service.store.reserve("r", amount=0.3, cap=2.0)
    assert second is not None
    web.service.store.settle_spend(second, 0.04)
    assert rows(migrated, "SELECT round(sum(usd)::numeric, 2)::text FROM checkpoints.spend") == [
        ("0.24",)
    ]


def test_a_client_that_leaves_at_once_frees_its_stream_slot(web: Harness) -> None:
    import asyncio

    run_id = web.paused()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": f"/runs/{run_id}/events",
        "raw_path": f"/runs/{run_id}/events".encode(),
        "query_string": b"",
        "headers": [(b"host", b"127.0.0.1"), (b"authorization", f"Bearer {TOKEN}".encode())],
        "server": ("127.0.0.1", 80),
        "client": ("127.0.0.1", 1),
    }
    app = api.create_app(web.service)

    async def leave_at_once() -> None:
        sent = iter([{"type": "http.request", "body": b"", "more_body": False}])

        async def receive() -> Any:
            return next(sent, {"type": "http.disconnect"})

        async def send(_message: Any) -> None:
            await asyncio.sleep(0)  # a real server's send can yield, and be cancelled there

        await app(dict(scope), receive, send)

    for _ in range(api.MAX_STREAMS):
        asyncio.run(leave_at_once())
    assert web.service.streams == 0


@pytest.mark.parametrize(
    "cmp,status,reason",
    [
        ({"error": {"code": "OUT_OF_COVERAGE", "message": "m", "retryable": False}},
         "rejected_request", "OUT_OF_COVERAGE"),
        ({**comparison(), "basis": "median", "available": False, "reason": "no_rows"},
         "insufficient_data", "NO_ROWS"),
    ],
)  # fmt: skip
def test_every_ending_has_a_reason_code(
    store: PostgresStore, migrated: Path, cmp: Any, status: str, reason: str
) -> None:
    web = Harness(store, cmp=cmp)
    found = web.get(web.paused())
    assert (found["status"], found["reason_code"]) == (status, reason)


def test_a_revise_with_no_model_quota_left_keeps_the_draft(web: Harness) -> None:
    run_id = web.paused()
    web.service.quota_exhausted = lambda: True
    assert code(web.decide(run_id, "revise", 1, notes="shorter")) == (503, "MODEL_QUOTA")
    assert web.get(run_id)["status"] == "awaiting_approval" and web.jobs.waiting == []


def test_one_unreadable_run_does_not_stop_the_sweep(
    web: Harness, migrated: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from pgsupport import connect

    bad, good = web.paused(), web.paused()
    with connect(migrated, "admin") as admin:
        admin.execute(
            "UPDATE checkpoints.checkpoint_blobs SET type = 'pickle' WHERE thread_id = %s", (bad,)
        )
    with caplog.at_level(logging.ERROR):
        assert web.service.sweep() == [good]
    assert bad in caplog.text


def test_requests_leave_database_connections_for_running_jobs(
    web: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time
    from contextlib import contextmanager

    run_id = web.paused()
    real, lock, open_now, peak = web.service.store._connect, threading.Lock(), [0], [0]

    @contextmanager
    def counted() -> Any:
        with lock:
            open_now[0] += 1
            peak[0] = max(peak[0], open_now[0])
        try:
            with real() as conn:
                time.sleep(0.02)
                yield conn
        finally:
            with lock:
                open_now[0] -= 1

    monkeypatch.setattr(web.service.store, "_connect", counted)
    threads = [threading.Thread(target=web.service.view, args=(run_id,)) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert 0 < peak[0] <= 3


@pytest.mark.parametrize("body", [b"{", b"\xff\xfe"])
def test_a_body_that_is_not_json_is_invalid(web: Harness, body: bytes) -> None:
    headers = {**AUTH, "Content-Type": "application/json", "Idempotency-Key": str(uuid.uuid4())}
    assert code(web.client.post("/runs", content=body, headers=headers)) == (422, "INVALID")


def test_a_revise_respects_the_busy_and_spend_limits(web: Harness) -> None:
    run_id = web.paused()
    assert [web.create().status_code for _ in range(2)] == [202, 202]
    assert code(web.decide(run_id, "revise", 1, notes="x")) == (429, "SERVER_BUSY")
    web.jobs.run()
    web.service.store.admit("big", amount=5.0, cap=10.0)
    assert code(web.decide(run_id, "revise", 1, notes="x")) == (429, "SPEND_LIMIT")
    assert web.get(run_id)["status"] == "awaiting_approval"


def test_notes_never_appear_in_events(web: Harness) -> None:
    run_id = web.paused()
    assert web.decide(run_id, "revise", 1, notes="NOTEMARKER").status_code == 202
    web.service.sleep = lambda _s: web.jobs.run()
    web.service.poll_s = 0.01
    assert "NOTEMARKER" not in events(web, run_id)


def test_a_database_failure_during_the_sweep_is_not_swallowed(
    web: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg

    web.paused()

    def down(_run_id: str) -> Any:
        raise psycopg.OperationalError("gone")

    monkeypatch.setattr(web.service.store, "lock", down)
    with pytest.raises(psycopg.OperationalError):
        web.service.sweep()


@pytest.mark.parametrize("fails", ["parse", "writer", "code after a reply"])
def test_a_job_whose_cost_is_unknown_keeps_its_reservation(
    web: Harness, migrated: Path, fails: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    def broken(prompt: str) -> str:
        raise RuntimeError("the call may have been billed")

    web.service.cfg = replace(web.service.cfg, tier="paid")  # prices are not supplied yet
    if fails == "code after a reply":
        monkeypatch.setattr("fairrent.agent.rules.caveats", broken)
    else:
        setattr(web.model, fails, broken)
    assert web.get(web.paused())["status"] == "error"
    held = rows(migrated, "SELECT usd::text, is_open FROM checkpoints.spend")
    assert held == [("0.25", True)]


# ---- the draft as data, for the frontend (AC-94, AC-95) ------------------------------------------


def test_the_view_is_the_draft_as_data_and_follows_its_version(web: Harness) -> None:
    run_id = web.paused()
    first = web.get(run_id)
    view = first["view"]
    assert set(view) == {
        "subject", "asking", "basis", "basis_label", "records", "median", "gap", "verdict",
        "verdict_text", "percentile", "fair_range", "nearby_cheaper", "nearby_compared",
        "nearby_baseline", "nearby_shown",
        "sections", "caveats", "sources", "range",
    }  # fmt: skip
    assert view["asking"] == "$520" and view["verdict"] in ("below", "within", "above")
    for text in (view["verdict_text"], view["median"], view["gap"], *view["caveats"]):
        assert text in first["draft"]
    assert view["sections"][0]["title"] == "What this means"
    assert all(view["sources"]) and first["revisions_left"] == 2
    assert first["approval_stamp"] is None

    for version, left in ((1, 1), (2, 0)):
        assert web.decide(run_id, "revise", version, notes="shorter").status_code == 202
        assert web.get(run_id)["view"] is None  # redrafting: nothing to show
        web.jobs.run()
        assert web.get(run_id)["revisions_left"] == left

    assert web.decide(run_id, "approve", 3).status_code == 200
    done = web.get(run_id)
    assert done["view"]["asking"] == "$520" and "Approved by" in done["approval_stamp"]
    assert done["revisions_left"] is None


def test_a_rejected_run_shows_no_view(web: Harness) -> None:
    run_id = web.paused()
    assert web.decide(run_id, "reject", 1).status_code == 200
    found = web.get(run_id)
    assert found["view"] is None and found["revisions_left"] is None


def retry_after(response: Any) -> int:
    assert response.status_code == 429, response.text
    return int(response.headers["retry-after"])


def test_every_429_says_when_to_retry(web: Harness) -> None:
    run_id = web.paused()
    web.service.streams = api.MAX_STREAMS
    assert retry_after(web.client.get(f"/runs/{run_id}/events", headers=AUTH)) > 0
    web.service.streams = 0
    assert [web.create().status_code for _ in range(2)] == [202, 202]
    assert retry_after(web.create()) > 0  # busy
    web.jobs.run()
    web.service.store.admit("big", amount=5.0, cap=10.0)
    assert 0 < retry_after(web.create()) <= 86_400  # spend, until the day turns


def test_the_hourly_limit_says_when_the_oldest_run_drops_out(web: Harness) -> None:
    for _ in range(10):
        web.paused()
    assert 3500 < retry_after(web.create()) <= 3600


def test_the_view_and_the_report_carry_the_data_credits(web: Harness) -> None:
    from fairrent.agent import rules

    run_id = web.paused()
    found = web.get(run_id)
    for credit in rules.CREDITS["NSW"]:
        assert credit in found["draft"]
        assert any(credit in line for line in found["view"]["sources"])
    assert web.decide(run_id, "approve", 1).status_code == 200
    done = web.get(run_id)
    assert done["approval_stamp"].startswith("Approved by ") and "*" not in done["approval_stamp"]
    assert all(credit in done["report"] for credit in rules.CREDITS["NSW"])


def test_an_expired_run_shows_no_view(web: Harness) -> None:
    run_id = web.paused()
    web.service.clock = lambda: datetime.now(UTC) + timedelta(days=8)
    found = web.get(run_id)
    assert found["status"] == "expired"
    assert found["view"] is None and found["revisions_left"] is None


def test_a_browser_on_the_allowed_origin_can_read_retry_after(
    store: PostgresStore,  # noqa: F811
) -> None:
    made = Harness(store, settings={"cors_origin": "http://localhost:3000"})
    made.service.streams = api.MAX_STREAMS
    found = made.client.get(
        f"/runs/{uuid.uuid4()}/events", headers={**AUTH, "Origin": "http://localhost:3000"}
    )
    assert "retry-after" in found.headers.get("access-control-expose-headers", "").lower()


# ---- structured input: the form's values go to code (AC-100, ADR-0021) ------------------------

# an area name that appears nowhere else, so any trace of it in a prompt is a leak
FORM = {
    "area_text": "Zyxwood Heights",
    "bedrooms": 2,
    "dwelling_type": "unit",
    "asking_weekly_rent_aud": 520,
}


def ask_form(made: Harness, run_id: str | None = None, **over: Any) -> Any:
    key = run_id or str(uuid.uuid4())
    body = {"request": {**FORM, **over}, "synthetic": True}
    return made.client.post("/runs", json=body, headers={**AUTH, "Idempotency-Key": key})


def test_form_values_skip_the_parse_call_and_reach_no_prompt(web: Harness) -> None:
    run_id = str(uuid.uuid4())
    assert ask_form(web, run_id).status_code == 202
    web.jobs.run()
    found = web.get(run_id)
    assert found["status"] == "awaiting_approval" and found["usage"]["llm_calls"] == 1
    assert len(web.model.prompts) == 1
    assert not web.model.prompts[0].startswith("You read a renter")
    assert "Zyxwood" not in web.model.prompts[0]
    assert web.decide(run_id, "approve", 1).status_code == 200


def test_form_and_message_runs_draft_from_the_same_prompt(web: Harness) -> None:
    web.paused()
    assert ask_form(web).status_code == 202
    web.jobs.run()
    parse, from_message, from_form = web.model.prompts
    assert parse.startswith("You read a renter") and from_form == from_message


@pytest.mark.parametrize(
    "body,field",
    [
        ({"synthetic": True}, "body"),
        ({"synthetic": True, "message": ASK, "request": FORM}, "body"),
        ({"synthetic": True, "request": {**FORM, "bedrooms": 7}}, "bedrooms"),
        ({"synthetic": True, "request": {**FORM, "bedrooms": "2"}}, "bedrooms"),
        ({"synthetic": True, "request": {**FORM, "asking_weekly_rent_aud": 49}},
         "asking_weekly_rent_aud"),
        ({"synthetic": True, "request": {**FORM, "dwelling_type": "castle"}}, "dwelling_type"),
        ({"synthetic": True, "request": {**FORM, "area_text": "  "}}, "area_text"),
        ({"synthetic": True, "request": {**FORM, "area_text": "x" * 81}}, "area_text"),
        ({"synthetic": True, "request": {**FORM, "area_text": "a<b>; DROP"}}, "area_text"),
        ({"synthetic": True, "request": {**FORM, "as_of": "2020-01-01"}}, "as_of"),
        ({"synthetic": True, "request": {**FORM, "area_text": "()"}}, "area_text"),
    ],
)  # fmt: skip
def test_a_bad_body_is_refused_and_does_not_count(
    web: Harness, body: dict[str, Any], field: str
) -> None:
    for _ in range(11):
        found = web.client.post(
            "/runs", json=body, headers={**AUTH, "Idempotency-Key": str(uuid.uuid4())}
        )
        assert code(found) == (422, "INVALID") and found.json()["error"]["fields"] == [field]
    for _ in range(10):  # the hourly limit is untouched
        web.paused()


@pytest.mark.parametrize(("area", "named"), [("3216", "Victoria"), ("2999", None)])
def test_an_uncovered_run_names_the_state_and_nothing_else(
    store: PostgresStore,  # noqa: F811
    area: str,
    named: str | None,
) -> None:
    nowhere = {"error": {"code": "OUT_OF_COVERAGE", "message": "no", "retryable": False}}
    made = Harness(store, cmp=nowhere)
    run_id = str(uuid.uuid4())
    assert ask_form(made, run_id, area_text=area).status_code == 202
    made.jobs.run()
    assert made.get(run_id)["uncovered_state"] == named


def test_every_started_run_counts_even_when_out_of_coverage(store: PostgresStore) -> None:  # noqa: F811
    nowhere = {"error": {"code": "OUT_OF_COVERAGE", "message": "no", "retryable": False}}
    made = Harness(store, cmp=nowhere)
    for _ in range(10):
        run_id = str(uuid.uuid4())
        assert ask_form(made, run_id).status_code == 202
        made.jobs.run()
        assert made.get(run_id)["reason_code"] == "OUT_OF_COVERAGE"
    assert code(ask_form(made)) == (429, "RATE_LIMITED")
    assert ask_form(made, run_id).status_code == 202  # a repeat of a run is not a new one


def test_an_ambiguous_suburb_ends_without_any_model_call(store: PostgresStore) -> None:  # noqa: F811
    two = {"error": {"code": "AMBIGUOUS_AREA", "message": "two", "retryable": False,
                     "candidates": ["A (North)", "A (South)"]}}  # fmt: skip
    made = Harness(store, cmp=two)
    run_id = str(uuid.uuid4())
    assert ask_form(made, run_id).status_code == 202
    made.jobs.run()
    found = made.get(run_id)
    assert (found["status"], found["reason_code"]) == ("needs_clarification", "AMBIGUOUS_AREA")
    assert found["missing"] == ["A (North)", "A (South)"] and made.model.prompts == []


def test_an_unrecorded_replay_request_says_so(web: Harness) -> None:
    def gap(prompt: str) -> str:
        raise MissingRecording("no recording for this prompt")

    web.model.writer = gap
    run_id = str(uuid.uuid4())
    assert ask_form(web, run_id).status_code == 202
    web.jobs.run()
    found = web.get(run_id)
    assert (found["status"], found["reason_code"]) == ("error", "NO_RECORDING")
    web.model.parse = gap
    message = str(uuid.uuid4())
    assert web.create(message).status_code == 202
    web.jobs.run()
    assert web.get(message)["reason_code"] == "NO_RECORDING"


def test_a_redraft_that_cannot_run_returns_the_same_draft_for_review(web: Harness) -> None:
    run_id = str(uuid.uuid4())
    assert ask_form(web, run_id).status_code == 202
    web.jobs.run()
    before = web.get(run_id)

    def gap(prompt: str) -> str:
        raise MissingRecording("no recording for this prompt")

    web.model.writer = gap
    assert web.decide(run_id, "revise", 1, notes="Shorter.").status_code == 202
    web.jobs.run()
    after = web.get(run_id)
    assert (after["status"], after["reason_code"]) == ("awaiting_approval", None)
    assert after["redraft_error"] == "NO_RECORDING" and before["redraft_error"] is None
    for key in ("draft", "draft_version", "view", "expires_at"):
        assert after[key] == before[key], key
    assert after["revisions_left"] == before["revisions_left"] - 1
    assert web.decide(run_id, "approve", 1).status_code == 200
    done = web.get(run_id)
    assert done["status"] == "approved" and done["redraft_error"] is None


def test_a_kept_draft_after_an_unknown_cost_keeps_its_reservation(
    web: Harness, migrated: Path
) -> None:
    from dataclasses import replace

    web.service.cfg = replace(web.service.cfg, tier="paid")
    run_id = web.paused()
    before = rows(migrated, "SELECT usd::text, is_open FROM checkpoints.spend ORDER BY 1, 2")

    def broken(prompt: str) -> str:
        raise RuntimeError("the call may have been billed")

    web.model.writer = broken
    assert web.decide(run_id, "revise", 1, notes="Shorter.").status_code == 202
    web.jobs.run()
    assert web.get(run_id)["redraft_error"] == "MODEL_UNAVAILABLE"
    after = rows(migrated, "SELECT usd::text, is_open FROM checkpoints.spend ORDER BY 1, 2")
    assert len(after) == len(before) + 1 and any(is_open for _usd, is_open in after)


@pytest.mark.parametrize("area", ["Brighton-Le-Sands", "O'Sullivan's Beach (North)", "2300"])
def test_real_area_names_and_a_studio_are_accepted(web: Harness, area: str) -> None:
    assert ask_form(web, area_text=area, bedrooms=0).status_code == 202


def test_a_secret_typed_as_the_area_never_reaches_state_or_tools(web: Harness) -> None:
    web.service.redactor.register("abc123secretarea")
    run_id = str(uuid.uuid4())
    assert ask_form(web, run_id, area_text="abc123secretarea").status_code == 202
    web.jobs.run()
    state, _ = web.service._snapshot(run_id)
    assert state["request"] and "abc123secretarea" not in str(state)
    assert web.tools.calls and "abc123secretarea" not in str(web.tools.calls)


def test_a_providers_limit_holds_no_spend_reservation(web: Harness, migrated: Path) -> None:
    from dataclasses import replace

    def limited(prompt: str) -> str:
        error = Exception("429 GenerateRequestsPerDay exceeded")
        error.status_code = 429  # type: ignore[attr-defined]
        raise error

    web.service.cfg = replace(web.service.cfg, tier="paid")
    web.model.writer = limited
    assert web.get(web.paused())["reason_code"] == "MODEL_QUOTA"
    held = rows(migrated, "SELECT is_open FROM checkpoints.spend")
    assert held == [(False,)]


# ---- what the facts say at the steps a real run sends (AC-121) -----------------------------------


def watch_model(web: Harness, run_id: str) -> list[dict[str, Any]]:
    """The event as it stands each time the model is asked, from inside the run."""
    seen: list[dict[str, Any]] = []
    parse, writer = web.model.parse, web.model.writer

    def spy(answer: Callable[[str], str]) -> Callable[[str], str]:
        def asked(prompt: str) -> str:
            seen.append(web.service.progress(run_id))
            return answer(prompt)

        return asked

    web.model.parse, web.model.writer = spy(parse), spy(writer)
    return seen


def test_the_range_and_count_reach_the_stream_while_the_draft_is_written(web: Harness) -> None:
    run_id = str(uuid.uuid4())
    seen = watch_model(web, run_id)
    web.create(run_id)
    web.jobs.run()
    reading, writing = seen[0], seen[-1]
    assert reading["step"] == "understand_request" and reading["subject"] is None
    assert writing["step"] == "draft_report" and writing["status"] == "running"
    assert writing["records"] > 0 and writing["range"]["asking"] == "$520"


def test_a_redraft_is_never_shown_as_ready_before_it_is_written(web: Harness) -> None:
    run_id = web.paused()
    web.decide(run_id, "revise", 1, notes="shorter")
    # the job has not started: the saved state still waits at the approval step
    first = web.service.progress(run_id)
    assert (first["status"], first["step"], first["checks"]) == ("running", "draft_report", None)
    web.jobs.run()
    done = web.service.progress(run_id)
    assert (done["status"], done["step"]) == ("awaiting_approval", "human_approval")

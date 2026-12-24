"""The public-mode API (SPEC 15, AC-127 to AC-131). A throwaway hosted database, stubbed tools,
no model."""

from __future__ import annotations

import io
import logging
import traceback
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fairrent import api, public_api, public_store
from fairrent.adapters.nsw_bond import AreaIndex
from fairrent.config import Config
from fairrent.public_store import PublicStore, PurgeStore, role_problems
from fairrent.redact import Redactor, install_logging_redaction
from hostedsupport import host_env, hosted_cluster
from pgsupport import connect
from test_api import AUTH, TOKEN, Jobs, code
from test_checkpoints import rows, stored_bytes
from test_graph import FakeTools, comparison

CONFIG = Config("none", "none", "local", True, None, None, "Australia/Sydney")
FORM = {
    "area_text": "2300", "bedrooms": 2, "dwelling_type": "unit", "asking_weekly_rent_aud": 700,
}  # fmt: skip
TYPED = "Zed Qwerty 0400"
SECRET = "address-secret-" + "0123456789abcdef" * 2
MINE, THEIRS = "a1" * 32, "b2" * 32
HOME, ELSEWHERE = "203.0.113.7", "198.51.100.9"


@pytest.fixture(scope="module")
def cluster() -> Iterator[Path]:
    with hosted_cluster() as base:
        yield base


class Harness:
    def __init__(self, base: Path) -> None:
        self.jobs = Jobs()
        self.tools = FakeTools(
            {
                "compare_rent": comparison(),
                "nearby_areas": {"nearby": [], "reason": "no_adjacency_data", "source": "nsw"},
                "rent_stats": {"error": {"code": "INTERNAL", "message": "x", "retryable": False}},
            }
        )
        self.service = public_api.PublicService(
            CONFIG,
            token=TOKEN,
            address_secret=SECRET.encode(),
            store=PublicStore.from_env(host_env(base)),
            purger=PurgeStore.from_env(host_env(base)),
            redactor=Redactor(),
            areas=AreaIndex(frozenset({"2300"}), {}),
            make_tools=lambda: self.tools,
            submit=self.jobs,
        )
        app = public_api.create_app(self.service)
        self.client = TestClient(app, base_url="http://127.0.0.1")

    def headers(
        self, visitor: str | None, address: str | None = HOME, **more: str
    ) -> dict[str, str]:
        mine = {} if visitor is None else {"X-FairRent-Visitor": visitor}
        if address is not None:
            mine["X-FairRent-Address"] = address
        return {**AUTH, **mine, **more}

    def create(
        self,
        body: Any = None,
        key: str | None = None,
        visitor: str | None = MINE,
        address: str | None = HOME,
    ) -> Any:
        headers = self.headers(visitor, address, **{"Idempotency-Key": key or str(uuid.uuid4())})
        return self.client.post(
            "/runs", json={"request": FORM} if body is None else body, headers=headers
        )

    def paused(self) -> str:
        made = self.create()
        assert made.status_code == 202, made.text
        self.jobs.run()
        return str(made.json()["run_id"])

    def get(self, run_id: str) -> dict[str, Any]:
        found = self.client.get(f"/runs/{run_id}", headers=self.headers(MINE))
        assert found.status_code == 200, found.text
        return found.json()  # type: ignore[no-any-return]

    def decide(self, run_id: str, body: dict[str, Any], visitor: str | None = MINE) -> Any:
        return self.client.post(
            f"/runs/{run_id}/decision", json=body, headers=self.headers(visitor)
        )


@pytest.fixture
def web(cluster: Path) -> Iterator[Harness]:
    with connect(cluster, "admin") as admin:
        admin.execute(
            "TRUNCATE checkpoints.runs, checkpoints.rate_hits, checkpoints.checkpoints, "
            "checkpoints.checkpoint_blobs, checkpoints.checkpoint_writes"
        )
    yield Harness(cluster)


def test_a_run_reaches_approval_with_no_model_and_is_approved(web: Harness) -> None:
    run_id = web.paused()
    seen = web.get(run_id)
    assert seen["status"] == "awaiting_approval" and seen["usage"]["llm_calls"] == 0
    assert seen["revisions_left"] == 0 and "negotiation" not in seen["draft"].lower()
    assert seen["report"] is None
    done = web.decide(run_id, {"decision": "approve", "draft_version": seen["draft_version"]})
    assert done.status_code == 200
    final = web.get(run_id)
    assert final["approval_stamp"].startswith("Approved by the person who asked on ")


@pytest.mark.parametrize(
    "body",
    [
        {"message": "2-bed unit in 2300 at $700"},
        {"request": FORM, "message": TYPED},
        {"request": FORM, "synthetic": True},
        {"request": {**FORM, "notes": TYPED}},
        {"request": FORM, "notes": TYPED},
        {},
    ],
)
def test_only_the_form_is_accepted(web: Harness, cluster: Path, body: dict[str, Any]) -> None:
    before = rows(cluster, "SELECT count(*) FROM checkpoints.runs")
    refused = web.create(body)
    assert code(refused) == (422, "INVALID") and "Zed" not in refused.text
    assert rows(cluster, "SELECT count(*) FROM checkpoints.runs") == before
    assert web.jobs.waiting == []


@pytest.mark.parametrize(
    "extra",
    [{"decision": "revise", "notes": TYPED}, {"decision": "approve", "notes": TYPED}],
)
def test_a_change_cannot_be_asked_for(web: Harness, extra: dict[str, Any]) -> None:
    run_id = web.paused()
    version = web.get(run_id)["draft_version"]
    refused = web.decide(run_id, {"draft_version": version, **extra})
    assert code(refused) == (422, "INVALID") and "Zed" not in refused.text
    assert web.get(run_id)["status"] == "awaiting_approval"


@pytest.mark.parametrize(
    ("typed", "error", "state"),
    [(TYPED, "OUT_OF_COVERAGE", None), ("3000", "OUT_OF_COVERAGE", "Victoria")],
)
def test_an_unmatched_area_leaves_nothing_behind(
    web: Harness, cluster: Path, typed: str, error: str, state: str | None
) -> None:
    before = rows(cluster, "SELECT count(*) FROM checkpoints.runs")
    refused = web.create({"request": {**FORM, "area_text": typed}})
    assert code(refused) == (422, error) and "Zed" not in refused.text
    assert refused.json()["error"].get("uncovered_state") == state
    assert rows(cluster, "SELECT count(*) FROM checkpoints.runs") == before
    assert web.jobs.waiting == [] and b"Zed Qwerty" not in stored_bytes(cluster)


def test_the_typed_spelling_is_not_kept(web: Harness) -> None:
    web.service.areas = AreaIndex(
        frozenset({"2300"}), {"zedtown": [("NSW", "1", "Zedtown", "2300", 1.0, True)]}
    )
    assert web.create({"request": {**FORM, "area_text": "  zEdToWn "}}).status_code == 202
    web.jobs.run()
    asked = [args["area"] for name, args in web.tools.calls if name == "compare_rent"]
    assert asked == ["Zedtown"]


def test_local_mode_still_takes_text() -> None:
    assert set(api.CreateRun.model_fields) == {"message", "request", "synthetic"}


@pytest.mark.parametrize(
    "body",
    [{"request": FORM, "Zed_0400": 1}, {"request": {**FORM, "Zed_0400": 1}}],
    ids=["outer", "inner"],
)
def test_a_visitors_own_field_name_is_not_echoed(web: Harness, body: dict[str, Any]) -> None:
    refused = web.create(body)
    assert code(refused) == (422, "INVALID") and "Zed" not in refused.text
    assert refused.json()["error"]["fields"] == ["body"]


def test_an_ambiguous_name_offers_the_lists_own_names(web: Harness, cluster: Path) -> None:
    row = ("NSW", "1", "Twin", "2300", 1.0, True)
    web.service.areas = AreaIndex(
        frozenset({"2300"}), {"twin": [row, ("NSW", "2", "Twin", "2060", 1.0, True)]}
    )
    before = rows(cluster, "SELECT count(*) FROM checkpoints.runs")
    refused = web.create({"request": {**FORM, "area_text": "tWIN"}})
    assert code(refused) == (422, "AMBIGUOUS_AREA") and "tWIN" not in refused.text
    assert refused.json()["error"]["candidates"] == ["Twin", "Twin"]
    assert rows(cluster, "SELECT count(*) FROM checkpoints.runs") == before


def test_no_local_model_setting_decides_who_may_ask(web: Harness) -> None:
    web.service.cfg = replace(CONFIG, allow_real_user_data=False)
    assert web.create().status_code == 202


# ---- whose run it is (AC-130) -----------------------------------------------------------------

READS = ("/runs/{}", "/runs/{}/events")


@pytest.mark.parametrize("visitor", [THEIRS, None, "", "nonsense", MINE.upper()])
def test_nobody_else_can_read_or_decide_a_run(web: Harness, visitor: str | None) -> None:
    run_id = web.paused()
    version = web.get(run_id)["draft_version"]
    unknown = web.client.get(f"/runs/{uuid.uuid4()}", headers=web.headers(visitor))
    for path in READS:
        refused = web.client.get(path.format(run_id), headers=web.headers(visitor))
        assert (refused.status_code, refused.content) == (404, unknown.content)
    for decision in ("approve", "reject"):
        body = {"decision": decision, "draft_version": version}
        assert code(web.decide(run_id, body, visitor)) == (404, "NOT_FOUND")
    assert web.get(run_id)["status"] == "awaiting_approval"


def test_the_run_id_is_the_servers_own(web: Harness, cluster: Path) -> None:
    key = str(uuid.uuid4())
    mine = web.create(key=key).json()["run_id"]
    assert mine != key and web.create(key=key).json()["run_id"] == mine  # same owner, same run
    web.jobs.run()
    other = web.create(key=key, visitor=THEIRS)
    assert other.status_code == 202 and other.json()["run_id"] != mine
    # another visitor's run id, replayed as a key, is just a key
    web.jobs.run()
    assert web.create(key=mine, visitor=THEIRS).json()["run_id"] != mine


def test_only_the_hash_of_the_identity_is_stored(web: Harness, cluster: Path) -> None:
    web.paused()
    assert rows(cluster, "SELECT count(*) FROM checkpoints.runs WHERE owner_hash IS NULL") == [(0,)]
    assert MINE.encode() not in stored_bytes(cluster)


def test_a_run_with_no_owner_is_nobodys(web: Harness, cluster: Path) -> None:
    run_id = web.paused()
    with connect(cluster, "admin") as admin:
        admin.execute("UPDATE checkpoints.runs SET owner_hash = NULL")
    refused = web.client.get(f"/runs/{run_id}", headers=web.headers(MINE))
    assert code(refused) == (404, "NOT_FOUND")


def test_a_run_cannot_start_without_an_identity(web: Harness, cluster: Path) -> None:
    assert code(web.create(visitor=None)) == (422, "INVALID")
    assert rows(cluster, "SELECT count(*) FROM checkpoints.runs") == [(0,)]


# ---- 24 hours (AC-131) ------------------------------------------------------------------------


def age(cluster: Path, hours: float) -> None:
    with connect(cluster, "admin") as admin:
        admin.execute(
            "UPDATE checkpoints.runs SET created_at = now() - make_interval(secs => %s)",
            (hours * 3600,),
        )


def test_approval_runs_out_with_the_run(web: Harness) -> None:
    run_id = web.paused()
    seen = web.get(run_id)
    left = datetime.fromisoformat(seen["expires_at"]) - datetime.now(UTC)
    assert timedelta(hours=23) < left <= timedelta(hours=24)


def test_an_expired_run_is_gone_before_it_is_deleted(web: Harness, cluster: Path) -> None:
    key = str(uuid.uuid4())
    run_id = web.create(key=key).json()["run_id"]
    web.jobs.run()
    version = web.get(run_id)["draft_version"]
    age(cluster, 24.1)
    for path in READS:
        assert web.client.get(path.format(run_id), headers=web.headers(MINE)).status_code == 404
    body = {"decision": "approve", "draft_version": version}
    assert code(web.decide(run_id, body)) == (404, "NOT_FOUND")
    assert code(web.create(key=key)) == (404, "NOT_FOUND")  # never started a second time
    assert rows(cluster, "SELECT count(*) FROM checkpoints.runs") == [(1,)]


def test_the_purge_deletes_what_has_expired_and_nothing_else(web: Harness, cluster: Path) -> None:
    web.paused()
    age(cluster, 24.1)
    kept = web.paused()
    result = web.service.purge()
    assert len(result.deleted) == 1 and kept not in result.deleted
    for table in ("runs", "checkpoints", "checkpoint_writes", "checkpoint_blobs"):
        query = f"SELECT count(*) FROM checkpoints.{table} WHERE thread_id <> '{kept}'"  # noqa: S608
        found = rows(cluster, query)
        assert found == [(0,)], table
    assert web.get(kept)["status"] == "awaiting_approval"


def test_the_purge_drops_old_rate_records(web: Harness, cluster: Path) -> None:
    with connect(cluster, "admin") as admin:
        admin.execute(
            "INSERT INTO checkpoints.rate_hits (key, at) VALUES "
            "(%s, now() - interval '61 minutes'), (%s, now())",
            (MINE, THEIRS),
        )
    web.service.purge()
    assert rows(cluster, "SELECT key FROM checkpoints.rate_hits") == [(THEIRS,)]


def test_public_runs_hold_no_spend_rows(web: Harness, cluster: Path) -> None:
    web.paused()
    assert rows(cluster, "SELECT count(*) FROM checkpoints.spend") == [(0,)]


# ---- the roles it runs as (AC-135) ------------------------------------------------------------


@pytest.mark.parametrize("role", ["fairrent_api", "fairrent_tools", "fairrent_purge"])
def test_the_set_up_roles_pass_the_startup_check(cluster: Path, role: str) -> None:
    with connect(cluster, role) as conn:
        assert role_problems(conn) == []


@pytest.mark.parametrize(
    ("change", "undo", "said"),
    [
        ("ALTER ROLE fairrent_api CREATEDB", "ALTER ROLE fairrent_api NOCREATEDB", "CREATEDB"),
        ("ALTER ROLE fairrent_api BYPASSRLS", "ALTER ROLE fairrent_api NOBYPASSRLS", "BYPASSRLS"),
        ("GRANT pg_read_all_data TO fairrent_api", "REVOKE pg_read_all_data FROM fairrent_api",
         "member"),
        ("GRANT CREATE ON SCHEMA checkpoints TO fairrent_api",
         "REVOKE CREATE ON SCHEMA checkpoints FROM fairrent_api", "create"),
    ],
)  # fmt: skip
def test_a_role_with_more_than_its_job_is_refused(
    cluster: Path, change: str, undo: str, said: str
) -> None:
    with connect(cluster, "admin") as admin:
        admin.execute(change)
        try:
            with connect(cluster, "fairrent_api") as conn:
                assert any(said in problem for problem in role_problems(conn))
        finally:
            admin.execute(undo)


# ---- starting the server ----------------------------------------------------------------------


def environment(cluster: Path) -> dict[str, str]:
    return {
        **host_env(cluster),
        "FAIRRENT_API_TOKEN": TOKEN,
        "FAIRRENT_ADDRESS_SECRET": SECRET,
    }


def add_lease(cluster: Path) -> None:
    with connect(cluster, "admin") as admin:
        admin.execute("TRUNCATE rent.nsw_bond_lodgements")
        admin.execute(
            "INSERT INTO rent.nsw_bond_lodgements (lodgement_month, postcode, dwelling_type, "
            "dwelling_code_raw, bedrooms, weekly_rent_aud, source, licence, source_period, "
            "row_hash, dup_seq) VALUES ('2026-11-01', '2300', 'unit', 'F', 2, 500, 'nsw_bonds', "
            "'CC BY 4.0', '2026-11', repeat('a', 64), 1)"
        )


def test_the_server_starts_with_the_areas_that_have_data(
    cluster: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uvicorn

    started: list[Any] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: started.append((app, kw)))
    purged: list[int] = []
    monkeypatch.setattr(public_api.PublicService, "purge", lambda self: purged.append(1))
    add_lease(cluster)
    said: list[str] = []
    assert public_api.serve(environment(cluster), port=8999, live=False, say=said.append) == 0
    assert started[0][1]["host"] == "127.0.0.1" and "no model" in said[-1]
    assert purged == [1]  # at start-up, before it listens


def test_the_server_refuses_an_empty_database(cluster: Path) -> None:
    with connect(cluster, "admin") as admin:
        admin.execute("TRUNCATE rent.nsw_bond_lodgements")
    said: list[str] = []
    assert public_api.serve(environment(cluster), port=8999, live=False, say=said.append) == 2
    assert "no rent data" in said[-1]


def test_the_server_refuses_a_role_with_too_much(cluster: Path) -> None:
    add_lease(cluster)
    said: list[str] = []
    with connect(cluster, "admin") as admin:
        admin.execute("ALTER ROLE fairrent_tools CREATEDB")
        try:
            code_ = public_api.serve(environment(cluster), port=8999, live=False, say=said.append)
        finally:
            admin.execute("ALTER ROLE fairrent_tools NOCREATEDB")
    assert code_ == 2 and "CREATEDB" in said[-1]


# ---- staying up, and saying little -------------------------------------------------------------


def test_the_ownership_check_counts_towards_the_database_cap(web: Harness) -> None:
    run_id = web.paused()
    free: list[int] = []
    real = web.service.store.get_run

    def watched(asked: str) -> Any:
        free.append(web.service._db._value)
        return real(asked)

    web.service.store.get_run = watched  # type: ignore[method-assign]
    web.client.get(f"/runs/{run_id}", headers=web.headers(THEIRS))
    assert free and max(free) < api.MAX_DB_REQUESTS


def test_a_victorian_suburb_is_named_as_victoria(web: Harness) -> None:
    web.service.areas = AreaIndex(
        frozenset({"2300"}), {"vicville": [("VIC", "1", "Vicville", "3000", 1.0, True)]}
    )
    refused = web.create({"request": {**FORM, "area_text": "Vicville"}})
    assert code(refused) == (422, "OUT_OF_COVERAGE")
    assert refused.json()["error"]["uncovered_state"] == "Victoria"


def test_one_failed_purge_does_not_end_the_hourly_one(
    web: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    ran: list[int] = []

    def purge() -> Any:
        ran.append(1)
        if len(ran) == 1:
            raise RuntimeError("secret-detail")

    waits: list[float] = []

    def wait(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) > 2:
            raise SystemExit

    web.service.purge = purge  # type: ignore[method-assign]
    with pytest.raises(SystemExit):
        public_api._purge_hourly(web.service, wait)
    assert len(ran) == 2 and waits[0] == 3600.0
    assert "RuntimeError" in caplog.text and "secret-detail" not in caplog.text


def test_public_logs_name_the_error_and_nothing_it_said() -> None:
    """Through a real logger with redaction installed, which rewrites every record first."""
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.addFilter(public_api.NoDetail())
    logger = logging.Logger("probe")
    logger.addHandler(handler)
    restore = install_logging_redaction(Redactor(), root=logger)
    try:
        try:
            raise ValueError("rent 700 in Zedtown\nhost db.example.net")
        except ValueError:
            logger.error("run %s failed: %s", "r1", traceback.format_exc())
            logger.exception("request failed")
        try:
            raise ExceptionGroup("Zedtown", [ValueError("db.example.net")])
        except ExceptionGroup:
            logger.error("run %s failed: %s", "r2", traceback.format_exc())
    finally:
        restore()
    assert out.getvalue().splitlines() == [
        "run r1 failed: ValueError",
        "request failed (ValueError)",
        "run r2 failed: ExceptionGroup",
    ]


def test_the_server_logs_warnings_and_up_only(
    cluster: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uvicorn

    seen: list[tuple[int, Any]] = []
    root = logging.getLogger()
    before = root.level, list(root.handlers)
    monkeypatch.setattr(
        uvicorn, "run", lambda app, **kw: seen.append((root.level, kw["log_config"]))
    )
    add_lease(cluster)
    root.setLevel(logging.INFO)  # as the command line leaves it
    try:
        public_api.serve(environment(cluster), port=8999, live=False, say=lambda _m: None)
    finally:
        root.setLevel(before[0])
        root.handlers = before[1]
    assert seen == [(logging.WARNING, None)]  # the web server logs through the same filter


# ---- limits (AC-132) ---------------------------------------------------------------------------


def limited(answer: Any, name: str) -> None:
    assert code(answer) == (429, name), answer.text
    assert 0 < int(answer.headers["Retry-After"]) <= 3600


def test_an_address_gets_twenty_run_requests_an_hour(web: Harness, cluster: Path) -> None:
    refused_area = {"request": {**FORM, "area_text": "3000"}}
    for _ in range(19):
        assert web.create(refused_area).status_code == 422  # these count too
    assert web.create().status_code == 202
    web.jobs.run()
    limited(web.create(), "RATE_LIMITED")
    limited(web.create(refused_area), "RATE_LIMITED")
    assert web.create(address=ELSEWHERE).status_code == 202
    assert rows(cluster, "SELECT count(*) FROM checkpoints.rate_hits") == [(21,)]  # no more


def test_the_count_survives_a_restart_and_passes_with_the_hour(cluster: Path, web: Harness) -> None:
    for _ in range(20):
        web.create({"request": {**FORM, "area_text": "3000"}})
    again = Harness(cluster)
    limited(again.create(), "RATE_LIMITED")
    with connect(cluster, "admin") as admin:
        admin.execute("UPDATE checkpoints.rate_hits SET at = now() - interval '61 minutes'")
    # a server that has not already refused this address: the hour is read from the database
    assert Harness(cluster).create().status_code == 202


def test_an_address_has_one_run_working_at_a_time(web: Harness, cluster: Path) -> None:
    key = str(uuid.uuid4())
    assert web.create(key=key).status_code == 202
    limited(web.create(visitor=THEIRS), "RUN_ACTIVE")
    assert web.create(key=key).status_code == 202  # the same run again is not a second one
    assert web.create(visitor=THEIRS, address=ELSEWHERE).status_code == 202
    web.jobs.run()
    assert web.create(visitor=THEIRS).status_code == 202  # waiting for approval is not working


def test_a_refusal_names_the_running_check_to_its_owner_only(web: Harness) -> None:
    first = web.create().json()["run_id"]
    mine = web.create()
    limited(mine, "RUN_ACTIVE")
    assert mine.json()["error"]["run_id"] == first
    theirs = web.create(visitor=THEIRS)
    limited(theirs, "RUN_ACTIVE")
    assert "run_id" not in theirs.json()["error"]
    assert first not in theirs.text


def test_with_every_slot_taken_an_owner_is_still_shown_their_own_run(web: Harness) -> None:
    first = web.create().json()["run_id"]
    assert web.create(visitor=THEIRS, address=ELSEWHERE).status_code == 202
    mine = web.create()
    limited(mine, "RUN_ACTIVE")
    assert mine.json()["error"]["run_id"] == first
    theirs = web.create(visitor=THEIRS)
    limited(theirs, "SERVER_BUSY")
    assert first not in theirs.text


def test_a_run_stuck_working_does_not_block_its_address_for_long(
    web: Harness, cluster: Path
) -> None:
    web.create()
    age(cluster, 0.1)
    assert web.create().status_code == 202


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("2001:db8:1:2::1", "2001:db8:1:2:ffff:ffff:ffff:ffff"),
        ("203.0.113.7", "::ffff:203.0.113.7"),
    ],
)
def test_one_network_is_one_address(web: Harness, first: str, second: str) -> None:
    assert web.create(address=first).status_code == 202
    limited(web.create(address=second), "RUN_ACTIVE")


@pytest.mark.parametrize("address", [None, "", "not-an-address", "203.0.113.7, 10.0.0.1"])
def test_a_run_request_needs_a_readable_address(
    web: Harness, cluster: Path, address: str | None
) -> None:
    assert code(web.create(address=address)) == (422, "INVALID")
    assert rows(cluster, "SELECT count(*) FROM checkpoints.runs") == [(0,)]


def test_no_address_is_stored(web: Harness, cluster: Path) -> None:
    web.paused()
    stored = rows(cluster, "SELECT address_hash, key FROM checkpoints.runs, checkpoints.rate_hits")
    assert HOME not in str(stored) and len(stored[0][0]) == 64
    assert HOME.encode() not in stored_bytes(cluster)


def test_an_address_holds_two_streams(web: Harness) -> None:
    run_id = web.paused()
    service = web.service
    first = service.open_address_stream(run_id, HOME)
    service.open_address_stream(run_id, HOME)
    refused = web.client.get(f"/runs/{run_id}/events", headers=web.headers(MINE))
    limited(refused, "TOO_MANY_STREAMS")
    first()
    assert web.client.get(f"/runs/{run_id}/events", headers=web.headers(MINE)).status_code == 200
    # that one has closed again, so its place is free
    assert web.client.get(f"/runs/{run_id}/events", headers=web.headers(MINE)).status_code == 200
    bare = web.client.get(f"/runs/{run_id}/events", headers=web.headers(MINE, None))
    assert code(bare) == (422, "INVALID")


def test_a_request_that_cannot_get_a_database_slot_is_turned_away(
    web: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = web.paused()
    monkeypatch.setattr(public_api, "DB_WAIT_S", 0.05)
    held = [web.service._db.acquire() for _ in range(api.MAX_DB_REQUESTS)]
    try:
        for answer in (
            web.client.get(f"/runs/{run_id}", headers=web.headers(MINE)),
            web.create(),
        ):
            assert code(answer) == (503, "SERVER_BUSY")
            assert answer.headers["Retry-After"]
    finally:
        for _ in held:
            web.service._db.release()


def test_an_address_over_its_limit_costs_the_database_nothing(web: Harness) -> None:
    for _ in range(21):
        web.create({"request": {**FORM, "area_text": "3000"}})
    asked: list[str] = []
    web.service.store.hit = asked.append  # type: ignore[assignment,method-assign]
    limited(web.create(), "RATE_LIMITED")
    assert asked == []


def test_a_stream_that_fails_to_open_gives_its_place_back(web: Harness) -> None:
    for _ in range(3):
        with pytest.raises(api.ApiError) as refused:
            web.service.open_address_stream(str(uuid.uuid4()), HOME)
        assert refused.value.code == "NOT_FOUND"
    assert web.service._open == {} and web.service.streams == 0


def test_requests_at_once_cannot_pass_the_limits(cluster: Path, web: Harness) -> None:
    store = web.service.store
    who = "c3" * 32
    with ThreadPoolExecutor(12) as pool:
        counted = list(pool.map(lambda _: store.hit(who), range(24)))
        admitted = list(
            pool.map(lambda n: store.admit_owned(f"run-{n}", "d4" * 32, who), range(12))
        )
    assert counted.count(None) == 20
    assert sorted(outcome for outcome, _ in admitted) == ["busy"] * 11 + ["new"]


# ---- ceilings for everyone together, from the load test ----------------------------------------


def test_all_addresses_together_have_an_hourly_ceiling(
    web: Harness, cluster: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(public_store, "RUNS_PER_HOUR_ALL", 3)
    for n in range(3):
        assert web.create(address=f"198.51.100.{n}").status_code == 202
        web.jobs.run()  # only two may be working at once
    refused = web.create(address="203.0.113.99")
    assert code(refused) == (429, "SERVER_BUSY")
    assert 3500 < int(refused.headers["Retry-After"]) <= 3600
    age(cluster, 1.01)
    assert web.create(address="203.0.113.99").status_code == 202


def test_the_server_caps_requests_in_flight(cluster: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    given: list[dict[str, Any]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: given.append(kw))
    add_lease(cluster)
    public_api.serve(environment(cluster), port=8999, live=False, say=lambda _m: None)
    assert given[0]["limit_concurrency"] == public_api.MAX_IN_FLIGHT == 64


def test_all_addresses_together_have_a_ceiling_on_run_requests(
    web: Harness, cluster: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(public_store, "HITS_PER_HOUR_ALL", 3)
    refused_area = {"request": {**FORM, "area_text": "3000"}}
    for n in range(3):
        assert web.create(refused_area, address=f"198.51.100.{n}").status_code == 422
    for _ in range(2):
        refused = web.create(address="203.0.113.99")
        assert code(refused) == (429, "SERVER_BUSY")
        assert 3500 < int(refused.headers["Retry-After"]) <= 3600
    assert rows(cluster, "SELECT count(*) FROM checkpoints.rate_hits") == [(3,)]
    with connect(cluster, "admin") as admin:
        admin.execute("UPDATE checkpoints.rate_hits SET at = now() - interval '61 minutes'")
    assert web.create(address="203.0.113.99").status_code == 202


def test_the_server_starts_the_hourly_purge(cluster: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    import uvicorn

    started = threading.Event()
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    monkeypatch.setattr(public_api, "_purge_hourly", lambda service: started.set())
    add_lease(cluster)
    public_api.serve(environment(cluster), port=8999, live=False, say=lambda _m: None)
    assert started.wait(timeout=5)

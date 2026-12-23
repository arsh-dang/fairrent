# ruff: noqa: F811  (tests take the `store` fixture by name)
"""The public-mode API (SPEC 15, AC-127 to AC-129). Throwaway Postgres, stubbed tools, no model."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fairrent import api, public_api
from fairrent.adapters.nsw_bond import AreaIndex
from fairrent.checkpoints import PostgresStore
from fairrent.config import Config
from fairrent.redact import Redactor
from test_api import AUTH, TOKEN, Jobs, code, with_admin_truncate
from test_checkpoints import rows, store, stored_bytes  # noqa: F401  (store is a fixture)
from test_graph import FakeTools, comparison

CONFIG = Config("none", "none", "local", True, None, None, "Australia/Sydney")
FORM = {
    "area_text": "2300", "bedrooms": 2, "dwelling_type": "unit", "asking_weekly_rent_aud": 700,
}  # fmt: skip
TYPED = "Zed Qwerty 0400"


class Harness:
    def __init__(self, made_store: PostgresStore) -> None:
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
            store=made_store,
            redactor=Redactor(),
            areas=AreaIndex(frozenset({"2300"}), {}),
            make_tools=lambda: self.tools,
            submit=self.jobs,
        )
        app = public_api.create_app(self.service)
        self.client = TestClient(app, base_url="http://127.0.0.1")

    def create(self, body: Any = None, key: str | None = None) -> Any:
        return self.client.post(
            "/runs",
            json={"request": FORM} if body is None else body,
            headers={**AUTH, "Idempotency-Key": key or str(uuid.uuid4())},
        )

    def paused(self) -> str:
        made = self.create()
        assert made.status_code == 202, made.text
        self.jobs.run()
        return str(made.json()["run_id"])

    def get(self, run_id: str) -> dict[str, Any]:
        found = self.client.get(f"/runs/{run_id}", headers=AUTH)
        assert found.status_code == 200, found.text
        return found.json()  # type: ignore[no-any-return]

    def decide(self, run_id: str, body: dict[str, Any]) -> Any:
        return self.client.post(f"/runs/{run_id}/decision", json=body, headers=AUTH)


@pytest.fixture
def web(store: PostgresStore, migrated: Path) -> Iterator[Harness]:
    with_admin_truncate(migrated)
    yield Harness(store)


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
def test_only_the_form_is_accepted(web: Harness, migrated: Path, body: dict[str, Any]) -> None:
    before = rows(migrated, "SELECT count(*) FROM checkpoints.runs")
    refused = web.create(body)
    assert code(refused) == (422, "INVALID") and "Zed" not in refused.text
    assert rows(migrated, "SELECT count(*) FROM checkpoints.runs") == before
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
    web: Harness, migrated: Path, typed: str, error: str, state: str | None
) -> None:
    before = rows(migrated, "SELECT count(*) FROM checkpoints.runs")
    refused = web.create({"request": {**FORM, "area_text": typed}})
    assert code(refused) == (422, error) and "Zed" not in refused.text
    assert refused.json()["error"].get("uncovered_state") == state
    assert rows(migrated, "SELECT count(*) FROM checkpoints.runs") == before
    assert web.jobs.waiting == [] and b"Zed Qwerty" not in stored_bytes(migrated)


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


def test_an_ambiguous_name_offers_the_lists_own_names(web: Harness, migrated: Path) -> None:
    row = ("NSW", "1", "Twin", "2300", 1.0, True)
    web.service.areas = AreaIndex(
        frozenset({"2300"}), {"twin": [row, ("NSW", "2", "Twin", "2060", 1.0, True)]}
    )
    before = rows(migrated, "SELECT count(*) FROM checkpoints.runs")
    refused = web.create({"request": {**FORM, "area_text": "tWIN"}})
    assert code(refused) == (422, "AMBIGUOUS_AREA") and "tWIN" not in refused.text
    assert refused.json()["error"]["candidates"] == ["Twin", "Twin"]
    assert rows(migrated, "SELECT count(*) FROM checkpoints.runs") == before


def test_no_local_model_setting_decides_who_may_ask(web: Harness) -> None:
    web.service.cfg = replace(CONFIG, allow_real_user_data=False)
    assert web.create().status_code == 202

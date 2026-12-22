"""The five problems fixed before the API was built (DECISION K28, AC-86..AC-90)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent.budget import CallBudget, Limits
from fairrent.agent.llm import LLMClient, LLMError
from fairrent.checkpoints import PostgresStore
from fairrent.config import ConfigError, load_config
from fairrent.redact import Redactor
from test_checkpoints import (  # noqa: F401  (store is a fixture)
    STATUS,
    Gap,
    agent,
    resume,
    rows,
    start,
    store,
)
from test_graph import AS_OF, ASK, Model, fake_graph, good_writer
from test_limits import Backend, Clock, allow

KEY = "AIza" + "x" * 35
BASE = {"MODEL_NAME": "m1", "GEMINI_API_KEY": KEY}


# ---- 1: paid tiers are refused until there are prices (AC-86) -----------------------------------


@pytest.mark.parametrize(
    "env",
    [
        {**BASE, "MODEL_TIER": "paid", "GEMINI_PAID_CONFIRMED": "true"},
        {
            "MODEL_NAME": "m1",
            "MODEL_PROVIDER": "anthropic",
            "ANTHROPIC_API_KEY": "sk-ant-" + "y" * 30,
        },
    ],
)
def test_a_paid_tier_is_refused_until_prices_are_supplied(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError) as caught:
        load_config(env)
    assert any("prices" in p for p in caught.value.problems)


# ---- 2: a decision names the draft it is about (AC-87) ------------------------------------------


def test_each_draft_has_a_version_and_only_the_current_one_can_be_decided() -> None:
    made, _ = fake_graph()
    out = agent_graph.start_run(made, ASK, as_of=AS_OF, run_id="r1")
    assert out["draft_version"] == 1

    def decide(decision: str, version: int) -> dict[str, Any]:
        answer = {"decision": decision, "notes": "shorter"}
        return agent_graph.resume_run(made, "r1", answer, approver="A", draft_version=version)

    assert decide("revise", 1)["draft_version"] == 2
    for decision in ("approve", "revise", "reject"):
        with pytest.raises(agent_graph.StaleDraft):
            decide(decision, 1)
    assert decide("approve", 2)["status"] == "approved"


def test_a_persistent_store_refuses_a_decision_without_a_version(
    store: PostgresStore,  # noqa: F811
) -> None:
    start(store, "r1")
    with store.saver() as saver, pytest.raises(agent_graph.StaleDraft):
        agent_graph.resume_run(agent(store, saver), "r1", {"decision": "approve"}, approver="A")


# ---- 3: runs left behind by a dead process (AC-88) ----------------------------------------------


def sweep(made_store: PostgresStore) -> list[str]:
    with made_store.saver() as saver:
        return agent_graph.sweep(agent(made_store, saver))


def test_startup_marks_a_run_left_running_as_error(
    store: PostgresStore,  # noqa: F811
    migrated: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(store, "settled", lambda *a, **k: None)  # the process died
        with store.saver() as saver, pytest.raises(Exception, match="no recording"):
            agent_graph.start_run(agent(store, saver, Gap()), ASK, as_of=AS_OF, run_id="dead")
    start(store, "paused")
    assert sorted(rows(migrated, "SELECT status FROM checkpoints.runs")) == [
        ("awaiting_approval",),
        ("running",),
    ]
    store.started("never-began")  # accepted by the server, killed before the first checkpoint
    with store.lock("live") as held:
        assert held
        store.started("live")
        assert sorted(sweep(store)) == ["dead", "never-began", "paused"]
    found = dict(rows(migrated, "SELECT thread_id, status FROM checkpoints.runs"))
    assert found == {
        "dead": "error",
        "never-began": "error",
        "paused": "awaiting_approval",
        "live": "running",
    }


# ---- 4: reason never quotes model text (AC-89) --------------------------------------------------


def test_a_twice_failed_draft_does_not_put_model_text_in_the_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = Model()
    model.writer = lambda p: good_writer(p) + "\n\nMODELMARKER says it is $999 a week."
    made, _ = fake_graph(model)
    with caplog.at_level(logging.ERROR):
        out = agent_graph.start_run(made, ASK, as_of=AS_OF)
    assert out["status"] == "error"
    assert out["reason"] == agent_graph.DRAFT_FAILED
    assert "MODELMARKER" in caplog.text or "999" in caplog.text


# ---- 5: the deadline is checked again after a rate-limit wait (AC-90) ---------------------------


def test_time_spent_waiting_for_the_rate_limit_counts_before_the_call(tmp_path: Path) -> None:
    clock = Clock()
    budget = CallBudget(
        tmp_path / "budget.json", Limits(rpm=1), clock=clock, sleep=clock.sleep, max_wait_s=120
    )
    backend = Backend()
    llm = LLMClient(backend, "m", Redactor(), budget, clock=clock, sleep=clock.sleep)
    llm.complete("first", allow())
    with pytest.raises(LLMError) as caught:
        llm.complete("second", allow(seconds_left=30.0))  # the window needs about 60 s
    assert caught.value.code == "LIMIT_TIME" and backend.calls == 1


def test_the_client_deadline_is_checked_after_a_rate_limit_wait_too(tmp_path: Path) -> None:
    clock = Clock()
    budget = CallBudget(
        tmp_path / "budget.json", Limits(rpm=1), clock=clock, sleep=clock.sleep, max_wait_s=120
    )
    backend = Backend()
    llm = LLMClient(backend, "m", Redactor(), budget, clock=clock, sleep=clock.sleep, deadline=30.0)
    llm.complete("first")
    with pytest.raises(LLMError) as caught:
        llm.complete("second")
    assert caught.value.code == "RUN_TIMEOUT" and backend.calls == 1

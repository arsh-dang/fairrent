"""The graph with no writer, as public mode builds it (SPEC 15, AC-127)."""

from __future__ import annotations

from typing import Any

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from fairrent.agent.state import FormRequest
from test_graph import AS_OF, Model, approve, comparison, fake_graph

FORM = FormRequest(area_text="2300", bedrooms=2, dwelling_type="unit", asking_weekly_rent_aud=700)


def never(_prompt: str) -> str:
    raise AssertionError("no model call is allowed")


def build(cmp: dict[str, Any]) -> tuple[Any, Model]:
    model = Model()
    model.parse = model.writer = never
    made, _tools = fake_graph(model=model, cmp=cmp, writer=False)
    return made, model


@pytest.mark.parametrize(
    "over",
    [{}, {"band": "within"}, {"band": "below"}],
    ids=["above", "within", "below"],
)
def test_no_verdict_asks_the_model(over: dict[str, Any]) -> None:
    made, model = build(comparison(**over))
    out = agent_graph.start_run(made, FORM, as_of=AS_OF, run_id="r1")
    assert (out["status"], out["awaiting"]) == ("awaiting_approval", True)
    assert model.prompts == [] and out.get("llm_calls", 0) == 0
    assert "negotiation" not in out["draft"].lower()
    assert out["revisable"] is False


def test_the_report_is_approved_as_usual() -> None:
    made, _ = build(comparison())
    out = agent_graph.start_run(made, FORM, as_of=AS_OF, run_id="r1")
    assert out["final_report"] is None
    done = approve(made, "r1")
    assert done["status"] == "approved" and done["final_report"].startswith(out["draft"])


def test_a_request_for_changes_is_refused() -> None:
    made, model = build(comparison())
    agent_graph.start_run(made, FORM, as_of=AS_OF, run_id="r1")
    out = agent_graph.resume_run(made, "r1", {"decision": "revise", "notes": "shorter"})
    assert out["approval_error"] == "REVISE_LIMIT" and model.prompts == []


def test_free_text_would_fail_closed() -> None:
    """Public mode never passes text; if something did, no answer is made up from it."""
    made, model = build(comparison())
    out = agent_graph.start_run(made, "2-bed unit in 2300 at 700", as_of=AS_OF, run_id="r1")
    assert out["status"] == "error" and out["draft"] is None
    assert model.prompts == []  # the text reaches no model at all


def test_the_draft_check_still_applies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rules, "explanation", lambda *a, **k: "## What this means\nSave $9,999.")
    made, model = build(comparison())
    out = agent_graph.start_run(made, FORM, as_of=AS_OF, run_id="r1")
    assert (out["status"], out["reason_code"]) == ("error", "DRAFT_FAILED")
    assert model.prompts == []

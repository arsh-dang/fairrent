"""The "Unusually low" warning and the code-written explanation (ADR-0023, AC-108, AC-109)."""

from __future__ import annotations

from typing import Any

import pytest

from fairrent import ask
from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from test_graph import AS_OF, ASK, Model, approve, comparison, fake_graph, parse_reply


def state(cmp: dict[str, Any], asking: int) -> dict[str, Any]:
    request = {"bedrooms": 2, "dwelling_type": "unit", "asking_weekly_rent_aud": asking}
    return {"comparison": cmp, "request": request, "as_of": "2026-12-22"}


def low(percentile: int, **over: Any) -> dict[str, Any]:
    return comparison(
        band="below",
        percentile=percentile,
        asking_weekly_rent_aud=200,
        asking_vs_median_aud=-320,
        asking_vs_median_pct=-61.5,
        **over,
    )


def median_basis(low_end: int) -> dict[str, Any]:
    return comparison(
        basis="median",
        band="below",
        band_basis="adjacent_range",
        percentile=None,
        fair_range=None,
        indicative_range={"low": low_end, "high": 700},
        asking_vs_median_aud=-320,
        asking_vs_median_pct=-61.5,
    )


def verdict_of(cmp: dict[str, Any], asking: int) -> str | None:
    facts = rules.build_facts(state(cmp, asking))
    return rules.build_view(facts, "", [], [])["verdict"]  # type: ignore[no-any-return]


def warned(cmp: dict[str, Any], asking: int) -> bool:
    return rules.SCAM_CAVEAT in rules.caveats(state(cmp, asking))


@pytest.mark.parametrize(("percentile", "unusual"), [(0, True), (4, True), (5, False), (20, False)])
def test_record_data_warns_below_the_fifth_percentile(percentile: int, unusual: bool) -> None:
    cmp = low(percentile)
    assert verdict_of(cmp, 200) == ("unusually_low" if unusual else "below")
    assert warned(cmp, 200) is unusual
    assert ("unusually low" in rules.build_facts(state(cmp, 200))["verdict"]["sentence"]) is unusual


@pytest.mark.parametrize(("asking", "unusual"), [(299, True), (300, False), (450, False)])
def test_median_data_warns_under_sixty_percent_of_the_range(asking: int, unusual: bool) -> None:
    cmp = median_basis(500)
    assert verdict_of(cmp, asking) == ("unusually_low" if unusual else "below")
    assert warned(cmp, asking) is unusual


@pytest.mark.parametrize(("asking", "expected"), [(259, True), (260, False)])
def test_thin_data_under_half_the_median_warns_without_a_badge(asking: int, expected: bool) -> None:
    cmp = comparison(12, asking_vs_median_aud=asking - 520, asking_vs_median_pct=-50.0)
    assert verdict_of(cmp, asking) is None
    assert warned(cmp, asking) is expected


def explanation(cmp: dict[str, Any], asking: int) -> str:
    return rules.explanation(rules.build_facts(state(cmp, asking)))


def test_the_explanation_is_code_and_passes_the_draft_check() -> None:
    cases = [
        (comparison(band="within"), 520),
        (low(20), 200),
        (low(1), 200),
        (comparison(12), 520),
        (median_basis(500), 200),
    ]
    for cmp, asking in cases:
        facts = rules.build_facts(state(cmp, asking))
        draft = rules.assemble_draft(facts, rules.explanation(facts))
        assert rules.draft_problems(draft, facts) == [], draft
    assert explanation(low(1), 200) != explanation(low(20), 200)


FALSE_SENTENCE = "The asking rent of $700 is drawn from 25 records."


@pytest.mark.parametrize(
    "written",
    [
        FALSE_SENTENCE,
        f"## Negotiation points\n- {FALSE_SENTENCE}",
        "## Negotiation points\n- It sits at the 92nd percentile.",
        "## What this means\nIt is dear.",
        "Some preamble.\n\n## Negotiation points\n- Ask.",
    ],
)
def test_the_model_may_write_only_points_that_restate_nothing(written: str) -> None:
    assert rules.body_problems(written), written


def test_plain_numbered_points_are_fine() -> None:
    written = "## Negotiation points\n1. Ask how the price was set.\n2. Ask what is included."
    assert rules.body_problems(written) == []


def test_without_negotiation_points_the_model_is_not_asked_and_nothing_can_be_revised() -> None:
    model = Model()
    graph, _tools = fake_graph(model, comparison(band="within"))
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF, run_id="u1")
    assert out["status"] == "awaiting_approval" and out["llm_calls"] == 1  # the parse only
    assert len(model.prompts) == 1 and out["revisable"] is False
    assert "## What this means" in out["draft"]
    again = agent_graph.resume_run(graph, "u1", {"decision": "revise", "notes": "Shorter."})
    assert again["approval_error"] == "REVISE_LIMIT" and again["revise_count"] == 0
    assert again["draft_version"] == 1
    assert approve(graph, "u1")["status"] == "approved"


def test_with_negotiation_points_the_model_is_asked_and_the_draft_can_be_revised() -> None:
    model = Model()
    model.parse = lambda _p: parse_reply(asking=700)
    cmp = comparison(
        band="above",
        percentile=92,
        asking_weekly_rent_aud=700,
        asking_vs_median_aud=180,
        asking_vs_median_pct=34.6,
    )
    graph, _tools = fake_graph(model, cmp)
    out = agent_graph.start_run(graph, ASK.replace("520", "700"), as_of=AS_OF, run_id="u2")
    assert out["llm_calls"] == 2 and out["revisable"] is True
    assert "## Negotiation points" in out["draft"]


@pytest.mark.parametrize(("revisable", "options"), [(False, False), (True, True)])
def test_the_terminal_offers_revise_only_when_there_is_something_to_redraft(
    revisable: bool, options: bool
) -> None:
    asked: list[str] = []

    def reply(question: str) -> str:
        asked.append(question)
        return "reject"

    ask._decide({"draft": "D.", "revisable": revisable}, "Ada", reply, lambda _s: None)
    assert ("revise" in asked[0]) is options

"""DECISION K23 (ADR-0007 Amendment 5): code renders the headline, the writer adds only the
explanation and negotiation points, repetition of a correct figure is fine, a wrong one is not.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from test_graph import AS_OF, ASK, FakeTools, Model, client, comparison, parse_reply


def facts_above() -> dict[str, Any]:
    cmp = comparison(30, median_weekly_aud=540, p25=500, p75=580, asking_weekly_rent_aud=620,
                     asking_vs_median_aud=80, asking_vs_median_pct=14.8, percentile=92,
                     fair_range={"low": 500, "high": 580, "kind": "observed_iqr"},
                     band="above")  # fmt: skip
    state = {
        "request": {"area_text": "2300", "bedrooms": 3, "dwelling_type": "house",
                    "asking_weekly_rent_aud": 620, "as_of": "2026-12-01"},
        "comparison": cmp, "nearby_summary": {"cheaper": [], "excluded": 0, "comparable": True},
        "as_of": "2026-12-01",
    }  # fmt: skip
    return rules.build_facts(state)


FACTS = facts_above()
GAP = FACTS["asking_vs_median"]
NEGOTIATION = "## Negotiation points\n- Ask whether the landlord will move on the rent."
EXPLAIN = "## What this means\nThis is a high ask for the area."


def assemble(body: str) -> str:
    return rules.assemble_draft(FACTS, body)


def test_the_headline_is_rendered_by_code_with_one_verdict_sentence() -> None:
    draft = assemble(EXPLAIN + "\n\n" + NEGOTIATION)
    sentence = FACTS["verdict"]["sentence"]
    assert draft.count(sentence) == 1 and draft.startswith("## Subject")
    for heading in ("## Verdict", "## Where this rent sits", "## Fair range", "## Nearby"):
        assert heading in draft
    assert "$540" in draft and "$500 to $580" in draft
    assert rules.draft_problems(draft, FACTS) == []


def test_the_gap_repeated_correctly_in_negotiation_points_passes() -> None:
    body = EXPLAIN + f"\n\n## Negotiation points\n- The ask is {GAP}, so push back."
    draft = assemble(body)
    assert draft.count(GAP) >= 2 and rules.draft_problems(draft, FACTS) == []


def test_a_wrong_gap_anywhere_fails_with_the_offending_sentence() -> None:
    wrong = "$81 (14.8%) above the median"
    for body in (
        EXPLAIN.replace("This is a high ask", f"The ask is {wrong}") + "\n\n" + NEGOTIATION,
        EXPLAIN + f"\n\n## Negotiation points\n- The ask is {wrong}.",
    ):
        problems = rules.draft_problems(assemble(body), FACTS)
        assert any("differs from the computed one" in p and wrong in p for p in problems), problems


def test_a_wrong_gap_with_the_wrong_percentage_fails_too() -> None:
    body = EXPLAIN + "\n\n## Negotiation points\n- The ask is $80 (15.0%) above the median."
    assert rules.draft_problems(assemble(body), FACTS)


def test_a_model_written_verdict_sentence_fails() -> None:
    sentence = FACTS["verdict"]["sentence"]
    in_prose = EXPLAIN + f"\n{sentence}"
    problems = rules.draft_problems(assemble(in_prose), FACTS)
    assert any("verdict sentence" in p and "once" in p for p in problems), problems
    own_section = EXPLAIN + "\n\n## Verdict\nThe rent is high."
    assert rules.draft_problems(assemble(own_section), FACTS)


def test_other_numbers_must_still_match_the_facts() -> None:
    body = EXPLAIN + "\n\n## Negotiation points\n- Offer $555 instead."
    assert any(
        "not in the facts" in p and "555" in p for p in rules.draft_problems(assemble(body), FACTS)
    )


def test_the_second_attempt_receives_the_rule_and_the_offending_sentence() -> None:
    wrong = "The ask is $81 (14.8%) above the median."
    model = Model()
    seen: list[str] = []
    replies = [EXPLAIN + f"\n{wrong}\n\n" + NEGOTIATION, EXPLAIN + "\n\n" + NEGOTIATION]

    def writer(prompt: str) -> str:
        seen.append(prompt)
        return replies[min(len(seen) - 1, 1)]

    model.writer = writer
    cmp = comparison(
        30, median_weekly_aud=540, p25=500, p75=580, asking_weekly_rent_aud=620,
        asking_vs_median_aud=80, asking_vs_median_pct=14.8, percentile=92, band="above",
        fair_range={"low": 500, "high": 580, "kind": "observed_iqr"},
    )  # fmt: skip
    tools = FakeTools({"compare_rent": cmp, "nearby_areas": {"nearby": []}})
    graph = agent_graph.build_graph(client(model), tools, checkpointer=InMemorySaver())
    model.parse = lambda _p: parse_reply(area="2300", bedrooms=3, dwelling="house", asking=620)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "awaiting_approval" and len(seen) == 2
    assert "rejected for" in seen[1] and "differs from the computed one" in seen[1]
    assert wrong in seen[1] or "$81 (14.8%) above the median" in seen[1]


def test_the_writer_may_add_only_the_two_allowed_sections() -> None:
    assert rules.body_problems(EXPLAIN + "\n\n" + NEGOTIATION) == []
    for extra in ("## Verdict\nIt is high.", "## Subject\nA flat.", "## Fair range\nTBD"):
        assert rules.body_problems(EXPLAIN + "\n\n" + extra), extra


def test_a_partial_gap_with_correct_numbers_passes_and_a_mismatched_one_fails() -> None:
    ok = (
        EXPLAIN
        + "\n\n## Negotiation points\n- The ask is $80 above the median, or 14.8% above the median."
    )
    assert rules.draft_problems(assemble(ok), FACTS) == []
    for bad in ("$81 above the median", "15% above the median", "$14.8 above the median"):
        body = EXPLAIN + f"\n\n## Negotiation points\n- The ask is {bad}."
        assert any(
            "differs from the computed one" in p
            for p in rules.draft_problems(assemble(body), FACTS)
        ), bad


def test_the_headline_handles_studio_house_no_verdict_and_not_compared() -> None:
    facts = {**FACTS, "nearby_compared": False}
    assert "Not compared" in rules.headline_block(facts)
    st = {
        "request": {"bedrooms": 0, "dwelling_type": "house"},
        "comparison": comparison(5),
        "as_of": "x",
    }
    facts2 = rules.build_facts({**st, "request": {**st["request"], "asking_weekly_rent_aud": 400}})
    assert facts2["subject"].startswith("studio house (includes terraces and townhouses)")
    nv = {
        **FACTS,
        "verdict": None,
        "reason_no_verdict": "Not enough recent leases to give a verdict (7 found).",
    }
    head = rules.headline_block(nv)
    assert f"The asking rent of $620 is {GAP}." in head
    assert rules.draft_problems(head + "\n\n" + EXPLAIN, nv) == []

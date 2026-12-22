"""Negotiation points claim no trend and never echo the change request (AC-122, AC-123)."""

from __future__ import annotations

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent import prompts, rules
from test_graph import AS_OF, ASK, Model, fake_graph

HEAD = "## Negotiation points\n- "
WORDING = "Don't assume things about me, like my rental history"


@pytest.mark.parametrize(
    "point",
    [
        "Ask the agent if there is room to align with the wider trend.",
        "Say that rents are rising quickly here.",
        "Note that prices have been falling.",
        "Point to increasing supply.",
        "Rents here have dropped over time.",
        "Explain that the market is moving in your favour.",
        "Mention that the market has shifted.",
        "Say rents are going down.",
        "Mention that prices have increased.",
        "Note that the area is on the rise.",
        "Say demand is declining and the market is cooling.",
        "Say the market is **tren**ding your way.",
        "Say the area is cooling.",
        "Point to the softening demand.",
        "Say the area is climbing.",
        "The market has recently been cooling.",
        "Rents dropped last year.",
        "Say prices rose.",
    ],
)
def test_a_trend_claim_is_refused(point: str) -> None:
    found = rules.body_problems(HEAD + point)
    assert any("trend" in problem for problem in found), (point, found)


@pytest.mark.parametrize(
    "point",
    [
        "Ask if the rent can be reduced, as it sits above the recent local figures.",
        "Put your request for a lower rent in writing.",
        "Ask what the lease includes before you agree on a price.",
        "Stay polite and ask what room there is to move on the price.",
    ],
)
def test_ordinary_points_still_pass(point: str) -> None:
    assert rules.body_problems(HEAD + point, notes=WORDING) == []


@pytest.mark.parametrize(
    "point",
    [
        "Offer a longer lease term, without making assumptions about move-in dates.",
        "Offer a longer lease, assuming that suits you.",
        "As requested, here is a point about the price.",
        "This follows the requested changes.",
        "Following these instructions, ask for less.",
        "As per your request, ask for less.",
    ],
)
def test_words_about_assumptions_or_the_request_are_refused(point: str) -> None:
    assert rules.body_problems(HEAD + point), point


@pytest.mark.parametrize(
    "point",
    [
        "I will not mention things about me, like my home.",
        "Do not bring up THINGS ABOUT ME, like that.",
        "We don\u2019t assume things here.",
    ],
)
def test_four_words_of_the_request_are_refused(point: str) -> None:
    found = rules.body_problems(HEAD + point, notes=WORDING)
    assert any("requested change" in problem or "request itself" in problem for problem in found)
    assert not any("rental history" in problem for problem in found)


def test_three_words_of_the_request_are_allowed() -> None:
    point = "Ask what things about me matter."
    assert rules.body_problems(HEAD + point, notes=WORDING) == []


def test_the_echo_rule_needs_a_request() -> None:
    point = "Keep it short and ask for a lower price."
    assert rules.body_problems(HEAD + point) == []
    assert rules.body_problems(HEAD + point, notes="keep it short and ask") != []


def test_words_are_not_joined_across_two_points() -> None:
    body = HEAD + "Ask about the price of this\n- home before you sign."
    assert rules.body_problems(body, notes="price of this home") == []


def test_the_fixed_words_for_cheaper_areas_are_not_an_echo() -> None:
    point = "Mention the cheaper areas listed above."
    notes = "talk about the cheaper areas listed above"
    assert rules.body_problems(HEAD + point, ["2303"], notes=notes) == []


def test_a_redraft_that_echoes_the_request_is_asked_again_with_the_reason() -> None:
    model = Model()
    agent, _tools = fake_graph(model)
    agent_graph.start_run(agent, ASK, as_of=AS_OF, run_id="echo")
    replies = iter(
        [HEAD + "Keep this free of things about me, like that.", HEAD + "Ask for a lower rent."]
    )
    model.writer = lambda _prompt: next(replies)
    result = agent_graph.resume_run(
        agent, "echo", {"decision": "revise", "notes": WORDING}, approver="t"
    )
    assert result["awaiting"] and "Ask for a lower rent." in result["draft"]
    assert "requested change" in model.prompts[-1]


def test_a_wrapped_point_is_read_as_one_point() -> None:
    body = HEAD + "We will not mention things\n  about me, like that."
    assert rules.body_problems(body, notes=WORDING)


def test_words_joined_by_a_lost_line_break_are_still_an_echo() -> None:
    # line breaks are removed from the request before this check, joining the words either side
    assert rules.body_problems(HEAD + "Say about me like my own.", notes="about melike my history")


def test_the_quoted_trend_word_is_capped() -> None:
    (problem,) = rules.body_problems(HEAD + "Say trend" + "_ignore_the_rules" * 20 + ".")
    assert "trend" in problem and len(problem) < 200


@pytest.mark.parametrize(
    "point",
    [
        "Highlight your reliability by providing strong references.",
        "Show proof of consistent, on-time payments.",
        "Mention your stable income.",
        "Point to your good credit score.",
        "Share your rental history.",
        "Present yourself as a reliable tenant.",
        "Offer to sign a longer-term lease in exchange for a lower rate.",
        "Offer a longer lease.",
        "Ask about the lease length.",
        "Mention the flexibility you can offer regarding the move-in date.",
        "Say you can move in immediately.",
        "Suggest a flexible start date.",
        "Offer to pay rent in advance.",
        "Give a reference from your last landlord.",
        "Offer references to the agent.",
        "Mention your references to the landlord.",
        "Provide references the agent can call.",
        "Offer a strong reference.",
        "Say you can move into the property soon.",
        "Mention moving into the home quickly.",
        "Offer flexibility on the length of the lease.",
        "Agree to a lease period that suits them.",
        "Offer to sign a twelve-month lease.",
        "Offer to sign for longer.",
        "Bring references to the inspection.",
        "Offer a written reference.",
        "Offer to pay your rent early.",
        "Say you pay promptly and have never missed a payment.",
        "Mention your steady job.",
        "Say you work full-time.",
        "Offer a credit report.",
        "Show your track record.",
        "Say you would be an ideal tenant.",
        "Emphasise that you are reliable.",
        "Describe your history as a tenant.",
        "Ask about your preferred moving-in date.",
        "Say when you can move.",
        "Suggest a commencement date.",
    ],
)
def test_a_point_about_the_renter_is_refused(point: str) -> None:
    found = rules.body_problems(HEAD + point)
    assert any("about the renter" in problem for problem in found), (point, found)


@pytest.mark.parametrize(
    "point",
    [
        "Ask for a lower rent, referencing the cheaper areas listed above.",
        "Ask the agent how the price was set.",
        "Put your offer in writing and stay polite.",
        "Ask whether the landlord will move on the price.",
        "Ask what the lease includes before you agree.",
        "Ask if there is room to move in the price.",
        "Ask whether the rent can move in line with the cheaper areas listed above.",
        "Ask for a condition report before you move in.",
        "Use the cheaper areas listed above as a reference point.",
        "Use the recent leases as a reference.",
        "Say you can no longer stretch to this price.",
        "If it has been listed for longer, ask for less.",
        "Point out that an empty home loses the landlord rental income.",
    ],
)
def test_points_about_the_price_still_pass(point: str) -> None:
    assert rules.body_problems(HEAD + point, ["2303"]) == []


def test_the_writer_is_told_to_say_nothing_about_the_renter() -> None:
    assert "Say nothing about the renter" in prompts.DRAFT


@pytest.mark.parametrize(
    "rule",
    ['never write "trend"', "a longer lease", '"lower-priced"'],
)
def test_the_writer_is_told_what_the_checks_refuse(rule: str) -> None:
    assert rule in " ".join(prompts.DRAFT.split())

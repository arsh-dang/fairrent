"""What a negotiation point may claim (ADR-0023 amendment 1)."""

from __future__ import annotations

from typing import Any

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent import prompts, rules
from test_graph import AS_OF, ASK, FakeTools, Model, comparison, fake_graph, make

HEAD = "## Negotiation points\n- "


@pytest.mark.parametrize(
    "point",
    [
        "Offer to stay after six months.",
        "Mention you are looking at a three-bedroom home.",
        "Ask for one week free.",
        "Propose a two-year lease.",
        "Offer twelve months.",
    ],
)
def test_a_number_word_is_allowed_before_a_rental_unit(point: str) -> None:
    assert rules.body_problems(HEAD + point) == []


@pytest.mark.parametrize(
    "point",
    [
        "Ask for twenty dollars off.",
        "Say it costs twice a week what it should.",
        "Point to thirty leases.",
        "Offer 12 months.",
        "Ask for half.",
        "Mention six recent leases.",
    ],
)
def test_other_figures_are_still_refused(point: str) -> None:
    assert rules.body_problems(HEAD + point), point


@pytest.mark.parametrize(
    "point",
    [
        "Point out that cheaper homes exist.",
        "Mention lower-priced options.",
        "Compare with properties nearby.",
        "Note the neighbouring streets.",
        "Refer to surrounding homes.",
        "Say adjacent properties cost less.",
        "Say you could rent elsewhere.",
        "Compare with other suburbs.",
        "Compare with another area.",
        "Look at other postcodes.",
        "Suburbs close to here cost less.",
        "Mention the CHEAPER areas listed above and others nearby.",
    ],
)
def test_with_no_cheaper_area_other_places_may_not_be_mentioned(point: str) -> None:
    assert rules.body_problems(HEAD + point), point


def test_with_no_cheaper_area_there_is_no_list_to_refer_to() -> None:
    assert rules.body_problems(HEAD + "Mention the cheaper areas listed above.")


def test_with_cheaper_areas_only_the_fixed_words_refer_to_them() -> None:
    names = ["Adamstown", "2293"]
    for fine in (
        "Mention the cheaper areas listed above.",
        "The cheaper areas listed above give you an alternative.",
    ):
        assert rules.body_problems(HEAD + fine, names) == [], fine
    for bad in (
        "Say Adamstown costs less.",
        "Say ADAMSTOWN costs less.",
        "Compare with cheaper suburbs.",
        "Mention the cheaper areas nearby.",
    ):
        assert rules.body_problems(HEAD + bad, names), bad


def test_ordinary_points_are_not_caught() -> None:
    point = "Ask about the area of the yard and what the rent includes."
    assert rules.body_problems(HEAD + point) == []


def test_the_prompt_tells_the_writer_the_rule() -> None:
    assert "the cheaper areas listed above" in prompts.DRAFT


def test_the_graph_accepts_a_number_word_before_a_unit() -> None:
    model = Model()
    model.writer = lambda _p: HEAD + "Offer to stay after six months."
    graph, _tools = fake_graph(model)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF, run_id="p1")
    assert out["status"] == "awaiting_approval" and "after six months" in out["draft"]


def test_the_graph_gives_the_check_the_listed_cheaper_areas() -> None:
    def stats(args: dict[str, Any]) -> dict[str, Any]:
        return {"area": {"name": args["area"]}, "median_weekly_aud": 480, "available": True,
                "low_sample": False, "basis": "record"}  # fmt: skip

    nearby = {"nearby": [{"area": "2304", "relation": "adjacent", "basis": "record"}]}
    tools = FakeTools({"compare_rent": comparison(), "nearby_areas": nearby, "rent_stats": stats})
    model = Model()
    model.writer = lambda _p: HEAD + "Mention the cheaper areas listed above."
    out = agent_graph.start_run(make(model, tools), ASK, as_of=AS_OF, run_id="p2")
    assert out["status"] == "awaiting_approval"
    assert "the cheaper areas listed above" in out["draft"]
    assert out["draft"].index("## Nearby cheaper areas") < out["draft"].index("listed above")


def test_a_claim_about_other_places_is_redrafted_once_then_refused() -> None:
    model = Model()
    model.writer = lambda _p: HEAD + "Mention that nearby suburbs are cheaper."
    graph, _tools = fake_graph(model)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF, run_id="p3")
    assert out["status"] == "error" and out["llm_calls"] == 3


@pytest.mark.parametrize(
    "hidden", ["\u200b", "\u00ad", "\u2066", "\ufeff", "\u034f", "\ufe0f", "\U000e0100", "\u3164"]
)
def test_model_text_loses_invisible_and_format_characters(hidden: str) -> None:
    assert rules.model_text(f"near{hidden}by") == "nearby"
    assert rules.model_text(f"near&#x{ord(hidden):x};by") == "nearby"


def test_model_text_keeps_lines_and_accents() -> None:
    assert rules.model_text("caf\u00e9\nsecond") == "caf\u00e9\nsecond"


@pytest.mark.parametrize(
    "point",
    [
        "che\u034faper sub\ufe0furbs",
        "near\u200bby",
        "Look near**by**.",
        "Look near_by_ here.",
        "Ask for tw**enty** off.",
        "Ask for tw\u034fenty off.",
    ],
)
def test_hidden_characters_and_emphasis_do_not_get_past_the_check(point: str) -> None:
    assert rules.body_problems(HEAD + point), ascii(point)


@pytest.mark.parametrize("line", ["-----", "=====", "  ---", "-"])
def test_an_underlined_heading_is_refused(line: str) -> None:
    assert rules.body_problems(f"{HEAD}Ask.\n\nCaveats\n{line}"), line


@pytest.mark.parametrize("written", ["", "## Negotiation points", "## Negotiation points\n- "])
def test_points_are_required_when_the_model_was_asked(written: str) -> None:
    assert rules.body_problems(written, required=True), written


def test_an_empty_reply_is_redrafted_once_then_refused() -> None:
    model = Model()
    model.writer = lambda _p: ""
    graph, _tools = fake_graph(model)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF, run_id="p4")
    assert out["status"] == "error" and out["llm_calls"] == 3


def verdict(direction: str, *, unusual: bool = False, basis: str = "record") -> dict[str, Any]:
    return {"verdict": {"direction": direction, "unusual": unusual}, "basis": basis}


@pytest.mark.parametrize("direction", ["above", "within", "below"])
def test_pooled_figures_are_never_called_here(direction: str) -> None:
    pooled = rules.explanation(verdict(direction), pooled=True)
    assert "in this group of areas" in pooled and " here" not in pooled
    assert " here" in rules.explanation(verdict(direction))


def test_median_data_claims_no_spread() -> None:
    assert "mostly" in rules.explanation(verdict("below"))
    assert "mostly" not in rules.explanation(verdict("below", basis="median"))


@pytest.mark.parametrize(
    "hidden",
    [
        "near&sh[]y;by",
        "near&sh\u200by;by",
        "near&sh<>y;by",
        "near&sh@y;by",
        "near&sh\x01y;by",
        "near&amp;sh[]y;by",
    ],
)
def test_a_removed_character_cannot_leave_an_entity_behind(hidden: str) -> None:
    assert rules.model_text(hidden) == "nearby", ascii(hidden)


@pytest.mark.parametrize("mark", ["\u0358", "\u0338", "\u20dd", "\u0903"])
def test_a_combining_mark_in_a_point_is_refused(mark: str) -> None:
    assert rules.body_problems(f"{HEAD}Say it is che{mark}aper."), ascii(mark)

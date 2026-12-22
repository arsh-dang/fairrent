"""Second manual live run (SPEC AC-110 to AC-112)."""

from __future__ import annotations

from typing import Any

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from test_graph import AS_OF, ASK, FakeTools, Model, comparison, make

STATE: dict[str, Any] = {
    "request": {"bedrooms": 2, "dwelling_type": "unit", "asking_weekly_rent_aud": 900},
    "as_of": "2026-12-22",
    "nearby_summary": {
        "comparable": True,
        "cheaper": [{"area": "2303", "median_weekly_aud": 588, "difference_aud": 152}],
    },
}


def facts(band: str, asking: int) -> dict[str, Any]:
    comparison = {
        "area": {"name": "2300", "postcode": "2300", "state": "NSW", "kind": "postcode"},
        "basis": "record", "n": 179, "median_weekly_aud": 740,
        "percentile": 2 if asking < 400 else 50,
        "asking_vs_median_aud": asking - 740, "asking_vs_median_pct": 10.0, "band": band,
        "band_basis": "quartiles", "fair_range": {"low": 625, "high": 850},
    }  # fmt: skip
    request = {**STATE["request"], "asking_weekly_rent_aud": asking}
    return rules.build_facts({**STATE, "request": request, "comparison": comparison})


def test_a_cheaper_area_states_what_it_is_cheaper_than() -> None:
    head = rules.headline_block(facts("above", 900), home="2300")
    assert "- Area 2303: median $588, $152 below 2300's median" in head
    assert "cheaper by" not in head
    assert rules.build_view(facts("above", 900), "", [], [], home="2300")["nearby_baseline"] == (
        "2300"
    )


def test_the_baseline_line_passes_the_draft_check() -> None:
    made = facts("above", 900)
    draft = rules.assemble_draft(made, rules.explanation(made), home="2300")
    assert rules.draft_problems(draft, made) == []


@pytest.mark.parametrize("asking", [600, 200])
def test_cheaper_areas_are_not_shown_below_typical(asking: int) -> None:
    made = facts("below", asking)
    assert "Nearby cheaper areas" not in rules.headline_block(made, home="2300")
    assert rules.build_view(made, "", [], [], home="2300")["nearby_cheaper"] == []


def test_the_unusually_low_case_is_one_of_them() -> None:
    assert rules.build_view(facts("below", 200), "", [], [])["verdict"] == "unusually_low"


@pytest.mark.parametrize(("band", "asking", "shown"), [("above", 900, True), ("below", 600, False)])
def test_the_view_says_whether_nearby_is_shown(band: str, asking: int, shown: bool) -> None:
    assert rules.build_view(facts(band, asking), "", [], [])["nearby_shown"] is shown


def test_the_graph_names_the_home_postcode_as_the_baseline() -> None:
    def stats(args: dict[str, Any]) -> dict[str, Any]:
        return {"area": {"name": args["area"]}, "median_weekly_aud": 480, "available": True,
                "low_sample": False, "basis": "record"}  # fmt: skip

    nearby = {"nearby": [{"area": "2304", "relation": "adjacent", "basis": "record"}]}
    tools = FakeTools({"compare_rent": comparison(), "nearby_areas": nearby, "rent_stats": stats})
    out = agent_graph.start_run(make(Model(), tools), ASK, as_of=AS_OF, run_id="b1")
    assert "below 2300's median" in out["draft"]
    assert out["draft_view"]["nearby_baseline"] == "2300"


@pytest.mark.parametrize("band", ["above", "within"])
def test_cheaper_areas_are_still_shown_otherwise(band: str) -> None:
    made = facts(band, 900 if band == "above" else 700)
    assert "## Nearby cheaper areas" in rules.headline_block(made, home="2300")
    assert rules.build_view(made, "", [], [], home="2300")["nearby_cheaper"]


@pytest.mark.parametrize("hyphen", ["\u2010", "\u2011", "&#8209;"])
def test_model_hyphens_become_plain_ones(hyphen: str) -> None:
    assert rules.model_text(f"move{hyphen}in") == "move-in"


def test_a_unit_count_with_a_special_hyphen_is_still_allowed() -> None:
    assert rules.body_problems("## Negotiation points\n- Ask about a two\u2011year lease.") == []


@pytest.mark.parametrize(
    ("area", "state", "named"),
    [
        ("3216", None, "Victoria"),
        ("3216", "NSW", "Victoria"),
        ("8001", None, "Victoria"),
        ("4000", None, "Queensland"),
        ("9726", None, "Queensland"),
        ("5000", None, "South Australia"),
        ("6000", None, "Western Australia"),
        ("7000", None, "Tasmania"),
        ("0800", None, "Northern Territory"),
        ("2601", None, "ACT"),
        ("Geelong", "VIC", "Victoria"),
        ("2000", None, None),
        ("2619", None, None),
        ("Geelong", None, None),
        ("Bondi", "NSW", None),
    ],
)
def test_the_state_of_an_uncovered_request(area: str, state: str | None, named: str | None) -> None:
    assert rules.uncovered_state({"area_text": area, "state": state}) == named


def test_a_rent_at_the_median_says_so_without_zero_figures() -> None:
    made = facts("within", 740)
    assert made["asking_vs_median"] == "the same as the median"
    assert made["verdict"]["sentence"].endswith("; it is the same as the median.")
    draft = rules.assemble_draft(made, rules.explanation(made), home="2300")
    assert "$0" not in draft and rules.draft_problems(draft, made) == []

"""The code-built facts a progress event may carry (SPEC 14, AC-121, ADR-0017 amendment 4)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from fairrent.agent import rules

LEAK = "LEAKMARKER"
FIELDS = {"subject", "asking", "records", "widening", "range", "rewriting", "checks"}


def state(**over: Any) -> dict[str, Any]:
    made: dict[str, Any] = {
        "request": {
            "area_text": "Cooks Hill",
            "bedrooms": 2,
            "dwelling_type": "unit",
            "asking_weekly_rent_aud": 900,
        },
        "comparison": {
            "basis": "record",
            "n": 179,
            "band": "above",
            "median_weekly_aud": 740,
            "fair_range": {"low": 625, "high": 850},
            "area": {"postcode": "2300", "state": "NSW"},
        },
        "check": {"decision": "ok"},
        "widening_step": 0,
    }
    made.update(over)
    return made


def test_nothing_is_claimed_before_the_request_is_read() -> None:
    facts = rules.progress_facts({}, "running")
    assert set(facts) == FIELDS
    assert facts == {**dict.fromkeys(FIELDS), "rewriting": False}


def test_the_figures_of_individual_records() -> None:
    facts = rules.progress_facts(state(), "running")
    assert facts["subject"] == "2-bedroom unit, postcode 2300, NSW"
    assert (facts["asking"], facts["records"], facts["widening"]) == ("$900", 179, None)
    assert facts["range"] == rules.range_bar(state()["comparison"], 900)
    assert facts["checks"] is None  # no draft yet


def test_median_data_shows_no_count_and_no_range() -> None:
    cmp = {**state()["comparison"], "basis": "median"}
    facts = rules.progress_facts(state(comparison=cmp), "running")
    assert facts["records"] is None and facts["range"] is None


def test_no_range_until_the_data_has_passed_its_check() -> None:
    for check in (None, {"decision": "retry"}, {"decision": "insufficient"}):
        assert rules.progress_facts(state(check=check), "running")["range"] is None


@pytest.mark.parametrize(
    "step,pooled,widened",
    [
        (0, False, None),
        (1, False, "months"),
        (2, True, "areas"),
        (3, True, "areas"),
        (2, False, "months"),  # no neighbour could be pooled: only the period is longer
    ],
)
def test_widening_names_nearby_areas_only_when_they_were_pooled(
    step: int, pooled: bool, widened: str | None
) -> None:
    cmp = {**state()["comparison"], "matched": {"pooled": pooled}}
    facts = rules.progress_facts(state(widening_step=step, comparison=cmp), "running")
    assert facts["widening"] == widened


def test_a_repeat_after_a_database_error_is_not_widening() -> None:
    facts = rules.progress_facts(state(retry_count=2, widening_step=0), "running")
    assert facts["widening"] is None


def test_rewriting_says_only_that_a_draft_failed_its_check() -> None:
    facts = rules.progress_facts(state(draft_problems=[f"it says {LEAK}"]), "running")
    assert facts["rewriting"] is True and LEAK not in json.dumps(facts)


DRAFTED = {"draft": "x", "draft_view": {"verdict": "above"}, "revisable": True}


@pytest.mark.parametrize(
    "over,checks",
    [
        ({}, {"figures": True, "verdict": True, "points": True}),
        ({"revisable": False}, {"figures": True, "verdict": True, "points": False}),
        (
            {"draft_view": {"verdict": None}, "revisable": False},
            {"figures": True, "verdict": False, "points": False},
        ),
        ({"redraft_error": "DRAFT_FAILED"}, None),  # this draft was not what was just checked
        ({"draft_view": None}, None),
    ],
)
def test_checks_name_only_what_ran_on_the_draft_in_hand(
    over: dict[str, Any], checks: dict[str, bool] | None
) -> None:
    made = state(**{**DRAFTED, **over})
    assert rules.progress_facts(made, "awaiting_approval")["checks"] == checks
    assert rules.progress_facts(made, "running")["checks"] is None


@pytest.mark.parametrize("status", ["approved", "rejected_by_human", "expired", "error"])
def test_a_finished_run_sends_no_facts(status: str) -> None:
    facts = rules.progress_facts(state(**DRAFTED), status)
    assert facts == {**dict.fromkeys(FIELDS), "rewriting": False}


@pytest.mark.parametrize("status", ["running", "awaiting_approval"])
def test_no_text_from_the_renter_the_model_or_the_data_gets_in(status: str) -> None:
    made = state(
        raw_input=LEAK,
        request={**state()["request"], "area_text": LEAK, "state": LEAK},
        comparison={
            **state()["comparison"],
            "area": {"postcode": LEAK, "state": LEAK, "name": LEAK},
            "notes": [LEAK],
            "band_basis": LEAK,
        },
        nearby={"nearby": [{"area": LEAK, "suburbs": [LEAK]}]},
        tool_errors=[{"code": LEAK, "message": LEAK}],
        draft=LEAK,
        draft_view={"verdict": "above", "sections": [LEAK], "verdict_text": LEAK},
        draft_problems=[LEAK],
        revise_notes=LEAK,
        redraft_error=None,
        caveats=[LEAK],
        reason=LEAK,
        reason_code=LEAK,
        revisable=True,
    )
    facts = rules.progress_facts(made, status)
    assert LEAK not in json.dumps(facts)
    assert facts["subject"] == "2-bedroom unit"  # a place only in the shape of a postcode and state

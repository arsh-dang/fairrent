"""Plain wording of the code-written report (SPEC 7, AC-107): from the live run of 2026-12-22."""

from __future__ import annotations

from typing import Any

import pytest

from fairrent.agent import rules

CMP: dict[str, Any] = {
    "basis": "record",
    "band": "below",
    "band_basis": "observed_range",
    "n": 232,
    "median_weekly_aud": 1425,
    "asking_vs_median_aud": -475,
    "asking_vs_median_pct": -33.3,
    "percentile": 2,
    "fair_range": {"low": 1250, "high": 1650},
    "area": {"kind": "postcode", "postcode": "2000", "state": "NSW"},
    "period": {"from": "2025-12-01", "to": "2026-11-30"},
    "data_as_of": "2026-11-01",
    "window_months": 12,
}
STATE: dict[str, Any] = {
    "comparison": CMP,
    "request": {"bedrooms": 3, "dwelling_type": "house", "asking_weekly_rent_aud": 950},
    "nearby_summary": {"comparable": False, "cheaper": []},
    "as_of": "2026-12-22",
}


# cheaper areas are not shown below typical, so the nearby wording needs a rent above it
ABOVE = {**CMP, "band": "above", "asking_vs_median_aud": 475, "asking_vs_median_pct": 33.3}


def headline() -> str:
    return rules.headline_block(rules.build_facts(STATE))


def test_the_dwelling_note_is_only_in_keep_in_mind() -> None:
    assert rules.build_facts(STATE)["subject"] == "3-bedroom house, postcode 2000, NSW"
    assert any("house includes terraces" in c for c in rules.caveats(STATE))


def test_the_range_is_called_typical_and_the_records_recent_leases() -> None:
    text = headline()
    assert "below the typical range of recent leases" in text
    assert "## Typical range\n$1,250 to $1,650" in text
    assert "- Recent leases: 232" in text
    for old in ("middle half", "Fair range", "Matching records", "matching records"):
        assert old not in text
    assert "records_in_window" not in rules.build_facts(STATE)


@pytest.mark.parametrize(
    ("number", "word"),
    [(0, "0th"), (1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (12, "12th"),
     (13, "13th"), (21, "21st"), (52, "52nd"), (93, "93rd"), (100, "100th")],
)  # fmt: skip
def test_percentiles_are_ordinals(number: int, word: str) -> None:
    facts = {**rules.build_facts(STATE), "percentile": number}
    assert f"- Percentile: {word}" in rules.headline_block(facts)
    assert rules.build_view(facts, "", [], [])["percentile"] == word


def test_nearby_areas_that_cannot_be_compared_are_said_plainly() -> None:
    assert "We couldn't compare nearby areas fairly this time." in rules.headline_block(
        rules.build_facts({**STATE, "comparison": ABOVE})
    )


def test_the_footer_period_is_in_months() -> None:
    last = rules.sources_lines(CMP)[-1]
    assert last == "Period: Dec 2025 – Nov 2026; latest data month: Nov 2026."

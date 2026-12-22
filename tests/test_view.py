"""The draft as data: plain strings that the draft itself prints (AC-94)."""

from __future__ import annotations

from typing import Any

from fairrent.agent import rules

FACTS: dict[str, Any] = {
    "subject": "2-bedroom unit, postcode 2300, NSW",
    "asking": "$520",
    "basis": "record",
    "basis_label": "individual bond lodgements",
    "records_in_window": 179,
    "median": "$520",
    "asking_vs_median": None,
    "verdict": None,
    "reason_no_verdict": "A verdict is not possible from the data available for this area.",
    "percentile": 50,
    "fair_range": None,
    "nearby_cheaper": [{"area": "2302", "median": "$480", "cheaper_by": "$40"}],
    "nearby_compared": True,
}


def view(written: str) -> dict[str, Any]:
    return rules.build_view(FACTS, written, ["A caveat."], ["A source."])


def test_sections_are_plain_lines() -> None:
    written = (
        "## What this means\nThe rent is **about** _typical_ for `2300`.\n\n"
        "## Negotiation points\n- **Ask** about the lease\n2. Mention my_file\n* *Third*"
    )
    assert view(written)["sections"] == [
        {"title": "What this means", "lines": ["The rent is about typical for 2300."]},
        {
            "title": "Negotiation points",
            "lines": ["Ask about the lease", "Mention my_file", "Third"],
        },
    ]


def test_text_before_the_first_heading_is_under_one_heading_in_draft_and_view() -> None:
    written = "Intro.\n\n## What this means\nMore."
    assert view(written)["sections"] == [{"title": "What this means", "lines": ["Intro.", "More."]}]
    draft = rules.assemble_draft(FACTS, "Just a paragraph.")
    assert "## What this means\nJust a paragraph." in draft


def test_counts_are_the_strings_the_draft_prints() -> None:
    made = view("x")
    draft = rules.assemble_draft(FACTS, "x")
    assert (made["records"], made["percentile"]) == ("179", "50")
    assert "- Matching records: 179" in draft and "- Percentile: 50" in draft
    assert made["verdict"] is None and made["verdict_text"] in draft
    assert made["nearby_cheaper"] == FACTS["nearby_cheaper"]

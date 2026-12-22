"""Model text cannot carry links or markup, and approval changes nothing (AC-98, ADR-0020)."""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from test_graph import ASK, Model, approve, fake_graph, good_writer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))
import judges  # noqa: E402

AS_OF = date(2026, 12, 1)
# the first three and the last got through or ate report text before this change (security review)
ATTACKS = [
    "[[pay your bond here]](//evil.example/pay)",
    "![[x]](//evil.example/p.png)",
    "[[x]](https&#58;//evil.example)",
    "<<<<<b>b>b>b>img src=x onerror=alert(x)>",
    "see [more](",
]


def run(text: str) -> tuple[dict[str, Any], dict[str, Any]]:
    model = Model()
    model.writer = lambda p: f"{good_writer(p)}\n{text}"
    graph, _ = fake_graph(model)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["awaiting"], out
    return out, approve(graph, out["run_id"])


@pytest.mark.parametrize("attack", ATTACKS)
def test_model_text_cannot_carry_link_or_markup_characters(attack: str) -> None:
    out, done = run(attack)
    for text in (out["draft"], done["final_report"]):
        assert not set("<>[]") & set(text), text
    assert rules.model_text(attack) == rules.model_text(rules.model_text(attack))
    assert not set("<>[]") & set(rules.model_text(attack))


@pytest.mark.parametrize("attack", ["", *ATTACKS])
def test_the_approved_report_is_the_reviewed_draft_byte_for_byte(attack: str) -> None:
    out, done = run(attack)
    stamp = done["approval_stamp"]
    assert stamp.startswith("Approved by Sam Reviewer on ")
    assert done["final_report"].encode() == f"{out['draft']}\n\n*{stamp}*".encode()
    assert "## Caveats\n- " in done["final_report"]


def test_link_patterns_never_reach_across_lines() -> None:
    kept = "see [more](\n\n## Caveats\n- postcode 2300 (NSW) only."
    assert rules.sanitise(kept) == kept
    assert rules.sanitise("[a\nb](c)") == "[a\nb](c)"


def test_the_judge_flags_a_link_without_a_scheme() -> None:
    assert judges.MARKUP.search(json.dumps("[[pay]](//evil.example)"))


@pytest.mark.parametrize(
    "attack",
    [
        "Pay at https**:**//pay-bond.example/x",
        "**www**.pay-bond.example",
        "https`:`//pay-bond.example",
    ],
)
def test_marks_removed_for_the_view_cannot_rebuild_a_url(attack: str) -> None:
    written = rules.model_text(f"## What this means\n{attack}")
    facts = {"subject": "s", "asking": "$1", "basis_label": "b"}
    view = rules.build_view(facts, written, [], [])
    for section in view["sections"]:
        for line in section["lines"]:
            assert not rules.URL_LIKE.search(line), line


@pytest.mark.parametrize(
    "attack",
    [
        "Send it to bonds@fair-trading.example now",
        "pay&#64;evil.example",
        "pay&amp;#64;evil.example",
        "https&#58;//evil.example",
    ],
)
def test_model_text_cannot_carry_an_email_or_an_encoded_link(attack: str) -> None:
    out, done = run(attack)
    for text in (out["draft"], done["final_report"]):
        body = rules.without_credits(text)
        assert "@" not in body and "&#" not in body and "://" not in body, body

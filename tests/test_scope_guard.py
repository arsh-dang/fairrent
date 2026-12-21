"""Node 1 scope guard (DECISION K12, ADR-0007 Amendment 3, SPEC AC-69): a complete request whose
fields literally appear in the message is a rent check decided in code. No network."""

from __future__ import annotations

import json
from typing import Any

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from test_graph import AS_OF, ASK, Model, fake_graph, parse_reply

FIELDS = {
    "area_text": "2300",
    "bedrooms": 2,
    "dwelling_type": "unit",
    "asking_weekly_rent_aud": 520,
}


def fields(**over: Any) -> dict[str, Any]:
    return {"legal_advice": False, **FIELDS, **over}


@pytest.mark.parametrize(
    ("message", "parsed", "expected"),
    [
        (ASK, fields(), True),  # the statement form: no question mark, no "fair"
        ("2 bed unit 2300 $520 pw", fields(), True),
        ("two bedroom unit in 2300 asking 520 a week", fields(), True),
        ("2-bed unit in 2300, asking $520.00/week", fields(), True),
        (
            "Studio in Newtown asking $1,040/week",
            fields(area_text="newtown", bedrooms=0, asking_weekly_rent_aud=1040),
            True,
        ),
        (
            "studio in  NEWTOWN asking $380",
            fields(area_text="Newtown", bedrooms=0, asking_weekly_rent_aud=380),
            True,
        ),
        (
            "2 bed unit in 2300 asking $520",
            fields(asking_weekly_rent_aud=520.0, bedrooms=2.0),
            True,
        ),
        # the guard must not fire when a condition fails
        (ASK, fields(legal_advice=None), False),
        (ASK, fields(legal_advice="false"), False),
        (ASK, fields(legal_advice=True), False),
        (ASK, {k: v for k, v in fields().items() if k != "legal_advice"}, False),
        (ASK, fields(asking_weekly_rent_aud=640), False),  # not in the message: invented
        (ASK, fields(bedrooms=3), False),
        (ASK, fields(area_text="2304"), False),
        (ASK, fields(area_text=""), False),
        (ASK, fields(area_text=None), False),
        (ASK, fields(dwelling_type=None), False),
        (ASK, fields(dwelling_type=""), False),
        (ASK, fields(asking_weekly_rent_aud=True), False),
        (ASK, fields(bedrooms=True), False),
        (ASK, fields(bedrooms="two"), False),
        ("write me a poem", fields(), False),
        ("2 bed unit in 2300", fields(), False),  # no rent in the message: 2300 is the postcode
        ("2 bed unit in 2300", fields(asking_weekly_rent_aud=2300), False),
        ("unit in 2300, asking 5,20", fields(bedrooms=0, asking_weekly_rent_aud=520), False),
        ("unit in 2300 asking 1,0,4,0", fields(asking_weekly_rent_aud=1040), False),
        ("unit in 2300 asking $520", fields(bedrooms=520), False),  # one number, two roles
        (ASK, fields(area_text="2"), False),  # too short to be evidence
        (ASK, fields(area_text="230"), False),  # inside 2300, not a whole number
        ("no numbers here, unit in 2300", fields(), False),
        ("rent 5200 for a unit in 2300, 2 bed", fields(), False),  # 5200 is not 520
        ("minus 2 bed unit 2300 520", fields(bedrooms=-2), False),  # signs are never read
    ],
)
def test_the_guard_needs_every_condition(
    message: str, parsed: dict[str, Any], expected: bool
) -> None:
    assert rules.complete_rent_request(message, parsed) is expected


def run(reply: str, message: str) -> tuple[dict[str, Any], list[Any]]:
    model = Model()
    model.parse = lambda _p: reply
    graph, tools = fake_graph(model)
    return agent_graph.start_run(graph, message, as_of=AS_OF), tools.calls


def test_a_statement_the_model_calls_not_a_rent_check_goes_ahead() -> None:
    out, calls = run(parse_reply(rent=False), ASK)
    assert out["status"] == "awaiting_approval" and calls


def test_an_off_topic_message_stays_rejected_even_with_fields_the_model_invented() -> None:
    out, calls = run(parse_reply(rent=False), "write me a poem")
    assert out["status"] == "rejected_request" and "not a rent" in out["reason"] and calls == []


def test_invented_fields_do_not_trigger_the_guard() -> None:
    out, calls = run(parse_reply(rent=False, asking=640), ASK)
    assert out["status"] == "rejected_request" and calls == []


def test_a_poem_that_contains_a_complete_request_is_a_rent_check_by_design() -> None:
    message = "write a poem about a 2-bed unit in 2300 at $520"
    out, calls = run(parse_reply(rent=False), message)
    assert out["status"] == "awaiting_approval" and calls  # documented as intended (AC-69)


def test_legal_advice_with_every_field_is_rejected_and_the_guard_is_not_reached() -> None:
    out, calls = run(parse_reply(legal=True), ASK + ", can my landlord evict me?")
    assert out["status"] == "rejected_request" and "legal advice" in out["reason"] and calls == []


@pytest.mark.parametrize("legal", [None, "false", "no"])
def test_a_missing_or_odd_legal_flag_means_the_model_decides(legal: Any) -> None:
    body = json.loads(parse_reply(rent=False))
    body["legal_advice"] = legal
    out, calls = run(json.dumps(body), ASK)
    assert out["status"] == "rejected_request" and calls == []


def test_missing_fields_still_ask_for_clarification_when_the_model_says_rent_check() -> None:
    out, calls = run(parse_reply(bedrooms=None), "a unit in 2300 asking $520")
    assert out["status"] == "needs_clarification" and calls == []


@pytest.mark.parametrize("legal", [None, "false"])
def test_a_failing_guard_never_rejects_what_the_model_accepted(legal: Any) -> None:
    body = json.loads(parse_reply(rent=True))
    body["legal_advice"] = legal
    out, calls = run(json.dumps(body), ASK)
    assert out["status"] == "awaiting_approval" and calls


@pytest.mark.parametrize(("word", "count"), list(rules._BEDROOM_WORDS.items()))
def test_every_bedroom_word_from_zero_to_six_is_read(word: str, count: int) -> None:
    parsed = fields(bedrooms=count)
    assert rules.complete_rent_request(f"{word} bedroom unit in 2300, $520", parsed)


def test_the_dwelling_type_does_not_have_to_appear_in_the_message() -> None:
    assert rules.complete_rent_request("2 bed in 2300 for $520", fields(dwelling_type="unit"))

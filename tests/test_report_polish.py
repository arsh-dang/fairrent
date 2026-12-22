"""Plain English, a gap that may repeat only when exact, local time display (K13 B, K23, AC-72)."""

from __future__ import annotations

from typing import Any

import pytest

from fairrent import envfile
from fairrent.agent import prompts, rules
from fairrent.config import ConfigError, load_config, valid_timezone

BASE = {"MODEL_PROVIDER": "ollama", "MODEL_NAME": "m1"}


def state(
    n: int = 16, band: str | None = None, notes: list[str] | None = None, months: int = 6
) -> dict[str, Any]:
    return {
        "as_of": "2026-12-22",
        "request": {"bedrooms": 2, "dwelling_type": "unit", "asking_weekly_rent_aud": 520},
        "comparison": {
            "basis": "record",
            "n": n,
            "band": band,
            "median_weekly_aud": 710,
            "window_months": 6,
            "months_present": months,
            "data_as_of": "2026-11-01",
            "area": {"postcode": "2300", "state": "NSW"},
            "matched": {"pooled": False},
            "notes": notes or [],
        },
        "nearby_summary": {"comparable": False, "cheaper": []},
    }


# ---- time -------------------------------------------------------------------------------------


def test_a_utc_time_is_shown_in_the_configured_zone() -> None:
    at = "2026-12-21T15:30:00+00:00"  # still the 21st in UTC, already the 22nd in Sydney
    assert rules.local_stamp(at, "Australia/Sydney") == "2026-12-22 02:30 AEDT"
    assert rules.local_stamp(at, "UTC") == "2026-12-21 15:30 UTC"


def test_a_time_without_an_offset_is_taken_as_utc_and_no_zone_means_local() -> None:
    assert rules.local_stamp("2026-12-21T15:30:00", "UTC") == "2026-12-21 15:30 UTC"
    assert rules.local_stamp("2026-12-21T15:30:00+00:00", None)  # the machine's own zone


@pytest.mark.parametrize("name", ["Australia/Sydney", "UTC", "America/Argentina/Buenos_Aires"])
def test_real_zone_names_are_accepted(name: str) -> None:
    assert valid_timezone(name)
    assert load_config({**BASE, "FAIRRENT_TIMEZONE": name}).timezone == name


@pytest.mark.parametrize(
    "name",
    ["Nowhere/City", "../etc/passwd", "/etc/localtime", "UTC\n", "A" * 80, "Aus tralia", "+10"],
)
def test_other_zone_values_are_a_config_error_that_does_not_echo_the_value(name: str) -> None:
    assert not valid_timezone(name)
    with pytest.raises(ConfigError) as caught:
        load_config({**BASE, "FAIRRENT_TIMEZONE": name})
    text = str(caught.value)
    assert "FAIRRENT_TIMEZONE" in text and name.strip() not in text


def test_the_setting_is_not_in_the_settings_file_allowlist_and_unset_means_local() -> None:
    # Widening the allowlist needs its own decision (ADR-0011): the zone comes from the shell.
    assert "FAIRRENT_TIMEZONE" not in envfile.ALLOWED_KEYS
    assert load_config(BASE).timezone is None


# ---- wording ----------------------------------------------------------------------------------

JARGON = ("n<", "pool_adjacent", "null_reason", "band", "basis=", "  ", "_")


def test_caveats_are_plain_english_without_internal_names() -> None:
    lines = rules.caveats(state(notes=["Based on 16 leases from Aug 2025 to Nov 2026."]))
    text = "\n".join(lines)
    assert "Covers leases lodged in the 6 months to Nov 2026." in lines
    assert not any("Not enough recent leases" in line for line in lines)  # said once, in Verdict
    assert "Based on 16 leases from Aug 2025 to Nov 2026." in lines
    assert (
        "Nearby areas are not compared because this figure uses a wider time window than theirs."
        in lines
    )
    for word in JARGON:
        assert word not in text, word


def test_the_no_verdict_reason_is_a_sentence_built_from_the_count() -> None:
    assert rules.no_verdict_reason(state(n=16)["comparison"]) == (
        "Not enough recent leases to give a verdict (16 found; at least 20 needed)."
    )
    assert rules.no_verdict_reason(state(n=40, band="below")["comparison"]) is None
    other = state(n=40)["comparison"]
    assert "not possible" in str(rules.no_verdict_reason(other))


def test_the_facts_given_to_the_writer_carry_the_plain_reason() -> None:
    facts = rules.build_facts({**state(n=16), "request": state()["request"]})
    assert facts["reason_no_verdict"] == (
        "Not enough recent leases to give a verdict (16 found; at least 20 needed)."
    )


def test_the_facts_line_is_one_compact_sentence() -> None:
    assert rules.facts_line(state(n=25)) == (
        "Checked against the data: 25 leases, median $710, asking $520, 6 months to Nov 2026."
    )
    assert rules.facts_line({}) == ""


def test_the_writer_is_told_code_wrote_the_headline_and_not_to_judge_the_rent() -> None:
    text = prompts.DRAFT
    assert "ALREADY written" in text and "ONLY these sections" in text
    assert "do NOT write the verdict sentence" in text.replace(
        "Do NOT write a Verdict section and ", ""
    )
    assert "may repeat a figure" in text and "character for character" in text


def test_a_plain_reason_passes_the_draft_check() -> None:
    cmp_state = {**state(n=16), "request": state()["request"]}
    facts = rules.build_facts(cmp_state)
    draft = (
        "## Subject\n2-bedroom unit, postcode 2300, NSW\n\n## Verdict\n"
        f"{facts['reason_no_verdict']} The asking rent is $190 (26.8%) below the median.\n\n"
        "## Where this rent sits\nThe median is $710.\n\n## Fair range\nNot available.\n\n"
        "## Nearby cheaper areas\nThere are none."
    )
    cmp_state["comparison"].update(asking_vs_median_aud=-190, asking_vs_median_pct=-26.8)
    facts = rules.build_facts(cmp_state)
    assert rules.draft_problems(draft, facts) == []


def test_a_fully_covered_window_says_which_months_a_partial_one_leaves_to_the_tool_note() -> None:
    assert "Covers leases lodged in the 6 months to Nov 2026." in rules.caveats(state(months=6))
    partial = rules.caveats(
        state(months=4, notes=["Based on 16 leases from Aug 2026 to Nov 2026."])
    )
    assert not any(line.startswith("Covers leases") for line in partial)
    assert "Based on 16 leases from Aug 2026 to Nov 2026." in partial


def test_an_unknown_zone_given_to_the_graph_falls_back_to_a_utc_stamp() -> None:
    at = "2026-12-21T15:30:00+00:00"
    assert rules.local_stamp(at, "No/Such_Zone") == "2026-12-21 15:30 UTC"


def _facts_with_verdict() -> dict[str, Any]:
    st = {**state(n=40, band="below"), "request": state()["request"]}
    st["comparison"].update(
        asking_vs_median_aud=-190, asking_vs_median_pct=-26.8, percentile=5, n=40,
        fair_range={"low": 600, "high": 800}, band_basis="record",
    )  # fmt: skip
    return rules.build_facts(st)


def _draft(
    verdict_text: str, sits: str = "The median is $710.", fair: str = "Not available."
) -> str:
    return (
        f"## Subject\n2-bedroom unit, postcode 2300, NSW\n\n## Verdict\n{verdict_text}\n\n"
        f"## Where this rent sits\n{sits}\n\n## Fair range\n{fair}\n\n"
        "## Nearby cheaper areas\nThere are none."
    )


def test_the_verdict_section_must_be_the_sentence_only() -> None:
    facts = _facts_with_verdict()
    sentence = facts["verdict"]["sentence"]
    fair = facts["fair_range"]
    assert rules.draft_problems(_draft(sentence, fair=fair), facts) == []
    extra = rules.draft_problems(
        _draft(sentence + " A real saving for a renter.", fair=fair), facts
    )
    assert any("sentence only" in p for p in extra)


def test_the_gap_to_the_median_may_repeat_but_must_always_match() -> None:
    facts = _facts_with_verdict()
    gap = facts["asking_vs_median"]
    sentence, fair = facts["verdict"]["sentence"], facts["fair_range"]
    twice = _draft(sentence, sits=f"The median is $710; asking is {gap}.", fair=fair)
    assert rules.draft_problems(twice, facts) == []  # K23: a correct repeat is fine
    wrong = _draft(sentence, sits="The median is $710; asking is $191 (26.8%) below the median.")
    assert any("differs from the computed one" in p for p in rules.draft_problems(wrong, facts))


def test_without_a_verdict_the_section_must_give_the_reason_word_for_word() -> None:
    st = {**state(n=16), "request": state()["request"]}
    st["comparison"].update(asking_vs_median_aud=-190, asking_vs_median_pct=-26.8)
    facts = rules.build_facts(st)
    ok = _draft(f"{facts['reason_no_verdict']} The asking rent is {facts['asking_vs_median']}.")
    assert rules.draft_problems(ok, facts) == []
    vague = rules.draft_problems(
        _draft("No verdict is possible because the sample is small."), facts
    )
    assert any("reason word for word" in p for p in vague)

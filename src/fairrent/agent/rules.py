"""Deterministic graph rules: the retry ladder, check_results, nearby_summary, the facts the
writer sees, the draft check and report clean-up (SPEC 3, 5.5, 7, 8). No LLM and no I/O here, so
every number a report states comes from tool results by plain Python."""

from __future__ import annotations

import html
import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, tzinfo
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fairrent.agent.state import MAX_RETRIES
from fairrent.areanames import SUBURBS_SHOWN, plain_name
from fairrent.models import Dwelling, State

# SPEC 5.5: bedrooms and dwelling type are never widened.
LADDER: tuple[dict[str, Any], ...] = (
    {"window_months": 6, "pool_adjacent": False},
    {"window_months": 12, "pool_adjacent": False},
    {"window_months": 12, "pool_adjacent": True},
    {"window_months": 24, "pool_adjacent": True},
)
NEARBY_WINDOW_MONTHS = LADDER[0]["window_months"]  # same period as the first pass (SPEC 5.5)
MAX_NEARBY = 5
MIN_N_VERDICT = 20
MIN_N_THIN = 8
STALE_AFTER_DAYS = 90  # provisional: a caveat, not a verdict input
RETRYABLE = {"DB_UNAVAILABLE", "TIMEOUT"}
FINAL_ERRORS = {"AMBIGUOUS_AREA": "needs_clarification", "OUT_OF_COVERAGE": "rejected_request"}
GENERAL_INFORMATION = "General information, not advice."
# ADR-0023: safety-warning thresholds, not a verdict rule or a range of their own
UNUSUAL_PERCENTILE = 5  # record data: the percentile as shown is under this
UNUSUAL_RANGE_SHARE = (3, 5)  # median data: under 60% of the indicative range's low end
THIN_MEDIAN_SHARE = (1, 2)  # no verdict: under half the median, the caveat only
SCAM_CAVEAT = (
    "Rents this far below typical can mean a room-only listing, a data error, or a scam. "
    "Inspect in person and never pay before signing a lease."
)

# ---- scope guard (DECISION K12, ADR-0007 Amendment 3, SPEC AC-69) --------------------------

# Thousands commas only in groups of three; never reads a sign: "2-bed" is the number 2.
_MESSAGE_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_BEDROOM_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
MIN_AREA_LENGTH = 3


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _message_numbers(folded: str) -> list[Decimal]:
    found: list[Decimal] = []
    for token in _MESSAGE_NUMBER.findall(folded):
        try:
            found.append(Decimal(token.replace(",", "")))
        except InvalidOperation:
            continue
    return found


def _whole_number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def complete_rent_request(message: str, parsed: dict[str, Any]) -> bool:
    """True when code, not the model, can say this is a rent check: the model reported all four
    fields, `legal_advice` is exactly False, and each field literally occurs in the message. The
    area text must match as a whole word or number (at least 3 characters); the asking rent and
    the bedrooms must come from different numbers in the message once the area's own text is
    taken out (bedrooms may instead be a word zero to six or "studio"). Any failure means False:
    the model's own `is_rent_check` then decides, as before."""
    if parsed.get("legal_advice") is not False:
        return False
    area, kind = parsed.get("area_text"), parsed.get("dwelling_type")
    if not (isinstance(area, str) and isinstance(kind, str) and kind.strip()):
        return False
    folded, area_text = _fold(message), _fold(area)
    if len(area_text) < MIN_AREA_LENGTH:
        return False
    whole_area = re.compile(r"(?<![0-9a-z])" + re.escape(area_text) + r"(?![0-9a-z])")
    if not whole_area.search(folded):
        return False
    rent = _whole_number(parsed.get("asking_weekly_rent_aud"))
    beds = _whole_number(parsed.get("bedrooms"))
    if rent is None or beds is None:
        return False
    rest = whole_area.sub(" ", folded, count=1)  # the area's own digits are not a rent or a count
    numbers = _message_numbers(rest)
    if rent not in numbers:
        return False
    numbers.remove(rent)  # one number cannot be both the rent and the bedroom count
    if beds in numbers:
        return True
    words = set(re.findall(r"[a-z]+", rest))
    if any(_BEDROOM_WORDS[w] == beds for w in words & _BEDROOM_WORDS.keys()):
        return True
    return beds == 0 and "studio" in words


# ---- check_results --------------------------------------------------------------------------


def check_results(state: dict[str, Any]) -> dict[str, Any]:
    """Decide ok / retry / retry_same / thin / fail / insufficient and say why (SPEC 3 edges)."""
    errors = state.get("tool_errors") or []
    retry = int(state.get("retry_count", 0))
    for err in errors:
        if err["code"] in FINAL_ERRORS:
            return {"decision": FINAL_ERRORS[err["code"]], "reasons": [err["code"]]}
    if any(err["code"] in RETRYABLE for err in errors):
        if retry < MAX_RETRIES:
            return {"decision": "retry_same", "reasons": ["retryable tool error"]}
        return {"decision": "fail", "reasons": ["retryable error persisted"]}
    if errors:
        return {"decision": "fail", "reasons": [errors[0]["code"]]}
    cmp = state.get("comparison") or {}
    if cmp.get("basis") == "median":
        if cmp.get("available"):
            return {"decision": "ok", "reasons": []}
        return {"decision": "insufficient", "reasons": [str(cmp.get("reason", "unavailable"))]}
    n = int(cmp.get("n") or 0)
    if n >= MIN_N_VERDICT:
        return {"decision": "ok", "reasons": []}
    if retry < MAX_RETRIES:
        return {"decision": "retry", "reasons": [f"n={n} is below {MIN_N_VERDICT}"]}
    if n >= MIN_N_THIN:
        return {"decision": "thin", "reasons": [f"n={n} after the widening ladder"]}
    return {"decision": "insufficient", "reasons": [f"n={n} after the widening ladder"]}


# ---- nearby_summary (SPEC 5.5) --------------------------------------------------------------


def nearby_summary(comparison: dict[str, Any], stats: list[dict[str, Any]]) -> dict[str, Any]:
    """Neighbours whose median is below the home median, cheapest first, with the dollar gap.

    No percentage threshold. Areas that are unavailable, thin, a different basis or a pool member
    are excluded and counted.
    """
    home = comparison.get("median_weekly_aud")
    cheaper: list[dict[str, Any]] = []
    excluded = 0
    matched = comparison.get("matched") or {}
    pooled = set(matched.get("pooled_members") or [])
    # SPEC 5.5: same period only. A widened or pooled home figure is not comparable with the
    # first-pass window, unpooled neighbour medians, so say so instead of comparing.
    comparable = (
        not matched.get("pooled") and comparison.get("window_months") == NEARBY_WINDOW_MONTHS
    )
    if not comparable:
        return {"cheaper": [], "excluded": len(stats), "comparable": False}
    for item in stats:
        name = (item.get("area") or {}).get("name")
        median = item.get("median_weekly_aud")
        usable = (
            isinstance(home, int)
            and isinstance(median, int)
            and item.get("available")
            and not item.get("low_sample")
            and item.get("basis") == comparison.get("basis")
            and name not in pooled
        )
        if not usable:
            excluded += 1
        elif isinstance(home, int) and isinstance(median, int) and median < home:
            cheaper.append(
                {"area": name, "median_weekly_aud": median, "difference_aud": home - median}
            )
        else:
            excluded += 1
    cheaper.sort(key=lambda row: (row["median_weekly_aud"], str(row["area"])))
    return {"cheaper": cheaper, "excluded": excluded, "comparable": True}


def name_nearby(facts: dict[str, Any], nearby: list[dict[str, Any]]) -> dict[str, Any]:
    """The facts with each cheaper postcode followed by its suburbs, for the printed draft only.

    Applied after the writer's text has been checked, so the model never sees the names (AC-120).
    """
    named: dict[str, str] = {}
    for item in nearby:
        names = [n for raw in (item.get("suburbs") or [])[:SUBURBS_SHOWN] if (n := plain_name(raw))]
        if names:
            if item.get("more_suburbs"):
                listed = f"{', '.join(names)} and others"
            else:
                listed = " and ".join(names)
            named[str(item.get("area"))] = f"{item.get('area')} (includes {listed})"
    rows = [
        {**row, "area": named.get(str(row["area"]), row["area"])} for row in facts["nearby_cheaper"]
    ]
    return {**facts, "nearby_cheaper": rows}


# ---- coverage -------------------------------------------------------------------------------

# Australia Post's ranges, for naming the state of an area we have no data for. NSW is the rest.
_POSTCODE_STATES: tuple[tuple[int, int, str], ...] = (
    (200, 299, "ACT"), (800, 999, "Northern Territory"), (2600, 2618, "ACT"),
    (2900, 2920, "ACT"), (3000, 3999, "Victoria"), (4000, 4999, "Queensland"),
    (5000, 5999, "South Australia"), (6000, 6999, "Western Australia"), (7000, 7999, "Tasmania"),
    (8000, 8999, "Victoria"), (9000, 9999, "Queensland"),
)  # fmt: skip
_STATE_NAMES = {
    "VIC": "Victoria", "QLD": "Queensland", "SA": "South Australia", "WA": "Western Australia",
    "TAS": "Tasmania", "NT": "Northern Territory", "ACT": "ACT",
}  # fmt: skip


def uncovered_state(request: dict[str, Any] | None) -> str | None:
    """The state to name for an area that is not covered, or None for NSW or unknown. Only one of
    these fixed names leaves this function: never the reader's own words (AC-111)."""
    request = request or {}
    area = str(request.get("area_text") or "").strip()
    if re.fullmatch(r"[0-9]{4}", area):
        number = int(area)
        return next((s for low, high, s in _POSTCODE_STATES if low <= number <= high), None)
    return _STATE_NAMES.get(str(request.get("state") or "").upper())


# ---- facts and caveats ----------------------------------------------------------------------


def money(value: int | float) -> str:
    return f"${int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP)):,}"


def signed_percent(value: float) -> str:
    return f"{abs(value):.1f}%"


def ordinal(number: int) -> str:
    """`2nd`, `11th`, `21st`."""
    teen = 10 <= number % 100 <= 20
    return f"{number}{'th' if teen else {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th')}"


def _month(raw: Any) -> str:
    """`Nov 2026` from an ISO date; the raw value if it is not one."""
    try:
        return f"{date.fromisoformat(str(raw)):%b %Y}"
    except ValueError:
        return str(raw)


def _stale(as_of: date, data_as_of: str | None) -> bool:
    if not data_as_of:
        return False
    return (as_of - date.fromisoformat(data_as_of)).days > STALE_AFTER_DAYS


def _month_label(cmp: dict[str, Any]) -> str:
    return _month(cmp.get("data_as_of"))


def not_enough_leases(n: int) -> str:
    return (
        f"Not enough recent leases to give a verdict ({n} found; at least {MIN_N_VERDICT} needed)."
    )


def no_verdict_reason(cmp: dict[str, Any]) -> str | None:
    """Why there is no verdict, in plain English and built in code (never from a rule code)."""
    if cmp.get("band") is not None:
        return None
    n = cmp.get("n")
    if cmp.get("basis") == "record" and isinstance(n, int) and n < MIN_N_VERDICT:
        return not_enough_leases(n)
    return "A verdict is not possible from the data available for this area."


def local_stamp(at: str, timezone: str | None) -> str:
    """`2026-12-22 02:07 AEDT` from a stored ISO 8601 time, in the configured zone."""
    moment = datetime.fromisoformat(at)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    zone: tzinfo | None = None
    try:
        zone = ZoneInfo(timezone) if timezone else None
    except (ZoneInfoNotFoundError, ValueError, OSError):
        zone = UTC  # a bad name must not lose an approval
    return moment.astimezone(zone).strftime("%Y-%m-%d %H:%M %Z")


def facts_line(state: dict[str, Any]) -> str:
    """One line for the person approving: what the report was checked against."""
    cmp, req = state.get("comparison") or {}, state.get("request") or {}
    parts = []
    if isinstance(cmp.get("n"), int):
        parts.append(f"{cmp['n']} leases")
    if cmp.get("median_weekly_aud") is not None:
        parts.append(f"median {money(cmp['median_weekly_aud'])}")
    if req.get("asking_weekly_rent_aud") is not None:
        parts.append(f"asking {money(req['asking_weekly_rent_aud'])}")
    if cmp.get("window_months"):
        parts.append(f"{cmp['window_months']} months to {_month_label(cmp)}")
    return "Checked against the data: " + ", ".join(parts) + "." if parts else ""


def unusually_low(cmp: dict[str, Any], asking: int) -> bool:
    """Only ever on top of a `below` verdict (ADR-0023)."""
    if cmp.get("band") != "below":
        return False
    if cmp.get("band_basis") == "adjacent_range":
        low = (cmp.get("indicative_range") or {}).get("low")
        part, whole = UNUSUAL_RANGE_SHARE
        return low is not None and asking * whole < low * part
    percentile = cmp.get("percentile")
    return percentile is not None and int(percentile) < UNUSUAL_PERCENTILE


def _far_below_a_median(cmp: dict[str, Any], asking: int) -> bool:
    """No verdict is possible, but the rent is still far under the only figure there is."""
    median = cmp.get("median_weekly_aud")
    part, whole = THIN_MEDIAN_SHARE
    return cmp.get("band") is None and median is not None and asking * whole < median * part


def caveats(state: dict[str, Any]) -> list[str]:
    """Caveats come from the data by rule, never from the writer (SPEC 7 item 7)."""
    cmp, req = state.get("comparison") or {}, state.get("request") or {}
    out: list[str] = []
    asking = req.get("asking_weekly_rent_aud")
    if asking is not None and (unusually_low(cmp, asking) or _far_below_a_median(cmp, asking)):
        out.append(SCAM_CAVEAT)  # first: it matters more than anything below
    area = cmp.get("area") or {}
    if cmp.get("basis") == "record":
        out.append(
            f"Based on rental bond lodgements for postcode {area.get('postcode')} "
            f"({area.get('state')}), not advertised asking rents; the two can differ."
        )
    window = cmp.get("window_months")
    months_present = cmp.get("months_present")
    partial = (
        isinstance(months_present, int) and isinstance(window, int) and months_present < window
    )
    if window and not partial:  # a partly filled window gets the tool's own "Based on ..." note
        out.append(f"Covers leases lodged in the {window} months to {_month_label(cmp)}.")
    # the "not enough leases" reason is stated once, in the Verdict section (see no_verdict_reason)
    matched = cmp.get("matched") or {}
    if matched.get("pooled"):
        members = [str(m) for m in (area.get("members") or []) if re.fullmatch(r"[0-9]{4}", str(m))]
        named = f" (postcodes {', '.join(members)})" if members else ""
        out.append(f"Figures describe a group of adjacent areas{named}, not the home area alone.")
    if area.get("kind") == "suburb" and not matched.get("pooled"):
        where = (
            f"postcode {area['postcode']}, which this suburb mostly sits in"
            if area.get("postcode")
            else "the suburb"
        )
        out.append(f"Figures are for {where}, not the wider local government area.")
    if req.get("dwelling_type") == "house" and area.get("state") == "NSW":
        out.append("In this data, house includes terraces, townhouses and semi-detached homes.")
    if _stale(date.fromisoformat(state["as_of"]), cmp.get("data_as_of")):
        out.append(f"The latest data is from {cmp.get('data_as_of')}, so it may be out of date.")
    for note in cmp.get("notes") or []:
        out.append(str(note))
    out.append(GENERAL_INFORMATION)
    return out


# CC BY 4.0: the exact credit of every dataset a report draws on, by state (the rents, then the ABS
# boundaries behind nearby areas). The same text as config/sources.toml; a test holds them equal.
_ABS_CREDIT = "Source: Australian Bureau of Statistics"
CREDITS: dict[str, tuple[str, ...]] = {
    "NSW": (
        "© State of New South Wales. For current information go to www.nsw.gov.au.",
        _ABS_CREDIT,
    ),
    "VIC": (
        "Homes Victoria, Rental Report - Quarterly: Moving Annual Rents by Suburb and Town, "
        "CC BY 4.0.",
        _ABS_CREDIT,
    ),
}
LICENCE_LINE = (
    "Licence: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). "
    "Figures are calculated from this data."
)
# text written by code that the clean-up must leave exactly as it is
_TRUSTED = tuple(dict.fromkeys([*(c for group in CREDITS.values() for c in group), LICENCE_LINE]))


def credit_state(cmp: dict[str, Any]) -> str | None:
    """The state whose credits a report needs, or None when we have none (so no report)."""
    state = (cmp.get("area") or {}).get("state")
    return state if state in CREDITS else None


def sources_lines(cmp: dict[str, Any]) -> list[str]:
    period = cmp.get("period") or {}
    return [
        *CREDITS[(cmp.get("area") or {})["state"]],
        LICENCE_LINE,
        f"Period: {_month(period.get('from'))} – {_month(period.get('to'))}; "
        f"latest data month: {_month_label(cmp)}"
        + (f"; file updated: {cmp['source_updated']}." if cmp.get("source_updated") else "."),
    ]


BAND_WORDS = ("below", "within", "above")


def gap_text(diff: int, pct: float, direction: str) -> str:
    """The one place the asking-vs-median wording is built."""
    if diff == 0:
        return "the same as the median"  # "$0 (0.0%) equal to" read as a fault (AC-113)
    return f"{money(abs(diff))} ({signed_percent(pct)}) {direction} the median"


def verdict_field(
    cmp: dict[str, Any], asking: int, diff: int | None, pct: float | None, direction: str | None
) -> dict[str, Any] | None:
    """The verdict, fixed in code (DECISION K6): the writer copies it, never decides it.

    `direction` is the band against the observed range (below/within/above) and `figure` is the
    asking rent's gap to the median. None when there is no band (no verdict is possible).
    """
    band = cmp.get("band")
    if band not in BAND_WORDS or diff is None or pct is None or direction is None:
        return None
    figure = gap_text(diff, pct, direction)
    unusual = unusually_low(cmp, asking)
    basis_text = (
        "the indicative range from adjacent suburb medians (Indicative, based on moving annual "
        "suburb medians, not individual leases)"
        if cmp.get("band_basis") == "adjacent_range"
        else "the typical range of recent leases"
    )
    return {
        "direction": band,
        "figure": figure,
        "unusual": unusual,
        "sentence": (
            f"The asking rent of {money(asking)} is "
            f"{'unusually low: ' if unusual else ''}{band} {basis_text}; it is {figure}."
        ),
    }


def _subject(req: dict[str, Any], area: dict[str, Any]) -> str:
    beds = "studio" if req["bedrooms"] == 0 else f"{req['bedrooms']}-bedroom"
    kind = req["dwelling_type"]
    where = ", ".join(str(x) for x in (area.get("postcode"), area.get("state")) if x)
    return f"{beds} {kind}, postcode {where}" if where else f"{beds} {kind}"


def build_facts(state: dict[str, Any]) -> dict[str, Any]:
    """Everything the writer may state, pre-formatted. The draft check allows only these."""
    cmp, req = state["comparison"], state["request"]
    asking = req["asking_weekly_rent_aud"]
    diff, pct = cmp.get("asking_vs_median_aud"), cmp.get("asking_vs_median_pct")
    area = cmp.get("area") or {}
    direction = None
    if diff is not None:
        direction = "above" if diff > 0 else "below" if diff < 0 else "equal to"
    verdict_value = verdict_field(cmp, asking, diff, pct, direction)
    facts: dict[str, Any] = {
        "subject": _subject(req, area),
        "asking": money(asking),
        "basis": cmp.get("basis"),
        "basis_label": "NSW rental bond lodgements (individual records)"
        if cmp.get("basis") == "record"
        else "moving annual suburb medians",
        "recent_leases": cmp.get("n"),
        "median": money(cmp["median_weekly_aud"]) if cmp.get("median_weekly_aud") else None,
        "asking_vs_median": (
            gap_text(diff, pct, direction)
            if diff is not None and pct is not None and direction
            else None
        ),
        "verdict": verdict_value,
        "verdict_basis": cmp.get("band_basis"),
        "percentile": cmp.get("percentile"),
        "fair_range": (
            f"{money(cmp['fair_range']['low'])} to {money(cmp['fair_range']['high'])}"
            if cmp.get("fair_range")
            else None
        ),
        "indicative_range": None,
        "reason_no_verdict": no_verdict_reason(cmp),
        "nearby_cheaper": [
            {
                "area": row["area"],
                "median": money(row["median_weekly_aud"]),
                "cheaper_by": money(row["difference_aud"]),
            }
            for row in (state.get("nearby_summary") or {}).get("cheaper", [])
        ],
        "nearby_compared": (state.get("nearby_summary") or {}).get("comparable") is not False,
        "negotiation_allowed": verdict_value is not None and verdict_value["direction"] == "above",
    }
    return facts


# ---- the headline, built by code (DECISION K23) ------------------------------------------------


def verdict_sentence(facts: dict[str, Any]) -> str:
    """The verdict as the draft states it, or why there is none."""
    verdict = facts.get("verdict")
    if verdict is not None:
        return str(verdict["sentence"])
    gap_line = (
        f" The asking rent of {facts['asking']} is {facts['asking_vs_median']}."
        if facts.get("asking_vs_median")
        else ""
    )
    return f"{facts.get('reason_no_verdict') or ''}{gap_line}".strip()


_SECTION_HEADING = re.compile(r"(?m)^ {0,3}#{1,6}[ \t]*(.*?)[ \t]*:?$")
_FIRST_SECTION = "What this means"
_LINE_MARKER = re.compile(r"^(?:[-*+•>]|\d{1,2}[.)])[ \t]+")
_PAIRED_MARKS = re.compile(r"(\*{1,3}|(?<!\w)_{1,3}|`+)(?=\S)(.+?)(?<=\S)(?:\1)(?!\w)")


def _plain(line: str) -> str:
    line = _LINE_MARKER.sub("", line.strip())
    return _PAIRED_MARKS.sub(r"\2", _PAIRED_MARKS.sub(r"\2", line)).strip()


def _sections(written: str) -> list[dict[str, Any]]:
    """The writer's sections (only the two `body_problems` allows) as titles and plain lines."""
    parts = _SECTION_HEADING.split(written.strip())
    pairs = [(_FIRST_SECTION, parts[0]), *zip(parts[1::2], parts[2::2], strict=True)]
    found: dict[str, dict[str, Any]] = {}
    for title, text in pairs:
        # cleaned again: removing paired marks can join the two halves of a URL
        lines = [plain for line in text.splitlines() if (plain := model_text(_plain(line)))]
        if lines:
            section = found.setdefault(title.lower(), {"title": title, "lines": []})
            section["lines"] += lines
    return list(found.values())


def _below_typical(facts: dict[str, Any]) -> bool:
    """Cheaper areas are not offered to someone already paying less than typical (AC-110)."""
    verdict = facts.get("verdict")
    return verdict is not None and verdict["direction"] == "below"


def range_bar(cmp: dict[str, Any], asking: int) -> dict[str, Any] | None:
    """Where the asking rent sits, for a client to draw (AC-116). No bar without a verdict.

    Records only: the draft prints no range for median data, so a bar there would show figures
    the approver never saw (AC-94).
    """
    span = cmp.get("fair_range")
    median = cmp.get("median_weekly_aud")
    if not cmp.get("band") or not span or not median:
        return None
    low, high = span["low"], span["high"]
    start, end = min(low, median, asking), max(high, median, asking)

    def at(value: int) -> float:
        # 8 to 92, so that no mark sits on the edge of the drawing
        return 50.0 if end == start else round(8 + 84 * (value - start) / (end - start), 1)

    where = "above" if asking > high else "below" if asking < low else "inside"
    return {
        "label": "Typical range",
        "text": f"Asking {money(asking)} is {where} the typical range of {money(low)} to "
        f"{money(high)}; the median is {money(median)}.",
        "low": money(low),
        "high": money(high),
        "median": money(median),
        "asking": money(asking),
        "low_at": at(low),
        "high_at": at(high),
        "median_at": at(median),
        "asking_at": at(asking),
    }


# ---- what a progress event may say (ADR-0017 amendment 4, AC-121) ------------------------------

_WAITING = ("running", "awaiting_approval")


def progress_facts(state: dict[str, Any], status: str) -> dict[str, Any]:
    """The run so far, for a client to show while it waits. Every value is built here from
    numbers, fixed words and checked shapes: nothing the renter, the model or a data note wrote
    can pass. Nothing is said about a run that is over."""
    facts: dict[str, Any] = dict.fromkeys(
        ("subject", "asking", "records", "widening", "range", "checks")
    )
    facts["rewriting"] = False
    if status not in _WAITING:
        return facts
    facts["rewriting"] = bool(state.get("draft_problems"))
    req = state.get("request") or {}
    cmp = state.get("comparison") or {}
    if state.get("widening_step"):  # the search came back from check_results at least once
        # "areas" only once neighbours really were pooled; a longer period alone is "months"
        pooled = (cmp.get("matched") or {}).get("pooled")
        facts["widening"] = "areas" if pooled else "months"
    beds, kind = req.get("bedrooms"), req.get("dwelling_type")
    asking = req.get("asking_weekly_rent_aud")
    if isinstance(beds, int) and kind in get_args(Dwelling) and isinstance(asking, int):
        area = cmp.get("area") or {}
        place = {
            "postcode": area["postcode"]
            if re.fullmatch(r"\d{4}", str(area.get("postcode")))
            else None,
            "state": area["state"] if area.get("state") in get_args(State) else None,
        }
        facts["subject"] = _subject({"bedrooms": beds, "dwelling_type": kind}, place)
        facts["asking"] = money(asking)
        # individual records only: medians have no lease count and no range to draw
        if cmp.get("basis") == "record":
            facts["records"] = cmp.get("n") if isinstance(cmp.get("n"), int) else None
            if (state.get("check") or {}).get("decision") in ("ok", "thin"):
                facts["range"] = range_bar(cmp, asking)
    view = state.get("draft_view")
    if status == "awaiting_approval" and view and not state.get("redraft_error"):
        # a draft is stored only once it has passed `body_problems` and `draft_problems`
        facts["checks"] = {
            "figures": True,
            "verdict": view.get("verdict") is not None,
            "points": state.get("revisable") is True,
        }
    return facts


def build_view(
    facts: dict[str, Any],
    written: str,
    caveat_lines: list[str],
    sources: list[str],
    *,
    home: str | None = None,
    bar: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The draft as data for a client (SPEC 14), from the same facts as the headline."""
    verdict = facts.get("verdict")
    records, percentile = facts.get("recent_leases"), facts.get("percentile")
    return {
        "subject": facts["subject"],
        "asking": facts["asking"],
        "basis": facts.get("basis"),
        "basis_label": facts["basis_label"],
        "records": None if records is None else str(records),
        "median": facts.get("median"),
        "gap": facts.get("asking_vs_median"),
        "verdict": (
            None
            if not verdict
            else "unusually_low"
            if verdict.get("unusual")
            else verdict["direction"]
        ),
        "verdict_text": verdict_sentence(facts),
        "percentile": None if percentile is None else ordinal(int(percentile)),
        "fair_range": facts.get("fair_range"),
        "nearby_cheaper": [] if _below_typical(facts) else facts.get("nearby_cheaper") or [],
        "nearby_compared": facts.get("nearby_compared", True),
        "nearby_baseline": home,
        "nearby_shown": not _below_typical(facts),
        "sections": _sections(written),
        "caveats": caveat_lines,
        "sources": sources,
        "range": bar,
    }


def headline_block(facts: dict[str, Any], *, home: str | None = None) -> str:
    """Subject, Verdict, Where this rent sits, Fair range and Nearby cheaper areas, from facts."""
    sits = [f"- Median: {facts['median']}"] if facts.get("median") else []
    sits.append(f"- Basis: {facts['basis_label']}")
    if facts.get("recent_leases") is not None:
        sits.append(f"- Recent leases: {facts['recent_leases']}")
    sits.append(
        f"- Percentile: {ordinal(int(facts['percentile']))}"
        if facts.get("percentile") is not None
        else "- A percentile is not available for this data."
    )
    cheaper = facts.get("nearby_cheaper") or []
    baseline = f"{home}'s median" if home else "this area's median"
    nearby = (
        "\n".join(
            f"- Area {row['area']}: median {row['median']}, {row['cheaper_by']} below {baseline}"
            for row in cheaper
        )
        if cheaper
        else "None found."
        if facts.get("nearby_compared", True)
        else "We couldn't compare nearby areas fairly this time."
    )
    sections = [
        f"## Subject\n{facts['subject']}, asking {facts['asking']}.",
        f"## Verdict\n{verdict_sentence(facts)}",
        "## Where this rent sits\n" + "\n".join(sits),
        f"## Typical range\n{facts.get('fair_range') or 'The typical range is not available.'}",
    ]
    if not _below_typical(facts):
        sections.append(f"## Nearby cheaper areas\n{nearby}")
    return "\n\n".join(sections)


# "What this means" is written by code (ADR-0023). No figure appears here: the draft states each
# one once already, and a model asked to explain them got them wrong.
_EXPLANATIONS = {
    "above": "This rent is higher than what similar homes {where} have been going for. You have "
    "grounds to ask for less.",
    "within": "This rent is in line with what similar homes {where} have been going for.",
    "below": "This rent is lower than what similar homes {where} have {mostly}been going for.",
    "unusual": "This rent is far lower than what similar homes {where} have been going for. Find "
    "out why before going any further.",
    None: "There is not enough data to judge this rent.",
}


def explanation(facts: dict[str, Any], *, pooled: bool = False) -> str:
    """Pooled figures are never called the home area's own (SPEC 5.5); a median has no "mostly"."""
    verdict = facts.get("verdict")
    key = None if not verdict else "unusual" if verdict.get("unusual") else verdict["direction"]
    text = _EXPLANATIONS[key].format(
        where="in this group of areas" if pooled else "here",
        mostly="" if facts.get("basis") == "median" else "mostly ",
    )
    return f"## {_FIRST_SECTION}\n{text}"


def assemble_draft(facts: dict[str, Any], body: str, *, home: str | None = None) -> str:
    """The code-built headline followed by the writer's explanation and negotiation points."""
    written = body.strip()
    if written and not _SECTION_HEADING.match(written):  # never let it run on under the headline
        written = f"## {_FIRST_SECTION}\n{written}"
    return headline_block(facts, home=home) + "\n\n" + written


# ---- draft check ----------------------------------------------------------------------------

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_LIST_MARKER = re.compile(r"(?m)^[ \t]*(?:#{1,6}[ \t]*)?(?:\d{1,2}[.)][ \t]+)")
_NUMBER_WORDS = re.compile(
    r"(?i)\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|"
    r"ninety|hundred|thousand|half|third|thirds|quarter|quarters|double|triple|twice|"
    r"per ?cent)\b|[\u00bc-\u00be\u2150-\u215e\u2460-\u2473]"
)
# "six months", "three-bedroom": a length or a size, not a figure from the data (ADR-0023)
_UNIT_COUNT = re.compile(
    r"(?i)\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
    r"(?=[ \t-]+(?:bedroom|week|month|year)s?\b)"
)
_ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
_URL = re.compile(r"(?i)(?:https?://|www\.)\S+")
_TAG = re.compile(r"</?[A-Za-z][^>]*>|<!--.*?-->|<![A-Za-z][^>]*>", re.S)
_NEGATION = r"n't|\bnot\b|\bno\b|unavailable|\bcannot\b|\bn/a\b|\bwithout\b|\bnone\b"
_REF_DEF = re.compile(r"(?m)^[ \t]*\[[^\]\n]+\]:.*$")
_REF_LINK = re.compile(r"!?\[([^\]\n]*)\]\[[^\]\n]*\]")
_SCHEME = re.compile(r"(?i)\b(?:javascript|data|vbscript|ftp|mailto|file):\S*")
_CONTROL_CHARS = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]"
)
_IMAGE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)")
_LINK = re.compile(r"\[([^\]\n]*)\]\([^)\n]*\)")


def _numbers(text: str) -> set[str]:
    found: set[str] = set()
    for token in _NUMBER.findall(text):
        cleaned = token.replace(",", "").rstrip(".")
        found.add(cleaned)
        if "." in cleaned:
            found.add(cleaned.rstrip("0").rstrip("."))
    return found


def _canonical(text: str) -> set[str]:
    """Numbers as the writer may spell them ("520.00" is 520, "12.50" is 12.5)."""
    out: set[str] = set()
    for token in _NUMBER.findall(text):
        cleaned = token.replace(",", "").rstrip(".")
        if "." in cleaned:
            cleaned = cleaned.rstrip("0").rstrip(".")
        out.add(cleaned)
    return out


_ALLOWED_HEADING = "negotiation points"
_FIGURE = re.compile(r"[0-9$%]")


# Claims about other places cannot be checked against the facts, so the words that make them are
# refused (ADR-0023 amendment 1). With cheaper areas listed, one fixed phrase may point at them.
_LISTED_AREAS = re.compile(r"(?i)\bthe\s+cheaper\s+areas\s+listed\s+above\b")
_OTHER_PLACES = re.compile(
    r"(?i)\b(?:cheaper|cheapest|lower[\s-]+priced|near[\s-]?by|neighbou?r(?:s|ing|hoods?)?|"
    r"surrounding|adjacent|elsewhere|suburbs?|postcodes|"
    r"(?:other|another|different)\s+(?:[a-z]+\s+)?(?:areas?|postcode|locations?))\b"
)


def _place_problems(points: str, cheaper: Sequence[str]) -> list[str]:
    if cheaper:
        points = _LISTED_AREAS.sub("", points)
    named = any(re.search(rf"(?i)(?<!\w){re.escape(n)}(?!\w)", points) for n in cheaper if n)
    if not named and not _OTHER_PLACES.search(points):
        return []
    if cheaper:
        return [
            "it mentions other places; refer to them only with the words 'the cheaper areas "
            "listed above' and name no area"
        ]
    return ["it mentions cheaper, nearby or other areas, but the facts list none"]


# the facts hold no time series, so no claim about movement can be checked (AC-122)
_TREND = re.compile(
    r"(?i)\b(?:trend\w*|rising|risen|falling|fallen|increasing(?:ly)?|decreasing(?:ly)?|declining|"
    r"climbing|soaring|softening|cooling|momentum|over\s+time|on\s+the\s+(?:rise|decline)|going\s+(?:up|down)|"
    r"(?:rents?|prices?|market)\s+(?:[a-z]+ly\s+)?(?:(?:is|are|has|have|was|were)\s+(?:[a-z]+ly\s+)?"
    r"(?:been\s+)?(?:[a-z]+ly\s+)?"
    r"(?:increas|decreas|dropp|ris|fall|gone|mov|shift|chang|soften|cool|climb|declin|heat)\w*|"
    r"(?:rose|fell|dropped|climbed|jumped|increased|decreased)\b))"
)
# the advice is for the renter, who must not read the writer answering the reviewer (AC-123)
_ABOUT_REQUEST = re.compile(
    r"(?i)\b(?:assum\w+|presum\w+|as\s+(?:you\s+)?(?:requested|asked|instructed)|"
    r"per\s+(?:your|the)\s+(?:request|instructions?)|(?:requested|asked[\s-]for)\s+changes?|"
    r"change\s+request|(?:your|these|those|the)\s+instructions?)\b"
)
# the facts know nothing about the renter (AC-124)
_ABOUT_RENTER = re.compile(
    r"(?i)\b(?:"
    # references, not "referencing the cheaper areas" or "a reference point"
    r"references(?!\s+(?:to\s+)?the\s+cheaper\b)|referees?|"
    r"(?<!as )(?:a|your|rental|personal|landlord|strong|good|character|written)"
    r"\s+reference(?!\s+point)|"
    # money, work and history
    r"payment\s+(?:history|record)|missed\s+a\s+payment|on[\s-]time|"
    r"rent\s+(?:in\s+advance|upfront|early)|"
    r"pay(?:ing)?\s+(?:[a-z]+\s+){0,2}?(?:in\s+advance|upfront|early|promptly)|"
    r"(?<!rental )income|salary|wages|employment|"
    r"(?:your|a|steady|secure|stable)\s+job|full[\s-]time|"
    r"credit\s+(?:score|history|report|check)|track\s+record|history\s+as\s+a|"
    r"(?:rental|renting|tenancy|tenant)\s+(?:history|record)|reliability|you\s+are\s+reliable|"
    r"(?:reliable|stable|good|great|ideal|excellent|responsible|quiet)\s+(?:tenants?|renters?)|"
    # the lease's length
    r"long(?:er)?[\s-]term|"
    r"(?:longer|shorter|fixed[\s-]term|multi[\s-]year|(?:six|twelve|eighteen)[\s-]month)"
    r"[\s-]+(?:lease|tenancy|term|agreement)|sign(?:ing)?\s+(?:up\s+)?for\s+longer|stay(?:ing)?\s+longer|"
    r"length\s+of\s+(?:the|your|a)\s+(?:lease|tenancy)|(?:lease|tenancy)\s+(?:length|term|duration|period)|"
    # moving in, not "room to move in the price" or a report "before you move in"
    r"(?<!before )(?<!before you )mov(?:e|ing)[\s-]?in(?:to)?(?!\s+(?:the\s+price|price|line)\b)|"
    r"when\s+you\s+can\s+move|start\s+date|commencement"
    r")\b"
)
ECHO_WORDS = 4


def _words(text: str) -> list[str]:
    """Words, punctuation and apostrophe style aside."""
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower().replace("\u2019", "'"))


def _echoes(point: str, asked: str) -> bool:
    """Whether ECHO_WORDS consecutive words of the point are in the request, spaces aside: a
    line break removed from the request joins two of its words."""
    words = _words(point)
    return any(
        "".join(words[i : i + ECHO_WORDS]) in asked for i in range(len(words) - ECHO_WORDS + 1)
    )


_NEXT_POINT = "\x1e"
_POINT_START = re.compile(r"(?m)^[ \t]*(?:[-*+•>]|\d{1,2}[.)])[ \t]+|\n[ \t]*\n")


def _claim_problems(points: str, notes: str) -> list[str]:
    problems = []
    if trend := _TREND.search(points):
        problems.append(
            f"it claims a trend ('{' '.join(trend.group(0).split())[:40]}'); the data has no "
            "time series, so say only how this rent compares now"
        )
    asked = "".join(_words(_visible(unicodedata.normalize("NFKC", notes))))
    # point by point (body_problems marks where each starts), so a wrapped line stays whole and the
    # end of one point and the start of the next are not one run
    if any(_echoes(_LISTED_AREAS.sub("", one), asked) for one in points.split(_NEXT_POINT)):
        problems.append(
            "it repeats the wording of the requested change; follow the request without "
            "quoting or mentioning it"
        )
    if _ABOUT_REQUEST.search(points):
        problems.append("it speaks of assumptions or of the request itself; write only the advice")
    if renter := _ABOUT_RENTER.search(points):
        problems.append(
            f"it says something about the renter ('{' '.join(renter.group(0).split())[:40]}') that "
            "the facts do not know; write only about the price and how it compares"
        )
    return problems


# a line of only = or - turns the line above it into a heading
_UNDERLINE = re.compile(r"(?m)^[ \t]*(?:=+|-+)[ \t]*$")


def body_problems(
    body: str, cheaper: Sequence[str] = (), *, required: bool = False, notes: str | None = None
) -> list[str]:
    """The writer may add only `Negotiation points`, may restate no figure, and may point at other
    places only through the listed cheaper areas, named in `cheaper` (ADR-0023). `required` when
    the model was asked for points; `notes` is the reviewer's change request, never to be echoed."""
    written = _visible(unicodedata.normalize("NFKC", body)).strip()
    missing = "it has no negotiation points; write them under the 'Negotiation points' heading"
    if not written:
        return [missing] if required else []
    problems = []
    headings = [m.group(1).strip() for m in _SECTION_HEADING.finditer(written)]
    for title in headings:
        if title.lower() != _ALLOWED_HEADING:
            problems.append(
                f"it adds a section '{title[:40]}'; write only 'Negotiation points' (the system "
                "writes every other section)"
            )
    if _UNDERLINE.search(written):
        problems.append("it underlines a line, which makes a heading; write only the points")
    if not _SECTION_HEADING.match(written):
        problems.append("write only the 'Negotiation points' heading and its points")
    # emphasis marks go: "near**by**" reads as "nearby"
    points = _EMPHASIS.sub("", _LIST_MARKER.sub("", _SECTION_HEADING.sub("", written)))
    if required and not any(c.isalpha() for c in points):
        problems.append(missing)
    # a mark that does not compose splits a word the checks below look for
    if any(unicodedata.category(c).startswith("M") for c in points):
        problems.append("it uses combining marks; write the points in plain letters")
    if _FIGURE.search(points) or _NUMBER_WORDS.search(_UNIT_COUNT.sub("", points)):
        problems.append(
            "it restates a figure; write no numbers, amounts or percentiles in the points"
        )
    marked = _POINT_START.sub(_NEXT_POINT, _SECTION_HEADING.sub("", written))
    problems += _claim_problems(_EMPHASIS.sub("", marked), notes or "")
    return problems + _place_problems(points, cheaper)


def draft_problems(draft: str, facts: dict[str, Any]) -> list[str]:
    """What is wrong with a draft, per SPEC 8: numbers not in the facts, an implied percentile or
    range, a negotiation section when it is not allowed, a missing verdict."""
    problems: list[str] = []
    allowed = _numbers(json.dumps(facts))
    if len(draft) > MAX_DRAFT_CHARS:
        return ["the draft is too long"]
    draft = _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", html.unescape(draft)))
    draft = "".join(
        ch for ch in draft if ch in "\n\t" or unicodedata.category(ch) not in _INVISIBLE
    )
    known = set(json.dumps(facts, ensure_ascii=False))
    odd = sorted({c for c in draft if ord(c) > 127 and c.isalpha() and c not in known})
    if odd:
        problems.append(f"it uses non-ASCII letters that are not in the facts: {odd[:4]}")
    body = _LIST_MARKER.sub("", draft)
    prose = "\n".join(line for line in draft.splitlines() if not line.lstrip().startswith("#"))
    stray = sorted(n for n in _canonical(body) if n not in allowed)
    if stray:
        problems.append(
            f"numbers that are not in the facts: {', '.join(stray[:8])}"
            f"{_in_sentence(body, stray[0])}"
        )
    counted = _NUMBER_WORDS.finditer(_UNIT_COUNT.sub("", prose))
    words = sorted({m.group(0).lower() for m in counted})
    if words and not set(words) <= set(re.findall(r"(?i)[a-z]+", json.dumps(facts).lower())):
        problems.append(f"figures written as words, which the facts do not contain: {words[:6]}")
    if facts.get("percentile") is None:
        for sentence in re.split(r"(?<=[.!?\n])", prose):
            if re.search(r"percentile", sentence, re.I) and not re.search(
                _NEGATION,
                sentence,
                re.I,
            ):
                problems.append("it implies a percentile that the data does not support")
                break
    if facts.get("fair_range") is None and re.search(r"fair range|typical range", prose, re.I):
        for sentence in re.split(r"(?<=[.!?\n])", prose):
            if re.search(r"fair range|typical range", sentence, re.I) and not re.search(
                _NEGATION, sentence, re.I
            ):
                problems.append("it implies a fair range that the data does not support")
                break
    if not facts.get("negotiation_allowed") and re.search(r"(?im)^\W*(?:#+\s*)?negotiation", draft):
        problems.append("it has negotiation points but the verdict is not 'above'")
    problems.extend(
        _verdict_problems(
            draft,
            facts.get("verdict"),
            facts.get("asking_vs_median"),
            facts.get("reason_no_verdict"),
        )
    )
    return problems


_HEADING = re.compile(r"(?im)^ {0,3}#{1,6}[ \t]*verdict\b.*$")
# a figure shaped like the asking-vs-median gap: "$80 (14.8%) above the median"
_GAP_LIKE = re.compile(
    r"(?i)(?:\$[\d,]+(?:\.\d+)?\s*(?:\(\s*[\d.]+\s*%\s*\)\s*)?|\(?[\d.]+\s*%\s*\)?\s*)"
    r"(?:above|below|equal to)\s+(?:the\s+)?median"
)
_GAP_PARTIAL = re.compile(
    r"(?i)(?:\$[\d,]+(?:\.\d+)?|[\d.]+\s*%)\s*(?:above|below|equal to)\s+(?:the\s+)?median"
)
_SYNONYMS = re.compile(
    r"(?i)\b(?:overpriced|underpriced|overcharged|undercharged|bargain|expensive|rip-?off|"
    r"a steal|pricier|good deal|unfair|steep)\b"
)
_INVISIBLE = ("Cf", "Mn", "Cc", "Co", "Cn", "Zl", "Zp")
_EMPHASIS = re.compile(r"[*_`~]+")
MAX_DRAFT_CHARS = 20_000
# A direction word counts as a claim only when it is about the rent's position: followed within a
# few words by what it is measured against. "see below" or "within the postcode" are just words.
_CLAIM = re.compile(
    r"\b(above|below|within)\b(?: +[a-z]+){0,4}? +"
    r"(?:median|range|half|records|typical|usual|market|average|normal|norm)\b"
)


def _in_sentence(text: str, needle: str) -> str:
    """The sentence that holds `needle`, quoted for the redraft prompt ('' when not found)."""
    pattern = re.compile(r"(?<![\d$.,])" + re.escape(needle) + r"(?![\d])")
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if pattern.search(sentence):
            quoted = " ".join(sanitise(sentence).replace('"', "'").split())
            return f' in the sentence "{quoted[:160]}"'
    return ""


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", _EMPHASIS.sub("", text)).strip().lower()


def _claims(text: str) -> set[str]:
    return {m.group(1) for m in _CLAIM.finditer(text)}


def _section(draft: str) -> str | None:
    match = re.search(
        r"(?ims)^ {0,3}#{1,6}[ \t]*verdict\b[^\n]*\n(.*?)(?=^ {0,3}#{1,6}\s|\Z)", draft
    )
    return match.group(1) if match else None


def _verdict_problems(
    draft: str, verdict: dict[str, Any] | None, gap: str | None, reason: str | None = None
) -> list[str]:
    """The Verdict section must match the code-computed verdict (DECISION K6): one Verdict
    section whose heading says only that, the sentence copied word for word, and no other
    direction word anywhere in the draft. With no verdict it must claim none."""
    # Code now writes the Verdict section (K23), so the section checks below only fire if the
    # renderer or the model tampered with it: keep them as defence in depth.
    headings = _HEADING.findall(draft)
    if not headings:
        return ["it has no Verdict section"]
    if len(headings) > 1:
        return ["it has more than one Verdict section"]
    if not re.fullmatch(r"\s*#{1,6}\s*verdict\s*:?\s*", headings[0], re.I):
        return ["the Verdict heading carries extra text"]
    text = _section(draft) or ""
    allowed = [gap or ""]
    if verdict is not None:
        allowed += [str(verdict["sentence"]), str(verdict["figure"])]
    # The median gap may legitimately say "above" or "below" the median; strip allowed strings.
    stripped = _squash(draft)
    for item in sorted((a for a in allowed if a), key=len, reverse=True):
        stripped = stripped.replace(_squash(item), " ")
    said_anywhere = _claims(stripped)
    problems: list[str] = []
    if _SYNONYMS.search(stripped):
        problems.append("it passes a price judgement that the verdict does not make")
    known_gaps = {_squash(g) for g in (gap, str(verdict["figure"]) if verdict else None) if g}
    gap_dollars = {c for g in known_gaps for c in _canonical(g.split("(")[0])}
    gap_percents = {c for g in known_gaps for c in _canonical(g.partition("(")[2].split("%")[0])}
    for found in _GAP_LIKE.finditer(draft):
        shape = found.group(0)
        whole = _squash(shape) in known_gaps
        partial = _GAP_PARTIAL.fullmatch(shape) is not None and (
            _canonical(shape) <= (gap_dollars if "$" in shape else gap_percents)
        )
        if not (whole or partial):
            problems.append(
                "the asking-vs-median figure differs from the computed one: "
                f"'{found.group(0)}'{_in_sentence(draft, found.group(0))}"
            )
            break
    if verdict is None:
        if said_anywhere:
            problems.append(
                f"it states a verdict ({sorted(said_anywhere)[0]}) but none is possible"
            )
        if reason and _squash(reason) not in _squash(text):
            problems.append("the Verdict section does not give the reason word for word")
        return problems
    figure = str(verdict["figure"])
    section = _squash(text)
    if _squash(figure) not in section:
        problems.append(f"the verdict figure differs from the computed one: '{figure}'")
        return problems
    in_section = section.replace(_squash(figure), " ")
    said = _claims(in_section)
    if said != {verdict["direction"]} or said_anywhere - {verdict["direction"]}:
        problems.append(
            f"the verdict direction differs from the computed one: '{verdict['direction']}'"
        )
    elif _squash(str(verdict["sentence"])) not in section:
        problems.append("the verdict sentence was not copied word for word")
    elif section != _squash(str(verdict["sentence"])):
        problems.append("the Verdict section must be the verdict sentence only, nothing added")
    times = _squash(draft).count(_squash(str(verdict["sentence"])))
    if times > 1:
        problems.append(
            f"the verdict sentence appears {times} times; it must appear exactly once, in the "
            "Verdict section, which the system writes (do not write your own verdict sentence)"
            f"{_in_sentence(draft, str(verdict['sentence'])[:40])}"
        )
    return problems


# ---- clean-up -------------------------------------------------------------------------------


def _keeping_bullet(mark: str) -> Callable[[re.Match[str]], str]:
    return lambda found: (found[1] or "") + mark


_MARKUP_CHARS = str.maketrans("", "", "<>[]@")  # @: viewers link bare addresses
URL_LIKE = _URL


# invisible, but not in category Cf: joiners, fillers, variation selectors and tags
_IGNORABLE = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u3164\ufe00-\ufe0f\uffa0\U000e0000-\U000e0fff]"
)


_PLAIN_HYPHENS = str.maketrans({"\u2010": "-", "\u2011": "-"})


def _visible(text: str) -> str:
    """The text without characters that do not show, which can split a word the checks look for,
    and with plain hyphens."""
    shown = _IGNORABLE.sub("", text).translate(_PLAIN_HYPHENS)
    return "".join(c for c in shown if unicodedata.category(c) != "Cf")


def model_text(text: str) -> str:
    """Text from a model or a person, made safe to put in a report (ADR-0020).

    Allowlist by removal: report prose needs none of `< > [ ] @` and no invisible or format
    character, and without them there is no link, image, HTML tag or email address to recognise,
    however it is nested. Entities are decoded first, so none can spell one of them later. The
    other clean-up runs after.
    """
    while True:  # a removal can join the halves of an entity, so go round until nothing changes
        cleaned = sanitise(_visible(html.unescape(text)).translate(_MARKUP_CHARS))
        if cleaned == text:
            return cleaned
        text = cleaned


def sanitise_report(text: str) -> str:
    """`sanitise`, keeping the data credits: their web addresses are part of the licence text."""
    text = re.sub("[\ue000\ue001]", "", text)
    held = [f"\ue000{index}\ue001" for index in range(len(_TRUSTED))]
    for mark, trusted in zip(held, _TRUSTED, strict=True):
        # whole list lines only, so the same words inside other text are still cleaned
        line = rf"(?m)^(- )?{re.escape(trusted)}$"
        text = re.sub(line, _keeping_bullet(mark), text)
    text = sanitise(text)
    for mark, trusted in zip(held, _TRUSTED, strict=True):
        text = text.replace(mark, trusted)
    return text


def without_credits(report: str) -> str:
    """The report without its code-written credit lines, the only links it may carry (SPEC 7)."""
    for trusted in _TRUSTED:
        report = re.sub(rf"(?m)^(- )?{re.escape(trusted)}$", "", report)
    return report


def sanitise(text: str) -> str:
    """Strip images, links, URLs and HTML (SPEC 7). Link text is kept."""
    text = _CONTROL_CHARS.sub("", text)
    text = _TAG.sub("", text)
    text = _REF_DEF.sub("", text)
    text = _IMAGE.sub("", text)
    text = _REF_LINK.sub(r"\1", text)
    text = _LINK.sub(r"\1", text)
    text = _SCHEME.sub("", text)
    text = _URL.sub("", text)
    text = _TAG.sub("", text)
    return re.sub(r"[ \t]+\n", "\n", text).strip()

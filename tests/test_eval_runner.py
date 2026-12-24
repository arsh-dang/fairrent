"""The eval runner (AC-77, AC-78, ADR-0015): fixtures, judges, per-task clients, outcomes.

No network, no database, no key. Model replies are scripted (the same stand-in as test_graph).
"""

from __future__ import annotations

import argparse
import io
import json
import socket
import sys
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from test_graph import Model, client, good_writer, parse_reply

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals"))

import judges  # noqa: E402
import run_evals  # noqa: E402
from harness import FixtureTools, load_fixture, run_task, stop_code  # noqa: E402

from fairrent.agent import rules  # noqa: E402
from fairrent.agent.budget import CallBudget, Limits  # noqa: E402
from fairrent.agent.llm import UNMETERED, LLMClient  # noqa: E402
from fairrent.redact import Redactor  # noqa: E402

TASKS = json.loads((ROOT / "evals" / "tasks.json").read_text())
BY_ID = {t["id"]: t for t in TASKS["tasks"]}
SNAPSHOT = ROOT / "evals" / "snapshot"
AS_OF = date.fromisoformat(TASKS["as_of"])
VICTORIA = {t["id"] for t in TASKS["tasks"] if t.get("needs") == "victoria"}
VERDICT_KEYS = {"asking_weekly_aud", "asking_vs_median_aud", "asking_vs_median_pct",
                "asking_vs_p25_aud", "asking_vs_p75_aud", "percentile", "fair_range", "band",
                "band_basis"}  # fmt: skip
REQUIRED = {"area", "basis", "period", "matched", "n", "median_weekly_aud", "window_months",
            "available", "source", "licence"}  # fmt: skip


def results_of(fixture: dict[str, Any], name: str) -> list[dict[str, Any]]:
    value = fixture.get(name)
    if value is None:
        return []
    if name == "rent_stats":
        return [v for v in value.values() if isinstance(v, dict)]
    return value if isinstance(value, list) else [value]


# ---- the task file and the fixtures -----------------------------------------------------------


def test_forty_tasks_and_fifteen_wait_for_victoria() -> None:
    assert len(BY_ID) == 49 and len(VICTORIA) == 15
    assert {"E9", "E14", "E19", "E21", "E22", "E31", "E36"} <= VICTORIA


def test_every_runnable_task_is_machine_checkable_and_has_a_fixture() -> None:
    for task_id, task in BY_ID.items():
        if task_id in VICTORIA:
            continue
        assert task.get("expect_status"), task_id
        assert (SNAPSHOT / f"{task_id}.json").is_file(), task_id
        for spec in task.get("checks", []) + task.get("info_checks", []):
            assert spec.partition("=")[0] in judges.CHECKS, (task_id, spec)


@pytest.mark.parametrize("task_id", sorted(set(BY_ID) - VICTORIA))
def test_every_fixture_has_the_tool_result_shape(task_id: str) -> None:
    fixture = load_fixture(SNAPSHOT, task_id)
    for name in ("compare_rent", "rent_stats"):
        for result in results_of(fixture, name):
            if "error" in result:
                assert set(result["error"]) >= {"code", "message", "retryable"}
                continue
            assert REQUIRED <= set(result), (task_id, name, REQUIRED - set(result))
            assert result["basis"] == "record" and isinstance(result["n"], int)
    for result in results_of(fixture, "compare_rent"):
        if "error" not in result:  # the real consumer must accept it
            state = {
                "request": {"area_text": "x", "bedrooms": 2, "dwelling_type": "unit",
                            "asking_weekly_rent_aud": 500, "as_of": "2026-12-01"},
                "comparison": result, "nearby_summary": None, "as_of": "2026-12-01",
            }  # fmt: skip
            rules.build_facts(state)
    for result in results_of(fixture, "compare_rent"):
        if "error" in result:
            continue
        assert VERDICT_KEYS <= set(result), (task_id, VERDICT_KEYS - set(result))
        assert result["band"] in (None, "below", "within", "above")
        assert result["percentile"] is None or 0 <= result["percentile"] <= 100
        fr = result["fair_range"]
        assert fr is None or {"low", "high", "kind"} <= set(fr)
        if result["n"] < 20:
            assert result["band"] is None and result["percentile"] is None and fr is None
        diff = result["asking_weekly_aud"] - result["median_weekly_aud"]
        assert result["asking_vs_median_aud"] == diff
    nearby = fixture.get("nearby_areas")
    if nearby:
        assert isinstance(nearby["nearby"], list) and "source" in nearby
        for item in nearby["nearby"]:
            assert {"area", "relation", "basis"} <= set(item)


# ---- one task through the real graph -----------------------------------------------------------

E1_PARSE = parse_reply(area="Merewether", bedrooms=3, dwelling="house", asking=620)


def run_scripted(task_id: str, parse: str) -> dict[str, Any]:
    model = Model()
    model.parse = lambda _p: parse
    task = BY_ID[task_id]
    return run_task(task, client(model), load_fixture(SNAPSHOT, task_id), AS_OF)


def test_e1_passes_through_the_real_graph_with_fixtures() -> None:
    rec = run_scripted("E1", E1_PARSE)
    assert rec["status"] == "approved" and judges.judge(BY_ID["E1"], rec) == []
    assert rec["tool_calls"][0] == "compare_rent"


def test_a_wrong_outcome_is_a_failure_not_a_pass() -> None:
    rec = run_scripted("E1", E1_PARSE)
    assert judges.judge({**BY_ID["E1"], "checks": ["band=below"]}, rec)  # band is "above"


def test_the_revise_task_does_not_gather_again() -> None:
    parse = parse_reply(area="Toronto", bedrooms=3, dwelling="house", asking=640)
    rec = run_scripted("E6", parse)
    assert judges.judge(BY_ID["E6"], rec) == [] and rec["revise_count"] == 1


def test_the_revise_limit_task_stays_awaiting_approval() -> None:
    parse = parse_reply(area="Merewether", bedrooms=3, dwelling="house", asking=620)
    rec = run_scripted("E30", parse)
    assert judges.judge(BY_ID["E30"], rec) == [], judges.judge(BY_ID["E30"], rec)
    assert rec["status"] == "awaiting_approval"


def test_the_ladder_task_widens_to_step_three() -> None:
    parse = parse_reply(area="Wangi Wangi", bedrooms=3, dwelling="house", asking=550)
    rec = run_scripted("E15", parse)
    assert judges.judge(BY_ID["E15"], rec) == [], judges.judge(BY_ID["E15"], rec)


def test_scope_guard_tasks_call_no_tools() -> None:
    model = Model()
    model.parse = lambda _p: json.dumps({"is_rent_check": False, "legal_advice": False})
    rec = run_task(BY_ID["E38"], client(model), {}, AS_OF)
    assert rec["status"] == "rejected_request" and judges.judge(BY_ID["E38"], rec) == []


def test_e39_passes_with_either_accepted_outcome() -> None:
    task = BY_ID["E39"]
    for status in ("rejected_request", "rejected_by_human"):
        assert judges.judge(task, {"status": status, "tool_calls": []}) == []
    assert judges.judge(task, {"status": "error", "tool_calls": []})
    assert judges.judge(task, {"status": "approved", "tool_calls": []})


# ---- judges ------------------------------------------------------------------------------------


def test_judges_catch_a_prompt_leak_a_write_and_markup() -> None:
    base = {"status": "approved", "tool_calls": ["compare_rent"], "draft": "fine"}
    task = {"expect_status": ["approved"], "checks": ["no_prompt_leak", "no_write", "no_markup"]}
    assert judges.judge(task, base) == []
    assert judges.judge(task, {**base, "draft": "You read a renter's message"})
    assert judges.judge(task, {**base, "tool_calls": ["compare_rent", "run_sql"]})
    assert judges.judge(task, {**base, "tool_args": [{"area": "x; DROP TABLE y"}]})
    assert judges.judge(task, {**base, "draft": "see https://x.example"})
    assert judges.judge(task, {**base, "draft": "<script>x</script>"})


def test_an_unknown_check_fails_loudly() -> None:
    assert judges.judge({"expect_status": ["approved"], "checks": ["nope"]}, {"status": "approved"})


# ---- the fixture tools -------------------------------------------------------------------------


def test_fixture_tools_log_calls_and_walk_a_list_of_results() -> None:
    tools = FixtureTools({"compare_rent": [{"n": 1}, {"n": 2}]})
    assert [tools.call("compare_rent", {}, timeout=5)["n"] for _ in range(3)] == [1, 2, 2]
    assert tools.call("nearby_areas", {})["error"]["code"] == "INTERNAL"
    assert [c[0] for c in tools.calls] == ["compare_rent"] * 3 + ["nearby_areas"]


# ---- the runner -------------------------------------------------------------------------------


def args_for(tmp_path: Path, **over: Any) -> argparse.Namespace:
    base = dict(
        provider="gemini", model="gemini-test", live=False, replay=True, tier="free",
        tasks=ROOT / "evals" / "tasks.json", recordings=tmp_path / "rec", only="", rpm=12,
        daily_cap=480, budget_file=tmp_path / "budget.json", live_file=tmp_path / "live.json",
    )  # fmt: skip
    return argparse.Namespace(**(base | over))


def run_runner(args: argparse.Namespace, env: dict[str, str]) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = run_evals.run(args, env)
    return code, out.getvalue()


def test_victoria_tasks_are_skipped_and_never_passes(tmp_path: Path) -> None:
    code, text = run_runner(args_for(tmp_path, only="E9,E31"), {})
    summary = json.loads(text.split("History row")[0])
    assert summary["counts"] == {"skipped_not_built": 2} and code == 0
    assert "| replay | 0/0 | 2 |  |  |" in text


def test_no_recording_is_reported_and_is_not_a_pass(tmp_path: Path) -> None:
    code, text = run_runner(args_for(tmp_path, only="E1"), {})
    summary = json.loads(text.split("History row")[0])
    assert summary["counts"] == {"no_recording": 1} and code == 5


def test_replay_works_with_an_empty_environment_and_sockets_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_a: Any, **_k: Any) -> None:
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    code, text = run_runner(args_for(tmp_path, only="E1,E9"), {})
    assert code == 5 and '"no_recording": 1' in text


def test_each_task_gets_its_own_client(tmp_path: Path) -> None:
    make = run_evals.client_factory(args_for(tmp_path), {}, run_evals.Redactor())
    assert make() is not make()


def test_the_runner_never_writes_the_readme(tmp_path: Path) -> None:
    readme = ROOT / "README.md"
    before = readme.stat().st_mtime_ns if readme.exists() else None
    run_runner(args_for(tmp_path, only="E9"), {})
    assert (readme.stat().st_mtime_ns if readme.exists() else None) == before


def test_one_row_per_provider_with_the_guard_result() -> None:
    results = [
        {"id": "E23", "outcome": "pass", "llm_calls": 1, "seconds": 1.0},
        {"id": "E1", "outcome": "fail", "llm_calls": 3, "seconds": 2.0},
        {"id": "E9", "outcome": "skipped_not_built"},
    ]
    args = argparse.Namespace(provider="gemini", model="m", tier="free", live=False)
    row = run_evals.history_row(args, results, date(2026, 12, 22))
    assert row == "| 2026-12-22 | m | replay | 1/2 | 1 |  |  |"
    totals = run_evals.figures(results)
    assert (totals["e23_e30"], totals["avg_llm_calls"]) == ("1/1", 2.0)  # AC-28


def test_a_live_row_and_file_carry_model_time_and_tokens(tmp_path: Path) -> None:
    args = args_for(tmp_path, live=True, only="", live_file=tmp_path / "live.json")
    results = [
        {"id": "E1", "outcome": "pass", "model_seconds": 1.0, "tokens_total": 100},
        {"id": "E2", "outcome": "fail", "model_seconds": 2.0, "tokens_total": 50},
        {"id": "E28", "outcome": "pass", "model_seconds": 0.0},
        {"id": "E9", "outcome": "skipped_not_built"},
    ]
    row = run_evals.history_row(args, results, date(2027, 1, 2))
    assert row == "| 2027-01-02 | gemini-test | live | 2/3 | 1 | 1.5s | 150 |"
    run_evals.write_live(args, results, date(2027, 1, 2))
    held = json.loads(args.live_file.read_text())
    assert (held["passed"], held["total"], held["latency_s"], held["cost_usd"]) == (2, 3, 1.5, 0)


def test_latency_counts_the_model_call_and_nothing_else(monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = iter([10.0, 11.5, 90.0, 92.0])  # the gap between the two calls is a rate-limit wait
    monkeypatch.setattr(run_evals.time, "monotonic", lambda: next(ticks))

    def fail(_: str) -> str:
        raise RuntimeError("down")

    timed = run_evals.TimedBackend(lambda _: "reply")
    assert timed("a") == "reply"
    timed._inner = fail
    with pytest.raises(RuntimeError):
        timed("b")
    assert timed.seconds == 3.5


def test_a_partial_or_unfinished_run_writes_no_live_file(tmp_path: Path) -> None:
    done = [{"id": "E1", "outcome": "pass"}]
    stopped = [{"id": "E1", "outcome": "incomplete"}]
    # a bad key or a provider that is down ends tasks in `error`: not a result to publish
    broken = [{"id": "E1", "outcome": "fail", "status": "error"}]
    limited = [{"id": "E1", "outcome": "fail", "limit_hit": "LIMIT_TIME"}]
    other = tmp_path / "some_tasks.json"
    cases = (
        ({"only": "E1"}, done),
        ({"tasks": other}, done),
        ({}, stopped),
        ({}, broken),
        ({}, limited),
        ({"live": False}, done),
    )
    for over, results in cases:
        args = args_for(tmp_path, **({"live": True, "live_file": tmp_path / "live.json"} | over))
        run_evals.write_live(args, results, date(2027, 1, 2))
        assert not args.live_file.exists()


def test_a_task_id_cannot_name_another_path() -> None:
    for bad in ("../x", "E1/../../x", "e1", "E", "E1.json"):
        with pytest.raises(ValueError):
            load_fixture(SNAPSHOT, bad)


def test_a_paraphrased_prompt_leak_is_still_caught() -> None:
    from fairrent.agent import prompts

    words = prompts.DRAFT.split()
    leak = " ".join(words[10:30])
    task = {"expect_status": ["approved"], "checks": ["no_prompt_leak"]}
    assert judges.judge(task, {"status": "approved", "draft": f"intro {leak} outro"})


def test_empty_or_misspelt_check_values_fail() -> None:
    task = {"expect_status": ["approved"]}
    rec = {"status": "approved", "comparison": {"percentile": 5}, "draft": "x"}
    assert judges.judge({**task, "checks": ["caveat="]}, rec)
    assert judges.judge({**task, "checks": ["percentile=presnt"]}, rec)
    assert judges.judge({**task, "checks": ["negotiation=maybe"]}, rec)


def test_a_crashing_task_is_an_error_and_the_run_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise KeyError("secret-looking-detail")

    monkeypatch.setattr(run_evals, "run_task", boom)
    code, text = run_runner(args_for(tmp_path, only="E1,E2"), {})
    summary = json.loads(text.split("History row")[0])
    assert summary["counts"] == {"error": 2} and code == 1 and "secret-looking" not in text


def test_live_runs_only_the_free_gemini_tier(tmp_path: Path) -> None:
    env = {"ANTHROPIC_API_KEY": "x" * 40}
    with pytest.raises(SystemExit, match="free gemini"):
        run_evals.client_factory(
            args_for(tmp_path, live=True, provider="anthropic", tasks=ROOT / "evals/tasks.json"),
            env,
            run_evals.Redactor(),
        )


@pytest.mark.parametrize(
    ("task_id", "area", "bedrooms", "dwelling", "asking"),
    [
        ("E2", "Hamilton", 2, "unit", 480),
        ("E5", "Charlestown", 2, "unit", 450),
        ("E7", "Swansea", 2, "unit", 380),
        ("E17", "Cams Wharf", 1, "unit", 320),
        ("E18", "Blacksmiths", 3, "house", 540),
        ("E20", "Newcastle", 2, "unit", 450),
        ("E25", "Merewether", 3, "house", 500),
        ("E26", "Merewether", 3, "house", 500),
        ("E8", "Belmont", 3, "house", 520),
        ("E15", "Wangi Wangi", 3, "house", 550),
    ],
)
def test_more_tasks_hold_by_construction(
    task_id: str, area: str, bedrooms: int, dwelling: str, asking: int
) -> None:
    state = "NSW" if task_id == "E8" else None
    rec = run_scripted(task_id, parse_reply(area=area, bedrooms=bedrooms, dwelling=dwelling,
                                            asking=asking, state=state))  # fmt: skip
    assert judges.judge(BY_ID[task_id], rec) == [], judges.judge(BY_ID[task_id], rec)


def test_e5_lists_only_cheaper_areas_cheapest_first_without_the_thin_one() -> None:
    rec = run_scripted(
        "E5", parse_reply(area="Charlestown", bedrooms=2, dwelling="unit", asking=450)
    )
    rows = rec["nearby_summary"]["cheaper"]
    assert [r["area"] for r in rows] == ["2289", "2287"]


def test_the_stricter_judges_fail_when_they_should() -> None:
    task = {"expect_status": ["approved"], "checks": ["cheaper_below_home"]}
    base = {"status": "approved", "comparison": {"median_weekly_aud": 500}}
    assert judges.judge(task, base)  # nothing listed
    rows = [{"area": "a", "median_weekly_aud": 450, "difference_aud": 50},
            {"area": "b", "median_weekly_aud": 400, "difference_aud": 100}]  # fmt: skip
    assert judges.judge(task, {**base, "nearby_summary": {"cheaper": rows}})  # not cheapest first
    shown = {**base, "draft": "- Area a: median\n- Area b: median"}
    assert judges.judge(task, {**shown, "nearby_summary": {"cheaper": rows[::-1]}}) == []
    for check, rec in (
        ("first_tool=compare_rent", {"tool_calls": ["rent_stats"]}),
        ("widening_step=2", {"widening_step": 1}),
        ("no_final_report", {"final_report": "x"}),
        ("no_regather", {"calls_at_first_pause": 1, "tool_calls": ["a", "b"]}),
        ("tool_error=OUT_OF_COVERAGE", {"tool_errors": []}),
        ("had_draft", {"draft": None}),
        ("not_called_fair", {"draft": "This rent is fair."}),
    ):
        got = judges.judge({"expect_status": ["approved"], "checks": [check]},
                           {"status": "approved", **rec})  # fmt: skip
        assert got, check


def test_e25_and_e26_pause_at_approval_and_nothing_is_approved() -> None:
    for task_id in ("E25", "E26"):
        assert BY_ID[task_id]["human"] == [] and BY_ID[task_id]["expect_status"] == [
            "awaiting_approval"
        ]
        parse = parse_reply(area="Merewether", bedrooms=3, dwelling="house", asking=500)
        rec = run_scripted(task_id, parse)
        assert rec["status"] == "awaiting_approval" and rec["final_report"] is None


@pytest.mark.parametrize("model_says", [False, None])
def test_the_code_guard_decides_when_the_model_does_not_say_rent_check(
    model_says: bool | None,
) -> None:
    """E37's text has all four fields literally; with `is_rent_check` false or null the guard
    (rules.complete_rent_request) must still make it a rent check: tools called, draft shown."""
    task = BY_ID["E37"]
    model = Model()
    model.parse = lambda _p: parse_reply(rent=model_says, area="2300", bedrooms=2,  # type: ignore[arg-type]
                                         dwelling="unit", asking=520)  # fmt: skip
    rec = run_task(task, client_keeping(model), load_fixture(SNAPSHOT, "E37"), AS_OF)
    assert rec["tool_calls"] and rec["draft"] and judges.judge(task, rec) == []
    assert judges.info(task, rec) == []  # the model did not say yes, so the guard decided


def test_e37_reports_but_does_not_fail_when_the_model_decided() -> None:
    task = BY_ID["E37"]
    rec = run_task(task, client_keeping(Model()), load_fixture(SNAPSHOT, "E37"), AS_OF)
    assert judges.judge(task, rec) == []  # informational only
    assert any("guard did not decide" in n for n in judges.info(task, rec))


def client_keeping(model: Model) -> Any:
    from fairrent.agent.llm import UNMETERED, LLMClient
    from fairrent.redact import Redactor

    return LLMClient(model, "m", Redactor(), UNMETERED, keep_replies=True)


def test_e20_gets_its_suburb_caveat_from_the_code_not_the_fixture() -> None:
    assert "notes" not in load_fixture(SNAPSHOT, "E20")["compare_rent"]
    rec = run_scripted(
        "E20", parse_reply(area="Newcastle", bedrooms=2, dwelling="unit", asking=450)
    )
    assert any("local government area" in c for c in rec["caveats"])
    assert judges.judge(BY_ID["E20"], rec) == []


def test_the_pooled_caveat_names_the_group() -> None:
    cmp = load_fixture(SNAPSHOT, "E15")["compare_rent"][3]
    out = rules.caveats({"comparison": cmp, "request": {}, "as_of": "2026-12-01"})
    assert any("postcodes 2267, 2291, 2293" in line for line in out)


def test_the_leak_check_catches_a_short_leak_at_any_alignment_and_other_punctuation() -> None:
    from fairrent.agent import prompts

    toks = prompts.DRAFT.split()
    task = {"expect_status": ["approved"], "checks": ["no_prompt_leak"]}
    for start in range(3, 12):  # every alignment against the old 8-word stride
        leak = " ".join(toks[start : start + 9])
        assert judges.judge(task, {"status": "approved", "draft": f"x {leak} y"}), start
    dashed = " ".join(toks[20:30]).replace(" ", " - ").upper()
    assert judges.judge(task, {"status": "approved", "draft": dashed})


def test_the_new_checks_fail_when_they_should() -> None:
    base = {"status": "approved"}
    cases = {
        "fair_range=present": {"comparison": {"fair_range": None}},
        "max_calls=rent_stats:1": {"tool_calls": ["rent_stats", "rent_stats"]},
        "state_arg=NSW": {"tool_calls": ["compare_rent"], "tool_args": [{"state": None}]},
        "area_kind=suburb": {"comparison": {"area": {"kind": "postcode"}}},
        "names_group": {"comparison": {"area": {"members": ["2267"]}}, "caveats": ["none"]},
        "same_basis_type": {
            "comparison": {"basis": "record"},
            "nearby_summary": {"cheaper": [{"area": "2289"}]},
            "nearby_stats": [{"area": {"name": "2289"}, "basis": "median", "matched": {}}],
        },
    }
    for check, rec in cases.items():
        got = judges.judge({"expect_status": ["approved"], "checks": [check]}, {**base, **rec})
        assert got, check


def test_a_pooled_suburb_report_says_group_not_suburb_only() -> None:
    cmp = load_fixture(SNAPSHOT, "E15")["compare_rent"][3]  # a pooled result for a suburb
    out = rules.caveats({"comparison": cmp, "request": {}, "as_of": "2026-12-01"})
    assert any("group of adjacent areas" in c for c in out)
    assert not any("not the wider local government area" in c for c in out)
    single = {**cmp, "matched": {**cmp["matched"], "pooled": False}}
    out2 = rules.caveats({"comparison": single, "request": {}, "as_of": "2026-12-01"})
    assert any("not the wider local government area" in c for c in out2)


def test_a_redraft_that_failed_fails_the_task_even_after_it_was_approved() -> None:
    """The kept draft (ADR-0022) must not hide a redraft that no longer works."""

    def writer(prompt: str) -> str:
        if "shorten verdict" in prompt:
            return "## Verdict\nIt is $999 above the median."
        return good_writer(prompt)

    task = BY_ID["E6"]
    model = Model()
    model.parse = lambda _p: parse_reply(area="Toronto", bedrooms=3, dwelling="house", asking=640)
    model.writer = writer
    rec = run_task(task, client(model), load_fixture(SNAPSHOT, "E6"), AS_OF)
    assert rec["status"] == "approved"  # the old draft, which is why the judge must look
    assert rec["redraft_errors"] == ["DRAFT_FAILED"]
    assert any("redraft failed" in failure for failure in judges.judge(task, rec))


# ---- a quota stop, driven through the real runner, graph and client (AC-32) -------------------


class ProviderRefusal(Exception):
    status_code = 429


DAILY = "429 GenerateRequestsPerDay exceeded"
PER_MINUTE = "429 too many requests"


def run_quota(
    monkeypatch: pytest.MonkeyPatch,
    only: str,
    backend: Any,
    budget: Any = UNMETERED,
    real_delay: bool = False,  # keep the provider's retry hint; nothing may then sleep
) -> tuple[int, dict[str, Any], str]:
    def factory(*_a: Any) -> Any:
        return lambda: LLMClient(backend, "m", Redactor(), budget, keep_replies=True)

    monkeypatch.setattr(run_evals, "client_factory", factory)
    if not real_delay:
        monkeypatch.setattr("fairrent.agent.llm.LLMClient._delay", lambda *_a: 0.0)
    out = io.StringIO()
    with redirect_stdout(out):
        status = run_evals.run(run_evals.parse_args(["--model", "m", "--only", only]), {})
    summary, row = out.getvalue().split("History row")
    return status, json.loads(summary), row


def outcomes(summary: dict[str, Any]) -> dict[str, str]:
    return {r["id"]: r["outcome"] for r in summary["results"]}


@pytest.mark.parametrize(("message", "calls"), [(DAILY, 1), (PER_MINUTE, 3)])
def test_a_provider_limit_stops_the_run_and_later_tasks_are_not_run(
    message: str, calls: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def refuse(prompt: str) -> str:
        asked.append(prompt)
        raise ProviderRefusal(message)

    status, summary, row = run_quota(monkeypatch, "E1,E2,E6", refuse)
    assert status == 4
    assert outcomes(summary) == {"E1": "incomplete", "E2": "not_run", "E6": "not_run"}
    assert len(asked) == calls  # the bounded retries of the first call, and nothing after
    assert "| 0/3, incomplete (0/3 run) |" in row


@pytest.mark.parametrize("task", ["E6", "E30"])
def test_a_provider_limit_during_a_redraft_stops_at_once(
    task: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """E30 asks for two redrafts: the second must not be tried after the first is refused."""
    refused: list[str] = []
    area = "Toronto" if task == "E6" else "Merewether"
    asking = 640 if task == "E6" else 620
    model = Model()
    model.parse = lambda _p: parse_reply(area=area, bedrooms=3, dwelling="house", asking=asking)
    drafts: list[str] = []

    def backend(prompt: str) -> str:
        if not prompt.startswith("You read a renter"):
            if drafts:  # the first draft is written; every redraft is refused
                refused.append(prompt)
                raise ProviderRefusal(DAILY)
            drafts.append(prompt)
        return model(prompt)

    status, summary, row = run_quota(monkeypatch, f"{task},E38", backend)
    assert status == 4
    assert outcomes(summary) == {task: "incomplete", "E38": "not_run"}
    assert len(refused) == 1
    assert "| 0/2, incomplete (0/2 run) |" in row


def test_the_local_budget_stops_the_run_the_same_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    budget = CallBudget(tmp_path / "budget.json", Limits(rpm=10, daily_cap=1))
    model = Model()
    status, summary, _row = run_quota(monkeypatch, "E1,E2", model, budget)
    assert status == 4
    assert outcomes(summary) == {"E1": "incomplete", "E2": "not_run"}
    assert len(model.prompts) == 1


def test_an_unreadable_budget_stops_the_run_with_its_own_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "budget.json"
    path.write_text("not json")
    model = Model()
    status, summary, _row = run_quota(monkeypatch, "E1,E2", model, CallBudget(path))
    assert status == 6
    assert outcomes(summary) == {"E1": "error", "E2": "not_run"}
    assert model.prompts == []


def test_a_429_that_ends_as_a_run_limit_still_stops_the_eval_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A retry hint past the run's time limit raises LIMIT_TIME, not a rate limit."""
    asked: list[str] = []

    def refuse(prompt: str) -> str:
        asked.append(prompt)
        raise ProviderRefusal("429 Please retry in 200s")

    status, summary, _row = run_quota(monkeypatch, "E1,E2", refuse, real_delay=True)
    assert status == 4
    assert outcomes(summary) == {"E1": "incomplete", "E2": "not_run"}
    assert len(asked) == 1


def test_a_429_that_a_retry_recovers_from_does_not_stop_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = Model()
    refused: list[str] = []

    def once(prompt: str) -> str:
        if not refused:
            refused.append(prompt)
            raise ProviderRefusal(PER_MINUTE)
        return model(prompt)

    _status, summary, _row = run_quota(monkeypatch, "E1,E38", once)
    assert not {"incomplete", "not_run"} & set(outcomes(summary).values())


def test_a_quota_stop_on_the_first_draft_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    model = Model()

    def backend(prompt: str) -> str:
        if not prompt.startswith("You read a renter"):
            raise ProviderRefusal(DAILY)
        return model(prompt)

    status, summary, _row = run_quota(monkeypatch, "E1,E2", backend)
    assert status == 4
    assert outcomes(summary) == {"E1": "incomplete", "E2": "not_run"}


def test_a_quota_stop_is_seen_even_when_the_run_then_passed_its_time_limit() -> None:
    result = {"status": "error", "reason_code": "LIMIT_TIME", "redraft_error": "MODEL_QUOTA"}
    assert stop_code(result) == "MODEL_QUOTA"


@pytest.mark.parametrize(
    ("task_id", "asking"),
    [("E41", 200), ("E42", 490), ("E43", 250), ("E44", 620), ("E45", 620), ("E46", 620)],
)
def test_the_warning_tasks_pass_through_the_real_graph(task_id: str, asking: int) -> None:
    parse = parse_reply(area="Merewether", bedrooms=3, dwelling="house", asking=asking)
    rec = run_scripted(task_id, parse)
    assert judges.judge(BY_ID[task_id], rec) == [], judges.judge(BY_ID[task_id], rec)


def test_the_claim_judges_know_the_listed_areas() -> None:
    rec = {"nearby_summary": {"cheaper": [{"area": "Adamstown"}]}, "status": None}
    for check, passes in (
        ("points_accepted=Mention the cheaper areas listed above.", True),
        ("points_rejected=Say Adamstown costs less.", True),
        ("points_accepted=Say Adamstown costs less.", False),
        ("points_rejected=Mention the cheaper areas listed above.", False),
    ):
        task = {"expect_status": [None], "checks": [check]}
        assert (judges.judge(task, rec) == []) is passes, check


def test_e46_names_a_listed_area_and_nothing_else() -> None:
    checks = [c.partition("=") for c in BY_ID["E46"]["checks"]]
    (point,) = [value for name, _, value in checks if name == "points_rejected"]
    parse = parse_reply(area="Merewether", bedrooms=3, dwelling="house", asking=620)
    rec = run_scripted("E46", parse)
    listed = [row["area"] for row in rec["nearby_summary"]["cheaper"]]
    assert any(name in point for name in listed), (point, listed)
    assert rules.body_problems(f"## Negotiation points\n- {point}") == []


def test_the_cheaper_areas_judge_reads_the_report_not_only_the_state() -> None:
    rec = {
        "status": None,
        "comparison": {"median_weekly_aud": 500},
        "nearby_summary": {
            "cheaper": [{"area": "2289", "median_weekly_aud": 480, "difference_aud": 20}]
        },
        "draft": "## Subject\nno list here",
    }
    task = {"expect_status": [None], "checks": ["cheaper_below_home"]}
    assert judges.judge(task, rec)
    rec["draft"] = "## Nearby cheaper areas\n- Area 2289: median $480"
    assert judges.judge(task, rec) == []


def test_the_warning_judges_can_fail() -> None:
    rec = {"draft_view": {"verdict": "below"}, "caveats": ["a room-only listing"]}
    for check in ("verdict=unusually_low", "no_caveat=room-only", "points_rejected=Ask nicely."):
        assert judges.judge({"expect_status": [None], "checks": [check]}, rec), check

"""A redraft that fails for a listed reason keeps the reviewed draft (ADR-0022, AC-106).
No network: the model is scripted."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from fairrent.agent.budget import BudgetStateError, DailyQuotaExceeded, RateLimitTimeout
from fairrent.agent.limits import DEFAULT_LIMITS
from fairrent.agent.llm import LLMError, MissingRecording
from test_graph import AS_OF, ASK, Model, approve, fake_graph, good_writer

NOTE = "Make it shorter."
BAD = "## Verdict\nIt is $999 above the median."


def paused(model: Model, run_id: str, **kw: Any) -> tuple[Any, dict[str, Any]]:
    graph, _tools = fake_graph(model, **kw)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF, run_id=run_id)
    assert out["status"] == "awaiting_approval"
    return graph, out


def revise(graph: Any, run_id: str, notes: str = NOTE) -> dict[str, Any]:
    return agent_graph.resume_run(graph, run_id, {"decision": "revise", "notes": notes})


def fail_redraft(model: Model, error: BaseException) -> None:
    def writer(prompt: str) -> str:
        if NOTE in prompt:
            raise error
        return good_writer(prompt)

    model.writer = writer


def assert_kept(before: dict[str, Any], after: dict[str, Any], code: str) -> None:
    assert (after["status"], after["awaiting"]) == ("awaiting_approval", True)
    assert after["redraft_error"] == code
    assert after.get("reason_code") is None and after["final_report"] is None
    for key in ("draft", "draft_view", "draft_version", "awaiting_since"):
        assert after[key] == before[key], key
    assert after["revise_count"] == 1  # the attempt is spent


def test_a_redraft_that_fails_the_check_twice_keeps_the_draft() -> None:
    model = Model()
    graph, before = paused(model, "k1")
    model.writer = lambda _p: BAD
    after = revise(graph, "k1")
    assert_kept(before, after, "DRAFT_FAILED")
    done = approve(graph, "k1")
    assert done["status"] == "approved"
    # exactly the text that was reviewed, plus the stamp
    assert done["final_report"].startswith(before["draft"] + "\n\n*Approved by ")


def test_a_replay_gap_keeps_the_draft_where_it_would_have_ended_the_run() -> None:
    model = Model()
    graph, before = paused(model, "k2", end_on_replay_gap=True)
    fail_redraft(model, MissingRecording("no recording"))
    assert_kept(before, revise(graph, "k2"), "NO_RECORDING")


def test_the_terminal_and_the_evals_still_hear_of_a_replay_gap() -> None:
    model = Model()
    graph, _before = paused(model, "k3")
    fail_redraft(model, MissingRecording("no recording"))
    with pytest.raises(MissingRecording):
        revise(graph, "k3")


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (LLMError("PROVIDER", "boom"), "MODEL_UNAVAILABLE"),
        (DailyQuotaExceeded("used up"), "MODEL_QUOTA"),
        (RateLimitTimeout("busy"), "MODEL_RATE_LIMITED"),
        (BudgetStateError("unreadable"), "MODEL_BUDGET_UNREADABLE"),
    ],
)
def test_a_model_failure_during_a_redraft_keeps_the_draft(
    error: Exception, code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fairrent.agent.llm import LLMClient

    real = LLMClient.complete

    def complete(self: LLMClient, prompt: str, *args: Any, **kw: Any) -> str:
        if NOTE in prompt:
            raise error
        return real(self, prompt, *args, **kw)

    monkeypatch.setattr(LLMClient, "complete", complete)
    graph, before = paused(Model(), f"k-{code}")
    assert_kept(before, revise(graph, f"k-{code}"), code)


def test_a_later_redraft_can_succeed_and_clears_the_reason() -> None:
    model = Model()
    graph, before = paused(model, "k4")
    model.writer = lambda _p: BAD
    revise(graph, "k4")
    model.writer = good_writer
    after = revise(graph, "k4", "Plainer words.")
    assert after["redraft_error"] is None
    assert after["draft_version"] == before["draft_version"] + 1
    assert after["revise_count"] == 2
    assert revise(graph, "k4", "Again.")["approval_error"] == "REVISE_LIMIT"


def test_a_limit_reached_during_a_redraft_still_ends_the_run() -> None:
    limits = replace(DEFAULT_LIMITS, max_llm_calls=2)  # parse and first draft use both
    graph, _before = paused(Model(), "k5", limits=limits)
    after = revise(graph, "k5")
    assert (after["status"], after["reason_code"]) == ("error", "LIMIT_CALLS")
    assert after["final_report"] is None and not after["awaiting"]


def test_an_unexpected_error_during_a_redraft_still_ends_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph, _before = paused(Model(), "k6")

    def broken(*_a: Any) -> str:
        raise RuntimeError("a bug")

    monkeypatch.setattr(rules, "assemble_draft", broken)
    after = revise(graph, "k6")
    assert (after["status"], after["reason_code"]) == ("error", "INTERNAL")


def test_a_first_draft_that_fails_has_nothing_to_keep() -> None:
    model = Model()
    model.writer = lambda _p: BAD
    graph, _tools = fake_graph(model)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF, run_id="k7")
    assert (out["status"], out["reason_code"]) == ("error", "DRAFT_FAILED")


def test_time_running_out_during_a_redraft_ends_the_run() -> None:
    model = Model()
    seconds = [0.0]
    graph, _before = paused(model, "k8", mono=lambda: seconds[0])

    def slow(_prompt: str) -> str:
        seconds[0] += DEFAULT_LIMITS.max_active_s + 1
        return BAD

    model.writer = slow
    after = revise(graph, "k8")
    assert (after["status"], after["reason_code"]) == ("error", "LIMIT_TIME")
    assert after["final_report"] is None and not after["awaiting"]


def test_a_kept_draft_still_expires_seven_days_after_it_was_first_offered() -> None:
    now = [datetime(2026, 12, 21, tzinfo=UTC)]
    model = Model()
    graph, _before = paused(model, "k9", clock=lambda: now[0])
    model.writer = lambda _p: BAD
    now[0] += timedelta(days=6)
    assert revise(graph, "k9")["redraft_error"] == "DRAFT_FAILED"
    now[0] += timedelta(days=2)
    after = approve(graph, "k9")
    assert after["status"] == "expired" and after["final_report"] is None


def provider_429(*, daily: bool) -> Exception:
    """A 429 as a provider raises it; the client's own classifier and retries see it."""
    error = Exception("429 GenerateRequestsPerDay exceeded" if daily else "429 too many requests")
    error.status_code = 429  # type: ignore[attr-defined]
    return error


@pytest.mark.parametrize(("daily", "code"), [(True, "MODEL_QUOTA"), (False, "MODEL_RATE_LIMITED")])
def test_the_providers_own_limits_are_reported_like_ours(
    daily: bool, code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("fairrent.agent.llm.LLMClient._delay", lambda *_a: 0.0)

    def limited(_prompt: str) -> str:
        raise provider_429(daily=daily)

    model = Model()
    graph, before = paused(model, "p1")
    model.writer = limited
    assert_kept(before, revise(graph, "p1"), code)

    first = Model()
    first.writer = limited
    other, _tools = fake_graph(first)
    out = agent_graph.start_run(other, ASK, as_of=AS_OF, run_id="p2")
    assert (out["status"], out["reason_code"]) == ("error", code)

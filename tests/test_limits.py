"""AC-20: per-run limits at the LLM gate and at node boundaries (DECISION K20, ADR-0007 A4).

No network, no model: backends are scripted and clocks are fake.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from fairrent.agent import graph as agent_graph
from fairrent.agent import tools as agent_tools
from fairrent.agent.limits import Allowance, Price, RunLimits
from fairrent.agent.llm import UNMETERED, LLMClient, LLMError, RetryPolicy, Usage
from fairrent.redact import Redactor
from test_graph import AS_OF, ASK, FakeTools, Model, approve, client, comparison, parse_reply


class Backend:
    """Scripted backend: `script` items are text, an Exception, or (text, Usage)."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.calls = 0
        self.last_usage: Usage | None = None

    def __call__(self, _prompt: str) -> str:
        self.calls += 1
        item = self.script.pop(0) if self.script else "ok"
        self.last_usage = None
        if isinstance(item, Exception):
            raise item
        if isinstance(item, tuple):
            self.last_usage = item[1]
            return str(item[0])
        return str(item)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def allow(**over: Any) -> Allowance:
    base: dict[str, Any] = dict(
        calls_left=12, tokens_used=0, max_tokens=60_000, cost_used=0.0, max_cost_usd=0.25,
        seconds_left=120.0,
    )  # fmt: skip
    base.update(over)
    return Allowance(**base)


def gate(backend: Backend, clock: Clock | None = None, price: Price | None = None) -> LLMClient:
    clk = clock or Clock()
    return LLMClient(
        backend, "m", Redactor(), UNMETERED, price=price, clock=clk, sleep=clk.sleep,
        rng=lambda: 1.0, policy=RetryPolicy(max_attempts=3, base_delay_s=2.0),
    )  # fmt: skip


RATE = RuntimeError("429 rate limit exceeded")


# ---- the LLM gate ---------------------------------------------------------------------------


def test_no_calls_left_never_reaches_the_backend() -> None:
    backend = Backend()
    with pytest.raises(LLMError) as exc:
        gate(backend).complete("hi", allow(calls_left=0))
    assert exc.value.code == "LIMIT_CALLS" and backend.calls == 0


def test_retries_count_so_the_cap_cannot_be_overshot() -> None:
    backend = Backend(RATE, RATE, RATE)
    llm = gate(backend)
    with pytest.raises(LLMError) as exc:
        llm.complete("hi", allow(calls_left=2))
    assert exc.value.code == "LIMIT_CALLS" and backend.calls == 2
    assert llm.last_report.attempts == 2


def test_the_token_check_before_a_call_refuses_it() -> None:
    backend = Backend()
    with pytest.raises(LLMError) as exc:
        gate(backend).complete("hello", allow(tokens_used=59_999))
    assert exc.value.code == "LIMIT_TOKENS" and backend.calls == 0


def test_an_overshoot_reported_after_a_reply_stops_the_next_attempt() -> None:
    backend = Backend(("first", Usage(60_000, 5_000, 65_000)), "second")
    llm = gate(backend)
    assert llm.complete("hi", allow()) == "first"
    assert llm.last_report.tokens_total == 65_000
    with pytest.raises(LLMError) as exc:
        llm.complete("hi", allow(tokens_used=llm.last_report.tokens_total))
    assert exc.value.code == "LIMIT_TOKENS" and backend.calls == 1


def test_the_time_limit_stops_a_call_that_would_wait_past_it() -> None:
    clock = Clock()
    backend = Backend(RATE, "never")
    with pytest.raises(LLMError) as exc:
        gate(backend, clock).complete("hi", allow(seconds_left=1.0))
    assert exc.value.code == "LIMIT_TIME" and backend.calls == 1 and clock.t == 0.0


def test_no_time_left_refuses_before_any_attempt() -> None:
    backend = Backend()
    with pytest.raises(LLMError) as exc:
        gate(backend).complete("hi", allow(seconds_left=0.0))
    assert exc.value.code == "LIMIT_TIME" and backend.calls == 0


def test_cost_comes_from_the_price_table_and_free_is_zero() -> None:
    usage = Usage(1000, 500, 1500)
    paid = gate(Backend(("a", usage)), price=Price(input_per_mtok=1.0, output_per_mtok=2.0))
    paid.complete("hi", allow())
    assert paid.last_report.cost_usd == pytest.approx(0.001 + 0.001)
    free = gate(Backend(("a", usage)))
    free.complete("hi", allow())
    assert free.last_report.cost_usd == 0.0


def test_the_cost_cap_refuses_before_a_call() -> None:
    llm = gate(Backend(), price=Price(input_per_mtok=1.0, output_per_mtok=2.0))
    with pytest.raises(LLMError) as exc:
        llm.complete("hi", allow(cost_used=0.25))
    assert exc.value.code == "LIMIT_COST"


def test_missing_usage_counts_the_guard_estimate_and_is_flagged() -> None:
    llm = gate(Backend("plain text"))
    llm.complete("x" * 300, allow())
    report = llm.last_report
    assert report.tokens_total == 0 and report.tokens_estimated >= 100
    assert report.attempts == 1


# ---- the graph ------------------------------------------------------------------------------


class Mono:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def build(model: Model, tools: Any = None, **kw: Any) -> Any:
    tools = tools or FakeTools(
        {"compare_rent": comparison(), "nearby_areas": {"nearby": []}, "rent_stats": {"error": {}}}
    )
    return agent_graph.build_graph(client(model), tools, checkpointer=InMemorySaver(), **kw)


def test_limits_can_only_be_lowered() -> None:
    with pytest.raises(ValueError):
        build(Model(), limits=RunLimits(max_llm_calls=13))
    with pytest.raises(ValueError):
        build(Model(), limits=RunLimits(max_active_s=0))


def test_a_call_limit_breach_keeps_the_data_and_makes_no_report() -> None:
    graph = build(Model(), limits=RunLimits(max_llm_calls=1))
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "error" and out["limit_hit"] == "LIMIT_CALLS"
    assert out["comparison"] is not None and out["final_report"] is None
    assert out["llm_calls"] == 1


def test_a_token_limit_breach_ends_the_run() -> None:
    graph = build(Model(), limits=RunLimits(max_tokens=100))
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "error" and out["limit_hit"] == "LIMIT_TOKENS"
    assert out["final_report"] is None and out["llm_calls"] == 0


def test_reported_usage_and_the_guard_estimate_are_kept_apart() -> None:
    graph = build(Model())  # the scripted model reports no usage
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["tokens_total"] == 0 and out["tokens_estimated"] > 0 and out["cost_usd"] == 0.0
    assert out["llm_calls"] == 2 and out["limit_hit"] is None


def test_a_time_limit_breach_ends_the_run() -> None:
    mono = Mono()
    model = Model()
    model.parse = lambda _p: (setattr(mono, "t", mono.t + 20), parse_reply())[1]
    graph = build(model, limits=RunLimits(max_active_s=10), mono=mono)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "error" and out["limit_hit"] == "LIMIT_TIME"
    assert out["final_report"] is None and out["active_s"] >= 20


def test_waiting_for_the_human_is_not_counted() -> None:
    mono = Mono()
    graph = build(Model(), mono=mono)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF, run_id="w1")
    assert out["awaiting"] and out["active_s"] < 1
    mono.t += 3 * 24 * 3600  # three days at the approval step
    done = approve(graph, "w1")
    assert done["status"] == "approved" and done["limit_hit"] is None


def test_a_redraft_after_revise_counts_toward_the_limit() -> None:
    mono = Mono()
    model = Model()
    base = model.writer
    model.writer = lambda p: (setattr(mono, "t", mono.t + 70), base(p))[1]
    graph = build(model, mono=mono)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF, run_id="v1")
    assert out["awaiting"] and 70 <= out["active_s"] < 120
    out = agent_graph.resume_run(graph, "v1", {"decision": "revise", "notes": "shorter"})
    assert out["status"] == "error" and out["limit_hit"] == "LIMIT_TIME"


def test_a_tool_call_gets_the_smaller_of_30_s_and_the_time_left() -> None:
    tools = FakeTools(
        {"compare_rent": comparison(), "nearby_areas": {"nearby": []}, "rent_stats": {"error": {}}}
    )
    graph = build(Model(), tools, limits=RunLimits(max_active_s=20), mono=Mono())
    agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert tools.timeouts[0] == pytest.approx(20.0)
    graph2 = build(Model(), tools, mono=Mono())
    tools.timeouts.clear()
    agent_graph.start_run(graph2, ASK, as_of=AS_OF)
    assert tools.timeouts[0] == pytest.approx(30.0)


def test_the_new_state_fields_are_json_serialisable() -> None:
    graph = build(Model())
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    json.dumps(out)
    for key in ("tokens_in", "tokens_out", "tokens_total", "tokens_estimated", "cost_usd",
                "active_s", "limit_hit", "llm_calls"):  # fmt: skip
        assert key in out


def test_a_fresh_graph_on_the_same_checkpointer_keeps_the_usage() -> None:
    saver = InMemorySaver()
    first = agent_graph.build_graph(
        client(Model()),
        FakeTools({"compare_rent": comparison(), "nearby_areas": {"nearby": []}}),
        checkpointer=saver,
    )
    out = agent_graph.start_run(first, ASK, as_of=AS_OF, run_id="k1")
    second = agent_graph.build_graph(client(Model()), FakeTools({}), checkpointer=saver)
    done = approve(second, "k1")
    assert done["status"] == "approved" and done["llm_calls"] == out["llm_calls"] == 2


# ---- the tool timeout code --------------------------------------------------------------------


def test_a_tool_timeout_is_a_retryable_timeout_result(monkeypatch: pytest.MonkeyPatch) -> None:
    class Slow:
        def __init__(self, _target: Any) -> None: ...

        async def __aenter__(self) -> Any:
            await asyncio.sleep(5)

        async def __aexit__(self, *_a: Any) -> None: ...

    monkeypatch.setattr(agent_tools, "Client", Slow)
    result = agent_tools.McpTools(object()).call("compare_rent", {}, timeout=0.05)
    assert result["error"]["code"] == "TIMEOUT" and result["error"]["retryable"] is True


def test_attempts_made_before_a_quota_stop_are_still_counted() -> None:
    from fairrent.agent.budget import CallBudget, DailyQuotaExceeded

    class Quota(CallBudget):
        def __init__(self) -> None:
            self.n = 0

        def acquire(self, _model: str) -> None:
            self.n += 1
            if self.n == 2:
                raise DailyQuotaExceeded("gone")

    clock = Clock()
    llm = LLMClient(
        Backend(RATE, "never"), "m", Redactor(), Quota(), clock=clock, sleep=clock.sleep,
        rng=lambda: 1.0,
    )  # fmt: skip
    graph = agent_graph.build_graph(llm, FakeTools({}), checkpointer=InMemorySaver())
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "error" and out["llm_calls"] == 1 and out["limit_hit"] is None


def test_a_reply_that_passes_the_token_cap_ends_the_run() -> None:
    class Big(Model):
        pass

    backend = Backend(("{}", Usage(10, 10, 70_000)))
    llm = LLMClient(backend, "m", Redactor(), UNMETERED)
    graph = agent_graph.build_graph(llm, FakeTools({}), checkpointer=InMemorySaver())
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "error" and out["limit_hit"] == "LIMIT_TOKENS"
    assert out["tokens_total"] == 70_000


def test_a_reply_that_passes_the_cost_cap_ends_the_run() -> None:
    model = Model()
    llm = LLMClient(
        Backend((parse_reply(), Usage(1_000, 0, 1_000))), "m", Redactor(), UNMETERED,
        price=Price(input_per_mtok=1000.0, output_per_mtok=1000.0),
    )  # fmt: skip
    graph = agent_graph.build_graph(llm, FakeTools({}), checkpointer=InMemorySaver())
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "error" and out["limit_hit"] == "LIMIT_COST"
    assert model is not None


def test_a_time_breach_in_the_retry_loop_ends_cleanly_instead_of_looping() -> None:
    mono = Mono()
    tools = FakeTools(
        {
            "compare_rent": lambda _a: (
                setattr(mono, "t", mono.t + 15),
                comparison(10, median_weekly_aud=500),
            )[1],
            "nearby_areas": {"nearby": []},
            "rent_stats": {"error": {}},
        }
    )
    graph = build(Model(), tools, limits=RunLimits(max_active_s=40), mono=mono)
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "error" and out["limit_hit"] == "LIMIT_TIME"


def test_a_plain_model_failure_sets_no_limit() -> None:
    def boom(_p: str) -> str:
        raise RuntimeError("down")

    llm = LLMClient(boom, "m", Redactor(), UNMETERED)
    graph = agent_graph.build_graph(llm, FakeTools({}), checkpointer=InMemorySaver())
    out = agent_graph.start_run(graph, ASK, as_of=AS_OF)
    assert out["status"] == "error" and out["limit_hit"] is None and out["llm_calls"] == 1


def test_prices_must_be_finite_and_not_negative() -> None:
    for bad in (float("nan"), -1.0, float("inf")):
        with pytest.raises(ValueError):
            Price(input_per_mtok=bad, output_per_mtok=1.0)

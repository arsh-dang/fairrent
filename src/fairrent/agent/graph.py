"""The agent graph (SPEC 3, 4, 7, 8, ADR-0004, ADR-0005).

understand_request -> gather_data -> check_results -> draft_report -> human_approval ->
final_report. The LLM is used only in understand_request (parse) and draft_report (write); every
number comes from the data tools through plain Python. The graph pauses at `human_approval` and
nothing is final until a human approves: there is no auto-approve path.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from fairrent.agent import prompts, rules
from fairrent.agent.budget import BudgetStateError, DailyQuotaExceeded, RateLimitTimeout
from fairrent.agent.limits import DEFAULT_LIMITS, Allowance, RunLimits, check_lowered
from fairrent.agent.llm import LLMClient, LLMError
from fairrent.agent.state import (
    APPROVAL_TTL_DAYS,
    MAX_DRAFT_CHECKS,
    MAX_REVISES,
    RAW_INPUT_MAX,
    AgentState,
    Request,
)
from fairrent.agent.tools import CALL_TIMEOUT_SECONDS, Tools

Clock = Callable[[], datetime]
DECISIONS = ("approve", "revise", "reject")
NOTES_MAX = 500
APPROVER_MAX = 80
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069`<>\[\]()*_#|]")


def _now() -> datetime:
    return datetime.now(UTC)


def _fence(text: str) -> str:
    return re.sub(r"^\s*```[a-z]*\s*|\s*```\s*$", "", text.strip())


def _end(status: str, reason: str, **extra: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, **extra}


def clean_label(value: str, limit: int) -> str:
    """Names and notes that reach a report: no control, bidi or markup characters."""
    return _CONTROL.sub("", value).strip()[:limit]


class NotAwaiting(Exception):
    """A decision arrived for a run that is not waiting for one (finished, unknown or busy)."""


@dataclass
class Agent:
    """A compiled graph plus two in-process side channels that never reach a checkpoint.

    `inbox` holds the renter's raw message from `start_run` to `understand_request`, so the raw
    text is never part of the checkpointed state (only the parsed fields are). `approvers` holds
    the approver identity that the TRUSTED caller supplies with a decision; the decision body
    from a client is never believed about who is approving.
    """

    graph: Any
    inbox: dict[str, str] = field(default_factory=dict)
    approvers: dict[str, str] = field(default_factory=dict)


def build_graph(
    llm: LLMClient,
    tools: Tools,
    *,
    checkpointer: BaseCheckpointSaver[Any],
    clock: Clock = _now,
    timezone: str | None = None,
    limits: RunLimits = DEFAULT_LIMITS,
    mono: Callable[[], float] = time.monotonic,
) -> Agent:
    check_lowered(limits)  # a caller may only lower the limits (AC-20)
    inbox: dict[str, str] = {}
    approvers: dict[str, str] = {}
    entered: dict[str, float] = {}  # run_id -> mono() when the running node started

    def time_left(state: AgentState) -> float:
        """Active seconds left, counting the running node's time so far."""
        inside = mono() - entered.get(str(state.get("run_id")), mono())
        return limits.max_active_s - float(state.get("active_s", 0.0)) - inside

    def call_llm(state: AgentState, prompt: str) -> tuple[str | None, dict[str, Any]]:
        """One LLM call within the per-run limits (AC-20); failure ends the run as `error`.

        Every attempt the client makes (including rate-limit retries) counts, and the usage is
        recorded in the returned update also when the call fails.
        """
        used = int(state.get("llm_calls", 0))
        allowance = Allowance(
            calls_left=limits.max_llm_calls - used,
            tokens_used=int(state.get("tokens_total", 0)) + int(state.get("tokens_estimated", 0)),
            max_tokens=limits.max_tokens,
            cost_used=float(state.get("cost_usd", 0.0)),
            max_cost_usd=limits.max_cost_usd,
            seconds_left=time_left(state),
        )

        def usage() -> dict[str, Any]:
            r = llm.last_report
            return {
                "llm_calls": used + r.attempts,
                "tokens_in": int(state.get("tokens_in", 0)) + r.tokens_in,
                "tokens_out": int(state.get("tokens_out", 0)) + r.tokens_out,
                "tokens_total": int(state.get("tokens_total", 0)) + r.tokens_total,
                "tokens_estimated": int(state.get("tokens_estimated", 0)) + r.tokens_estimated,
                "cost_usd": float(state.get("cost_usd", 0.0)) + r.cost_usd,
            }

        try:
            reply = llm.complete(prompt, allowance)
        except LLMError as exc:
            code = str(getattr(exc, "code", ""))
            if code == "RUN_TIMEOUT":
                code = "LIMIT_TIME"
            if code.startswith("LIMIT_"):
                return None, {
                    **usage(),
                    **_end("error", f"run limit reached ({code})", limit_hit=code),
                }
            return None, {**usage(), **_end("error", f"language model unavailable: {exc.args[0]}")}
        except DailyQuotaExceeded:
            return None, {
                **usage(),
                **_end("error", "daily model quota reached; try later or switch provider"),
            }
        except RateLimitTimeout:
            return None, {
                **usage(),
                **_end("error", "the model rate limit did not clear in time; try again"),
            }
        except BudgetStateError:
            return None, {**usage(), **_end("error", "the model call budget could not be read")}
        update = usage()
        over = (
            "LIMIT_TOKENS"
            if update["tokens_total"] + update["tokens_estimated"] > limits.max_tokens
            else "LIMIT_COST"
            if update["cost_usd"] > limits.max_cost_usd
            else None
        )
        if over:  # the reply itself passed a cap: the run ends, nothing builds on it
            return None, {**update, **_end("error", f"run limit reached ({over})", limit_hit=over)}
        return reply, update

    # ---- understand_request ----------------------------------------------------------------

    def understand_request(state: AgentState) -> dict[str, Any]:
        raw = inbox.pop(str(state.get("run_id")), "")[:RAW_INPUT_MAX]
        parsed: dict[str, Any] | None = None
        update: dict[str, Any] = {}
        for _attempt in range(2):  # one re-parse on malformed output (SPEC 8)
            reply, update = call_llm(
                cast(AgentState, {**state, **update}), prompts.understand_prompt(raw)
            )
            if reply is None:
                return update
            try:
                value = json.loads(_fence(reply))
            except ValueError:
                continue
            if isinstance(value, dict):
                parsed = value
                break
        if parsed is None:
            return _end("error", "the request could not be read", **update)
        base = dict(update)
        if parsed.get("legal_advice") is True:
            return {**base, **_end("rejected_request", "legal advice is out of scope")}
        # a complete request whose fields literally occur in the message is a rent check, decided
        # in code; otherwise the model's own answer decides (ADR-0007 Amendment 3)
        if not (rules.complete_rent_request(raw, parsed) or parsed.get("is_rent_check") is True):
            return {**base, **_end("rejected_request", "this is not a rent fairness question")}
        fields = {
            "area_text": parsed.get("area_text"),
            "bedrooms": parsed.get("bedrooms"),
            "dwelling_type": parsed.get("dwelling_type"),
            "asking_weekly_rent_aud": parsed.get("asking_weekly_rent_aud"),
        }
        for key in ("bedrooms", "asking_weekly_rent_aud"):  # JSON models often write 520.0
            value = fields[key]
            if isinstance(value, float) and value.is_integer():
                fields[key] = int(value)
        missing = [name for name, value in fields.items() if value in (None, "")]
        if missing:
            return {**base, **_end("needs_clarification", "missing fields", missing=missing)}
        try:
            request = Request.model_validate(
                {**fields, "state": parsed.get("state"), "as_of": state["as_of"]}
            )
        except (ValidationError, ValueError, TypeError):
            return {**base, **_end("rejected_request", "a value is missing or not plausible")}
        return {**base, "request": request.model_dump(mode="json"), "status": "running"}

    # ---- gather_data -----------------------------------------------------------------------

    def gather_data(state: AgentState) -> dict[str, Any]:
        req = state["request"] or {}
        step = rules.LADDER[min(int(state.get("widening_step", 0)), len(rules.LADDER) - 1)]
        base = {"bedrooms": req["bedrooms"], "dwelling_type": req["dwelling_type"]}
        if req.get("state"):
            base["state"] = req["state"]
        errors: list[dict[str, Any]] = []

        def tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
            return tools.call(
                name, args, timeout=min(CALL_TIMEOUT_SECONDS, max(time_left(state), 0.001))
            )

        comparison = tool(
            "compare_rent",
            {**base, "area": req["area_text"], "asking": req["asking_weekly_rent_aud"], **step},
        )
        update: dict[str, Any] = {"tool_errors": errors, "comparison": None}
        if "error" in comparison:
            errors.append({**comparison["error"], "tool": "compare_rent"})
            return update
        update["comparison"] = comparison
        if state.get("nearby") is None:  # first pass only
            nearby = tool(
                "nearby_areas",
                {"area": req["area_text"], "max_results": rules.MAX_NEARBY}
                | ({"state": req["state"]} if req.get("state") else {}),
            )
            update["nearby"] = nearby if "error" not in nearby else {"nearby": []}
            stats: list[dict[str, Any]] = []
            for item in (update["nearby"].get("nearby") or [])[: rules.MAX_NEARBY]:
                found = tool(
                    "rent_stats",
                    {**base, "area": item["area"], "window_months": rules.NEARBY_WINDOW_MONTHS,
                     "pool_adjacent": False}
                    | ({"state": req["state"]} if req.get("state") else {}),
                )  # fmt: skip
                if "error" not in found:
                    stats.append(found)
            update["nearby_stats"] = stats
        return update

    # ---- check_results ---------------------------------------------------------------------

    def check_results(state: AgentState) -> dict[str, Any]:
        check = rules.check_results(dict(state))
        update: dict[str, Any] = {"check": check}
        decision = check["decision"]
        if decision in ("ok", "thin") and state.get("nearby_summary") is None:
            update["nearby_summary"] = rules.nearby_summary(
                state["comparison"] or {}, state.get("nearby_stats") or []
            )
        if decision == "retry":
            update["retry_count"] = int(state.get("retry_count", 0)) + 1
            update["widening_step"] = int(state.get("widening_step", 0)) + 1
        elif decision == "retry_same":
            update["retry_count"] = int(state.get("retry_count", 0)) + 1
        elif decision in ("needs_clarification", "rejected_request"):
            err = (state.get("tool_errors") or [{}])[0]
            update |= _end(decision, str(err.get("message", decision)))
            if decision == "needs_clarification":
                update["missing"] = list(err.get("candidates") or [])
        elif decision == "insufficient":
            update |= _end("insufficient_data", "; ".join(check["reasons"]))
        elif decision == "fail":
            update |= _end(
                "error", "the rent data could not be read: " + "; ".join(check["reasons"])
            )
        return update

    # ---- draft_report ----------------------------------------------------------------------

    def draft_report(state: AgentState) -> dict[str, Any]:
        facts = rules.build_facts(dict(state))
        problems = list(state.get("draft_problems") or [])
        prompt = prompts.draft_prompt(facts, notes=state.get("revise_notes"), problems=problems)
        reply, update = call_llm(state, prompt)
        if reply is None:
            return update
        written = rules.sanitise(reply)
        body = rules.assemble_draft(facts, written)
        found = rules.body_problems(written) + rules.draft_problems(body, facts)
        if found:
            checks = int(state.get("draft_checks", 0)) + 1
            if checks > MAX_DRAFT_CHECKS:
                return {
                    **update,
                    **_end(
                        "error",
                        rules.sanitise("the draft failed the check twice: " + "; ".join(found)),
                    ),
                }
            return {**update, "draft_checks": checks, "draft_problems": found}
        cmp = state["comparison"] or {}
        caveats = rules.caveats(dict(state))
        full = "\n\n".join(
            [
                body,
                "## Caveats\n" + "\n".join(f"- {line}" for line in caveats),
                "## Data sources\n" + "\n".join(f"- {line}" for line in rules.sources_lines(cmp)),
            ]
        )
        since = state.get("awaiting_since") or clock().isoformat()
        return {
            **update,
            "draft": full,
            "caveats": caveats,
            "draft_problems": [],
            "awaiting_since": since,
            "status": "awaiting_approval",
        }

    # ---- human_approval --------------------------------------------------------------------

    def human_approval(state: AgentState) -> dict[str, Any]:
        answer = interrupt(
            {
                "run_id": state.get("run_id"),
                "draft": state.get("draft"),
                "revise_count": int(state.get("revise_count", 0)),
                "error": state.get("approval_error"),
            }
        )
        trusted_approver = approvers.pop(str(state.get("run_id")), "")
        since = datetime.fromisoformat(str(state["awaiting_since"]))
        if clock() > since + timedelta(days=APPROVAL_TTL_DAYS):
            return {
                "approval": {"decision": "reject", "expired": True},
                **_end("rejected_by_human", "expired"),
            }
        decision = answer.get("decision") if isinstance(answer, dict) else None
        if decision not in DECISIONS:
            return {"approval_error": "INVALID_DECISION"}
        if decision == "reject":
            return {
                "approval": {"decision": "reject", "at": clock().isoformat()},
                "approval_error": None,
                **_end("rejected_by_human", "rejected"),
            }
        if decision == "revise":
            notes = clean_label(str(answer.get("notes") or ""), NOTES_MAX)
            if int(state.get("revise_count", 0)) >= MAX_REVISES:
                return {"approval_error": "REVISE_LIMIT"}
            if not notes:
                return {"approval_error": "INVALID_DECISION"}
            return {
                "approval": {"decision": "revise", "notes": notes},
                "approval_error": None,
                "revise_notes": notes,
                "revise_count": int(state.get("revise_count", 0)) + 1,
                "draft_checks": 0,
                "draft_problems": [],
            }
        approver = clean_label(trusted_approver, APPROVER_MAX)
        if not approver:
            return {"approval_error": "APPROVER_REQUIRED"}
        return {
            "approval": {"decision": "approve", "approver": approver, "at": clock().isoformat()},
            "approval_error": None,
        }

    # ---- final_report ----------------------------------------------------------------------

    def final_report(state: AgentState) -> dict[str, Any]:
        approval = state.get("approval") or {}
        if approval.get("decision") != "approve" or not approval.get("approver"):
            # Belt and braces: routing already guarantees this; a future edit must not skip it.
            return _end("error", "no approval on record")
        when = rules.local_stamp(str(approval["at"]), timezone)
        stamp = f"*Approved by {approval['approver']} on {when}.*"
        return {
            "final_report": rules.sanitise(str(state["draft"]) + "\n\n" + stamp),
            "approval_stamp": rules.sanitise(stamp),
            "status": "approved",
        }

    # ---- routing ---------------------------------------------------------------------------

    def after_understand(state: AgentState) -> str:
        return "gather_data" if state.get("request") and state.get("status") == "running" else END

    def after_check(state: AgentState) -> str:
        if state.get("status") == "error":  # a limit ended the run; never loop on a stale check
            return END
        decision = (state.get("check") or {}).get("decision")
        if decision in ("ok", "thin"):
            return "draft_report"
        if decision in ("retry", "retry_same"):
            return "gather_data"
        return END

    def after_draft(state: AgentState) -> str:
        if state.get("status") == "error":
            return END
        return "draft_report" if state.get("draft_problems") else "human_approval"

    def after_approval(state: AgentState) -> str:
        if state.get("status") == "rejected_by_human":
            return END
        if state.get("approval_error"):
            return "human_approval"
        decision = (state.get("approval") or {}).get("decision")
        return {"approve": "final_report", "revise": "draft_report"}.get(str(decision), END)

    def timed(
        node: Callable[[AgentState], dict[str, Any]],
    ) -> Callable[[Any], dict[str, Any]]:
        """Add the time spent inside a node (not the wait for the human); enforce LIMIT_TIME."""

        def run(state: AgentState) -> dict[str, Any]:
            rid = str(state.get("run_id"))
            before = float(state.get("active_s", 0.0))
            if before >= limits.max_active_s:
                return {**_end("error", "run limit reached (LIMIT_TIME)", limit_hit="LIMIT_TIME")}
            entered[rid] = mono()
            try:
                out = dict(node(state))
            finally:
                spent = mono() - entered.pop(rid, mono())
            out["active_s"] = before + spent
            if out["active_s"] > limits.max_active_s and out.get("status") in (
                None,
                "running",
                "awaiting_approval",
            ):
                out |= _end("error", "run limit reached (LIMIT_TIME)", limit_hit="LIMIT_TIME")
            return out

        return run

    builder = StateGraph(AgentState)
    builder.add_node("understand_request", cast(Any, timed(understand_request)))
    builder.add_node("gather_data", cast(Any, timed(gather_data)))
    builder.add_node("check_results", cast(Any, timed(check_results)))
    builder.add_node("draft_report", cast(Any, timed(draft_report)))
    builder.add_node("human_approval", human_approval)
    builder.add_node("final_report", final_report)
    builder.add_edge(START, "understand_request")
    builder.add_conditional_edges("understand_request", after_understand)
    builder.add_edge("gather_data", "check_results")
    builder.add_conditional_edges("check_results", after_check)
    builder.add_conditional_edges("draft_report", after_draft)
    builder.add_conditional_edges("human_approval", after_approval)
    builder.add_edge("final_report", END)
    return Agent(builder.compile(checkpointer=checkpointer), inbox, approvers)


# ---- running a graph ----------------------------------------------------------------------


def start_run(
    agent: Agent, raw_input: str, *, as_of: date, run_id: str | None = None
) -> dict[str, Any]:
    """Start a run; returns the state and `awaiting_approval` details when it paused.

    The raw message goes to `agent.inbox`, not into the state, so no checkpoint ever holds it.
    """
    rid = run_id or str(uuid.uuid4())
    config = {"configurable": {"thread_id": rid}}
    agent.inbox[rid] = raw_input[:RAW_INPUT_MAX]
    initial: AgentState = {
        "run_id": rid,
        "as_of": as_of.isoformat(),
        "status": "running",
        "retry_count": 0,
        "revise_count": 0,
        "draft_checks": 0,
        "widening_step": 0,
        "llm_calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "tokens_total": 0,
        "tokens_estimated": 0,
        "cost_usd": 0.0,
        "active_s": 0.0,
        "limit_hit": None,
    }
    try:
        out = agent.graph.invoke(initial, config)
    finally:
        agent.inbox.pop(rid, None)
    return _result(agent.graph, out, config)


def resume_run(
    agent: Agent, run_id: str, answer: dict[str, Any], *, approver: str = ""
) -> dict[str, Any]:
    """Deliver a decision. `approver` comes from the trusted caller (terminal, or the API's
    authenticated identity), never from `answer`. Raises `NotAwaiting` for a run that is not
    paused at approval."""
    config = {"configurable": {"thread_id": run_id}}
    snapshot = agent.graph.get_state(config)
    if tuple(snapshot.next) != ("human_approval",):
        raise NotAwaiting(run_id)
    if not isinstance(answer, dict) or not answer:  # LangGraph mishandles None and {} resumes
        answer = {"decision": "invalid"}
    agent.approvers[run_id] = approver
    try:
        out = agent.graph.invoke(Command(resume=answer), config)
    finally:
        agent.approvers.pop(run_id, None)
    return _result(agent.graph, out, config)


def _result(graph: Any, out: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    snapshot = graph.get_state(config)
    result = dict(snapshot.values)
    for key in (
        "draft",
        "final_report",
        "approval_stamp",
        "approval",
        "approval_error",
        "reason",
        "check",
    ):
        result.setdefault(key, None)
    result.setdefault("missing", [])
    result["awaiting"] = bool(snapshot.next)
    return result

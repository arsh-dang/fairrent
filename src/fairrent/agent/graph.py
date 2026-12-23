"""The agent graph (SPEC 3, 4, 7, 8, ADR-0004, ADR-0005).

understand_request -> gather_data -> check_results -> draft_report -> human_approval ->
final_report. The LLM is used only in understand_request (parse) and draft_report (write); every
number comes from the data tools through plain Python. The graph pauses at `human_approval` and
nothing is final until a human approves: there is no auto-approve path.
"""

from __future__ import annotations

import json
import logging
import re
import time
import traceback
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from fairrent.agent import prompts, rules
from fairrent.agent.budget import BudgetStateError, DailyQuotaExceeded, RateLimitTimeout
from fairrent.agent.limits import DEFAULT_LIMITS, Allowance, RunLimits, check_lowered
from fairrent.agent.llm import LLMClient, LLMError, MissingRecording
from fairrent.agent.state import (
    APPROVAL_TTL_DAYS,
    MAX_DRAFT_CHECKS,
    MAX_REVISES,
    RAW_INPUT_MAX,
    AgentState,
    FormRequest,
    Request,
)
from fairrent.agent.tools import CALL_TIMEOUT_SECONDS, Tools
from fairrent.redact import Redactor

log = logging.getLogger(__name__)
Clock = Callable[[], datetime]
DECISIONS = ("approve", "revise", "reject")
NOTES_MAX = 500
INTERNAL_ERROR = "an internal error stopped the run"
MODEL_UNAVAILABLE = "language model unavailable"
DRAFT_FAILED = "the draft failed the check twice"
QUOTA_REACHED = "daily model quota reached; try later or switch provider"
RATE_NOT_CLEARED = "the model rate limit did not clear in time; try again"
# the provider's own limits, as the client names them: a renter sees them like ours (SPEC 8)
PROVIDER_LIMITS = {
    "DAILY_QUOTA": ("MODEL_QUOTA", QUOTA_REACHED),
    "RATE_LIMITED": ("MODEL_RATE_LIMITED", RATE_NOT_CLEARED),
}
# A redraft that fails for one of these keeps the reviewed draft (ADR-0022). Anything else, a
# run limit or an unexpected error included, still ends the run.
REDRAFT_KEEPS = frozenset(
    {
        "NO_RECORDING",
        "DRAFT_FAILED",
        "MODEL_QUOTA",
        "MODEL_RATE_LIMITED",
        "MODEL_UNAVAILABLE",
        "MODEL_BUDGET_UNREADABLE",
    }
)
END_STATUSES = (
    "approved",
    "rejected_request",
    "needs_clarification",
    "insufficient_data",
    "rejected_by_human",
    "expired",
    "error",
)
APPROVER_MAX = 80
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069`<>\[\]()*_#|]")


def _now() -> datetime:
    return datetime.now(UTC)


def _fence(text: str) -> str:
    return re.sub(r"^\s*```[a-z]*\s*|\s*```\s*$", "", text.strip())


def _end(status: str, reason: str, code: str | None = None, **extra: Any) -> dict[str, Any]:
    """`code` is what a client is told; `reason` is fixed text for the terminal and evals."""
    return {"status": status, "reason": reason, "reason_code": code, **extra}


UNAVAILABLE_REASONS = ("no_rows", "suppressed", "below_min_n", "not_published")


def clean_label(value: str, limit: int) -> str:
    """Names and notes that reach a report: no control, bidi or markup characters."""
    return _CONTROL.sub("", value).strip()[:limit]


def approval_expiry(values: Mapping[str, Any]) -> datetime | None:
    """When a paused run stops accepting a decision (SPEC 3: 7 days)."""
    since = values.get("awaiting_since")
    if not since:
        return None
    return datetime.fromisoformat(str(since)) + timedelta(days=APPROVAL_TTL_DAYS)


class NotAwaiting(Exception):
    """A decision arrived for a run that is not waiting for one (finished, unknown or busy)."""


class RunStore(Protocol):
    """What running the graph needs from the store behind the checkpointer (ADR-0016)."""

    def lock(self, run_id: str) -> AbstractContextManager[bool]: ...

    def started(self, run_id: str) -> None: ...

    def settled(self, run_id: str, status: str, *, finished: bool) -> None: ...

    def unfinished(self) -> list[str]: ...


class _InProcess:
    """For an in-memory checkpointer: nothing outlives the process, so nothing to record."""

    @contextmanager
    def lock(self, run_id: str) -> Iterator[bool]:
        yield True

    def started(self, run_id: str) -> None:
        pass

    def settled(self, run_id: str, status: str, *, finished: bool) -> None:
        pass

    def unfinished(self) -> list[str]:
        return []


class RunExists(Exception):
    """`start_run` was given an id that already has state; it is never merged into a new run."""


class StaleDraft(Exception):
    """A decision named a draft that is not the current one, or named none where it must."""


@dataclass
class Agent:
    """A compiled graph plus two in-process side channels that never reach a checkpoint.

    `inbox` holds the renter's raw message from `start_run` to `understand_request`, so the raw
    text is never part of the checkpointed state (only the parsed fields are). `approvers` holds
    the approver identity that the TRUSTED caller supplies with a decision; the decision body
    from a client is never believed about who is approving.
    """

    graph: Any
    redactor: Redactor
    store: RunStore = field(default_factory=_InProcess)
    inbox: dict[str, str | FormRequest] = field(default_factory=dict)
    approvers: dict[str, str] = field(default_factory=dict)
    clock: Clock = _now  # the same clock the approval node uses


def build_graph(
    llm: LLMClient,
    tools: Tools,
    *,
    checkpointer: BaseCheckpointSaver[Any],
    clock: Clock = _now,
    timezone: str | None = None,
    limits: RunLimits = DEFAULT_LIMITS,
    mono: Callable[[], float] = time.monotonic,
    store: RunStore | None = None,
    end_on_replay_gap: bool = False,
    writer: bool = True,
) -> Agent:
    check_lowered(limits)  # a caller may only lower the limits (AC-20)
    if store is None and not isinstance(checkpointer, InMemorySaver):
        # without it a run has no lock and no `runs` row, so the purge would never delete it
        raise ValueError("a checkpointer that outlives the process needs a run store")
    inbox: dict[str, str | FormRequest] = {}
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
                    **_end("error", f"run limit reached ({code})", code, limit_hit=code),
                }
            # the message can quote the request, so only the code goes into state (AC-85)
            log.error("model call failed: %s", llm.redactor.scrub(str(exc.args[0])))
            fixed, what = PROVIDER_LIMITS.get(code, ("MODEL_UNAVAILABLE", MODEL_UNAVAILABLE))
            return None, {**usage(), **_end("error", f"{what} ({code})", fixed)}
        except DailyQuotaExceeded:
            return None, {
                **usage(),
                **_end(
                    "error",
                    QUOTA_REACHED,
                    "MODEL_QUOTA",
                ),
            }
        except RateLimitTimeout:
            return None, {
                **usage(),
                **_end(
                    "error",
                    RATE_NOT_CLEARED,
                    "MODEL_RATE_LIMITED",
                ),
            }
        except BudgetStateError:
            return None, {
                **usage(),
                **_end(
                    "error", "the model call budget could not be read", "MODEL_BUDGET_UNREADABLE"
                ),
            }
        update = usage()
        over = (
            "LIMIT_TOKENS"
            if update["tokens_total"] + update["tokens_estimated"] > limits.max_tokens
            else "LIMIT_COST"
            if update["cost_usd"] > limits.max_cost_usd
            else None
        )
        if over:  # the reply itself passed a cap: the run ends, nothing builds on it
            return None, {
                **update,
                **_end("error", f"run limit reached ({over})", over, limit_hit=over),
            }
        return reply, update

    # ---- understand_request ----------------------------------------------------------------

    def understand_request(state: AgentState) -> dict[str, Any]:
        given = inbox.pop(str(state.get("run_id")), "")
        if isinstance(given, FormRequest):  # by type, never by a flag: nothing to parse (ADR-0021)
            asked = Request.model_validate({**given.model_dump(), "as_of": state["as_of"]})
            return {"request": asked.model_dump(mode="json"), "status": "running"}
        if not writer:  # no model to read it with, and none may see it (AC-127)
            return _end("error", INTERNAL_ERROR, "INTERNAL")
        raw = given[:RAW_INPUT_MAX]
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
            return _end("error", "the request could not be read", "UNREADABLE_REQUEST", **update)
        base = dict(update)
        if parsed.get("legal_advice") is True:
            return {
                **base,
                **_end("rejected_request", "legal advice is out of scope", "LEGAL_ADVICE"),
            }
        # a complete request whose fields literally occur in the message is a rent check, decided
        # in code; otherwise the model's own answer decides (ADR-0007 Amendment 3)
        if not (rules.complete_rent_request(raw, parsed) or parsed.get("is_rent_check") is True):
            return {
                **base,
                **_end("rejected_request", "this is not a rent fairness question", "OUT_OF_SCOPE"),
            }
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
            return {
                **base,
                **_end("needs_clarification", "missing fields", "MISSING_FIELDS", missing=missing),
            }
        try:
            request = Request.model_validate(
                {**fields, "state": parsed.get("state"), "as_of": state["as_of"]}
            )
        except (ValidationError, ValueError, TypeError):
            return {
                **base,
                **_end(
                    "rejected_request", "a value is missing or not plausible", "IMPLAUSIBLE_VALUE"
                ),
            }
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
            update |= _end(decision, str(err.get("message", decision)), err.get("code"))
            if decision == "needs_clarification":
                update["missing"] = list(err.get("candidates") or [])
        elif decision == "insufficient":
            why = str(check["reasons"][0])
            code = why.upper() if why in UNAVAILABLE_REASONS else "TOO_FEW_RECORDS"
            update |= _end("insufficient_data", "; ".join(check["reasons"]), code)
        elif decision == "fail":
            update |= _end(
                "error",
                "the rent data could not be read: " + "; ".join(check["reasons"]),
                "DATA_UNAVAILABLE",
            )
        return update

    # ---- draft_report ----------------------------------------------------------------------

    def draft_report(state: AgentState) -> dict[str, Any]:
        redraft = bool(state.get("draft_version"))  # a reviewed draft is in hand
        try:
            out = write_draft(state)
        except MissingRecording:
            if not (redraft and end_on_replay_gap):
                raise
            out = _end("error", "no recording for this request", "NO_RECORDING")
        code = out.get("reason_code")
        if not (redraft and code in REDRAFT_KEEPS):
            return out
        # back to review: the draft, its version and its expiry are left exactly as they were
        kept = {k: v for k, v in out.items() if k not in ("status", "reason", "reason_code")}
        return {
            **kept,
            "status": "awaiting_approval",
            "redraft_error": code,
            "draft_problems": [],
            "draft_checks": 0,
        }

    def write_draft(state: AgentState) -> dict[str, Any]:
        facts = rules.build_facts(dict(state))
        # the model writes only negotiation points, so with none to write it is not asked. With no
        # writer (public mode, AC-127) it is never asked and there is nothing to rewrite
        revisable = writer and bool(facts["negotiation_allowed"])
        written = ""
        update: dict[str, Any] = {}
        if revisable:
            problems = list(state.get("draft_problems") or [])
            prompt = prompts.draft_prompt(facts, notes=state.get("revise_notes"), problems=problems)
            reply, update = call_llm(state, prompt)
            if reply is None:
                return update
            written = rules.model_text(reply)
        matched = (state.get("comparison") or {}).get("matched") or {}
        explained = rules.explanation(facts, pooled=bool(matched.get("pooled")))
        text = f"{explained}\n\n{written}".strip()
        area = (state.get("comparison") or {}).get("area") or {}
        home = str(area.get("postcode") or area.get("name") or "") or None
        body = rules.assemble_draft(facts, text, home=home)
        listed = [str(row["area"]) for row in facts["nearby_cheaper"]]
        nearby = (state.get("nearby") or {}).get("nearby") or []
        # the writer may not point at a listed area by a suburb's name either (AC-109)
        listed += [
            str(name) for item in nearby if item.get("area") in listed
            for name in item.get("suburbs") or []
        ]  # fmt: skip
        found = rules.body_problems(
            written, listed, required=revisable, notes=state.get("revise_notes")
        ) + rules.draft_problems(body, facts)
        if found:
            checks = int(state.get("draft_checks", 0)) + 1
            if checks > MAX_DRAFT_CHECKS:
                # the problems quote the draft, so they go to the log, not into `reason`
                log.error(
                    "run %s: draft check failed twice: %s",
                    state.get("run_id"),
                    llm.redactor.scrub("; ".join(found)),
                )
                return {**update, **_end("error", DRAFT_FAILED, "DRAFT_FAILED")}
            return {**update, "draft_checks": checks, "draft_problems": found}
        # the names join only now: the check above, and the model, saw postcodes alone
        facts = rules.name_nearby(facts, nearby)
        body = rules.assemble_draft(facts, text, home=home)
        cmp = state["comparison"] or {}
        if rules.credit_state(cmp) is None:  # no report without the credit its licence needs
            log.error("run %s: no data credit for this state", state.get("run_id"))
            return {**update, **_end("error", "no data credit for this area", "DATA_UNAVAILABLE")}
        caveats = rules.caveats(dict(state))
        sources = rules.sources_lines(cmp)
        # cleaned here, before anyone reviews it: nothing may change after approval (AC-98)
        full = rules.sanitise_report(
            "\n\n".join(
                [
                    body,
                    "## Caveats\n" + "\n".join(f"- {line}" for line in caveats),
                    "## Data sources\n" + "\n".join(f"- {line}" for line in sources),
                ]
            )
        )
        since = state.get("awaiting_since") or clock().isoformat()
        return {
            **update,
            "draft": full,
            "draft_view": rules.build_view(
                facts,
                text,
                caveats,
                sources,
                home=home,
                bar=rules.range_bar(
                    state["comparison"] or {}, (state["request"] or {})["asking_weekly_rent_aud"]
                ),
            ),
            "revisable": revisable,
            "draft_version": int(state.get("draft_version", 0)) + 1,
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
        expiry = approval_expiry(state)
        if expiry is not None and clock() > expiry:  # nobody decided: not a rejection (K29)
            return {"approval": None, **_end("expired", "expired", "EXPIRED")}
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
            spent = int(state.get("revise_count", 0)) >= MAX_REVISES
            if spent or not state.get("revisable", True):
                return {"approval_error": "REVISE_LIMIT"}
            if not notes:
                return {"approval_error": "INVALID_DECISION"}
            return {
                "approval": {"decision": "revise", "notes": notes},
                "approval_error": None,
                "revise_notes": notes,
                "redraft_error": None,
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
            return _end("error", "no approval on record", "INTERNAL")
        when = rules.local_stamp(str(approval["at"]), timezone)
        stamp = rules.model_text(f"Approved by {approval['approver']} on {when}.")
        return {
            "final_report": f"{state['draft']}\n\n*{stamp}*",
            "approval_stamp": stamp,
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
        if state.get("status") in ("rejected_by_human", "expired", "error"):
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
                return _end(
                    "error", "run limit reached (LIMIT_TIME)", "LIMIT_TIME", limit_hit="LIMIT_TIME"
                )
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
                out |= _end(
                    "error", "run limit reached (LIMIT_TIME)", "LIMIT_TIME", limit_hit="LIMIT_TIME"
                )
            return out

        return run

    def guarded(
        name: str, node: Callable[[AgentState], dict[str, Any]]
    ) -> Callable[[Any], dict[str, Any]]:
        """Keep exception text out of state: LangGraph would checkpoint its repr as it stands."""

        def run(state: AgentState) -> dict[str, Any]:
            if state.get("status") == "error":  # an earlier node failed; do not build on it
                return {}
            try:
                return node(state)
            except GraphBubbleUp:  # the interrupt
                raise
            except MissingRecording:  # the terminal and the evals report it themselves
                if not end_on_replay_gap:
                    raise
                return _end("error", "no recording for this request", "NO_RECORDING")
            except Exception:  # noqa: BLE001
                log.error(
                    "run %s: node %s failed: %s",
                    state.get("run_id"),
                    name,
                    llm.redactor.scrub(traceback.format_exc()),
                )
                return _end("error", INTERNAL_ERROR, "INTERNAL")

        return run

    builder = StateGraph(AgentState)
    builder.add_node(
        "understand_request", cast(Any, guarded("understand_request", timed(understand_request)))
    )
    builder.add_node("gather_data", cast(Any, guarded("gather_data", timed(gather_data))))
    builder.add_node("check_results", cast(Any, guarded("check_results", timed(check_results))))
    builder.add_node("draft_report", cast(Any, guarded("draft_report", timed(draft_report))))
    builder.add_node("human_approval", cast(Any, guarded("human_approval", human_approval)))
    builder.add_node("final_report", cast(Any, guarded("final_report", final_report)))
    builder.add_edge(START, "understand_request")
    builder.add_conditional_edges("understand_request", after_understand)
    builder.add_edge("gather_data", "check_results")
    builder.add_conditional_edges("check_results", after_check)
    builder.add_conditional_edges("draft_report", after_draft)
    builder.add_conditional_edges("human_approval", after_approval)
    builder.add_edge("final_report", END)
    return Agent(
        builder.compile(checkpointer=checkpointer),
        llm.redactor,
        store or _InProcess(),
        inbox,
        approvers,
        clock,
    )


# ---- running a graph ----------------------------------------------------------------------


def start_run(
    agent: Agent, raw_input: str | FormRequest, *, as_of: date, run_id: str | None = None
) -> dict[str, Any]:
    """Start a run; returns the state and `awaiting_approval` details when it paused.

    The raw message goes to `agent.inbox`, not into the state, so no checkpoint ever holds it.
    """
    rid = run_id or str(uuid.uuid4())
    config = {"configurable": {"thread_id": rid}}
    with agent.store.lock(rid) as held:
        if not held:
            raise NotAwaiting(rid)
        if agent.graph.get_state(config).values:
            raise RunExists(rid)
        agent.store.started(rid)  # first, so that no checkpoint exists without its row
        return _start(agent, rid, raw_input, as_of, config)


def _start(
    agent: Agent, rid: str, raw_input: str | FormRequest, as_of: date, config: dict[str, Any]
) -> dict[str, Any]:
    if isinstance(raw_input, FormRequest):
        area = agent.redactor.scrub(raw_input.area_text)[:80]
        agent.inbox[rid] = raw_input.model_copy(update={"area_text": area})
    else:
        agent.inbox[rid] = agent.redactor.scrub(raw_input)[:RAW_INPUT_MAX]  # scrub, then cap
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
        return _settle(agent, rid, _result(agent.graph, out, config))
    except BaseException:  # including Ctrl-C: record what is left, then let it propagate
        _reconcile_after_failure(agent, rid, config)
        raise
    finally:
        agent.inbox.pop(rid, None)


def _settle(agent: Agent, run_id: str, result: dict[str, Any]) -> dict[str, Any]:
    agent.store.settled(run_id, str(result["status"]), finished=not result["awaiting"])
    return result


def _reconcile(agent: Agent, run_id: str, snapshot: Any) -> None:
    """Make the run's row match where the graph really is. Call only while holding its lock.

    A run that is neither finished nor paused at approval was cut off part-way: nothing can
    deliver to it again, so it is recorded as `error`, finally (AC-83).
    """
    if tuple(snapshot.next) == ("human_approval",):
        agent.store.settled(run_id, "awaiting_approval", finished=False)
        return
    # An empty `next` does not mean finished: `get_state` drops a node whose writes were saved
    # even if the checkpoint after it never was. Only a real end status is a finish.
    status = str(snapshot.values.get("status"))
    finished_cleanly = not snapshot.next and status in END_STATUSES
    agent.store.settled(run_id, status if finished_cleanly else "error", finished=True)


def sweep(agent: Agent, *, fatal: tuple[type[Exception], ...] = ()) -> list[str]:
    """Reconcile every unfinished run that no live caller holds; returns the ids looked at.

    For process start: a run a dead process left `running` becomes `error` (AC-88), and one
    whose approval time has passed becomes `expired` (AC-92). `fatal` errors (the store itself
    failing) are raised; anything else is that run's problem, logged and skipped.
    """
    swept = []
    for run_id in agent.store.unfinished():
        try:
            if reconcile(agent, run_id):
                expire(agent, run_id)
                swept.append(run_id)
        except fatal:  # not this run's fault: the caller must hear of it (AC-88)
            raise
        except Exception:  # noqa: BLE001  one damaged run must not keep the rest, or the API, down
            detail = agent.redactor.scrub(traceback.format_exc())
            log.error("run %s: could not be swept: %s", run_id, detail)
    return swept


def expire(agent: Agent, run_id: str) -> bool:
    """End a paused run as `expired` if its approval time has passed; True if this call did."""
    with agent.store.lock(run_id) as held:
        if not held:
            return False
        snapshot = agent.graph.get_state({"configurable": {"thread_id": run_id}})
        expiry = approval_expiry(snapshot.values)
        if tuple(snapshot.next) != ("human_approval",) or expiry is None or agent.clock() <= expiry:
            return False
        # the node checks the time before it reads the answer, so this never records a rejection
        version = snapshot.values.get("draft_version")
        _resume(agent, run_id, {"decision": "reject"}, "", version)
    return True


def reconcile(agent: Agent, run_id: str) -> bool:
    """Make one run's row match its checkpoint; False if a live caller holds the run."""
    with agent.store.lock(run_id) as held:
        if held:
            config = {"configurable": {"thread_id": run_id}}
            _reconcile(agent, run_id, agent.graph.get_state(config))
    return held


def _reconcile_after_failure(agent: Agent, run_id: str, config: dict[str, Any]) -> None:
    try:
        _reconcile(agent, run_id, agent.graph.get_state(config))
    except Exception:  # noqa: BLE001  the first failure is the one to report
        log.warning("run %s: its status could not be recorded", run_id)


def _clean_answer(answer: object, redactor: Redactor) -> dict[str, str]:
    """The only shape of a decision that reaches the graph. LangGraph checkpoints the resume value
    itself, so notes are redacted and capped here, not only inside the node (SPEC 12)."""
    given = answer if isinstance(answer, dict) else {}
    decision = given.get("decision")
    if not isinstance(decision, str) or decision not in DECISIONS:
        return {"decision": "invalid"}  # never {} or None: LangGraph mishandles those resumes
    if decision != "revise":
        return {"decision": decision}
    # redact before cutting (a cut key no longer matches), and again after the clean-up
    raw = redactor.scrub(str(given.get("notes") or ""))
    return {"decision": decision, "notes": redactor.scrub(clean_label(raw, len(raw)))[:NOTES_MAX]}


def resume_run(
    agent: Agent,
    run_id: str,
    answer: dict[str, Any],
    *,
    approver: str = "",
    draft_version: int | None = None,
) -> dict[str, Any]:
    """Deliver a decision. `approver` comes from the trusted caller (terminal, or the API's
    authenticated identity), never from `answer`. Raises `NotAwaiting` for a run that is not
    paused at approval, or that another caller is working on."""
    with agent.store.lock(run_id) as held:
        if not held:
            raise NotAwaiting(run_id)
        cleaned = _clean_answer(answer, agent.redactor)
        return _resume(agent, run_id, cleaned, approver, draft_version)


def _resume(
    agent: Agent, run_id: str, answer: dict[str, str], approver: str, draft_version: int | None
) -> dict[str, Any]:
    config = {"configurable": {"thread_id": run_id}}
    snapshot = agent.graph.get_state(config)
    if tuple(snapshot.next) != ("human_approval",):
        _reconcile(agent, run_id, snapshot)  # a killed process leaves a stale row behind
        raise NotAwaiting(run_id)
    # checked under the lock: nobody can redraft between this and the delivery
    needs_version = not isinstance(agent.store, _InProcess)
    if draft_version != snapshot.values.get("draft_version") and (
        needs_version or draft_version is not None
    ):
        raise StaleDraft(run_id)
    if answer["decision"] == "revise":
        agent.store.settled(run_id, "running", finished=False)  # so a dead redraft is found
    agent.approvers[run_id] = approver
    try:
        out = agent.graph.invoke(Command(resume=answer), config)
        return _settle(agent, run_id, _result(agent.graph, out, config))
    except BaseException:
        _reconcile_after_failure(agent, run_id, config)
        raise
    finally:
        agent.approvers.pop(run_id, None)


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

"""Eval harness, not shipped with the package (SPEC 10, AC-77, ADR-0015): run one task through the
real graph.

The data comes from per-task synthetic tool-result fixtures (`FixtureTools`), not a database, so a
run needs no network, MCP process or secret. The human's answers come from the task's `human`
script and go through the same `resume_run` entry point as a real approver; there is no
auto-approve switch in the graph.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from fairrent.agent import graph as agent_graph
from fairrent.agent.llm import LLMClient

EVAL_APPROVER = "eval-runner"
MAX_STEPS = 10  # a human script is short; a loop must end


class FixtureTools:
    """Serves recorded synthetic tool results and logs every call (name, args)."""

    def __init__(self, fixture: dict[str, Any]) -> None:
        self._fixture = fixture
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._seen: dict[str, int] = {}

    def call(self, name: str, args: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        self.calls.append((name, dict(args)))
        index = self._seen.get(name, 0)
        self._seen[name] = index + 1
        value = self._fixture.get(name)
        if value is None:
            return _no_fixture()
        if name == "rent_stats":
            by_area = value
            found = by_area.get(str(args.get("area")), by_area.get("*"))
            return dict(found) if isinstance(found, dict) else _no_fixture()
        if isinstance(value, list):
            return dict(value[min(index, len(value) - 1)])
        return dict(value)


def _no_fixture() -> dict[str, Any]:
    return {"error": {"code": "INTERNAL", "message": "no fixture", "retryable": False}}


TASK_ID = re.compile(r"E[0-9]{1,3}")


def load_fixture(snapshot: Path, task_id: str) -> dict[str, Any]:
    """The fixture for a task id (`E<n>` only, so an id can never name another path)."""
    if not TASK_ID.fullmatch(task_id):
        raise ValueError("task id must look like E12")
    path = snapshot / f"{task_id}.json"
    if not path.resolve().is_relative_to(snapshot.resolve()) or not path.is_file():
        return {}
    data = json.loads(path.read_text())
    return data if isinstance(data, dict) else {}


def _answer(step: str) -> dict[str, Any]:
    if step.startswith("revise:"):
        return {"decision": "revise", "notes": step.split(":", 1)[1]}
    return {"decision": step}


# After one of these no further model call can succeed, so the whole run stops (AC-32). The
# graph catches the errors itself, so they are read from its result.
BUDGET_UNREADABLE = "MODEL_BUDGET_UNREADABLE"
STOP_CODES = frozenset({"MODEL_QUOTA", "MODEL_RATE_LIMITED", BUDGET_UNREADABLE})


def stop_code(result: dict[str, Any]) -> str | None:
    """The quota or limit that stopped this task, at any step, or None."""
    seen = [
        result.get("reason_code"),
        result.get("redraft_error"),  # a time limit crossed after it replaces the status
        *(result.get("redraft_errors") or []),
    ]
    if result.get("provider_refused"):
        seen.append("MODEL_RATE_LIMITED")
    return next((str(code) for code in seen if code in STOP_CODES), None)


def run_task(
    task: dict[str, Any], client: LLMClient, fixture: dict[str, Any], as_of: date
) -> dict[str, Any]:
    """Drive the graph for one task; return the final state plus what the judges need."""
    tools = FixtureTools(fixture)
    agent = agent_graph.build_graph(client, tools, checkpointer=InMemorySaver())
    run_id = f"eval-{task['id']}"
    result = agent_graph.start_run(agent, str(task["input"]), as_of=as_of, run_id=run_id)
    at_first_pause = len(tools.calls) if result.get("awaiting") else None
    steps = list(task.get("human") or [])
    # a failed redraft keeps the old draft and can then be approved, so each step is recorded
    redraft_errors: list[str] = []
    for _ in range(MAX_STEPS):
        if not result.get("awaiting") or not steps or client.unanswered_429:
            break
        result = agent_graph.resume_run(
            agent, run_id, _answer(steps.pop(0)), approver=EVAL_APPROVER
        )
        code = result.get("redraft_error")
        if code and result.get("approval_error") is None and result.get("awaiting"):
            redraft_errors.append(str(code))
            if code in STOP_CODES:
                break  # the next scripted step would call the model again
    result["redraft_errors"] = redraft_errors
    result["tool_calls"] = [name for name, _args in tools.calls]
    result["tool_args"] = [args for _name, args in tools.calls]
    result["calls_at_first_pause"] = at_first_pause
    result["provider_refused"] = client.unanswered_429
    result["first_reply"] = client.replies[0] if client.replies else ""
    result["unused_human_steps"] = len(steps)
    return result

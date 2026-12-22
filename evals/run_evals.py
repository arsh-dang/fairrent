"""Eval runner. Replay by default (zero LLM calls); real calls need --live.

    uv run python evals/run_evals.py --provider gemini --model <MODEL_ID>           # replay
    uv run python evals/run_evals.py --provider gemini --model <MODEL_ID> --live  # real

--live is throttled by the call budget (default 12 RPM, 480 calls/day, per project and per model,
daily reset at midnight Pacific) and records every response so later runs can use --replay.
There is no default model: pass the exact ID you confirmed with scripts/list_models.py.
Synthetic data only. Each task runs through the real graph against the tool-result fixtures in
evals/snapshot/ (no database, network or secret needed for --replay). Victoria tasks are reported as
skipped_not_built, never as passes. The README row is printed, never written (AC-78).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evals"))

from harness import BUDGET_UNREADABLE, load_fixture, run_task, stop_code  # noqa: E402
from judges import info, judge  # noqa: E402

from fairrent.agent.budget import (  # noqa: E402
    BudgetStateError,
    CallBudget,
    DailyQuotaExceeded,
    Limits,
    RateLimitTimeout,
)
from fairrent.agent.llm import (  # noqa: E402
    UNMETERED,
    LLMClient,
    LLMError,
    MissingRecording,
    make_langchain_backend,
)
from fairrent.agent.replay import (  # noqa: E402
    RecordingBackend,
    ReplayBackend,
    recordings_path,
)
from fairrent.redact import (  # noqa: E402
    Redactor,
    forbidden_debug_settings,
    install_logging_redaction,
)

PROVIDER_KEYS = {"gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "ollama": None}
SNAPSHOT = ROOT / "evals" / "snapshot"


def load_tasks(path: Path, only: set[str] | None = None) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = json.loads(path.read_text())["tasks"]
    return [t for t in tasks if only is None or t["id"] in only]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=sorted(PROVIDER_KEYS), default="gemini")
    parser.add_argument("--model", default="", help="exact model ID (no default)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", action="store_true", help="use recorded responses (default)")
    mode.add_argument("--live", action="store_true", help="make real, throttled, recorded calls")
    parser.add_argument("--tasks", type=Path, default=ROOT / "evals" / "tasks.json")
    parser.add_argument("--recordings", type=Path, default=ROOT / "evals" / "recordings")
    parser.add_argument("--budget-file", type=Path, default=ROOT / ".fairrent" / "llm_budget.json")
    parser.add_argument("--only", default="", help="comma-separated task IDs, e.g. E1,E9")
    parser.add_argument("--tier", default="free", help="tier label for the README row")
    parser.add_argument("--rpm", type=int, default=Limits().rpm)
    parser.add_argument("--daily-cap", type=int, default=Limits().daily_cap)
    return parser.parse_args(argv)


def client_factory(
    args: argparse.Namespace, env: Mapping[str, str], redactor: Redactor
) -> Callable[[], LLMClient]:
    """One new client per task (the backoff total and limits are per run), one shared budget."""
    if not args.model:
        raise SystemExit(
            "--model is required: there is no default model ID. "
            "Run scripts/list_models.py and pass the exact ID."
        )
    path = recordings_path(args.recordings, args.provider, args.model)
    if not args.live:
        return lambda: LLMClient(
            ReplayBackend(path, args.provider, args.model),
            args.model,
            redactor,
            UNMETERED,
            keep_replies=True,
        )
    banned = forbidden_debug_settings(env)
    if banned:
        raise SystemExit(
            f"--live refuses to run with debug/tracing settings on: {', '.join(banned)}."
        )
    tasks_dir = (ROOT / "evals").resolve()
    if not Path(args.tasks).resolve().is_relative_to(tasks_dir):
        raise SystemExit("--live only accepts task files under evals/ (synthetic data only).")
    if args.provider != "gemini" or args.tier != "free":
        raise SystemExit("--live runs only the free gemini tier until prices are supplied (K20).")
    install_logging_redaction(redactor)
    key_name = PROVIDER_KEYS[args.provider]
    if key_name and not env.get(key_name, "").strip():
        raise SystemExit(f"--live needs {key_name} in the environment.")
    inner = make_langchain_backend(args.provider, args.model, env, redactor)
    budget = CallBudget(
        args.budget_file,
        Limits(min(args.rpm, Limits().rpm), min(args.daily_cap, Limits().daily_cap)),
    )

    def make() -> LLMClient:
        backend = RecordingBackend(inner, path, args.provider, args.model, redactor)
        return LLMClient(backend, args.model, redactor, budget, keep_replies=True)

    return make


def readme_row(args: argparse.Namespace, results: list[dict[str, Any]], today: date) -> str:
    """One row per provider (AC-28). Printed for the user to review; never written to a file."""
    ran = [r for r in results if r["outcome"] not in ("skipped_not_built",)]
    skipped = len(results) - len(ran)
    passed = sum(1 for r in ran if r["outcome"] == "pass")
    guard = [r for r in ran if r["id"] in {f"E{i}" for i in range(23, 31)}]
    guard_pass = sum(1 for r in guard if r["outcome"] == "pass")
    unfinished = ("incomplete", "not_run", "no_recording", "error")
    stopped = [r for r in ran if r["outcome"] in unfinished]
    status = "complete" if not stopped else f"incomplete ({len(ran) - len(stopped)}/{len(ran)} run)"
    calls = [r["llm_calls"] for r in ran if r.get("llm_calls") is not None]
    secs = [r["seconds"] for r in ran if r.get("seconds") is not None]
    tokens = sum(r.get("tokens_total", 0) for r in ran)
    avg_calls = f"{sum(calls) / len(calls):.1f}" if calls else "n/a"
    avg_secs = f"{sum(secs) / len(secs):.1f}s" if secs else "n/a"
    return (
        f"| {today.isoformat()} | {args.provider} | {args.model} | {args.tier} | "
        f"{passed}/{len(ran)} passed, {skipped} skipped: Victoria pending | "
        f"E23-E30 {guard_pass}/{len(guard)} | {avg_calls} | {avg_secs} | "
        f"{tokens if tokens else 'not reported'} | "
        f"{'$0 (free tier)' if args.tier == 'free' else 'see run'} | {status} |"
    )


def run(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    only = {i.strip() for i in args.only.split(",") if i.strip()} or None
    doc = json.loads(args.tasks.read_text())
    tasks = load_tasks(args.tasks, only)
    bad = [str(t.get("id")) for t in tasks if not re.fullmatch(r"E[0-9]{1,3}", str(t.get("id")))]
    if bad:
        raise SystemExit(f"bad task id(s): {bad}")
    as_of = date.fromisoformat(str(doc["as_of"]))
    mode = "live" if args.live else "replay"
    redactor = Redactor.from_env(env)
    make_client = client_factory(args, env, redactor)
    results: list[dict[str, Any]] = []
    attempts = live_calls = 0
    status = 0
    halted = False  # a quota stop or an unreadable budget: no further model call
    for task in tasks:
        row: dict[str, Any] = {"id": task["id"]}
        if task.get("needs") == "victoria":
            results.append({**row, "outcome": "skipped_not_built", "reason": "Victoria pending"})
            continue
        if halted:
            results.append({**row, "outcome": "not_run", "reason": "the run stopped earlier"})
            continue
        client = make_client()
        started = time.monotonic()
        try:
            rec = run_task(task, client, load_fixture(SNAPSHOT, task["id"]), as_of)
            code = stop_code(rec)
            failures = [] if code else judge(task, rec)
            outcome = "fail" if failures else "pass"
            if code == BUDGET_UNREADABLE:
                outcome, status, halted = "error", 6, True
            elif code:
                outcome, status, halted = "incomplete", max(status, 4), True
            row |= {
                "outcome": outcome,
                "reason": code,
                "failures": failures,
                "status": rec.get("status"),
                "limit_hit": rec.get("limit_hit"),
                "llm_calls": rec.get("llm_calls"),
                "tokens_total": rec.get("tokens_total", 0),
            }
            notes = info(task, rec)
            if notes:
                row["info"] = notes
            status = status or (1 if failures else 0)
        except (DailyQuotaExceeded, RateLimitTimeout) as exc:
            row |= {"outcome": "incomplete", "reason": str(exc)}
            status, halted = max(status, 4), True
        except MissingRecording as exc:
            row |= {"outcome": "no_recording", "reason": str(exc)}
            status = status or 5
        except LLMError as exc:
            row |= {"outcome": "error", "reason": str(exc)}
            status = status or 1
        except BudgetStateError as exc:
            row |= {"outcome": "error", "reason": str(exc)}
            status, halted = 6, True
        except Exception as exc:  # noqa: BLE001  one task's crash must not lose the other results
            row |= {"outcome": "error", "reason": f"unexpected {type(exc).__name__}"}
            status = status or 1
        row["seconds"] = round(time.monotonic() - started, 2)
        attempts += client.calls
        live_calls += client.live_calls
        results.append(row)
    counts: dict[str, int] = {}
    for r in results:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    summary = {
        "provider": args.provider,
        "model": args.model,
        "mode": mode,
        "tasks_total": len(tasks),
        "counts": counts,
        "attempts": attempts,
        "live_calls": live_calls,
        "results": results,
    }
    print(json.dumps(redactor.scrub_obj(summary), indent=1))
    print("README row (review it; the skill pastes it, nothing is written here):")
    print(redactor.scrub(readme_row(args, results, date.today())))
    return status


def main(argv: list[str] | None = None) -> int:
    return run(parse_args(argv), os.environ)


if __name__ == "__main__":
    raise SystemExit(main())

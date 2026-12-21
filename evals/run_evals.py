"""Eval runner. Replay by default (zero LLM calls); real calls need --live.

    uv run python evals/run_evals.py --provider gemini --model <MODEL_ID>           # replay
    uv run python evals/run_evals.py --provider gemini --model <MODEL_ID> --live  # real

--live is throttled by the call budget (default 12 RPM, 480 calls/day, per project and per model,
daily reset at midnight Pacific) and records every response so later runs can use --replay.
There is no default model: pass the exact ID you confirmed with scripts/list_models.py.
Synthetic data only. The agent graph does not exist yet, so a run stops with a clear message.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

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
RunTask = Callable[[dict[str, Any], LLMClient], dict[str, Any]]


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
    parser.add_argument("--rpm", type=int, default=Limits().rpm)
    parser.add_argument("--daily-cap", type=int, default=Limits().daily_cap)
    return parser.parse_args(argv)


def build_client(args: argparse.Namespace, env: Mapping[str, str], redactor: Redactor) -> LLMClient:
    if not args.model:
        raise SystemExit(
            "--model is required: there is no default model ID. "
            "Run scripts/list_models.py and pass the exact ID."
        )
    path = recordings_path(args.recordings, args.provider, args.model)
    if args.live:
        banned = forbidden_debug_settings(env)
        if banned:
            raise SystemExit(
                f"--live refuses to run with debug/tracing settings on: {', '.join(banned)}."
            )
        tasks_dir = (ROOT / "evals").resolve()
        if not Path(args.tasks).resolve().is_relative_to(tasks_dir):
            raise SystemExit("--live only accepts task files under evals/ (synthetic data only).")
        install_logging_redaction(redactor)
        key_name = PROVIDER_KEYS[args.provider]
        if key_name and not env.get(key_name, "").strip():
            raise SystemExit(f"--live needs {key_name} in the environment.")
        inner = make_langchain_backend(args.provider, args.model, env, redactor)
        backend = RecordingBackend(inner, path, args.provider, args.model, redactor)
        budget = CallBudget(args.budget_file, Limits(args.rpm, args.daily_cap))
        return LLMClient(backend, args.model, redactor, budget)
    return LLMClient(
        ReplayBackend(path, args.provider, args.model), args.model, redactor, UNMETERED
    )


def run(args: argparse.Namespace, env: Mapping[str, str], run_task: RunTask | None) -> int:
    only = {i.strip() for i in args.only.split(",") if i.strip()} or None
    tasks = load_tasks(args.tasks, only)
    mode = "live" if args.live else "replay"
    if run_task is None:
        print(
            f"{len(tasks)} tasks loaded ({mode}, {args.provider}). The agent graph is not built "
            "yet, so nothing was run.",
            file=sys.stderr,
        )
        return 3
    redactor = Redactor.from_env(env)
    client = build_client(args, env, redactor)
    results: list[dict[str, Any]] = []
    status = 0
    for task in tasks:
        try:
            results.append({"id": task["id"], **run_task(task, client)})
        except (DailyQuotaExceeded, RateLimitTimeout) as exc:
            results.append({"id": task["id"], "status": "incomplete", "reason": str(exc)})
            status = 4  # quota-stopped: reported as incomplete, never as a pass
            break
        except MissingRecording as exc:
            results.append({"id": task["id"], "status": "no_recording", "reason": str(exc)})
            status = 5
        except LLMError as exc:
            results.append({"id": task["id"], "status": "error", "reason": str(exc)})
            status = status or 1
        except BudgetStateError as exc:
            results.append({"id": task["id"], "status": "error", "reason": str(exc)})
            status = 6
            break
    summary = {
        "provider": args.provider,
        "model": args.model,
        "mode": mode,
        "tasks_run": len(results),
        "tasks_total": len(tasks),
        "completions": client.calls,
        "live_calls": client.live_calls,
        "results": results,
    }
    print(json.dumps(redactor.scrub_obj(summary), indent=1))
    return status


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        from fairrent.agent.runner import run_task  # type: ignore[import-not-found,unused-ignore]
    except ModuleNotFoundError as exc:
        if exc.name != "fairrent.agent.runner":
            raise  # a real missing dependency, not "graph not built"
        run_task = None
    return run(args, os.environ, run_task)


if __name__ == "__main__":
    raise SystemExit(main())

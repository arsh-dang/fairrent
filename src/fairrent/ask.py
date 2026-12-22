"""`fairrent ask`: run the agent on one request and take the human decision at the terminal.

The run pauses at the approval step (SPEC 3, ADR-0005); nothing is final until a person answers
here. Replay is the default and makes no model calls; `--live` makes real, throttled, recorded
calls. The free tier is for synthetic requests only, so it needs `--synthetic`.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import IO, Any, cast

from langgraph.checkpoint.memory import InMemorySaver

from fairrent import dbconfig
from fairrent.agent import graph as agent_graph
from fairrent.agent import rules
from fairrent.agent.budget import CallBudget, Limits
from fairrent.agent.llm import UNMETERED, LLMClient, MissingRecording, make_langchain_backend
from fairrent.agent.replay import RecordingBackend, ReplayBackend, recordings_path
from fairrent.agent.tools import McpTools, Tools
from fairrent.config import Config, ConfigError, load_config
from fairrent.redact import Redactor, forbidden_debug_settings

EXIT_OK = 0
EXIT_REJECTED_BY_HUMAN = 10
EXIT_NO_REPORT = 11  # rejected request, needs clarification, or insufficient data
EXIT_ERROR = 12
EXIT_CONFIG = 2
DEFAULT_RECORDINGS = Path("evals/recordings")
DEFAULT_BUDGET = Path(".fairrent/llm_budget.json")
MAX_ANSWERS = 20  # a terminal loop must end
DEFAULT_LOG = Path(".fairrent/fairrent.log")
LOG_MAX_BYTES = 1_000_000  # one backup is kept, so error detail cannot pile up


class _PrivateLog(RotatingFileHandler):
    """A log only its owner can read, created only when something is written to it."""

    def _open(self) -> IO[str]:  # type: ignore[override]
        Path(self.baseFilename).parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
        fd = os.open(self.baseFilename, flags, 0o600)
        os.fchmod(fd, 0o600)  # also when the file was already there
        return cast(IO[str], os.fdopen(fd, "a", encoding="utf-8", errors="backslashreplace"))

    def handleError(self, record: logging.LogRecord) -> None:
        # the stdlib version prints the record and the exception chain to the terminal
        print("could not write the error log", file=sys.stderr)


@contextmanager
def error_detail_to(path: Path, *names: str) -> Iterator[None]:
    """Send these loggers' error detail to the log file, not the terminal (AC-85)."""
    loggers = [logging.getLogger(name) for name in names]
    handler = _PrivateLog(path, maxBytes=LOG_MAX_BYTES, backupCount=1, delay=True)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    before = [logger.propagate for logger in loggers]
    for logger in loggers:
        logger.addHandler(handler)
        logger.propagate = False
    try:
        yield
    finally:
        for logger, propagate in zip(loggers, before, strict=True):
            logger.removeHandler(handler)
            logger.propagate = propagate
        handler.close()


def stdio_tools(env: Mapping[str, str]) -> Tools:
    """The MCP data server as a child process that sees only its own database settings."""
    from fastmcp.client.transports import StdioTransport

    child = {k: v for k, v in env.items() if k in dbconfig.TOOLS_ENV}
    child["PATH"] = "/usr/bin:/bin"
    return McpTools(
        StdioTransport(command=sys.executable, args=["-m", "fairrent.mcp.server"], env=child)
    )


def build_client(
    cfg: Config,
    env: Mapping[str, str],
    redactor: Redactor,
    *,
    live: bool,
    recordings: Path,
    budget_file: Path,
) -> LLMClient:
    path = recordings_path(recordings, cfg.provider, cfg.model)
    if not live:
        return LLMClient(
            ReplayBackend(path, cfg.provider, cfg.model), cfg.model, redactor, UNMETERED
        )
    inner = make_langchain_backend(
        cfg.provider, cfg.model, env, redactor, ollama_base_url=cfg.ollama_base_url
    )
    backend = RecordingBackend(inner, path, cfg.provider, cfg.model, redactor)
    return LLMClient(backend, cfg.model, redactor, CallBudget(budget_file, Limits()))


def run_summary(client: LLMClient, seconds: float) -> str:
    """One line: calls, tokens as the provider reported them (never estimated), and time."""
    if client.calls_with_usage == 0:
        tokens = "tokens: not reported"
    else:
        tokens = (
            f"tokens: in {client.tokens_in}, out {client.tokens_out}, total {client.tokens_total}"
        )
        if client.calls_with_usage < client.calls:
            tokens += f" ({client.calls_with_usage} of {client.calls} calls reported)"
    return (
        f"run: {client.calls} LLM calls ({client.live_calls} live), {tokens}, took {seconds:.1f}s"
    )


def _decide(
    result: dict[str, Any],
    approver: str | None,
    ask: Callable[[str], str],
    say: Callable[[str], None],
) -> tuple[dict[str, Any], str]:
    """The person's answer and, separately, who they are (the trusted channel, not the answer)."""
    say("\n" + str(result["draft"]) + "\n")
    facts = rules.facts_line(result)
    if facts:
        say(facts + "\n")
    if result.get("approval_error"):
        say(f"(last answer refused: {result['approval_error']})")
    if result.get("redraft_error"):
        say(f"(the redraft failed: {result['redraft_error']}; this draft is unchanged)")
    options = "approve / revise / reject" if result.get("revisable", True) else "approve / reject"
    choice = ask(f"Decision [{options}]: ").strip().lower()
    if choice == "approve":
        return {"decision": "approve"}, approver or ask("Approver name: ").strip()
    if choice == "revise":
        return {"decision": "revise", "notes": ask("What should change? ")}, ""
    if choice == "reject":
        return {"decision": "reject"}, ""
    return {"decision": "invalid"}, ""


def run_ask(
    text: str,
    env: Mapping[str, str],
    *,
    live: bool = False,
    synthetic: bool = False,
    approver: str | None = None,
    as_of: date | None = None,
    recordings: Path = DEFAULT_RECORDINGS,
    budget_file: Path = DEFAULT_BUDGET,
    log_file: Path = DEFAULT_LOG,
    tools: Tools | None = None,
    ask: Callable[[str], str] = input,
    say: Callable[[str], None] = print,
    err: Callable[[str], None] = lambda s: print(s, file=sys.stderr),
) -> int:
    try:
        cfg = load_config(env)
        redactor = Redactor.from_env(env)
    except (ConfigError, ValueError) as exc:
        err(f"config error: {exc}")
        return EXIT_CONFIG
    if cfg.tier == "free" and not synthetic:
        err("the free tier is for synthetic requests only: pass --synthetic to confirm this one is")
        return EXIT_CONFIG
    if live and forbidden_debug_settings(env):
        err("--live refuses to run with debug or tracing settings on")
        return EXIT_CONFIG
    client = build_client(
        cfg, env, redactor, live=live, recordings=recordings, budget_file=budget_file
    )
    graph = agent_graph.build_graph(
        client,
        tools if tools is not None else stdio_tools(env),
        checkpointer=InMemorySaver(),
        timezone=cfg.timezone,
    )
    started = time.monotonic()
    try:
        try:
            with error_detail_to(log_file, agent_graph.__name__):
                result = agent_graph.start_run(graph, text, as_of=as_of or date.today())
                for _ in range(MAX_ANSWERS):
                    if not result["awaiting"]:
                        break
                    answer, who = _decide(result, approver, ask, say)
                    result = agent_graph.resume_run(
                        graph,
                        result["run_id"],
                        answer,
                        approver=who,
                        draft_version=result["draft_version"],
                    )
        except MissingRecording as exc:
            err(redactor.scrub(str(exc)))
            return EXIT_ERROR
        except EOFError:
            err("input ended before a decision was given; nothing was approved")
            return EXIT_ERROR
        status = result["status"]
        if status == "approved":
            # the report was shown once, before the decision; print only what approval added
            say("\n*" + str(result["approval_stamp"]) + "*")
            return EXIT_OK
        reason = str(result.get("reason") or "")
        err(redactor.scrub(f"{status}: {reason} {result.get('missing') or ''}"))
        logged = (
            agent_graph.MODEL_UNAVAILABLE,
            agent_graph.INTERNAL_ERROR,
            agent_graph.DRAFT_FAILED,
        )
        # a provider's limit is logged too; the same words from the local budget are not
        provider = tuple(f"({name})" for name in agent_graph.PROVIDER_LIMITS)
        if status == "error" and (reason.startswith(logged) or reason.endswith(provider)):
            err(f"details in the log: {log_file}")
        if status == "rejected_by_human":
            return EXIT_REJECTED_BY_HUMAN
        if status in ("rejected_request", "needs_clarification", "insufficient_data", "expired"):
            return EXIT_NO_REPORT
        return EXIT_ERROR
    finally:  # every exit path, including an unexpected error (SPEC AC-68)
        err(run_summary(client, time.monotonic() - started))

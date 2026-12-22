"""LLMClient: the only place LLM calls happen (ADR-0007, SPEC section 12).

The call gate: budget (RPM and daily cap) on every attempt, 429 retry with bounded backoff,
error scrubbing, attempt counting, reply-content normalisation and token totals. Structured
output and pricing come later.
Library-level retries are turned off in the backends so every real attempt goes through the gate.
The backend is injected, so tests and --replay never touch the network or LangChain.
One client per run: the backoff total and the deadline are per run (SPEC section 12).
"""

from __future__ import annotations

import importlib
import math
import random
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

from fairrent.agent.budget import CallBudget
from fairrent.agent.limits import (
    GUARD_OUTPUT_RESERVE,
    Allowance,
    CallReport,
    Price,
    estimate_prompt_tokens,
)
from fairrent.config import Config
from fairrent.redact import Redactor, normalise_secret

Backend = Callable[[str], str]
CALL_TIMEOUT_S = 30
MAX_KEPT_REPLIES = 20  # the eval-only `replies` list is capped
MAX_REPORTED_TOKENS = 10**9  # a larger count is not believed (also keeps the totals printable)


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    total_tokens: int


def normalise_content(content: Any) -> str:
    """The text of a provider reply (SPEC 12, DECISION K11): a string, or the `text` of every
    `type: text` part joined in order. Other parts (thinking, images) and every `extras` or
    signature field are dropped here, so they can never reach a log or a recording."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    texts: list[str] = []
    for part in content:
        if isinstance(part, str):
            texts.append(part)
        elif isinstance(part, dict) and part.get("type") == "text":
            text = part.get("text")
            if isinstance(text, str):
                texts.append(text)
    return "".join(texts)


def read_usage(reply: Any) -> Usage | None:
    """Token counts from `usage_metadata`, or None unless all three are non-negative integers."""
    raw = getattr(reply, "usage_metadata", None)
    if not isinstance(raw, dict):
        return None
    found: list[int] = []
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        value = raw.get(key)
        if type(value) is not int or not 0 <= value <= MAX_REPORTED_TOKENS:
            return None
        found.append(value)
    return Usage(found[0], found[1], found[2])


class LangChainBackend:
    """Calls a LangChain chat model; returns clean text and keeps the call's `last_usage`."""

    def __init__(self, chat: Any) -> None:
        self._chat = chat
        self.last_usage: Usage | None = None

    def __call__(self, prompt: str) -> str:
        self.last_usage = None
        reply = self._chat.invoke(prompt)
        self.last_usage = read_usage(reply)
        return normalise_content(reply.content)


class MissingRecording(Exception):
    """Replay mode found no recording for a prompt. It never falls back to a live call."""


class LLMError(Exception):
    """A failed LLM call. The message has been scrubbed of secrets; no cause is chained."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class Unmetered:
    """Explicit marker: no call budget. Only for replay backends, which never call a model."""


UNMETERED = Unmetered()


class ErrorKind(Enum):
    RATE_PER_MINUTE = "rate_per_minute"
    QUOTA_DAILY = "quota_daily"
    OTHER = "other"


@dataclass(frozen=True)
class Classification:
    kind: ErrorKind
    retry_after_s: float | None = None


Classifier = Callable[[Exception], Classification]

_RATE_LIMITED = re.compile(r"\b429\b|RESOURCE_EXHAUSTED|rate[ _-]?limit|too many requests", re.I)
_DAILY = re.compile(r"per[ _-]?day|daily", re.I)
_HINT = re.compile(r"retry (?:in|after)\s*([0-9]+(?:\.[0-9]+)?)\s*s", re.I)


def _status(exc: Exception) -> int | None:
    for owner in (exc, getattr(exc, "response", None)):
        for attr in ("status_code", "code", "http_status"):
            value = getattr(owner, attr, None)
            if type(value) is int:
                return value
    return None


def _hint(exc: Exception, text: str) -> float | None:
    value: Any = getattr(exc, "retry_after", None)
    if type(value) not in (int, float):
        match = _HINT.search(text)
        value = match.group(1) if match else None
    try:
        hint = float(value) if value is not None else None
    except (OverflowError, ValueError):
        return None
    if hint is None or not math.isfinite(hint) or hint <= 0:
        return None
    return hint


def classify_error(exc: Exception) -> Classification:
    """Heuristic 429 classifier shared by all providers.

    UNVERIFIED against real Gemini, Anthropic or Ollama error bodies (SPEC open question 9): it
    reads an integer status attribute and the message text. An explicit non-429 status wins. An
    unclassifiable 429 is treated as per-minute, so it is retried within bounds and then fails.
    """
    status = _status(exc)
    text = str(exc)
    if (status is not None and status != 429) or (
        status is None and not _RATE_LIMITED.search(text)
    ):
        return Classification(ErrorKind.OTHER)
    kind = ErrorKind.QUOTA_DAILY if _DAILY.search(text) else ErrorKind.RATE_PER_MINUTE
    return Classification(kind, _hint(exc, text))


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay_s: float = 2.0
    max_total_backoff_s: float = 30.0


class LLMClient:
    @property
    def redactor(self) -> Redactor:
        return self._redactor

    def __init__(
        self,
        backend: Backend,
        model: str,
        redactor: Redactor,
        budget: CallBudget | Unmetered,
        *,
        classify: Classifier = classify_error,
        policy: RetryPolicy = RetryPolicy(),  # noqa: B008  (frozen dataclass)
        sleep: Callable[[float], None] = time.sleep,
        rng: Callable[[], float] = random.random,
        clock: Callable[[], float] = time.monotonic,
        deadline: float | None = None,
        price: Price | None = None,
        keep_replies: bool = False,
    ) -> None:
        self._backend = backend
        self.model = model
        self._redactor = redactor
        self._budget = budget
        self._classify = classify
        self._policy = policy
        self._sleep = sleep
        self._rng = rng
        self._clock = clock
        self._deadline = deadline  # on `clock`'s timeline; run wall-clock limit
        self._price = price  # None = free tier, cost 0
        self.last_report = CallReport()  # what the latest `complete` call used (AC-20)
        self.replies: list[str] = []  # replies in order; kept only for eval judging
        self._keep_replies = keep_replies
        self.calls = 0  # attempts made through this client (replayed or live)
        self.live_calls = 0  # attempts that were metered, so possibly real model calls
        self.unanswered_429 = False  # the provider refused and no retry has got through
        self.backoff_spent_s = 0.0
        self.tokens_in = 0  # from the provider's own usage report; replayed calls add nothing
        self.tokens_out = 0
        self.tokens_total = 0
        self.calls_with_usage = 0  # calls that reported usage (calls minus this = not reported)

    def _add_usage(self) -> None:
        usage = getattr(self._backend, "last_usage", None)
        if isinstance(usage, Usage):
            self.tokens_in += usage.input_tokens
            self.tokens_out += usage.output_tokens
            self.tokens_total += usage.total_tokens
            self.calls_with_usage += 1

    def _classified(self, exc: Exception) -> Classification:
        try:
            return self._classify(exc)
        except Exception:  # noqa: BLE001  a buggy classifier must not hide the original error
            return Classification(ErrorKind.OTHER)

    def _delay(self, attempt: int, hint: float | None) -> float:
        jitter = 0.5 + 0.5 * self._rng()  # uniform in [0.5, 1.0)
        delay = self._policy.base_delay_s * 2 ** (attempt - 1) * jitter
        return max(delay, hint) if hint is not None else delay

    def _rate_limited(self, attempts: int, why: str) -> LLMError:
        return LLMError(
            "RATE_LIMITED",
            f"the provider rate limit persisted after {attempts} attempt(s) ({why}); "
            "wait a minute and try again, or switch provider",
        )

    def _refuse(
        self, prompt: str, allowance: Allowance, tokens: int, cost: float, left: float | None
    ) -> None:
        """Raise a LIMIT_* error when the next attempt would pass a per-run limit (AC-20)."""
        if self.last_report.attempts >= allowance.calls_left:
            raise LLMError("LIMIT_CALLS", "the LLM call limit for one run was reached")
        if left is not None and not left > 0:  # fail closed on NaN
            raise LLMError("LIMIT_TIME", "the run time limit was reached")
        guess = estimate_prompt_tokens(prompt) + GUARD_OUTPUT_RESERVE
        if tokens + guess > allowance.max_tokens:
            raise LLMError("LIMIT_TOKENS", "the token limit for one run would be passed")
        if not cost < allowance.max_cost_usd or (
            self._price is not None
            and cost + self._price.cost(estimate_prompt_tokens(prompt), GUARD_OUTPUT_RESERVE)
            > allowance.max_cost_usd
        ):
            raise LLMError("LIMIT_COST", "the cost limit for one run would be passed")

    def _record(self, prompt: str, allowance: Allowance | None) -> None:
        """Add the usage of the attempt that just returned to `last_report` (and the totals)."""
        before = self.calls_with_usage
        self._add_usage()
        report = self.last_report
        usage = getattr(self._backend, "last_usage", None)
        if self.calls_with_usage > before and isinstance(usage, Usage):
            report.tokens_in += usage.input_tokens
            report.tokens_out += usage.output_tokens
            report.tokens_total += max(usage.total_tokens, usage.input_tokens + usage.output_tokens)
            tin, tout = usage.input_tokens, usage.output_tokens
        else:  # no usage reported: count the guard estimate (fail closed), never as usage
            tin = estimate_prompt_tokens(prompt)
            tout = GUARD_OUTPUT_RESERVE
            report.tokens_estimated += tin + tout
        if self._price is not None:
            report.cost_usd += self._price.cost(tin, tout)

    def complete(self, prompt: str, allowance: Allowance | None = None) -> str:
        """One reply. With an `allowance`, every attempt (retries too) is checked against the
        per-run limits first; the usage is left in `last_report`, also when this raises."""
        self.last_report = CallReport()
        started = self._clock()
        limit_at = (
            None
            if allowance is None or allowance.seconds_left is None
            else (started + allowance.seconds_left)
        )
        attempt = 0
        while True:
            attempt += 1
            if self._deadline is not None and self._clock() > self._deadline:
                raise LLMError("RUN_TIMEOUT", "the run time limit was reached before the call")
            if allowance is not None:
                report = self.last_report
                self._refuse(
                    prompt,
                    allowance,
                    allowance.tokens_used + report.tokens_total + report.tokens_estimated,
                    allowance.cost_used + report.cost_usd,
                    None if limit_at is None else limit_at - self._clock(),
                )
            if isinstance(self._budget, CallBudget):
                # Every attempt is metered. DailyQuotaExceeded / RateLimitTimeout are never retried.
                self._budget.acquire(self.model)
                # the wait for the per-minute window can be long: look at the clock again
                now = self._clock()
                if limit_at is not None and not limit_at - now > 0:
                    raise LLMError("LIMIT_TIME", "the run time limit passed during the rate wait")
                if self._deadline is not None and now > self._deadline:
                    raise LLMError("RUN_TIMEOUT", "the run time limit passed during the rate wait")
                self.live_calls += 1
            self.calls += 1
            self.last_report.attempts += 1
            try:
                text = self._backend(prompt)
                self.unanswered_429 = False
                self._record(prompt, allowance)
                if self._keep_replies and len(self.replies) < MAX_KEPT_REPLIES:
                    self.replies.append(text)
                return text
            except MissingRecording:
                raise  # a replay gap is not an LLM failure; the runner reports it
            except Exception as exc:  # noqa: BLE001
                info = self._classified(exc)
                body = self._redactor.error_body("LLM_CALL_FAILED", exc)
            # kept apart from the error raised: a 429 can end as a run limit (LIMIT_TIME, ...)
            if info.kind in (ErrorKind.QUOTA_DAILY, ErrorKind.RATE_PER_MINUTE):
                self.unanswered_429 = True
            # Raise outside the except block so no cause or context is chained (key leaks).
            if info.kind is ErrorKind.QUOTA_DAILY:
                raise LLMError(
                    "DAILY_QUOTA",
                    f"daily quota reached for {self.model}; try later or switch provider. "
                    "Provider quotas are per project and reset at midnight Pacific.",
                )
            if info.kind is not ErrorKind.RATE_PER_MINUTE:
                raise LLMError(body["code"], body["message"])
            if attempt >= self._policy.max_attempts:
                raise self._rate_limited(attempt, "attempts used up")
            delay = self._delay(attempt, info.retry_after_s)
            if limit_at is not None and self._clock() + delay > limit_at:
                raise LLMError("LIMIT_TIME", "the run time limit would pass during the backoff")
            if self.backoff_spent_s + delay > self._policy.max_total_backoff_s:
                raise self._rate_limited(attempt, "backoff budget used up")
            if self._deadline is not None and self._clock() + delay > self._deadline:
                raise self._rate_limited(attempt, "run time limit reached")
            self._sleep(delay)
            self.backoff_spent_s += delay


def make_langchain_backend(
    provider: str,
    model: str,
    env: Mapping[str, str],
    redactor: Redactor,
    ollama_base_url: str | None = None,
) -> Backend:
    """Build a real backend over LangChain chat models. UNVERIFIED: never run against a key.

    Constructor argument names (api key, max_retries, timeout) differ between package versions
    and have not been checked. Library retries are disabled (max_retries=0) and a timeout is set,
    so the budget sees every real attempt. Construction errors are scrubbed. Imports are lazy so
    offline tests never load provider packages. LangChain imports are allowed only in this file
    and tracing.py (ADR-0007).
    """
    if not model:
        raise ValueError("MODEL_NAME is required; it has no default")
    failure: LLMError | None = None
    try:
        chat: Any
        if provider == "gemini":
            module = importlib.import_module("langchain_google_genai")
            chat = module.ChatGoogleGenerativeAI(
                model=model,
                google_api_key=normalise_secret(env["GEMINI_API_KEY"]),
                # no temperature: Gemini models with fixed sampling ignore it and warn (K11)
                max_retries=0,
                timeout=CALL_TIMEOUT_S,
            )
        elif provider == "anthropic":
            module = importlib.import_module("langchain_anthropic")
            chat = module.ChatAnthropic(
                model=model,
                api_key=normalise_secret(env["ANTHROPIC_API_KEY"]),
                temperature=0,
                max_retries=0,
                timeout=CALL_TIMEOUT_S,
            )
        elif provider == "ollama":
            module = importlib.import_module("langchain_ollama")
            chat = module.ChatOllama(
                model=model,
                base_url=ollama_base_url or "http://localhost:11434",  # the validated value
                temperature=0,
                client_kwargs={"timeout": CALL_TIMEOUT_S},
            )
        else:
            raise ValueError(f"unknown provider {provider!r}")
    except Exception as exc:  # noqa: BLE001
        body = redactor.error_body("LLM_SETUP_FAILED", exc)
        failure = LLMError(body["code"], body["message"])
    if failure is not None:
        raise failure

    return LangChainBackend(chat)


def client_from_config(
    cfg: Config,
    env: Mapping[str, str],
    redactor: Redactor,
    budget: CallBudget,
    *,
    deadline: float | None,
) -> LLMClient:
    """Build the live client for ONE run (backoff total and deadline are per client).

    `deadline` is on time.monotonic()'s timeline; pass None only if the caller enforces the run
    wall clock itself. The real call path is UNVERIFIED.
    """
    backend = make_langchain_backend(
        cfg.provider, cfg.model, env, redactor, ollama_base_url=cfg.ollama_base_url
    )
    return LLMClient(backend, cfg.model, redactor, budget, deadline=deadline)

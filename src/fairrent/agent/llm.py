"""LLMClient: the only place LLM calls happen (ADR-0007, SPEC section 12).

This first version is the call gate: budget (RPM and daily cap), error scrubbing, call counting.
Provider retries with backoff, structured output, token accounting and pricing come later.
Library-level retries are turned off in the backends so every real attempt goes through the gate.
The backend is injected, so tests and --replay never touch the network or LangChain.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from typing import Any

from fairrent.agent.budget import CallBudget
from fairrent.redact import Redactor, normalise_secret

Backend = Callable[[str], str]
CALL_TIMEOUT_S = 30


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


class LLMClient:
    def __init__(
        self, backend: Backend, model: str, redactor: Redactor, budget: CallBudget | Unmetered
    ) -> None:
        self._backend = backend
        self.model = model
        self._redactor = redactor
        self._budget = budget
        self.calls = 0  # completions made through this client (replayed or live)
        self.live_calls = 0  # attempts that were metered, so possibly real model calls

    def complete(self, prompt: str) -> str:
        if isinstance(self._budget, CallBudget):
            self._budget.acquire(self.model)  # raises DailyQuotaExceeded / RateLimitTimeout
            self.live_calls += 1
        self.calls += 1
        failure: LLMError | None = None
        try:
            return self._backend(prompt)
        except MissingRecording:
            raise  # a replay gap is not an LLM failure; the runner reports it
        except Exception as exc:  # noqa: BLE001
            body = self._redactor.error_body("LLM_CALL_FAILED", exc)
            failure = LLMError(body["code"], body["message"])
        raise failure  # raised outside the except block so no cause or context is chained


def make_langchain_backend(
    provider: str, model: str, env: Mapping[str, str], redactor: Redactor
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
                temperature=0,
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
                base_url=env.get("OLLAMA_BASE_URL", "http://localhost:11434"),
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

    def backend(prompt: str) -> str:
        reply = chat.invoke(prompt)
        return str(reply.content)

    return backend

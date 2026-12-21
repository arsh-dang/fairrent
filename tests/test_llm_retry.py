"""429 handling in LLMClient (SPEC section 12, AC-25): classification, backoff, bounds, counting."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from fairrent.agent.budget import CallBudget, DailyQuotaExceeded, Limits
from fairrent.agent.llm import (
    UNMETERED,
    ErrorKind,
    LLMClient,
    LLMError,
    RetryPolicy,
    classify_error,
)
from fairrent.redact import Redactor

KEY = "AIza" + "FakeGeminiKey0123456789abcdefghijk"
MODEL = "fake-flash-lite-model"


class ProviderError(Exception):
    def __init__(self, message: str, status_code: int | None = None, **extra: Any) -> None:
        super().__init__(message)
        self.status_code = status_code
        for name, value in extra.items():
            setattr(self, name, value)


def minute_429(detail: str = "") -> ProviderError:
    return ProviderError(f"429 Too Many Requests {detail} key={KEY}", status_code=429)


class Script:
    """A backend that raises or returns scripted outcomes in order."""

    def __init__(self, *outcomes: Exception | str) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self, prompt: str) -> str:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_client(
    backend: Script,
    clock: Clock,
    *,
    budget: Any = UNMETERED,
    policy: RetryPolicy | None = None,
    deadline: float | None = None,
) -> LLMClient:
    return LLMClient(
        backend,
        MODEL,
        Redactor([KEY]),
        budget,
        policy=policy or RetryPolicy(),
        sleep=clock.sleep,
        rng=lambda: 0.0,  # jitter factor 0.5, so delays are exactly half the nominal value
        clock=clock.time,
        deadline=deadline,
    )


# ---- classification --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (ProviderError("boom", status_code=429), ErrorKind.RATE_PER_MINUTE),
        (ProviderError("RESOURCE_EXHAUSTED: slow down"), ErrorKind.RATE_PER_MINUTE),
        (ProviderError("rate limit exceeded"), ErrorKind.RATE_PER_MINUTE),
        (ProviderError("429 quota exceeded for GenerateRequestsPerDay"), ErrorKind.QUOTA_DAILY),
        (ProviderError("exceeded your daily quota", status_code=429), ErrorKind.QUOTA_DAILY),
        (ProviderError("internal error", status_code=500), ErrorKind.OTHER),
        (ValueError("bad schema"), ErrorKind.OTHER),
        (ProviderError("unauthorised", status_code=401), ErrorKind.OTHER),
    ],
)
def test_classification(exc: Exception, kind: ErrorKind) -> None:
    assert classify_error(exc).kind is kind


def test_retry_hint_is_read_from_text_and_attribute() -> None:
    assert classify_error(ProviderError("429 Please retry in 7.5s")).retry_after_s == 7.5
    assert classify_error(ProviderError("429", status_code=429, retry_after=3)).retry_after_s == 3
    assert classify_error(ProviderError("429", status_code=429)).retry_after_s is None
    assert (
        classify_error(ProviderError("429", status_code=429, retry_after=-4)).retry_after_s is None
    )


# ---- retry behaviour -------------------------------------------------------------------------


def test_one_429_then_success_retries_after_a_short_wait() -> None:
    clock, backend = Clock(), Script(minute_429(), "ok")
    client = make_client(backend, clock)
    assert client.complete("p") == "ok"
    assert backend.calls == 2 and client.calls == 2
    assert clock.slept == [1.0]  # 2 s * 2**0 * jitter 0.5


def test_backoff_grows_exponentially() -> None:
    clock, backend = Clock(), Script(minute_429(), minute_429(), "ok")
    make_client(backend, clock).complete("p")
    assert clock.slept == [1.0, 2.0]


def test_gives_up_after_three_attempts_with_a_clear_message() -> None:
    clock, backend = Clock(), Script(minute_429(), minute_429(), minute_429())
    client = make_client(backend, clock)
    with pytest.raises(LLMError) as info:
        client.complete("p")
    assert info.value.code == "RATE_LIMITED"
    assert backend.calls == 3 and len(clock.slept) == 2
    assert KEY not in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_total_backoff_cap_stops_waiting() -> None:
    clock, backend = Clock(), Script(minute_429(), minute_429(), "never reached")
    client = make_client(backend, clock, policy=RetryPolicy(max_total_backoff_s=2.5))
    with pytest.raises(LLMError, match="RATE_LIMITED"):
        client.complete("p")
    assert backend.calls == 2  # waited 1.0, then 2.0 would pass the 2.5 s cap
    assert clock.slept == [1.0]


def test_a_retry_hint_longer_than_the_cap_fails_without_sleeping() -> None:
    clock = Clock()
    backend = Script(ProviderError("429 Please retry in 45s", status_code=429), "never")
    with pytest.raises(LLMError, match="RATE_LIMITED"):
        make_client(backend, clock).complete("p")
    assert backend.calls == 1 and clock.slept == []


def test_a_retry_hint_within_the_cap_is_honoured() -> None:
    clock = Clock()
    backend = Script(ProviderError("429 Please retry in 7s", status_code=429), "ok")
    make_client(backend, clock).complete("p")
    assert clock.slept == [7.0]


def test_the_wall_clock_deadline_stops_waiting() -> None:
    clock, backend = Clock(), Script(minute_429(), "never")
    client = make_client(backend, clock, deadline=clock.time() + 0.5)
    with pytest.raises(LLMError, match="RATE_LIMITED"):
        client.complete("p")
    assert clock.slept == [] and backend.calls == 1


def test_daily_provider_quota_fails_fast_with_a_clear_message() -> None:
    clock = Clock()
    backend = Script(
        ProviderError(f"429 GenerateRequestsPerDay exceeded key={KEY}", status_code=429)
    )
    with pytest.raises(LLMError) as info:
        make_client(backend, clock).complete("p")
    assert info.value.code == "DAILY_QUOTA"
    text = str(info.value)
    assert "daily quota reached" in text and "per project" in text and "midnight Pacific" in text
    assert KEY not in text
    assert backend.calls == 1 and clock.slept == []


def test_other_errors_are_not_retried_and_are_scrubbed() -> None:
    clock = Clock()
    backend = Script(ProviderError(f"500 server error key={KEY}", status_code=500), "never")
    with pytest.raises(LLMError) as info:
        make_client(backend, clock).complete("p")
    assert backend.calls == 1 and clock.slept == []
    assert KEY not in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_a_classifier_that_crashes_is_treated_as_other(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(exc: Exception) -> Any:
        raise RuntimeError("classifier bug")

    clock, backend = Clock(), Script(minute_429(), "never")
    client = LLMClient(
        backend, MODEL, Redactor([KEY]), UNMETERED, classify=broken, sleep=clock.sleep
    )
    with pytest.raises(LLMError):
        client.complete("p")
    assert backend.calls == 1


def test_error_messages_never_contain_provider_text_for_429_outcomes() -> None:
    clock = Clock()
    backend = Script(
        minute_429("SECRET-DETAIL"), minute_429("SECRET-DETAIL"), minute_429("SECRET-DETAIL")
    )
    with pytest.raises(LLMError) as info:
        make_client(backend, clock).complete("p")
    assert "SECRET-DETAIL" not in str(info.value)


# ---- every attempt counts --------------------------------------------------------------------


def make_budget(tmp_path: Path, clock: Clock, rpm: int = 12, cap: int = 480) -> CallBudget:
    return CallBudget(
        tmp_path / "budget.json",
        Limits(rpm, cap),
        clock=clock.time,
        sleep=clock.sleep,
        max_wait_s=60.0,
    )


def test_every_attempt_is_metered(tmp_path: Path) -> None:
    clock = Clock()
    budget = make_budget(tmp_path, clock)
    client = make_client(Script(minute_429(), minute_429(), "ok"), clock, budget=budget)
    client.complete("p")
    assert client.calls == 3 and client.live_calls == 3
    assert budget.used_today(MODEL) == (3, 480)


def test_the_client_side_daily_cap_is_not_retried_or_wrapped(tmp_path: Path) -> None:
    clock = Clock()
    budget = make_budget(tmp_path, clock, cap=1)
    backend = Script("ok", "never")
    client = make_client(backend, clock, budget=budget)
    client.complete("p")
    with pytest.raises(DailyQuotaExceeded):
        client.complete("p")
    assert backend.calls == 1


def test_retries_stop_when_the_budget_runs_out_mid_retry(tmp_path: Path) -> None:
    clock = Clock()
    budget = make_budget(tmp_path, clock, cap=2)
    backend = Script(minute_429(), minute_429(), "never")
    client = make_client(backend, clock, budget=budget)
    with pytest.raises(DailyQuotaExceeded):
        client.complete("p")
    assert backend.calls == 2


def test_a_huge_retry_after_is_ignored_not_a_crash() -> None:
    exc = ProviderError("429", status_code=429, retry_after=10**400)
    assert classify_error(exc).retry_after_s is None
    assert classify_error(exc).kind is ErrorKind.RATE_PER_MINUTE


def test_deadline_is_checked_before_every_attempt() -> None:
    clock = Clock()
    backend = Script("never")
    client = make_client(backend, clock, deadline=clock.time() - 1)
    with pytest.raises(LLMError, match="RUN_TIMEOUT"):
        client.complete("p")
    assert backend.calls == 0


def test_client_from_config_uses_the_validated_ollama_url_and_the_deadline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from fairrent import config
    from fairrent.agent import llm

    seen: dict[str, Any] = {}

    def fake_backend(
        provider: str, model: str, env: Any, redactor: Any, ollama_base_url: Any = None
    ) -> Any:
        seen["url"] = ollama_base_url
        return lambda prompt: "ok"

    monkeypatch.setattr(llm, "make_langchain_backend", fake_backend)
    env = {"MODEL_NAME": "m", "MODEL_PROVIDER": "ollama", "OLLAMA_BASE_URL": "http://localhost:9"}
    cfg = config.load_config(env)
    clock = Clock()
    client = llm.client_from_config(
        cfg,
        {"OLLAMA_BASE_URL": "http://evil.example.com"},
        Redactor(),
        make_budget(tmp_path, clock),
        deadline=None,
    )
    assert seen["url"] == "http://localhost:9"  # not the differing mapping
    assert client.complete("p") == "ok"


def test_jitter_upper_bound_and_hint_floor() -> None:
    clock, backend = Clock(), Script(minute_429(), "ok")
    client = LLMClient(
        backend, MODEL, Redactor([KEY]), UNMETERED, sleep=clock.sleep, rng=lambda: 0.999999
    )
    client.complete("p")
    assert 1.99 < clock.slept[0] <= 2.0  # 2 s * jitter just under 1.0


def test_budget_rate_wait_timeout_is_not_retried(tmp_path: Path) -> None:
    from fairrent.agent.budget import RateLimitTimeout

    clock = Clock()
    budget = CallBudget(
        tmp_path / "b.json", Limits(1, 480), clock=clock.time, sleep=clock.sleep, max_wait_s=0.0
    )
    backend = Script("ok", "never")
    client = make_client(backend, clock, budget=budget)
    client.complete("p")
    with pytest.raises(RateLimitTimeout):
        client.complete("p")
    assert backend.calls == 1

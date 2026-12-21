"""Client-side call budget for the LLM: requests per minute and a daily counter (ADR-0007).

Quotas are per project and per model, and the daily quota resets at midnight Pacific. State is
kept in a small JSON file under an exclusive file lock, so several processes (API, evals) share
one budget. Every acquire counts as a call, including calls that later fail (conservative).
The numbers are limits the user reads from AI Studio; they change, so they are inputs.
A corrupt or malformed state file fails closed with a clear message.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import math
import os
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
WINDOW_S = 60.0


@dataclass(frozen=True)
class Limits:
    rpm: int = 12  # stay under the provider's per-minute limit
    daily_cap: int = 480  # stop before the provider's per-day limit


class DailyQuotaExceeded(Exception):
    """Daily call budget used up. The message is meant to be shown to the user."""


class RateLimitTimeout(Exception):
    """Waiting for the per-minute window would exceed the allowed wait."""


class BudgetStateError(Exception):
    """The budget file cannot be read; fail closed rather than risk the quota."""


@dataclass
class _ModelState:
    date: str = ""
    count: int = 0
    recent: list[float] = field(default_factory=list)


def normalise_model(model: str) -> str:
    """One counter per real model: 'models/X' and 'x' are the same quota."""
    return model.strip().removeprefix("models/").lower()


class CallBudget:
    def __init__(
        self,
        path: Path,
        limits: Limits = Limits(),  # noqa: B008  (frozen dataclass)
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        max_wait_s: float = 60.0,
    ) -> None:
        if limits.rpm < 1 or limits.daily_cap < 1:
            raise ValueError("rpm and daily_cap must be at least 1")
        self._path = path
        self._lock_path = path.with_name(path.name + ".lock")
        self._limits = limits
        self._clock = clock
        self._sleep = sleep
        self._max_wait_s = max_wait_s

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self._lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _fail(self, exc: Exception) -> BudgetStateError:
        return BudgetStateError(
            f"Call budget file {self._path} is unreadable or invalid ({type(exc).__name__}). "
            "Delete it to reset the counters (this forgets today's usage)."
        )

    def _load(self) -> dict[str, _ModelState]:
        if not self._path.exists():
            return {}
        try:
            models = json.loads(self._path.read_text())["models"]
            if not isinstance(models, dict):
                raise TypeError("models is not an object")
            out: dict[str, _ModelState] = {}
            for name, raw in models.items():
                count, recent = raw.get("count", 0), raw.get("recent", [])
                if (
                    not isinstance(name, str)
                    or not isinstance(raw.get("date", ""), str)
                    or type(count) is not int
                    or count < 0
                    or not isinstance(recent, list)
                ):
                    raise TypeError("bad model state")
                times = [float(t) for t in recent]
                if not all(math.isfinite(t) for t in times):
                    raise ValueError("non-finite timestamp")
                out[name] = _ModelState(raw.get("date", ""), count, times)
            return out
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise self._fail(exc) from None

    def _save(self, models: dict[str, _ModelState]) -> None:
        payload = {
            "models": {
                n: {"date": s.date, "count": s.count, "recent": s.recent} for n, s in models.items()
            }
        }
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".budget-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(json.dumps(payload))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self._path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    @staticmethod
    def _pacific_date(now: float) -> str:
        return datetime.fromtimestamp(now, PACIFIC).date().isoformat()

    @staticmethod
    def _until_reset(now: float) -> str:
        local = datetime.fromtimestamp(now, PACIFIC)
        reset = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        minutes = int((reset - local).total_seconds() // 60)
        return f"{minutes // 60}h {minutes % 60}m"

    def acquire(self, model: str) -> None:
        """Reserve one call for `model`, waiting for the per-minute window if needed."""
        name = normalise_model(model)
        waited = 0.0
        while True:
            with self._locked():
                now = self._clock()
                models = self._load()
                state = models.get(name, _ModelState())
                today = self._pacific_date(now)
                count = state.count if state.date == today else 0
                recent = [t for t in state.recent if now - t < WINDOW_S]
                if count >= self._limits.daily_cap:
                    raise DailyQuotaExceeded(
                        f"Daily call limit reached for {name}: {count} of "
                        f"{self._limits.daily_cap} calls used for Pacific date {today}. "
                        "Provider quotas are per project and reset at midnight Pacific "
                        f"(in about {self._until_reset(now)}). Try later, use --replay, "
                        "or switch provider."
                    )
                if len(recent) < self._limits.rpm:
                    recent.append(now)
                    models[name] = _ModelState(today, count + 1, recent)
                    self._save(models)
                    return
                wait = min(recent) + WINDOW_S - now
            if waited + wait > self._max_wait_s:
                raise RateLimitTimeout(
                    f"Per-minute limit ({self._limits.rpm} RPM) for {name}: would wait "
                    f"{waited + wait:.0f}s, more than the allowed {self._max_wait_s:.0f}s."
                )
            self._sleep(max(wait, 0.0) + 0.05)
            waited += wait

    def used_today(self, model: str) -> tuple[int, int]:
        """(calls used today, daily cap) for `model`."""
        name = normalise_model(model)
        with self._locked():
            state = self._load().get(name, _ModelState())
            count = state.count if state.date == self._pacific_date(self._clock()) else 0
        return count, self._limits.daily_cap

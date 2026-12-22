"""Per-run limits (SPEC 3 and 12, AC-20, DECISION K20, ADR-0007 Amendment 4).

The limits are code constants in one frozen dataclass. A caller may only LOWER them: no setting,
env key or argument can raise a limit above DEFAULT_LIMITS.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class RunLimits:
    max_llm_calls: int = 12  # every attempt counts, retries included
    max_tokens: int = 60_000  # reported tokens plus guard estimates
    max_cost_usd: float = 0.25  # paid tiers only; free calls cost 0
    max_active_s: float = 120.0  # inside nodes: LLM, backoff, tools, redrafts; not the human wait


DEFAULT_LIMITS = RunLimits()
GUARD_OUTPUT_RESERVE = 2_000  # tokens assumed for a reply when checking before a call
BYTES_PER_TOKEN = 3  # a pessimistic guess; the estimate is a guard, never a reported figure


def check_lowered(limits: RunLimits) -> RunLimits:
    """Return `limits` if every value is positive and at most the default; else ValueError."""
    for f in fields(RunLimits):
        value = getattr(limits, f.name)
        if not (math.isfinite(value) and 0 < value <= getattr(DEFAULT_LIMITS, f.name)):
            raise ValueError(
                f"{f.name} must be above 0 and at most {getattr(DEFAULT_LIMITS, f.name)}"
            )
    return limits


@dataclass(frozen=True)
class Allowance:
    """What one `LLMClient.complete` call may still use, built by the graph from its state."""

    calls_left: int
    tokens_used: int  # reported plus estimated so far in this run
    max_tokens: int
    cost_used: float
    max_cost_usd: float
    seconds_left: float | None


@dataclass(frozen=True)
class Price:
    """USD per million tokens. No prices have been supplied yet, so paid tiers are refused."""

    input_per_mtok: float
    output_per_mtok: float

    def __post_init__(self) -> None:
        for v in (self.input_per_mtok, self.output_per_mtok):
            if not (math.isfinite(v) and v >= 0):
                raise ValueError("prices must be finite and not negative")

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.input_per_mtok + tokens_out * self.output_per_mtok) / 1_000_000


def estimate_prompt_tokens(prompt: str) -> int:
    return len(prompt.encode("utf-8")) // BYTES_PER_TOKEN + 1


@dataclass
class CallReport:
    """What one `complete` call used, kept also when it fails (so the graph can record it)."""

    attempts: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_total: int = 0  # as the provider reported
    tokens_estimated: int = 0  # guard estimate for attempts that reported no usage
    cost_usd: float = 0.0

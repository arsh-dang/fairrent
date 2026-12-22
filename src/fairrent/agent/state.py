"""Request model and graph state (SPEC sections 2 and 4). State is plain JSON-able data so a
checkpointer can store it; models are used only at the edges."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from fairrent.models import Dwelling, State

RAW_INPUT_MAX = 500
RAW_PLACEHOLDER = "[raw input removed after parsing]"
MAX_RETRIES = 3
MAX_REVISES = 2
MAX_DRAFT_CHECKS = 1
APPROVAL_TTL_DAYS = 7

Status = Literal[
    "running",
    "awaiting_approval",
    "approved",
    "rejected_request",
    "needs_clarification",
    "insufficient_data",
    "rejected_by_human",
    "expired",
    "error",
]


class Request(BaseModel):
    """What the renter asked (SPEC 2). Every field is validated before any tool is called."""

    model_config = ConfigDict(extra="forbid")

    area_text: Annotated[str, Field(min_length=1, max_length=80)]
    state: State | None = None
    bedrooms: Annotated[StrictInt, Field(ge=0, le=6)]
    dwelling_type: Dwelling
    asking_weekly_rent_aud: Annotated[StrictInt, Field(ge=50, le=5000)]
    as_of: date


class FormRequest(BaseModel):
    """The four values of the form (ADR-0021). Code takes them as they are: no model reads them,
    so they are held to tighter bounds than parsed text, and the area to the characters a suburb
    name or postcode needs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    area_text: Annotated[
        str,
        Field(
            min_length=1,
            max_length=80,
            pattern=r"^[A-Za-z0-9 .'()-]*[A-Za-z0-9][A-Za-z0-9 .'()-]*$",
        ),
    ]
    bedrooms: Annotated[StrictInt, Field(ge=0, le=6)]
    dwelling_type: Dwelling
    asking_weekly_rent_aud: Annotated[StrictInt, Field(ge=50, le=5000)]


class AgentState(TypedDict, total=False):
    run_id: str
    raw_input: str
    as_of: str  # ISO date the run is pinned to
    request: dict[str, Any] | None
    missing: list[str]
    comparison: dict[str, Any] | None
    nearby: dict[str, Any] | None
    nearby_stats: list[dict[str, Any]]
    nearby_summary: dict[str, Any] | None
    tool_errors: list[dict[str, Any]]
    check: dict[str, Any] | None
    caveats: list[str]
    draft: str | None
    draft_version: int  # goes up with every accepted draft; a decision must name it (AC-87)
    draft_view: dict[str, Any] | None  # the draft as data, for clients (rules.build_view)
    final_report: str | None
    approval_stamp: str | None
    approval: dict[str, Any] | None
    approval_error: str | None
    revise_notes: str | None
    draft_problems: list[str]
    revisable: bool  # there are negotiation points to redraft (ADR-0023)
    redraft_error: str | None  # why the last redraft was dropped and this draft kept (ADR-0022)
    awaiting_since: str | None
    status: Status
    reason: str | None
    reason_code: str | None  # fixed code for clients; `reason` is for people at the terminal
    retry_count: int
    revise_count: int
    draft_checks: int
    widening_step: int
    llm_calls: int
    tokens_in: int  # as the provider reported
    tokens_out: int
    tokens_total: int
    tokens_estimated: int  # guard estimate for attempts with no usage report; not usage
    cost_usd: float
    active_s: float  # time spent inside nodes; the wait for the human is not counted
    limit_hit: str | None  # LIMIT_CALLS | LIMIT_TOKENS | LIMIT_COST | LIMIT_TIME

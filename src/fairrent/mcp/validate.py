"""Input validation for the MCP tools: pydantic first, so bad input never reaches SQL (SPEC 5)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    field_validator,
)

Dwelling = Literal["house", "unit", "other"]


def _whole_number(value: Any) -> Any:
    """Accept 650 and 650.0 (JSON clients send both); everything else is checked by the model."""
    if isinstance(value, float) and not isinstance(value, bool) and value.is_integer():
        return int(value)
    return value


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=100)

    @field_validator("area", mode="before", check_fields=False)
    @classmethod
    def _area_text(cls, value: Any) -> Any:
        # a postcode sent as a number is still a postcode
        return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


class StatsInput(_Base):
    area: str = Field(min_length=1)
    bedrooms: Annotated[StrictInt, Field(ge=0, le=6)]
    dwelling_type: Dwelling
    state: Literal["NSW", "VIC"] | None = None
    window_months: Annotated[StrictInt, Field(ge=3, le=24)] = 6
    pool_adjacent: StrictBool = False


class CompareInput(StatsInput):
    asking: Annotated[StrictInt, Field(ge=50, le=5000)]

    @field_validator("asking", mode="before")
    @classmethod
    def _asking_whole(cls, value: Any) -> Any:
        return _whole_number(value)


class NearbyInput(_Base):
    area: str = Field(min_length=1)
    state: Literal["NSW", "VIC"] | None = None
    max_results: Annotated[StrictInt, Field(ge=1, le=10)] = 5


def describe(exc: ValidationError) -> str:
    """Which fields failed and why. Input values are never echoed back."""
    parts = []
    for item in exc.errors(include_input=False, include_url=False)[:5]:
        field = ".".join(str(p) for p in item["loc"]) or "input"
        parts.append(f"{field}: {item['msg']}")
    return "; ".join(parts)[:300]

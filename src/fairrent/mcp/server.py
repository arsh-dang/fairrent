"""FastMCP data server (stdio): rent_stats, compare_rent, nearby_areas (SPEC 5, 5.6).

Run only as `python -m fairrent.mcp.server` (never by file path: that would shadow the `mcp`
library with this package). Never writes to stdout (the stdio transport). Tool errors are
returned as structured results `{"error": {...}}`, not raised. This process gets only its own
database settings.
"""

from __future__ import annotations

# isort: off
from fairrent import hardening

if __name__ == "__main__":  # before the slow imports: this process holds a database password
    hardening.make_undumpable()
# isort: on

import logging
import os
import sys
from collections.abc import Callable
from typing import Annotated, Any

import mcp.types as mt
import psycopg
from fastmcp import FastMCP
from fastmcp.exceptions import ValidationError as ArgumentError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from pydantic import Field, ValidationError

from fairrent import db, dbconfig
from fairrent.adapters.errors import AdapterError
from fairrent.adapters.nsw_bond import NswBondAdapter
from fairrent.mcp import validate

log = logging.getLogger(__name__)

AREA = Annotated[
    Any,
    Field(description="NSW postcode (4 digits, e.g. 2300) or NSW suburb name (e.g. Newcastle)"),
]
BEDROOMS = Annotated[Any, Field(description="integer 0 to 6, matched exactly")]
DWELLING = Annotated[Any, Field(description="one of: house, unit, other")]
STATE = Annotated[Any, Field(description="optional: NSW (VIC is not covered yet)")]
WINDOW = Annotated[Any, Field(description="months of data, integer 3 to 24, default 6")]
POOL = Annotated[Any, Field(description="boolean, default false; no effect until adjacency data")]
ASKING = Annotated[Any, Field(description="asking rent, whole AUD per week, 50 to 5000")]
MAX = Annotated[Any, Field(description="integer 1 to 10, default 5")]


def _error(code: str, message: str, *, retryable: bool = False) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}


def _guarded(work: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return work()
    except AdapterError as exc:
        body: dict[str, Any] = {
            "code": exc.code,
            "message": exc.message,
            "retryable": exc.retryable,
        }
        if exc.candidates:
            body["candidates"] = exc.candidates
        return {"error": body}
    except Exception as exc:  # noqa: BLE001 - a tool must answer; the type is enough to debug
        log.error("tool failed: %s", type(exc).__name__)
        return _error("INTERNAL", "the tool failed unexpectedly")


class StructuredInputErrors(Middleware):
    """A missing or unknown argument is rejected by FastMCP before our code runs, with a message
    that echoes the offending values. Turn it into the same structured INVALID_INPUT result as
    every other bad input, naming only the argument names."""

    async def on_call_tool(
        self,
        context: MiddlewareContext[mt.CallToolRequestParams],
        call_next: CallNext[mt.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        try:
            return await call_next(context)
        except ArgumentError as exc:
            lines = (line.strip() for line in str(exc).splitlines()[1:])
            names = sorted({n for n in lines if n.isidentifier() and len(n) <= 40})[:8]
            message = "missing or unknown arguments: " + (", ".join(names) or "see tool schema")
            body = _error("INVALID_INPUT", message)
            return ToolResult(structured_content=body)


def build_server(connect: Callable[[], psycopg.Connection[Any]]) -> FastMCP:
    adapter = NswBondAdapter(connect)
    server = FastMCP("fairrent-data", middleware=[StructuredInputErrors()])

    @server.tool
    def rent_stats(
        area: AREA,
        bedrooms: BEDROOMS,
        dwelling_type: DWELLING,
        state: STATE = None,
        window_months: WINDOW = 6,
        pool_adjacent: POOL = False,
    ) -> dict[str, Any]:
        """Rent statistics from NSW bond lodgements (basis: record) for one postcode or suburb.

        Counts, median, and (for 8 or more records) quartiles, min and max, in AUD per week.
        The window ends at the latest loaded month, not today.
        """

        def work() -> dict[str, Any]:
            try:
                p = validate.StatsInput(
                    area=area,
                    bedrooms=bedrooms,
                    dwelling_type=dwelling_type,
                    state=state,
                    window_months=window_months,
                    pool_adjacent=pool_adjacent,
                )
            except ValidationError as exc:
                return _error("INVALID_INPUT", validate.describe(exc))
            return adapter.rent_stats(**p.model_dump())

        return _guarded(work)

    @server.tool
    def compare_rent(
        asking: ASKING,
        area: AREA,
        bedrooms: BEDROOMS,
        dwelling_type: DWELLING,
        state: STATE = None,
        window_months: WINDOW = 6,
        pool_adjacent: POOL = False,
    ) -> dict[str, Any]:
        """Compare an asking weekly rent with NSW bond records (basis: record) for an area.

        Gives the difference from the median, and with 20 or more records the percentile, the
        observed middle-half range and a below/within/above band. Never a fixed percentage.
        """

        def work() -> dict[str, Any]:
            try:
                p = validate.CompareInput(
                    asking=asking,
                    area=area,
                    bedrooms=bedrooms,
                    dwelling_type=dwelling_type,
                    state=state,
                    window_months=window_months,
                    pool_adjacent=pool_adjacent,
                )
            except ValidationError as exc:
                return _error("INVALID_INPUT", validate.describe(exc))
            return adapter.compare_rent(**p.model_dump())

        return _guarded(work)

    @server.tool
    def nearby_areas(area: AREA, state: STATE = None, max_results: MAX = 5) -> dict[str, Any]:
        """NSW postcodes next to a postcode or suburb that have bond data."""

        def work() -> dict[str, Any]:
            try:
                p = validate.NearbyInput(area=area, state=state, max_results=max_results)
            except ValidationError as exc:
                return _error("INVALID_INPUT", validate.describe(exc))
            return adapter.nearby(**p.model_dump())

        return _guarded(work)

    return server


def main() -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)  # stdout is the protocol
    # only this process's own settings are read; no other secret is looked at
    # (the host-redirect variables are passed to the check only, so it can refuse them: ADR-0012)
    keep = (*db.TOOLS_ENV, *dbconfig.REDIRECT_VARIABLES)
    env = {k: v for k, v in os.environ.items() if k in keep}
    try:
        connect = db.tools_connector(env)
    except dbconfig.DbConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    build_server(connect).run(transport="stdio", show_banner=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

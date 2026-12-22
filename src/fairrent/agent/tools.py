"""How the graph reaches the rent data: only through the MCP tools (CLAUDE.md, SPEC 5)."""

from __future__ import annotations

import asyncio
import concurrent.futures
from typing import Any, Protocol

from fastmcp import Client

CALL_TIMEOUT_SECONDS = 30.0


class Tools(Protocol):
    def call(self, name: str, args: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        """Call one MCP tool; returns its structured result (`{"error": ...}` on failure).

        `timeout` (seconds) is the most this call may take; None means the default of 30 s."""
        ...


class McpTools:
    """Calls tools on a FastMCP server object (in-process) or a transport (stdio child process).

    A protocol-level failure becomes an INTERNAL structured error, so the graph only ever sees the
    tool contract's result shapes.
    """

    def __init__(self, target: Any) -> None:
        self._target = target

    def call(self, name: str, args: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        limit = CALL_TIMEOUT_SECONDS if timeout is None else min(timeout, CALL_TIMEOUT_SECONDS)

        async def go() -> dict[str, Any]:
            async with Client(self._target) as client:
                result = await client.call_tool(name, args, raise_on_error=False)
                body = result.structured_content
                if not isinstance(body, dict):
                    return {
                        "error": {"code": "INTERNAL", "message": "no result", "retryable": False}
                    }
                return dict(body)

        async def bounded() -> dict[str, Any]:
            return await asyncio.wait_for(go(), limit)

        try:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return asyncio.run(bounded())
            # Called from inside a running loop (an async API handler): run on a worker thread.
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(asyncio.run, bounded()).result()
        except TimeoutError:
            return {
                "error": {
                    "code": "TIMEOUT",
                    "message": "the data tool timed out",
                    "retryable": True,
                }
            }
        except Exception:  # noqa: BLE001 - the type is enough; no transport text reaches a report
            return {
                "error": {"code": "INTERNAL", "message": "the data tool failed", "retryable": False}
            }

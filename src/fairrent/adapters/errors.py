"""Errors an adapter raises; the MCP layer turns them into structured results."""

from __future__ import annotations


class AdapterError(Exception):
    """`code` is one of the SPEC 5 error codes. The message never carries driver or row text."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        candidates: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.candidates = candidates

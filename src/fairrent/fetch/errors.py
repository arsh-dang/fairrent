"""Fetch errors. Each carries the process exit code it maps to (SPEC 9.1)."""

from __future__ import annotations


class FetchError(Exception):
    """Base class. Messages are fixed text built from validated values, never raw responses."""

    exit_code = 1


class SourceConfigError(FetchError):
    exit_code = 2


class FetchBlocked(FetchError):  # noqa: N818
    """Off-allowlist host, size, content type, redirect limit, or an HTTP error status."""

    exit_code = 4


class FetchNetworkError(FetchError):
    exit_code = 5


class LicenceError(FetchError):
    exit_code = 6


class LockHeld(FetchError):  # noqa: N818
    exit_code = 7

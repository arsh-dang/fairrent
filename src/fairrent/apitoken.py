"""The API token rule, shared by the server and the frontend launcher (ADR-0017, ADR-0019)."""

from __future__ import annotations

from collections.abc import Mapping

MIN_TOKEN_LENGTH = 32


class ApiConfigError(Exception):
    """A setting is missing or unsafe. The message names the variable, never its value."""


def check_token(env: Mapping[str, str]) -> str:
    token = env.get("FAIRRENT_API_TOKEN", "")
    if len(token) < MIN_TOKEN_LENGTH or not token.isascii() or any(c.isspace() for c in token):
        raise ApiConfigError(
            f"FAIRRENT_API_TOKEN must be at least {MIN_TOKEN_LENGTH} ASCII characters, no spaces"
        )
    return token

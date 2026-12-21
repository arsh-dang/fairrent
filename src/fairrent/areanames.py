"""Area-name keys shared by the geography loader and the adapters (ADR-0014)."""

from __future__ import annotations

import re

_STATE_SUFFIX = re.compile(r"\s*\((?:nsw|vic\.?|victoria|new south wales)\)\s*$", re.I)


def name_key(name: str) -> str:
    """Lookup key for a suburb name: a trailing state suffix dropped, case and spaces folded."""
    return " ".join(_STATE_SUFFIX.sub("", name).casefold().split())


def display_name(name: str) -> str:
    """The name without a trailing state suffix, case kept: "Hamilton (NSW)" -> "Hamilton"."""
    return _STATE_SUFFIX.sub("", name).strip()

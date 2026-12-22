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


_TRAILING_NOTE = re.compile(r"\s*\([^()]*\)\s*$")
_PLAIN_NAME = re.compile(r"[A-Za-z][A-Za-z '.-]{0,59}")
SUBURBS_SHOWN = 2


def plain_name(name: object) -> str | None:
    """A suburb name fit to print beside a postcode, or None. Names are data: letters, spaces,
    apostrophes, hyphens and full stops only, after any trailing bracketed note."""
    if not isinstance(name, str):
        return None
    cleaned = _TRAILING_NOTE.sub("", name).strip()
    return cleaned if _PLAIN_NAME.fullmatch(cleaned) else None

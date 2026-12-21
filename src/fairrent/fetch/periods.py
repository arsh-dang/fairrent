"""Period strings: `YYYY-MM` (monthly) or `YYYY-Qn` (quarterly). Validated before any path use."""

from __future__ import annotations

import re
from datetime import date

PERIOD_RE = re.compile(
    r"^(?P<year>20\d{2})-(?:(?P<month>0[1-9]|1[0-2])|Q(?P<quarter>[1-4]))$", re.ASCII
)


def is_valid(period: str) -> bool:
    return PERIOD_RE.fullmatch(period) is not None


def limit(today: date) -> tuple[int, int]:
    """Latest (year, month) a period may end in: next month. Later periods are ignored."""
    year, month = today.year, today.month + 1
    return (year + 1, 1) if month == 13 else (year, month)


def key(period: str) -> tuple[int, int]:
    """Sort key: (year, month of period end). Quarter n ends in month 3n."""
    match = PERIOD_RE.fullmatch(period)
    if match is None:
        raise ValueError("invalid period")
    month = match["month"]
    return int(match["year"]), int(month) if month else 3 * int(match["quarter"])

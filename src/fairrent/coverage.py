"""The size and date of the rent data, for the landing page (SPEC AC-145).

A build has neither the database nor the data manifest, so `fairrent coverage` writes the figures
to a committed file after a data refresh.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg

FILE = Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "coverage.json"

MONTHS = 24  # the longest window a report uses; older months never reach one

_SQL = (
    "SELECT count(*), count(DISTINCT postcode), count(DISTINCT lodgement_month), "
    "max(lodgement_month) FROM rent.nsw_bond_lodgements WHERE lodgement_month >= "
    "(SELECT max(lodgement_month) FROM rent.nsw_bond_lodgements) - make_interval(months => %s)"
)


def figures(connect: Callable[[], psycopg.Connection[Any]]) -> dict[str, Any]:
    """Read with the SELECT-only role."""
    with connect() as conn:
        row: Any = conn.execute(_SQL, (MONTHS - 1,)).fetchone()
    records, postcodes, months, latest = row
    if not records:
        raise SystemExit("coverage: there are no lease records, so nothing was written")
    return {
        "records": records,
        "postcodes": postcodes,
        "months": months,
        "latest": latest.strftime("%Y-%m"),
    }


def write(connect: Callable[[], psycopg.Connection[Any]], say: Callable[[str], None]) -> int:
    FILE.write_text(json.dumps(figures(connect), indent=2) + "\n", encoding="utf-8")
    say(f"wrote {FILE}")
    return 0

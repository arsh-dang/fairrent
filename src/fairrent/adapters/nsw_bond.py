"""Query side of the NSW bond data: record-basis stats for one postcode (SPEC 5.6).

Every number is computed in SQL or here in Python, never by the LLM. SQL is parameterised and the
connection belongs to the SELECT-only `fairrent_tools` role. Errors are `AdapterError`s with fixed
text: driver messages and row values never reach a result or a log.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import psycopg
from psycopg import errors as pg_errors

from fairrent.adapters.errors import AdapterError
from fairrent.areanames import SUBURBS_SHOWN, display_name, name_key, plain_name

log = logging.getLogger(__name__)

STATE = "NSW"
POSTCODE_RANGE = (2000, 2999)
MIN_N_QUARTILES = 8
MIN_N_VERDICT = 20
MAX_CONCURRENT = 4  # the tools role allows 10 connections; leave room for others
BUSY_WAIT_SECONDS = 2.0
MAX_POOLED_NEIGHBOURS = 3
MAX_AREA_CHARS = 100

# Metadata comes from the newest file only (the loader makes lodgement_month = its period), and the
# source_period index serves it, so this does not scan the table as months accumulate.
_META_SQL = (
    "SELECT max(lodgement_month), max(source), max(licence), max(source_updated) "
    "FROM rent.nsw_bond_lodgements "
    "WHERE source_period = (SELECT max(source_period) FROM rent.nsw_bond_lodgements)"
)
_COVERED_SQL = "SELECT EXISTS (SELECT 1 FROM rent.nsw_bond_lodgements WHERE postcode = %s)"
_STATS_SQL = """
SELECT count(*),
       (percentile_cont(0.5) WITHIN GROUP (ORDER BY weekly_rent_aud))::numeric,
       (percentile_cont(0.25) WITHIN GROUP (ORDER BY weekly_rent_aud))::numeric,
       (percentile_cont(0.75) WITHIN GROUP (ORDER BY weekly_rent_aud))::numeric,
       min(weekly_rent_aud), max(weekly_rent_aud),
       count(*) FILTER (WHERE weekly_rent_aud < %(asking)s::numeric),
       count(*) FILTER (WHERE weekly_rent_aud = %(asking)s::numeric),
       count(DISTINCT lodgement_month), min(lodgement_month), max(lodgement_month),
       count(*) FILTER (WHERE postcode = %(home)s)
FROM rent.nsw_bond_lodgements
WHERE postcode = ANY(%(postcodes)s) AND dwelling_type = %(dwelling)s AND bedrooms = %(bedrooms)s
  AND lodgement_month >= %(start)s AND lodgement_month <= %(end)s
"""


def whole(value: Decimal | None) -> int | None:
    """Whole dollars, half up."""
    return None if value is None else int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def month_start(end: date, months: int) -> date:
    """First day of the oldest of `months` calendar months ending with end's month."""
    index = end.year * 12 + (end.month - 1) - (months - 1)
    return date(index // 12, index % 12 + 1, 1)


def _month_name(day: date) -> str:
    return f"{day:%b %Y}"


def month_end(day: date) -> date:
    following = date(day.year + day.month // 12, day.month % 12 + 1, 1)
    return following - timedelta(days=1)


def asking_vs_median(asking: int, median: int) -> tuple[int, float]:
    """Signed whole dollars and percent (1 decimal, ties away from zero) of asking vs the median.

    Basis-independent, so a Victorian adapter can share it.
    """
    diff = asking - median
    pct = (Decimal(diff) * 100 / Decimal(median)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return diff, float(pct)


def percentile_mid_rank(*, below: int, equal: int, n: int) -> int:
    """round_half_up(100 * (below + 0.5 * equal) / n) in integer maths."""
    return (200 * below + 100 * equal + n) // (2 * n)


_SUBURB_SQL = (
    "SELECT state, suburb_code, suburb_name, postcode, share, is_primary "
    "FROM rent.suburb_postcode WHERE name_key = %s "
    "ORDER BY state, suburb_code, is_primary DESC, share DESC, postcode"
)
# Adjacent postcodes, longest shared border first. The "with data" form is for nearby areas (any
# lease); the "for this kind" form is for pooling (the same type, bedrooms and window).
_NEIGHBOURS_ANY_SQL = """
SELECT a.neighbour FROM rent.postcode_adjacency a
WHERE a.postcode = %(postcode)s AND a.state = 'NSW'
  AND EXISTS (SELECT 1 FROM rent.nsw_bond_lodgements l WHERE l.postcode = a.neighbour)
ORDER BY a.shared_border_m DESC, a.neighbour
LIMIT %(limit)s
"""
_NEIGHBOURS_KIND_SQL = """
SELECT a.neighbour FROM rent.postcode_adjacency a
WHERE a.postcode = %(postcode)s AND a.state = 'NSW'
  AND EXISTS (
    SELECT 1 FROM rent.nsw_bond_lodgements l
    WHERE l.postcode = a.neighbour AND l.dwelling_type = %(dwelling)s
      AND l.bedrooms = %(bedrooms)s AND l.lodgement_month >= %(start)s
      AND l.lodgement_month <= %(end)s)
ORDER BY a.shared_border_m DESC, a.neighbour
LIMIT %(limit)s
"""


# the suburbs in a postcode, the one covering most of it first. area_m2 is the overlap itself, so
# within one postcode it ranks by the share of the postcode covered (`share` is of the suburb)
_SUBURBS_IN_SQL = """
SELECT suburb_name FROM rent.suburb_postcode
WHERE state = 'NSW' AND postcode = %(postcode)s
ORDER BY area_m2 DESC, suburb_name
LIMIT 50
"""


def _suburbs(conn: psycopg.Connection[Any], postcode: str) -> dict[str, Any]:
    """`suburbs` and `more_suburbs` for a nearby item, or nothing when no name is fit to print."""
    rows = conn.execute(_SUBURBS_IN_SQL, {"postcode": postcode}).fetchall()
    names = list(dict.fromkeys(name for row in rows if (name := plain_name(row[0]))))
    if not names:
        return {}
    return {"suburbs": names[:SUBURBS_SHOWN], "more_suburbs": len(names) > SUBURBS_SHOWN}


@dataclass(frozen=True)
class Target:
    """What an `area` input resolved to. `notes` are plain-English caveats about the resolution."""

    postcode: str
    name: str
    kind: str  # "postcode" or "suburb"
    notes: tuple[str, ...] = ()


def _percent(share: float) -> str:
    return "under 1%" if share < 0.005 else f"{int(share * 100 + 0.5)}%"


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _suburb_target(rows: list[tuple[Any, ...]]) -> Target:
    """One NSW suburb's rows (largest overlap first) -> its primary postcode and notes."""
    name = display_name(str(rows[0][2]))
    primary = str(rows[0][3])
    others = [f"{r[3]} ({_percent(float(r[4]))})" for r in rows[1:]]
    notes: tuple[str, ...] = ()
    if others:
        notes = (
            f"{name} spans more than one postcode: {primary} ({_percent(float(rows[0][4]))}), "
            f"{_list(others)}. The figures are for {primary}, the postcode that holds most of it.",
        )
    return Target(primary, name, "suburb", notes)


def resolve_target(conn: psycopg.Connection[Any], area: str, state: str | None) -> Target:
    """The postcode for an `area` input (a postcode or a suburb name). Nothing is guessed."""
    return _resolve(area, state, lambda key: conn.execute(_SUBURB_SQL, (key,)).fetchall())


def _resolve(
    area: str, state: str | None, rows_for: Callable[[str], list[tuple[Any, ...]]]
) -> Target:
    """The rules of `resolve_target`, over any source of a name's suburb rows."""
    if state is not None and state != STATE:
        raise AdapterError(
            "OUT_OF_COVERAGE",
            f"state {state} is not covered yet; only NSW record data is loaded",
        )
    text = area.strip()
    if not text or len(text) > MAX_AREA_CHARS or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise AdapterError("INVALID_INPUT", "area must be a postcode or a suburb name")
    if text.isascii() and text.isdigit():
        if len(text) != 4 or not POSTCODE_RANGE[0] <= int(text) <= POSTCODE_RANGE[1]:
            raise AdapterError("OUT_OF_COVERAGE", "that postcode is not an NSW postcode")
        return Target(text, text, "postcode")
    key = name_key(text)
    rows = rows_for(key) if key else []
    by_suburb: dict[tuple[str, str], list[tuple[Any, ...]]] = {}
    for row in rows:
        by_suburb.setdefault((str(row[0]), str(row[1])), []).append(row)
    nsw = [group for (st, _), group in by_suburb.items() if st == STATE]
    elsewhere = [group for (st, _), group in by_suburb.items() if st != STATE]
    if not nsw:
        message = (
            "that name is a Victorian suburb, and Victoria is not covered yet"
            if elsewhere
            else "no NSW suburb of that name is known; try a four-digit postcode"
        )
        raise AdapterError("OUT_OF_COVERAGE", message)
    if len(nsw) > 1:
        raise AdapterError(
            "AMBIGUOUS_AREA",
            "that name matches more than one NSW suburb; use a postcode or one of the candidates",
            candidates=sorted(str(g[0][2]) for g in nsw)[:10],
        )
    target = _suburb_target(nsw[0])
    if elsewhere:
        target = Target(
            target.postcode,
            target.name,
            target.kind,
            (
                *target.notes,
                "A suburb with the same name exists in Victoria, which is not covered yet; "
                "this answer is for the NSW one.",
            ),
        )
    return target


_COVERED_ALL_SQL = "SELECT DISTINCT postcode FROM rent.nsw_bond_lodgements"
_SUBURBS_ALL_SQL = (
    "SELECT name_key, state, suburb_code, suburb_name, postcode, share, is_primary "
    "FROM rent.suburb_postcode "
    "ORDER BY name_key, state, suburb_code, is_primary DESC, share DESC, postcode"
)


@dataclass(frozen=True)
class AreaIndex:
    """Every covered postcode and suburb name, held in memory (SPEC 15, AC-129)."""

    postcodes: frozenset[str]
    suburbs: Mapping[str, list[tuple[Any, ...]]]

    def other_state(self, area: str) -> str | None:
        """The state of a suburb name that exists only outside NSW."""
        states = {str(row[0]) for row in self.suburbs.get(name_key(area), [])}
        return None if not states or STATE in states else min(states)

    def match(self, area: str) -> str:
        """The covered postcode, or the list's own spelling of the suburb, for typed text. The
        same rules as the data tool's, so what is kept resolves there the same way. Raises
        `AdapterError`, whose text never holds what was typed."""
        target = _resolve(area, None, lambda key: self.suburbs.get(key, []))
        if target.postcode not in self.postcodes:
            raise AdapterError("OUT_OF_COVERAGE", "there are no leases for that area")
        return target.name


def load_area_index(conn: psycopg.Connection[Any]) -> AreaIndex:
    suburbs: dict[str, list[tuple[Any, ...]]] = {}
    for key, *row in conn.execute(_SUBURBS_ALL_SQL).fetchall():
        suburbs.setdefault(str(key), []).append(tuple(row))
    covered = conn.execute(_COVERED_ALL_SQL).fetchall()
    return AreaIndex(frozenset(str(row[0]) for row in covered), suburbs)


class NswBondAdapter:
    def __init__(self, connect: Callable[[], psycopg.Connection[Any]]) -> None:
        self._connect = connect
        self._slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    def _run(self, work: Callable[[psycopg.Connection[Any]], dict[str, Any]]) -> dict[str, Any]:
        if not self._slots.acquire(timeout=BUSY_WAIT_SECONDS):
            raise AdapterError("DB_UNAVAILABLE", "too many lookups in progress", retryable=True)
        try:
            with self._connect() as conn:
                return work(conn)
        except AdapterError:
            raise
        except pg_errors.QueryCanceled:
            log.warning("nsw_bond query timed out")
            raise AdapterError("TIMEOUT", "the database query timed out", retryable=True) from None
        except psycopg.Error as exc:
            log.warning("nsw_bond database error: %s", type(exc).__name__)
            raise AdapterError(
                "DB_UNAVAILABLE", "the rent database is unavailable", retryable=True
            ) from None
        finally:
            self._slots.release()

    def _meta(self, conn: psycopg.Connection[Any], postcode: str) -> dict[str, Any]:
        row = conn.execute(_META_SQL).fetchone()
        if row is None or row[0] is None:
            raise AdapterError("OUT_OF_COVERAGE", "no NSW rent data is loaded yet")
        covered = conn.execute(_COVERED_SQL, (postcode,)).fetchone()
        if not covered or not covered[0]:
            raise AdapterError("OUT_OF_COVERAGE", "no NSW bond data for that postcode")
        return {"as_of": row[0], "source": row[1], "licence": row[2], "updated": row[3]}

    def _envelope(self, target: Target, meta: dict[str, Any], window: int) -> dict[str, Any]:
        start, end = month_start(meta["as_of"], window), month_end(meta["as_of"])
        return {
            "area": {
                "name": target.name,
                "kind": target.kind,
                "state": STATE,
                "postcode": target.postcode,
                "granularity": "postcode",
            },
            "basis": "record",
            "period": {"from": start.isoformat(), "to": end.isoformat()},
            "data_as_of": meta["as_of"].isoformat(),
            "matched": {"bedrooms": True, "dwelling_type": True, "pooled": False},
            "source": meta["source"],
            "licence": meta["licence"],
            "source_updated": meta["updated"].isoformat() if meta["updated"] else None,
        }

    def rent_stats(
        self,
        *,
        area: str,
        bedrooms: int,
        dwelling_type: str,
        state: str | None,
        window_months: int,
        pool_adjacent: bool,
    ) -> dict[str, Any]:
        return self._stats(
            area=area,
            bedrooms=bedrooms,
            dwelling_type=dwelling_type,
            state=state,
            window_months=window_months,
            pool_adjacent=pool_adjacent,
            asking=None,
        )

    def compare_rent(
        self,
        *,
        asking: int,
        area: str,
        bedrooms: int,
        dwelling_type: str,
        state: str | None,
        window_months: int,
        pool_adjacent: bool,
    ) -> dict[str, Any]:
        return self._stats(
            area=area,
            bedrooms=bedrooms,
            dwelling_type=dwelling_type,
            state=state,
            window_months=window_months,
            pool_adjacent=pool_adjacent,
            asking=asking,
        )

    def _stats(
        self,
        *,
        area: str,
        bedrooms: int,
        dwelling_type: str,
        state: str | None,
        window_months: int,
        pool_adjacent: bool,
        asking: int | None,
    ) -> dict[str, Any]:

        def work(conn: psycopg.Connection[Any]) -> dict[str, Any]:
            target = resolve_target(conn, area, state)
            meta = self._meta(conn, target.postcode)
            result = self._envelope(target, meta, window_months)
            window = {"start": result["period"]["from"], "end": result["period"]["to"]}
            members = [target.postcode]
            if pool_adjacent:
                members += [
                    str(r[0])
                    for r in conn.execute(
                        _NEIGHBOURS_KIND_SQL,
                        {
                            "postcode": target.postcode,
                            "dwelling": dwelling_type,
                            "bedrooms": bedrooms,
                            "limit": MAX_POOLED_NEIGHBOURS,
                            **window,
                        },
                    ).fetchall()
                ]
            row = conn.execute(
                _STATS_SQL,
                {
                    "asking": asking,
                    "home": target.postcode,
                    "postcodes": members,
                    "dwelling": dwelling_type,
                    "bedrooms": bedrooms,
                    **window,
                },
            ).fetchone()
            assert row is not None  # noqa: S101 - an aggregate query always returns one row
            return _shape(result, row, asking, window_months, pool_adjacent, members, target.notes)

        return self._run(work)

    def nearby(self, *, area: str, state: str | None, max_results: int) -> dict[str, Any]:
        def work(conn: psycopg.Connection[Any]) -> dict[str, Any]:
            target = resolve_target(conn, area, state)
            meta = self._meta(conn, target.postcode)
            names = [
                str(r[0])
                for r in conn.execute(
                    _NEIGHBOURS_ANY_SQL, {"postcode": target.postcode, "limit": max_results}
                ).fetchall()
            ]
            return {
                "area": {"name": target.name, "kind": target.kind, "state": STATE},
                "nearby": [
                    {
                        "area": name,
                        "relation": "adjacent",
                        "basis": "record",
                        **_suburbs(conn, name),
                    }
                    for name in names
                ],
                **({} if names else {"reason": "no_adjacency_data"}),
                "source": meta["source"],
                "source_updated": meta["updated"].isoformat() if meta["updated"] else None,
            }

        return self._run(work)


def _shape(
    result: dict[str, Any],
    row: tuple[Any, ...],
    asking: int | None,
    window: int,
    pool_adjacent: bool,
    members: list[str],
    resolution_notes: tuple[str, ...] = (),
) -> dict[str, Any]:
    n, med, p25, p75, low, high, below, equal, months, first_month, last_month, home_n = row
    n = int(n)
    quartiles = n >= MIN_N_QUARTILES
    median = whole(med) if n >= 1 else None
    stats: dict[str, Any] = {
        "window_months": window,
        "n": n,
        "median_weekly_aud": median,
        "p25": whole(p25) if quartiles else None,
        "p75": whole(p75) if quartiles else None,
        "min": whole(low) if quartiles else None,
        "max": whole(high) if quartiles else None,
        "low_sample": n < MIN_N_VERDICT,
        "available": n >= 1,
        "indicative_range": None,
        "null_reason": "n<8" if not quartiles else None,
        "months_present": int(months),
    }
    notes: list[str] = list(resolution_notes)
    if n and int(months) < window:
        leases = "1 lease" if n == 1 else f"{n} leases"
        span = (
            f"in {_month_name(first_month)}"
            if first_month == last_month
            else f"from {_month_name(first_month)} to {_month_name(last_month)}"
        )
        notes.append(f"Based on {leases} {span}.")
    if n == 0:
        stats["reason"] = "no_rows"
    if pool_adjacent and len(members) > 1:
        result["matched"].update(
            {
                "pooled": True,
                "pooled_members": members[1:],
                "home_share_pct": (200 * int(home_n) + n) // (2 * n) if n else None,
            }
        )
        result["area"].update({"granularity": "suburb_group", "members": members})
    elif pool_adjacent:
        notes.append(
            "Nearby areas could not be pooled: no neighbouring postcode has matching leases."
        )
    if notes:
        stats["notes"] = notes
    result.update(stats)
    if asking is None:
        return result
    result["asking_weekly_aud"] = asking
    verdict = n >= MIN_N_VERDICT
    result.update(
        {
            "asking_vs_median_aud": None,
            "asking_vs_median_pct": None,
            "asking_vs_p25_aud": None,
            "asking_vs_p75_aud": None,
            "percentile": None,
            "fair_range": None,
            "band": None,
            "band_basis": None,
        }
    )
    if median is not None:
        result["asking_vs_median_aud"], result["asking_vs_median_pct"] = asking_vs_median(
            asking, median
        )
    if verdict:
        low_q, high_q = whole(p25), whole(p75)
        assert low_q is not None and high_q is not None  # noqa: S101 - n >= 20 means rows exist
        result.update(
            {
                "asking_vs_p25_aud": asking - low_q,
                "asking_vs_p75_aud": asking - high_q,
                "percentile": percentile_mid_rank(below=int(below), equal=int(equal), n=n),
                "fair_range": {"low": low_q, "high": high_q, "kind": "observed_iqr"},
                "band": "below" if asking < low_q else "above" if asking > high_q else "within",
                "band_basis": "quartiles",
            }
        )
    elif n >= 1:
        result["null_reason"] = "n<8" if not quartiles else "n<20"
    return result

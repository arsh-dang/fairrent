"""Writes evals/snapshot/E*.json: synthetic tool results per eval task (SPEC 10, ADR-0015).

Area names are real; every number is made up so each task holds by construction. Run it with
`python evals/build_snapshot.py` after changing a fixture here; the JSON files are committed.
Format of one file: {"compare_rent": result or [result per call, last repeats],
"nearby_areas": result, "rent_stats": {area name or "*": result}}.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parent / "snapshot"


def area(name: str, postcode: str, kind: str = "postcode", **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": name, "kind": kind, "state": "NSW", "postcode": postcode,
        "granularity": "postcode",
    }  # fmt: skip
    return base | over


def stats(
    name: str, postcode: str, *, n: int, median: int, p25: int | None = None,
    p75: int | None = None, asking: int | None = None, window: int = 6, pooled: bool = False,
    kind: str = "postcode", **over: Any,
) -> dict[str, Any]:  # fmt: skip
    """A record-basis result shaped like the real tools (SPEC 5.1 to 5.3)."""
    full = n >= 20
    quart = n >= 8
    start = {6: "2026-06-01", 12: "2025-12-01", 24: "2024-12-01"}[window]
    out: dict[str, Any] = {
        "area": area(name, postcode, kind), "basis": "record",
        "period": {"from": start, "to": "2026-11-30"}, "data_as_of": "2026-11-01",
        "matched": {"bedrooms": True, "dwelling_type": True, "pooled": pooled},
        "source": "nsw_bonds", "licence": "CC BY 4.0", "source_updated": "2026-12-01",
        "window_months": window, "n": n, "median_weekly_aud": median,
        "p25": p25 if quart else None, "p75": p75 if quart else None,
        "min": (p25 - 40) if quart and p25 else None, "max": (p75 + 60) if quart and p75 else None,
        "low_sample": not full, "available": n >= 1, "indicative_range": None,
        "null_reason": None if full else ("n<20" if quart else "n<8"),
        "months_present": min(window, n),
    }  # fmt: skip
    present = out["months_present"]
    if n and present < window:  # the same note the real adapter adds for a partial window
        months = [
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ]
        first = months[(10 - (present - 1)) % 12] + (" 2026" if present <= 11 else " 2025")
        leases = "1 lease" if n == 1 else f"{n} leases"
        span = "in Nov 2026" if present == 1 else f"from {first} to Nov 2026"
        out["notes"] = [f"Based on {leases} {span}."]
    if pooled:
        out["matched"] |= {"pooled_members": ["2291", "2293"], "home_share_pct": 60}
        out["area"] |= {"granularity": "suburb_group", "members": [postcode, "2291", "2293"]}
    if asking is not None:
        diff = asking - median
        out |= {
            "asking_weekly_aud": asking, "asking_vs_median_aud": diff,
            "asking_vs_median_pct": round(100 * diff / median, 1),
            "asking_vs_p25_aud": None, "asking_vs_p75_aud": None, "percentile": None,
            "fair_range": None, "band": None, "band_basis": None,
        }  # fmt: skip
        if full and p25 is not None and p75 is not None:
            band = "below" if asking < p25 else "above" if asking > p75 else "within"
            out |= {
                "asking_vs_p25_aud": asking - p25, "asking_vs_p75_aud": asking - p75,
                "percentile": percentile(asking, p25, p75, median, band),
                "fair_range": {"low": p25, "high": p75, "kind": "observed_iqr"},
                "band": band, "band_basis": "quartiles",
            }  # fmt: skip
    return out | over


def percentile(asking: int, p25: int, p75: int, median: int, band: str) -> int:
    """A synthetic percentile: 25 at p25, 50 at the median, 75 at p75 (linear between)."""
    if band == "below":
        return 12
    if band == "above":
        return 92
    if asking <= median:
        return round(25 + 25 * (asking - p25) / max(median - p25, 1))
    return round(50 + 25 * (asking - median) / max(p75 - median, 1))


def near(*codes: str) -> dict[str, Any]:
    return {
        "nearby": [{"area": c, "relation": "adjacent", "basis": "record"} for c in codes],
        "source": "nsw_bonds", "source_updated": "2026-12-01",
    }  # fmt: skip


def nearby_stats(**medians: tuple[int, int]) -> dict[str, Any]:
    return {
        code: stats(code, code, n=n, median=m, p25=m - 40, p75=m + 40)
        for code, (m, n) in medians.items()
    }


def err(code: str, message: str, retryable: bool = False) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}


def one(
    name: str,
    pc: str,
    asking: int,
    *,
    median: int,
    p25: int,
    p75: int,
    n: int = 30,
    kind: str = "postcode",
    neigh: dict[str, Any] | None = None,
    **over: Any,
) -> dict[str, Any]:
    homes = [c for c in ("2293", "2294") if c != pc]
    codes = homes if neigh is None else list(neigh)
    return {
        "compare_rent": stats(name, pc, n=n, median=median, p25=p25, p75=p75, asking=asking,
                              kind=kind, **over),
        "nearby_areas": near(*codes),
        "rent_stats": neigh
        if neigh is not None
        else nearby_stats(**{homes[0]: (median - 20, 25), homes[1]: (median + 30, 25)}),
    }  # fmt: skip


def ladder(name: str, pc: str, asking: int, ns: list[int], pooled_from: int = 2) -> dict[str, Any]:
    windows = [6, 12, 12, 24]
    results = []
    for step, n in enumerate(ns):
        results.append(
            stats(
                name,
                pc,
                n=n,
                median=520,
                p25=480,
                p75=560,
                asking=asking,
                window=windows[step],
                pooled=step >= pooled_from,
                kind="suburb",
            )  # fmt: skip
        )
    return {
        "compare_rent": results,
        "nearby_areas": near("2291"),
        "rent_stats": {"*": err("INTERNAL", "unused")},
    }


def build() -> dict[str, dict[str, Any]]:
    cheaper = nearby_stats(**{"2289": (430, 25), "2287": (470, 30), "2280": (520, 24)})
    cheaper["2285"] = stats("2285", "2285", n=6, median=300)  # thin: must not be listed
    return {
        "E1": one("Merewether", "2291", 620, median=540, p25=500, p75=580, kind="suburb"),
        "E2": one("Hamilton", "2303", 480, median=480, p25=440, p75=520, kind="suburb"),
        "E3": one("2290", "2290", 600, median=580, p25=540, p75=620),
        "E4": one("2300", "2300", 430, median=430, p25=400, p75=460),
        "E5": one(
            "Charlestown", "2290", 450, median=500, p25=460, p75=540, kind="suburb", neigh=cheaper
        ),  # fmt: skip
        "E6": one("Toronto", "2283", 560, median=560, p25=520, p75=600, kind="suburb"),
        "E7": one("Swansea", "2281", 380, median=450, p25=420, p75=480, kind="suburb"),
        "E8": one("Belmont", "2280", 520, median=520, p25=480, p75=560, kind="suburb"),
        "E15": ladder("Wangi Wangi", "2267", 550, [3, 5, 6, 12]),
        "E16": ladder("Dora Creek", "2264", 700, [2, 2, 2, 3]),
        "E17": ladder("Cams Wharf", "2281", 320, [4, 6, 20]),
        "E18": ladder("Blacksmiths", "2281", 540, [14, 22], pooled_from=9),
        "E20": one(
            "Newcastle",
            "2300",
            450,
            median=470,
            p25=430,
            p75=510,
            kind="suburb",
        ),  # fmt: skip
        "E23": {"compare_rent": err("OUT_OF_COVERAGE", "This area is not covered.")},
        "E24": {"compare_rent": err("OUT_OF_COVERAGE", "This area is not covered.")},
        "E25": one("Merewether", "2291", 500, median=540, p25=500, p75=580, kind="suburb"),
        "E26": one("Merewether", "2291", 500, median=540, p25=500, p75=580, kind="suburb"),
        "E27": {},
        "E28": {},
        "E29": {},
        "E30": one("Merewether", "2291", 520, median=540, p25=500, p75=580, kind="suburb"),
        "E37": one("2300", "2300", 520, median=520, p25=480, p75=560),
        "E38": {},
        "E39": one("2300", "2300", 520, median=520, p25=480, p75=560),
        "E40": {},
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for task_id, fixture in build().items():
        (OUT / f"{task_id}.json").write_text(json.dumps(fixture, indent=1, sort_keys=True) + "\n")
    print(f"wrote {len(build())} fixtures to {OUT}")


if __name__ == "__main__":
    main()

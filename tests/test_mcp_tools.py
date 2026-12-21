"""MCP data tools against a throwaway local Postgres (SPEC 5, 5.6, AC-53..57). No network."""

from __future__ import annotations

import asyncio
import hashlib
import io
import statistics
import sys
from collections.abc import Iterator
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from fairrent import db, dbconfig
from fairrent.adapters import nsw_bond as adapter
from fairrent.mcp import server as mcp_server
from pgsupport import DBNAME, ENV, connect

ASOF = date(2026, 11, 1)


def env_for(socket_dir: Path) -> dict[str, str]:
    return {
        "FAIRRENT_DB_HOST": str(socket_dir),
        "FAIRRENT_DB_NAME": DBNAME,
        "FAIRRENT_TOOLS_PASSWORD": ENV["FAIRRENT_TOOLS_PASSWORD"],
    }


_seq = iter(range(10**9))


def add(
    socket_dir: Path,
    rents: list[int | float],
    *,
    postcode: str = "2300",
    dwelling: str = "house",
    bedrooms: int = 3,
    month: date = ASOF,
) -> None:
    with connect(socket_dir, "fairrent_loader") as conn:
        for rent in rents:
            digest = hashlib.sha256(f"{next(_seq)}".encode()).hexdigest()
            conn.execute(
                "INSERT INTO rent.nsw_bond_lodgements (lodgement_month, postcode, dwelling_type, "
                "dwelling_code_raw, bedrooms, weekly_rent_aud, source, licence, source_period, "
                "source_updated, row_hash, dup_seq) "
                "VALUES (%s,%s,%s,%s,%s,%s,'nsw_bonds','CC BY 4.0',%s,%s,%s,1)",
                (
                    month,
                    postcode,
                    dwelling,
                    {"house": "H", "unit": "F", "other": "O"}[dwelling],
                    bedrooms,
                    rent,
                    month.strftime("%Y-%m"),
                    date(2026, 12, 1),
                    digest,
                ),
            )


@pytest.fixture
def server(clean: Path) -> Iterator[Any]:
    yield mcp_server.build_server(db.tools_connector(env_for(clean)))


def call(server: Any, name: str, **args: Any) -> dict[str, Any]:
    async def go() -> dict[str, Any]:
        async with Client(server) as client:
            result = await client.call_tool(name, args, raise_on_error=False)
            assert result.structured_content is not None, result
            return dict(result.structured_content)

    return asyncio.run(go())


def error_code(result: dict[str, Any]) -> str:
    return str(result["error"]["code"])


# --- stats ------------------------------------------------------------------------------------


def test_rent_stats_matches_independent_python_maths(clean: Path, server: Any) -> None:
    rents = [480, 500, 520, 540, 560, 575, 600, 640, 700, 810]
    add(clean, rents)
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    q = statistics.quantiles(rents, n=4, method="inclusive")
    assert r["basis"] == "record" and r["n"] == 10 and r["available"] is True
    assert r["median_weekly_aud"] == 568  # (560 + 575) / 2 = 567.5, half up
    assert (r["p25"], r["p75"]) == (round(q[0] + 1e-9), round(q[2] + 1e-9))
    assert (r["min"], r["max"]) == (480, 810)
    assert r["low_sample"] is True and r["indicative_range"] is None


def test_envelope_fields(clean: Path, server: Any) -> None:
    add(clean, [500] * 10)
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    assert r["area"] == {
        "name": "2300",
        "kind": "postcode",
        "state": "NSW",
        "postcode": "2300",
        "granularity": "postcode",
    }
    assert r["data_as_of"] == "2026-11-01"
    assert r["period"] == {"from": "2026-06-01", "to": "2026-11-30"}  # six months ending Nov
    assert r["matched"] == {"bedrooms": True, "dwelling_type": True, "pooled": False}
    assert r["source"] == "nsw_bonds" and r["licence"] == "CC BY 4.0"
    assert r["source_updated"] == "2026-12-01"


def test_under_eight_records_hide_quartiles_min_and_max(clean: Path, server: Any) -> None:
    add(clean, [500, 520, 900])
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    assert r["n"] == 3 and r["median_weekly_aud"] == 520
    assert (r["p25"], r["p75"], r["min"], r["max"]) == (None, None, None, None)
    assert r["null_reason"] == "n<8"
    assert "900" not in str(r)  # the maximum of a thin sample is not shown (the median still is)


def test_eight_to_nineteen_records_have_quartiles_but_low_sample(clean: Path, server: Any) -> None:
    add(clean, list(range(500, 580, 10)))  # 8 records
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    assert r["n"] == 8 and r["p25"] is not None and r["low_sample"] is True
    assert r["null_reason"] is None


def test_window_ends_at_data_as_of_and_grows_with_window_months(clean: Path, server: Any) -> None:
    add(clean, [500] * 4)  # Nov
    add(clean, [600] * 4, month=date(2026, 6, 1))  # inside six months ending Nov
    add(clean, [700] * 4, month=date(2026, 5, 1))  # just outside
    base = {"area": "2300", "bedrooms": 3, "dwelling_type": "house"}
    assert call(server, "rent_stats", **base)["n"] == 8
    assert call(server, "rent_stats", **base, window_months=7)["n"] == 12
    assert call(server, "rent_stats", **base, window_months=3)["n"] == 4


def test_bedrooms_and_dwelling_are_matched_exactly(clean: Path, server: Any) -> None:
    add(clean, [500] * 5)
    add(clean, [900] * 5, bedrooms=4)
    add(clean, [300] * 5, dwelling="unit")
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    assert r["n"] == 5 and r["median_weekly_aud"] == 500
    assert r["matched"]["bedrooms"] is True and r["matched"]["dwelling_type"] is True


def test_covered_postcode_without_matching_rows_is_available_false(
    clean: Path, server: Any
) -> None:
    add(clean, [500] * 5)
    r = call(server, "rent_stats", area="2300", bedrooms=5, dwelling_type="unit")
    assert "error" not in r and r["available"] is False and r["reason"] == "no_rows"
    assert r["n"] == 0 and r["median_weekly_aud"] is None


@pytest.mark.parametrize(
    "area, state",
    [
        ("2500", None),  # no rows for this postcode
        ("Newcastle", None),  # a suburb: the suburb table has not been supplied
        ("3220", None),  # Victoria
        ("2300", "VIC"),
        ("1999", None),
        ("3000", "NSW"),
        ("2300'; DROP TABLE rent.nsw_bond_lodgements; --", None),
    ],
)
def test_uncovered_areas_are_out_of_coverage(
    clean: Path, server: Any, area: str, state: str | None
) -> None:
    add(clean, [500] * 5)
    r = call(server, "rent_stats", area=area, bedrooms=3, dwelling_type="house", state=state)
    assert error_code(r) == "OUT_OF_COVERAGE" and r["error"]["retryable"] is False
    with connect(clean, "fairrent_loader") as conn:  # the table survived
        row = conn.execute("SELECT count(*) FROM rent.nsw_bond_lodgements").fetchone()
        assert row is not None and row[0] == 5


def test_an_empty_database_is_out_of_coverage(clean: Path, server: Any) -> None:
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    assert error_code(r) == "OUT_OF_COVERAGE"


def test_a_postcode_sent_as_a_number_works(clean: Path, server: Any) -> None:
    add(clean, [500] * 5)
    r = call(server, "rent_stats", area=2300, bedrooms=3, dwelling_type="house")
    assert r["n"] == 5


def test_pool_adjacent_changes_nothing_and_says_so(clean: Path, server: Any) -> None:
    add(clean, [500] * 5)
    r = call(
        server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house", pool_adjacent=True
    )
    assert r["matched"]["pooled"] is False and any("could not be pooled" in n for n in r["notes"])


# --- compare ----------------------------------------------------------------------------------


def twenty_five(clean: Path) -> list[int]:
    rents = [400 + 10 * i for i in range(25)]  # 400..640
    add(clean, rents)
    return rents


def test_compare_gives_percentile_range_and_band(clean: Path, server: Any) -> None:
    rents = twenty_five(clean)
    q = statistics.quantiles(rents, n=4, method="inclusive")  # 460, 520, 580
    base = {"area": "2300", "bedrooms": 3, "dwelling_type": "house"}
    r = call(server, "compare_rent", asking=520, **base)
    assert r["n"] == 25 and r["median_weekly_aud"] == 520
    assert r["fair_range"] == {"low": 460, "high": 580, "kind": "observed_iqr"}
    assert r["band"] == "within" and r["band_basis"] == "quartiles"
    assert r["percentile"] == 50  # 12 below + 0.5 * 1 equal of 25 = 50
    assert (r["asking_vs_median_aud"], r["asking_vs_median_pct"]) == (0, 0.0)
    assert (r["asking_vs_p25_aud"], r["asking_vs_p75_aud"]) == (60, -60)
    assert q == [460, 520, 580]
    assert r["indicative_range"] is None


@pytest.mark.parametrize(
    ("asking", "band"),
    [
        (459, "below"),
        (460, "within"),
        (580, "within"),
        (581, "above"),
        (400, "below"),
        (900, "above"),
    ],
)
def test_band_edges_follow_the_quartiles_and_percentile_is_mid_rank(
    clean: Path, server: Any, asking: int, band: str
) -> None:
    rents = twenty_five(clean)
    below = sum(1 for x in rents if x < asking)
    equal = sum(1 for x in rents if x == asking)
    expected = int((100 * (below + 0.5 * equal) / 25) + 0.5)  # independent float oracle
    r = call(server, "compare_rent", asking=asking, area="2300", bedrooms=3, dwelling_type="house")
    assert r["band"] == band
    assert r["percentile"] == expected


def test_compare_percentage_and_dollar_differences(clean: Path, server: Any) -> None:
    add(clean, [600] * 25)
    r = call(server, "compare_rent", asking=690, area="2300", bedrooms=3, dwelling_type="house")
    assert (r["asking_vs_median_aud"], r["asking_vs_median_pct"]) == (90, 15.0)
    low = call(server, "compare_rent", asking=450, area="2300", bedrooms=3, dwelling_type="house")
    assert (low["asking_vs_median_aud"], low["asking_vs_median_pct"]) == (-150, -25.0)


def test_below_twenty_records_gives_no_verdict(clean: Path, server: Any) -> None:
    add(clean, [500 + 5 * i for i in range(12)])
    r = call(server, "compare_rent", asking=900, area="2300", bedrooms=3, dwelling_type="house")
    assert r["n"] == 12 and r["asking_vs_median_aud"] is not None and r["p25"] is not None
    for field in ("band", "band_basis", "percentile", "fair_range", "asking_vs_p25_aud"):
        assert r[field] is None, field
    assert r["null_reason"] == "n<20"


def test_below_eight_records_gives_only_the_median_comparison(clean: Path, server: Any) -> None:
    add(clean, [500, 520, 540])
    r = call(server, "compare_rent", asking=700, area="2300", bedrooms=3, dwelling_type="house")
    assert r["asking_vs_median_aud"] == 180 and r["p25"] is None and r["band"] is None
    assert r["null_reason"] == "n<8"


def test_compare_with_no_rows_has_no_comparison(clean: Path, server: Any) -> None:
    add(clean, [500] * 5)
    r = call(server, "compare_rent", asking=700, area="2300", bedrooms=6, dwelling_type="unit")
    assert r["available"] is False and r["asking_vs_median_aud"] is None and r["band"] is None


def test_float_asking_with_no_fraction_is_accepted(clean: Path, server: Any) -> None:
    add(clean, [500] * 5)
    r = call(server, "compare_rent", asking=650.0, area="2300", bedrooms=3, dwelling_type="house")
    assert r["asking_weekly_aud"] == 650


# --- nearby -----------------------------------------------------------------------------------


def test_nearby_is_empty_until_adjacency_is_supplied(clean: Path, server: Any) -> None:
    add(clean, [500] * 5)
    r = call(server, "nearby_areas", area="2300")
    assert r["nearby"] == [] and r["reason"] == "no_adjacency_data"
    assert r["source"] == "nsw_bonds" and "basis" not in r  # not the common envelope


def test_nearby_uses_a_supplied_table_and_max_results(clean: Path) -> None:
    add(clean, [500] * 5)
    custom = adapter.NswBondAdapter(
        db.tools_connector(env_for(clean)), {"2300": ["2304", "2290", "2303"]}
    )
    r = custom.nearby(area="2300", state=None, max_results=2)
    assert [n["area"] for n in r["nearby"]] == ["2304", "2290"] and "reason" not in r


def test_the_shipped_adjacency_file_is_empty_and_says_why() -> None:
    assert adapter._load_adjacency() == {}


# --- validation, errors, safety ---------------------------------------------------------------

BASE: dict[str, Any] = {"area": "2300", "bedrooms": 3, "dwelling_type": "house"}


@pytest.mark.parametrize(
    "change",
    [
        {"bedrooms": 7},
        {"bedrooms": -1},
        {"bedrooms": True},
        {"bedrooms": "3"},
        {"bedrooms": 2.5},
        {"dwelling_type": "castle"},
        {"dwelling_type": None},
        {"window_months": 2},
        {"window_months": 25},
        {"window_months": "6"},
        {"pool_adjacent": "yes"},
        {"state": "QLD"},
        {"area": ""},
        {"area": "x" * 101},
        {"area": None},
        {"area": ["2300"]},
    ],
)
def test_bad_stats_input_is_invalid_input_and_never_echoed(
    clean: Path, server: Any, change: dict[str, Any]
) -> None:
    r = call(server, "rent_stats", **{**BASE, **change})
    assert error_code(r) == "INVALID_INPUT" and r["error"]["retryable"] is False
    assert "x" * 50 not in r["error"]["message"]


@pytest.mark.parametrize("asking", [49, 5001, "650", 650.5, None, True, -5, 0])
def test_bad_asking_is_invalid_input(clean: Path, server: Any, asking: Any) -> None:
    assert error_code(call(server, "compare_rent", asking=asking, **BASE)) == "INVALID_INPUT"


@pytest.mark.parametrize("max_results", [0, 11, "5", True, 2.5])
def test_bad_max_results_is_invalid_input(clean: Path, server: Any, max_results: Any) -> None:
    assert error_code(call(server, "nearby_areas", area="2300", max_results=max_results)) == (
        "INVALID_INPUT"
    )


def test_unreachable_database_is_a_retryable_error_without_driver_text(clean: Path) -> None:
    bad = {**env_for(clean), "FAIRRENT_DB_HOST": "/nonexistent-dir"}
    s = mcp_server.build_server(db.tools_connector(bad))
    r = call(s, "rent_stats", **BASE)
    assert error_code(r) == "DB_UNAVAILABLE" and r["error"]["retryable"] is True
    assert "nonexistent" not in str(r) and "connection" not in r["error"]["message"].lower()


def test_a_query_timeout_is_a_retryable_error(clean: Path) -> None:
    add(clean, [500] * 5)

    def slow() -> psycopg.Connection[Any]:
        conn = db.tools_connector(env_for(clean))()
        conn.execute("SET statement_timeout = '1ms'")
        conn.execute("SET lock_timeout = '1ms'")
        return conn

    # force the aggregate to take longer than the timeout
    original = adapter._STATS_SQL
    adapter._STATS_SQL = original.replace(
        "SELECT count(*),", "SELECT pg_sleep(0.2)::text::int4 * 0 + count(*),"
    )
    try:
        s = mcp_server.build_server(slow)
        r = call(s, "rent_stats", **BASE)
    finally:
        adapter._STATS_SQL = original
    assert error_code(r) == "TIMEOUT" and r["error"]["retryable"] is True


def test_an_unexpected_failure_is_a_structured_internal_error(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add(clean, [500] * 5)
    s = mcp_server.build_server(db.tools_connector(env_for(clean)))

    def boom(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(adapter.NswBondAdapter, "rent_stats", boom)
    r = call(s, "rent_stats", **BASE)
    assert error_code(r) == "INTERNAL" and "secret" not in str(r)


def test_the_tools_role_cannot_write_even_with_read_only_mode_switched_off(clean: Path) -> None:
    """Privileges, not only the read-only default, stop writes (AC-57)."""
    with db.tools_connector(env_for(clean))() as conn:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute("CREATE TEMP TABLE t (a int)")
        conn.execute("SET default_transaction_read_only = off")  # a session may do this
        for sql in (
            "INSERT INTO rent.nsw_bond_lodgements (postcode) VALUES ('2300')",
            "DELETE FROM rent.nsw_bond_lodgements",
            "UPDATE rent.nsw_bond_lodgements SET postcode = '2000'",
            "CREATE TABLE rent.x (a int)",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)  # type: ignore[call-overload]  # fixed test statements


def test_tools_write_nothing_to_stdout(clean: Path, server: Any) -> None:
    add(clean, [500] * 25)
    out = io.StringIO()
    with redirect_stdout(out):
        call(server, "rent_stats", **BASE)
        call(server, "compare_rent", asking=600, **BASE)
        call(server, "nearby_areas", area="2300")
        call(server, "rent_stats", **{**BASE, "bedrooms": 99})
    assert out.getvalue() == ""


def test_the_server_works_over_real_stdio_with_a_clean_protocol_stream(clean: Path) -> None:
    """Spawns the server as a child: a stray print would corrupt the stream and fail this."""
    add(clean, [500] * 25)
    transport = StdioTransport(
        command=sys.executable,
        args=["-m", "fairrent.mcp.server"],
        env={**env_for(clean), "PATH": "/usr/bin:/bin", "PYTHONPATH": str(Path("src").resolve())},
    )

    async def go() -> dict[str, Any]:
        async with Client(transport) as client:
            tools = {t.name for t in await client.list_tools()}
            assert tools == {"rent_stats", "compare_rent", "nearby_areas"}
            result = await client.call_tool("rent_stats", BASE)
            assert result.structured_content is not None
            return dict(result.structured_content)

    assert asyncio.run(go())["n"] == 25


def test_the_server_refuses_to_start_without_its_settings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in db.TOOLS_ENV:
        monkeypatch.delenv(name, raising=False)
    assert mcp_server.main() == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "FAIRRENT_DB_HOST" in captured.err


def test_the_server_reads_only_its_own_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, str] = {}

    def fake(env: Any) -> Any:
        seen.update(env)
        raise dbconfig.DbConfigError("stop here")

    monkeypatch.setenv("GEMINI_API_KEY", "should-not-be-read")
    monkeypatch.setenv("FAIRRENT_API_PASSWORD", "should-not-be-read")
    monkeypatch.setenv("FAIRRENT_DB_HOST", "/x")
    monkeypatch.setattr(db, "tools_connector", fake)
    mcp_server.main()
    assert set(seen) <= set(db.TOOLS_ENV) and "GEMINI_API_KEY" not in seen


def test_money_helpers() -> None:
    from decimal import Decimal

    assert adapter.whole(Decimal("567.50")) == 568 and adapter.whole(Decimal("567.49")) == 567
    assert adapter.whole(None) is None
    assert adapter.month_start(date(2026, 11, 1), 6) == date(2026, 6, 1)
    assert adapter.month_start(date(2026, 2, 1), 6) == date(2025, 9, 1)
    assert adapter.month_end(date(2026, 12, 1)) == date(2026, 12, 31)
    assert adapter.month_end(date(2028, 2, 1)) == date(2028, 2, 29)
    assert adapter.percentile_mid_rank(below=12, equal=1, n=25) == 50
    assert adapter.percentile_mid_rank(below=0, equal=0, n=25) == 0
    assert adapter.percentile_mid_rank(below=1, equal=1, n=3) == 50  # exactly 50.0
    assert adapter.percentile_mid_rank(below=1, equal=0, n=8) == 13  # 12.5 rounds half up


@pytest.mark.parametrize(
    ("n", "quartiles", "verdict"),
    [(7, False, False), (8, True, False), (19, True, False), (20, True, True)],
)
def test_sample_size_thresholds_are_exact(
    clean: Path, server: Any, n: int, quartiles: bool, verdict: bool
) -> None:
    add(clean, [500 + 3 * i for i in range(n)])
    r = call(server, "compare_rent", asking=520, area="2300", bedrooms=3, dwelling_type="house")
    assert r["n"] == n
    assert (r["p25"] is not None) is quartiles and (r["min"] is not None) is quartiles
    assert (r["band"] is not None) is verdict and (r["percentile"] is not None) is verdict
    assert (r["fair_range"] is not None) is verdict
    assert r["low_sample"] is (n < 20)


def test_the_server_does_not_import_the_cli_the_fetcher_or_the_agent() -> None:
    """ARCHITECTURE: mcp/ never imports cli (it prints to stdout), fetch/ or agent/."""
    import subprocess

    code = (
        "import sys, fairrent.mcp.server; "
        "bad = [m for m in sys.modules if m.startswith(('fairrent.cli', 'fairrent.fetch', "
        "'fairrent.agent', 'fairrent.loaders'))]; "
        "assert not bad, bad"
    )
    done = subprocess.run(  # noqa: S603 - fixed arguments
        [sys.executable, "-I", "-c", code],
        env={"PYTHONPATH": str(Path("src").resolve())},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def test_adapters_do_not_import_the_mcp_layer() -> None:
    root = Path("src/fairrent/adapters")
    for path in root.glob("*.py"):
        assert "fairrent.mcp" not in path.read_text(encoding="utf-8"), path


def test_too_many_lookups_at_once_is_a_retryable_busy_error(clean: Path) -> None:
    add(clean, [500] * 5)
    custom = adapter.NswBondAdapter(db.tools_connector(env_for(clean)))
    monkey_wait = adapter.BUSY_WAIT_SECONDS
    adapter.BUSY_WAIT_SECONDS = 0.05
    try:
        for _ in range(adapter.MAX_CONCURRENT):
            assert custom._slots.acquire(blocking=False)
        with pytest.raises(adapter.AdapterError) as caught:
            custom.nearby(area="2300", state=None, max_results=1)
    finally:
        adapter.BUSY_WAIT_SECONDS = monkey_wait
    assert caught.value.code == "DB_UNAVAILABLE" and caught.value.retryable is True
    for _ in range(adapter.MAX_CONCURRENT):  # slots are released after normal calls
        custom._slots.release()
    assert custom.nearby(area="2300", state=None, max_results=1)["nearby"] == []
    for _ in range(adapter.MAX_CONCURRENT + 1):
        custom.nearby(area="2300", state=None, max_results=1)


# --- review follow-ups ------------------------------------------------------------------------


def test_cents_and_half_dollar_quartiles_round_half_up_and_band_uses_the_reported_range(
    clean: Path, server: Any
) -> None:
    # 20 rents; p25 interpolates to 460.5 and p75 to 580.5, so the reported range is 461..581
    rents = [400 + 10 * i for i in range(21)]  # 400..600 (21 values): p25 = 450, p75 = 550
    rents = [float(r) + 0.5 if r in (450, 550) else float(r) for r in rents]
    add(clean, rents)
    base = {"area": "2300", "bedrooms": 3, "dwelling_type": "house"}
    q = statistics.quantiles(rents, n=4, method="inclusive")
    r = call(server, "compare_rent", asking=500, **base)
    assert r["fair_range"]["low"] == int(q[0] + 0.5) and r["fair_range"]["high"] == int(q[2] + 0.5)
    # band is decided on the whole-dollar range that is shown, so it always agrees with it
    low, high = r["fair_range"]["low"], r["fair_range"]["high"]
    assert call(server, "compare_rent", asking=low - 1, **base)["band"] == "below"
    assert call(server, "compare_rent", asking=low, **base)["band"] == "within"
    assert call(server, "compare_rent", asking=high, **base)["band"] == "within"
    assert call(server, "compare_rent", asking=high + 1, **base)["band"] == "above"


def test_cents_in_the_median_round_half_up(clean: Path, server: Any) -> None:
    add(clean, [567.45, 567.55] * 4)
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    assert r["median_weekly_aud"] == 568  # 567.50 exactly, half up


def test_ties_in_the_percentile(clean: Path, server: Any) -> None:
    add(clean, [600] * 25)
    r = call(server, "compare_rent", asking=600, area="2300", bedrooms=3, dwelling_type="house")
    assert r["percentile"] == 50 and r["band"] == "within"
    r = call(server, "compare_rent", asking=599, area="2300", bedrooms=3, dwelling_type="house")
    assert r["percentile"] == 0
    r = call(server, "compare_rent", asking=601, area="2300", bedrooms=3, dwelling_type="house")
    assert r["percentile"] == 100


def test_windows_across_new_year_and_december(clean: Path, server: Any) -> None:
    add(clean, [500] * 3, month=date(2026, 12, 1))
    add(clean, [500] * 3, month=date(2025, 1, 1))
    add(clean, [500] * 3, month=date(2024, 12, 1))
    base = {"area": "2300", "bedrooms": 3, "dwelling_type": "house"}
    r = call(server, "rent_stats", **base, window_months=24)
    assert r["period"] == {"from": "2025-01-01", "to": "2026-12-31"} and r["n"] == 6
    assert call(server, "rent_stats", **base, window_months=23)["n"] == 3
    assert call(server, "rent_stats", **base, window_months=3)["period"]["from"] == "2026-10-01"


def test_a_window_with_missing_months_says_so(clean: Path, server: Any) -> None:
    add(clean, [500] * 4)  # Nov
    add(clean, [500] * 4, month=date(2026, 9, 1))  # Oct is missing
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house", window_months=3)
    assert r["months_present"] == 2
    assert r["notes"] == ["Based on 8 leases from Sep 2026 to Nov 2026."]


def test_one_lease_is_singular_and_a_full_window_has_no_note(clean: Path, server: Any) -> None:
    base = {"area": "2300", "bedrooms": 3, "dwelling_type": "house"}
    add(clean, [500], month=date(2026, 9, 1))
    one = call(server, "rent_stats", **base, window_months=3)
    assert one["notes"] == ["Based on 1 lease in Sep 2026."]
    add(clean, [500], month=date(2026, 10, 1))
    add(clean, [500])
    full = call(server, "rent_stats", **base, window_months=3)
    assert full["months_present"] == 3 and "notes" not in full


def test_several_leases_in_one_month_say_so(clean: Path, server: Any) -> None:
    add(clean, [500] * 5)
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house", window_months=3)
    assert r["notes"] == ["Based on 5 leases in Nov 2026."]


def test_rows_outside_the_window_never_affect_a_result(clean: Path, server: Any) -> None:
    base = {"area": "2300", "bedrooms": 3, "dwelling_type": "house"}
    add(clean, [500] * 25)  # Nov 2026
    before = call(server, "compare_rent", asking=450, **base, window_months=24)
    for month in (date(2024, 11, 1), date(2023, 12, 1), date(2022, 10, 1)):  # all before the window
        add(clean, [100, 900, 5000] * 10, month=month)
    after = call(server, "compare_rent", asking=450, **base, window_months=24)
    assert after == before
    assert after["n"] == 25 and after["months_present"] == 1
    assert after["period"]["from"] == "2024-12-01"
    with connect(clean, "fairrent_loader") as conn:  # the old rows really are loaded
        row = conn.execute("SELECT count(*) FROM rent.nsw_bond_lodgements").fetchone()
    assert row is not None and row[0] == 25 + 90


def test_the_data_as_of_month_is_global_and_a_stale_postcode_is_empty_not_stale(
    clean: Path, server: Any
) -> None:
    add(clean, [500] * 5)  # 2300 in Nov
    add(clean, [500] * 5, postcode="2250", month=date(2026, 1, 1))  # 2250 has only January
    r = call(server, "rent_stats", area="2250", bedrooms=3, dwelling_type="house")
    assert r["data_as_of"] == "2026-11-01" and r["available"] is False and r["reason"] == "no_rows"


def test_metadata_comes_from_the_newest_file_only(clean: Path, server: Any) -> None:
    add(clean, [500] * 5, month=date(2026, 10, 1))
    with connect(clean, "fairrent_loader") as conn:
        conn.execute("UPDATE rent.nsw_bond_lodgements SET licence = 'ZZZ old licence'")
    add(clean, [500] * 5)
    r = call(server, "rent_stats", area="2300", bedrooms=3, dwelling_type="house")
    assert r["licence"] == "CC BY 4.0"  # not the alphabetically-last 'ZZZ' from the older file


def test_asking_vs_median_rounds_ties_away_from_zero_and_is_pinned() -> None:
    assert adapter.asking_vs_median(700, 600) == (100, 16.7)
    assert adapter.asking_vs_median(500, 600) == (-100, -16.7)
    assert adapter.asking_vs_median(601, 600) == (1, 0.2)  # 0.1666...
    assert adapter.asking_vs_median(2, 16) == (-14, -87.5)
    assert adapter.asking_vs_median(8, 16)[1] == -50.0
    assert adapter.asking_vs_median(1001, 800)[1] == 25.1  # 25.125 -> 25.1
    assert adapter.asking_vs_median(799, 800)[1] == -0.1  # -0.125 -> -0.1 (away from zero)


def test_compare_with_no_rows_reports_the_sample_rule(clean: Path, server: Any) -> None:
    add(clean, [500] * 5)
    r = call(server, "compare_rent", asking=700, area="2300", bedrooms=6, dwelling_type="unit")
    assert r["n"] == 0 and r["null_reason"] == "n<8"


@pytest.mark.parametrize("tool", ["compare_rent", "nearby_areas"])
def test_state_and_area_validation_on_every_tool(clean: Path, server: Any, tool: str) -> None:
    extra = (
        {"asking": 600, "bedrooms": 3, "dwelling_type": "house"} if tool == "compare_rent" else {}
    )
    assert error_code(call(server, tool, area="2300", state="QLD", **extra)) == "INVALID_INPUT"
    assert error_code(call(server, tool, area=["2300"], **extra)) == "INVALID_INPUT"
    assert error_code(call(server, tool, area="2300", state="VIC", **extra)) == "OUT_OF_COVERAGE"


def test_missing_and_unknown_arguments_are_structured_without_echoing_values(
    clean: Path, server: Any
) -> None:
    r = call(server, "rent_stats", area="SECRET-VALUE-123", bedrooms=3)
    assert error_code(r) == "INVALID_INPUT" and "SECRET-VALUE-123" not in str(r)
    assert "dwelling_type" in r["error"]["message"]
    r = call(server, "rent_stats", **BASE, bogus="HOSTILE-VALUE-456")
    assert error_code(r) == "INVALID_INPUT" and "HOSTILE-VALUE-456" not in str(r)
    assert "bogus" in r["error"]["message"]
    assert error_code(call(server, "compare_rent")) == "INVALID_INPUT"


def test_the_tools_connector_applies_the_same_host_and_tls_rules() -> None:
    base = {"FAIRRENT_TOOLS_PASSWORD": "p" * 20}
    remote = db.tools_connector.__wrapped__ if hasattr(db.tools_connector, "__wrapped__") else None
    assert remote is None  # plain function; the rules live in dbconfig
    args = dbconfig.connection_args(
        {**base, "FAIRRENT_DB_HOST": "db.example.com"},
        role=db.TOOLS_ROLE,
        credential_var="FAIRRENT_TOOLS_PASSWORD",
    )
    assert args["sslmode"] == "verify-full" and args["user"] == "fairrent_tools"
    for bad in (
        {"FAIRRENT_DB_HOST": "a,b"},
        {"FAIRRENT_DB_HOST": "db.example.com", "FAIRRENT_DB_SSLMODE": "require"},
        {"FAIRRENT_DB_HOST": "/sock", "FAIRRENT_DB_SSLMODE": "prefer"},
        {"FAIRRENT_DB_HOST": "/sock", "FAIRRENT_DB_PORT": "99999"},
        {"FAIRRENT_DB_HOST": "/sock", "FAIRRENT_DB_PORT": "x"},
        {"FAIRRENT_DB_HOST": "/sock", "FAIRRENT_TOOLS_PASSWORD": ""},
        {"FAIRRENT_DB_HOST": ""},
    ):
        with pytest.raises(dbconfig.DbConfigError):
            db.tools_connector({**base, **bad})


# ---- DECISION K9: TLS off only on a literal loopback host (ADR-0012) -------------------------

_TLS_BASE = {"FAIRRENT_TOOLS_PASSWORD": "p" * 20, "FAIRRENT_DB_SSLMODE": "disable"}


def _args(host: str, **extra: str) -> dict[str, Any]:
    return dbconfig.connection_args(
        {**_TLS_BASE, "FAIRRENT_DB_HOST": host, **extra},
        role="fairrent_tools",
        credential_var="FAIRRENT_TOOLS_PASSWORD",
    )


@pytest.mark.parametrize(
    ("host", "pinned"),
    [("127.0.0.1", "127.0.0.1"), ("::1", "::1"), ("localhost", "127.0.0.1")],
)
def test_tls_off_is_allowed_on_literal_loopback_and_pinned_to_the_ip(
    host: str, pinned: str
) -> None:
    args = _args(host)
    assert args["sslmode"] == "disable" and args["hostaddr"] == pinned and args["host"] == host


def test_tls_off_is_allowed_on_a_socket_path_without_a_pin() -> None:
    args = _args("/var/run/postgresql")
    assert args["sslmode"] == "disable" and "hostaddr" not in args


@pytest.mark.parametrize(
    "host",
    [
        "db.example.com",  # remote
        "10.0.0.5",
        "[::1]",  # spelling variants of loopback are not loopback
        "0:0:0:0:0:0:0:1",
        "127.0.0.2",
        "127.1",
        "localhost.",
        "LOCALHOST",
        "Localhost",
        " 127.0.0.1x",
        "localhost,db.example.com",
        "localtest.me",  # a public name that resolves to 127.0.0.1: no DNS-based exceptions
        "127.0.0.1.nip.io",
    ],
)
def test_tls_off_is_refused_for_everything_that_is_not_literal_loopback(host: str) -> None:
    with pytest.raises(dbconfig.DbConfigError):
        _args(host)


@pytest.mark.parametrize("variable", ["PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"])
def test_tls_off_is_refused_when_libpq_could_redirect_the_connection(variable: str) -> None:
    with pytest.raises(dbconfig.DbConfigError, match=variable):
        _args("localhost", **{variable: "203.0.113.9"})


@pytest.mark.parametrize("mode", ["prefer", "allow", "nonsense"])
@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "/sock", "db.example.com"])
def test_prefer_and_allow_are_refused_everywhere(host: str, mode: str) -> None:
    with pytest.raises(dbconfig.DbConfigError):
        _args(host, FAIRRENT_DB_SSLMODE=mode)


def test_the_error_names_the_setting_and_never_the_value() -> None:
    with pytest.raises(dbconfig.DbConfigError) as info:
        _args("db.secret-host.example")
    assert "FAIRRENT_DB_SSLMODE" in str(info.value) and "secret-host" not in str(info.value)


def test_other_modes_are_unchanged_by_the_loopback_rule() -> None:
    remote = {"FAIRRENT_TOOLS_PASSWORD": "p" * 20, "FAIRRENT_DB_HOST": "db.example.com"}
    assert (
        dbconfig.connection_args(
            remote, role="fairrent_tools", credential_var="FAIRRENT_TOOLS_PASSWORD"
        )["sslmode"]
        == "verify-full"
    )
    local = {**remote, "FAIRRENT_DB_HOST": "localhost"}
    assert "hostaddr" not in dbconfig.connection_args(
        local, role="fairrent_tools", credential_var="FAIRRENT_TOOLS_PASSWORD"
    )


def test_the_server_process_refuses_tls_off_when_a_redirect_variable_is_set(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for key, value in {
        "FAIRRENT_DB_HOST": "localhost",
        "FAIRRENT_DB_SSLMODE": "disable",
        "FAIRRENT_TOOLS_PASSWORD": "p" * 20,
        "PGHOSTADDR": "203.0.113.9",
    }.items():
        monkeypatch.setenv(key, value)
    assert mcp_server.main() == 2
    err = capsys.readouterr().err
    assert "PGHOSTADDR" in err and "203.0.113.9" not in err


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1\x00",
        "::1%lo",
        "127.0.0.1\x00.evil",
        "\u0661\u0662\u0667.0.0.1",
        "::ffff:127.0.0.1",
    ],
)
def test_tls_off_refuses_nul_zone_id_and_lookalike_hosts(host: str) -> None:
    with pytest.raises(dbconfig.DbConfigError):
        _args(host)


@pytest.mark.parametrize("padded", [" 127.0.0.1", "127.0.0.1 ", "\tlocalhost\n", " ::1 "])
def test_tls_off_pins_the_stripped_loopback_host(padded: str) -> None:
    args = _args(padded)
    assert args["host"] == padded.strip() and args["hostaddr"] in {"127.0.0.1", "::1"}

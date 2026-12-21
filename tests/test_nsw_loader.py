"""NSW bond loader (SPEC 9.2): cleaning, the 5% rule, idempotent reload, role and SQL safety.

Synthetic files only. The DB tests use the throwaway local cluster from test_db.py (skipped if
initdb is missing; REQUIRE_PG=1 turns that skip into a failure).
"""

from __future__ import annotations

import dataclasses
import io
import logging
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from fairrent.fetch import run
from fairrent.fetch.sources import Source, load_sources
from fairrent.fetch.store import Store
from fairrent.loaders import nsw_bond
from fairrent.loaders.nsw_bond import LoadError
from pgsupport import DBNAME, ENV, connect

PERIOD = "2026-11"
HEADER = ["Lodgement Date", "Postcode", "Dwelling Type", "Bedrooms", "Weekly Rent"]


def source() -> Source:
    return load_sources(Path("config/sources.toml"))["nsw_bonds"]


def good(**over: Any) -> list[Any]:
    row: dict[str, Any] = {
        "date": datetime(2026, 11, 5),
        "postcode": 2300,
        "dwelling": "H",
        "bedrooms": "3",
        "rent": "650",
    }
    row.update(over)
    return list(row.values())


def book(rows: list[list[Any]], header: list[str] | None = None) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Nov26 Rental Bond Lodgments"
    ws.append(["Rental bond lodgements, November 2026"])
    ws.append([])
    ws.append(header or HEADER)
    for row in rows:
        ws.append(row)
    wb.create_sheet("Definitions")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write(tmp: Path, rows: list[list[Any]], period: str = PERIOD) -> Path:
    folder = tmp / "data" / "raw" / "nsw_bonds" / period
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "nsw_bonds.xlsx"
    path.write_bytes(book(rows))
    return path


# ---- parsing and cleaning ---------------------------------------------------------------------


def test_a_clean_row_is_normalised(tmp_path: Path) -> None:
    parsed = nsw_bond.parse(write(tmp_path, [good()]), source(), PERIOD)
    assert parsed.total == 1 and parsed.rejected == {}
    row = parsed.rows[0]
    assert row.lodgement_month == date(2026, 11, 1)
    assert (row.postcode, row.dwelling_type, row.bedrooms) == ("2300", "house", 3)
    assert row.weekly_rent == Decimal("650.00") and row.dup_seq == 1
    assert len(row.row_hash) == 64


@pytest.mark.parametrize(
    ("code", "expected"), [("F", "unit"), ("H", "house"), ("T", "house"), ("O", "other")]
)
def test_dwelling_codes_are_mapped(tmp_path: Path, code: str, expected: str) -> None:
    parsed = nsw_bond.parse(write(tmp_path, [good(dwelling=code)]), source(), PERIOD)
    assert parsed.rows[0].dwelling_type == expected


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"dwelling": "5"}, "invalid_dwelling"),
        ({"dwelling": "H'; DROP TABLE rent.nsw_bond_lodgements; --"}, "invalid_dwelling"),
        ({"dwelling": None}, "invalid_dwelling"),
        ({"bedrooms": "11"}, "bedrooms"),
        ({"bedrooms": "-1"}, "bedrooms"),
        ({"bedrooms": "2.5"}, "bedrooms"),
        ({"bedrooms": None}, "bedrooms"),
        ({"rent": "49.99"}, "rent"),
        ({"rent": "5000.01"}, "rent"),
        ({"rent": "abc"}, "rent"),
        ({"rent": "1e3"}, "rent"),
        ({"rent": None}, "rent"),
        ({"postcode": 1999}, "postcode"),
        ({"postcode": 3000}, "postcode"),
        ({"postcode": "23O0"}, "postcode"),
        ({"postcode": "02300"}, "postcode"),  # text postcodes are exactly four digits
        ({"postcode": True}, "postcode"),
        ({"bedrooms": True}, "bedrooms"),
        ({"rent": True}, "rent"),
        ({"postcode": "2300; DROP TABLE x"}, "postcode"),
        ({"postcode": None}, "postcode"),
        ({"date": "05/11/2026"}, "date"),  # text dates are ambiguous: refused
        ({"date": datetime(2026, 10, 31)}, "date"),  # outside the file's month
        ({"date": datetime(2026, 12, 1)}, "date"),
        ({"date": None}, "date"),
    ],
)
def test_each_rule_rejects_and_counts_its_reason(
    tmp_path: Path, override: dict[str, Any], reason: str
) -> None:
    rows = [good()] * 5 + [good(**override)]
    parsed = nsw_bond.parse(write(tmp_path, rows), source(), PERIOD)
    assert parsed.total == 6 and len(parsed.rows) == 5
    assert parsed.rejected == {reason: 1}


@pytest.mark.parametrize(
    ("override", "column"),
    [
        ({"dwelling": "U"}, "unknown_dwelling"),
        ({"bedrooms": "U"}, "unknown_bedrooms"),
        ({"rent": "U"}, "unknown_rent"),
        ({"dwelling": " U ", "bedrooms": "U", "rent": "U"}, "unknown_dwelling"),
    ],
)
def test_u_markers_are_unknown_not_rejected_and_never_loaded(
    tmp_path: Path, override: dict[str, Any], column: str
) -> None:
    parsed = nsw_bond.parse(write(tmp_path, [good()] * 5 + [good(**override)]), source(), PERIOD)
    assert len(parsed.rows) == 5 and parsed.rejected == {} and parsed.unknown == {column: 1}


def test_a_bad_value_beats_a_u_marker_in_the_same_row(tmp_path: Path) -> None:
    parsed = nsw_bond.parse(
        write(tmp_path, [good()] * 5 + [good(dwelling="U", rent="abc")]), source(), PERIOD
    )
    assert parsed.rejected == {"rent": 1} and parsed.unknown == {}


def test_the_unknown_marker_comes_from_the_source_config(tmp_path: Path) -> None:
    other = dataclasses.replace(source(), rent_unknown_values=("n/a",))
    parsed = nsw_bond.parse(write(tmp_path, [good()] * 5 + [good(dwelling="U")]), other, PERIOD)
    assert parsed.rejected == {"invalid_dwelling": 1}  # U is no longer a marker: it is a bad code


def test_the_unknown_cap_is_ten_percent_and_bad_stays_five() -> None:
    nsw_bond.check_reject_rate(total=100, rejected=0, valid=90, unknown=10)
    with pytest.raises(LoadError, match="unknown"):
        nsw_bond.check_reject_rate(total=100, rejected=0, valid=89, unknown=11)
    nsw_bond.check_reject_rate(total=100, rejected=5, valid=85, unknown=10)
    with pytest.raises(LoadError, match="rejected"):
        nsw_bond.check_reject_rate(total=100, rejected=6, valid=84, unknown=10)


@pytest.mark.parametrize(
    ("override", "expected_rejected", "expected_unknown"),
    [
        ({"dwelling": "U", "bedrooms": "x"}, {"bedrooms": 1}, {}),
        ({"bedrooms": "U", "rent": "abc"}, {"rent": 1}, {}),
        ({"bedrooms": "U", "rent": "U"}, {}, {"unknown_bedrooms": 1}),
        ({"dwelling": "U", "bedrooms": "U", "rent": "U"}, {}, {"unknown_dwelling": 1}),
        (
            {"date": None, "postcode": None, "dwelling": None, "bedrooms": None, "rent": None},
            None,
            None,
        ),
    ],
)
def test_mixed_unknown_and_bad_cells_follow_the_precedence_rules(
    tmp_path: Path, override: dict[str, Any], expected_rejected: Any, expected_unknown: Any
) -> None:
    parsed = nsw_bond.parse(write(tmp_path, [good()] * 5 + [good(**override)]), source(), PERIOD)
    if expected_rejected is None:  # a fully blank row is skipped, not counted
        assert parsed.total == 5 and not parsed.rejected and not parsed.unknown
    else:
        assert (parsed.rejected, parsed.unknown) == (expected_rejected, expected_unknown)


def test_a_marker_that_equals_a_dwelling_code_is_refused(tmp_path: Path) -> None:
    clash = dataclasses.replace(source(), rent_unknown_values=("U", "F"))
    with pytest.raises(LoadError, match="clashes"):
        nsw_bond.parse(write(tmp_path, [good()]), clash, PERIOD)


def test_an_all_unknown_file_fails_with_no_valid_rows(clean: Path, tmp_path: Path) -> None:
    with pytest.raises(LoadError, match="no valid"):
        load(clean, write(tmp_path, [good(rent="U")] * 20))


def test_over_the_unknown_cap_writes_nothing_and_keeps_the_old_rows(
    clean: Path, tmp_path: Path
) -> None:
    load(clean, write(tmp_path, [good()] * 30))
    heavy = write(tmp_path, [good()] * 80 + [good(bedrooms="U")] * 20)  # 20% > 10%
    with pytest.raises(LoadError, match="unknown"):
        load(clean, heavy)
    assert count(clean) == 30


def test_rounding_is_half_up_and_whole_dollars_are_unchanged(tmp_path: Path) -> None:
    rows = [good(rent="650.005"), good(rent="650.015"), good(rent="650.994")]
    parsed = nsw_bond.parse(write(tmp_path, rows), source(), PERIOD)
    assert [r.weekly_rent for r in parsed.rows] == [
        Decimal("650.01"),
        Decimal("650.02"),
        Decimal("650.99"),
    ]


def test_nbsp_padded_cells_are_cleaned(tmp_path: Path) -> None:
    row = good(dwelling="\u00a0H\u00a0", bedrooms="\u00a03", rent="650\u00a0")
    parsed = nsw_bond.parse(write(tmp_path, [row]), source(), PERIOD)
    assert parsed.rejected == {} and parsed.rows[0].bedrooms == 3


def test_row_order_does_not_change_the_stored_set(tmp_path: Path) -> None:
    rows = [good(), good(), good(rent="700"), good(dwelling="F"), good()]
    forward = nsw_bond.parse(write(tmp_path, rows), source(), PERIOD)
    backward = nsw_bond.parse(write(tmp_path, rows[::-1]), source(), PERIOD)
    key = lambda p: sorted((r.row_hash, r.dup_seq, r.weekly_rent) for r in p.rows)  # noqa: E731
    assert key(forward) == key(backward)


def test_notes_outside_the_five_columns_are_not_counted(tmp_path: Path) -> None:
    wb = openpyxl.load_workbook(io.BytesIO(book([good()] * 3)))
    ws = wb.worksheets[0]
    ws.cell(row=ws.max_row + 1, column=9).value = "Source: NSW Fair Trading"
    out = tmp_path / "data" / "raw" / "nsw_bonds" / PERIOD / "nsw_bonds.xlsx"
    out.parent.mkdir(parents=True)
    wb.save(out)
    parsed = nsw_bond.parse(out, source(), PERIOD)
    assert parsed.total == 3 and parsed.rejected == {}


def test_a_row_blank_in_the_first_cell_but_not_elsewhere_is_rejected(tmp_path: Path) -> None:
    parsed = nsw_bond.parse(write(tmp_path, [good()] * 5 + [good(date=None)]), source(), PERIOD)
    assert parsed.rejected == {"date": 1}


def test_a_huge_file_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nsw_bond, "MAX_ROWS", 10)
    with pytest.raises(LoadError, match="too many rows"):
        nsw_bond.parse(write(tmp_path, [good()] * 20), source(), PERIOD)


def test_the_zip_guard_message_is_a_load_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fairrent.fetch import checks
    from fairrent.fetch.errors import FetchError

    def refuse(_path: Path) -> None:
        raise FetchError("xlsx would expand beyond the safety limit; refusing to open it")

    monkeypatch.setattr(checks, "check_zip", refuse)
    with pytest.raises(LoadError, match="safety check"):
        nsw_bond.parse(write(tmp_path, [good()]), source(), PERIOD)


def test_accepted_spellings(tmp_path: Path) -> None:
    rows = [
        good(rent="$1,250.50", bedrooms=0, postcode="2300"),
        good(rent=450.0, bedrooms=10, postcode=2999),
        good(rent="50", bedrooms=" 2 ", dwelling="F"),
        good(date=date(2026, 11, 30)),
    ]
    parsed = nsw_bond.parse(write(tmp_path, rows), source(), PERIOD)
    assert parsed.rejected == {}
    assert [r.weekly_rent for r in parsed.rows] == [
        Decimal("1250.50"),
        Decimal("450.00"),
        Decimal("50.00"),
        Decimal("650.00"),
    ]
    assert [r.bedrooms for r in parsed.rows] == [0, 10, 2, 3]


def test_identical_rows_are_kept_with_a_sequence_number(tmp_path: Path) -> None:
    rows = [good(), good(), good(), good(rent="700")]
    parsed = nsw_bond.parse(write(tmp_path, rows), source(), PERIOD)
    assert [r.dup_seq for r in parsed.rows] == [1, 2, 3, 1]
    assert len({(r.row_hash, r.dup_seq) for r in parsed.rows}) == 4


def test_the_hash_covers_every_normalised_field_and_the_period(tmp_path: Path) -> None:
    base = nsw_bond.parse(write(tmp_path, [good()]), source(), PERIOD).rows[0].row_hash
    variants = [
        good(postcode=2301),
        good(dwelling="F"),
        good(bedrooms="4"),
        good(rent="651"),
        good(date=datetime(2026, 11, 6)),  # same month: the hash uses the month, not the day
    ]
    hashes = [
        nsw_bond.parse(write(tmp_path, [v]), source(), PERIOD).rows[0].row_hash for v in variants
    ]
    assert len(set(hashes[:4])) == 4 and base not in hashes[:4]
    assert hashes[4] == base
    other = nsw_bond.parse(write(tmp_path, [good()], "2026-10"), source(), "2026-10")
    assert other.rejected == {"date": 1}  # a November row in an October file is out of period


def test_only_schema_columns_are_read_and_order_does_not_matter(tmp_path: Path) -> None:
    header = ["Extra", "Weekly Rent", "Bedrooms", "Dwelling Type", "Postcode", "Lodgement Date"]
    rows = [["x", "650", "3", "H", 2300, datetime(2026, 11, 5)]]
    path = tmp_path / "data" / "raw" / "nsw_bonds" / PERIOD / "nsw_bonds.xlsx"
    path.parent.mkdir(parents=True)
    path.write_bytes(book(rows, header))
    parsed = nsw_bond.parse(path, source(), PERIOD)
    assert len(parsed.rows) == 1 and parsed.rows[0].weekly_rent == Decimal("650.00")


def test_a_missing_required_column_fails(tmp_path: Path) -> None:
    path = tmp_path / "data" / "raw" / "nsw_bonds" / PERIOD / "nsw_bonds.xlsx"
    path.parent.mkdir(parents=True)
    path.write_bytes(
        book([[1, 2, 3, 4]], ["Lodgement Date", "Postcode", "Dwelling Type", "Bedrooms"])
    )
    with pytest.raises(LoadError, match="column"):
        nsw_bond.parse(path, source(), PERIOD)


def test_blank_rows_are_ignored_not_rejected(tmp_path: Path) -> None:
    parsed = nsw_bond.parse(write(tmp_path, [good(), [None] * 5, good()]), source(), PERIOD)
    assert parsed.total == 2 and parsed.rejected == {}


def test_a_hostile_or_broken_file_is_a_clean_error(tmp_path: Path) -> None:
    path = tmp_path / "data" / "raw" / "nsw_bonds" / PERIOD / "nsw_bonds.xlsx"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"PK\x03\x04 not really")
    with pytest.raises(LoadError, match="xlsx"):
        nsw_bond.parse(path, source(), PERIOD)


def test_the_period_comes_from_the_directory_and_is_validated(tmp_path: Path) -> None:
    path = write(tmp_path, [good()], "2026-11")
    assert nsw_bond.period_of(path) == "2026-11"
    bad = tmp_path / "data" / "raw" / "nsw_bonds" / "..%2f" / "f.xlsx"
    with pytest.raises(LoadError, match="period"):
        nsw_bond.period_of(bad)


# ---- the 5% rule ------------------------------------------------------------------------------


def test_exactly_five_percent_rejected_loads_and_more_fails() -> None:
    nsw_bond.check_reject_rate(total=100, rejected=5, valid=95)
    with pytest.raises(LoadError, match="rejected"):
        nsw_bond.check_reject_rate(total=100, rejected=6, valid=94)
    with pytest.raises(LoadError, match="no valid"):
        nsw_bond.check_reject_rate(total=0, rejected=0, valid=0)


# ---- database ---------------------------------------------------------------------------------


def count(socket_dir: Path, period: str | None = None, dup_seq: int | None = None) -> int:
    with connect(socket_dir, "admin") as admin:
        row = admin.execute(
            "SELECT count(*) FROM rent.nsw_bond_lodgements "
            "WHERE (%(p)s::text IS NULL OR source_period = %(p)s) "
            "AND (%(d)s::int IS NULL OR dup_seq = %(d)s)",
            {"p": period, "d": dup_seq},
        ).fetchone()
    assert row is not None
    return int(row[0])


def load(socket_dir: Path, path: Path) -> int:
    with connect(socket_dir, "fairrent_loader") as conn:
        return nsw_bond.load_file(conn, source(), path)


def test_load_writes_rows_with_the_source_fields(clean: Path, tmp_path: Path) -> None:
    rows = [good(), good(), good(dwelling="F", bedrooms="2", rent="480"), good(rent="U")] + [
        good(postcode=2304 + i % 3, rent=str(500 + i)) for i in range(40)
    ]
    assert load(clean, write(tmp_path, rows)) == 43
    with connect(clean, "admin") as admin:
        got = admin.execute(
            "SELECT lodgement_month, postcode, dwelling_type, bedrooms, bedrooms_is_cap, "
            "weekly_rent_aud, source, licence, source_period, source_updated "
            "FROM rent.nsw_bond_lodgements WHERE postcode = '2300' AND weekly_rent_aud = 480"
        ).fetchall()
    assert got == [
        (date(2026, 11, 1), "2300", "unit", 2, False, Decimal("480.00"), "nsw_bonds",
         source().licence, PERIOD, None)
    ]  # fmt: skip


def test_reload_is_idempotent_and_keeps_duplicates(clean: Path, tmp_path: Path) -> None:
    path = write(tmp_path, [good()] * 30)
    assert load(clean, path) == 30
    assert load(clean, path) == 30
    assert count(clean) == 30
    assert count(clean, dup_seq=30) == 1


def test_a_revised_file_replaces_only_its_own_period(clean: Path, tmp_path: Path) -> None:
    october = write(tmp_path, [good(date=datetime(2026, 10, 3))] * 25, "2026-10")
    november = write(tmp_path, [good()] * 25)
    load(clean, october)
    load(clean, november)
    assert count(clean) == 50
    revised = write(tmp_path, [good(rent=str(600 + i)) for i in range(25)] + [good()] * 2)
    assert load(clean, revised) == 27
    assert count(clean, "2026-11") == 27
    assert count(clean, "2026-10") == 25


def test_a_failed_load_leaves_the_previous_data(
    clean: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = write(tmp_path, [good()] * 30)
    load(clean, path)
    real = nsw_bond.parse

    def poisoned(*args: Any, **kwargs: Any) -> Any:
        parsed = real(*args, **kwargs)
        parsed.rows[-1] = dataclasses.replace(
            parsed.rows[-1], dwelling_type="castle"
        )  # CHECK fails
        return parsed

    monkeypatch.setattr(nsw_bond, "parse", poisoned)
    with pytest.raises(LoadError, match="load failed"):
        load(clean, path)
    assert count(clean) == 30  # rolled back; the old rows survive


def test_a_file_over_the_reject_limit_writes_nothing(clean: Path, tmp_path: Path) -> None:
    load(clean, write(tmp_path, [good()] * 30))
    bad = write(tmp_path, [good()] * 20 + [good(rent="abc")] * 5)
    with pytest.raises(LoadError, match="rejected"):
        load(clean, bad)
    assert count(clean) == 30


def test_exactly_five_percent_bad_rows_load_through_the_database(
    clean: Path, tmp_path: Path
) -> None:
    rows = [good(rent=str(500 + i)) for i in range(95)] + [good(rent="abc")] * 5
    assert load(clean, write(tmp_path, rows)) == 95
    assert count(clean) == 95
    over = [good(rent=str(500 + i)) for i in range(94)] + [good(rent="abc")] * 6
    with pytest.raises(LoadError, match="rejected"):
        load(clean, write(tmp_path, over))
    assert count(clean) == 95  # the 6% file wrote nothing and removed nothing


def test_unknown_heavy_files_load_the_known_rows_only(clean: Path, tmp_path: Path) -> None:
    rows = [good(rent=str(500 + i)) for i in range(90)] + [good(rent="U")] * 10  # exactly 10%
    assert load(clean, write(tmp_path, rows)) == 90
    assert count(clean) == 90


def test_hostile_cells_never_reach_sql(clean: Path, tmp_path: Path) -> None:
    rows = [good()] * 30 + [good(dwelling="H'); DROP TABLE rent.nsw_bond_lodgements; --")]
    assert load(clean, write(tmp_path, rows)) == 30
    assert count(clean) == 30


def test_the_loader_role_is_the_only_one_used(clean: Path, tmp_path: Path) -> None:
    seen: list[str] = []
    real = nsw_bond.load_rows

    def spy(conn: Any, *args: Any, **kwargs: Any) -> int:
        seen.append(conn.execute("SELECT current_user").fetchone()[0])
        return real(conn, *args, **kwargs)

    nsw_bond.load_rows = spy  # type: ignore[assignment]
    try:
        load(clean, write(tmp_path, [good()] * 25))
    finally:
        nsw_bond.load_rows = real  # type: ignore[assignment]
    assert seen == ["fairrent_loader"]


def test_logs_carry_counts_not_rows_or_passwords(
    clean: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    rows = [good(rent="777.77")] * 30 + [good(rent="U")]
    load(clean, write(tmp_path, rows))
    text = caplog.text
    assert "unknown_rent=1" in text and "loaded 30" in text
    assert "777.77" not in text and ENV["FAIRRENT_LOADER_PASSWORD"] not in text


# ---- wiring -----------------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["db.example.com", "10.0.0.5"])
def test_remote_hosts_require_checked_tls(host: str) -> None:
    env = {"FAIRRENT_DB_HOST": host, "FAIRRENT_LOADER_PASSWORD": "p" * 20}
    assert nsw_bond.connection_args(env)["sslmode"] == "verify-full"
    verified = {**env, "FAIRRENT_DB_SSLMODE": "verify-full"}
    assert nsw_bond.connection_args(verified)["sslmode"] == "verify-full"
    for weak in ("require", "verify-ca"):  # they do not check the host name
        with pytest.raises(LoadError, match="verify-full"):
            nsw_bond.connection_args({**env, "FAIRRENT_DB_SSLMODE": weak})


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "/var/run/db-socket"])
def test_local_hosts_keep_the_default_unless_asked(host: str) -> None:
    env = {"FAIRRENT_DB_HOST": host, "FAIRRENT_LOADER_PASSWORD": "p" * 20}
    assert "sslmode" not in nsw_bond.connection_args(env)
    assert (
        nsw_bond.connection_args({**env, "FAIRRENT_DB_SSLMODE": "verify-ca"})["sslmode"]
        == "verify-ca"
    )


def test_bad_tls_settings_and_host_lists_are_refused() -> None:
    base = {"FAIRRENT_DB_HOST": "db.example.com", "FAIRRENT_LOADER_PASSWORD": "p" * 20}
    for mode in ("disable", "allow", "prefer", "nonsense"):
        with pytest.raises(LoadError, match="SSLMODE"):
            nsw_bond.connection_args({**base, "FAIRRENT_DB_SSLMODE": mode})
    with pytest.raises(LoadError, match="single host"):
        nsw_bond.connection_args({**base, "FAIRRENT_DB_HOST": "a.example.com,b.example.com"})


def test_a_connection_failure_is_a_load_error_without_driver_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    env = {
        "FAIRRENT_DB_HOST": "/nonexistent-dir",
        "FAIRRENT_LOADER_PASSWORD": "secret-pass-0123456789",
    }
    loader = nsw_bond.loader_from_env(env)
    with pytest.raises(LoadError, match="could not connect") as caught:
        loader(source(), Path("/x/2026-11/nsw_bonds.xlsx"))
    assert "nonexistent" not in str(caught.value) and "secret-pass" not in caplog.text


def test_loader_from_env_needs_a_host_and_a_password() -> None:
    with pytest.raises(LoadError, match="FAIRRENT_DB_HOST"):
        nsw_bond.loader_from_env({"FAIRRENT_LOADER_PASSWORD": "x" * 20})
    with pytest.raises(LoadError, match="FAIRRENT_LOADER_PASSWORD"):
        nsw_bond.loader_from_env({"FAIRRENT_DB_HOST": "localhost"})


def test_the_connection_never_uses_another_role_or_a_url() -> None:
    info = nsw_bond.connection_args(
        {"FAIRRENT_DB_HOST": "db", "FAIRRENT_LOADER_PASSWORD": "p" * 20}
    )
    assert info["user"] == "fairrent_loader" and info["dbname"] == "fairrent"
    assert info["port"] == 5432 and info["host"] == "db"
    custom = nsw_bond.connection_args(
        {
            "FAIRRENT_DB_HOST": "db",
            "FAIRRENT_DB_PORT": "6543",
            "FAIRRENT_DB_NAME": "other",
            "FAIRRENT_LOADER_PASSWORD": "p" * 20,
            "FAIRRENT_API_PASSWORD": "must-not-be-used-0123",
        }
    )
    assert (custom["port"], custom["dbname"]) == (6543, "other")
    assert "must-not-be-used" not in str(custom)
    with pytest.raises(LoadError, match="FAIRRENT_DB_PORT"):
        nsw_bond.connection_args(
            {
                "FAIRRENT_DB_HOST": "db",
                "FAIRRENT_DB_PORT": "abc",
                "FAIRRENT_LOADER_PASSWORD": "p" * 20,
            }
        )


def test_import_with_load_runs_the_loader_end_to_end(clean: Path, tmp_path: Path) -> None:
    env = {
        "FAIRRENT_DB_HOST": str(clean),
        "FAIRRENT_DB_NAME": DBNAME,
        "FAIRRENT_LOADER_PASSWORD": ENV["FAIRRENT_LOADER_PASSWORD"],
    }
    manual = dataclasses.replace(source(), mode="manual")
    store = Store(tmp_path / "data")
    path = tmp_path / "rentalbond_lodgements_november_2026.xlsx"
    path.write_bytes(book([good(rent=str(500 + i)) for i in range(30)]))
    result = run.import_file(
        manual,
        store,
        path,
        date(2026, 12, 21),
        load=True,
        loaders={"nsw_bonds": nsw_bond.loader_from_env(env)},
    )
    assert result.status == "loaded" and result.exit_code == 0, result.message
    assert count(clean) == 30
    entry = store.last_entry("nsw_bonds")
    assert entry is not None and entry["status"] == "loaded" and entry["acquired"] == "manual"
    assert entry["load"]["loaded"] == 30 and entry["load"]["unknown"] == 0


def test_cli_load_without_db_settings_is_a_config_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from fairrent import cli

    for name in ("FAIRRENT_DB_HOST", "FAIRRENT_LOADER_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    code = cli.main(["fetch", "--source", "nsw_bonds", "--load", "--data-dir", str(tmp_path)])
    assert code == 2 and "FAIRRENT_DB_HOST" in capsys.readouterr().err
    code = cli.main(
        ["import", "--source", "nsw_bonds", "--file", str(tmp_path / "x.xlsx"), "--load",
         "--data-dir", str(tmp_path)]
    )  # fmt: skip
    assert code == 2


def test_the_raw_code_is_stored_and_t_maps_to_house(clean: Path, tmp_path: Path) -> None:
    rows = [good(dwelling=c) for c in ("F", "H", "T", "O")] * 6
    assert load(clean, write(tmp_path, rows)) == 24
    with connect(clean, "admin") as admin:
        got = set(
            admin.execute(
                "SELECT dwelling_code_raw, dwelling_type FROM rent.nsw_bond_lodgements"
            ).fetchall()
        )
    assert got == {("F", "unit"), ("H", "house"), ("T", "house"), ("O", "other")}


def test_the_hash_uses_the_raw_code_so_h_and_t_are_distinct_rows(tmp_path: Path) -> None:
    parsed = nsw_bond.parse(
        write(tmp_path, [good(dwelling="H"), good(dwelling="T")]), source(), PERIOD
    )
    h, t = parsed.rows
    assert h.dwelling_type == t.dwelling_type == "house"
    assert h.row_hash != t.row_hash and (h.dup_seq, t.dup_seq) == (1, 1)


def test_the_loader_mapping_matches_the_database_constraint(clean: Path) -> None:
    with connect(clean, "admin") as admin:
        row = admin.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'nsw_bond_dwelling_map'"
        ).fetchone()
    assert row is not None
    for code, kind in nsw_bond.DWELLING.items():
        pair = f"(dwelling_code_raw = '{code}'::text) AND (dwelling_type = '{kind}'::text)"
        assert pair in row[0]
    assert row[0].count("dwelling_code_raw = ") == len(nsw_bond.DWELLING)


def test_the_loader_gets_the_same_tls_off_rule_for_loopback_only() -> None:
    env = {
        "FAIRRENT_LOADER_PASSWORD": "p" * 20,
        "FAIRRENT_DB_SSLMODE": "disable",
        "FAIRRENT_DB_HOST": "localhost",
    }
    args = nsw_bond.connection_args(env)
    assert args["sslmode"] == "disable" and args["hostaddr"] == "127.0.0.1"
    with pytest.raises(LoadError, match="SSLMODE"):
        nsw_bond.connection_args({**env, "FAIRRENT_DB_HOST": "localtest.me"})

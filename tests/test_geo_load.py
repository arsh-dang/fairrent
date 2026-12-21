"""Geography load against a real PostGIS server (AC-74, AC-75).

Needs a DISPOSABLE PostGIS server: set FAIRRENT_TEST_POSTGIS to a libpq connection string for a
superuser, e.g. "host=127.0.0.1 port=55433 user=postgres". The tests reset the three role
passwords and create and drop their own database, so never point it at a server you use. Without
the variable the tests skip (REQUIRE_POSTGIS=1 turns the skip into a failure).
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
import shapefile  # pyshp
from psycopg import errors

from fairrent.areanames import name_key
from fairrent.fetch.sources import Source
from fairrent.loaders import geo
from fairrent.loaders.nsw_bond import LoadError
from fairrent.migrate import MigrationError, apply_migrations
from pgsupport import ENV

DSN = os.environ.get("FAIRRENT_TEST_POSTGIS", "")
DB = "fairrent_geotest"
POA_STEM, SAL_STEM = "POA_2021_AUST_GDA2020", "SAL_2021_AUST_GDA2020"

pytestmark = pytest.mark.skipif(
    not DSN and os.environ.get("REQUIRE_POSTGIS") != "1", reason="FAIRRENT_TEST_POSTGIS not set"
)

X0, Y0, S = 150.0, -33.0, 0.1  # degrees: about 9.3 km by 11.1 km per cell


def square(col: int, row: int, w: float = S, h: float = S) -> list[list[tuple[float, float]]]:
    x, y = X0 + col * S, Y0 + row * S
    return [[(x, y), (x, y + h), (x + w, y + h), (x + w, y), (x, y)]]  # clockwise (outer ring)


def rect(x: float, y: float, w: float, h: float) -> list[list[tuple[float, float]]]:
    return [[(x, y), (x, y + h), (x + w, y + h), (x + w, y), (x, y)]]


def make_zip(stem: str, fields: list[tuple[str, str, int, int]], rows: list[Any]) -> bytes:
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON) as writer:
        for name, kind, size, dec in fields:
            writer.field(name, kind, size, dec)
        for record, rings in rows:
            writer.poly(rings)
            writer.record(*record)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{stem}.shp", shp.getvalue())
        archive.writestr(f"{stem}.shx", shx.getvalue())
        archive.writestr(f"{stem}.dbf", dbf.getvalue())
    return buffer.getvalue()


POA_FIELDS = [("POA_CODE21", "C", 4, 0), ("AREASQKM21", "N", 12, 4)]
SAL_FIELDS = [
    ("SAL_CODE21", "C", 5, 0),
    ("SAL_NAME21", "C", 60, 0),
    ("STE_CODE21", "C", 1, 0),
    ("AREASQKM21", "N", 12, 4),
]


def poa_zip() -> bytes:
    rows = [
        (("2000", 1.0), square(0, 0)),  # A
        (("2001", 1.0), square(1, 0)),  # B: shares a full edge with A
        (("2002", 1.0), square(1, 1)),  # C: touches A at ONE CORNER only; shares an edge with B
        (("2003", 1.0), square(5, 5)),  # far away: no neighbour
        (("3000", 1.0), square(-8, 0)),  # VIC
        (("4000", 1.0), square(-4, 0)),  # QLD: not kept
        (("0800", 1.0), square(-3, 0)),  # NT: not kept
        (("2004", 1.0), square(1, -3)),  # NSW, east of 3644
        (("3644", 1.0), square(0, -3)),  # border town: NSW suburb inside a 3xxx postcode
        (("3001", 1.0), square(-1, 0)),  # VIC, shares an edge with 2000 (across the state line)
        (("2600", 1.0), square(0, -6)),  # ACT: overlaps no NSW or VIC suburb
        (("2601", 1.0), square(1, -6)),  # ACT, next to 2600
    ]
    return make_zip(POA_STEM, POA_FIELDS, rows)


def sal_zip() -> bytes:
    sliver = rect(X0 + 0.02, Y0 + 0.02, 0.08 + 0.000002, 0.01)  # reaches 0.000002 deg into 2001
    rows = [
        (("10001", "Whole", "1", 1.0), rect(X0 + 0.02, Y0 + 0.02, 0.03, 0.03)),  # inside 2000
        (
            ("10002", "Split", "1", 1.0),
            rect(X0 + 0.07, Y0 + 0.02, 0.1, 0.03),
        ),  # 2000: 0.03, 2001: 0.07
        (("10003", "Edge", "1", 1.0), sliver),  # a sliver (about 200 m2) in 2001
        (("10004", "Abbotsford (NSW)", "1", 1.0), rect(X0 + 0.12, Y0 + 0.02, 0.03, 0.03)),
        (("10005", "Hill End", "2", 1.0), square(-8, 0)),  # VIC
        (("10006", "Elsewhere", "3", 1.0), square(-4, 0)),  # QLD: not kept
        (
            ("10007", "Barooga", "1", 1.0),
            rect(X0 + 0.02, Y0 - 0.28, 0.08 + 0.000002, 0.03),
        ),  # NSW, in 3644 + an NSW sliver in 2004
        (("10008", "Tiny", "1", 1.0), rect(X0 + 0.02, Y0 + 0.07, 0.00004, 0.00004)),  # ~16 m2
        (
            ("10013", "Edgeville", "1", 1.0),
            rect(X0 + 0.02, Y0 - 0.24, 0.08 + 0.0000048, 0.03),
        ),  # ~1,500 m2 into 2004
        (("10012", "Eastside", "1", 1.0), square(1, -3)),  # NSW, fills 2004
        (("10010", "Cobram", "2", 1.0), square(0, -3)),  # VIC, fills most of 3644
        (("10011", "Northside", "2", 1.0), square(-1, 0)),  # VIC, in 3001
        (("10009", "Corner", "1", 1.0), rect(X0 + 0.12, Y0 + 0.12, 0.03, 0.03)),  # in 2002
    ]
    return make_zip(SAL_STEM, SAL_FIELDS, rows)


def source(name: str, body: bytes) -> Source:
    return Source(
        name=name,
        title=name,
        page_url="https://www.abs.gov.au/x/",
        discovery="fixed_url",
        allowed_hosts=("www.abs.gov.au",),
        file_type="shapefile_zip",
        content_types=("application/zip",),
        update_frequency="five-yearly",
        licence="CC BY 4.0",
        attribution="Source: Australian Bureau of Statistics",
        licence_url="https://www.abs.gov.au/c",
        licence_marker="m",
        file_url="https://www.abs.gov.au/x/f.zip",
        url_prefix="https://www.abs.gov.au/x/",
        edition="2021-07",
        expected_bytes=len(body),
        max_bytes=len(body) * 3 // 2,
        expected_sha256=hashlib.sha256(body).hexdigest(),
        verified_by_user="2026-12-21",
    )


@pytest.fixture(scope="module")
def database() -> Iterator[str]:
    admin = psycopg.connect(DSN, dbname="postgres", autocommit=True)
    admin.execute(f"DROP DATABASE IF EXISTS {DB}")  # noqa: S608
    admin.execute(f"CREATE DATABASE {DB} TEMPLATE template0")  # noqa: S608 - no PostGIS inside
    try:
        with psycopg.connect(DSN, dbname=DB, autocommit=True) as conn:
            assert "geo/postgis_setup" in apply_migrations(conn, ENV)
        yield DB
    finally:
        admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")  # noqa: S608
        admin.close()


@pytest.fixture
def loader(database: str) -> Iterator[psycopg.Connection[Any]]:
    """An autocommit connection acting as the loader role, with the role's fixed search path."""
    conn = psycopg.connect(DSN, dbname=database, autocommit=True)
    conn.execute("SET search_path = pg_catalog, rent")
    conn.execute("SET ROLE fairrent_loader")
    yield conn
    conn.execute("RESET ROLE")
    conn.execute("DELETE FROM rent.suburb_postcode")
    conn.execute("DELETE FROM rent.postcode_adjacency")
    conn.execute("DELETE FROM geo.sal")
    conn.execute("DELETE FROM geo.poa")
    conn.close()


def load_both(conn: psycopg.Connection[Any], tmp_path: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    for name, body in (("abs_poa_2021", poa_zip()), ("abs_sal_2021", sal_zip())):
        path = tmp_path / f"{name}.zip"
        path.write_bytes(body)
        out = geo.load_file(conn, source(name, body), path)
    return out


def rows(conn: psycopg.Connection[Any], sql: str) -> list[tuple[Any, ...]]:
    return conn.execute(sql).fetchall()


def test_only_nsw_and_vic_are_kept(loader: psycopg.Connection[Any], tmp_path: Path) -> None:
    load_both(loader, tmp_path)
    assert rows(loader, "SELECT code, state FROM geo.poa ORDER BY 1") == [
        ("2000", "NSW"),
        ("2001", "NSW"),
        ("2002", "NSW"),
        ("2003", "NSW"),
        ("2004", "NSW"),
        ("2600", "NSW"),
        ("2601", "NSW"),
        ("3000", "VIC"),
        ("3001", "VIC"),
        ("3644", "VIC"),
    ]  # the leading-digit guess; the real state is worked out from the suburbs (next tests)
    assert [r[0] for r in rows(loader, "SELECT name FROM geo.sal ORDER BY code")] == [
        "Whole",
        "Split",
        "Edge",
        "Abbotsford (NSW)",
        "Hill End",
        "Barooga",
        "Tiny",
        "Corner",
        "Cobram",
        "Northside",
        "Eastside",
        "Edgeville",
    ]


def test_every_overlap_is_stored_with_its_share_and_the_largest_is_primary(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    got = rows(
        loader,
        "SELECT suburb_name, postcode, round(share::numeric, 2)::float8, is_primary "
        "FROM rent.suburb_postcode WHERE suburb_name IN ('Whole', 'Split') ORDER BY 1, 2",
    )
    assert got == [
        ("Split", "2000", 0.3, False),
        ("Split", "2001", 0.7, True),
        ("Whole", "2000", 1.0, True),
    ]
    one_primary = rows(
        loader,
        "SELECT count(*) FROM (SELECT suburb_code FROM rent.suburb_postcode WHERE is_primary "
        "GROUP BY 1 HAVING count(*) > 1) x",
    )
    assert one_primary == [(0,)]


def test_a_sliver_is_dropped_and_logged(
    loader: psycopg.Connection[Any], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="fairrent.loader"):
        result = load_both(loader, tmp_path)
    assert result["slivers_dropped"] == 2  # Edge's and Barooga's; Tiny is kept as its largest
    assert result["contacts_ignored"] > 0
    postcodes = rows(loader, "SELECT postcode FROM rent.suburb_postcode WHERE suburb_name = 'Edge'")
    assert postcodes == [("2000",)]  # the 2001 sliver is gone
    messages = [r.getMessage() for r in caplog.records]
    assert any("dropped 2 overlap sliver" in m and "largest dropped" in m for m in messages)


def test_adjacency_needs_a_shared_border_not_a_corner(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    pairs = {
        (a, b) for a, b in rows(loader, "SELECT postcode, neighbour FROM rent.postcode_adjacency")
    }
    assert ("2000", "2001") in pairs and ("2001", "2000") in pairs  # a full shared edge
    assert ("2001", "2002") in pairs and ("2002", "2001") in pairs
    assert ("2000", "2002") not in pairs and ("2002", "2000") not in pairs  # corner only
    assert not any("2003" in p or "3000" in p for p in pairs)
    lengths = rows(loader, "SELECT min(shared_border_m) FROM rent.postcode_adjacency")
    assert lengths[0][0] > 5000  # about 11 km in metres, not degrees


def test_plain_st_touches_would_call_the_corner_adjacent(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """Why the loader does not use ST_Touches: it is true for a single shared point."""
    load_both(loader, tmp_path)
    touching = rows(
        loader,
        "SELECT geo.ST_Touches(a.geom, b.geom) FROM geo.poa a, geo.poa b "
        "WHERE a.code = '2000' AND b.code = '2002'",
    )
    assert touching == [(True,)]


def test_name_key_drops_the_state_suffix_and_folds_case(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    got = rows(loader, "SELECT name_key FROM rent.suburb_postcode WHERE suburb_code = '10004'")
    assert got == [("abbotsford",)]
    assert name_key("  Hill   End (Vic.) ") == "hill end"


def test_a_second_load_replaces_and_a_bad_file_changes_nothing(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    before = rows(loader, "SELECT count(*) FROM rent.suburb_postcode")
    load_both(loader, tmp_path)
    assert rows(loader, "SELECT count(*) FROM rent.suburb_postcode") == before
    bad = make_zip(
        SAL_STEM, SAL_FIELDS, [(("1234", "Short code", "1", 1.0), rect(X0, Y0, 0.01, 0.01))]
    )
    path = tmp_path / "bad.zip"
    path.write_bytes(bad)
    with pytest.raises(LoadError):
        geo.load_file(loader, source("abs_sal_2021", bad), path)
    assert rows(loader, "SELECT count(*) FROM rent.suburb_postcode") == before
    assert rows(loader, "SELECT count(*) FROM geo.sal") == [(12,)]


def test_a_file_that_does_not_match_the_pinned_hash_is_refused(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    body = sal_zip()
    path = tmp_path / "f.zip"
    path.write_bytes(body)
    pinned = source("abs_sal_2021", b"something else")
    with pytest.raises(LoadError, match="pinned"):
        geo.load_file(loader, pinned, path)
    unpinned = source("abs_sal_2021", body)
    object.__setattr__(unpinned, "expected_sha256", "")
    with pytest.raises(LoadError, match="pinned"):
        geo.load_file(loader, unpinned, path)


def test_the_tools_role_reads_the_derived_tables_only(
    database: str, loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    with psycopg.connect(DSN, dbname=database, autocommit=True) as conn:
        conn.execute("SET ROLE fairrent_tools")
        assert conn.execute("SELECT count(*) FROM rent.suburb_postcode").fetchone() != (0,)
        assert conn.execute("SELECT count(*) FROM rent.postcode_adjacency").fetchone() != (0,)
        for statement in (
            "SELECT count(*) FROM geo.sal",
            "SELECT count(*) FROM geo.poa",
            "SELECT geo.ST_Area(geo.ST_GeomFromText('POINT(0 0)'))",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                conn.execute(statement)
        for statement in (
            "INSERT INTO rent.suburb_postcode (state, suburb_code, suburb_name, name_key, "
            "postcode, area_m2, share, is_primary, source_edition) "
            "VALUES ('NSW', '99999', 'x', 'x', '2000', 5000, 1, true, 'e')",
            "DELETE FROM rent.postcode_adjacency",
        ):
            with pytest.raises((errors.InsufficientPrivilege, errors.ReadOnlySqlTransaction)):
                conn.execute(statement)


def test_postgis_in_another_schema_is_refused(database: str) -> None:
    with psycopg.connect(DSN, dbname="postgres", autocommit=True) as admin:
        admin.execute("DROP DATABASE IF EXISTS fairrent_geoother WITH (FORCE)")
        admin.execute("CREATE DATABASE fairrent_geoother TEMPLATE template0")
    try:
        with psycopg.connect(DSN, dbname="fairrent_geoother", autocommit=True) as conn:
            conn.execute("CREATE EXTENSION postgis")  # lands in public
            with pytest.raises(MigrationError, match="schema geo"):
                apply_migrations(conn, ENV)
    finally:
        with psycopg.connect(DSN, dbname="postgres", autocommit=True) as admin:
            admin.execute("DROP DATABASE IF EXISTS fairrent_geoother WITH (FORCE)")


def test_a_border_suburb_in_a_mostly_other_state_postcode_still_gets_a_row(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    got = rows(
        loader,
        "SELECT postcode, is_primary FROM rent.suburb_postcode WHERE suburb_name = 'Barooga'",
    )
    assert got == [("3644", True)]  # Cobram (VIC) dominates 3644, but Barooga does not vanish
    cobram = rows(loader, "SELECT count(*) FROM rent.suburb_postcode WHERE suburb_name = 'Cobram'")
    assert cobram == [(1,)]


def test_adjacency_rows_carry_their_own_side_state_and_act_codes_have_none(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    sql = "SELECT postcode, neighbour, state FROM rent.postcode_adjacency"
    got = {(a, b): st for a, b, st in rows(loader, sql)}
    assert got[("2000", "3001")] == "NSW" and got[("3001", "2000")] == "VIC"  # across the line
    assert got[("2000", "2001")] == "NSW"
    assert not any("2600" in k or "2601" in k for k in got)  # ACT: overlaps no NSW or VIC suburb


def test_a_tiny_suburb_keeps_its_largest_overlap(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    got = rows(
        loader, "SELECT postcode, is_primary FROM rent.suburb_postcode WHERE suburb_name = 'Tiny'"
    )
    assert got == [("2000", True)]


def test_two_files_from_different_editions_are_refused(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    body = sal_zip()
    path = tmp_path / "s.zip"
    path.write_bytes(body)
    other = source("abs_sal_2021", body)
    object.__setattr__(other, "edition", "2026-07")
    with pytest.raises(LoadError, match="editions"):
        geo.load_file(loader, other, path)


def test_a_record_with_no_outline_is_skipped_and_counted(
    loader: psycopg.Connection[Any], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON) as writer:
        for name, kind, size, dec in SAL_FIELDS:
            writer.field(name, kind, size, dec)
        writer.poly(rect(X0, Y0, 0.01, 0.01))
        writer.record("10001", "Real", "1", 1.0)
        writer.null()
        writer.record("10002", "No usual address", "1", 0.0)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for suffix, part in (("shp", shp), ("shx", shx), ("dbf", dbf)):
            archive.writestr(f"{SAL_STEM}.{suffix}", part.getvalue())
    with caplog.at_level(logging.INFO, logger="fairrent.loader"):
        features = geo.read_features(buffer.getvalue(), "sal")
    assert [f[1] for f in features] == ["Real"]
    assert any("no outline" in r.getMessage() for r in caplog.records)


def test_a_failed_rebuild_changes_nothing(loader: psycopg.Connection[Any], tmp_path: Path) -> None:
    load_both(loader, tmp_path)
    before = rows(loader, "SELECT count(*) FROM rent.suburb_postcode")
    body = sal_zip()
    path = tmp_path / "s.zip"
    path.write_bytes(body)
    other = source("abs_sal_2021", body)
    object.__setattr__(other, "edition", "2026-07")
    with pytest.raises(LoadError):
        geo.load_file(loader, other, path)  # fails inside the transaction, after the replace
    assert rows(loader, "SELECT count(*) FROM rent.suburb_postcode") == before
    assert rows(loader, "SELECT DISTINCT edition FROM geo.sal") == [("2021-07",)]


def test_an_own_state_overlap_just_over_the_tolerance_does_not_displace_the_main_postcode(
    loader: psycopg.Connection[Any], tmp_path: Path
) -> None:
    load_both(loader, tmp_path)
    got = rows(
        loader,
        "SELECT postcode, is_primary FROM rent.suburb_postcode WHERE suburb_name = 'Edgeville' "
        "ORDER BY area_m2 DESC",
    )
    assert got == [("3644", True), ("2004", False)]  # the small NSW overlap is kept, not primary

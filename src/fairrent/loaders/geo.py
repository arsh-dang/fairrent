"""ABS ASGS 2021 boundary loader (SPEC 9.3, ADR-0014): one shapefile zip -> `geo.poa` or `geo.sal`.

The zip is untrusted but already passed the fetch checks (pinned sha256, allowlisted entries). It is
read in memory with pyshp, never extracted. Only NSW and VIC features are kept. Every statement is
parameterised; nothing from the file goes into SQL text. The log carries counts, areas and, escaped
with %r, the names of suburbs left without a postcode.
Each load is one transaction: replace this source's boundaries, then rebuild the two derived plain
tables `rent.suburb_postcode` and `rent.postcode_adjacency` once both boundary tables are present.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import psycopg
import shapefile  # pyshp

from fairrent import dbconfig
from fairrent.areanames import name_key
from fairrent.fetch import geozip
from fairrent.fetch.sources import Source
from fairrent.loaders.nsw_bond import LOADER_ROLE, LoadError

log = logging.getLogger("fairrent.loader")

SLIVER_M2 = 1000.0
MIN_BORDER_M = 1.0  # a shared border shorter than this is vertex noise, not adjacency
STATES = {"1": "NSW", "2": "VIC"}
POA_STATE_BY_LEADING_DIGIT = {"2": "NSW", "3": "VIC"}  # the POA file has no state field
MAX_FEATURES = 20_000
MAX_NAME = 100
BAD_NAME = re.compile(r"[\x00-\x1f\x7f]")


def _entry(archive: zipfile.ZipFile, suffix: str, stem: str) -> io.BytesIO:
    infos = [i for i in archive.infolist() if i.filename == f"{stem}.{suffix}"]
    if len(infos) != 1 or infos[0].file_size > geozip.MAX_ENTRY_BYTES:
        raise LoadError(f"the zip must hold exactly one .{suffix} file")
    with archive.open(infos[0]) as handle:
        data = handle.read(geozip.MAX_ENTRY_BYTES + 1)
    if len(data) != infos[0].file_size:
        raise LoadError("a zip entry is not the size its directory says")
    return io.BytesIO(data)


def _check_caps(archive: zipfile.ZipFile) -> None:
    """The fetch-time zip caps again, so the loader is safe without relying on the pin alone."""
    infos = archive.infolist()
    if len(infos) > geozip.MAX_ENTRIES or sum(i.file_size for i in infos) > geozip.MAX_TOTAL_BYTES:
        raise LoadError("the zip is larger than the allowed limits")
    for i in infos:
        if i.compress_size > 0 and i.file_size / i.compress_size > geozip.MAX_RATIO:
            raise LoadError("the zip compresses suspiciously well")


def _stem(archive: zipfile.ZipFile) -> str:
    stems = {
        i.filename.rsplit(".", 1)[0] for i in archive.infolist() if i.filename.endswith(".shp")
    }
    if len(stems) != 1:
        raise LoadError("the zip must hold exactly one .shp file")
    return stems.pop()


def _field(fields: list[str], wanted: str) -> int:
    if wanted not in fields:
        raise LoadError(f"the file has no {wanted} field")
    return fields.index(wanted)


def read_features(data: bytes, kind: str) -> list[tuple[Any, ...]]:
    """(code, name, state, area_sqkm, geojson) for the NSW and VIC features of one zip's bytes."""
    if kind not in ("poa", "sal"):
        raise LoadError("unknown boundary kind")
    out: list[tuple[Any, ...]] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            _check_caps(archive)
            stem = _stem(archive)
            reader = shapefile.Reader(
                shp=_entry(archive, "shp", stem),
                shx=_entry(archive, "shx", stem),
                dbf=_entry(archive, "dbf", stem),
            )
    except (zipfile.BadZipFile, OSError, shapefile.ShapefileException) as exc:
        raise LoadError(f"not a readable shapefile zip ({type(exc).__name__})") from None
    if reader.shapeTypeName != "POLYGON" or len(reader) > MAX_FEATURES:
        raise LoadError("the file is not a polygon file of a sensible size")
    names = [f[0] for f in reader.fields[1:]]
    code_i = _field(names, "POA_CODE21" if kind == "poa" else "SAL_CODE21")
    name_i = _field(names, "SAL_NAME21") if kind == "sal" else -1
    state_i = _field(names, "STE_CODE21") if kind == "sal" else -1
    area_i = _field(names, "AREASQKM21")
    pattern = re.compile(r"[0-9]{4}" if kind == "poa" else r"[0-9]{5}")
    empty = 0
    for item in reader.iterShapeRecords():
        record = list(item.record)
        code = str(record[code_i]).strip()
        if kind == "poa":
            state = POA_STATE_BY_LEADING_DIGIT.get(code[:1], "")
            name = code
        else:
            state = STATES.get(str(record[state_i]).strip(), "")
            name = str(record[name_i]).strip()
        if not state:
            continue  # another state: not kept
        if item.shape.shapeType == shapefile.NULL:
            empty += 1  # e.g. "No usual address" and "Migratory": a record with no outline
            continue
        if not pattern.fullmatch(code) or not name or len(name) > MAX_NAME or BAD_NAME.search(name):
            raise LoadError("a kept feature has an invalid code or name")
        area = record[area_i]
        area_sqkm = float(area) if isinstance(area, (int, float)) else None
        out.append((code, name, state, area_sqkm, json.dumps(item.shape.__geo_interface__)))
    if empty:
        log.info("geography %s: skipped %d kept-state record(s) with no outline", kind, empty)
    if not out:
        raise LoadError("no NSW or VIC features in the file")
    return out


_INSERT_POA = (
    "INSERT INTO geo.poa (code, state, area_sqkm, edition, geom) VALUES (%s, %s, %s, %s, "
    "geo.ST_Multi(geo.ST_CollectionExtract(geo.ST_MakeValid("
    "geo.ST_SetSRID(geo.ST_GeomFromGeoJSON(%s), 7844)), 3)))"
)
_INSERT_SAL = (
    "INSERT INTO geo.sal (code, name, state, area_sqkm, edition, geom) VALUES (%s, %s, %s, %s, %s, "
    "geo.ST_Multi(geo.ST_CollectionExtract(geo.ST_MakeValid("
    "geo.ST_SetSRID(geo.ST_GeomFromGeoJSON(%s), 7844)), 3)))"
)

_METRES = (
    "CREATE TEMP TABLE sal_m ON COMMIT DROP AS SELECT code, name, state, "
    "geo.ST_Transform(geom, 3577) AS g FROM geo.sal; "
    "CREATE TEMP TABLE poa_m ON COMMIT DROP AS SELECT code, "
    "geo.ST_Transform(geom, 3577) AS g FROM geo.poa; "
    "CREATE INDEX ON poa_m USING gist (g); ANALYZE sal_m; ANALYZE poa_m"
)
# Every overlap, in square metres. Anything under the sliver tolerance is dropped (and counted).
_OVERLAPS = (
    "CREATE TEMP TABLE sal_poa_overlap ON COMMIT DROP AS "
    "SELECT s.code AS suburb_code, s.name, s.state, p.code AS postcode, "
    "geo.ST_Area(geo.ST_Intersection(s.g, p.g)) AS area_m2, geo.ST_Area(s.g) AS total_m2 "
    "FROM sal_m s JOIN poa_m p ON geo.ST_Intersects(s.g, p.g)"
)
_DELETE = {"poa": "DELETE FROM geo.poa", "sal": "DELETE FROM geo.sal"}
_COUNT = {
    "poa": "SELECT count(*) FROM geo.poa",
    "sal": "SELECT count(*) FROM geo.sal",
}
# A postcode's state is the state of the suburbs it overlaps most, ignoring slivers (a leading digit
# is only the first guess: Barooga is NSW with a 3xxx code; ACT codes overlap no NSW or VIC suburb
# beyond border slivers, so they get no state and no adjacency).
_POA_STATE = (
    "CREATE TEMP TABLE poa_state ON COMMIT DROP AS SELECT DISTINCT ON (postcode) postcode, state "
    "FROM (SELECT postcode, state, sum(area_m2) AS a FROM sal_poa_overlap WHERE area_m2 >= %s "
    "GROUP BY postcode, state) x ORDER BY postcode, a DESC, state"
)
# Overlaps kept per suburb: every overlap of at least the tolerance in a postcode of the suburb's
# own state, plus its single largest overlap whatever the state or the size. So a known suburb
# never vanishes (Barooga, NSW, mostly inside the Victorian-majority 3644), a sliver in its own
# state can never displace its real postcode, and the primary is simply the largest overlap (no
# percentage).
_KEPT = (
    "SELECT suburb_code, name, state, postcode, area_m2, total_m2 FROM ("
    " SELECT o.*, (ps.state = o.state) AS own, "
    "  row_number() OVER (PARTITION BY o.suburb_code ORDER BY o.area_m2 DESC, o.postcode) AS rk "
    " FROM sal_poa_overlap o LEFT JOIN poa_state ps ON ps.postcode = o.postcode "
    " WHERE o.area_m2 > 0"
    ") x WHERE rk = 1 OR (own AND area_m2 >= %s) "
    "ORDER BY suburb_code, area_m2 DESC, postcode"
)
_BIG_ROWS = "SELECT suburb_code, postcode, area_m2 FROM sal_poa_overlap WHERE area_m2 >= %s"
_UNPLACED = (
    "SELECT s.name FROM geo.sal s WHERE NOT EXISTS "
    "(SELECT 1 FROM rent.suburb_postcode r WHERE r.suburb_code = s.code) ORDER BY s.code"
)
# a zero-area contact is two outlines that only meet (not an overlap); a sliver is a real overlap
# under the tolerance
_SLIVER_ROWS = (
    "SELECT suburb_code, postcode, area_m2 FROM sal_poa_overlap WHERE area_m2 > 0 AND area_m2 < %s"
)
_CONTACTS = "SELECT count(*) FROM sal_poa_overlap WHERE area_m2 = 0"
_STORE_OVERLAP = (
    "INSERT INTO rent.suburb_postcode (state, suburb_code, suburb_name, name_key, postcode, "
    "area_m2, share, is_primary, source_edition) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
# Adjacency: the two outlines meet along a line (not just at a point). Computed on the exact
# source geometry (shared vertices), then measured in metres. ST_Touches is true for a corner, so
# it is not used; a point result has no linear part and is dropped by the length test.
# A border shorter than the tolerance is vertex noise, not adjacency (counted and logged).
# Pairs across the state line are stored too (each row carries its own side's state); pooling
# only ever uses neighbours that have NSW bond rows.
_BORDERS = (
    "CREATE TEMP TABLE border_m ON COMMIT DROP AS SELECT a.code AS a, b.code AS b, "
    "geo.ST_Length(geo.ST_Transform(geo.ST_CollectionExtract("
    "geo.ST_Intersection(geo.ST_Boundary(a.geom), geo.ST_Boundary(b.geom)), 2), 3577)) AS m "
    "FROM geo.poa a JOIN geo.poa b ON a.code < b.code AND geo.ST_Intersects(a.geom, b.geom)"
)
_BORDER_NOISE = (
    "SELECT count(*) FILTER (WHERE coalesce(m, 0) = 0), "
    "count(*) FILTER (WHERE m > 0 AND m < %s) FROM border_m"
)
_ADJACENT = (
    "INSERT INTO rent.postcode_adjacency (state, postcode, neighbour, shared_border_m, "
    "source_edition) "
    "SELECT sa.state, x.a, x.b, x.m, %s FROM border_m x "
    "JOIN poa_state sa ON sa.postcode = x.a JOIN poa_state sb ON sb.postcode = x.b "
    "WHERE x.m >= %s "
    "UNION ALL SELECT sb.state, x.b, x.a, x.m, %s FROM border_m x "
    "JOIN poa_state sa ON sa.postcode = x.a JOIN poa_state sb ON sb.postcode = x.b "
    "WHERE x.m >= %s"
)


def _replace(
    conn: psycopg.Connection[Any], kind: str, rows: list[tuple[Any, ...]], ed: str
) -> None:
    conn.execute(_DELETE[kind])
    with conn.cursor() as cur:
        if kind == "poa":
            cur.executemany(_INSERT_POA, [(r[0], r[2], r[3], ed, r[4]) for r in rows])
        else:
            cur.executemany(_INSERT_SAL, [(r[0], r[1], r[2], r[3], ed, r[4]) for r in rows])


def _count(conn: psycopg.Connection[Any], kind: str) -> int:
    row = conn.execute(_COUNT[kind]).fetchone()
    return int(row[0]) if row else 0


def rebuild_derived(conn: psycopg.Connection[Any], edition: str) -> dict[str, int]:
    """Recompute the two plain tables from `geo.*`. Call inside the load transaction."""
    conn.execute("DELETE FROM rent.suburb_postcode")
    conn.execute("DELETE FROM rent.postcode_adjacency")
    for statement in _METRES.split("; "):
        conn.execute(statement)  # fixed text
    conn.execute(_OVERLAPS)
    conn.execute(_POA_STATE, (SLIVER_M2,))
    kept = conn.execute(_KEPT, (SLIVER_M2,)).fetchall()
    kept_keys = {(row[0], row[3]) for row in kept}
    dropped = [
        float(area)
        for code, postcode, area in conn.execute(_SLIVER_ROWS, (SLIVER_M2,)).fetchall()
        if (code, postcode) not in kept_keys
    ]
    count, largest = len(dropped), max(dropped, default=0.0)
    other_state = [
        float(area)
        for code, postcode, area in conn.execute(_BIG_ROWS, (SLIVER_M2,)).fetchall()
        if (code, postcode) not in kept_keys
    ]
    log.info(
        "geography: %d overlap(s) of at least %.0f m2 not kept (a postcode of another state or of "
        "no state, and not the suburb's largest); largest %.0f m2",
        len(other_state),
        SLIVER_M2,
        max(other_state, default=0.0),
    )
    row = conn.execute(_CONTACTS).fetchone()
    contacts = int(row[0]) if row else 0
    log.info(
        "geography: dropped %d overlap sliver(s) under %.0f m2; largest dropped %.1f m2 "
        "(plus %d zero-area contact(s), where outlines only meet)",
        count,
        SLIVER_M2,
        largest,
        contacts,
    )
    batch: list[tuple[Any, ...]] = []
    seen: set[str] = set()
    for code, name, state, postcode, area, total in kept:
        primary = code not in seen  # ordered by overlap area, largest first
        seen.add(code)
        share = min(area / total, 1.0)
        batch.append((state, code, name, name_key(name), postcode, area, share, primary, edition))
    with conn.cursor() as cur:
        cur.executemany(_STORE_OVERLAP, batch)
    total_suburbs = _count(conn, "sal")
    unplaced = [str(r[0]) for r in conn.execute(_UNPLACED).fetchall()]
    log.info(
        "geography: %d suburb(s) have no postcode: %s", len(unplaced), ", ".join(unplaced[:30])
    )
    conn.execute(_BORDERS)
    no_line, noise = conn.execute(_BORDER_NOISE, (MIN_BORDER_M,)).fetchone() or (0, 0)
    log.info(
        "geography: %d postcode pair(s) meet only at a point; %d border(s) under %.0f m ignored",
        no_line,
        noise,
        MIN_BORDER_M,
    )
    conn.execute(_ADJACENT, (edition, MIN_BORDER_M, edition, MIN_BORDER_M))
    pairs = conn.execute("SELECT count(*) FROM rent.postcode_adjacency").fetchone()
    return {
        "suburbs": total_suburbs,
        "suburbs_with_postcode": len(seen),
        "overlaps": len(batch),
        "slivers_dropped": int(count),
        "contacts_ignored": int(contacts),
        "adjacent_pairs": int(pairs[0]) if pairs else 0,
        "short_borders_ignored": int(noise),
    }


def load_file(
    conn: psycopg.Connection[Any], source: Source, path: Path, report: dict[str, int] | None = None
) -> dict[str, int]:
    if source.name not in ("abs_poa_2021", "abs_sal_2021"):
        raise LoadError("not a geography source")
    kind = "poa" if source.name == "abs_poa_2021" else "sal"
    data = path.read_bytes()  # read once: the bytes that are hashed are the bytes that are parsed
    digest = hashlib.sha256(data).hexdigest()
    if not source.expected_sha256 or digest != source.expected_sha256:
        raise LoadError("the file does not match the pinned sha256; refusing to load it")
    rows = read_features(data, kind)
    result = {"features": len(rows)}
    with conn.transaction():
        # PostGIS looks spatial_ref_sys up through the search path; this load only
        conn.execute("SET LOCAL search_path = pg_catalog, rent, geo")
        _replace(conn, kind, rows, source.edition)
        if _count(conn, "poa") and _count(conn, "sal"):
            editions = conn.execute(
                "SELECT count(DISTINCT e) FROM (SELECT edition AS e FROM geo.poa "
                "UNION ALL SELECT edition FROM geo.sal) x"
            ).fetchone()
            if editions != (1,):
                raise LoadError("the two boundary files are from different editions")
            result.update(rebuild_derived(conn, source.edition))
    log.info("geography %s: loaded %d feature(s)", source.name, len(rows))
    if report is not None:
        report.update(result)
    return result


def connection_args(env: Mapping[str, str]) -> dict[str, Any]:
    try:
        return dbconfig.connection_args(
            env, role=LOADER_ROLE, credential_var="FAIRRENT_LOADER_PASSWORD"
        )
    except dbconfig.DbConfigError as exc:
        raise LoadError(str(exc)) from None


def loader_from_env(env: Mapping[str, str]) -> Callable[[Source, Path], Mapping[str, int]]:
    args = connection_args(env)

    def load(source: Source, path: Path) -> Mapping[str, int]:
        try:
            conn = psycopg.connect(**args, connect_timeout=10, autocommit=True)
        except psycopg.Error as exc:
            log.error("geography: could not connect (%s)", type(exc).__name__)
            raise LoadError("could not connect to the database as the loader role") from None
        with conn:
            return load_file(conn, source, path)

    return load

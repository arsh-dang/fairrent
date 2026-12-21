# 14. ABS ASGS 2021 boundaries: PostGIS overlap and adjacency precomputed into plain tables

Date: 2026-12-22
Status: Accepted (decisions K2 and K16, user; advisor option A)

## Context
NSW bond data is by postcode, but renters name suburbs. The ABS publishes no 2021 suburb-to-postcode correspondence, so the link must be computed from the ASGS 2021 boundary files (POA postal areas and SAL suburbs and localities, CC BY 4.0, GDA2020 shapefile zips of 53 MB and 99 MB). Parsing untrusted geometry, a superuser-only extension and files above the 50 MB fetch cap are all new. Pooling and `nearby_areas` also need postcode adjacency, which has been an empty file.

## Decision
- Parse the shapefiles with `pyshp`, a pure-Python reader, in memory as the loader role. No GDAL, no `ogr2ogr`, no GeoPackage (an untrusted SQLite file), nothing extracted to disk. Zip entries are allowlisted by name and extension and capped per entry, in total and by compression ratio.
- Fetch through the existing fetcher with a new `fixed_url` discovery: one exact URL on `www.abs.gov.au` under an ASGS path prefix. The size cap is per source, set to 1.5 x the actual size (read by a HEAD request, or a one-byte range read when HEAD sends no length), with a hard ceiling of 1 GiB in code; every other source stays at 50 MB. The file sha256 is pinned in the config; a different file is held for review.
- PostGIS is installed through `fairrent migrate` (ADR-0013) into its own schema `geo`, by an idempotent `migrations/geo/postgis_setup.sql` that runs after the numbered migrations when the server has the extension (migration 004 holds only the two plain derived tables, so the numbered migrations still run on any server). A server with PostGIS already in another schema is refused. Only the loader role writes `geo` and the derived tables; the tools role gets SELECT on the two derived tables and nothing in `geo`, so the data server needs no PostGIS and cannot run spatial queries.
- Overlap and adjacency are computed once at load time in SQL, in metres (Australia Albers, EPSG:3577; EPSG:9473 is not in PostGIS's table), into plain tables: `rent.suburb_postcode` (every overlapping postcode with its area share; primary = largest, no fixed percentage threshold; overlaps under 1,000 m2 dropped as geometry clean-up, with the count and largest dropped area logged) and `rent.postcode_adjacency` (shared border of positive length; a corner-only touch is not adjacent, so plain `ST_Touches` is not used).
- Only NSW and VIC features are kept from the national files.
- A suburb spanning several postcodes resolves to its primary postcode with a note naming the others and their shares; it is not `AMBIGUOUS_AREA` (SPEC 6).

## Consequences
- The tool contract keeps its shape; `area` accepts suburb names, `pool_adjacent` and `nearby_areas` start to work, so recordings of runs that use them change.
- One new dependency (`pyshp`); PostGIS tests need a PostGIS-capable Postgres and are skipped without one.
- A raised cap is per source and bounded in code, so it cannot spread to other sources. A wrong share or adjacency value would quietly pool the wrong postcodes, so the derived tables are rebuilt from the pinned files only and tested with corner, sliver and multi-postcode fixtures.
- Reversible: drop the three tables and the `geo` schema; nothing else depends on them.

-- DECISION K16 (ADR-0014): PostGIS in its own schema, plus the two tables that hold the ABS
-- boundaries (the derived plain tables are in migration 004). Run by `fairrent migrate` after the numbered migrations, on the local superuser connection
-- (ADR-0013 Amendment), whenever the server has PostGIS. It re-runs every time, so it must stay
-- idempotent and additive; any other change to it goes in a new numbered migration. It is kept out
-- of the numbered migrations because only a PostGIS-capable server can run it.
--
-- Only the loader role may touch `geo` (write the boundaries, call the spatial functions). The tools
-- role gets nothing here: it reads the two derived tables in `rent` and runs no spatial query.

CREATE SCHEMA IF NOT EXISTS geo;
CREATE EXTENSION IF NOT EXISTS postgis SCHEMA geo;
REVOKE ALL ON SCHEMA geo FROM PUBLIC;
REVOKE ALL ON SCHEMA geo FROM fairrent_tools, fairrent_api;
GRANT USAGE ON SCHEMA geo TO fairrent_loader;

CREATE TABLE IF NOT EXISTS geo.poa (
    code text PRIMARY KEY CHECK (code ~ '^[0-9]{4}$'),
    state text NOT NULL CHECK (state IN ('NSW', 'VIC')),
    area_sqkm double precision,
    edition text NOT NULL CHECK (edition <> ''),
    geom geo.geometry(MultiPolygon, 7844) NOT NULL
);
CREATE TABLE IF NOT EXISTS geo.sal (
    code text PRIMARY KEY CHECK (code ~ '^[0-9]{5}$'),
    name text NOT NULL CHECK (name <> '' AND length(name) <= 100 AND name !~ '[[:cntrl:]]'),
    state text NOT NULL CHECK (state IN ('NSW', 'VIC')),
    area_sqkm double precision,
    edition text NOT NULL CHECK (edition <> ''),
    geom geo.geometry(MultiPolygon, 7844) NOT NULL
);
CREATE INDEX IF NOT EXISTS poa_geom ON geo.poa USING gist (geom);
CREATE INDEX IF NOT EXISTS sal_geom ON geo.sal USING gist (geom);

GRANT SELECT, INSERT, DELETE ON geo.poa, geo.sal TO fairrent_loader;
GRANT SELECT ON geo.spatial_ref_sys TO fairrent_loader;
-- Temp tables for the load's working set (the loader role has no TEMP right by default).
DO $$
BEGIN
    EXECUTE format('GRANT TEMPORARY ON DATABASE %I TO fairrent_loader', current_database());
END
$$;

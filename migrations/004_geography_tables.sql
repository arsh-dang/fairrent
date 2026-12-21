-- DECISION K16 (ADR-0014): the two plain tables derived from the ABS ASGS 2021 boundaries. No
-- PostGIS needed here: the loader fills them (in one transaction, after computing overlaps and
-- borders in PostGIS, see migrations/geo/postgis_setup.sql) and the tools role only reads them.

-- Every postcode a suburb overlaps, with the overlap area and its share of the suburb's area.
-- Primary = the largest overlap (no fixed percentage threshold). Secondary overlaps under 1,000 m2
-- are dropped by the loader as geometry clean-up; a suburb with nothing bigger keeps its largest.
CREATE TABLE IF NOT EXISTS rent.suburb_postcode (
    state text NOT NULL CHECK (state IN ('NSW', 'VIC')),
    suburb_code text NOT NULL CHECK (suburb_code ~ '^[0-9]{5}$'),
    suburb_name text NOT NULL CHECK (suburb_name <> '' AND length(suburb_name) <= 100 AND suburb_name !~ '[[:cntrl:]]'),
    name_key text NOT NULL CHECK (name_key <> '' AND length(name_key) <= 100 AND name_key !~ '[[:cntrl:]]'),
    postcode text NOT NULL CHECK (postcode ~ '^[0-9]{4}$'),
    area_m2 double precision NOT NULL CHECK (area_m2 > 0),
    share double precision NOT NULL CHECK (share > 0 AND share <= 1.0001),
    is_primary boolean NOT NULL,
    source_edition text NOT NULL CHECK (source_edition <> ''),
    PRIMARY KEY (suburb_code, postcode)
);
CREATE INDEX IF NOT EXISTS suburb_postcode_name ON rent.suburb_postcode (name_key);
CREATE INDEX IF NOT EXISTS suburb_postcode_code ON rent.suburb_postcode (postcode);
-- one primary postcode per suburb
CREATE UNIQUE INDEX IF NOT EXISTS suburb_postcode_one_primary
    ON rent.suburb_postcode (suburb_code) WHERE is_primary;

-- Two postcodes that share a border of positive length (a corner-only touch is not adjacency).
-- Both directions are stored, so a lookup needs one index.
CREATE TABLE IF NOT EXISTS rent.postcode_adjacency (
    state text NOT NULL CHECK (state IN ('NSW', 'VIC')),
    postcode text NOT NULL CHECK (postcode ~ '^[0-9]{4}$'),
    neighbour text NOT NULL CHECK (neighbour ~ '^[0-9]{4}$' AND neighbour <> postcode),
    shared_border_m double precision NOT NULL CHECK (shared_border_m > 0),
    source_edition text NOT NULL CHECK (source_edition <> ''),
    PRIMARY KEY (postcode, neighbour)
);

GRANT SELECT, INSERT, DELETE ON rent.suburb_postcode, rent.postcode_adjacency TO fairrent_loader;
GRANT SELECT ON rent.suburb_postcode, rent.postcode_adjacency TO fairrent_tools;

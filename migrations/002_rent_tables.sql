-- Rent tables (SPEC section 9). Column types are provisional until the real files are inspected;
-- change them in a new numbered migration, never by editing this one.

CREATE TABLE IF NOT EXISTS rent.nsw_bond_lodgements (
    lodgement_month date NOT NULL CHECK (extract(day FROM lodgement_month) = 1),
    postcode text NOT NULL CHECK (postcode ~ '^[0-9]{4}$'),
    dwelling_type text NOT NULL CHECK (dwelling_type IN ('house', 'unit', 'other')),
    bedrooms smallint NOT NULL CHECK (bedrooms BETWEEN 0 AND 10),
    bedrooms_is_cap boolean NOT NULL DEFAULT false,  -- true for a bucket such as '4+'
    weekly_rent_aud numeric(8, 2) NOT NULL CHECK (weekly_rent_aud BETWEEN 50 AND 5000),
    source text NOT NULL CHECK (source <> ''),
    licence text NOT NULL CHECK (licence <> ''),
    source_period text NOT NULL CHECK (source_period <> ''),
    source_updated date,  -- when the publisher last updated the file (not our load time)
    row_hash text NOT NULL CHECK (row_hash ~ '^[0-9a-f]{64}$'),
    dup_seq integer NOT NULL CHECK (dup_seq >= 1),
    ingested_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (row_hash, dup_seq)
);
CREATE INDEX IF NOT EXISTS nsw_bond_lookup
    ON rent.nsw_bond_lodgements (postcode, dwelling_type, bedrooms, lodgement_month);
CREATE INDEX IF NOT EXISTS nsw_bond_source_period
    ON rent.nsw_bond_lodgements (source_period);

CREATE TABLE IF NOT EXISTS rent.vic_rent_medians (
    state text NOT NULL CHECK (state ~ '^[A-Z]{2,3}$'),
    area_name text NOT NULL CHECK (area_name <> '' AND length(area_name) <= 100 AND area_name !~ '[[:cntrl:]]'),
    area_kind text NOT NULL CHECK (area_kind <> '' AND length(area_kind) <= 40),
    period_end date NOT NULL,
    dwelling_type text NOT NULL CHECK (dwelling_type IN ('house', 'unit', 'other', 'all')),
    bedrooms_key smallint NOT NULL CHECK (bedrooms_key BETWEEN -1 AND 10),
    bedrooms_is_cap boolean NOT NULL DEFAULT false,
    median_weekly_aud numeric(8, 2) CHECK (median_weekly_aud BETWEEN 50 AND 5000),
    suppressed boolean NOT NULL,
    source text NOT NULL CHECK (source <> ''),
    licence text NOT NULL CHECK (licence <> ''),
    source_period text NOT NULL CHECK (source_period <> ''),
    source_updated date,
    ingested_at timestamptz NOT NULL DEFAULT now(),
    CHECK (suppressed = (median_weekly_aud IS NULL)),
    UNIQUE (state, area_name, area_kind, period_end, dwelling_type, bedrooms_key)
);
CREATE INDEX IF NOT EXISTS vic_medians_source_period
    ON rent.vic_rent_medians (source_period);

-- Loaders write (reload = delete-and-insert one source_period in one transaction); tools only read.
GRANT SELECT, INSERT, UPDATE, DELETE ON rent.nsw_bond_lodgements, rent.vic_rent_medians
    TO fairrent_loader;
GRANT SELECT ON rent.nsw_bond_lodgements, rent.vic_rent_medians TO fairrent_tools;

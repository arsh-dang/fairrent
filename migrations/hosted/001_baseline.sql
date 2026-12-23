-- The hosted database for public mode (ADR-0026, SPEC 15 AC-135). Applied by
-- `fairrent hosted-setup` as the database owner, who has CREATEROLE and is not a superuser.
-- The admin owns everything; the runtime roles own nothing. No passwords here. Never edit this
-- once it has run anywhere; add 002.

DO $$
DECLARE
    r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['fairrent_api', 'fairrent_tools', 'fairrent_purge'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
        -- a non-superuser cannot reset these attributes, so a role that has one is refused
        IF EXISTS (
            SELECT 1 FROM pg_roles WHERE rolname = r
              AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
        ) THEN
            RAISE EXCEPTION 'role % has attributes a runtime role must not have', r;
        END IF;
        IF EXISTS (
            SELECT 1 FROM pg_auth_members m JOIN pg_roles x ON x.oid = m.member WHERE x.rolname = r
        ) THEN
            RAISE EXCEPTION 'role % is a member of other roles; remove the memberships first', r;
        END IF;
    END LOOP;
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO fairrent_api, fairrent_tools, fairrent_purge',
        current_database()
    );
END
$$;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA rent;
CREATE SCHEMA checkpoints;
REVOKE ALL ON SCHEMA rent, checkpoints, migrations FROM PUBLIC;
GRANT USAGE ON SCHEMA rent TO fairrent_tools;
GRANT USAGE ON SCHEMA checkpoints TO fairrent_api, fairrent_purge;

ALTER ROLE fairrent_tools SET search_path = pg_catalog, rent;
ALTER ROLE fairrent_tools SET default_transaction_read_only = on;
ALTER ROLE fairrent_api SET search_path = checkpoints, pg_catalog;
ALTER ROLE fairrent_purge SET search_path = checkpoints, pg_catalog;
ALTER ROLE fairrent_tools SET statement_timeout = '5s';
ALTER ROLE fairrent_tools SET lock_timeout = '2s';
ALTER ROLE fairrent_tools SET idle_in_transaction_session_timeout = '10s';
ALTER ROLE fairrent_api SET statement_timeout = '10s';
ALTER ROLE fairrent_api SET lock_timeout = '5s';
ALTER ROLE fairrent_api SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE fairrent_purge SET statement_timeout = '60s';
ALTER ROLE fairrent_purge SET lock_timeout = '5s';
ALTER ROLE fairrent_purge SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE fairrent_tools CONNECTION LIMIT 10;
ALTER ROLE fairrent_api CONNECTION LIMIT 20;
ALTER ROLE fairrent_purge CONNECTION LIMIT 2;

-- The data. Same tables as local migrations 002 to 005 (a test compares them).
CREATE TABLE rent.nsw_bond_lodgements (
    lodgement_month date NOT NULL CHECK (extract(day FROM lodgement_month) = 1),
    postcode text NOT NULL CHECK (postcode ~ '^[0-9]{4}$'),
    dwelling_type text NOT NULL CHECK (dwelling_type IN ('house', 'unit', 'other')),
    bedrooms smallint NOT NULL CHECK (bedrooms BETWEEN 0 AND 10),
    bedrooms_is_cap boolean NOT NULL DEFAULT false,
    weekly_rent_aud numeric(8, 2) NOT NULL CHECK (weekly_rent_aud BETWEEN 50 AND 5000),
    source text NOT NULL CHECK (source <> ''),
    licence text NOT NULL CHECK (licence <> ''),
    source_period text NOT NULL CHECK (source_period <> ''),
    source_updated date,
    row_hash text NOT NULL CHECK (row_hash ~ '^[0-9a-f]{64}$'),
    dup_seq integer NOT NULL CHECK (dup_seq >= 1),
    ingested_at timestamptz NOT NULL DEFAULT now(),
    dwelling_code_raw text NOT NULL CHECK (dwelling_code_raw IN ('F', 'H', 'T', 'O')),
    UNIQUE (row_hash, dup_seq),
    CONSTRAINT nsw_bond_dwelling_map CHECK ((dwelling_code_raw, dwelling_type) IN
        (('F', 'unit'), ('H', 'house'), ('T', 'house'), ('O', 'other')))
);
CREATE INDEX nsw_bond_lookup
    ON rent.nsw_bond_lodgements (postcode, dwelling_type, bedrooms, lodgement_month);
CREATE INDEX nsw_bond_source_period ON rent.nsw_bond_lodgements (source_period);

CREATE TABLE rent.vic_rent_medians (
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
CREATE INDEX vic_medians_source_period ON rent.vic_rent_medians (source_period);

CREATE TABLE rent.suburb_postcode (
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
CREATE INDEX suburb_postcode_name ON rent.suburb_postcode (name_key);
CREATE INDEX suburb_postcode_code ON rent.suburb_postcode (postcode);
CREATE UNIQUE INDEX suburb_postcode_one_primary
    ON rent.suburb_postcode (suburb_code) WHERE is_primary;

CREATE TABLE rent.postcode_adjacency (
    state text NOT NULL CHECK (state IN ('NSW', 'VIC')),
    postcode text NOT NULL CHECK (postcode ~ '^[0-9]{4}$'),
    neighbour text NOT NULL CHECK (neighbour ~ '^[0-9]{4}$' AND neighbour <> postcode),
    shared_border_m double precision NOT NULL CHECK (shared_border_m > 0),
    source_edition text NOT NULL CHECK (source_edition <> ''),
    PRIMARY KEY (postcode, neighbour)
);
GRANT SELECT ON ALL TABLES IN SCHEMA rent TO fairrent_tools;

-- Runs. As local migrations 006 to 009, plus the owner of a public run and the rate records.
CREATE TABLE checkpoints.runs (
    thread_id   text PRIMARY KEY CHECK (char_length(thread_id) BETWEEN 1 AND 200),
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status      text NOT NULL DEFAULT 'running' CHECK (status IN (
        'running', 'awaiting_approval', 'approved', 'rejected_request', 'needs_clarification',
        'insufficient_data', 'rejected_by_human', 'expired', 'error'
    )),
    owner_hash  text CHECK (owner_hash ~ '^[0-9a-f]{64}$'),
    address_hash text CHECK (address_hash ~ '^[0-9a-f]{64}$')  -- a keyed hash, never an address
);
CREATE INDEX runs_created_at_idx ON checkpoints.runs (created_at);

CREATE TABLE checkpoints.spend (  -- unused in public mode: no model, no money
    thread_id text NOT NULL CHECK (char_length(thread_id) BETWEEN 1 AND 200),
    day       date NOT NULL DEFAULT ((now() AT TIME ZONE 'UTC')::date),
    usd       double precision NOT NULL CHECK (usd >= 0),
    is_open   boolean NOT NULL DEFAULT true,
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY
);
CREATE INDEX spend_day_idx ON checkpoints.spend (day);

CREATE TABLE checkpoints.rate_hits (
    key text NOT NULL CHECK (key ~ '^[0-9a-f]{64}$'),  -- a keyed hash, never an address
    at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX rate_hits_key_idx ON checkpoints.rate_hits (key, at);

GRANT SELECT, INSERT (thread_id, owner_hash, address_hash), UPDATE (status, finished_at)
    ON checkpoints.runs TO fairrent_api;
GRANT SELECT, INSERT (key) ON checkpoints.rate_hits TO fairrent_api;
GRANT SELECT, DELETE ON checkpoints.runs, checkpoints.rate_hits TO fairrent_purge;

-- The checkpoint library makes its own tables after this file, as the admin, in this schema.
ALTER DEFAULT PRIVILEGES IN SCHEMA checkpoints
    GRANT SELECT, INSERT, UPDATE ON TABLES TO fairrent_api;
ALTER DEFAULT PRIVILEGES IN SCHEMA checkpoints GRANT SELECT, DELETE ON TABLES TO fairrent_purge;

-- Roles, schemas and baseline privileges (SPEC section 9). Applied by fairrent.db.apply_migrations
-- on an admin connection. Idempotent. No passwords here. Roles start NOLOGIN; the runner sets
-- LOGIN and the password in one statement, so there is never a passwordless login window.

DO $$
DECLARE
    r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['fairrent_loader', 'fairrent_tools', 'fairrent_api'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I', r);
        END IF;
        -- Always harden, so a pre-existing role cannot keep dangerous attributes.
        EXECUTE format(
            'ALTER ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',
            r
        );
        -- Memberships (pg_write_all_data, a writer role, ...) would bypass the grants below.
        IF EXISTS (
            SELECT 1 FROM pg_auth_members m JOIN pg_roles x ON x.oid = m.member WHERE x.rolname = r
        ) THEN
            RAISE EXCEPTION 'role % is a member of other roles; remove the memberships first', r;
        END IF;
    END LOOP;
END
$$;

-- Nothing for PUBLIC: only the three roles may connect, and nobody gets TEMP or public-schema use.
DO $$
BEGIN
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO fairrent_loader, fairrent_tools, fairrent_api',
        current_database()
    );
END
$$;
REVOKE ALL ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA IF NOT EXISTS rent;
CREATE SCHEMA IF NOT EXISTS migrations;
CREATE SCHEMA IF NOT EXISTS checkpoints AUTHORIZATION fairrent_api;
REVOKE ALL ON SCHEMA rent, migrations FROM PUBLIC;
REVOKE ALL ON SCHEMA checkpoints FROM PUBLIC;
GRANT USAGE ON SCHEMA rent TO fairrent_loader, fairrent_tools;

-- Fixed search paths (no hijack through a writable schema) and a read-only default for tools.
ALTER ROLE fairrent_loader SET search_path = pg_catalog, rent;
ALTER ROLE fairrent_tools SET search_path = pg_catalog, rent;
ALTER ROLE fairrent_tools SET default_transaction_read_only = on;
-- The API role keeps `checkpoints` first: langgraph-checkpoint-postgres creates its tables with
-- unqualified names, and the API role owns that schema (no other role can create there).
ALTER ROLE fairrent_api SET search_path = checkpoints, pg_catalog;

-- Defence in depth for the tools role: time limits and connection caps (values are provisional).
ALTER ROLE fairrent_tools SET statement_timeout = '5s';
ALTER ROLE fairrent_tools SET lock_timeout = '2s';
ALTER ROLE fairrent_tools SET idle_in_transaction_session_timeout = '10s';
ALTER ROLE fairrent_tools CONNECTION LIMIT 10;
ALTER ROLE fairrent_loader CONNECTION LIMIT 5;
ALTER ROLE fairrent_api CONNECTION LIMIT 20;

-- Large-object creation and writes are open to PUBLIC by default; close that write route.
REVOKE EXECUTE ON FUNCTION
    pg_catalog.lo_create(oid), pg_catalog.lo_creat(integer),
    pg_catalog.lo_from_bytea(oid, bytea), pg_catalog.lowrite(integer, bytea),
    pg_catalog.lo_put(oid, bigint, bytea)
    FROM PUBLIC;

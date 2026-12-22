-- Money held or spent per API job, for the daily cap (SPEC 14, ADR-0017). A reservation is an
-- open row; settling replaces its amount with the real cost. Rows older than 30 days are purged.

CREATE TABLE checkpoints.spend (
    thread_id text NOT NULL CHECK (char_length(thread_id) BETWEEN 1 AND 200),
    day       date NOT NULL DEFAULT ((now() AT TIME ZONE 'UTC')::date),
    usd       double precision NOT NULL CHECK (usd >= 0),
    is_open   boolean NOT NULL DEFAULT true
);
CREATE INDEX spend_day_idx ON checkpoints.spend (day);

REVOKE ALL ON checkpoints.spend FROM PUBLIC;
GRANT SELECT, DELETE, INSERT (thread_id, usd), UPDATE (usd, is_open)
    ON checkpoints.spend TO fairrent_api;

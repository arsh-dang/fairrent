-- One row per agent run, for the 30-day purge (SPEC 9, AC-35, ADR-0016). The library's checkpoint
-- tables are created by its own setup() as fairrent_api; this table is ours.
-- created_at is set by the database: the column grants below give the API role no way to insert or
-- update it. (The role owns the schema and can delete rows: ADR-0016 accepts that.)

CREATE TABLE checkpoints.runs (
    thread_id   text PRIMARY KEY CHECK (char_length(thread_id) BETWEEN 1 AND 200),
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status      text NOT NULL DEFAULT 'running' CHECK (status IN (
        'running', 'awaiting_approval', 'approved', 'rejected_request', 'needs_clarification',
        'insufficient_data', 'rejected_by_human', 'error'
    ))
);
CREATE INDEX runs_created_at_idx ON checkpoints.runs (created_at);

REVOKE ALL ON checkpoints.runs FROM PUBLIC;
GRANT SELECT, DELETE, INSERT (thread_id), UPDATE (status, finished_at)
    ON checkpoints.runs TO fairrent_api;

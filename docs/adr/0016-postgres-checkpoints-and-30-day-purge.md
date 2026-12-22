# 16. Postgres checkpoints and 30-day purge
Date: 2026-12-22
Status: Accepted

## Context
The graph pauses for human approval (ADR-0005), for days if needed, so its state must survive a restart. Retention is 30 days (AC-35). ADR-0013 and migration 001 give the `checkpoints` schema to the `fairrent_api` role. The library's checkpoint tables are its own and are not assumed to carry a usable creation time. Approved reports exist only in checkpoint state. FairRent is currently a local, single-user application.

## Options considered
1. **Library `setup()` as `fairrent_api`, run by `fairrent migrate`; our own `runs` table; `fairrent purge` CLI.** Pro: no new role; the library owns its schema and upgrades. Con: the role that runs the graph can also delete every checkpoint.
2. **Copy the library's SQL into numbered migrations; a separate purge role.** Pro: least privilege. Con: drifts on every library upgrade, a fourth password, more setup.
3. **`setup()` and purge at application startup.** Pro: no cron entry. Con: schema changes at runtime and unattended deletion.

## Decision
We will take option 1.
- `langgraph-checkpoint-postgres` is pinned to an exact version. `fairrent migrate` runs its `setup()` as `fairrent_api`. An upgrade means a new pin and re-running the behaviour tests.
- A numbered migration adds `checkpoints.runs`, with a database-set `created_at`.
- `fairrent purge` deletes whole threads whose `runs.created_at` is older than 30 days, whatever their status. It is a dry run unless `--apply` is given (cron uses `--apply`). There is no age option.
- Approved reports are deleted with their thread. This is intended.
- Stored state is deserialised with a strict allowlist set in code; an unknown type fails to load.
- Resume and purge take the same per-thread Postgres advisory lock.

Found while building (langgraph-checkpoint-postgres 3.3.0), covered by `tests/test_checkpoint_library.py` and `tests/test_checkpoints.py`:
- `setup()` is not transactional and builds indexes concurrently, so it runs under a try-lock.
- `delete_thread` rolls back as a whole when one of its statements fails; purge still wraps it with the `runs` row in one transaction.
- The library's strict mode does not fail on a blocked type: it returns the raw payload. "Fails to load" therefore needs our own decode hook, which uses private names in `langgraph-checkpoint` (`EXT_CONSTRUCTOR_KW_ARGS`, `__unpack_ext_hook__`) and imports `ormsgpack` directly; `langgraph-checkpoint` is therefore pinned as well, and the tests guard it.
- LangGraph checkpoints the resume value itself, so revise notes are cleaned before the graph sees them.
- LangGraph also checkpoints the `repr` of a node's exception, so nodes turn unexpected exceptions into a fixed-text `error` and send the scrubbed traceback to the log.
- A run cut off part-way can receive no further decision: it is recorded as `error`, finally (decision K26).

## Consequences
- Good: paused runs survive restarts; one schema owner; retention is enforced by one command.
- Bad: **`fairrent_api` can delete everything** in `checkpoints`. A bug or a compromise of the API process can destroy all runs and reports. Accepted for a local single-user app. Option 2 (a separate purge role) is the upgrade path, to be revisited before real users.
- Bad: approved reports are lost after 30 days; exporting them is future frontend work.
- Bad: purge only happens if someone runs it (cron).
- Reversible: the design can change by a new migration and ADR. Purged rows cannot be recovered without a database backup.

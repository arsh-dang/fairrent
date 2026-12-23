# 26. Hosted schema without a superuser

Date: 2026-12-23
Status: Proposed. It amends ADR-0013 for the hosted database only, and serves ADR-0025.

## Context
`fairrent migrate` refuses a remote host and a non-superuser (ADR-0013), and migration 001 needs a superuser. A hosted Postgres such as Neon gives neither. Applied migrations are never edited.

## Decision
- A separate SQL baseline in `migrations/hosted/`, applied by a new command, `fairrent hosted-setup`. Local migrations and `migrate` do not change.
- The admin is the database owner with `CREATEROLE`, not a superuser. Its password is typed at the prompt, never stored. A remote host needs `verify-full`. The command reads the real environment only, never the settings file: that file holds the local database's passwords, which must not become the hosted roles'.
- The admin owns every schema and table, including the checkpoint library's, which the command creates. Runtime roles own nothing:
  - `fairrent_tools`: `SELECT` on `rent`, read-only by default.
  - `fairrent_api`: `SELECT`, `INSERT`, `UPDATE` in `checkpoints`; no `CREATE`, no `DELETE`.
  - `fairrent_purge`: `SELECT`, `DELETE` in `checkpoints`. This is the separate purge role ADR-0016 asked for before real users.
- No loader role: data is copied in by the admin.
- Public-only columns and tables (run owner, rate records) live in the baseline, so local tables are untouched. Later hosted changes are new numbered files beside it.
- A test builds both schemas and compares tables and columns, so the two cannot drift unseen.

## Consequences
- Good: no superuser; least privilege at run time.
- Bad: two places define the tables; the comparison test is the guard.
- Bad: without a superuser, `EXECUTE` on the large-object functions cannot be revoked from `PUBLIC`. Runtime roles run only the application's own parameterised SQL. Accepted for a database holding public data and 24-hour runs.
- Reversible: yes; drop the hosted database.

## Known limits

- Neon's documentation (read 2026-12-23, <https://neon.com/docs/manage/roles>) says role passwords must be sent as plain text and hashed ones are refused. This command sends a SCRAM verifier, so its password step would fail there. To be decided before the database is made (task 9).

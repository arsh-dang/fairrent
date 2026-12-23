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

- A statement that fails is written to the server's own error log with its text (`log_min_error_statement`), and only a superuser can turn that off. Use long random passwords so the host does not refuse one, and change them if the command reports a failed password step.
- If the host loads `pg_stat_statements` with utility tracking, it may keep the statement; an administrator of that database can read it.

## Amendment 1 (2026-12-24, decided by the user): plain-text passwords

Neon's documentation (read 2026-12-23, <https://neon.com/docs/manage/roles>) says role passwords must be sent as plain text and hashed ones are refused.

- For a remote server, `hosted-setup` sends the password itself, only when the connection is `verify-full`, TLS is in use and a root certificate is named. Any other remote connection is refused. A local server still gets the SCRAM verifier.
- It refuses unless `log_statement` is `none`, `log_min_duration_statement` and `log_min_duration_sample` are `-1` and `log_transaction_sample_rate` is `0`, so the server does not log the statement. It never prints or logs the statement or the driver's text.

Tested 2026-12-24 in the container: `sslrootcert=system` fails to verify there even when the certificate authority is in Debian's store, because psycopg's bundled OpenSSL looks elsewhere. The image sets `FAIRRENT_DB_SSLROOTCERT=/etc/ssl/certs/ca-certificates.crt`; do not override it with `system` on the platform. Where `hosted-setup` is run from, name a CA file as well if `system` does not verify.

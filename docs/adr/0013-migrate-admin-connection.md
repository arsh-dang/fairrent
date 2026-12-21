# 13. Apply migrations through `fairrent migrate` as a local superuser whose credential never comes from the settings file

Date: 2026-12-22
Status: Accepted (decision K10, user; advisor option B)

## Context
Migrations and the three role passwords were applied only by tests. Nothing in the CLI could do it, and ad-hoc scripts that import the settings loader are forbidden (K8). The migrations need a superuser: 001 revokes on `pg_catalog` large-object functions and creates a schema owned by `fairrent_api`, and K2 will add `CREATE EXTENSION postgis`, which is untrusted. The admin credential is the strongest secret in the project.

## Decision
- `fairrent migrate --admin-user NAME [--ask-admin-password]`. The user name is required, with no default. There is no admin password setting and nothing admin-related is read from the settings file (ADR-0011's allowlist is unchanged). The credential comes from libpq's own sources (trust or peer, `~/.pgpass`, `PGPASSWORD`) or a no-echo prompt whose value is added to the redactor.
- One host and TLS rule: `dbconfig` builds the server part of every connection (role or admin). The admin connection is stricter: only literal loopback hosts and socket paths (ADR-0012's list), refused outright otherwise, with no flag; `PGHOSTADDR`, `PGSERVICE`, `PGSERVICEFILE` and `PGOPTIONS` are refused in every TLS mode, so the gap ADR-0012 left for an unset mode is closed for the admin path; an unset mode is sent as an explicit `prefer` so `PGSSLMODE` cannot leak in; loopback names are pinned to their literal IP.
- Order: role passwords are validated before connecting; then the connection; then the session must be a superuser; then a non-blocking advisory lock (`pg_try_advisory_lock`, "another migrate is running"); then migrations; then passwords. A re-run applies nothing and sets the passwords again, so changing a password means re-running migrate.
- Output names versions and roles, never values; connection failures print the label shared with `fairrent doctor`.
- Creating the database stays outside the program (`CREATE DATABASE`, no secret involved).

## Options considered
- A: `FAIRRENT_ADMIN_PASSWORD` from the real environment only. A superuser password would sit in shell history and every child process, and a new key name invites putting it in the file. Rejected.
- C: admin user and password in the settings file. Every command would load the superuser secret and the allowlist would widen. Rejected.

## Consequences
- Local dev and a single-host deployment work; a managed remote database (no true superuser) needs its own decision and a non-superuser migration path.
- Roles are cluster-wide: fine for a dedicated container. Applied migrations are recorded for good; a change is a new migration.
- Trust authentication in the dev container means doctor proves nothing about passwords until its host rules use scram-sha-256.

## Amendment (K16, 2026-12-22): PostGIS setup file
After the numbered migrations, `fairrent migrate` also runs `migrations/geo/postgis_setup.sql` when the server has the PostGIS extension available (ADR-0014). The file is idempotent and additive and re-runs every time; it is not checksummed, so a change to what it creates other than adding to it must be a new numbered migration. PostGIS already installed in a schema other than `geo` is refused. A server without PostGIS skips it and migrate prints a note.

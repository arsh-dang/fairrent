# 12. Database TLS: verify-full for remote hosts, TLS off only on a literal loopback host

Date: 2026-12-22
Status: Accepted (decision K9, user; advisor option B)

## Context
`dbconfig.connection_args` (used by the loader, the MCP server, `fairrent doctor` and later the API) accepted only `require`, `verify-ca` and `verify-full` for `FAIRRENT_DB_SSLMODE`, and demanded `verify-full` (or unset) for remote hosts. A local Docker Postgres has no TLS, so `fairrent doctor` showed the config refusing `disable`. Turning TLS off sends the role password and the rent rows in plain text, so the host check is the only thing that confines that to this machine.

## Decision
- `FAIRRENT_DB_SSLMODE=disable` is allowed only when `FAIRRENT_DB_HOST` is exactly `127.0.0.1`, `::1` or `localhost`, or a unix socket path (libpq never uses TLS on a socket). Exact string match, no DNS: `[::1]`, `0:0:0:0:0:0:0:1`, `127.0.0.2`, `127.1`, `localhost.`, `LOCALHOST`, comma lists and any name that merely resolves to loopback (`localtest.me`, `127.0.0.1.nip.io`) are refused.
- With TLS off the connection is pinned to the literal IP through `hostaddr` (`localhost` becomes `127.0.0.1`), so no name lookup decides where the connection goes.
- With TLS off the settings are refused if `PGHOSTADDR`, `PGSERVICE` or `PGSERVICEFILE` is present, because libpq reads them from the real environment and they can send a "local" connection to another server in plain text. The MCP child already receives only `dbconfig.TOOLS_ENV` plus PATH.
- `prefer` and `allow` stay refused everywhere (an unset mode on a local host already behaves like `prefer`, so `prefer` adds nothing). Remote hosts still need `verify-full` (or unset); `require` and `verify-ca` are allowed only for local hosts, as before.
- `fairrent doctor` prints "TLS off: allowed for loopback only" when `disable` is in effect.

## Options considered
- Allow `disable` or `prefer` on loopback as first proposed, without the pin and the variable check: leaves the PGHOSTADDR/PGSERVICE redirect open and adds nothing for `prefer`. Rejected (advisor).
- Leave the setting unset for local Docker (implicit `prefer`): no code, but plain text stays implicit and the redirect hole stays. Rejected.
- Give the Docker Postgres TLS and verify it: needs `sslrootcert`, which is not an allowed setting key (ADR-0011): a separate decision. Not now.

## Consequences
- A local Docker database works with `FAIRRENT_DB_SSLMODE=disable` and `FAIRRENT_DB_HOST=127.0.0.1` (or `localhost`); a remote database is unchanged.
- Real limit: code cannot tell a plain TCP forward from loopback to a remote database from a local server. SSH tunnels encrypt; a plain forward is not loopback and must not be used.
- The PG* variable check applies only when TLS is off; the same redirect exists today for an unset mode on a local host and is not closed by this ADR.
- Reversible: yes. One function in `dbconfig.py`.

# FairRent web

The frontend: a loopback proxy and screens (ADR-0019). Tokens come from `docs/design/DESIGN.md`.

## Run it

`pnpm install && pnpm build` once, then from the repository root `uv run fairrent serve` and
`uv run fairrent web`. Only `fairrent web` holds the API token.

## Work on the screens

Two terminals in `web/`: `pnpm stub` (made-up data on 127.0.0.1:8787) and `pnpm dev`
(http://127.0.0.1:3000).

The development server never gets the token: it refuses to start if `FAIRRENT_API_TOKEN` is set.
Next answers some of its own development paths before our Host check, so a website you visit could
reach them by pointing its domain name at your machine. The Node inspector route, which would run
its code, is disabled (`scripts/no-inspector.cjs`), and so is "open in editor". Stop `pnpm dev` when you are not using it.

## Checks

`pnpm check`: lint, types, unit tests, a development-server check (inspector, MCP, agent files,
token) and a build searched for the token. `pnpm tokens` regenerates the theme.

`pnpm e2e`: builds, then drives the three screens in Chromium against the real API in replay mode.
`../tests/e2e_stack.py` starts a throwaway Postgres with made-up rents, records scripted model
replies for that data, and runs `fairrent serve` (port 8790) and `fairrent web` (port 3101) from an
empty directory, so no settings file is read. No key, no network. It needs PostgreSQL's `initdb`,
`pg_ctl` and `psql`, and `pnpm exec playwright install chromium` once. `pnpm screenshots` also
rewrites `docs/screenshots/` (demo data).

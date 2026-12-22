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

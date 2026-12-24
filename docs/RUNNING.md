# Running FairRent

Everything needed to run it on your own machine. The [README](../README.md) has the short version.

## Before you type anything real

This is about running it yourself. The live demo sends nothing to a model.

The default model is the Gemini API free tier. Google's pricing page lists "Used to improve our products: Yes" for the free tier ([source](https://ai.google.dev/gemini-api/docs/pricing), checked 2026-12-20), and people may review that data.

- Use **only made-up input** with the free tier. The app refuses to start with `MODEL_TIER=free` and `ALLOW_REAL_USER_DATA=true`. Real users need a local model (Ollama): paid tiers are not supported yet.
- Do not use `--live` with personal input: replies are recorded under `evals/recordings/` and could be committed.
- Keys live only in `.env`, never in logs, checkpoints or errors.
- Checkpoints and reports are due for deletion 30 days after a run starts, but nothing is deleted by itself: `uv run fairrent purge` lists what is due and `--apply` deletes it. Schedule it.

## Tests

```
uv sync
uv run pytest -q
```

No key or database needed: the tests use scripted models, and those that need Postgres use a throwaway local cluster (skipped if `initdb` is missing).

## How a report is decided

A percentile and a typical range are shown only with at least 20 matching records. With 8 to 19 there is a draft without them, and with fewer than 8 there is no report. A [first live run](examples/first-run.md) on real records shows a whole report.

## Run it with real data

Needs PostgreSQL with PostGIS. Create a database (`createdb fairrent`), then copy the example settings, make the copy readable only by you (the program refuses it otherwise) and fill it in:

```
cp .env.example .env && chmod 600 .env
```

```
uv run fairrent migrate --admin-user <superuser>
uv run fairrent fetch --load                                    # boundaries and the latest NSW month
uv run fairrent fetch --source nsw_bonds --backfill 24 --load   # 24 months, for enough records
uv run fairrent doctor
```

For a live model, set `MODEL_PROVIDER` (`gemini`, the default, or `ollama`), `MODEL_NAME` (required, no default) and, for Gemini, `GEMINI_API_KEY`. Paid tiers are refused until their costs are accounted for.

`doctor` reports on the settings and database access without printing any value. Then either ask in the terminal (`uv run fairrent ask "..." --synthetic --live`), or start the API and the web app.

### Web app

```
pnpm --dir web install && pnpm --dir web build   # once
uv run fairrent serve                            # one terminal
uv run fairrent web                              # another, then open http://127.0.0.1:3000
```

Needs Node 22 or newer and pnpm 10. `serve` replays recorded replies, which only answers requests already recorded: add `--live` for your own (made-up) ones. The web app holds the API token itself, so the browser never receives it. Anyone on your machine who can reach the page can approve reports ([ADR-0019](adr/0019-web-frontend-loopback-proxy.md)): it is not built to be exposed to a network. The live demo is a separate mode with its own guards.

The screenshots in this table show **demo data**: made-up rents and scripted model text from the browser tests.

| Screen (demo data) | 390px | 1024px | 1440px |
|---|---|---|---|
| Landing | ![Landing page, demo data, 390px](screenshots/landing-390.png) | ![Landing page, demo data, 1024px](screenshots/landing-1024.png) | ![Landing page, demo data, 1440px](screenshots/landing-1440.png) |
| Progress | ![Check running, demo data, 390px](screenshots/progress-390.png) | ![Check running, demo data, 1024px](screenshots/progress-1024.png) | ![Check running, demo data, 1440px](screenshots/progress-1440.png) |
| Report | ![Draft under review, demo data, 390px](screenshots/report-390.png) | ![Draft under review, demo data, 1024px](screenshots/report-1024.png) | ![Draft under review, demo data, 1440px](screenshots/report-1440.png) |

The About page's eval score and test counts come from `uv run python scripts/results.py`; run it after adding tests, or CI fails.

Web checks: `pnpm --dir web check` (lint, types, tests, a search of the build for the token). Browser tests: `pnpm --dir web e2e`, in replay mode with no key; they need `initdb`, `pg_ctl`, `psql` and, once, `pnpm --dir web exec playwright install chromium`.

### HTTP API

`uv run fairrent serve` listens on 127.0.0.1:8000 (`--port` to change). It needs `FAIRRENT_API_TOKEN` (32 or more characters; `openssl rand -hex 32`) and `FAIRRENT_APPROVER`. To use the example below, export the same token in your shell. Send either a `message` or the form's `request` (`area_text`, `bedrooms`, `dwelling_type`, `asking_weekly_rent_aud`), which needs no model call to read it. In replay mode a request with no recording ends `error` / `NO_RECORDING`.

```
curl -s http://127.0.0.1:8000/runs -H "Authorization: Bearer $FAIRRENT_API_TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" -H 'Content-Type: application/json' \
  -d '{"message": "2-bed unit in postcode 2300, asking $520/week", "synthetic": true}'
```

Endpoints and errors: [SPEC](SPEC.md) section 14.

## Data

| State | Source | Used in reports |
|---|---|---|
| NSW | Fair Trading rental bond lodgements (individual records, by postcode) | yes |
| NSW and VIC | ABS statistical boundaries (suburbs and adjacent postcodes) | yes |
| VIC | Homes Victoria moving annual medians | not yet (see the roadmap in the [README](../README.md)) |

`uv run fairrent fetch [--source NAME] [--load]` downloads into `data/quarantine/`, checks the file, and only then moves it to `data/raw/`. Nothing loads without `--load`. A blocked download or a web page in place of a file is refused and never worked around ([ADR-0008](adr/0008-automated-source-fetching.md)); such a source is imported by hand with `uv run fairrent import --source NAME --file PATH`, which runs the same checks. Details and exit codes: [SPEC](SPEC.md) section 9.

Raw data files are not part of this repository.

To keep the data current and old runs purged, schedule both from the repository directory, for example with cron:

```
0 6 1 * * cd /path/to/fairrent && uv run fairrent fetch --load >> data/fetch.log 2>&1
30 6 * * * cd /path/to/fairrent && uv run fairrent purge --apply >> data/purge.log 2>&1
```

## Security

- The web server and API listen on `127.0.0.1` only. The browser never holds the API token ([ADR-0019](adr/0019-web-frontend-loopback-proxy.md)).
- The agent reaches rent data only through read-only tools, with a database role that can only read.
- Secrets are kept in the local settings file and never appear in logs, checkpoints or errors.
- The public demo is a separate mode with its own guards ([ADR-0025](adr/0025-public-demo-mode.md), [deploy runbook](runbooks/deploy.md)).

## Evals

`uv run python evals/run_evals.py --provider gemini --model ID` runs the evals on made-up data; `--live` records new replies (free Gemini only). A run stopped by a quota is reported as incomplete, never as a pass.

A complete `--live` run of every task also writes `evals/live.json`; then run `uv run python scripts/results.py` to put it in the README. The latest run of each mode (replay calls no model, so it has no latency or tokens; latency is model time per task, without rate-limit waits):

| Date | Model | Mode | Passed | Skipped | Latency | Tokens |
|---|---|---|---|---|---|---|
| 2026-12-25 | gemini-3.5-flash-lite | replay | 34/34 | 15 |  |  |
| 2026-12-25 | gemini-3.5-flash-lite | live | 34/34 | 15 | 2.8s | 25172 |

## Data figures on the landing page

This is for the maintainer: with only part of the data loaded, do not commit the result. After loading new data, run `uv run fairrent coverage` and commit `web/src/lib/coverage.json`. Where the data manifest is present, a test fails if the file's records, months or latest month differ from it.

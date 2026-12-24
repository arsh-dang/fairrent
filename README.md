# <picture><source media="(prefers-color-scheme: dark)" srcset="docs/brand/fairrent-logo-dark.svg"><img src="docs/brand/fairrent-logo.svg" alt="FairRent" height="40"></picture>

[![CI](https://github.com/arsh-dang/fairrent/actions/workflows/ci.yml/badge.svg)](https://github.com/arsh-dang/fairrent/actions/workflows/ci.yml)

**[Live demo](https://fairrent.fly.dev)** (no AI model, see [below](#live-demo))

FairRent checks whether an asking weekly rent is fair, using recorded rents for the same area, size and type of home. An AI agent drafts the report, and nothing is final until a human approves it.

It is a portfolio project with New South Wales data. It runs in full on your own machine, and a cut-down public demo is hosted online.

## Example

A [live run](docs/examples/first-run.md) on real NSW bond lodgements, with a made-up asking rent: *2-bed unit in postcode 2300, $900/week*. The report as approved in the web app:

<img src="docs/screenshots/live-report-2300.png" width="470" alt="Approved report for a 2-bedroom unit in postcode 2300 asking $900: above typical, median $740, 179 recent leases, 84th percentile, typical range $625 to $850, two cheaper areas nearby and three negotiation points.">

© State of New South Wales. For current information go to www.nsw.gov.au.

## Live demo

<https://fairrent.fly.dev>. It runs the same calculations on the same data, with these differences:

- **No AI model and no model key.** You use the form, code writes the report, and there are no negotiation points or requests for changes. A [recorded example](https://fairrent.fly.dev/examples) shows what a model adds.
- You still approve or reject your own draft, and only you can read it.
- A check is deleted 24 hours after it is run. The site and its database are in Singapore ([privacy note](https://fairrent.fly.dev/privacy)).
- One check at a time, and 20 checks an hour from one network address.
- The server sleeps when nobody is using it, so the first visit can be slow while it wakes.

Decisions: [public mode](docs/adr/0025-public-demo-mode.md), [hosting](docs/adr/0027-public-demo-in-singapore.md). Deploy, rollback and monitoring: [runbook](docs/runbooks/deploy.md).

## How it works

1. You give a suburb or postcode, bedrooms, dwelling type and asking weekly rent, in the web form, the HTTP API or the terminal.
2. A LangGraph agent reads rent records through its own MCP server, which can only read. Too few records widens the search step by step.
3. Code and SQL compute every median, range and percentile. Code also writes the explanation of the verdict. The model only reads a typed request and writes negotiation points, and the draft is checked against the figures.
4. A human approves, asks for changes or rejects. Only an approved draft becomes a report.

A percentile and a typical range are shown only with at least 20 matching records. With 8 to 19 there is a draft without them, and with fewer than 8 there is no report.

**Stack:** Python 3.12, uv, LangGraph, FastMCP, FastAPI, Postgres, Next.js. The model is one setting (`MODEL_PROVIDER` + `MODEL_NAME`): Gemini's free tier (default) or a local model through Ollama. Paid tiers, Anthropic included, are refused until their costs are accounted for.

## Try it without an API key or a database

Needs [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run pytest -q
uv run python evals/run_evals.py --provider gemini --model gemini-3.5-flash-lite
```

The tests use scripted models, and tests that need Postgres use a throwaway local cluster (skipped if `initdb` is missing). The evals replay recorded model replies through the real agent against made-up data: no network, database or key.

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

`doctor` reports on the settings and database access without printing any value. Then either ask in the terminal (`uv run fairrent ask "..." --synthetic --live`), or start the API and the web app.

### Web app

```
pnpm --dir web install && pnpm --dir web build   # once
uv run fairrent serve                            # one terminal
uv run fairrent web                              # another, then open http://127.0.0.1:3000
```

Needs Node 22 or newer and pnpm 10. `serve` replays recorded replies, which only answers requests already recorded: add `--live` for your own (made-up) ones. The web app holds the API token itself, so the browser never receives it. Anyone on your machine who can reach the page can approve reports ([ADR-0019](docs/adr/0019-web-frontend-loopback-proxy.md)): it is not built to be exposed to a network. The live demo is a separate mode with its own guards.

The screenshots in this table show **demo data**: made-up rents and scripted model text from the browser tests.

| Screen (demo data) | 390px | 1024px | 1440px |
|---|---|---|---|
| Landing | ![Landing page, demo data, 390px](docs/screenshots/landing-390.png) | ![Landing page, demo data, 1024px](docs/screenshots/landing-1024.png) | ![Landing page, demo data, 1440px](docs/screenshots/landing-1440.png) |
| Progress | ![Check running, demo data, 390px](docs/screenshots/progress-390.png) | ![Check running, demo data, 1024px](docs/screenshots/progress-1024.png) | ![Check running, demo data, 1440px](docs/screenshots/progress-1440.png) |
| Report | ![Draft under review, demo data, 390px](docs/screenshots/report-390.png) | ![Draft under review, demo data, 1024px](docs/screenshots/report-1024.png) | ![Draft under review, demo data, 1440px](docs/screenshots/report-1440.png) |

The About page's eval score and test counts come from `uv run python scripts/results.py`; run it after adding tests, or CI fails.

Web checks: `pnpm --dir web check` (lint, types, tests, a search of the build for the token). Browser tests: `pnpm --dir web e2e`, in replay mode with no key; they need `initdb`, `pg_ctl`, `psql` and, once, `pnpm --dir web exec playwright install chromium`.

### HTTP API

`uv run fairrent serve` listens on 127.0.0.1:8000 (`--port` to change). It needs `FAIRRENT_API_TOKEN` (32 or more characters; `openssl rand -hex 32`) and `FAIRRENT_APPROVER`. To use the example below, export the same token in your shell. Send either a `message` or the form's `request` (`area_text`, `bedrooms`, `dwelling_type`, `asking_weekly_rent_aud`), which needs no model call to read it. In replay mode a request with no recording ends `error` / `NO_RECORDING`.

```
curl -s http://127.0.0.1:8000/runs -H "Authorization: Bearer $FAIRRENT_API_TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" -H 'Content-Type: application/json' \
  -d '{"message": "2-bed unit in postcode 2300, asking $520/week", "synthetic": true}'
```

Endpoints and errors: [SPEC](docs/SPEC.md) section 14.

## Before you type anything real

This section is about running it yourself. The live demo sends nothing to a model.

The default model is the Gemini API free tier. Google's pricing page lists "Used to improve our products: Yes" for the free tier ([source](https://ai.google.dev/gemini-api/docs/pricing), checked 2026-12-20), and people may review that data.

- Use **only made-up input** with the free tier. The app refuses to start with `MODEL_TIER=free` and `ALLOW_REAL_USER_DATA=true`. Real users need a local model (Ollama): paid tiers are not supported yet.
- Do not use `--live` with personal input: replies are recorded under `evals/recordings/` and could be committed.
- Keys live only in `.env`, never in logs, checkpoints or errors.
- Checkpoints and reports are due for deletion 30 days after a run starts, but nothing is deleted by itself: `uv run fairrent purge` lists what is due and `--apply` deletes it. Schedule it.

## Data

| State | Source | Used in reports |
|---|---|---|
| NSW | Fair Trading rental bond lodgements (individual records, by postcode) | yes |
| NSW and VIC | ABS statistical boundaries (suburbs and adjacent postcodes) | yes |
| VIC | Homes Victoria moving annual medians | not yet (see roadmap) |

`uv run fairrent fetch [--source NAME] [--load]` downloads into `data/quarantine/`, checks the file, and only then moves it to `data/raw/`. Nothing loads without `--load`. A blocked download or a web page in place of a file is refused and never worked around ([ADR-0008](docs/adr/0008-automated-source-fetching.md)); such a source is imported by hand with `uv run fairrent import --source NAME --file PATH`, which runs the same checks. Details and exit codes: [SPEC](docs/SPEC.md) section 9.

Raw data files are not part of this repository.

To keep the data current and old runs purged, schedule both from the repository directory, for example with cron:

```
0 6 1 * * cd /path/to/fairrent && uv run fairrent fetch --load >> data/fetch.log 2>&1
30 6 * * * cd /path/to/fairrent && uv run fairrent purge --apply >> data/purge.log 2>&1
```

## Data attribution

All three data sources are licensed CC BY 4.0 and need the credit below. Reports carry the matching line in their "Data sources" section.

- **NSW rental bond lodgements** (NSW Fair Trading): "© State of New South Wales. For current information go to www.nsw.gov.au." Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Victoria, Rental Report - Quarterly: Moving Annual Rents by Suburb and Town** (Homes Victoria, via DataVic): "Homes Victoria, Rental Report - Quarterly: Moving Annual Rents by Suburb and Town, CC BY 4.0." Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Not loaded yet.
- **Australian Statistical Geography Standard boundaries**: "Source: Australian Bureau of Statistics". Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The software is MIT licensed (see `LICENSE`); the data keeps its own licence. Reports are general information, not advice.

## Credits

Icon designed with Claude.

## Eval results

`uv run python evals/run_evals.py --provider gemini --model ID` runs the evals on made-up data; `--live` records new replies (free Gemini only). A run stopped by a quota is reported as incomplete, never as a pass. The row below replays recorded replies, so it measures no latency or tokens.

<!-- run-agent-evals updates this table -->
| Date | Provider | Model | Tier | Pass rate | E23-E30 | Avg LLM calls | Latency | Tokens | Cost | Run |
|------|----------|-------|------|-----|-----------|---------|---------------|---------|--------|------|
| 2026-12-23 | gemini | gemini-3.5-flash-lite | free | 34/34 passed, 15 skipped: Victoria pending | E23-E30 8/8 | 1.5 | 0.0s | not reported | $0 (free tier) | complete |
| 2026-12-22 | gemini | gemini-3.5-flash-lite | free | 31/31 passed, 15 skipped: Victoria pending | E23-E30 8/8 | 1.4 | 0.0s | not reported | $0 (free tier) | complete |
| 2026-12-22 | gemini | gemini-3.5-flash-lite | free | 25/25 passed, 15 skipped: Victoria pending | E23-E30 8/8 | 1.8 | 0.0s | not reported | $0 (free tier) | complete |

## Roadmap

- **Victoria:** the adapter for moving annual medians. Medians give no percentile, so Victorian reports will use a range from adjacent suburbs, labelled as indicative.
- **Tracing** with Langfuse.
- **Paid models:** complete cost accounting before any paid tier is allowed (today they are refused).
- **Ambiguous areas:** show the candidate suburbs with postcodes to pick from.

## Documents

[Specification](docs/SPEC.md) · [Architecture](docs/ARCHITECTURE.md) · [Decision records](docs/adr/) · [Design system](docs/design/DESIGN.md) · [Build log](BUILD_LOG.md)

Formerly named CompSight, a sales-comparables tool; renamed FairRent when the product became a rental fair-rent checker.

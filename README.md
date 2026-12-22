# FairRent

An AI agent that checks whether an asking weekly rent is fair, and drafts a report a human approves.

Enter a suburb or postcode, bedrooms, dwelling type and asking weekly rent. A LangGraph agent gathers recent rental data through a custom MCP server, compares the asking rent with similar rentals nearby, and drafts a report: where the rent sits, a fair range where the data supports one, nearby cheaper areas and negotiation points. A human approves before it is final.

Formerly named CompSight (a sales-comparables tool); renamed FairRent when the product became a rental fair-rent checker.

**Stack:** Python, uv, LangGraph, FastAPI, Postgres, FastMCP, Langfuse, Next.js (`web/`, Ask, run and review screens built). LLM layer: LangChain chat models behind one config value (`MODEL_PROVIDER` + `MODEL_NAME`): Gemini (default), Anthropic or Ollama. The LLM only parses the request and writes the report; every median, range and percentile is computed in SQL and Python.

**Status:** early. Working: data fetch and load for NSW, a read-only MCP data server, the agent graph with human approval at the terminal (`fairrent ask`), a local HTTP API (`fairrent serve`), `fairrent doctor`, `fairrent migrate`, a Postgres checkpoint store and `fairrent purge`. Suburb boundaries (ABS) are built and loaded. Not built yet: Victoria data, tracing. A real run is shown in `docs/examples/first-run.md`. See `docs/SPEC.md`, `docs/ARCHITECTURE.md` and `docs/PROJECT_MEMORY.md`.

## Data (v1; both licences verified by the project owner, 2026-12-21)

| State | Source | Basis | Start region |
|---|---|---|---|
| NSW | Fair Trading rental bond lodgements | record, by postcode | Newcastle, Lake Macquarie |
| VIC | DataVic "Rental Report - Quarterly: Moving Annual Rents by Suburb and Town" (Homes Victoria) | moving annual median | Greater Geelong |

Medians cannot give a percentile or spread, so reports for median data show the asking rent as a percentage of the suburb median plus an indicative range taken from the data (the min-max of same-type moving annual medians across the suburb and its adjacent suburbs, labelled "Indicative, based on moving annual suburb medians, not individual leases"; no range and no verdict when fewer than 2 adjacent suburbs have data), say whether the asking rent is below, within or above that range, and say why there is no percentile. Nearby cheaper areas are those whose median is below the suburb's, cheapest first. Both sources are CC BY 4.0 (ADR-0006); NSW attribution: "© State of New South Wales. For current information go to www.nsw.gov.au." Geography data (suburb and postcode boundaries): "Source: Australian Bureau of Statistics" (CC BY 4.0, DECISION K2). Raw data files are never committed. Reports are general information, not advice.

### Fetching the data

`uv run fairrent fetch [--source nsw_bonds|vic_moving_annual] [--load]` downloads the latest file for each automatic source (manual sources are skipped; see below) into `data/quarantine/`, checks it, and only then moves it to `data/raw/` (details in SPEC 9.1 and ADR-0008). No file is loaded unless you pass `--load` and an adapter exists. Exit codes: 0 ok or unchanged, 3 held in quarantine, 4 blocked (host, size, 4xx/5xx), 5 network, 6 licence changed, 7 already running, 8 no adapter, 9 loader failed.

Monthly cron example (1st of the month, 06:00), run from the repo directory:

```
0 6 1 * * cd /path/to/fairrent && uv run fairrent fetch >> data/fetch.log 2>&1
```
Checkpoints and reports are deleted 30 days after a run starts, approved ones included. `uv run fairrent purge` lists what is due; `--apply` deletes it. Daily cron example:

```
30 6 * * * cd /path/to/fairrent && uv run fairrent purge --apply >> data/purge.log 2>&1
```
When `fairrent ask` stops on a model or internal error it shows a short code; the detail (with keys removed, but possibly quoting the request) is in `.fairrent/fairrent.log`, readable only by you and capped at about 2 MB.

Victoria is a manual source (`mode = "manual"` in `config/sources.toml`): the download host answered HTTP 403, and the fetcher stops rather than work around it (ADR-0008 Amendment C). Save the file yourself (for example under `data/inbox/vic_moving_annual/`) and run `uv run fairrent import --source vic_moving_annual --file PATH`. It runs the same checks, quarantine and manifest as fetch and records `acquired: manual`. `fetch` skips manual sources with exit 0, so cron stays quiet.

Check the exit code and `data/drift/` afterwards. A web page returned instead of a file is refused and never scraped (see ADR-0008).

## Data attribution

All three data sources are licensed CC BY 4.0 and need the credit below. Reports carry the matching line in their "Data sources" section. Raw data files are not part of this repository.

- **NSW rental bond lodgements** (NSW Fair Trading): "© State of New South Wales. For current information go to www.nsw.gov.au." Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Victoria, Rental Report - Quarterly: Moving Annual Rents by Suburb and Town** (Homes Victoria, via DataVic): "Homes Victoria, Rental Report - Quarterly: Moving Annual Rents by Suburb and Town, CC BY 4.0." Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Not loaded yet.
- **Australian Statistical Geography Standard boundaries**: "Source: Australian Bureau of Statistics". Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

The software is MIT licensed (see `LICENSE`); the data keeps its own licence.

## HTTP API
`uv run fairrent migrate --admin-user <superuser>` once, then `uv run fairrent serve` (127.0.0.1:8000; `--port` to change, `--live` for real model calls). It needs `FAIRRENT_API_TOKEN` (32 or more characters; `openssl rand -hex 32`) and `FAIRRENT_APPROVER` in the env file or the environment. Endpoints and errors: SPEC 14. Send either a `message` or the form's `request` (`area_text`, `bedrooms`, `dwelling_type`, `asking_weekly_rent_aud`), which needs no parse call. In replay mode a request with no recording ends `error` / `NO_RECORDING`.

```
curl -s http://127.0.0.1:8000/runs -H "Authorization: Bearer $FAIRRENT_API_TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" -H 'Content-Type: application/json' \
  -d '{"message": "2-bed unit in postcode 2300, asking $520/week", "synthetic": true}'
```

## Web frontend (in progress)
Ask a question, watch the check run, then approve, change or reject the draft. `pnpm --dir web install && pnpm --dir web build` once, then `uv run fairrent web` (http://127.0.0.1:3000) beside `uv run fairrent serve`. `fairrent web` needs `FAIRRENT_API_TOKEN`; the browser never receives it. Anyone on this machine who can reach the page can approve reports (ADR-0019). Checks: `pnpm --dir web check`, and `pnpm --dir web e2e` for the browser tests (replay mode, no key; needs PostgreSQL's `initdb`, `pg_ctl` and `psql`, and `pnpm --dir web exec playwright install chromium` once). Needs Node 22 or newer and pnpm 10.

The screenshots show **demo data**: made-up rents and scripted model text from the browser tests (`pnpm --dir web screenshots`).

| Screen (demo data) | 390px | 834px | 1280px |
|---|---|---|---|
| Ask | ![Ask form, demo data, 390px](docs/screenshots/ask-390.png) | ![Ask form, demo data, 834px](docs/screenshots/ask-834.png) | ![Ask form, demo data, 1280px](docs/screenshots/ask-1280.png) |
| Run | ![Check running, demo data, 390px](docs/screenshots/run-390.png) | ![Check running, demo data, 834px](docs/screenshots/run-834.png) | ![Check running, demo data, 1280px](docs/screenshots/run-1280.png) |
| Review | ![Draft under review, demo data, 390px](docs/screenshots/review-390.png) | ![Draft under review, demo data, 834px](docs/screenshots/review-834.png) | ![Draft under review, demo data, 1280px](docs/screenshots/review-1280.png) |

## Run it without an API key (replay)

The model calls made by `fairrent ask --live` are recorded in `evals/recordings/` (hashed keys, synthetic requests only; `tests/test_recordings_clean.py` checks every row against a strict schema and rejects key-, token-, URL-, email- and path-shaped strings and free text). **Do not use `--live` with real personal input: the recording is written into this directory and could be committed.** Replay is the default, makes no network call and needs no real key.

1. `uv sync` then `uv run pytest -q`: the whole test suite replays scripted models and needs no key. Tests that need Postgres use a throwaway local cluster and skip if `initdb` is missing.
2. `fairrent ask` in replay: set `MODEL_PROVIDER=gemini`, `MODEL_NAME=gemini-3.5-flash-lite` (the model the recordings were made with; a different name finds no recording) and any placeholder of 24 or more characters for `GEMINI_API_KEY` (it is never sent in replay). Then `uv run fairrent ask "write me a poem" --synthetic` replays the committed recording and is rejected. The recorded rent report depends on the exact rows in the database (the prompt carries the facts), so the full `2-bed unit in postcode 2300` replay only matches a database loaded with the same NSW monthly file; against other data you get a clear "no recording" message, never a model call.
3. `uv run python evals/run_evals.py --provider gemini --model gemini-3.5-flash-lite` replays the evals through the real graph against synthetic fixtures (no database, network or key). Tasks with no recording report `no_recording`; the 15 Victoria tasks report `skipped_not_built`.

## LLM provider and data note (read before using real input)

The default provider is the Gemini API free tier. Google's official pricing page lists "Used to improve our products: Yes" for the free tier and "No" for the paid tier ([source](https://ai.google.dev/gemini-api/docs/pricing), checked by the project owner on 2026-12-20), and humans may review free-tier data. So:

- During development use **only test or synthetic inputs**.
- Real users require a paid key or a local model (Ollama). The app refuses to start with `MODEL_TIER=free` and `ALLOW_REAL_USER_DATA=true`.
- `MODEL_NAME` has no default: set it explicitly. API keys live only in `.env`, never in logs, traces, checkpoints or errors. Request text is replaced by a placeholder after parsing.
- Free-tier quotas are small and per project. A 429 is retried with backoff; a daily-quota error stops with a clear message.

Details: `docs/adr/0007-provider-agnostic-llm-layer.md`.

## Eval results

Compare providers with `uv run python evals/run_evals.py --provider {gemini,anthropic,ollama} --model ID`. Synthetic data only. A run stopped by a quota is reported as incomplete, never as a pass.

<!-- run-agent-evals updates this table -->
| Date | Provider | Model | Tier | Run | Pass rate | E23-E30 | Avg LLM calls | Latency | Tokens | Cost |
|------|----------|-------|------|-----|-----------|---------|---------------|---------|--------|------|

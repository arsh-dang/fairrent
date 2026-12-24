# Architecture

Spec: [SPEC.md](SPEC.md). Decisions: [adr/](adr/). Status: infrastructure built (redaction, call budget, LLM client, config, migrations, source fetcher and `fairrent` CLI); MCP data server with NSW record-basis tools and the agent graph with CLI approval built; Postgres checkpoint store and `fairrent purge` built (not yet used by `fairrent ask`); local HTTP API built (`fairrent serve`); Victoria adapter not yet built. Product: FairRent, "is this rent fair?" (formerly CompSight).

## Overview

A renter gives an area, bedrooms, dwelling type and asking weekly rent. A LangGraph agent turns the request into a validated query, calls a read-only MCP server for rental data, checks the results, drafts a one-page report, and pauses for a human to approve, revise or reject it. The MCP server exposes three common tools. Behind them, one adapter per state hides how that state's data is shaped: NSW publishes record-level bond lodgements by postcode, Victoria publishes suburb medians. Every result carries a `basis` (`record` or `median`) so the report never treats a median as a distribution. The agent never touches the database directly.

Four processes: the **web server** (Next.js on 127.0.0.1, holds the API token and adds it to the requests it forwards, ADR-0019; `web/`, Ask, run and review screens built), the **API** (FastAPI, hosts the graph), the **MCP server** (FastMCP, stdio child of the API, SELECT-only DB role) and **Postgres** (rent data plus graph checkpoints). Langfuse will receive traces (planned, not built). Loaders run separately with a write role.

## Codemap (built so far: redact, config, cli, fetch/, loaders/nsw_bond, dbconfig, db, adapters/nsw_bond, mcp/server, migrate, budget, replay, llm client, evals; the rest is planned)

```
src/fairrent/
  config.py            settings from env; startup guards: provider/tier pairs, strict booleans, loopback Ollama, https Langfuse, debug flags; per-run guards (keys, pricing)
  models.py            pydantic: Request, AreaInfo, Envelope, RentStats, RentComparison, errors
  dbconfig.py          one place for host/port/name/TLS rules and role+password variable per process (loader, tools, doctor and migrate use it; also holds `admin_args` and the shared connection-failure classifier)
  db.py                runtime connector for the SELECT-only `fairrent_tools` role (built; a pool is not built); parameterised queries only
  areanames.py         suburb name keys and the printable form, shared by the geography loader, the adapter and rules
  adapters/
    base.py            RentAdapter protocol, shared compare logic
    registry.py        resolve area text -> adapter; ambiguity handling
    errors.py          AdapterError (SPEC 5 codes, fixed text)
    nsw_bond.py        record basis, by postcode (built: stats/compare/nearby for a postcode; coverage is data-derived)
    vic_rental_report.py   median basis, by suburb
    data/              (removed) the adjacency and suburb->postcode data now live in `rent.suburb_postcode` and `rent.postcode_adjacency`, built from ABS boundaries (ADR-0014)
  loaders/             one per source, own DB role (`fairrent_loader`); nsw_bond.py (built; reads FAIRRENT_DB_HOST/PORT/NAME and FAIRRENT_LOADER_PASSWORD; connection rules come from dbconfig.py), vic_rental_report.py (planned)
  (repo root) migrations/   *.sql: roles, rent tables, checkpoint schema; applied by migrate.py (admin only)
  checkpoints.py       Postgres checkpoint store as `fairrent_api`: strict loading, per-run lock, 30-day purge (ADR-0016); the graph sees it only as a `RunStore`. Also holds the API's run records, hourly limit and spend reservations (same role, same schema, one admission lock)
  migrate.py           admin migration runner and `fairrent migrate` (local superuser, ADR-0013); db.py (runtime pool) is not built
  public.py, public_api.py  public mode (SPEC 15, ADR-0025): startup checks; the no-model API with run ownership and 24-hour expiry
  public_store.py      public mode's stores: `fairrent_api` (cannot create or delete) and `fairrent_purge`; the startup role check
  supervise.py         the container's entry point (`Dockerfile`): API and web server; either ending stops both
  hosted.py            `fairrent hosted-setup`: the hosted schema from migrations/hosted/, admin not a superuser (ADR-0026)
  redact.py            single scrubber for keys: exceptions, logs, checkpoints, API errors, traces
  doctor.py            `fairrent doctor`: settings and database report, never a value (built; only cli.py calls it)
  ask.py               `fairrent ask`: runs the graph, takes approve/revise/reject at the terminal, free tier needs --synthetic, prints a run summary (calls, tokens, time) on every exit (built)
  apitoken.py          the API token rule, shared by the server and the launcher
  web.py               `fairrent web`: starts the frontend on loopback with only the token and ports (ADR-0019) (built)
  (repo root) web/     Next.js frontend: `src/proxy.ts` (host check, CSP), `src/lib/server/forward.ts` (the only token holder), four routes under `src/app/api/`, screens in `src/components/`, client logic and the renter-facing words in `src/lib/`, theme generated from DESIGN.md
  coverage.py          `fairrent coverage`: writes the landing page's data figures to web/src/lib/coverage.json (SELECT-only role; only cli.py calls it)
  cli.py               `fairrent` console script (fetch, import, ask, serve, web, doctor, migrate, purge); never imported by mcp/ or agent/ (it prints to stdout)
  fetch/               allowlisted HTTPS fetcher (ADR-0008): errors, sources, periods, http, discover, checks, store, run
  mcp/
    server.py          FastMCP app (built): tool registration, structured errors, stdio entrypoint `python -m fairrent.mcp.server`; reads only the FAIRRENT_DB_* and FAIRRENT_TOOLS_PASSWORD settings
    validate.py        pydantic input models; failures become INVALID_INPUT without echoing values
    tools/             reserved (the three tools are registered in server.py until they grow)
  agent/
    state.py           Request (validated) and the JSON-able graph state (built)
    rules.py           deterministic rules: retry ladder, check_results, nearby_summary, facts, draft check, sanitise, the client `view` and the data credits (built; no LLM, no I/O). Its postcode-to-state table only names the state in the not-covered message: coverage is decided by the adapter alone
    graph.py           the six nodes, routing, interrupt for approval, start_run/resume_run (built; one file until it needs splitting into nodes/)
    tools.py           Tools protocol + McpTools: the only way the graph reaches rent data (built)
    prompts.py         the two prompt templates (built)
    llm.py             LLMClient (only place LLM calls and langchain_* imports happen, plus tracing.py); normalises string or list-of-parts replies, counts reported tokens
    budget.py          CallBudget: RPM + daily cap per model, file-locked, Pacific reset
    replay.py          record/replay of LLM responses (hash keys, scrubbed, clean text only, no prompt text; forwards usage)
    pricing.py         per-model price table with check date; free tier = $0, tokens still logged
    (nodes/ is planned: split graph.py by node when it grows)
  api.py               local HTTP API: bearer auth, background runs, SSE with status, step and code-built progress facts, /runs endpoints (SPEC 14, ADR-0017) (built); shares tool, replay-client and log wiring with `ask.py`, which owns it
  tracing.py           Langfuse hooks (planned, not built)
(repo root) .github/workflows/ci.yml  every check with no key or secret: python (PostGIS service, replay evals, pip-audit), web (check, pnpm audit), browser (Playwright)
config/sources.toml    per-source verified licence entries (loader gate)
scripts/list_models.py lists Gemini model IDs (no guessing)
scripts/results.py counts the eval score, MCP tools and tests into web/src/lib/results.json for the About page, and the eval table and live line in README.md; CI runs it with `--check`
evals/                 tasks.json (49 tasks), run_evals.py (replay default, --live), recordings/
data/                  local state, gitignored: raw/ (accepted files), quarantine/, drift/ (reports), manifest.json, .fetch.lock
tests/                 synthetic fixtures only; conftest.py + pgsupport.py = throwaway local Postgres (unix socket) shared by the DB tests and the browser tests; e2e_stack.py starts the stack for web/e2e/ (Playwright; its request, notes and ports must match web/e2e/flows.spec.ts); adapter contract suite
docs/                  SPEC, ARCHITECTURE, ADRs, PROJECT_MEMORY
```
The repository, its directory and the Python package are all named `fairrent` (formerly CompSight).

## Invariants

1. No report becomes final without an `approve` decision recorded in state.
2. Tools are read-only: SELECT-only DB role, parameterised SQL, no write tools.
3. The agent reaches rent data only through MCP tools. The only graph-side DB use is the checkpointer, in a schema the tools role cannot read.
4. Every tool result states `basis`, `period`, `source`, `licence`, `matched`.
5. Percentile and fair range come only from record basis with `n >= 20`. Quartiles, min and max need record basis with `n >= 8`. For median basis those are null with a reason; its only range and verdict are the labelled `indicative_range` and `band` built from adjacent-suburb medians (ADR-0009). Never estimated.
6. No comparison or ranking across bases or states.
7. Every figure in a report comes from that run's tool results or a deterministic field derived from them (`nearby_summary`). Final reports contain no URLs, images or HTML.
8. User text and data text are never followed as instructions. Negotiation points are general information, not legal advice.
9. The model is asked for a draft only when there are negotiation points to write (ADR-0023). A redraft that fails for a listed reason leaves the reviewed draft, version and expiry as they were (ADR-0022). `retry_count <= 3`, `revise_count <= 2`; cost, call and time limits always hold. Revise never re-gathers data; retry never involves the human.
10. No personal data is stored. Every row carries source and licence; no source loads before the user confirms its licence.
11. Loaders, tools and the API use different DB roles; the MCP process gets a minimal environment. `envfile.py` (imported only by `cli.py`, ADR-0011) is the only reader of the env file; it returns a merged mapping and never modifies `os.environ`. Secrets live only in `.env`; never logged or put in tool errors or traces.
12. Tests use synthetic fixtures; no network, no real data files.
13. All adapters pass the same contract test suite.
14. A loader runs only for a source with a verified entry in `config/sources.toml`.
15. The LLM never computes a number; it only parses requests and words reports. All maths is SQL and Python.
16. LLM calls go only through `LLMClient`; `langchain_*` imports exist only in `agent/llm.py` and `tracing.py`. API keys (Gemini, Anthropic, Langfuse) never appear in logs, errors, checkpoints or traces; `redact.py` is the single scrubber.
17. Free-tier models run only on synthetic or test input. Startup and run start refuse `MODEL_TIER=free` with `ALLOW_REAL_USER_DATA=true`; the guard is a configuration tripwire, not proof of tier.

## Graph

```mermaid
flowchart TD
    START([start]) --> U[understand_request]
    U -- "not a rent check / bad input" --> R1([END rejected_request])
    U -- "missing fields" --> N1([END needs_clarification])
    U -- valid --> G[gather_data]
    G -- "ambiguous area" --> N1([END needs_clarification])
    G -- "out of coverage" --> R1
    G --> C[check_results]
    C -- "ok: record n>=20 or median available" --> D[draft_report]
    C -- "record n<20, retry<3: next ladder step" --> G
    C -- "retryable error, retry<3: same step" --> G
    C -- "retries used, record 8<=n<20" --> D
    C -- "retries used, n<8" --> E1([END insufficient_data])
    C -- "median unavailable" --> E1
    C -- "retryable error, retries used" --> E3([END error])
    D -- "draft check failed, once" --> D
    D -- "first draft: check failed twice" --> E3
    D -- "redraft failed: old draft kept (ADR-0022)" --> H
    D --> H{{human_approval<br/>interrupt}}
    H -- approve --> F[final_report]
    H -- "revise, revise<2" --> D
    H -- "revise at limit: REVISE_LIMIT" --> H
    H -- reject --> E2([END rejected_by_human])
    H -- "TTL passed" --> E4([END expired])
    F --> DONE([END approved])
```

## System

```mermaid
flowchart LR
    User((Renter / approver)) -->|HTTP, loopback| WEB[Next.js proxy<br/>holds the API token]
    WEB -->|HTTP + bearer, loopback| API[FastAPI<br/>LangGraph runtime]
    API -->|stdio MCP client| MCP[FastMCP server<br/>rent_stats, compare_rent, nearby_areas]
    MCP --> REG[adapter registry]
    REG --> NSW[nsw_bond adapter<br/>basis: record]
    REG --> VIC[vic_rental_report adapter<br/>basis: median, suburb]
    NSW -->|SELECT-only role| PG[(Postgres<br/>rent data)]
    VIC -->|SELECT-only role| PG
    API -->|checkpoints| PG2[(Postgres<br/>checkpoints)]
    API -->|LLMClient via LangChain chat models| LLM[LLM provider<br/>gemini default / anthropic / ollama]
    API -.->|traces, planned| LF[Langfuse]
    SRC1[NSW Fair Trading<br/>bond lodgements] -.->|fairrent fetch, quarantine then data/raw| L1[nsw_bond loader]
    SRC2[Homes Victoria<br/>Rental Report] -.->|fairrent import (manual: dffh host returned 403)| L2[vic loader]
    L1 -->|write role| PG
    L2 -->|write role| PG
```

## Data flow notes
- Source files are fetched by `fairrent fetch` into quarantine, checked, then promoted to `data/raw/` (kept out of git), and loaded idempotently by per-source loaders only with `--load` and only for sources whose licence the user confirmed (`verified_by_user`).
- Adding a state means a new adapter, loader, fixtures and contract tests (skill `add-state-source`) plus an ADR for the licence and basis.
- The checkpointer stores state in Postgres so approval can arrive after a restart.
- MCP is stdio; the server logs to stderr only.

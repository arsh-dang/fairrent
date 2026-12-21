# Project Memory

Newest entries first within each section. Keep under 150 lines. Updated by the save-memory skill.

## Current status
- 2026-12-21: FairRent ("is this rent fair?", formerly CompSight). Docs for v1 complete (SPEC, ARCHITECTURE, ADRs 0001-0007). 244 offline tests. Built: `redact.py`, `config.py` (startup guards), `agent/llm.py` (429 backoff; LangChain backend UNVERIFIED), `agent/budget.py`, `agent/replay.py`, `evals/` (31 tasks, replay default), `scripts/list_models.py`, `migrate.py` + `migrations/001-002` (roles loader/tools/api, `rent` + `checkpoints` schemas, two rent tables; tests run a throwaway local Postgres on a unix socket, skipped if initdb is missing, `REQUIRE_PG=1` makes that a failure). Not built: graph, MCP tools, adapters, loaders, API, runtime `db.py`, tracing.
- 2026-12-21: Model plan (user, AI Studio, ADR-0007): default Gemini 3.5 Flash Lite, fallback 3.1 Flash Lite (15 RPM, 250K TPM, 500 RPD); optional 3.8 Flash (5 RPM, 20 RPD). Limits change and are per project. Exact IDs (from `models.list`, 2026-12-21): default `gemini-3.5-flash-lite`, fallback `gemini-3.1-flash-lite`. `MODEL_NAME` stays a required setting with no built-in default; the user sets it in `.env`.
- 2026-12-21: Licences verified by the user (see Decisions). User says both files are in data/raw/, but that folder did not exist in the repo when checked (no data/ dir at all): not inspected yet; no adapters until the user has seen the inspection report. No data loaded.
- 2026-12-21: Harness hardened: `.env`/`.envrc` Bash guard fails closed (tests in tests/test_hooks_and_settings.py), force-push and destructive psql denied, ruff hook no longer swallows failures, Stop hook fails on pytest exit 5.

## Decisions made
FINAL, decided by the user 2026-12-21 (they were decided twice before and got lost). Do not re-ask; do not move back to Open questions.
- 2026-12-21 LICENCES (user verified on official pages): NSW bond data = CC BY 4.0 via the nsw.gov.au site copyright notice; attribution text: "© State of New South Wales. For current information go to www.nsw.gov.au." Victoria = DataVic dataset "Rental Report - Quarterly: Moving Annual Rents by Suburb and Town" (Homes Victoria, CC BY 4.0, quarterly). Do NOT source from dffh.vic.gov.au (restrictive site copyright). Latest file Jun 2026, updated 10/11/2026, so expect ~4-5 month lag. Values are moving annual medians; say so in report labels. ADR-0006 source table: "yes".
- 2026-12-21 APPROVAL API AUTH: bearer token from .env, constant-time compare, approver name from config, no auto-approve flag, bind 127.0.0.1, no CORS except our frontend origin, refuse to start without a token. Run decision-advisor and write the ADR when building the API.
- 2026-12-21 LANGFUSE: cloud free tier. Only parsed fields in traces and checkpoints; raw_input redacted after parsing. Checkpoint retention 30 days, then purged.
- 2026-12-21 SPEND: global daily cap (default $2, configurable); 10 runs/hour on POST /runs; per-run caps on dollars, tokens and calls.
- 2026-12-21 MEDIAN-ONLY DATA: show a labelled indicative range ("based on suburb moving annual median, not individual leases"), never a percentile. Add an eval for the label.
- 2026-12-21 MODEL: MODEL_NAME = gemini-3.5-flash-lite (user sets it in .env). Skip the 3.8 Flash writer for now.
- 2026-12-21 HARDENING: deny git push --force and destructive psql; .env hook fails closed and covers .envrc; remove "; true" from ruff hook; pytest exit 5 counts as failure once tests exist.
- 2026-12-21 DATA FILES: user downloads one file per source into data/raw/ (gitignored); then inspect and report columns, bedroom and dwelling-type categories, Victoria granularity.
- 2026-12-20: [ADR-0007](adr/0007-provider-agnostic-llm-layer.md): LLMClient over LangChain chat models; Gemini free tier default (anthropic, ollama supported); `MODEL_NAME` required, no default; free tier synthetic-only via config tripwire. Free-tier data note verified by user from Google's pricing page. Advisor A (medium); user chose it; not overridden. ADR-0004 stays Accepted (refined).
- 2026-12-20: [ADR-0006](adr/0006-rental-data-sources-per-state-adapters.md): per-state adapters behind rent_stats, compare_rent, nearby_areas; every result has `basis` (record|median); NSW bond records first, Victoria medians second. Advisor A (medium); user chose it; not overridden. Supersedes ADR-0003 (sales dropped).
- 2026-12-20: Name FairRent (package `fairrent`; repo dir still `compsight`).
- 2026-12-20: Percentile and fair range only for record basis n >= 20; quartiles only n >= 8; none for medians.
- 2026-12-20: [ADR-0005](adr/0005-human-approval-placement.md): approval is a LangGraph interrupt after drafting, via API. Auth decided 2026-12-21 (see Decisions); ADR owed when the API is built.
- 2026-12-20: [ADR-0004](adr/0004-langgraph-vs-framework-free-loop.md): LangGraph; agent-from-scratch rules kept in nodes.
- 2026-12-20: [ADR-0002](adr/0002-memory-and-decision-workflow.md), [ADR-0001](adr/0001-record-architecture-decisions.md): workflow and ADR format.

## Open questions
- Exact dataset page URLs for ADR-0006 (user to paste); fields, bedroom/dwelling-type categories, Victorian granularity, NSW cadence: inspect the files in data/raw/ once downloaded.
- Build tasks from the 2026-12-21 decisions: decision-advisor + ADR when building the API (auth); SPEC/ADR for Langfuse retention and spend caps; indicative-range eval for median-only data.
- PENDING USER CHOICE (decision-advisor brief shown 2026-12-21, options A-D, recommends B): indicative range for median data = min-max of moving annual medians across the suburb and adjacent suburbs (same type and bedroom key, not suppressed, same period; <2 neighbours = no range; fixed label), plus asking-vs-median %. User also rejected a fixed ±5%; SPEC 5.3/AC-33/E31 still say ±5% until ADR-0008 is written. `band` verdict and nearby 5% rule also use fixed percentages: needs the user's call.
- Thresholds 20 and 8 are provisional.
- Bond lodgements vs asking rents gap; sources for suburb-to-postcode map and adjacency tables.
- DB follow-ups: `checkpoints.runs` table and a test running langgraph `setup()` as `fairrent_api` (autocommit) when the API is built; deferred schema columns/checks until files are seen (source_period format, quarter-end period_end, area_kind vocabulary, integer rents, window length); loader must reject-and-count bad rows before INSERT; set `REQUIRE_PG=1` in CI.
- Unverified: Langfuse `mask` signature; Anthropic/Ollama 429 formats and usage reporting.

## Next steps
1. User: set `MODEL_NAME=gemini-3.5-flash-lite` in the env file; put the two source files in data/raw/ (gitignored) and tell me; choose the indicative-range option (A-D).
2. Then: inspect the files read-only and report; ADR-0008 + SPEC/eval updates for the range; fixtures + adapter contract tests; NSW adapter and loader; first MCP tool.
3. Later: runtime `db.py` pool, MCP server, graph nodes, API (decision-advisor + ADR for auth first), tracing, purge job, spend caps.
4. Pricing-table guard (needs the user's prices); pass the run deadline into `client_from_config`; structured output and usage in LLMClient; wire redaction into real sinks; dependency audit in CI; langgraph-checkpoint-postgres and langfuse deps.

## Gotchas learned
- 2026-12-20: Edits to `.claude/settings.json` were blocked by the permission check even when the user asked; do not retry via another tool, tell the user.
- 2026-12-20: Deny rules Read(./.env), Read(./.env.*) cover only the Read tool, not Bash; they also block .env.example. Redaction is the real safety net.
- 2026-12-21: Replay is the default for evals: zero calls, hash-keyed recordings (no prompt text, scrubbed). Stale recordings after prompt/model changes show as "no recording", never a silent pass. Recordings are unauthenticated; review diffs like code.
- 2026-12-21: LangChain/SDK retries must stay off (max_retries=0) or one counted call becomes several real ones; test mocks must not hit the network (tests once made a real HTTPS attempt when a monkeypatch missed the opener).
- 2026-12-20: `extra=` log attributes are scrubbed via wrapped `Logger.makeRecord` and handler filters; still never pass secrets in `extra`.
- 2026-12-20: Mutation-check security tests (disable the scrubber, see failures); regexes were untested until a regex-only test set was added.
- 2026-12-20: Official government pages return 403 to automated fetch; do not work around it, ask the user.
- 2026-12-20: record-decision is user-invoked only; steps were followed manually only when the user asked to apply and log.
- 2026-12-20: Review fixes that mattered: tool params for the retry ladder; medians need `bedrooms_key`; windows end at data_as_of; band from IQR for record data.
- 2026-12-21: Stop hook now FAILS on pytest exit 5 (CLAUDE.md gotcha line still says it passes; user to update). `.gitignore` has `*.csv`, fixtures need `!tests/fixtures/**/*.csv`.
- 2026-12-21: The env-file Bash guard blocks any command whose TEXT contains the dot-env string, even in a heredoc or commit message; write it as "the env file" or use the Edit tool.
- 2026-12-21: `fairrent_api` keeps `search_path = checkpoints, pg_catalog` on purpose (langgraph creates tables unqualified); pg_catalog-first would make CREATE TABLE land in pg_catalog. A non-owner GRANT may only warn, so test the effect, not an error. Raise errors outside `except` blocks (`from None` still leaves `__context__`).
- 2026-12-20: `/model` with pasted text as args fails; pass only the model name.

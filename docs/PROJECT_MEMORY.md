# Project Memory

Newest entries first within each section. Keep under 150 lines. Updated by the save-memory skill.

## Current status
- 2026-12-21: FairRent ("is this rent fair?", formerly CompSight). Docs complete for v1 (SPEC, ARCHITECTURE, ADRs 0001-0007). Code so far (72 offline tests): `redact.py` (AC-26), `agent/budget.py` (12 RPM + 480/day per model, Pacific reset, file-locked), `agent/llm.py` (call gate; LangChain backend UNVERIFIED), `agent/replay.py`, `evals/run_evals.py` + `evals/tasks.json` (replay default, `--live` explicit), `scripts/list_models.py`. No config, API, loaders, tools or graph yet.
- 2026-12-21: Model plan (user, AI Studio, ADR-0007): default Gemini 3.5 Flash Lite, fallback 3.1 Flash Lite (15 RPM, 250K TPM, 500 RPD); optional 3.8 Flash (5 RPM, 20 RPD). Limits change and are per project. Exact IDs (from `models.list`, 2026-12-21): default `gemini-3.5-flash-lite`, fallback `gemini-3.1-flash-lite`. `MODEL_NAME` stays a required setting with no built-in default; the user sets it in `.env`.
- 2026-12-20: All data-source facts (licences, fields, granularity, bedroom splits) are user-stated and unverified. No data loaded.
- 2026-12-20: Harness (hooks, skills, agents) in place. `.claude/settings.json` Bash deny patterns for .env were requested but the edit was blocked; not applied.

## Decisions made
- 2026-12-20: [ADR-0007](adr/0007-provider-agnostic-llm-layer.md): LLMClient over LangChain chat models; Gemini free tier default (anthropic, ollama supported); `MODEL_NAME` required, no default; free tier synthetic-only via config tripwire. Free-tier data note verified by user from Google's pricing page. Advisor A (medium); user chose it; not overridden. ADR-0004 stays Accepted (refined).
- 2026-12-20: [ADR-0006](adr/0006-rental-data-sources-per-state-adapters.md): per-state adapters behind rent_stats, compare_rent, nearby_areas; every result has `basis` (record|median); NSW bond records first, Victoria medians second. Advisor A (medium); user chose it; not overridden. Supersedes ADR-0003 (sales dropped).
- 2026-12-20: Name FairRent (package `fairrent`; repo dir still `compsight`).
- 2026-12-20: Percentile and fair range only for record basis n >= 20; quartiles only n >= 8; none for medians.
- 2026-12-20: [ADR-0005](adr/0005-human-approval-placement.md): approval is a LangGraph interrupt after drafting, via API. No auth in v1.
- 2026-12-20: [ADR-0004](adr/0004-langgraph-vs-framework-free-loop.md): LangGraph; agent-from-scratch rules kept in nodes.
- 2026-12-20: [ADR-0002](adr/0002-memory-and-decision-workflow.md), [ADR-0001](adr/0001-record-architecture-decisions.md): workflow and ADR format.

## Open questions
- Gemini 3.8 Flash API ID not yet listed (run `list_models.py --contains 3.8` if the optional writer is needed). Never guess IDs.
- User to verify on official pages: licences, fields, bedroom/dwelling-type categories, Victorian granularity, cadence for NSW bonds and Homes Victoria.
- Needs a user decision (SPEC open questions 6-8): approval endpoint auth, Langfuse cloud vs self-hosted and checkpoint retention, global spend cap and rate limits. Run decision-advisor, then ADR, before building the API.
- Settings hardening not applied: Bash deny patterns for .env, `git push --force`, destructive psql; Stop hook treats pytest rc 5 as pass; ruff hook ends `; true`.
- Fair range for median-only data: omit or labelled indicative band? Thresholds 20 and 8 are provisional.
- Bond lodgements vs asking rents gap; sources for suburb-to-postcode map and adjacency tables.
- Unverified: Langfuse `mask` signature; Anthropic/Ollama 429 formats and usage reporting.

## Next steps
1. User: add the Bash deny patterns (or approve a retry), set `MODEL_NAME` in `.env`, verify licences.
2. LLMClient retry/backoff on 429 (each attempt through the budget), then `config.py` startup guards (tier/provider pairs, MODEL_NAME required, `forbidden_debug_settings`, LangChain debug check) and wire `redact.py`.
3. Postgres schema, DB roles (loader write, tools SELECT-only), checkpoint schema.
4. Synthetic fixtures + adapter contract tests; NSW adapter and loader; first tool via add-mcp-tool.
5. LLMClient, then graph nodes; Victoria adapter later.
6. Add dependency audit to CI; langgraph-checkpoint-postgres and langfuse deps.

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
- 2026-12-20: Stop hook pytest exits 5 with no tests (mapped to pass); `.gitignore` has `*.csv`, fixtures need `!tests/fixtures/**/*.csv`.
- 2026-12-20: `/model` with pasted text as args fails; pass only the model name.

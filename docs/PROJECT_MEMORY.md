# Project Memory

Newest entries first within each section. Keep under 150 lines. Updated by the save-memory skill.

## Current status
- 2026-12-20: Pivoted from CompSight (sales comparables) to FairRent ("is this rent fair?"). SPEC, ARCHITECTURE, ADR-0006 rewritten; ADR-0003 superseded. No feature code. All data-source facts (licences, fields, granularity) are user-stated and unverified.
- 2026-12-20: Four reviewers (spec, security, architecture, data) ran on the pivot docs. Consistency and data fixes applied to SPEC/ARCHITECTURE/ADRs; security design decisions deferred to the user. Committed.
- 2026-12-20: Harness committed as e0a04cd (hooks, skills, agents, ADRs 0001-0002).

## Decisions made
- 2026-12-20: [ADR-0007](adr/0007-provider-agnostic-llm-layer.md): provider-agnostic LLM layer (LangChain chat models behind LLMClient); Gemini free tier default, anthropic and ollama supported; free tier synthetic-only, guarded in code. Advisor recommended A (medium); user chose it; not overridden. ADR-0004 stays Accepted.
- 2026-12-20: [ADR-0006](adr/0006-rental-data-sources-per-state-adapters.md): per-state adapters behind rent_stats, compare_rent, nearby_areas; every result has `basis` (record|median); NSW bond records first, Victoria medians second. Advisor recommended A (medium); user chose A; not overridden.
- 2026-12-20: Name FairRent (package `fairrent`; repo dir still `compsight`). Older ADRs keep the old name as history.
- 2026-12-20: Fair range and percentile only for record basis with n >= 20; omitted for medians (open question 2 in SPEC).
- 2026-12-20: [ADR-0005](adr/0005-human-approval-placement.md): approval = LangGraph interrupt after drafting, via API. No auth in v1.
- 2026-12-20: [ADR-0004](adr/0004-langgraph-vs-framework-free-loop.md): LangGraph; agent-from-scratch rules kept in nodes.
- 2026-12-20: [ADR-0003](adr/0003-sales-data-source-nsw-psi.md): superseded by ADR-0006 (sales dropped).
- 2026-12-20: [ADR-0002](adr/0002-memory-and-decision-workflow.md), [ADR-0001](adr/0001-record-architecture-decisions.md): workflow and ADR format.

## Open questions
- Gemini model name, free-tier limits, structured-output method; Google's own terms unverified (secondary sources only). Anthropic/Ollama LangChain behaviour unverified.
- Security, needs user decision (SPEC open questions 6-8): approval endpoint auth (token, localhost, CSRF, approver identity), PII in raw_input/checkpoints/Langfuse, spend cap and rate limits. Run decision-advisor, then ADR, before building the API.
- Permission hardening suggested by security review, NOT applied (user's call): Bash deny patterns for .env access, `git push --force`, destructive psql; Stop hook treats pytest rc 5 as pass forever; ruff hook ends with `; true`.
- Verify on official pages: licence, fields, bedroom and dwelling-type categories, granularity (Victoria suburb or group?), cadence for NSW bonds and Homes Victoria. User to paste terms.
- Fair range for median-only data: omit or labelled indicative band?
- Thresholds n>=20 and n>=8 are provisional.
- Bond lodgements vs advertised asking rents: gap and caveat wording.
- Source for NSW suburb-to-postcode map and adjacency tables.
- Langfuse cloud or self-hosted.

## Next steps
0. Decide the security open questions above; consider the settings.json hardening.
1. User verifies the two licences; update ADR-0006 source table.
2. Address reviewer findings on the docs; commit.
3. Add dependencies (langgraph-checkpoint-postgres), Postgres schema, DB roles (loader write, tools SELECT-only).
4. Synthetic fixtures + adapter contract test suite.
5. NSW adapter and loader first (add-state-source / load-dataset), then first tool via add-mcp-tool.
6. Victoria adapter.

## Gotchas learned
- 2026-12-20: Deny rules Read(./.env), Read(./.env.*) cover only the Read tool, so GEMINI_API_KEY is not protected from `cat .env` via Bash until settings hardening is approved. Redaction in logs/traces/errors is specified (AC-26), not built.
- 2026-12-20: Review fixes that mattered: ladder needs window/pool params on both tools; quartiles hidden at n<8 (single-tenancy exposure); band from IQR for record data so verdict and fair range agree; medians need a bedrooms_key (nullable unique key bug); windows anchor to data_as_of.
- 2026-12-20: `/model` with pasted text as args fails ("model not found"); pass only the model name.
- 2026-12-20: Official government pages return 403 to automated fetch; do not work around it, ask the user to read them.
- 2026-12-20: record-decision is user-invoked only; its steps were followed manually because the user explicitly asked to apply and log the pivot.
- 2026-12-20: Stop hook pytest exits 5 with no tests; hook maps that to pass.
- 2026-12-20: Deny rule Read(./.env.*) also matches .env.example.
- 2026-12-20: .gitignore has `*.csv`; synthetic CSV fixtures need `!tests/fixtures/**/*.csv`.

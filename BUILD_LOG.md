# Build Log

Append-only. Newest first. Entries: date, what, why. Decisions: advisor recommendation, user choice, overridden yes/no.

## 2026-12-21: Build step 2: Postgres schema, roles, checkpoint schema
- migrations/001 (roles loader/tools/api, schemas rent/checkpoints/migrations, PUBLIC revokes, search paths, tools time limits, large-object write route closed) and 002 (nsw_bond_lodgements, vic_rent_medians). src/fairrent/migrate.py = admin-only runner (checksums on bytes, ordering and symlink rules, advisory lock, SCRAM verifiers, roles NOLOGIN until password set).
- Tests (tests/test_db.py, 47) run a private throwaway Postgres (initdb, unix socket, no TCP); the user's own server is never touched. 244 tests total. Mutation-checked: 21 mutations caught; found and fixed 2 real test gaps.
- Reviews (security, data, architecture) applied: role re-hardening and membership refusal, verifier exposure (no cause or context, statement logging off for a superuser admin), runner rules, migrate.py split from future runtime db.py, outsider fixture, REQUIRE_PG, extra columns (bedrooms_is_cap, source_updated, vic source_period, 'all' dwelling), text length limits.
- One reviewer suggestion rejected: pg_catalog-first search_path for the API role (breaks langgraph's unqualified CREATE TABLE).
- Not done: data inspection (data/raw/ not found), range ADR (waiting for the user's choice), checkpoints.runs and langgraph setup() test, deferred schema checks until real files are seen. CLAUDE.md gotcha about Stop hook exit 5 is stale (user to update).

## 2026-12-21: Build step 1: LLMClient 429 backoff + config.py
- Tests first (red), then code; mutation-checked 8 guards (all caught). 197 tests.
- Retry: 3 attempts, 2s*2^(n-1)*jitter[0.5,1], hint floor, 30s total cap, run deadline checked before each attempt and before sleeping, every attempt metered, daily provider quota fails fast, fixed-string messages. Classifier is a shared heuristic, UNVERIFIED on real bodies.
- config.py: strict booleans, tier pairs, loopback Ollama (userinfo/backslash/space rejected, normalised URL passed to the backend), OLLAMA_HOST conflict, https + cloud-host Langfuse (custom needs LANGFUSE_ALLOW_CUSTOM_HOST=true; host names UNVERIFIED), debug/tracing refused, no values echoed.
- Security review fixes: Langfuse host check (replaces the removed loopback rule), deadline in client_from_config, Ollama URL parsing, huge retry hint. Skipped: prompt-echo misclassification (fails safe).
- Spec review fixes: licence text, indicative_range wording in the failure table, ADR-0005 auth amendment, AC-34 spend caps, AC-35 30-day purge, pricing-table check marked DEFERRED.
- Not changed, needs the user: CLAUDE.md line "Never derive percentiles or ranges from medians" and CLAUDE.md "licences are unverified" now disagree with the decisions; run-agent-evals skill wording too.

## 2026-12-21: User decisions recorded (licences, API auth, Langfuse, spend, median range, hardening)
- Written to docs/PROJECT_MEMORY.md "Decisions made" first, because they had been decided twice before and lost. User asked for a retro on why: `retro` is user-invoked, so the user runs `/retro` after this session.
- ADR-0006 amended: both licences verified by the user (NSW CC BY 4.0 via nsw.gov.au notice; Victoria only from the DataVic dataset, never dffh.vic.gov.au). Exact dataset page URLs not yet given; not guessed.
- SPEC: median basis gets `indicative_range` (median ±5%, labelled), never a percentile (5.3, section 7, AC-33, eval E31, now 31 evals). The ±5% width is my assumption (reuses the band width); user to confirm.
- Hardening applied: the secrets-file Bash guard fails closed and covers the rc variant; force-push and destructive psql denied; ruff hook no longer ends in "; true"; Stop hook fails on pytest exit 5. Tests in tests/test_hooks_and_settings.py (97 tests total). Limits: text-matching guard cannot see obfuscation or scripts; psql deny patterns do not catch `psql -f file` or interactive sessions.
- Approval-API auth, Langfuse retention and spend caps are decided but need SPEC/ADR text when the API is built (auth: run decision-advisor first, as the user said).

## 2026-12-21: Model IDs confirmed
- User ran scripts/list_models.py: gemini-2.5-flash-lite, gemini-3.1-flash-lite, gemini-3.1-flash-lite-image, gemini-3.1-flash-lite-preview, gemini-3.5-flash-lite, gemini-3.8-flash-lite-tts, gemini-flash-lite-latest. Chosen: gemini-3.5-flash-lite (default), gemini-3.1-flash-lite (fallback). Recorded in ADR-0007. .env.example was not edited (a sed on it was blocked by the permission check).

## 2026-12-21: Model choice, call budget, replay evals
- User checked AI Studio limits (2026-12-21): default Gemini 3.5 Flash Lite, fallback 3.1 Flash Lite (15 RPM, 250K TPM, 500 RPD); optional Gemini 3.8 Flash (5 RPM, 20 RPD); others 20 RPD. Recorded in ADR-0007; limits change and are per project.
- Built: scripts/list_models.py (no guessed IDs), agent/budget.py (12 RPM, 480/day defaults, Pacific reset, shared file lock), agent/llm.py (call gate, scrubbed unchained errors, lazy LangChain backend UNVERIFIED), agent/replay.py, evals/tasks.json (30 tasks), evals/run_evals.py (--replay default, --live explicit). 55 tests pass offline.
- security-reviewer re-review (no critical/high). Applied: library retries off (max_retries=0, timeout) so every attempt passes the gate; live eval path refuses debug/tracing env, installs log redaction, and accepts task files only under evals/; eval output scrubbed; Logger.makeRecord wrapped so `extra=` is scrubbed for late handlers; budget file validated and fails closed, model IDs normalised, 0600 lock and atomic temp file; list_models escapes the page token, refuses redirects, drops control-character IDs; construction errors scrubbed; budget is a required argument (explicit UNMETERED for replay); completions vs live_calls split; malformed recordings and unknown providers rejected; weak tests fixed (base64 fragments, late handler extras, HTTPError branch, replay never builds a live backend). 72 tests.
- Not built: LLMClient retry/backoff on 429 and the tier/provider guard in config.py (the live path has only the debug-setting and tasks-path checks), token accounting, pricing. Recordings are unauthenticated: review their diffs like code.
- Not built: agent graph (runner says so), real LangChain call path never run, MODEL_NAME still unset until the user pastes list_models output.

## 2026-12-20: Redaction built (src/fairrent/redact.py, tests/test_redact.py)
- Built before the first LLM call, as requested. 28 tests; removing the scrubber, or only the query/header regexes, makes tests fail.
- security-reviewer findings applied: non-Bearer auth schemes and bytes reprs, Langfuse Basic-auth base64 forms, record factory (covers late handlers and non-propagating loggers), extra attributes on existing handlers, normalised env values, loud error for too-short configured keys, 12-char prefix scrubbing, typed-state scrubbing (pydantic, dataclass, datetime, UUID, bytes), cycle and bad-repr safety, wider SDK logger list, forbidden debug/tracing env check.
- Not done or unverified: Langfuse mask signature, wiring into real sinks (none exist yet), print/warnings/stderr, `extra=` on late handlers, LangChain globals debug check.

## 2026-12-20: Note on .env.example edits
- .env.example was edited via Bash (a python string replacement during the FairRent rename, which read the file, then a full overwrite with placeholders). It contained no secrets, only placeholder values the assistant had written. The Read(./.env.*) deny rule does not cover Bash, which is the gap the Bash deny patterns are meant to close.
- Bash deny patterns for .env (cat, head, tail, less, more, grep, source, awk, sed, python -c) were requested; applying them to .claude/settings.json was blocked by the permission check. Pending the user.

## 2026-12-20: Decision: Gemini free tier default via provider-agnostic LLM layer (ADR-0007)
- Advisor (opus): recommended A (Gemini default through a thin LLMClient over LangChain, with conditions), medium confidence; agreed with main session. Added: MODEL_TIER guard refusing free tier with real-user data, LangChain retries off, unknown model in pricing table is an error, pinned model names, AC-22 names provider. Corrections: ADR-0004 stays Accepted (refined, not superseded); CLAUDE.md told agents to use Bash for .env.example, which bypasses the deny rule, so removed.
- User choice: Gemini default, anthropic and ollama supported. Overridden: no.
- Applied: ADR-0007, SPEC (§12 LLM layer, limits, failure modes, AC-24..28), ARCHITECTURE invariants 15-17 and diagram, README data note and eval table, .env.example, pyproject deps, run-agent-evals skill, CLAUDE.md.
- Not applied: deny rules cover only the Read tool, so GEMINI_API_KEY is not protected from Bash reads; settings hardening awaits the user.

## 2026-12-20: Decision: pivot CompSight (sales) to FairRent (rent)
- Advisor (decision-advisor, opus): recommended A, full pivot with NSW adapter first, medium confidence; agreed with main session; added fair-range rule, granularity checks, no cross-basis ranking, negotiation points as general information.
- User choice: A; name FairRent. Overridden: no.
- Applied: SPEC and ARCHITECTURE rewritten, ADR-0006 written, ADR-0003 marked Superseded, README, CLAUDE.md, pyproject, skills (new add-state-source; load-dataset, add-mcp-tool, run-agent-evals adapted), data-reviewer agent updated, PSI sales plan and licence question dropped.
- Note: record-decision is user-invoked only; its steps were done manually at the user's request.
- Reviewers run (spec, security, architecture, data). Applied: tool params, retry ladder, envelope exemptions, bedrooms_key, dedupe/reload rules, percentile mid-rank, window anchoring, privacy suppression at n<8, eval rewrite on a synthetic snapshot, .gitignore data formats, ADR cross-ref. Deferred to user: approval auth, PII/Langfuse, spend caps, settings.json hardening.

## 2026-12-20: Spec, architecture, ADRs 0003-0005
- Researched NSW PSI and Victorian sales sources. Official pages returned HTTP 403; findings are from third-party sources and unverified.
- decision-advisor brief on data source: recommended NSW PSI (medium confidence). User chose NSW but moved region to Newcastle + Lake Macquarie. Full record-decision entry pending licence confirmation.
- Wrote docs/SPEC.md, docs/ARCHITECTURE.md, ADR-0003 (Proposed), ADR-0004, ADR-0005.

## 2026-12-20: Harness setup
- Created CLAUDE.md, memory doc, hooks, skills, agents, ADR 0001 and 0002.

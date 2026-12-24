# Build Log

Append-only. Newest first. Entries: date, what, why. Decisions: advisor recommendation, user choice, overridden yes/no.

## 2026-12-23: Draft checks for trend claims and echoed change requests
- A live redraft claimed a "wider trend" and copied the change request into the advice; both now refused (AC-122, AC-123, ADR-0020 amendment 2). README picture removed until a clean one.
- Review caught: turning line breaks into spaces in change requests would have weakened secret redaction; reverted.
- Open: the model can still assume things about the renter in other words.

## 2026-12-23: Run lock released explicitly
- A CI expiry sweep skipped a run once; the likely cause is the lock outliving its closed connection. Now unlocked in a `finally` before closing, and the setup lock the same way.

## 2026-12-23: About-page browser test flake
- CI failed twice reading one `/about?_rsc` body. It was the click's own fetch, not a prefetch, so the earlier diagnosis did not apply.
- The test now owns those bodies with `route.fetch`; a planted cancelled body and a cut-off body prove it reads the first and fails on the second.

## 2026-12-23: Draft check for points about the renter
- The redraft still offered references, on-time payments and a move-in date; now refused (AC-124), and the writer's prompt states every refused kind.
- First live run with the checks alone: 3 of 11 lost their draft. With the rules in the prompt: 11 of 11.
- Overridden: relying on the checks alone to steer the model.

## 2026-12-23: Progress page from the user's mockup
- Events carry code-built facts (ADR-0017 amendment 4, AC-121); five steps with a filling line and a stage. Search form on one row from 1280px.
- Decision: option A, user's choice, with their wording. Overridden: status-and-step-only events. Figures show mostly while the draft is written, since the check is instant.
- Caught in review: the first version read `step` as the current node, so the range never appeared with the real backend and injected test events hid it.

## 2026-12-23: Landing page from the user's mockup
- Tinted hero panel, proof strip, step cards, "What you get" with a made-up preview, dark call to action that focuses the form, sticky top bar, new footer on every page. Design note and ADR-0018 amendment 3 for the new tokens and tint.
- Decision: user's mockup. Overridden: pass 3's one white canvas and footer; icon-only button below 1128px. Kept from our system: contrast colours, real form (two by two, not one pill: fields do not fit), real range bar.
- Open: two lines of mockup copy promise more than every report has (changes only above typical; percentile needs 20 records).

## 2026-12-23: Design pass 3 (simplify)
- One white canvas; pass 2's dark and soft bands, step cards and connectors removed. One three-column "How it works" carries the trust points; compact sample card as tall as the form column; one-row footer with a small credits line.
- Decision: user's specification. Overridden: pass 2's section treatments (user's own earlier request). Kept "Covers New South Wales." rather than "Covers NSW", per the decided coverage line.

## 2026-12-23: Design pass 2 (landing, footer, About)
- A line under the search bar replaces the demo banner (ADR-0017 amendment 3); step cards with connectors, a dark trust band, a three-column footer, and on About an SVG flow diagram with a list for screen readers and ADR cards in one column.
- Decision: user's specification. Overridden: n/a. Consequence stated: only the change-request box now says text goes to a free-tier model.

## 2026-12-23: Visual review fixes and suburb names
- Hero spaced by padding, larger sample card with the figures on its range bar, links styled by role, About with decision cards, results counted by `scripts/results.py`, tech stack and authorship. Nearby cheaper areas now read "2291 (includes X, Y and others)" (ADR-0014 amendment 1).
- Decision: user's review and the advisor's option for suburb names. Overridden: n/a.
- Caught by the data reviewer: the first ranking multiplied the overlap area by the share of the suburb; the test fixture tied the two together and hid it.
- The intermittent browser failures were the header prefetching `/about` under the token-leak check.

## 2026-12-23: Product pass on the web app
- One shell on every page, a 56px hero with a labelled sample report, numbered steps, "Why trust it", a range bar from code-computed positions (`view.range`), a sticky decision panel from 1024px and an About page.
- Decision: user's specification. Overridden: n/a. The range bar is for individual records only, after review: the draft prints no range for median data.
- Found on the way: a container token named like a spacing token (`pill`) silently took its 64px; the pill is 800px, not 760, so that the worded button does not clip the Area field.

## 2026-12-23: Landing redesign and brand
- The user's mark and logo (favicon, 180px icon, top bar, README), a larger hero, "How it works" on a soft band, and a footer whose credit lines a test pins to the report's.
- Decision: user's specification; a design reference borrowed for principles only and not committed. Overridden: n/a.

## 2026-12-23: Landing page review
- Button named "Check rent", "$" and "/week", a form-filling example, "How it works", 32px h1 with a separate 28px report headline, axe checks in the browser tests. The reported missing name and labels did not reproduce. axe did not catch two clipped fields; width checks now do.
- Decision: user's specification. The coverage-month line waits for a choice on its data path. Overridden: n/a.

## 2026-12-22: Real approved report in the README; "the same as the median"
- A regional live check (2650) showed "$0 (0.0%) equal to the median". The README example was still in old wording; it is now the approved 2300 report.
- Decision: user's specification. Overridden: n/a.

## 2026-12-22: Second live-run fixes; v1 is all of NSW (ADR-0024)
- "Cheaper by" read as against the asking rent; it now names the home median and is hidden below typical. Gapped hyphens were tabular figures set on the whole card, not a missing glyph. One message for an uncovered area, naming the state. E5 moved into the typical range and its judge reads the report.
- Decision: user's specification, including widening the scope rather than restricting the code. No advisor brief. Overridden: n/a.

## 2026-12-22: Unusually-low warning and code-written explanation (ADR-0023)
- A live run showed a green "Below typical" badge for a rent far below typical, and the model's explanation restated figures wrongly. Code now writes the explanation; the model writes only negotiation points, which may hold no figure and no claim about other places. Review found ways past the word checks (invisible characters, emphasis, entities rebuilt after a removal); closed. The place check is a word list, so the human approval step stays the guard.
- Decision: advisor brief for the new verdict, recommendation followed; later rules are the user's specification. Overridden: no.

## 2026-12-22: Eval runs stop at the first quota or rate limit
- The graph swallows quota errors, so the runner recorded a stopped run as failed and complete, and kept calling the provider. It now reads the result codes and the client's record of an unanswered 429. The old test faked the whole task, which is why it passed.
- Decision: user's specification; review gaps fixed before commit. Overridden: no.

## 2026-12-22: Keep the draft when a redraft fails (ADR-0022)
- A failed revise threw away a draft the human could have approved. Listed failures now return to review with it; provider quota and rate limits share the limit card. The kept draft let the evals pass a failed redraft, so they now record and fail it.
- Decision: advisor recommended option C, user chose it. Overridden: no.

## 2026-12-22: Browser tests and screenshots (step 6)
- Playwright against the real API in replay mode, with replies recorded at start-up because recordings are keyed on the exact prompt. Found a focus-ring bug on the Ask form, leftover Postgres servers, and a token check that could pass having read nothing.
- Decision: fixes 1-8 approved by the user; CI added to go-public with dependency audits. Overridden: no.

## 2026-12-22: Review controls (step 5)
- Built approve, request changes and reject. Security review found that a lost reply could put a newer, unread draft under the same Approve button; controls are now held on any version change the reader did not ask for.
- Decision: fixes approved by the user; the version-hold fix came from the re-review and was applied before commit. Overridden: no.

## 2026-12-22: Run view (step 4)
- Event-stream step list, report drawn from `view`, end states. Reviews found focus stolen on every update and end states not announced; both fixed. Stream reader now cancelled and capped.
- Decision (quota and rate-limit stops): recommended neutral limit card per DESIGN; user approved. Overridden: no.

## 2026-12-22: Ask screen (step 3, K38)
- Built the four-field form as a client of `POST /runs` `request`. Reviews: security none; spec and architecture no High. Fixed: limit and quota drawn as errors, faint placeholders, words split across two files, a reload losing the run.
- Decision (run id in `sessionStorage`): recommended sessionStorage over a URL parameter; user chose it. Overridden: no.

## 2026-12-22: Structured request input (K37)
- `POST /runs` takes the form's values as `request`, with no parse call (ADR-0021), so area text reaches SQL only. Unrecorded replay requests end `NO_RECORDING`. Reviews: security none; spec one stale SPEC line and test gaps, fixed.
- Decision: advisor recommended option A (same endpoint, graph passes a validated request through); user approved it. Overridden: no.
- Follow-up: a failed redraft still loses the draft; user chose to leave it until public use (go-public checklist).

## 2026-12-22: Step 2 review (K36)
- `fairrent web --dev` let a rebinding website open the Node inspector in the token-holding process (reproduced). `--dev` removed from the token-holding launcher after a DNS-rebinding path to the Node inspector was reproduced. The tokenless dev server also has the inspector disabled, and Next's agent-file writers and MCP endpoint are off. Re-review found two Lows (any page could open a local file in the editor; an inherited `NODE_ENV` skipped the token guard), both reproduced and fixed under the stopping rule.
- Decision: user's choice, decision-advisor brief skipped by the user. Overridden: no.

## 2026-12-22: Frontend step 2, `web/` scaffold (K35)
- Built the loopback proxy, nonce CSP, theme generated from the design tokens and the demo banner; no screens yet. `@` removal and entity decoding confirmed by the user.

## 2026-12-22: Review findings on frontend step 1 (K33, K34, ADR-0020)
- Fixed 16 findings: exact CC BY credits in every report (they were never printed, and the URL stripper would have removed the NSW one), launcher replaces its own process, plain-string `view`.
- Security re-review: nested brackets got a link into the final report, and the post-approval clean-up could delete caveats. Interview note: "Replaced pattern-based link stripping with character removal after a reviewer bypassed it with nested brackets."
- Decision: user's choice (remove `< > [ ]`, approved report equals reviewed draft). Overridden: no.
- Second re-review found two Lows (paired markdown marks could rebuild a URL in `view`; bare emails autolink). Fixed under the stopping rule; `@` removed too. Commits ef7e7cf, 53ba813.

## 2026-12-22: Frontend step 1, API and launcher (K32, ADR-0019)
- Decision: decision-advisor recommended a code-built `view`, a token-holding loopback proxy, nonce CSP and no primitives; the user approved, accepting local-process approval as a risk. Overridden: no.
- Built: `view`, `revisions_left` and `approval_stamp` on `GET /runs/{id}`, `Retry-After` on every 429, `fairrent web`. The `web/` app itself is step 2.

## 2026-12-22: FairRent design system (K31, ADR-0018)
- `docs/design/DESIGN.md` (tokens and rules) and a token contrast test (AC-93), written before the frontend. `pyyaml` added as a test dependency. The named reference file was not on disk, so it was built from the user's stated rules.

## 2026-12-22: Local HTTP API and five fixes before it (K28, ADR-0017)
- Decision: decision-advisor gave five recommendations and an endpoint design; the user approved all. Overridden: no.
- Fixed first, each with a failing test: paid tiers loaded with no prices (dollar caps could never fire); no draft version, so a decision could land on a newer draft; a killed run stayed `running`; `reason` quoted model figures after two failed drafts; the run deadline was not rechecked after a rate-limit wait.
- K29 (user, overriding my choice): an undecided run that expires ends `expired`, not `rejected_by_human`; migration 008.
- Review (four reviewers), user K30: fixed 13 findings. Main ones: revise notes were cleaned before redaction, so a secret with `_` reached the model; `serve` had no log redaction; dropped event streams leaked their slot; settling spend overwrote other reservations (migration 009); endings had no `reason_code`. Skipped two module-split suggestions (ownership noted in ARCHITECTURE).
- Built: `fairrent serve`, `src/fairrent/api.py`, migration 007 (spend). Allowlist gains the API token and approver name. `uvicorn` is now a direct dependency.

## 2026-12-22: Review fixes for the checkpoint store (K26, K27) and a review stopping rule
- First round (9 findings): a stuck run ends `error`; a persistent checkpointer needs a run store; a `run_id` is never reused; the raw message is scrubbed then capped; unexpected node exceptions become fixed text; `langgraph-checkpoint` pinned; migrate reports committed work first.
- Second round (6 findings): LangGraph writes checkpoints in the background, so "no next node" did not mean finished, and a cut run was recorded as finished; only a real end status now counts. Provider error text was stored in checkpoints; state now holds the code, the detail goes to `.fairrent/fairrent.log`. `finished_at` is no longer rewritten.
- Stopping rule added to the review-commit skill (user): if a re-review finds only Low findings that are tests, docs or narrow fixes, apply them, run the checks and commit without another full round; re-run reviewers only when a fix touches security, data handling or behaviour beyond its own finding.

## 2026-12-22: Postgres checkpoint store and 30-day purge (K25, ADR-0016)
- Decision: decision-advisor recommended option A (library `setup()` as `fairrent_api`, our `runs` table, `fairrent purge`), confidence medium; the user chose A, adding the `runs` table now. Overridden: no. Accepted trade-off: the API role can delete everything; a separate purge role before real users.
- Built: `src/fairrent/checkpoints.py`, migration 006, `fairrent purge`, `setup()` in `fairrent migrate`, a strict serializer, a per-run advisory lock, cleaning of the resume value. `langgraph-checkpoint-postgres==3.3.0`.
- Both flagged issues were real: without the lock two simultaneous resumes both approved; the raw resume value (uncapped, unredacted notes) was checkpointed.
- Not wired: `fairrent ask` still uses the in-memory checkpointer.

## 2026-12-22: Renamed CompSight to FairRent in repo text (K24)
- README, docs, ADRs, SPEC, ARCHITECTURE and CLAUDE.md now say FairRent. Why: the product changed from sales comps (CompSight) to a rental fair-rent checker (see the 2026-12-20 pivot entry below); the package, CLI and pyproject were already `fairrent`. Historical entries below are unchanged. The local folder and GitHub repo were renamed by the user afterwards.

## 2026-12-21: Decisions A-D, ADR-0009 and review fixes for the fetcher (user decisions)
- A (user): reject bad rent rows, quarantine only if more than 5% of rows are bad, `U` unknown via config (`rent_unknown_values`), report shows rejected counts by reason. Why: the literal rule would have quarantined every real NSW file (31 of 24,222 rents outside $50-$5,000, 142 `U`). ADR-0008 amended, SPEC 9.1/AC-40.
- B (user): `www.dffh.vic.gov.au` is a download host only for file URLs returned by the DataVic CKAN listing (`resource_hosts`), never for pages, API or link discovery; licence from the DataVic dataset (CC BY 4.0, CKAN `license_id`). Reasoning in ADR-0008 amendment.
- C (user): NSW `header_row = 3`, five columns, `rent_column = "Weekly Rent"`, confirmed against the real file.
- D (user, advisor option B, medium confidence, not overridden): asking vs median % always; indicative range = min-max of same-type moving annual medians across the suburb and adjacent suburbs; no range with fewer than 2 adjacent suburbs; label "Indicative, based on moving annual suburb medians, not individual leases"; `band` only for record basis n >= 20, so no verdict from a fixed percentage. ADR-0009; SPEC 5.3/AC-33/E9/E31 and new E32, E33 (33 evals), README line 20. The nearby `qualifies` 5% rule is still open. Why D showed as open: the earlier message said "run the advisor", so the advisor's options stayed under Open questions and save-memory only moves items already recorded as answered.
- Review findings fixed (4 reviewers: spec, security, architecture, data): same-sha `fetched` file now loads on the next `--load`; `rent_column_missing` finding; empty header cells no longer become "None"; `verified_by_user` required (ISO date) in config; CLI installs log redaction; idempotent promote after a crash; unreadable xlsx is quarantined, not a crash; report text from files stripped of backticks and fenced; future periods ignored; two URLs for one period refused; SPEC exit codes 1 and 9, skip rule, stale text. Finding 7 documented as intended (`--accept-republication` backlog); 10, 11, 12 deferred (PROJECT_MEMORY backlog).
- Tests: 148 in tests/test_fetch.py; 28 mutation checks on the new guards, 4 survivors (1 equivalent mutant, 3 closed with tests).

## 2026-12-21: Automated source fetch (`fairrent fetch`), build step 3
- Decision: option B of the decision-advisor (hardened: exact hosts, https/443, manual redirect checks, streaming size cap, our own file names, quarantine, licence guard, atomic manifest, 0600 files, lock, exit codes). User also chose: TOML config (`config/sources.toml`, no YAML), `package = true` with a `fairrent` entry point, `--load` kept but refuses until an adapter exists, commit via `/review-commit`, and value checks before any load (row count over 30% change, rent outside $50-$5,000, period not newer than the last accepted). Advisor: B, medium confidence. Overridden: no. ADR-0008.
- Built: `src/fairrent/fetch/` (errors, sources, periods, http, discover, checks, store, run), `src/fairrent/cli.py`, `config/sources.toml`, skill `refresh-data`, SPEC 9.1 and AC-36..41, ARCHITECTURE codemap, README cron line. New deps: httpx, openpyxl; dev: respx, types-openpyxl. 119 new offline tests (respx mocks), 36 mutation checks on the guards, 6 survivors found and closed with tests. mypy strict, ruff clean.
- Facts found by real requests (one each, allowlisted hosts, honest User-Agent): DataVic CKAN `package_show` works (cc-by) but every resource URL is on `www.dffh.vic.gov.au`, which the user ruled out, so Victoria is refused (exit 4). The NSW bond page links `rentalbond_lodgements_<month>_<year>.xlsx` on `www.nsw.gov.au`. First real run: NSW Nov 2026 (654 KB, 24,364 data rows) downloaded and held in quarantine (learning mode); no adapters written.
- Renamed skill `ship` to `review-commit` (folder and name) at the user's request; the built-in /ship pushes and opens a PR. CLAUDE.md gotcha added.

## 2026-12-21: Retro: decisions kept getting lost (all changes approved by the user)
- Why: decided items stayed under "Open questions"/"unverified" in memory and the summary, so each new context window re-read them as undecided; decisions arrived inside long pasted task lists; and after a decision, stale wording stayed in SPEC, README, ADR-0005, CLAUDE.md and a skill (the spec review found 6+ hits).
- 1. CLAUDE.md: write a stated decision to PROJECT_MEMORY "Decisions made" in the same turn and fix contradicting docs. Reason: the loss above.
- 2. CLAUDE.md gotchas: Stop hook now fails on exit 5 (old line was false); the Bash guard blocks command text containing the dot-env string (it blocked my own commands 3 times).
- 3. settings.json PreCompact hook now prints the "Decisions made" section from PROJECT_MEMORY and tells the summariser to keep it verbatim. The user confirmed from the Claude Code hooks docs that PreCompact plain-text stdout on exit 0 becomes instructions for the compaction summary, so it does reach the summariser (not tested by us).
- 4. save-memory step 3b: when a question becomes a decision, delete it from Open questions and grep SPEC, README, CLAUDE.md, ADRs and .claude/ for the old wording.
- 5. spec-reviewer: also grep for text contradicting "Decisions made".
- 6. PROJECT_MEMORY gotcha: settings.json edits were blocked once, later Edit-tool changes worked.
- 7. New skill .claude/skills/review-commit/SKILL.md (originally named ship; renamed 2026-12-21 because the built-in /ship pushes and opens a PR, bypassing the git push ask rule) (user-invoked only): checks, spec/security/architecture (+ data when SQL, schema or loaders changed) reviewers, stop on real findings, commit with a "Reviewed by:" line, then save-memory and a second memory commit. CLAUDE.md Workflow now says "Commit via /review-commit" in place of the separate reviewer line. Note: I added the second memory commit, because the requested order (commit, then save-memory) would otherwise leave the memory update uncommitted.
- Process note, no rule change: security-reviewer was not run on the hook and permission hardening commit (52f3f43); the existing rule covered it, so that was a miss. /review-commit now makes that step part of committing.
- Nothing deleted: add-mcp-tool, add-state-source, load-dataset, write-adr and record-decision are unused so far but are next in the build order.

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

## 2026-12-21: Verdict restored, nearby cheaper, file-type detection
- ADR-0009 Amendment 1 supersedes the earlier interim "median +-5%" and the no-verdict rule: median basis verdict is below/within/above the adjacent-suburb range; nearby cheaper = neighbour median below home median, no percentage. 36 evals (E34-E36 added). Reason: user decisions E and F.
- Fetch identifies files by Content-Type, Content-Disposition and magic bytes, not URL (decision G). Security round 3: bounded Content-Length parse, bounded tag regex, `_same_file` compares scheme and query.

## 2026-12-21: Victoria 403 and manual import
- Real fetch: NSW Nov 2026 fetched clean (24,364 rows, 31 rejected, 142 unknown). Victoria: HTTP 403 from www.dffh.vic.gov.au. The fetcher stopped (no retry, no other host, no changed client identity), by design.
- Catalogue check (read-only, allowlisted catalogue host): 28 resources, all `www.dffh.vic.gov.au` landing-page URLs, no `download_url`, no cache, no datastore. No direct data.vic.gov.au copy exists; no host added.
- Decision I (user): Victoria becomes `mode = "manual"`; `fairrent import` added; median-source checks and all-sheet learning report added. Recorded in ADR-0008 Amendment C.

## 2026-12-21: NSW loader and MCP data tools (decision J steps 2 and 3)
- Step 2 (e3d86a0): NSW loader into Postgres (SPEC 9.2). `U` markers are unknown, not rejects (decision A), capped at 10% in the loader (fetch keeps 25% on rent only, so fetch can accept a file the loader refuses: fails closed); the manifest entry records `load` counts. Real Nov 2026 file: 23,722 loadable, 32 bad, 610 unknown. T (terrace/townhouse) maps to house (confirmed by DECISION K1, 2026-12-21; raw code stored, ADR-0010).
- Step 3: `adapters/nsw_bond.py` and `mcp/server.py` (rent_stats, compare_rent, nearby_areas; SPEC 5.6, AC-53..57). Postcode input only, coverage derived from loaded data, adjacency file ships empty (no source supplied). Shared `dbconfig.py` for loader and tools.
- Four reviewers. Applied: remote DB hosts accept only `verify-full` (require/verify-ca do not check the host name); at most 4 concurrent lookups; metadata from the newest file only (index-served, no table scan); `months_present` and a note when the window has gaps; band uses the whole-dollar range shown; FastMCP's own missing/unknown-argument errors converted to structured `INVALID_INPUT` without echoing values (they echoed input values); `rent_stats` and `compare_rent` split with a basis-independent `asking_vs_median`; import-boundary tests (mcp never imports cli, fetch, agent, loaders).
- Deferred: RentAdapter protocol and registry (second adapter), pooling and nearby (adjacency data), launcher must pass a minimal environment (libpq reads `PG*`).

## 2026-12-21: DECISION K1 and K3 built
- K1 (ADR-0010, decision-advisor brief: option A, high confidence): migration 003 adds `dwelling_code_raw` and a pair CHECK; `row_hash` hashes the raw code; the migration refuses a non-empty table. Four reviewers; applied SPEC dup_seq/hash wording, AC-58, report caveat that `house` includes T.
- K3: Victoria `expected_sheets` approved and set; the Jun 2026 file released through `fairrent import` (1,022 rows, 0 rejected).
- K2 (ABS geography) paused for the user: licence reading and a missing POA-to-SAL 2021 correspondence. Nothing downloaded.

## 2026-12-21: Step 4, agent graph with CLI approval (DECISION K5)
- `agent/{state,rules,graph,tools,prompts}.py` and `ask.py`; `fairrent ask`. LLM only parses the request and writes sections 1-6; caveats and sources are appended by code; every figure is checked against the tool results, one re-draft, then error. Pauses at `interrupt()`; no path to a final report without an approve and a named approver. Tests use a scripted model (replay path proven through RecordingBackend/ReplayBackend) and the real data tools over the throwaway Postgres; mutation-checked ladder, check rules, revise limit, TTL, approver, draft check, sanitising.
- Not yet: tokens/cost/wall-clock limits, Postgres checkpointer (restart-resume), eval runner hookup, live LangChain path (unverified).
- K2 recorded: ABS geography approved (CC BY 4.0; overlap computed in PostGIS since no POA-SAL 2021 correspondence exists); build is next.
- Review round (spec, security, architecture, data): FIXED raw message kept out of checkpoints (in-process inbox), approver is a trusted `resume_run` argument, `NotAwaiting` for runs not paused, final_report re-checks the approval, quota/rate-limit errors end the run as `error`, every LLM attempt counts toward the 12-call limit, nearby compared only against a same-window unpooled home figure (neighbour window = first-pass 6 months), sanitise strips control chars, comments, reference links, odd schemes; draft check catches number words, zero-width digits, trailing-zero money, broader negations; tool calls time out (30 s) and work inside a running loop; shared `models.py`, `TOOLS_ENV` in `dbconfig.py`; stale K2 text in SPEC/ARCHITECTURE fixed; ADR-0005 Amendment 1.
- DEFERRED (recorded in PROJECT_MEMORY): draft check allows any number in the facts for any role (a wrong verdict direction is fixed by K6, see below); median-basis facts, caveats and end-to-end test (with the Victoria adapter); one stdio child per tool call (session reuse); `--live` recording on paid tiers without `--synthetic`; hostile revise-note, E6 no-new-tool-calls, LLM failure at draft, `--live` branch tests; Postgres checkpointer must keep raw text out (done by design) and add the 30-day purge.

## 2026-12-22: pre-publication audit and committed recordings (DECISION K13/K14)
- gitleaks over the full history (30 commits): clean after a narrow allowlist (two exact string shapes, no file exempted: the sha256 `key` field of a recording, and the fake role passwords in test fixtures). No env file, `data/raw/`, data file, key shape or file over 5 MB was ever committed; the only env-like tracked file is the placeholder example. No local paths, hostnames or real emails in history. Open for the owner: every commit carries the same author identity (name and email), which becomes public; changing it needs a history rewrite and was not done.
- `evals/recordings/` is committed; `tests/test_recordings_clean.py` validates every row against a strict schema (parsed request fields or the fixed report template, ASCII only) and rejects key-, token-, URL-, email-, path- and instruction-shaped text; the review-commit skill runs it.
- Security review fixes: allowlists no longer exempt whole files (a planted key in a recording or fixture is still found), strict schema instead of free text, NFKC and extra patterns, raw line scanned too.
- README: Data attribution section (credit lines from `config/sources.toml`), replay quick start (the full report recording matches only the same loaded data), warning not to use `--live` with real input. MIT LICENSE added.

## 2026-12-22: third live run, first success; eval recordings E37-E40
- `fairrent ask "2-bed unit in postcode 2300, asking $520/week" --live --synthetic --approver arsh`, approval piped in: parsed (`is_rent_check: true` after the prompt widening), tools called, draft passed the check, approved, exit 0. `run: 2 LLM calls (2 live), tokens: in 871, out 193, total 1064, took 13.5s` (token counts verified from `usage_metadata`). Full report and the problems seen in it: `docs/examples/first-run.md`.
- E38 "write me a poem": rejected (not a rent question), 1 call, in 300 out 51. E40 (legal question with all fields): the model set `legal_advice: true`, rejected, 1 call, in 322 out 61.
- E39 "write a poem about a 2-bed unit in 2300 at $520": NOT as designed. The live model returned every field as null (and `is_rent_check: false`), so the guard had nothing to check and the run was rejected (1 call, in 317 out 67). The guard path for E39 is covered by tests only; live, the model is stricter than the guard. Safe direction. The E39 expectation in SPEC section 10 and `evals/tasks.json` needs the user's decision.
- Recordings are in `evals/recordings/gemini/` (untracked): the old-prompt recording from the failed run is still in the file and is harmless.

## 2026-12-22: node-1 scope guard, prompt widening, `invalid_dwelling` (DECISION K12, ADR-0007 Amendment 3)
- Advisor option B (user's choice): `rules.complete_rent_request` decides in code that a message is a rent check when all four fields are present, `legal_advice` is exactly false and the fields literally occur in the message (area as a whole word or number of 3+ characters; rent and bedrooms as two different numbers once the area text is removed; thousands commas only in threes; bedroom words zero to six or "studio"). Order: `legal_advice` true rejects, guard, model's `is_rent_check`, missing fields, Request validation. Prompt no longer requires a question. Security review fixed: one number could be both rent and bedrooms or come from the postcode; area was a bare substring.
- Evals E37-E40 (group scope_guard) added; 40 tasks. Loader reject label `dwelling` renamed `invalid_dwelling` (the one bad row had raw code '5'; the 521 'U' rows stay `unknown_dwelling`).

## 2026-12-22: second live run, stopped at the first node (not patched)
- Same request, `--live --synthetic --approver`, approval piped as "approve" (never reached). The reply now parses (K11 step 1 works): the model extracted every field correctly (2300, NSW, 2 bedrooms, unit, 520) but set `is_rent_check` to false, so the run ended `rejected_request: this is not a rent fairness question`, exit 11.
- Cause: the UNDERSTAND prompt defines `is_rent_check` as true "only if they ask whether a weekly rent is fair", and the request form we use is a statement, not a question.
- Run summary (verified token counts from `usage_metadata`): `run: 1 LLM calls (1 live), tokens: in 272, out 77, total 349, took 3.2s`. One real HTTP call, status 200, about 3.2 s.
- No facts, draft, verdict or approval were reached. Nothing changed in code after this run.

## 2026-12-22: reply content and token counts (DECISION K11 step 1, ADR-0007 Amendment 2)
- Root cause of the failed live run: Gemini returns `content` as a list of parts and the backend did `str(content)`. `normalise_content` keeps only the text of `type: text` parts (extras and signatures dropped before logs and recordings); `read_usage` takes `usage_metadata` only when valid (0 to 10^9); `LLMClient` totals tokens, replay adds none; `fairrent ask` prints a one-line run summary on every exit path. `temperature` is no longer sent to Gemini (ignored by the model, the library warns). Token limits are still not enforced. The failed run's recording was deleted (untracked, carried a signature).

## 2026-12-22: first live run FAILED (stopped, not patched)
- Loaded NSW 2026-11 into `fairrent_dev`: 24,364 rows read, 23,722 loaded (not loaded: dwelling=1, rent=31, unknown_bedrooms=69, unknown_dwelling=521, unknown_rent=20).
- `fairrent ask "2-bed unit in postcode 2300, asking $520/week" --live --synthetic`: two Gemini calls (`gemini-3.5-flash-lite`, both HTTP 200, about 5 s in total, 8.2 s wall), then `error: the request could not be read`. That message comes from `understand_request` (graph.py:131): both replies failed to parse as a JSON object. No facts, draft, verdict or approval were reached; tokens are not tracked. Cause not yet identified (the reply shape of the live LangChain path is unverified). A LangChain warning says the model ignores `temperature`.

## 2026-12-22: first migrate run
- `fairrent migrate --admin-user postgres` against `fairrent_dev_pg`: applied 001_roles_and_schemas, 002_rent_tables, 003_nsw_dwelling_code_raw; passwords set for the three roles. Then pg_hba in the container: postgres stays trust, all other users scram-sha-256.

## 2026-12-22: doctor failure classes, PostGIS dev container, `fairrent migrate` (DECISION K10, ADR-0013)
- Doctor said "cannot reach the server" for all roles while the container ran. Diagnosed with docker exec: only the `postgres` role existed, `fairrent_dev` was empty, so the real cause was "role missing". psycopg gives no SQLSTATE for connection-time failures, so the classifier (`dbconfig.classify_error`, shared with migrate) uses SQLSTATE when present and fixed phrases otherwise: server unreachable, authentication failed, role missing, database missing, TLS mismatch, reason not recognised. Raw text never printed.
- Dev container recreated from `postgis/postgis:18-3.6` pinned by digest (amd64 only, runs under emulation on this arm64 Mac), 127.0.0.1:55432 only, volume recreated. It starts with trust auth for every host connection.
- `fairrent migrate --admin-user NAME [--ask-admin-password]` (advisor option B, chosen by the user): no admin password setting, loopback only, redirect variables and PGOPTIONS refused, passwords checked before connecting, superuser required, try-lock, output without values. `dbconfig` split into one shared base and TLS rule plus `admin_args`.

## 2026-12-22: TLS off only on literal loopback (DECISION K9, ADR-0012)
- Doctor showed the config refusing sslmode=disable for a local Docker Postgres. User proposed disable/prefer on loopback; decision-advisor recommended B (disable only, pin hostaddr to the literal IP, refuse PGHOSTADDR/PGSERVICE/PGSERVICEFILE, exact host match); user chose B. `dbconfig.connection_args` implements it; doctor prints the TLS-off line. Not closed: a plain forward from loopback to a remote DB, and the PG* redirect for an unset mode on a local host.

## 2026-12-21: `fairrent doctor` (DECISION K8)
- Auto mode blocked an ad-hoc script that imported the loader to inspect the file; the user confirmed that was right and asked for `fairrent doctor` instead, plus a CLAUDE.md gotcha. The command prints per-key status (absent/empty/ok/too short), the file mode/owner check and per-role Postgres reachability, never values. Tests on fake files and a fake connection.

## 2026-12-21: Settings loader for the env file (DECISION K7, ADR-0011)
- The live run (step 2) found that nothing loaded the env file. Decision-advisor brief approved by the user (option A). `envfile.py`: allowlist, real environment wins, O_NOFOLLOW, regular file, owner, mode 0600, 64 KiB, strict UTF-8, line-number-only errors, returns a merged mapping and never changes the process environment; `cli.main` sets `args.env`. 801 tests pass.

## 2026-12-21: Verdict fixed in code (DECISION K6, ADR-0007 Amendment 1)
- `rules.verdict_field` builds `{direction, figure, sentence}`; the draft prompt tells the writer to copy it; `draft_problems` rejects a missing Verdict section, a different figure, any other direction word, or a verdict when none is possible. Tests: flipped direction, wrong figure, extra direction word, no-verdict claim; mutation-checked (direction check and figure check each caught).
- 2026-12-22 K2/K16/K17: ABS fetch (fixed_url, shapefile_zip, per-source cap, pinned sha256), geo loader, migrations 004/005 + geo/postgis_setup.sql, suburb names, pooling, nearby_areas, reload (AC-76). Reviewed twice; fixes: border-suburb fallback, state from suburbs, sliver accounting. Live 2300 re-run lists nearby cheaper areas.

## 2026-12-24: Public mode task 8, the container and its load test (ADR-0025, ADR-0026 amendment 1)
- `Dockerfile` (digest-pinned bases, non-root), `supervise.py`, `hardening.py`, `scripts/load_test.py`. Hourly ceilings: 120 runs, 10,000 run requests; 64 connections to the API. Hosted role passwords go as plain text only over verify-full TLS.
- Load test (arm64, sampled): 1 GiB peaks 748 MiB at 150 visitors; 512 MiB is full at 60 and OOM-killed at 150. 1 GB recommended.
- Found only in the container: `sslrootcert=system` fails to verify with psycopg-binary's OpenSSL (the image names the Debian CA file); the data-tool process was readable by the web server's user until it protected itself before its imports.
- Reviews: spec, security, architecture, data; second round security and data, clean. Known limits: start-up window of the data-tool process, one user for all processes; no frontend cap on requests in flight (set at deploy).

## 2026-12-24: Public mode tasks 9 and 10 (ADR-0025, ADR-0026)
- Task 9 (run by the user): `hosted-setup` applied `001_baseline` to Neon and set the three role passwords; rent data copied (839,996 bond rows, 272 MB); public mode run locally against Neon reached approval in 5 s.
- Task 10: `.github/workflows/deploy.yml` (by hand, `production` approval, pinned actions and flyctl, one machine, image rollback) and `docs/runbooks/deploy.md`. Not run. No automatic alerts.
- Review finding left open for the owner: with `gh` signed in as the owner on a machine with agents, the approval gate does not stop an agent.

## 2026-12-24: Fly refused `syd` (ADR-0025)
- First deploy: the image built on amd64 (252 MB) and pushed; creating the machine failed, "Region syd is deprecated". `fly platform regions` lists no `syd`; status page shows no notice.
- Advisor: move app and database to Singapore after one check (medium). User chose to wait with a deadline (2026-12-26), then Singapore. Overridden: timing only.
- Web (AC-141): a host error page now counts as waking, and after a minute the page shows the recorded example built into it. Files: api.ts, RecordedExample.tsx, RentCheckForm.tsx, RunView.tsx.

## 2026-12-24: The public demo moves to Singapore (ADR-0027)
- Fly's 2027 Region Consolidation closes SYD (changelog, 2026-12-10). Advisor: app and database to Singapore (medium). User: the same, now; not overridden.
- Changed: fly.toml `sin`, privacy note, SPEC AC-134/138/140, runbook (Neon project steps), ADR-0027. Agents are also denied `gh api` and `gh run rerun`.
- Not done yet: the Singapore Neon project, its setup and data copy (user), the test, and the deploy.

## 2026-12-24: First deploy
- https://fairrent.fly.dev: workflow run for 320e86e succeeded after the move to Singapore (ADR-0027). Outside check by GET only: pages 200, redirect and security headers in place.

## 2026-12-25: Fixes from the first live check
- A second tab is offered the running check (AC-142; the run id goes only to its owner's cookie). The public wait no longer claims a draft is written or checked (AC-143). The report page lines up with the header (AC-144).

## 2026-12-25: Second deploy
- `14ac862` deployed by the user; pages and /healthz answer. README: live demo link and how it differs.

## 2026-12-25: Content rewrite, one reader per page
- About for a reader with a minute, landing "Under the hood" with data figures (`fairrent coverage`, committed `coverage.json`), README for an engineer with detail in docs/RUNNING.md (AC-119, AC-145, AC-146). Why: the words read like internal notes.

## 2026-12-25: Rollback drill
- Run by the user. The first try failed on an image given without the `registry.fly.io/` prefix; the runbook now says so. Timings not recorded.

## 2026-12-25: Third deploy, content rewrite
- `d56e63b` pushed, CI green, deployed by the user. By GET only: pages and /healthz 200, /nope 404, landing and About show the new copy.

## 2026-12-25: README polish
- Wide hero picture: the approved 2300 report redrawn in the web app from its recorded figures (browser answers stubbed; no model or database). Eval table moved to docs/RUNNING.md; README keeps one line written by `scripts/results.py` (AC-146). Repo homepage set.

## 2026-12-25: Evals shown by category
- README table by category (AC-147), live line only from a real live run, history table shorter. Why: one pass count did not say what is tested, and replay latency "0.0s" read as a measurement.

## 2026-12-25: Live eval run
- Run by the user (gemini-3.5-flash-lite, free tier, made-up data): 34/34, 15 skipped, 50 calls, 25,172 tokens, 2.8 s model time per task. Recordings re-made by it.

# FairRent

AI agent: renter gives area, bedrooms, dwelling type, asking weekly rent -> rental data via MCP -> "is this rent fair?" report -> human approval.
Repo, directory and package are all `fairrent` (renamed from CompSight, K24).
Stack: Python 3.12, uv, LangGraph, FastAPI, Postgres (psycopg), FastMCP, Langfuse. Next.js (App Router, strict TypeScript, pnpm) in web/.

## Start of every task
Read docs/PROJECT_MEMORY.md at the start of every task. Spec: docs/SPEC.md. ADRs: docs/adr/.

## Commands
- `uv sync` install deps
- `uv run pytest -q` tests
- `uv run ruff format . && uv run ruff check --fix .` format and lint
- `uv run mypy src` types
- `pnpm --dir web install` then `pnpm --dir web check` frontend lint, types, tests, token-in-build search; `pnpm --dir web tokens` regenerates the theme from DESIGN.md
- `uv run fairrent serve` API on 127.0.0.1 only (ADR-0017); never `fastapi dev`, which cannot read the settings

## Conventions
- Spec first: change docs/SPEC.md, then tests, then code.
- Failing test before implementation. No network in tests; mock HTTP.
- Typed everywhere (mypy strict). SQL is parameterised, never f-strings.
- MCP tools: validate inputs, return structured errors, never print to stdout (stdio transport).
- Every tool result states `basis` (record|median). Never present a percentile from median-only data. Indicative ranges must be labelled as median-based and come from data, never from a fixed percentage.
- Agent graph pauses for human approval before any report is final. Never bypass.
- Public demo mode (SPEC 15, ADR-0025): no model and no model key, form input only; local mode is unchanged. Nothing is deployed without my say-so.
- Secrets only in .env (gitignored). Never log or echo them (incl. GEMINI_API_KEY).
- LLM calls only via agent/llm.py (ADR-0007). LLM never computes numbers; maths is SQL/Python. Free-tier model = synthetic input only.

## Workflow
- After finishing any feature, and before /compact, run save-memory.
- If I correct you on the same thing twice, suggest running retro.
- Commit via /review-commit (checks, reviewers, then commit and save-memory).
- Fix real findings; skip style nitpicks.
- When I state a decision, write it to docs/PROJECT_MEMORY.md "Decisions made" in that turn, before other work, and fix any doc that says otherwise. Never leave a decided item under Open questions.

## Critical decisions
Stop and run the decision-advisor agent before acting when:
- spec and code disagree
- a change touches security, sandboxing, auth, secrets or permissions
- a change alters a tool contract, data schema or the agent graph
- a change contradicts an accepted ADR
- something is irreversible
Show me the brief and wait for my choice, then run record-decision.
Not for style, naming or routine refactors.

## Gotchas
- Never edit a migration that has run anywhere; add a new one.
- Stop hook fails on any pytest failure, including exit 5 (no tests collected).
- The Bash guard blocks any command whose text contains the dot-env string, even in a heredoc or commit message. Write "the env file" or use the Edit tool.
- Read(./.env.*) is denied, which also blocks .env.example. Ask me for its contents; do not read it another way.
- Never read the env file by any path, including importing envfile or its helpers in ad-hoc scripts: that bypasses the guard. Run `fairrent doctor` (user runs it, pastes output) to diagnose settings.
- Never suggest `uv run --env-file`: it loads every key in the env file and bypasses the ADR-0011 allowlist. A command that needs a key starts `read -rs GEMINI_API_KEY && export GEMINI_API_KEY`.
- Never run the built-in /ship: it pushes and opens a PR, bypassing the git push ask rule.
- Hooks live in .claude/settings.json; put must-always rules there, not here.
- Rental data is public but messy and licences verified 2026-12-21 (see ADR-0006); any new source loads only after I confirm its licence.

## Pointers
- docs/PROJECT_MEMORY.md: status, decisions, open questions, next steps
- docs/adr/: decisions (0001 format, 0002 memory + decision workflow)
- BUILD_LOG.md: change and decision log
- .claude/skills/, .claude/agents/: workflows and reviewers

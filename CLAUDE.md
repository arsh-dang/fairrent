# FairRent

AI agent: renter gives area, bedrooms, dwelling type, asking weekly rent -> rental data via MCP -> "is this rent fair?" report -> human approval.
Repo dir is still `compsight`; package is `fairrent`.
Stack: Python 3.12, uv, LangGraph, FastAPI, Postgres (psycopg), FastMCP, Langfuse. Next.js later.

## Start of every task
Read docs/PROJECT_MEMORY.md at the start of every task. Spec: docs/SPEC.md. ADRs: docs/adr/.

## Commands
- `uv sync` install deps
- `uv run pytest -q` tests
- `uv run ruff format . && uv run ruff check --fix .` format and lint
- `uv run mypy src` types
- `uv run fastapi dev src/fairrent/api.py` API (once it exists)

## Conventions
- Spec first: change docs/SPEC.md, then tests, then code.
- Failing test before implementation. No network in tests; mock HTTP.
- Typed everywhere (mypy strict). SQL is parameterised, never f-strings.
- MCP tools: validate inputs, return structured errors, never print to stdout (stdio transport).
- Every tool result states `basis` (record|median). Never present a percentile from median-only data. Indicative ranges must be labelled as median-based and come from data, never from a fixed percentage.
- Agent graph pauses for human approval before any report is final. Never bypass.
- Secrets only in .env (gitignored). Never log or echo them (incl. GEMINI_API_KEY).
- LLM calls only via agent/llm.py (ADR-0007). LLM never computes numbers; maths is SQL/Python. Free-tier model = synthetic input only.

## Workflow
- After finishing any feature, and before /compact, run save-memory.
- If I correct you on the same thing twice, suggest running retro.
- After finishing a feature, run spec-reviewer, security-reviewer, architecture-reviewer, and data-reviewer when SQL or data changed, before committing.
- Fix real findings; skip style nitpicks.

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
- Stop hook runs pytest; exit code 5 (no tests collected) is treated as pass.
- Read(./.env.*) is denied, which also blocks .env.example. Ask me for its contents; do not read it another way.
- Hooks live in .claude/settings.json; put must-always rules there, not here.
- Rental data is public but messy and licences verified 2026-12-21 (see ADR-0006); any new source loads only after I confirm its licence.

## Pointers
- docs/PROJECT_MEMORY.md: status, decisions, open questions, next steps
- docs/adr/: decisions (0001 format, 0002 memory + decision workflow)
- BUILD_LOG.md: change and decision log
- .claude/skills/, .claude/agents/: workflows and reviewers

# FairRent

An AI agent that checks whether an asking weekly rent is fair, and drafts a report a human approves.

Enter a suburb or postcode, bedrooms, dwelling type and asking weekly rent. A LangGraph agent gathers recent rental data through a custom MCP server, compares the asking rent with similar rentals nearby, and drafts a report: where the rent sits, a fair range where the data supports one, nearby cheaper areas and negotiation points. A human approves before it is final.

Formerly named CompSight (sales comparables). The repository directory is still `compsight`.

**Stack:** Python, uv, LangGraph, FastAPI, Postgres, FastMCP, Langfuse, Next.js (later).

**Status:** design only. See `docs/SPEC.md`, `docs/ARCHITECTURE.md` and `docs/PROJECT_MEMORY.md`.

## Data (v1, licences to be verified before loading)

| State | Source | Basis | Start region |
|---|---|---|---|
| NSW | Fair Trading rental bond lodgements | record, by postcode | Newcastle, Lake Macquarie |
| VIC | Homes Victoria Rental Report | moving annual median | Greater Geelong |

Medians cannot give a percentile or spread, so reports for median data omit them and say why. Licence terms are stated by the project owner and not yet verified (ADR-0006). Raw data files are never committed. Reports are general information, not advice.

## Eval results

<!-- run-agent-evals updates this table -->
| Date | Task | Result | Notes |
|------|------|--------|-------|

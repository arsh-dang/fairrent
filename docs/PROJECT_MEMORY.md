# Project Memory

Newest entries first within each section. Keep under 150 lines. Updated by the save-memory skill.

## Current status
- 2026-12-20: Harness only. No feature code. Tooling, hooks, skills, agents, ADRs 0001-0002 in place.

## Decisions made
- 2026-12-20: [ADR-0002](adr/0002-memory-and-decision-workflow.md): memory doc + hooks for context; Opus advisor for critical calls, Sonnet elsewhere; human decides.
- 2026-12-20: [ADR-0001](adr/0001-record-architecture-decisions.md): record decisions as Nygard ADRs.

## Open questions
- docs/SPEC.md and docs/ARCHITECTURE.md do not exist yet. Agents and add-mcp-tool expect them.
- Sales data source: which public dataset, licence, update cadence?
- Package layout: add-mcp-tool skill assumes `src/<pkg>/tools/`; confirm `src/compsight/`.
- Langfuse: cloud or self-hosted?

## Next steps
1. Write docs/SPEC.md (inputs, tool contracts, graph nodes, approval step).
2. Write docs/ARCHITECTURE.md codemap.
3. Postgres schema + load-dataset on a first sample file.
4. First MCP tool via add-mcp-tool.

## Gotchas learned
- 2026-12-20: Stop hook pytest exits 5 with no tests; hook maps that to pass.
- 2026-12-20: Deny rule Read(./.env.*) also matches .env.example.

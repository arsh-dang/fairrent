---
name: add-mcp-tool
description: Add or change a FairRent MCP tool (rent_stats, compare_rent, nearby_areas or a new one) w/ input validation, docstring, spec entry, registration, pytest test. Use when asked to add or expose a tool.
---
A new or changed tool contract is a critical decision: run decision-advisor first.

1. Read docs/ARCHITECTURE.md codemap + an existing tool in src/fairrent/mcp/tools/ = pattern.
2. docs/SPEC.md §5 first: tool name, inputs, output shape, error codes. Spec → code.
3. Failing test first: tests/test_<name>.py. Run, confirm fail. Synthetic fixtures only; no network, no real data files.
4. Impl src/fairrent/mcp/tools/<name>.py. Docstring: purpose, when to use, inputs, output shape.
   - Validate inputs (pydantic). Rent 50..5000, bedrooms 0..6, limits capped.
   - Tool is thin: resolve area via adapters/registry.py, call the adapter. Never build SQL or import a state's table here.
   - Result must carry the common envelope: basis, period, source, licence, matched. Record-only fields null + null_reason for median basis. Never estimate.
   - Errors via errors.py; never raise out of tool. Ambiguity = AMBIGUOUS_AREA with candidates.
   - DB via src/fairrent/db.py, SELECT-only role, parameterised SQL.
   - stdio: no print() to stdout, log to stderr. Never log DATABASE_URL or secrets, or put them in errors.
5. Register in src/fairrent/mcp/server.py (`mcp.tool(<name>)`) + extend tests/test_server.py.
6. Run `uv run ruff check . && uv run mypy src && uv run pytest -q`. Show output as evidence.
7. New dependency, transport or contract change → check docs/adr/, draft ADR via write-adr.
8. Run spec-reviewer and security-reviewer (data-reviewer if SQL) before any commit or push.

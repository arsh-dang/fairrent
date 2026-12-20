---
name: add-mcp-tool
description: Add new FastMCP tool to the CompSight sales-data MCP server w/ input validation, docstring, spec entry, registration, pytest test. Use when asked to add or expose new tool.
---
A new or changed tool contract is a critical decision: run decision-advisor first.

1. Read docs/ARCHITECTURE.md codemap + an existing tool in src/compsight/mcp/tools/ = pattern.
2. docs/SPEC.md first: tool name, inputs, output shape, error codes. Spec → code.
3. Failing test first: tests/test_<name>.py. Run, confirm fail. No network or live source in tests; mock HTTP with respx, use a test Postgres or fixtures.
4. Impl src/compsight/mcp/tools/<name>.py. Docstring: purpose, when to use, inputs, output shape.
   - Validate inputs (pydantic). AU suburb/postcode/state checked. Cap result limits.
   - Errors via errors.py; never raise bare exceptions out of tool.
   - DB access via src/compsight/db.py; parameterised SQL only. Tool never builds SQL strings or imports httpx.
   - Read-only DB role for tools. No write tools without an ADR.
   - stdio: no print() to stdout, log to stderr. Never log DATABASE_URL or secrets, or put them in errors.
5. Register in src/compsight/mcp/server.py (`mcp.tool(<name>)`) + extend tests/test_server.py.
6. Run `uv run ruff check . && uv run mypy src && uv run pytest -q`. Show output as evidence.
7. New dependency or transport change → check docs/adr/ first, draft new ADR via write-adr.
8. Run spec-reviewer and security-reviewer (data-reviewer if SQL) before any commit or push.

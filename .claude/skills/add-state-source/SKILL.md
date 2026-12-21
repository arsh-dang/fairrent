---
name: add-state-source
description: Scaffold a new state's rental data source for FairRent: adapter, loader, fixtures, contract tests, docs. Use when asked to add a state or a new rental dataset.
---
Adding a source touches data schema and licence: run decision-advisor first, then write-adr. Do not load real data until the user has verified the licence on the official page and pasted the terms.

1. Gather facts (from the user or the official data dictionary, never guessed): licence and attribution text, format, cadence, granularity (postcode, suburb, LGA, group), basis (record or median), fields, bedroom and dwelling-type categories, suppression rules, coverage region. Mark anything unverified.
2. docs/SPEC.md first: add the adapter to the §6 table, any new table to §9, new eval tasks to §10 (at least 3: happy, thin or suppressed, ambiguous area). Update ARCHITECTURE.md codemap.
3. Synthetic fixtures in tests/fixtures/<state>/: about 30 rows covering normal, duplicate, bad date, bad rent, unknown category, suppressed, boundary n (7, 8, 19, 20). No real rows.
4. Tests first:
   - Adapter contract suite (tests/test_adapter_contract.py) parametrised to include the new adapter: envelope fields present; record-only fields null with reason for median basis; percentile only if record and n >= 20; AMBIGUOUS_AREA candidates; OUT_OF_COVERAGE; never raises.
   - Loader tests: clean function, idempotent reload, row counts add up.
   Run, confirm fail.
5. Implement:
   - src/fairrent/adapters/<state_source>.py implementing RentAdapter; register in adapters/registry.py.
   - src/fairrent/loaders/<state_source>.py (write role, parameterised SQL, stores source + licence).
   - Area data (adjacency, suburb to postcode) comes from the ABS-built tables (ADR-0014); a new state needs its own boundary source and a decision.
   - Migration for the new table; tools role gets SELECT only.
6. Do not edit the three MCP tool contracts. If the new basis or granularity needs a contract change, stop and run decision-advisor.
7. Write the ADR (write-adr): licence status, basis, granularity, downsides. Update the source table in ADR-0006 or supersede it.
8. Run `uv run ruff check . && uv run mypy src && uv run pytest -q`; show output.
9. Run spec-reviewer, security-reviewer, architecture-reviewer and data-reviewer; then save-memory.

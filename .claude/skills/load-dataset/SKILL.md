---
name: load-dataset
description: Import and clean one rental data file (CSV/XLSX) into Postgres via its source loader, with tests. Use when asked to load or ingest a rental data file. For a brand-new state use add-state-source first.
---
Gate: the user must have verified the source's licence on the official page, recorded in ADR-0006 and in config/sources.toml (the loader refuses without it). If not, STOP and ask. Schema in docs/SPEC.md §9; if the file disagrees with it, that is a schema decision: run decision-advisor.

1. Inspect the file: encoding, delimiter, headers, row count, sample rows, official data dictionary. Never load blind.
2. Tests first (tests/test_load_<source>.py) using a small synthetic fixture with known bad rows. Run, confirm fail.
3. Clean in a pure function, separate from DB code:
   - Dates: explicit format, to ISO date or period end; reject unparseable. Month and quarter boundaries.
   - Rent: to integer AUD per week. Detect monthly vs weekly and bond amounts; reject zero, negative, outliers (log them).
   - Bedrooms, dwelling type: map source labels to the normalised sets (house|unit|other). Unknown labels rejected and counted.
   - Medians: keep suppressed flags; never turn a suppressed value into 0 or NULL silently.
   - Keep only fields in the schema. No personal or address-level data.
   - Dedupe on row hash (records) or unique key (medians). Log counts of dropped and rejected rows with reasons.
4. Load via psycopg with the loader's write role: parameterised SQL, one transaction, idempotent (unique constraint + `ON CONFLICT DO NOTHING`). Store `source`, `licence`, `source_file`. DATABASE_URL never logged.
5. Verify: rows in = loaded + dropped + rejected; sample query; no duplicate keys.
6. Run `uv run ruff check . && uv run mypy src && uv run pytest -q`; show output.
7. Run data-reviewer agent. Raw files stay gitignored (data/raw/).

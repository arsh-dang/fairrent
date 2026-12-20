---
name: load-dataset
description: Import and clean a sales data file (CSV/XLSX/JSON) into Postgres, with tests. Use when asked to load or ingest property sales data.
---
Needs the sales table schema in docs/SPEC.md. If it is missing or disagrees with the file, STOP: that is a schema decision, run decision-advisor.

1. Inspect the file: encoding, delimiter, headers, row count, sample rows. Never load blind.
2. Tests first (tests/test_load_<name>.py) using a small fixture file with known bad rows. Run, confirm fail.
3. Clean in a pure function, separate from DB code:
   - Dates: parse to ISO date, explicit format, reject unparseable. Note AU day-first (dd/mm/yyyy).
   - Prices: strip $ and commas, to integer dollars; reject zero, negative, non-numeric. Flag non-arm's-length or nominal sales.
   - Address: trim, uppercase/normalise unit and street type, state, 4-digit postcode.
   - Dedupe on (normalised address, sale date, price). Log counts of dropped and rejected rows with reasons.
4. Load via psycopg: parameterised SQL only, one transaction, `COPY` or batched inserts, idempotent (unique constraint + `ON CONFLICT DO NOTHING`). Connection from DATABASE_URL; never log it.
5. Verify: row counts in = loaded + dropped + rejected; sample query; no duplicate keys.
6. Run `uv run ruff check . && uv run mypy src && uv run pytest -q`; show output.
7. Run data-reviewer agent. Do not commit raw data files (data/raw/ is gitignored).

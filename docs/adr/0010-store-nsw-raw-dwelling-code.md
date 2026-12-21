# 10. Store the NSW raw dwelling code; the mapping is re-applied in place

Date: 2026-12-21
Status: Accepted (decision K1, user)

## Context
NSW bond rows carry a dwelling code F/H/T/O. The loader maps it to `dwelling_type` (house|unit|other); T (terrace, townhouse, semi-detached) maps to `house` for now. The raw value could not be recovered from the mapped one (H and T both become `house`), so changing the mapping later would have needed a reload of every month. The user decided to keep the raw value and normalise next to it.

## Decision
- Migration 003 adds `dwelling_code_raw text NOT NULL CHECK (IN ('F','H','T','O'))` and a named CHECK `nsw_bond_dwelling_map` pinning `(dwelling_code_raw, dwelling_type)` to the mapping, so the loader's `DWELLING` dict and the stored data cannot drift: a disagreeing insert fails and the load rolls back. The migration refuses a non-empty table (no real database has rows yet; the raw code cannot be backfilled).
- `row_hash` hashes the RAW code, so a re-map never changes row identity or `dup_seq`.
- A re-map is one numbered migration, applied in one transaction: drop `nsw_bond_dwelling_map`, `UPDATE ... SET dwelling_type = CASE dwelling_code_raw ...`, add the new constraint; the `DWELLING` dict changes in the same commit and a test checks the dict against the constraint. The tools and adapter contract does not change (they query `dwelling_type`).
- Migration 003 is applied before the first real load. A database that already has rows would need a one-off backfill migration (the raw code is gone); the guard fails closed rather than guess.
- Adding a new normalised category (for example `townhouse`) also widens the `dwelling_type` CHECK and the tool enum: that is a contract change and needs its own decision.

## Options considered
- Generated column computed from the raw code: one mapping only in SQL, but changing it needs Postgres 17 `SET EXPRESSION` or a column rebuild and a changed insert. Rejected for now.
- Lookup table joined at query time: a re-map is one row, but the adapter SQL and index change. Rejected.
- Nullable raw column: weakens "every row has a code". Rejected.

## Consequences
Re-mapping is cheap and does not touch identity. The mapping exists in two places (loader dict and SQL pair constraint) guarded by the constraint. The decision-advisor brief recommended this (high confidence).

# 3. Use NSW Valuer General bulk PSI as primary sales source

Date: 2026-12-20
Status: Superseded by ADR-0006 (never Accepted). The product pivoted from sales comparables to rental fairness on 2026-12-20; the PSI sales plan and its licence question are dropped.

## Context
FairRent (then named CompSight, a sales tool) needs address-level sales to find comparables. The Victorian Valuer-General publishes suburb medians only, so it cannot support `comparable_sales`. NSW publishes individual sales as weekly bulk files per LGA, free, history back to 1990. Our fetcher got HTTP 403 from both official pages, so licence and format details come from third-party sources and are unverified. The official NSW page is reported to state CC BY-NC-ND 4.0; some catalogues say CC BY 4.0. PSI has no coordinates, bedrooms or building size.

## Options considered
1. **NSW bulk PSI, Newcastle and Lake Macquarie LGAs.** Address-level, free, weekly. Messy `.DAT` files, licence uncertainty, no geocodes. Smaller region than Sydney, so faster iteration; regional focus.
2. **Victorian medians only.** Clean and likely CC BY, but no individual sales, so two of three tools cannot work.
3. **NSW and Victoria together.** Two parsers and licences; Victoria adds nothing for comparables.
4. **Synthetic data only.** No licence risk, but no real quirks and weak value.
Advisor (decision-advisor, 2026-12-20) recommended option 1 with conditions, medium confidence. The user chose option 1 and changed the region from Sydney to Newcastle and Lake Macquarie. Sydney becomes a future scaling test.

## Decision
We will use NSW bulk PSI for Newcastle and Lake Macquarie, behind a source-adapter interface. Conditions:
- The user confirms the licence terms in a browser and pastes them back before any real data is loaded.
- Raw files are gitignored and never redistributed.
- D records (owner details) are dropped at parse.
- Every row stores `source` and `licence`.
- The README carries a licence note.
- Tests use synthetic fixtures only.

## Consequences
- Core feature is possible with real data. A small region keeps loads and evals fast.
- Real downside: if the licence is confirmed BY-NC-ND, commercial use is barred, and publicly shown reports may count as derivative works. We would have to keep reports private, seek permission, or switch source.
- Downside: no geocodes, so "nearby" means suburb and adjacency only; comps are coarser than a radius search.
- Downside: messy files add loader work and risk of silent cleaning errors; the data-reviewer agent must check the loader.
- Reversible: the adapter makes swapping the source a loader change, not a schema rewrite, but reports already produced keep their original licence line.

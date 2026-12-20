# 6. Rental data sources: per-state adapters behind common MCP tools

Date: 2026-12-20
Status: Accepted (design). Each source stays gated: no data loads until the user verifies its licence on the official page and records it in the table below.
Supersedes: ADR-0003

## Context
The product changed from sales comparables to "is this rent fair?" (project renamed FairRent). States publish rental data in different shapes: NSW Fair Trading publishes record-level rental bond lodgements by postcode; Homes Victoria publishes moving annual median rents by suburb and property type. The user stated licences and cadences; we have not verified them (official government pages returned HTTP 403 to our fetcher earlier). Percentiles and spreads exist only for record data. Bonds are lodged at lease start, so they may not equal advertised asking rents. Victorian "suburbs" may be groupings, and the source may not split by bedrooms (unverified).
decision-advisor (2026-12-20) recommended option A, medium confidence; the user chose A (NSW adapter first). Agreement with the main session: yes. Added by the advisor: define or omit the fair range for medians, check granularity, no cross-basis ranking, frame negotiation points as general information.

## Options considered
1. **Per-state adapters behind three common tools, with a mandatory `basis` field.** Honest about data shape; a new state is one adapter plus loader. Cost: the shared contract has nullable record-only fields.
2. **Separate tools per state or per basis.** Simple types, no nulls, but the agent must know each state's tools, the prompt grows and each new state changes the tool contract.
3. **One normalised table that treats medians as records.** Easiest queries, but silently invents percentiles and spreads from medians. Rejected.
4. **NSW record data only for v1.** Less work, but the basis contract is tested only on one shape; Victoria evals would be synthetic.
5. **Keep sales and add rent.** Keeps earlier work, doubles scope.

## Decision
We will use option 1, building the NSW adapter first.
- Tools: `rent_stats(area, bedrooms, dwelling_type, state?, window_months?, pool_adjacent?)`, `compare_rent(asking, area, bedrooms, dwelling_type, state?, window_months?, pool_adjacent?)`, `nearby_areas(area, state?, max_results?)`. Every result states `basis`, `period`, `source`, `licence`, `matched`.
- Record-only fields are null with a reason for median data. Quartiles, min and max are suppressed below n = 8 so one tenancy is never exposed. Fair range appears only for record data with `n >= 20` (p25..p75).
- No comparison across bases or states. Area ambiguity is a structured error with candidates.
- Skill `add-state-source` scaffolds new adapters.

Source status (user verifies, then updates this table in a new ADR or a dated amendment):
| Source | Stated licence | Basis | Verified by user |
|---|---|---|---|
| NSW Fair Trading rental bond lodgements | CC BY | record, by postcode, monthly | no |
| Homes Victoria Rental Report | CC BY 4.0 | median, quarterly | no |
| Tasmania (later) | CC BY 4.0 | record | no |
| SA Private Rent Report (later) | CC BY | median | no |
| Queensland RTA (later) | unconfirmed | unknown | no |

## Consequences
- The product can run on two real data shapes from the start, and new states are scaffolded.
- Real downside: the common contract is lowest-common-denominator. Median states return nulls, and users in those states get a less informative report (no percentile, no fair range) that must be explained clearly.
- Thresholds `n >= 20` (percentile, fair range) and `n >= 8` (quartiles shown, minimum to draft) are provisional and need review against real data. Windows end at each source's latest loaded month, since publication lags.
- Downside: two loaders, two licence checks, and per-source cleaning that the data-reviewer must check.
- Downside: bond lodgements may not equal asking rents, so "fair" is approximate; the report says so.
- Downside: NSW suburb input needs a suburb-to-postcode map whose source is not yet chosen; coarse postcodes blur suburbs.
- CC BY needs attribution; reports carry a data-source line. If a licence turns out stricter than stated, that source stops loading and the adapter is removed; reports already issued keep their original licence line.
- Reversible: yes, per source. The earlier PSI sales work (SPEC sales tools, ADR-0003) is retired; ADR-0003 stays as history.

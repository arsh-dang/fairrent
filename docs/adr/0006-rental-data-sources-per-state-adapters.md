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
| NSW Fair Trading rental bond lodgements | CC BY 4.0 via the nsw.gov.au site copyright notice | record, by postcode, monthly | yes (2026-12-21) |
| Homes Victoria: DataVic dataset "Rental Report - Quarterly: Moving Annual Rents by Suburb and Town" | CC BY 4.0 | median (moving annual), quarterly | yes (2026-12-21) |
| Tasmania (later) | CC BY 4.0 | record | no |
| SA Private Rent Report (later) | CC BY | median | no |
| Queensland RTA (later) | unconfirmed | unknown | no |

Amendment 2026-12-21 (user verified both licences on official pages):
- NSW: CC BY 4.0 under the nsw.gov.au site copyright notice. Required attribution text: "© State of New South Wales. For current information go to www.nsw.gov.au."
- Victoria: source ONLY from the DataVic dataset named in the table (Homes Victoria, CC BY 4.0, quarterly). Do NOT source from dffh.vic.gov.au; its site copyright is restrictive. Refined 2026-12-21 (ADR-0008, Amendment B): that exact host is a download host only for file URLs returned by the DataVic CKAN listing, never for discovery or scraping. Latest file Jun 2026, updated 10/11/2026, so expect a lag of about 4-5 months. Values are moving annual medians, and report labels must say so.
- Source URLs (given by the user, 2026-12-21; not fetched by us because official pages returned 403 earlier):
  - NSW data: https://www.nsw.gov.au/housing-and-construction/rental-forms-surveys-and-data/rental-bond-data ; licence: https://www.nsw.gov.au/nsw-government/about-website/copyright
  - VIC data: https://discover.data.vic.gov.au/en_AU/dataset/rental-report-quarterly-moving-annual-rents-by-suburb-and-town
- Median-only reports show asking vs median as a percentage and a data-derived indicative range ("Indicative, based on moving annual suburb medians, not individual leases") and never a percentile (ADR-0009).

## Consequences
- The product can run on two real data shapes from the start, and new states are scaffolded.
- Real downside: the common contract is lowest-common-denominator. Median states return nulls, and users in those states get a less informative report (no percentile, no fair range) that must be explained clearly.
- Thresholds `n >= 20` (percentile, fair range) and `n >= 8` (quartiles shown, minimum to draft) are provisional and need review against real data. Windows end at each source's latest loaded month, since publication lags.
- Downside: two loaders, two licence checks, and per-source cleaning that the data-reviewer must check.
- Downside: bond lodgements may not equal asking rents, so "fair" is approximate; the report says so.
- Downside: NSW suburb input needs a suburb-to-postcode map whose source is not yet chosen; coarse postcodes blur suburbs.
- CC BY needs attribution; reports carry a data-source line. If a licence turns out stricter than stated, that source stops loading and the adapter is removed; reports already issued keep their original licence line.
- Reversible: yes, per source. The earlier PSI sales work (SPEC sales tools, ADR-0003) is retired; ADR-0003 stays as history.

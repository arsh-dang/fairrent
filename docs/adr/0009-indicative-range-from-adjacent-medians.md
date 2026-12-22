# 9. Indicative range for median-only data comes from adjacent suburb medians

Date: 2026-12-21
Status: Accepted
Refines: ADR-0006 (median basis reporting). Supersedes the interim 2026-12-21 rule "median +-5%" recorded in the spec, which was never built.

## Context
Victorian data is moving annual suburb medians, not individual leases, so no percentile, spread or fair range exists. An earlier interim rule showed a range of median +-5% and gave a verdict from the same +-5%. The user rejected any fixed percentage (CLAUDE.md: indicative ranges "come from data, never from a fixed percentage"). Three other fixed-percentage items existed: the `band` verdict for median basis and thin record data, the nearby-cheaper `qualifies` rule (5% lower), and the +-5% in eval E9. [The `band` verdict item was restored by Amendment 1.]

decision-advisor (2026-12-21) gave four options; it recommended option B with medium confidence; the user chose B. Overridden: no.

## Decision
- Always show the asking rent against the suburb median as a signed percentage and whole dollars (`asking_vs_median_pct`, `asking_vs_median_aud`).
- `indicative_range` for median basis = the min and max of the moving annual medians for the same dwelling type and bedroom key, the same source period, not suppressed, across the matched suburb and its adjacent suburbs (the static adjacency table, same adapter). Whole dollars; the suburbs used are listed.
- Label, verbatim next to the range: "Indicative, based on moving annual suburb medians, not individual leases".
- If fewer than 2 adjacent suburbs have data, show no range, with a stated reason. Also none when bedrooms or type are unmatched, and never for record basis.
- `band` (the verdict) exists only for record basis with `n >= 20` (IQR). It is null for median basis and for thin record data, so no verdict and no negotiation points come from a fixed percentage. [SUPERSEDED by Amendment 1: the verdict is restored.]
- The percentage is arithmetic on the asking rent and the median; it is shown as a fact, not a verdict.

## Consequences
- [Superseded by Amendment 1] For median basis the report had no verdict; the verdict is restored below.
- The range depends on the adjacency table and on neighbours having data for the same type and period; many suburbs will have no range. Evals E31 (range shown), E32 (fewer than 2 neighbours) and E33 (unmatched category) cover this; E9 now expects no verdict. [E9's no-verdict expectation is superseded by Amendment 1: E9 expects a verdict against the range, or none.]
- [Resolved by Amendment 1] The nearby-cheaper `qualifies` rule (at least 5% lower) was still a fixed percentage; it is replaced.
- Adjacent suburbs can have different markets; the range is wide on purpose and labelled as indicative.
- Reversible: yes; it is a spec and report change, nothing is built yet.

## Amendment 1 (2026-12-21, user decisions E and F): verdict restored, nearby cheaper without a percentage
The first version of this ADR went further than the user chose: it removed the median-basis verdict. The user restored it, derived from data, and settled the nearby-cheaper rule. Nothing above is deleted; the superseded lines are marked.
- **Median basis (VIC):** the verdict (`band`) is `below`, `within` or `above` the indicative range (the min-max of same-property-type medians across the suburb and its adjacent suburbs; inclusive at both ends). Asking vs the suburb median is always shown as a percentage. With fewer than 2 adjacent suburbs having data there is no range and therefore no verdict, only the labelled percentage.
- **Record basis (NSW, n >= 20):** the verdict comes from the asking rent against the observed quartiles of the matching leases (its percentile position) (below p25, within p25..p75, above p75), unchanged from before apart from the renamed value (`near` is now `within`).
- **Nearby cheaper:** a neighbour is cheaper when its same-property-type median is below the target suburb's median. Sorted cheapest first, with the dollar difference. No percentage threshold; the 5% `qualifies` rule is removed.
- **Negotiation points:** still only when the verdict is `above`, derived from the numbers only.
- **Consequence:** every verdict and every comparison now comes from data; no fixed percentage remains in the spec. New evals E34 (below), E35 (within), E36 (above); E32 is the no-verdict case. The range is wide on purpose, so `within` is common; that is accepted.
- Contract additions (SPEC 5.3): `band` values `below|within|above` (`near` renamed `within`); `band_basis` = `quartiles` (record basis) or `adjacent_range` (median basis); `nearby_summary.cheaper` and `difference_aud`; `difference_pct` and `qualifies` are removed.
- The 25/75 percentile cut points for record basis are the observed quartiles already used for the fair range, not a fixed percentage of the rent.

## Amended by ADR-0023

Safety-warning thresholds (under the 5th percentile; under 60% of the indicative range's low end; under half the median with no verdict) decide whether a warning is shown, never a range or a band. ([ADR-0023](0023-unusually-low-verdict-and-code-written-explanation.md))

## Amendment 2 (2026-12-22, user)

When the asking rent equals the median, the report says "the same as the median" instead of "$0 (0.0%) equal to the median" (SPEC AC-113). The tool fields `asking_vs_median_aud` and `_pct` are unchanged.

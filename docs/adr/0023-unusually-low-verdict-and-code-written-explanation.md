# 23. "Unusually low" warning and code-written explanation

Date: 2026-12-22

## Status

Accepted. Amends [ADR-0005](0005-human-approval-placement.md), [ADR-0007](0007-provider-agnostic-llm-layer.md) and [ADR-0009](0009-indicative-range-from-adjacent-medians.md).

## Context

A live run showed a $500 rent for a 3-bedroom house in postcode 2000 (median $1,425, 2nd
percentile) under a green "Below typical" badge, which reads as good news for what is more likely
a room, an error or a scam. The same report's "What this means", written by the model, said the
asking rent "is drawn from 232 records". The draft check passed it: every number was in the facts.

## Decision

- The band stays `below`. The report's verdict is `unusually_low` when the percentile as shown is
  under 5 (record data) or the asking rent is under 60% of the indicative range's low end (median
  data). The badge is amber and a fixed scam caveat comes first. With no verdict and a rent under
  half the median, the caveat appears without a badge.
- The 60% and 50% figures are safety-warning thresholds. They amend the rule that no fixed
  percentage decides what is fair (ADR-0009): they never set a range or a verdict band, only
  whether a warning is shown.
- Code writes "What this means". The model writes only negotiation points and may state no figure.
  With no points to write it is not called, and the draft cannot be revised.

## Consequences

- Most reports (every one that is not above the range) use no drafting call and offer Approve or
  Reject only.
- A typed-form check below or within the range makes no model call at all.
- Tight markets may warn on rents that are not far from the median. Thin data under 8 records
  still gives no report, so no warning.
- A model that keeps writing figures fails the draft check, and after two tries the run ends
  (or, on a redraft, keeps the old draft, ADR-0022).
- Every drafting recording is stale and must be recorded again.

## Amendment 1 (2026-12-22, user)

The live re-record showed points the check could not verify ("comparable properties nearby at lower rates") and refused harmless ones ("after six months"). Decided:

- A number word is allowed only directly before bedroom(s), week(s), month(s) or year(s).
- With no cheaper nearby area in the facts, a point may not mention cheaper, nearby or other suburbs or areas. With them, only "the cheaper areas listed above", naming none. The drafting prompt says so, which makes earlier drafting recordings stale.

Limit: this is a word list, not a proof. A suburb name that is not in the facts, with no such word beside it, passes; the human approval step remains the guard.

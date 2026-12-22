# 24. v1 covers all of New South Wales
Date: 2026-12-22
Status: Accepted (user)

## Context
The spec limited v1 to Newcastle, Lake Macquarie and Greater Geelong. The code never enforced it: the NSW data is every rental bond lodgement in the state, and any postcode with rows is answered (a live run at 2000 worked). The not-covered message named Newcastle.

## Options considered
- Restrict the code to the named regions: needs a maintained postcode list and turns away checks the data can answer.
- Widen the scope to what the data holds.

## Decision
We will scope v1 as "NSW (all postcodes with data); Victoria pending adapter". Coverage stays data-derived (SPEC 5.6). The not-covered message says "This version covers New South Wales."

## Consequences
- Good: spec, code and message agree.
- Good: nearby areas work statewide. Checked 2026-12-22: 605 of the 611 postcodes in the NSW bond files have an ABS postal-area outline; the other six hold 17 of 877,343 rows and get no nearby areas.
- Bad: only the Newcastle area and Sydney 2000 have been run by hand.
- Bad: some postcodes have few records and end as "not enough data".
- Reversible: yes, an explicit coverage list in the adapter would restrict it.

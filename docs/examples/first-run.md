# First live run (2026-12-22)

A real run, not a recording: `fairrent ask "2-bed unit in postcode 2300, asking $520/week" --live --synthetic --approver arsh`.
Model `gemini-3.5-flash-lite` (free tier, synthetic input only). Data: NSW rental bond lodgements, **one month loaded** (2026-11, 23,722 rows) into the local dev database, read through the MCP data server.

| | |
|---|---|
| Outcome | approved through the CLI by `arsh` (the approval answer was piped in), exit 0 |
| LLM calls | 2 (both live): parse the request, write the draft |
| Tokens (as reported by the provider) | in 871, out 193, total 1064 |
| Time | 13.5 s wall (includes five data-server child starts, one per tool call) |
| Basis | `record` (individual bond lodgements), 16 matching records over a widened 24-month window, so no percentile, range or verdict |

How it got here: the first two attempts failed and are logged in `BUILD_LOG.md` (a list-of-parts reply stringified; then the model refused a statement-form request). Both were fixed in code (K11, K12), not worked around.

## Final report (as printed)

## Subject
2-bedroom unit, postcode 2300, NSW

## Verdict
No verdict is possible because n<20. The asking rent is $190 (26.8%) below the median.

## Where this rent sits
The median rent is $710. The asking rent is $190 (26.8%) below the median. The basis is NSW rental bond lodgements (individual records).

## Fair range
Fair range is not available.

## Nearby cheaper areas
There are none.

## Caveats
- Based on rental bond lodgements for postcode 2300 (NSW), not advertised asking rents; the two can differ.
- The window is the 24 months ending 2026-11-01.
- Thin  only 16 matching records, so no percentile, range or verdict is given.
- Nearby areas are not compared: this figure covers a widened or pooled window, and the neighbours' medians cover the first-pass window.
- only 1 of 24 months in the window have matching records
- pool_adjacent ignored: no adjacency data has been supplied
- General information, not advice.

## Data sources
- Source: nsw_bonds; licence: CC BY 4.0.
- Period: 2024-12-01 to 2026-11-30; latest data month: 2026-11-01.

*Approved by arsh on 2026-12-21.*

## What is wrong with this output (not fixed here)

- The approval stamp says 2026-12-21; the run was on 2026-12-22 local time. The stamp looks like a UTC date.
- Caveat wording: "Thin  only 16 matching records" has a double space and a missing word; "only 1 of 24 months in the window have matching records" is ungrammatical and shows the data gap (only one month is loaded); "pool_adjacent ignored" exposes an internal name, and the cause (no adjacency data) is the K2 work.
- The Verdict section says "n<20" (jargon) and the sentence repeats the Where-this-rent-sits line.
- Nearby areas: none, because nothing nearby was compared (no adjacency table yet).
- The CLI prints the draft twice (before the decision and again with the approval stamp), and does not print the facts JSON the draft was checked against.

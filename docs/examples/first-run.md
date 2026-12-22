# Live runs of synthetic requests, latest first

Newest first: the web app report, then with geography loaded, then with 24 months of data, then the first run. The last section is history, kept unchanged.

## Latest: web app, approved report (2026-12-23)

A different request from the sections below: **2-bed unit, postcode 2300, asking $900 a week** (made up). Live free-tier model, real NSW bond lodgements, run and approved in the web app. The text below is copied by hand from the [approved page](../screenshots/live-report-2300.png). Code writes every figure and "What this means"; the model wrote only the negotiation points, shown here as rewritten after one "Request changes" asking it not to assume things about the renter. Two of these points had faults the draft check now refuses: a "wider trend" the data cannot show, and the change request echoed into the advice (SPEC AC-122, AC-123).

> **2-bedroom unit, postcode 2300, NSW**
>
> Above typical. Approved by arsh on 2026-12-23 04:23 IST.
>
> The asking rent of $900 is above the typical range of recent leases; it is $160 (21.6%) above the median.
>
> | Asking rent | Median | Recent leases | Percentile | Typical range |
> |---|---|---|---|---|
> | $900 | $740 | 179 | 84th | $625 to $850 |
>
> Based on NSW rental bond lodgements (individual records)
>
> **Cheaper areas nearby**
>
> - 2303 (includes Hamilton, Hamilton South and others): median $588, $152 below 2300's median
> - 2291 (includes Merewether, Merewether Heights and others): median $640, $100 below 2300's median
>
> **What this means**
>
> This rent is higher than what similar homes here have been going for. You have grounds to ask for less.
>
> **Negotiation points**
>
> - Highlight that the price sits above the recent local lease figures, and ask the agent if there is room to align with the wider trend.
> - Point out the alternative options found in the cheaper areas listed above to support a discussion on a more flexible price.
> - Offer a longer lease term as an incentive for a reduction, without making assumptions about move-in dates.
>
> **Keep in mind**
>
> - Based on rental bond lodgements for postcode 2300 (NSW), not advertised asking rents; the two can differ.
> - Covers leases lodged in the 6 months to Nov 2026.
> - General information, not advice.
>
> © State of New South Wales. For current information go to www.nsw.gov.au.
> Source: Australian Bureau of Statistics
> Licence: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Figures are calculated from this data.
> Period: Jun 2026 – Nov 2026; latest data month: Nov 2026.

## Before: geography loaded (2026-12-22, fourth live run of the $520 request)

Same command, same data (179 leases), after the ABS boundaries were loaded (K16: 7,486 NSW and VIC suburbs, 7,579 suburb-to-postcode overlaps, 7,112 adjacent-postcode pairs). Nothing in the numbers changed; what changed is that nearby areas now exist.

| | Before K2 | After K2 |
|---|---|---|
| Nearby cheaper areas | "There are none" (no adjacency data, so nothing was compared) | 2303 (median $588, cheaper by $152) and 2291 (median $640, cheaper by $100), from the adjacency table |
| Everything else | median $740, percentile 5, fair range $625 to $850, verdict below | unchanged |
| LLM calls / tokens | 2 live, in 955, out 195, total 1150 | 2 live, in 1038, out 234, total 1272 (the nearby facts are in the prompt) |
| Time | 4.1 s | 12.5 s (one slow call; the tool calls are a fraction of it) |

The nearby areas are postcodes with their own data, longest shared border first, and only those with at least 20 leases and a lower median are listed. Postcode 2300 has four neighbours with data. Their medians are for the same 6-month window, so the comparison is like for like.

## After: 24 months loaded (same day, same request)

Same command. Data: NSW bond lodgements for every month 2024-12 to 2026-11 (24 monthly files, each fetched and loaded through the full pipeline; the manifest records the file URL and sha256 of each month). The model, prompts and code for this step are unchanged; only the data differs.

| | Before | After |
|---|---|---|
| Months loaded in the window | 1 of 24 | 24 of 24 |
| Records used | 16, over a widened 24-month window | 179, in the 6-month first-pass window (2026-06 to 2026-11), no widening |
| Median | $710 | $740 |
| Asking vs median | $190 (26.8%) below | $220 (29.7%) below |
| Percentile | none (n<20) | 5 |
| Fair range | none | $625 to $850 |
| Verdict | none ("no verdict is possible") | below the middle half of recent matching records |
| LLM calls / tokens | 2 live, 1064 | 2 live, in 957, out 213, total 1170 (before step B) |
| Time | 13.5 s | 6.9 s |

What the new numbers rest on: SQL-computed record statistics; the model only wrote the prose, and the verdict sentence and every figure are fixed by code and checked against the facts. The caveat list is shorter because the data gap and the widening are gone.

Step B (same day) then fixed the wording problems seen above; the report below is a third live run after those changes (2 live calls, in 955, out 195, total 1150, 4.1 s; the data and the numbers are the same):

- the approval stamp is shown in the configured timezone (`2026-12-22 02:13 IST` here, the machine's local zone; UTC is still what is stored) instead of the UTC date;
- the caveats are plain English ("Covers leases lodged in the 6 months to Nov 2026."; no `n<20`, no `pool_adjacent`, no double space), and the no-verdict reason is a sentence built in code ("Not enough recent leases to give a verdict (16 found; at least 20 needed)." in the Before case);
- the Verdict section is the fixed sentence only: the model's extra sentence ("a substantial saving compared to typical local rates") is no longer allowed, and the gap to the median is stated once;
- the CLI prints the report once, then one line of what it was checked against, and after approval only the stamp.

Closed by K2 (see the latest run above): nearby areas are now compared; the model varies its layout of "Where this rent sits".

Last full report printed (step B). It was run before the geography load, so it lists no nearby areas; the latest run above lists two:

```
## Subject
2-bedroom unit, postcode 2300, NSW

## Verdict
The asking rent of $520 is below the middle half of recent matching records; it is $220 (29.7%) below the median.

## Where this rent sits
Median: $740
Basis: NSW rental bond lodgements (individual records)
Percentile: 5

## Fair range
$625 to $850 (the middle half of recent matching records)

## Nearby cheaper areas
There are none

## Caveats
- Based on rental bond lodgements for postcode 2300 (NSW), not advertised asking rents; the two can differ.
- Covers leases lodged in the 6 months to Nov 2026.
- General information, not advice.

## Data sources
- Source: nsw_bonds; licence: CC BY 4.0.
- Period: 2026-06-01 to 2026-11-30; latest data month: 2026-11-01.

Checked against the data: 179 leases, median $740, asking $520, 6 months to Nov 2026.

*Approved by arsh on 2026-12-22 02:13 IST.*
```

---

# Before the data backfill and geography (Dec 22)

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

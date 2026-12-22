# 17. Local API: bearer auth, background runs, SSE progress, limits in Postgres
Date: 2026-12-22
Status: Accepted (decision K28, user). Amends ADR-0011.

## Context
The API is the first network entry point and the only way to approve a report outside the terminal. Already decided: bearer token from the env file, approver from configuration, bind 127.0.0.1, no auto-approve, 10 runs an hour, a $2 daily cap, per-run limits. The graph is synchronous and one run can take 120 s or more. The free model tier is for synthetic data only.

## Options considered
1. **Start**: `fairrent serve` (reads settings as every command does) or `fastapi dev` (cannot: only `cli.py` may load the env file).
2. **Execution**: block the request; 202 with an in-process thread; a separate worker process.
3. **Progress**: polling; SSE read with `fetch()` and the bearer header; a token in the URL; a cookie.
4. **Limit counters**: a JSON file; Postgres.
5. **Free tier**: confirm once at startup; `synthetic: true` on every request.

## Decision
- We will start the API with `fairrent serve`, loopback hard-coded. **Amendment to ADR-0011:** `FAIRRENT_API_TOKEN` and `FAIRRENT_APPROVER` join the allowed keys; the token is registered with the redactor.
- `POST /runs` returns 202 and runs the graph in a thread, at most 2 at once, no queue.
- Progress is SSE carrying only status and step (since widened: Amendment 4); the client uses `fetch()`, so the token stays out of URLs.
- Run and spend counters live in Postgres (`checkpoints.runs`, `checkpoints.spend`).
- Every request states `synthetic: true` unless real user data is allowed; the frontend shows a demo banner (since replaced: Amendment 3).

## Consequences
- Good: no new service; reuses the checkpoint store, per-run lock and failure semantics; limits survive restarts.
- Bad: **a restart loses every run in flight** (it ends `error`), including a revise that had a good draft before it.
- Bad: one token and one global set of limits; this is not a multi-user design.
- Bad: `synthetic: true` is a claim the server cannot check.
- Bad: a crash leaves a spend reservation in place, so the day's cap over-counts.
- Reversible: yes. A worker process or per-user auth would replace parts of this without changing stored runs.

## Amendment 1 (2026-12-22, decision K32, user)
`GET /runs/{id}` also returns `view` (the draft as data, built by code with the draft and versioned with it), `revisions_left` and `approval_stamp`, so a client never parses markdown or computes a figure. Every 429 carries `Retry-After`.

## Amendment 2 (2026-12-22, DECISION K37)
`POST /runs` takes exactly one of `message` or `request` ([ADR-0021](0021-structured-request-input.md)). Every started run counts towards the hourly limit; a 422 does not. `NO_RECORDING` is added to the reason codes.

## Amended by ADR-0022

A redraft that fails for a listed reason, a replay gap included, no longer ends the run: it returns to approval with the reviewed draft ([ADR-0022](0022-keep-reviewed-draft-when-redraft-fails.md)).

## Amendment 3 (2026-12-23): a quiet demo line instead of the banner

Accepted by the user. The banner on every screen is replaced by one muted line under the search bar, "Demo. Don't enter personal details." The landing page no longer says that requests go to a free-tier AI model, and other screens carry no demo line. From the web app, the only free text that reaches the model is the change-request note, and its box still says "Sent to a free-tier AI model. No personal details." The `synthetic: true` rule is unchanged.

## Amendment 4 (2026-12-23, user): code-built progress facts in events

Events carried only `{status, step}`. So that the web app can show what a run has found while it waits, they now also carry `subject`, `asking`, `records`, `widening`, `range`, `rewriting` and `checks` (SPEC AC-121).

- Every value is built by code (`rules.progress_facts`) from numbers, fixed words, and a postcode or state only in their checked shapes. No text from the renter, the model or a data note can pass; a test fills every text field of the state with a marker and finds none of it in the facts.
- Figures are sent only while the run is running or awaiting approval, so the renter can see the range before reading the draft. The page marks it "Not a report yet".
- Median data gives no lease count and no range.
- Considered and not chosen: the same fields on `GET /runs/{id}` (more polling), or none (no count, range or checks).

The agent graph is unchanged: the facts are read from the saved state.


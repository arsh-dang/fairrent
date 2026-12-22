# 5. Human approval is a LangGraph interrupt after drafting, driven through the API

Date: 2026-12-20
Status: Accepted

## Context
Every report must be approved by a human before it is final. The approver may approve, request a revision with notes (max 2), or reject. The pause can last hours or days and must survive restarts. A Next.js UI comes later. This changes the agent graph, so it is a critical decision (CLAUDE.md).

## Options considered
1. **`interrupt()` node in the graph, resumed through a FastAPI endpoint.** The graph owns the rule; state is checkpointed in Postgres; one path to a final report. Needs a checkpointer and resume handling.
2. **CLI prompt in the same process.** Simplest, no persistence; the pause dies with the process, and does not scale to a UI.
3. **Approval outside the graph:** graph ends at draft; a separate service marks reports approved. Decouples the UI, but "no report is final without approval" becomes a convention the graph cannot enforce, and revise needs a second graph run.

## Decision
We will use option 1. `human_approval` sits after `draft_report` and before `final_report`. Only `approve` leads to `final_report`; `revise` returns to `draft_report` without re-gathering data; `reject` ends the run. Decisions are accepted only for runs in `awaiting_approval`, once per checkpoint version. Approval expires after a configured TTL (default 7 days).

## Consequences
- Amendment 2026-12-21: the "no authentication in v1" statement below is superseded in part by the user's auth decision (bearer token from the env file, constant-time compare, approver name from config, no auto-approve flag, bind 127.0.0.1, CORS only for our frontend origin, refuse to start without a token). ADR-0017 records it.
- The invariant is enforced by graph structure and testable (AC-2, AC-3, AC-18).
- Authentication (was: none in v1): the API requires a bearer token and binds to loopback (ADR-0017).
- Downside: a pending run holds a checkpoint row; stale runs need expiry cleanup.
- Downside: Revise cannot fetch new data; a revision that needs different filters means a new run.
- Reversible: moving approval out of the graph later would be a graph change and a new ADR.

## Amendment 1 (2026-12-21, DECISION K5)
A terminal approval loop (`fairrent ask`) runs the same graph in one process with an in-memory checkpointer, as a stand-in. The Postgres checkpoint store is now built (ADR-0016); the API (ADR-0017) is what uses it. The interrupt, the trusted approver argument and the no-bypass rules are unchanged; only the transport differs. `awaiting_since` is set once and is not reset by a revise, so the 7-day TTL runs from the first draft.

## Amendment 2 (2026-12-22, decision K29, user)
A run that expires undecided ends with its own final status, `expired`. It was `rejected_by_human` with reason `expired`, which recorded a human decision that nobody made. Migration 008 adds the status to `checkpoints.runs`. Expiry is recorded when something finds it (a late decision, an API read or the start-up sweep); no timer runs.

## Amended by ADR-0022

A redraft that fails for a listed reason, a replay gap included, no longer ends the run: it returns to approval with the reviewed draft ([ADR-0022](0022-keep-reviewed-draft-when-redraft-fails.md)).

## Amended by ADR-0023

A draft with no negotiation points cannot be revised: approve or reject only. ([ADR-0023](0023-unusually-low-verdict-and-code-written-explanation.md))

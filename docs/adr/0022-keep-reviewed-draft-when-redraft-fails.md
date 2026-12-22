# 22. Keep the reviewed draft when a redraft fails

Date: 2026-12-22

## Status

Accepted. Amends [ADR-0005](0005-human-approval-placement.md) and [ADR-0017](0017-local-http-api.md).

## Context

A `revise` sends the run back to drafting. Any failure there ended the run in `error`, so one
unrecorded note, a model hiccup or a draft that failed the check twice threw away a draft the
human could have approved. Kept until the project goes public, which is now.

Options: (A) always end the run; (B) return to review on every failure; (C) return to review on a
listed set of failures.

## Decision

C. A redraft that fails with `NO_RECORDING`, `DRAFT_FAILED`, `MODEL_QUOTA`, `MODEL_RATE_LIMITED`,
`MODEL_UNAVAILABLE` or `MODEL_BUDGET_UNREADABLE` pauses at approval again with the draft it had.
The draft, its view, `draft_version` and the start of the 7-day window do not change. The attempt
counts as one of the two revisions. The state and the API view carry `redraft_error`, cleared by
the next `revise`; `reason_code` stays null because the run has not ended.

Run limits and unexpected errors still end the run, and so does a first draft that fails.

## Consequences

- Approval still covers exactly the text the human read: nothing about the draft is rewritten.
- A limit breach still loses the draft. B would break "a breached limit ends the run" (ADR-0007
  Amendment 4), and after a time breach there is no active time left to build on.
- Failed attempts cannot be retried without end: they use up revisions.
- The list fails closed. A new failure code ends the run until it is added here.
- Where the cost of the failed call is unknown, the spend reservation is kept, as for a failed run.

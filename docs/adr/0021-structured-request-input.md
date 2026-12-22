# ADR-0021: Structured request input
Date: 2026-12-22
Status: Accepted (decision K37, user).

## Context
The web form has four typed fields. Turning them into a sentence for a model to parse would cost a call, add a way to be wrong, and put renter text in a prompt for no gain. `POST /runs` took only `{message, synthetic}`.

## Decision
`POST /runs` takes exactly one of `message` or `request` `{area_text, bedrooms, dwelling_type, asking_weekly_rent_aud}`. A validated `FormRequest` travels in the same in-process inbox as a message, and `understand_request` passes it through. What skips the model is the type, never a flag from the client. Free text stays for the CLI and natural typing, with its guard unchanged.

- Bounds: the values of SPEC 2; `area_text` only letters, digits, spaces and `.'()-`. No `state` or `as_of` from a client. `area_text` is redacted before it is kept.
- Area text reaches parameterised SQL only, never a prompt, so the scope and legal guards have nothing to judge. Drafting and revise notes still use the model, so `synthetic`, quota, spend and rate checks are unchanged.
- An ambiguous suburb ends `needs_clarification`; the client asks for a postcode.
- Every run that starts counts towards the hourly limit, however it ends. A 422 or a repeated key does not.
- In the API an unrecorded request in replay mode ends `error` / `NO_RECORDING`. The terminal and evals still receive the exception.

## Alternatives
A second endpoint (a fifth proxy route, against ADR-0019). Routing from START to `gather_data` (a new graph shape for the same result).

## Consequences
One endpoint with two body shapes. A form run costs one model call, not two. A client must send a new idempotency key when a value changes. Later: candidates with postcodes to pick from (tool contract change, after launch).

## Amended by ADR-0022

A redraft that fails for a listed reason, a replay gap included, no longer ends the run: it returns to approval with the reviewed draft ([ADR-0022](0022-keep-reviewed-draft-when-redraft-fails.md)).

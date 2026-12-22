# 20. Model text: allowlist by removal
Date: 2026-12-22
Status: Accepted (decision K34, user; K35 confirms removing `@` and decoding entities first)

## Context
Reports are markdown and part of each one is written by a model. Pattern-based stripping of links and HTML was bypassed by nested brackets (`[[x]](//host)`), and a second pass after approval could delete code-written caveats across lines.

## Options considered
- Better patterns: each new nesting or encoding is another bypass to find.
- A markdown parser and HTML sanitiser: a new dependency, and the result depends on the renderer agreeing with the parser.
- Allowlist by removal: report prose needs none of `< > [ ]`.

## Decision
We will remove `< > [ ]` from all model text before any other sanitising. Allowlist by removal: report prose needs none of these characters. The same applies to `@` (viewers link bare email addresses), and HTML entities are decoded first so none can spell a removed character. Lines of the client view are cleaned again after markdown marks are removed. Bare domains without a scheme (`evil.example/pay`) remain as plain text. The whole draft is cleaned once, before review, and approval only appends the stamp. Link patterns, kept as a second layer, do not match across lines.

## Consequences
- Good: no link, image or tag syntax can be formed, however it is nested or encoded.
- Good: what the approver reads is what is published.
- Bad: model text that used these characters reads slightly oddly.
- Reversible: yes; no stored data depends on it.

## Amendment 1 (2026-12-22, user)

Invisible and format characters are removed from model text before any check, as `< > [ ] @` are: Unicode category Cf, plus the joiners, fillers, variation selectors and tags that are also invisible. Entities are decoded first. Reason: `che<U+034F>aper` read as "cheaper" to the reader and passed the draft checks. The draft check also ignores emphasis marks, so `near**by**` is read as "nearby". Visible look-alike letters are handled by the draft check's non-ASCII rule, not here.

## Amendment 2 (2026-12-23, user): trend claims and echoed change requests

A live redraft said "align with the wider trend" (the facts hold no time series) and "without making assumptions about move-in dates" (the change request copied into the advice). Both passed. The draft check now refuses trend wording in the points (SPEC AC-122), and points that repeat 4 or more consecutive words of the change request or speak of assumptions or of the request (AC-123). One redraft with the reason, as for other checks.

### Known limits
- Both are word lists. A trend said another way ("rents used to be lower", "demand is high now") passes.
- A paraphrase of the request, or an echo of 3 words or fewer, passes.
- Only the latest change request is compared, not an earlier one.
- A point that uses 4 words of the request in an honest way ("how this rent compares with recent leases") is refused too.
- "Assume" and "trend" are refused even in harmless advice.
- A redraft refused twice keeps the reviewed draft and uses up one revision (ADR-0022); a first draft refused twice ends the run as a failed draft.

## Amendment 3 (2026-12-23, user): nothing about the renter

The redraft that answered "Don't assume things about me" still offered references, on-time payments and a move-in date. The facts know nothing about the renter, so such points are refused (SPEC AC-124). The writer's prompt now states this and the trend, echo and other-places rules: with the checks alone, 3 of 11 live evals lost their draft; with the rules in the prompt, 11 of 11 passed.

### Known limits
- A word list: "show you look after a home" passes, as does an offer to do maintenance.
- "On time" and "full-time" are refused even when they are not about the renter.
- With the renter left out, the points are fewer and plainer.


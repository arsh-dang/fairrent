# 18. Own design system with tested token contrast
Date: 2026-12-22
Status: Accepted (decision K31, user)

## Context
The frontend is next. It shows a judgement about money (below, about or above typical rent) to people who may rely on it, and a person must approve the report. We had no visual rules and no way to tell whether a colour choice was readable.

## Options considered
1. A UI component library with its default theme.
2. Ad-hoc styles per screen.
3. Our own small design system: tokens in `docs/design/DESIGN.md`, tested.

## Decision
We will use our own tokens (option 3) as the only source of colour, type, radius and spacing. Accessibility choices:
- Every text and background pair a component uses meets WCAG AA (4.5:1; 3:1 for large text); focus rings and input borders meet 3:1.
- A verdict is never colour alone: icon, words and colour. Verdict colours are not the accent blue, so "action" and "judgement" never look alike.
- One visible focus style everywhere, targets of 44px or more, reduced motion honoured.
- One accent, white canvas, pale tint only for selection and row hover.

## Consequences
- Good: contrast is checked by a test, so a token change cannot quietly break it.
- Bad: we own every component, including keyboard behaviour that a library would give us.
- Bad: the test sees declared token pairs, not rendered pages; a component that combines tokens in a new way is unchecked until it is declared. Browser accessibility checks are still needed.
- Bad: no dark theme.
- Reversible: yes. Tokens can be replaced without touching the API.

The token test adds `pyyaml` as a development dependency.

## Amendment 1 (2026-12-22, user)

One exception to "one visible focus style everywhere": a `tabindex="-1"` heading that code focuses (the run view's title, so that a screen reader starts there) shows no ring. No keyboard can reach it by itself, and the ring read as a stray box. Every element a reader can focus keeps the ring.

## Amendment 2 (2026-12-23, user)

`axe-core` (development only, pinned, already in the lockfile through the lint plugin) is the browser accessibility check that the Consequences above call for: WCAG A and AA on the landing and review pages (SPEC AC-114).

## Amendment 3 (2026-12-23, user)

"Pale tint only for selection and row hover" no longer covers the landing page: following the user's mockup it has a pale `hero-tint` panel behind the hero and behind the preview card (and behind the progress page's steps), and one dark call to action. `selected-tint` keeps its old rule. Every pair on the new surfaces is declared, so the contrast test covers it.

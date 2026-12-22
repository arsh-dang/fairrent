---
name: FairRent
version: 1
description: A quiet, plain interface for one question, "is this rent fair?". White canvas, dark ink, one blue accent for actions, and verdict colours that are never the accent.
colors:
  canvas: "#FFFFFF"
  surface-soft: "#F4F4F4"
  selected-tint: "#EAF5FD"
  ink: "#222222"
  ink-muted: "#595959"
  hairline: "#DDDDDD"
  border-control: "#767676"
  primary: "#0077CC"
  primary-hover: "#006BB8"
  primary-active: "#005A9C"
  primary-disabled: "#CCE4F5"
  on-primary: "#FFFFFF"
  on-primary-disabled: "#4A5560"
  on-ink: "#FFFFFF"
  on-ink-muted: "#CCCCCC"
  ink-raised: "#3A3A3A"
  below-ink: "#1A6B35"
  below-surface: "#E6F4EA"
  above-ink: "#7D4A00"
  above-surface: "#FDF1DC"
  error-ink: "#A8231C"
  error-surface: "#FDECEA"
typography:
  hero:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 56px
    fontWeight: 600
    lineHeight: 1.1
    letterSpacing: -0.02em
  display:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 32px
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: -0.01em
  lead:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 20px
    fontWeight: 400
    lineHeight: 1.4
  headline:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 28px
    fontWeight: 600
    lineHeight: 1.25
  title:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 20px
    fontWeight: 600
    lineHeight: 1.3
  step:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 20px
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.5
  code:
    fontFamily: ui-monospace, SFMono-Regular, Menlo, monospace
    fontSize: 12px
    fontWeight: 400
    lineHeight: 1.4
  label:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 14px
    fontWeight: 600
    lineHeight: 1.4
  caption:
    fontFamily: Inter, system-ui, -apple-system, "Segoe UI", sans-serif
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.4
breakpoints:
  md: 744px
  split: 1024px
  lg: 1128px
  xl: 1440px
containers:
  report: 720px
  search: 960px
  entry: 816px
  panel: 320px
  page: 1184px
  stage: 1344px
  sample: 480px
  area: 200px
touch-target: 44px
rounded:
  button: 8px
  field: 8px
  card: 14px
  pill: 9999px
spacing:
  xxs: 4px
  base: 8px
  sm: 12px
  md: 16px
  lg: 24px
  xl: 32px
  xxl: 48px
  section: 64px
  band: 80px
  breath: 120px
shadows:
  raised: "0 0 0 1px rgba(0,0,0,0.04), 0 2px 8px rgba(0,0,0,0.08), 0 4px 16px rgba(0,0,0,0.08)"
components:
  app-bar:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.title}"
  app-bar-link:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.primary}"
    typography: "{typography.label}"
  hero-subtitle:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.lead}"
  step-band:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.step}"
  step-band-text:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.body}"
  step-band-number:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    typography: "{typography.label}"
  site-footer:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.caption}"
  focus-ring:
    outlineColor: "{colors.primary}"
    offsetColor: "{colors.canvas}"
    width: 2px
    offset: 2px
  demo-note:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.caption}"
    icon: none
    label: "Demo. Don't enter personal details."
  trust-band:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.on-ink}"
    typography: "{typography.step}"
  trust-band-text:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.on-ink-muted}"
    typography: "{typography.body}"
  trust-band-tile:
    backgroundColor: "{colors.ink-raised}"
    textColor: "{colors.on-ink}"
    typography: "{typography.body}"
  step-card:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.step}"
  flow-node:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
  flow-node-approval:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
  rent-check-pill:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    height: 64px
    rounded: "{rounded.pill}"
  rent-check-segment:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
  rent-check-segment-hover:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
  rent-check-segment-selected:
    backgroundColor: "{colors.selected-tint}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
  field-error-text:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.error-ink}"
    typography: "{typography.caption}"
  search-orb:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    typography: "{typography.label}"
    height: 48px
    rounded: "{rounded.pill}"
  search-orb-hover:
    backgroundColor: "{colors.primary-hover}"
    textColor: "{colors.on-primary}"
    typography: "{typography.label}"
  search-orb-active:
    backgroundColor: "{colors.primary-active}"
    textColor: "{colors.on-primary}"
    typography: "{typography.label}"
  search-orb-disabled:
    backgroundColor: "{colors.primary-disabled}"
    textColor: "{colors.on-primary-disabled}"
    typography: "{typography.label}"
  step-stream-item:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
  step-stream-item-pending:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.body}"
  loading-skeleton:
    backgroundColor: "{colors.surface-soft}"
    rounded: "{rounded.card}"
  report-card:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
  report-headline:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.headline}"
  verdict-badge-below:
    backgroundColor: "{colors.below-surface}"
    textColor: "{colors.below-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    icon: arrow-down
    label: "Below typical"
  verdict-badge-within:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    icon: equals
    label: "About typical"
  verdict-badge-above:
    backgroundColor: "{colors.above-surface}"
    textColor: "{colors.above-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    icon: arrow-up
    label: "Above typical"
  verdict-badge-unusually-low:
    backgroundColor: "{colors.above-surface}"
    textColor: "{colors.above-ink}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    icon: warning
    label: "Unusually low"
  verdict-badge-none:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    icon: question
    label: "No verdict"
  comparables-summary:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.title}"
  comparables-label:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.caption}"
  nearby-list-row:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
  nearby-list-row-hover:
    backgroundColor: "{colors.selected-tint}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
  nearby-list-row-selected:
    backgroundColor: "{colors.selected-tint}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
  chip:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    borderColor: "{colors.border-control}"
    rounded: "{rounded.pill}"
  chip-selected:
    backgroundColor: "{colors.selected-tint}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    borderColor: "{colors.primary}"
  approval-bar:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
  button-approve:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.on-primary}"
    typography: "{typography.label}"
    height: 48px
    rounded: "{rounded.button}"
  button-approve-hover:
    backgroundColor: "{colors.primary-hover}"
    textColor: "{colors.on-primary}"
    typography: "{typography.label}"
  button-approve-active:
    backgroundColor: "{colors.primary-active}"
    textColor: "{colors.on-primary}"
    typography: "{typography.label}"
  button-approve-disabled:
    backgroundColor: "{colors.primary-disabled}"
    textColor: "{colors.on-primary-disabled}"
    typography: "{typography.label}"
  button-request-changes:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    borderColor: "{colors.ink}"
    typography: "{typography.label}"
    height: 48px
    rounded: "{rounded.button}"
  button-request-changes-hover:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
  button-request-changes-disabled:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.label}"
  button-reject:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.label}"
    rounded: "{rounded.button}"
    height: 48px
  button-reject-hover:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
  notes-field:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    borderColor: "{colors.border-control}"
    typography: "{typography.body}"
    rounded: "{rounded.field}"
  notes-counter:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.caption}"
  notes-counter-over:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.error-ink}"
    typography: "{typography.caption}"
  empty-state:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.body}"
  error-state:
    backgroundColor: "{colors.error-surface}"
    textColor: "{colors.error-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: alert
    label: "Something went wrong"
  rate-limit-state:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: clock
    label: "Too many checks"
  quota-state:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: pause
    label: "Daily model limit reached"
  api-down-state:
    backgroundColor: "{colors.error-surface}"
    textColor: "{colors.error-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: unplugged
    label: "The service is not reachable"
  expired-state:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: clock
    label: "Expired without a decision"
  rejected-state:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: cross
    label: "Rejected. No report was made"
  out-of-scope-state:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: info
    label: "Not something this tool answers"
  needs-detail-state:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: question
    label: "A few details are missing"
  not-enough-data-state:
    backgroundColor: "{colors.surface-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.card}"
    icon: empty
    label: "Not enough data to compare"
  attribution-footer:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.caption}"
  attribution-link:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.primary}"
    typography: "{typography.caption}"
  link-on-tint-hover:
    backgroundColor: "{colors.selected-tint}"
    textColor: "{colors.primary-active}"
    typography: "{typography.body}"
---

# FairRent design system

## Overview
FairRent answers one question, "is this rent fair?", and a person approves the answer. The interface is quiet so the verdict and the numbers carry the page: a white canvas, dark ink, one blue accent for actions, soft corners and plenty of space. The tokens above are the source of truth; code takes colours, type, radii and spacing from them and nowhere else. They are tested for contrast (`tests/test_design_tokens.py`, SPEC AC-93, [ADR-0018](../adr/0018-design-system-and-accessibility.md)).

## Colors

### Accent
- **Primary** `#0077CC` is the only accent: primary actions, links and the focus ring. White on it is 4.66:1.
- **Hover** `#006BB8` and **active** `#005A9C` are darker, so contrast rises.
- **Disabled** is the tint `#CCE4F5` with `#4A5560` text, still readable.

### Surface
- **Canvas** `#FFFFFF` behind everything. Sections are separated by space and hairlines, not by background colour; the exceptions are the step band and the site footer, on the soft surface, and the trust band, on ink.
- **Soft surface** `#F4F4F4`: neutral notices, skeletons, hover on quiet controls, the step band and the site footer.
- **Selected tint** `#EAF5FD`: selected chips and rows, and row hover. Never a section or page background.

### Borders
- **Hairline** `#DDDDDD` is decoration only.
- **Control border** `#767676` for any border that must be seen (3:1 or more).

### Text
- **Ink** `#222222` for text; **muted ink** `#595959` for secondary text.
- A link on the selected tint uses the active blue, because the primary is under 4.5:1 there.

### Meaning
- **Verdicts** are never blue: below typical is green, about typical is neutral ink, above typical is amber, unusually low is amber with a warning icon (never green). Each badge always has its icon and its words, so it reads without colour.
- **Red** is for errors and invalid input only.

## Typography

### Font family
Inter, self-hosted, with a system stack behind it. One family for everything, except code names (the `code` style, a system monospace stack).

### Hierarchy
| Token | Size | Weight | Line height | Use |
|---|---|---|---|---|
| `hero` | 56px | 600 | 1.1 | The landing question, from 744px (tracking -0.02em) |
| `display` | 32px | 600 | 1.25 | Page title; the landing question on a phone (tracking -0.01em) |
| `lead` | 20px | 400 | 1.4 | The line under the landing question |
| `headline` | 28px | 600 | 1.25 | Report headline |
| `title` | 20px | 600 | 1.3 | Section headings and key figures |
| `body` | 16px | 400 | 1.5 | Running text and inputs |
| `label` | 14px | 600 | 1.4 | Buttons, badges, segment labels |
| `caption` | 14px | 400 | 1.4 | Secondary text, counter, attribution |

### Principles
Nothing is heavier than 600: the verdict badge and spacing carry emphasis. Nothing is smaller than 14px. Money and counts use tabular figures, set on the figure itself: on running text they also widen hyphens. Sentence case everywhere.

## Layout

### Spacing
Base 8px with a 4px half step: `xxs` 4, `base` 8, `sm` 12, `md` 16, `lg` 24, `xl` 32, `xxl` 48, `section` 64, `band` 80.

### Container
One centred column: 720px for the report alone, at most 816px for the search pill, 1184px for two columns (a 320px panel). 24px inside cards, 32px between blocks, 64px between page sections.

### Order and space
Order on the run view: headline, verdict badge, gap to the median, comparables, nearby cheaper areas (cheapest first), what this means, caveats, data sources. One thing at a time: space, not boxes, separates them.

## Elevation
One shadow, `raised`, for the search pill, the report card and the approval bar when it floats over content. Everything else is flat, separated by a hairline or space.

## Components
- **Demo note:** "Demo. Don't enter personal details." in muted caption under the search bar, not dismissible.
- **Rent-check pill:** four labelled segments (Area, Bedrooms, Type, Weekly rent, the rent between a "$" and "/week") and a blue pill button named "Check rent": icon and words on wide screens (1128px and over), icon only below. An invalid field shows red text below the pill, linked to its input, and takes focus on submit.
- **Below the pill:** an example that fills the form without sending it.
- **App bar:** every page, the mark and "FairRent" on the left; "How it works", "About" and GitHub on the right; one hairline below.
- **Hero:** spaced by padding (80px), at most about 640px tall on a wide screen. The headline, one line and the pill; a sample report card beside them from 1440px, below them otherwise. The picture of the product is the only decoration.
- **Sample report:** a still report card labelled "Example", with made-up figures that say so. It is 480px wide, and its range bar is large, with the figures written on it.
- **Range bar:** for individual records only: a soft track, the typical range as an outlined band (the outline is the 3:1 control border), a tick at the median and a round marker at the asking rent in the verdict's colour. The four figures are written under it and one sentence says where the rent sits; the drawing is hidden from screen readers.
- **Step band:** "How it works" as three numbered cards with a line icon and a title, joined by a thin connector with an arrow, on the soft surface from edge to edge; stacked with vertical connectors below 744px.
- **Trust band:** "Why trust it" on the ink surface, white headings, muted light text, each point with an icon in a raised dark tile. The one dark surface.
- **Site footer:** every page, on the soft surface: "FairRent" and "Covers New South Wales."; links (How it works, About, GitHub, LinkedIn); the report's credit and licence lines; a last row, "© 2026 Arsh Dang · General information, not advice".
- **Flow diagram:** About's agent graph in SVG: nodes outlined in the control border, card radius, with plain labels and the code name in the `code` style, curved loop-backs, the data server beside gathering, a person on approval (the node outlined in blue). Left to right from 1024px, top to bottom below; hidden from screen readers, which get the same steps as a list.
- **Decision panel:** from 1024px, beside the report and staying in view: verdict badge, the asking rent large, the median and the approval bar.
- **Links by role:** top-bar links in ink without underline (underlined and darker blue on hover); GitHub a quiet ghost button with an icon; the example a soft pill chip; "Check another rent" and "Try again" outlined buttons; links inside prose always underlined. All keep the focus ring.
- **Link cards:** About's decision links: a hairline card with the decision's title and its number.
- **Chips:** the tech stack, soft-surface pills; not interactive.
- **Step stream:** the run's steps in plain words with done, current and waiting marks; a polite live region.
- **Report card:** the headline written by code (verdict, median and gap, percentile, typical range, recent leases), then the sections listed under Layout, ending with negotiation points when the report has them.
- **Verdict badge:** icon and words. "No verdict" appears only when the data cannot support one (thin record data, or a median area with fewer than two adjacent suburbs or no matching bedrooms or type); median areas otherwise get a verdict against the indicative range. It never guesses.
- **Comparables summary:** the figures with muted labels, always saying whether they come from individual records or published medians.
- **Nearby list:** one row per cheaper area, cheapest first, with its median.
- **Approval bar:** Approve (primary), Request changes (outlined) and Reject, a quiet tertiary text button that is never red. Request changes opens the notes field with a `used / 500` counter.
- **States:** loading (skeleton), empty, error, rate limited (with when to retry), quota reached, service unreachable, expired, rejected, out of scope, needs detail (name what is missing; for an ambiguous suburb ask for the postcode) and not enough data. Each says what happened and what to do next. Errors show plain words and the safe code, never raw text.
- **Attribution footer:** every line of `view.sources`, exactly as given: the data credits the CC BY licences require, the licence and the data period. Never shortened, truncated or hidden behind a control. The licence address is the link on the words "CC BY 4.0".

Every interactive element shows the focus ring on keyboard focus: 2px `#0077CC` with a 2px white offset. Never remove it without that replacement. The one exception: a `tabindex="-1"` heading that code focuses shows none, as no keyboard can reach it. Targets are at least 44px by 44px. Motion is short and non-essential; with `prefers-reduced-motion` there is none, including skeleton shimmer.

## Responsive

### Breakpoints
| Name | Width | Behaviour |
|---|---|---|
| Narrow | under 744px | 16px page gutter |
| Medium | 744px to 1127px | 32px gutter; from 1024px (`split`) a report has its decision panel beside it |
| Wide | 1128px and over | Column at its maximum width; 48px gutter |
| Extra wide | 1440px and over (`xl`) | The sample report sits beside the form |

### Touch targets
At least 44px by 44px; the search button and the approval buttons are 48px high.

### Collapsing
- The search pill becomes a stacked card below 744px: one segment per row, then a full-width icon-only search button.
- The approval bar is fixed to the bottom on narrow screens and sits after the report otherwise.
- Comparables stack into one column; nearby rows never scroll sideways.

## Known gaps
- No dark theme.
- Icons are named by meaning; the drawing set is chosen with the frontend.
- No tokens for charts, tables beyond the nearby list, dialogs or toasts.
- axe checks the rendered landing, report, About, not-covered, not-found and error pages; other states rest on the declared token pairs only.

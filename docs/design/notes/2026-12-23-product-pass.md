# Design note, 2026-12-23: product pass

New components in DESIGN.md: hero with sample report, range bar, trust strip, decision panel; the app bar and site footer are now on every page.

- The product is the picture: the landing page shows a report instead of an illustration.
- Big headline (56px), space around it, and surface bands to separate, not boxes or shadows.
- The range bar draws positions that code worked out. It never stands alone: the figures and a sentence say the same thing.
- Two new breakpoints: 1024px (report beside the decision panel) and 1280px (sample beside the form, later moved to 1440px: see below).

## After the visual review

- New sizes: `stage` 1344px (hero), `sample` 480px (card), `area` 200px (least width of the Area field on wide screens). `xl` moves to 1440px: the larger card and the pill only fit side by side from there.
- The hero no longer takes the window's height.
- Links are styled by role; only links in prose are underlined (WCAG 1.4.1).

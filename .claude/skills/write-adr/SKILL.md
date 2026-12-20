---
name: write-adr
description: Write or update an Architecture Decision Record in Nygard format under docs/adr/. Use when a critical decision is made.
---
1. List docs/adr/. Next number = highest + 1, zero-padded to 4 digits. File: `NNNN-kebab-title.md`.
2. If the decision supersedes an ADR: set the old one's Status to `Superseded by NNNN`; new one says `Supersedes NNNN`. Never delete ADRs.
3. Use this format:
   ```
   # N. Title
   Date: YYYY-MM-DD
   Status: Proposed | Accepted | Superseded by NNNN
   ## Context
   Forces and constraints. Facts, not advocacy.
   ## Options considered
   At least two real options, each with a short pro/con.
   ## Decision
   "We will ..." and why this option.
   ## Consequences
   Good and bad. At least one REAL downside of the chosen option (cost, risk,
   lock-in, lost capability). "None" or a fake downside is not acceptable.
   ```
4. Check: >= 2 options, a real downside, reversibility stated, consistent with accepted ADRs (call out any conflict).
5. Add a link to PROJECT_MEMORY.md "Decisions made" (save-memory does this if run next).

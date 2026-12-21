---
name: save-memory
description: Update docs/PROJECT_MEMORY.md from this session. Use after finishing a feature and before /compact.
---
1. Read docs/PROJECT_MEMORY.md and `git diff --stat` / `git log -5`.
2. Update the sections, newest first, dated YYYY-MM-DD:
   - Current status: what works now, what is in progress.
   - Decisions made: one line each, link the ADR. No decision without an ADR link unless trivial.
   - Open questions: add new, remove answered.
   - Next steps: reorder, drop done items.
   - Gotchas learned: only non-obvious things that cost time. No code-structure notes (code shows that).
3. Prune: delete stale, done, duplicate or superseded items. Detail belongs in ADRs and BUILD_LOG.md.
3b. When an item moves from Open questions to Decisions: delete it from Open questions, then grep SPEC.md, README.md, CLAUDE.md, docs/adr/ and .claude/ for the old wording ("unverified", "no auth", the old number) and fix or list each hit.
4. Keep the file under 150 lines. Check with `wc -l docs/PROJECT_MEMORY.md`.
5. Show the diff (`git diff docs/PROJECT_MEMORY.md`, or the full file if untracked).
6. Do not commit. Do not touch other files.

# 2. Memory and decision workflow

Date: 2026-12-20
Status: Accepted

## Context
Sessions compact or restart and lose context. Some choices (security, schema, tool contracts, agent graph) are costly to get wrong, and the main session can be confidently wrong.

## Options considered
1. **Memory doc + hooks, tiered models, human decides.** `docs/PROJECT_MEMORY.md` is printed by a SessionStart hook (startup, resume, compact); a PreCompact hook states what to preserve. A read-only Opus `decision-advisor` agent produces a brief for critical calls; Sonnet handles reviews and routine work. The user chooses; `record-decision` applies it and logs it.
2. **Rely on built-in auto-memory and CLAUDE.md only.** Less setup, but status and decisions drift and are not versioned or reviewable.
3. **Opus for everything, no advisor.** Simple, but costly and gives no independent second opinion or human checkpoint.

## Decision
Option 1. Critical-decision triggers are listed in CLAUDE.md. The advisor never edits files. Overrides of its recommendation are logged in BUILD_LOG.md.

## Consequences
- Context survives compaction; decisions are auditable.
- Opus spend is limited to critical calls.
- Downside: memory doc can go stale if save-memory is skipped, and the 150-line cap forces pruning that may lose detail (ADRs and BUILD_LOG.md keep the detail). The advisor adds latency to critical changes.

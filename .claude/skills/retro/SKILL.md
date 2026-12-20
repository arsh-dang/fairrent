---
name: retro
description: Review this session's corrections, failures and repeated instructions, then propose edits to CLAUDE.md, skills and agents. User-invoked only.
disable-model-invocation: true
---
1. Review this session for: corrections from the user, failed commands or tests, instructions repeated, steps the user had to remind you of.
2. Read CLAUDE.md, .claude/settings.json, .claude/skills/*, .claude/agents/*.
3. Propose changes, each with a one-line reason tied to a session event:
   - ADD what was corrected twice.
   - DELETE what did not help or was never used.
   - MOVE must-always rules into hooks (settings.json) or permissions.deny. Prose rules get ignored; hooks do not.
   - TIGHTEN skills or agents that misfired.
4. Constraints: CLAUDE.md stays under 60 lines. Each SKILL.md under 60 lines. No rule that restates what code or tooling already enforces.
5. Show every change as a diff. Then STOP and WAIT for approval. Apply nothing before the user says yes. Apply only the approved subset.
6. Append accepted changes to BUILD_LOG.md: date, change, reason.
7. Run save-memory if status or gotchas changed.

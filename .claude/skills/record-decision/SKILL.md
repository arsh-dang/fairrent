---
name: record-decision
description: After the user picks an option from a decision-advisor brief, apply it, write the ADR, log it, save memory. User-invoked only.
disable-model-invocation: true
---
Precondition: the user has chosen an option. If not, stop and ask. Never choose for them.

1. Restate: the decision, the advisor's recommendation, the option the user chose.
2. Overrode? Compare the choice with the advisor's recommendation (yes/no). If the advisor disagreed with the main session, note that too.
3. Apply the chosen option (code, docs, config). Tests first where code changes. Do not weaken any protection to make it pass.
4. Run write-adr for it: new ADR, or update an existing one's status (supersede, never delete).
5. Append to BUILD_LOG.md (newest first):
   - date, decision title, ADR link
   - advisor recommendation + confidence
   - user's choice
   - overridden: yes/no (and the user's stated reason if given)
   - files changed
6. Run save-memory.
7. Report what changed in a few lines. Do not commit unless asked.

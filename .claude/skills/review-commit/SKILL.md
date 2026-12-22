---
name: review-commit
description: Run checks and reviewers, stop on real findings, then commit and save memory. User-invoked only.
disable-model-invocation: true
---
Use this instead of committing by hand. Never skip a step, never commit with open findings.

1. Look at what changed: `git status --short` and `git diff --stat HEAD`. If nothing changed, say so and stop.
2. Run every check from CLAUDE.md, in this order, and stop at the first failure (show the output):
   - `uv run ruff format . && uv run ruff check --fix .`
   - `uv run mypy src`
   - `uv run pytest -q` (exit 5, no tests collected, counts as a failure)
   - recordings scan: `uv run pytest -q tests/test_recordings_clean.py` (also part of the run above; fail if any recording holds a key, token, signature, URL, email, path or unexpected free text)
2a. When anything under `web/`, `src/`, `migrations/`, `tests/e2e_stack.py`, `tests/pgsupport.py` or `docs/design/DESIGN.md` changed: `pnpm --dir web install --frozen-lockfile && pnpm --dir web check && pnpm --dir web e2e` (lint, types, tests, a build searched for the API token, then the browser tests in replay mode). Same rule: stop at the first failure.
2b. Run the replay evals: `uv run python evals/run_evals.py --provider gemini --model <ID>`. Block on a regression (a task that passed before and does not now). If the commit changes a prompt, schema, model or the data facts in a prompt, list the tasks reporting `no_recording` as stale and require a `--live` re-record (the user runs it) before committing. Evals are not part of pytest.
3. Run the reviewers (agents, in parallel, each told which files changed):
   - spec-reviewer, security-reviewer, architecture-reviewer: always.
   - data-reviewer: also when any changed path is SQL (`*.sql`), under `migrations/`, a loader, an adapter, or a schema or data file.
   Record which reviewers ran.
4. STOP and show me every real finding (file:line, what, severity). Skip style nitpicks. If there are findings, wait for my answer: fix what I say, re-run steps 2 and 3, and repeat. Do not commit while any real finding is open or undecided.
   Stopping rule: If a re-review finds only Low findings that are tests, docs or narrow fixes, apply them, run the checks, and commit without another full reviewer round. Re-run reviewers only when a fix touches security, data handling or behaviour beyond its own finding.
5. Only when checks pass and the reviewers are clean (or I accepted the remaining findings in writing), commit:
   - Stage deliberately; never stage the env file, `data/raw/`, `.fairrent/` or other ignored files.
   - Message: a short subject, a body saying what and why, and a line `Reviewed by: <the reviewers that ran>`. Add any attribution trailer the session requires.
   - Never push. Pushing is my call.
6. Run save-memory (update docs/PROJECT_MEMORY.md and BUILD_LOG.md), show its diff, then commit just those files as a second commit titled "Update project memory".
7. Report: commit hashes, the checks that passed, the reviewers that ran, and anything left open.

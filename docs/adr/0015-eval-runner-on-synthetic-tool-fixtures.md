# ADR-0015: Eval runner on a synthetic tool-fixture snapshot

Status: Accepted (2026-12-22, DECISION K20)

## Context
`evals/run_evals.py` had no graph to run. The 40 tasks need data, a judge for each expected outcome, one LLM client per task, and a way to run on a fresh clone with no API key, no database and no network. The recordings key on a hash of the prompt, which includes the data facts, so the data must not change between runs.

## Decision
- The runner drives the real graph against synthetic tool-result fixtures in `evals/snapshot/*.json`, served by a fixture `Tools` class. No database, MCP process or secret is needed. The harness (`evals/harness.py`: fixture tools and the scripted human) lives in `evals/`, not in the shipped package. There are no tool result models, so a test checks every fixture against the documented result keys and that the real consumer (`rules.build_facts`) accepts it; a drift from the real tool output is covered only by the database tests and a manual look when a tool changes.
- `tasks.json` gains machine-checkable fields: `expect_status` (a list, so E39 accepts `rejected_request` or a rent check (`rejected_by_human`, because the scripted human rejects)), `expect_tools` and named checks. Judges are deterministic Python, never an LLM.
- One `LLMClient` per task, all sharing one `CallBudget`, so the per-run backoff and limits are per task.
- Outcomes: `pass`, `fail`, `skipped_not_built`, `no_recording`, `incomplete`, `error`. Only `pass` counts. The 15 Victoria-dependent tasks are `skipped_not_built`, reported separately and never as passes; AC-22 stays open.
- `LLMClient(keep_replies=True)` keeps up to 20 raw replies in memory so a judge can see the model's own first answer (E37 `guard_fired`). It is eval-only: the CLI and API never pass it, the list is never logged, recorded or checkpointed, and it dies with the per-task client.
- The runner prints one README row per provider and never writes the README (AC-78). The review-commit step runs the replay evals and blocks on a regression; evals are not in pytest.

## Alternatives rejected
- Synthetic rows in a throwaway Postgres with the MCP server in process: truly end to end, but a public user needs Postgres binaries, it is slower and it needs a snapshot builder. Tool and SQL behaviour is already covered by the database tests.
- Running against the dev database: needs secrets, the data is not synthetic, and every data change breaks every recording.

## Consequences
- Runs on a fresh clone with an empty environment.
- Downside: the fixtures skip MCP and SQL, so they can pass while the real SQL returns something else; the fixture-validation test and the database tests are the mitigation.
- Downside: recordings go stale when a prompt, schema or model changes; the review-commit step flags that and asks for a `--live` re-record.
- Reversible: yes.

## Amendment, 2026-12-22

The first quota or rate limit ends the run's model calls: that task is `incomplete`, every later runnable task has a new outcome, `not_run`, and the exit code is 4 (6, as `error`, for an unreadable budget). The graph catches these errors itself, so the runner reads them from the result's codes and from the client's record of an unanswered 429 (SPEC AC-32).

## Amendment 1 (2026-12-25, user)

The row is a history row for the table in `docs/RUNNING.md`, not the README. Tasks carry a `category`, and `scripts/results.py` writes the README table from them. A complete `--live` run of `evals/tasks.json` with no task in `error` or at a run limit also writes `evals/live.json`, the one file the runner writes (SPEC AC-147).

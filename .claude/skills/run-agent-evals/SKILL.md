---
name: run-agent-evals
description: Run the FairRent agent eval tasks and update the eval results table. Use after changing the agent graph, prompts or tools.
---
1. Find eval tasks in evals/ (each: input text, expected tools and status, pass criteria). If none exist, stop and say so; do not invent tasks.
2. No database or MCP server is needed: the fixtures in evals/snapshot/ are the fixed data snapshot. Rebuild them with `python evals/build_snapshot.py` only when a fixture changes.
3. Run: `uv run python evals/run_evals.py --provider gemini --model <ID>` (replay by default). Tasks run through the real graph on the synthetic fixtures in evals/snapshot/ (no database or network). Record Langfuse trace ids where available.
4. Per task capture: pass/fail, expected tool calls, basis stated, no percentile from median data, any indicative range labelled as median-based and data-derived (never a fixed percentage), report cites only retrieved figures, approval pause reached, latency, token cost.
5. The runner PRINTS one README row per provider (AC-28); it never writes the README. Show the row to the user; after their review, paste it into the table under "Evals" in docs/RUNNING.md, replacing that provider's row (the latest of each only), then run `uv run python scripts/results.py`, which writes the one eval line in README.md. Mention any regression to the user. Victoria tasks are reported as skipped (k/34 passed, 15 skipped: Victoria pending), never as passes.
6. Compare with the previous run. Report regressions first, plainly. Do not hide failures or loosen criteria to pass.
7. Default is replay (zero calls, from evals/recordings). Real calls need `--live`, are throttled by the call budget and are recorded; after changing prompts, schemas or models, re-record. Never pass a guessed model ID: use scripts/list_models.py output.
8. Use `--provider {gemini,anthropic,ollama}`; run the same tasks for each requested provider and give one README row per provider with pass rate, steps, latency, tokens, cost. Free tier: $0 but daily quotas may stop a run; report that, never hide it. Paid providers cost money: state task count and rough cost first. Synthetic data only.
9. Run save-memory if results change status.

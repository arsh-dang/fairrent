---
name: run-agent-evals
description: Run the FairRent agent eval tasks and update the eval results table. Use after changing the agent graph, prompts or tools.
---
1. Find eval tasks in evals/ (each: input text, expected tools and status, pass criteria). If none exist, stop and say so; do not invent tasks.
2. No database or MCP server is needed: the fixtures in evals/snapshot/ are the fixed data snapshot. Rebuild them with `python evals/build_snapshot.py` only when a fixture changes.
3. Run: `uv run python evals/run_evals.py --provider gemini --model <ID>` (replay by default). Tasks run through the real graph on the synthetic fixtures in evals/snapshot/ (no database or network). Record Langfuse trace ids where available.
4. Per task capture: pass/fail, expected tool calls, basis stated, no percentile from median data, any indicative range labelled as median-based and data-derived (never a fixed percentage), report cites only retrieved figures, approval pause reached, latency, token cost.
5. The runner PRINTS one history row (AC-28, AC-147); it never writes a table. Show the row to the user; after their review, paste it into the table under "Evals" in docs/RUNNING.md, replacing the row of the same model and mode, then run `uv run python scripts/results.py`, which writes the README's table and live line. A complete `--live` run also writes `evals/live.json`: commit it. Mention any regression to the user. Victoria tasks are reported as skipped, never as passes.
6. Compare with the previous run. Report regressions first, plainly. Do not hide failures or loosen criteria to pass.
7. Default is replay (zero calls, from evals/recordings). Real calls need `--live`, are throttled by the call budget and are recorded; after changing prompts, schemas or models, re-record. Never pass a guessed model ID: use scripts/list_models.py output.
8. Use `--provider {gemini,anthropic,ollama}`; run the same tasks for each requested provider and give one history row per provider; report steps and cost from the run summary. Free tier: $0 but daily quotas may stop a run; report that, never hide it. Paid providers cost money: state task count and rough cost first. Synthetic data only.
9. Run save-memory if results change status.

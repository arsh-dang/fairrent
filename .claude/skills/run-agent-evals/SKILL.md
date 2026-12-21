---
name: run-agent-evals
description: Run the FairRent agent eval tasks and update the README results table. Use after changing the agent graph, prompts or tools.
---
1. Find eval tasks in evals/ (each: input text, expected tools and status, pass criteria). If none exist, stop and say so; do not invent tasks.
2. Confirm DB and MCP server are reachable and the dataset is loaded. Use a fixed data snapshot so runs are comparable.
3. Run: `uv run python -m evals.run` (adapt once the runner exists). Record Langfuse trace ids where available.
4. Per task capture: pass/fail, expected tool calls, basis stated, no percentile from median data, any indicative range labelled as median-based and data-derived (never a fixed percentage), report cites only retrieved figures, approval pause reached, latency, token cost.
5. Update the results table in README.md under "Eval results": one row per task, with date, result, notes. Keep older rows; mark regressions.
6. Compare with the previous run. Report regressions first, plainly. Do not hide failures or loosen criteria to pass.
7. Default is replay (zero calls, from evals/recordings). Real calls need `--live`, are throttled by the call budget and are recorded; after changing prompts, schemas or models, re-record. Never pass a guessed model ID: use scripts/list_models.py output.
8. Use `--provider {gemini,anthropic,ollama}`; run the same tasks for each requested provider and add one README row per provider with pass rate, steps, latency, tokens, cost. Free tier: $0 but daily quotas may stop a run; report that, never hide it. Paid providers cost money: state task count and rough cost first. Synthetic data only.
8. Run save-memory if results change status.

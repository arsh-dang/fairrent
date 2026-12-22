# 4. Use LangGraph instead of a framework-free loop

Date: 2026-12-20
Status: Accepted. Refined by ADR-0007 (the `llm.py` client is now a provider-agnostic `LLMClient`).

## Context
FairRent (then named CompSight) is a multi-step workflow with two bounded loops (retry 3, revise 2) and a human pause that may last days. The author previously built [agent-from-scratch](https://github.com/arsh-dang/agent-from-scratch): a minimal tool-calling loop on the Anthropic SDK with no framework, step/time/cost limits, tools that never raise, JSONL cost logs, an MCP client with an allowlist, and an eval script. That loop is a single model-driven tool-use cycle that runs to completion in one process. FairRent's graph is mostly deterministic edges between named nodes, and it must survive a restart while waiting for approval.

## Options considered
1. **LangGraph.** Explicit nodes and edges, built-in `interrupt()` and checkpointing (Postgres), conditional routing, tracing hooks. Cost: a dependency and its abstractions; checkpoint and interrupt semantics must be learned and tested; version churn risk.
2. **Framework-free loop, reusing agent-from-scratch.** Full control, tiny dependency surface, already has limits, logging and evals. Cost: must hand-build durable pause/resume, state persistence, routing and visualisation. It is a model-driven loop, so deterministic nodes and fixed edges would be extra code on top.
3. **Hybrid: LangGraph for orchestration, agent-from-scratch ideas inside nodes** (cost accounting, never-raising tools, step limits). More ideas reused, no code coupling.

## Decision
We will use LangGraph (option 3). Nodes call a thin `llm.py` client and keep the earlier project's rules: limits on cost, calls and time; tools return structured errors; every call logged with tokens and cost. Business logic lives in plain functions that nodes call, so moving to a hand-written loop later is possible.

## Consequences
- Durable human approval and routing come from a tested runtime instead of new code.
- Real downside: lock-in to LangGraph's state and checkpoint model; upgrades can break checkpoints, and debugging runs through framework internals.
- Downside: less learning value than writing the loop by hand, and the agent-from-scratch eval harness cannot be reused as is.
- Adds `langgraph-checkpoint-postgres` as a dependency (not yet in pyproject).
- Reversible with moderate cost: node logic and MCP tools are framework-agnostic; graph wiring and checkpointer are not.

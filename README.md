# FairRent

An AI agent that checks whether an asking weekly rent is fair, and drafts a report a human approves.

Enter a suburb or postcode, bedrooms, dwelling type and asking weekly rent. A LangGraph agent gathers recent rental data through a custom MCP server, compares the asking rent with similar rentals nearby, and drafts a report: where the rent sits, a fair range where the data supports one, nearby cheaper areas and negotiation points. A human approves before it is final.

Formerly named CompSight (sales comparables). The repository directory is still `compsight`.

**Stack:** Python, uv, LangGraph, FastAPI, Postgres, FastMCP, Langfuse, Next.js (later). LLM layer: LangChain chat models behind one config value (`MODEL_PROVIDER` + `MODEL_NAME`): Gemini (default), Anthropic or Ollama. The LLM only parses the request and writes the report; every median, range and percentile is computed in SQL and Python.

**Status:** design only. See `docs/SPEC.md`, `docs/ARCHITECTURE.md` and `docs/PROJECT_MEMORY.md`.

## Data (v1, licences to be verified before loading)

| State | Source | Basis | Start region |
|---|---|---|---|
| NSW | Fair Trading rental bond lodgements | record, by postcode | Newcastle, Lake Macquarie |
| VIC | Homes Victoria Rental Report | moving annual median | Greater Geelong |

Medians cannot give a percentile or spread, so reports for median data omit them and say why. Licence terms are stated by the project owner and not yet verified (ADR-0006). Raw data files are never committed. Reports are general information, not advice.

## LLM provider and data note (read before using real input)

The default provider is the Gemini API free tier. Google's official pricing page lists "Used to improve our products: Yes" for the free tier and "No" for the paid tier ([source](https://ai.google.dev/gemini-api/docs/pricing), checked by the project owner on 2026-12-20), and humans may review free-tier data. So:

- During development use **only test or synthetic inputs**.
- Real users require a paid key or a local model (Ollama). The app refuses to start with `MODEL_TIER=free` and `ALLOW_REAL_USER_DATA=true`.
- `MODEL_NAME` has no default: set it explicitly. API keys live only in `.env`, never in logs, traces, checkpoints or errors. Request text is replaced by a placeholder after parsing.
- Free-tier quotas are small and per project. A 429 is retried with backoff; a daily-quota error stops with a clear message.

Details: `docs/adr/0007-provider-agnostic-llm-layer.md`.

## Eval results

Compare providers with `run_evals --provider {gemini,anthropic,ollama}` (not built yet). Synthetic data only. A run stopped by a quota is reported as incomplete, never as a pass.

<!-- run-agent-evals updates this table -->
| Date | Provider | Model | Tier | Run | Pass rate | E23-E30 | Avg LLM calls | Latency | Tokens | Cost |
|------|----------|-------|------|-----|-----------|---------|---------------|---------|--------|------|

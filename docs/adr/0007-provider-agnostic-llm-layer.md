# 7. Provider-agnostic LLM layer with Gemini free tier as the development default

Date: 2026-12-20
Status: Accepted
Refines: ADR-0004 (its `llm.py` client). Supersedes nothing; ADR-0004 stays Accepted.

## Context
The LLM does two jobs only: `understand_request` (parse text into a validated `Request`) and `draft_report` (write markdown from tool results). All maths is deterministic SQL and Python. Development should cost $0. The user chose the Gemini API free tier as the default, with Anthropic and Ollama as alternatives and evals that compare providers. The earlier plan assumed Claude Sonnet and a $0.25 dollar cap per run, which means nothing for free calls.

Free-tier data use: Google's official Gemini API pricing page lists "Used to improve our products: Yes" for the free tier and "No" for the paid tier (https://ai.google.dev/gemini-api/docs/pricing). Verified by the user from that page on 2026-12-20; the assistant has not fetched it independently. Free-tier prompts and responses may therefore be used by Google, with possible human review.

Rate limits: quotas are per project, not per API key. Requests-per-day (RPD) resets at midnight Pacific; per-minute limits clear in seconds. The project's actual free-tier RPM and RPD are pending (the user will paste them from AI Studio). Other 429 details came from secondary sources and are unverified.

decision-advisor (2026-12-20) recommended option A, medium confidence, with conditions; it agreed with the user's choice. Security, architecture and spec reviews (2026-12-20) tightened the guard, redaction and budget rules, now in SPEC §12.

## Model choice and limits (2026-12-21)
Read by the user from their AI Studio free-tier limits page on 2026-12-21 (not independently checked by the assistant):
| Role | Model (as named by the user) | Limits |
|---|---|---|
| Default | Gemini 3.5 Flash Lite | 15 RPM, 250K TPM, 500 RPD |
| Fallback | Gemini 3.1 Flash Lite | same |
| Optional report writer, only if evals show Flash Lite reports are weak | Gemini 3.8 Flash | 5 RPM, 20 RPD |
Other Gemini text models are 20 RPD on this project, too low for evals.
- These limits **change** and are **per project** (and per model); treat them as inputs, not constants. RPD resets at midnight Pacific.
- Exact API IDs were not guessed. The user ran `scripts/list_models.py` (models.list, filter "flash-lite") on 2026-12-21 and it returned: `gemini-2.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.1-flash-lite-image`, `gemini-3.1-flash-lite-preview`, `gemini-3.5-flash-lite`, `gemini-3.8-flash-lite-tts`, `gemini-flash-lite-latest`.
  - Default `MODEL_NAME`: `gemini-3.5-flash-lite`. Fallback: `gemini-3.1-flash-lite`.
  - Not chosen: the `-preview`, `-image` and `-tts` variants (not stable text models), `gemini-flash-lite-latest` (a moving alias; this ADR requires pinned names) and `gemini-2.5-flash-lite` (older, not in the plan).
  - The Gemini 3.8 Flash ID is not in this list (the filter was "flash-lite"); list again with `--contains 3.8` before using it.
  - `MODEL_NAME` is still a required setting with no built-in default. The user sets it in `.env`.
- Client defaults leave headroom: 12 RPM (limit 15) and a 480 calls/day cap (limit 500), configurable. 3.8 Flash would need its own lower settings (RPM 4, cap 18 suggested).
- TPM (250K) is not enforced client-side yet; the per-run token cap (SPEC section 12) is the planned guard: counters exist (Amendment 2) but nothing enforced it until Amendment 4.

## Options considered
1. **Gemini free tier by default through a thin wrapper over LangChain chat models** (gemini, anthropic, ollama). $0 to develop, easy provider comparison, `langchain-core` already arrives with LangGraph. Cost: free-tier data exposure, changing quotas and model names, provider differences leaking through the abstraction.
2. **Claude Sonnet by default, Gemini and Ollama optional.** No training exposure and matches the earlier plan, but every run costs money.
3. **Ollama by default.** No third party sees prompts and $0, but needs local hardware, structured output is weaker and evals are slow.
4. **Each provider's own SDK, no LangChain.** Full control, three integrations to maintain.

## Decision
We will use option 1. The detailed rules and numbers live in SPEC §12; this ADR records the reasoning.
- Config: `MODEL_PROVIDER` (default `gemini`), `MODEL_NAME` (**required, no default**: startup refuses if unset, so nothing runs on a guessed model name), `MODEL_TIER`, `ALLOW_REAL_USER_DATA` (strict boolean, default false). The intended Gemini default is a stable (non-preview) Flash-Lite model; the exact ID is pinned once the user confirms it from AI Studio.
- Provider/tier pairs are validated (ollama is `local` only, anthropic is `paid` only, gemini is `free` or `paid` with explicit paid confirmation). `free` with real-user data refuses to start. This guard is a tripwire on what the operator declares; it cannot detect a free key labelled paid.
- Keys live only in `.env`, as `SecretStr`. Nodes call a thin `LLMClient` in `agent/llm.py`; LangChain imports are allowed only there and in `tracing.py`, enforced by lint.
- Retries: LangChain's are off; the client does bounded backoff on 429 and transient errors, counts every attempt against the call and token caps, never hangs, and fails fast on a per-day quota with a clear message.
- Redaction: one boundary (`redact.py`) scrubs keys (Gemini, Anthropic, Langfuse) by value and pattern from exceptions, logs, checkpoints, API errors and Langfuse payloads. It is built and tested before the first real LLM call.
- Deterministic maths: the LLM never computes a number; a mocked-LLM test proves report figures equal computed stats.
- Cost: a pricing table per model with a check date; free calls cost $0 and tokens are still logged; unknown cloud models are an error.
- Call budget: `LLMClient` meters every call through a shared, file-locked `CallBudget` (RPM window plus a daily counter per model, Pacific-date reset) and stops with a clear message before the daily cap.
- Evals: `run_evals --provider` compares providers on the same synthetic tasks; default is `--replay` from recorded responses (zero calls); real calls need `--live`, are throttled by the budget and are recorded; quota-stopped runs are reported as incomplete.

## Consequences
- Development is free and providers can be compared on the same tasks.
- Real downside: on the free tier, prompts may be read by humans and used for training. Only synthetic or test inputs are allowed until a paid key or local model is configured, and the guard is a config tripwire, not proof.
- Downside: recordings go stale when prompts, schemas or models change; a replay pass proves the pipeline, not the current model. Re-record with `--live` after such changes (hash keys make stale entries a clear "no recording" failure, not a silent pass).
- Downside: free quotas are small and per project, so one anonymous client could exhaust them for everyone, and full eval runs may hit the daily limit and be incomplete. Results can vary across providers and runs.
- Downside: the abstraction hides differences in structured-output, usage-reporting and error behaviour across providers; the Anthropic and Ollama behaviour is not yet verified.
- Downside: a leaked key or SDK error text could expose a secret; redaction needs adversarial tests (SPEC AC-26).
- Downside: all three provider packages install unconditionally, widening the dependency surface; accepted for v1, revisit with optional extras. Dependency audit in CI is a next step.
- Changes the earlier Claude Sonnet default; Anthropic remains supported.
- Reversible: yes. The provider is config and the wrapper is the single coupling point.

## Amendment 1 (2026-12-21, DECISION K6)
The LLM never computes numbers, and now it never decides the verdict either. The verdict (direction below/within/above from the band, plus the asking-vs-median figure) is computed in code and passed to the draft step as a fixed field with a ready sentence; the writer copies it. The draft check rejects any draft whose verdict direction or figure does not match. This closes the gap where the check only required a verdict word to appear somewhere in the draft.

## Amendment 2 (2026-12-22, DECISION K11 step 1)
The LangChain backend now normalises replies. A reply is a string or a list of parts, and only the `text` of `type: text` parts is kept, joined in order. Other parts, `extras` and signatures are dropped before anything is logged or recorded. Gemini returns the list form, so the first live run failed at `understand_request`.
Token counts are read from the reply's `usage_metadata`, accepted only when input, output and total are all integers between 0 and 10^9. They are added to per-client totals; replayed calls add none; usage is never estimated. A run summary prints calls, tokens (or "not reported") and time on every exit path.
Gemini is built without `temperature`, because the model ignores it; Anthropic and Ollama keep `temperature=0`.
Counting is not enforcing. `max_tokens_per_run`, `max_cost_usd` and the pre-call token check are still not built (SPEC AC-20), so "TPM is not enforced client-side" still stands.
Not changed: structured output (`with_structured_output`) and a rules-first parser are K11 step 2 and need their own amendment.

## Amendment 3 (2026-12-22, DECISION K12)
The model no longer decides alone whether a message is a rent check. After a `legal_advice: true` rejection, `rules.complete_rent_request` decides in code that a message is a rent check when the model reported area, bedrooms, dwelling type and asking rent, `legal_advice` is exactly `false`, and each field literally occurs in the raw message (whitespace and case folded; signs are never read): the area as a whole word or number of at least 3 characters, then, with the area's text taken out, the asking rent and the bedrooms as two different numbers (bedrooms may be a word zero to six or "studio"). If any condition fails the guard does not fire and the model's `is_rent_check` decides as before, so nothing is rejected that was not rejected earlier. The prompt also no longer requires a question ("2-bed unit in 2300, $520/week" is a rent check).
Why: the first two live runs showed the model extracting every field correctly yet rejecting a statement-form request. A model-invented field cannot trigger the guard because it must appear in the user's own text.
Deferred (user, K12): the rules-based parser waits until after K2, and the draft step gets no structured output; the structured parse for the request step needs its own go-ahead.
Accepted risk: a message that is also something else but contains a complete request (a poem about a 2-bed unit in 2300 at $520) is treated as a rent check; tools are read-only, inputs are validated, and a human approves every report. The only model-decided rejection left on this path is `legal_advice`; if live evals show it missing legal requests, add a deterministic keyword reject.

## Amendment 4 (2026-12-22, DECISION K20)
Per-run limits are now enforced, in two layers. Limits live in code (`agent/limits.py`, one frozen `RunLimits`: 12 calls, 60,000 tokens, $0.25, 120 s active); a caller may only lower them. Usage lives in `AgentState` (`llm_calls`, `tokens_in/out/total`, `tokens_estimated`, `cost_usd`, `active_s`, `limit_hit`), so it survives a restart. A graph and its `LLMClient` serve one run at a time (the client keeps `last_report` for the call in progress); the API must build one client per run or serialise runs per client.
1. LLM gate: `LLMClient.complete(prompt, allowance)` checks calls, time, tokens and cost before every attempt (retries included) and tokens and cost after every reply. The pre-call token check is a guard estimate (prompt UTF-8 bytes / 3 plus a fixed output reserve); it is never reported as usage. If a provider reports no usage the estimate is counted (fail closed) and flagged. This closes the old overshoot where the call cap was checked once before `complete()` and up to 3 retries could follow.
2. Graph: a node wrapper adds the time spent inside each node to `active_s` and ends the run `error`/`LIMIT_TIME` at the cap. The wait for the human is outside every node, so it is not counted; a redraft after `revise` is. Tool calls get the smaller of 30 s and the time left; a tool timeout is `TIMEOUT`, not `INTERNAL`.
Paid tiers stay refused until the user supplies prices; the free tier counts $0. Options not taken: counters checked only between nodes (retries and tool calls overshoot, counters lost on restart) and a watchdog in each caller (cannot stop a node cleanly, logic copied three times). Reversible: yes, before the Postgres checkpointer stores the new state fields.

## Amendment 5 (2026-12-22, DECISION K23)
The draft check was too strict, not the draft: it rejected a correct draft because the asking-vs-median figure appeared in both the Verdict and a negotiation point (the first E1 live run). New rule: every occurrence of the figure, and every other number, must exactly match the facts; repetition is allowed and a mismatch fails. The verdict sentence must appear exactly once.
The writer's job shrinks to match. Code renders the headline sections (Subject, Verdict, Where this rent sits, Fair range, Nearby cheaper areas) from the facts, so the model can no longer drop, reword or duplicate them. The model writes only `## What this means` and, when allowed, `## Negotiation points`, and must not write a verdict sentence. The check runs on the assembled draft. The one redraft now receives the rule that failed and the offending sentence, because the first live run showed the model ignoring a bare "fix that".
Consequence: the draft prompt changed, so every recorded draft is stale and must be re-recorded with `--live`. Reversible: yes.

## Amendment 6 (2026-12-22, DECISION K37)
A structured `request` from the API makes no parse call ([ADR-0021](0021-structured-request-input.md)): code takes the typed values, and only drafting reaches the model. The K12 rule for deciding a rent check applies to free text only.

## Amended by ADR-0023

The model now writes only negotiation points, and is not called for a draft without them. ([ADR-0023](0023-unusually-low-verdict-and-code-written-explanation.md))

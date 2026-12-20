# Build Log

Append-only. Newest first. Entries: date, what, why. Decisions: advisor recommendation, user choice, overridden yes/no.

## 2026-12-20: Decision: Gemini free tier default via provider-agnostic LLM layer (ADR-0007)
- Advisor (opus): recommended A (Gemini default through a thin LLMClient over LangChain, with conditions), medium confidence; agreed with main session. Added: MODEL_TIER guard refusing free tier with real-user data, LangChain retries off, unknown model in pricing table is an error, pinned model names, AC-22 names provider. Corrections: ADR-0004 stays Accepted (refined, not superseded); CLAUDE.md told agents to use Bash for .env.example, which bypasses the deny rule, so removed.
- User choice: Gemini default, anthropic and ollama supported. Overridden: no.
- Applied: ADR-0007, SPEC (§12 LLM layer, limits, failure modes, AC-24..28), ARCHITECTURE invariants 15-17 and diagram, README data note and eval table, .env.example, pyproject deps, run-agent-evals skill, CLAUDE.md.
- Not applied: deny rules cover only the Read tool, so GEMINI_API_KEY is not protected from Bash reads; settings hardening awaits the user.

## 2026-12-20: Decision: pivot CompSight (sales) to FairRent (rent)
- Advisor (decision-advisor, opus): recommended A, full pivot with NSW adapter first, medium confidence; agreed with main session; added fair-range rule, granularity checks, no cross-basis ranking, negotiation points as general information.
- User choice: A; name FairRent. Overridden: no.
- Applied: SPEC and ARCHITECTURE rewritten, ADR-0006 written, ADR-0003 marked Superseded, README, CLAUDE.md, pyproject, skills (new add-state-source; load-dataset, add-mcp-tool, run-agent-evals adapted), data-reviewer agent updated, PSI sales plan and licence question dropped.
- Note: record-decision is user-invoked only; its steps were done manually at the user's request.
- Reviewers run (spec, security, architecture, data). Applied: tool params, retry ladder, envelope exemptions, bedrooms_key, dedupe/reload rules, percentile mid-rank, window anchoring, privacy suppression at n<8, eval rewrite on a synthetic snapshot, .gitignore data formats, ADR cross-ref. Deferred to user: approval auth, PII/Langfuse, spend caps, settings.json hardening.

## 2026-12-20: Spec, architecture, ADRs 0003-0005
- Researched NSW PSI and Victorian sales sources. Official pages returned HTTP 403; findings are from third-party sources and unverified.
- decision-advisor brief on data source: recommended NSW PSI (medium confidence). User chose NSW but moved region to Newcastle + Lake Macquarie. Full record-decision entry pending licence confirmation.
- Wrote docs/SPEC.md, docs/ARCHITECTURE.md, ADR-0003 (Proposed), ADR-0004, ADR-0005.

## 2026-12-20: Harness setup
- Created CLAUDE.md, memory doc, hooks, skills, agents, ADR 0001 and 0002.

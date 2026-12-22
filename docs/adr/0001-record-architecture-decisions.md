# 1. Record architecture decisions

Date: 2026-12-20
Status: Accepted

## Context
FairRent (then named CompSight) is built across many sessions with an AI coding agent. Context is lost between sessions, and reasons behind choices are easy to forget or silently reverse.

## Options considered
1. **Nygard-style ADRs** in `docs/adr/`, numbered, one file per decision.
2. **Free-form decisions in the README or memory doc** only.
3. **No formal record**; rely on git history.

## Decision
Use option 1. Each ADR has Context, Options considered, Decision, Consequences. ADRs are never deleted; a changed decision gets a new ADR that supersedes the old one.

## Consequences
- Decisions are searchable, reviewable and linkable from PROJECT_MEMORY.md.
- Agents can check proposed changes against accepted ADRs.
- Downside: overhead per decision, and ADRs rot if superseded ones are not marked. Mitigated by limiting ADRs to critical decisions (see ADR-0002).

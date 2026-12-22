# 19. Web frontend as a token-holding loopback proxy
Date: 2026-12-22
Status: Accepted (decision K32, user)

## Context
The browser must never see `FAIRRENT_API_TOKEN`, yet the frontend has to call the API, which can approve reports. Run approval screens need structured figures, and the CSP must be strict.

## Options considered
- Token: a web env file (a second copy to protect) or `fairrent web` passing it from the settings the CLI already loads.
- Data: parse the draft markdown (brittle) or a code-built `view` from the API (ADR-0017 Amendment 1).
- CSP: `unsafe-inline`, or a per-request nonce.
- Components: a headless library, or native controls.

## Decision
We will run Next.js (App Router) as a proxy on 127.0.0.1, started by `fairrent web`, which adds the bearer header server-side. It forwards only the four API routes, checks the exact Host and Origin, accepts only UUID run ids and bodies up to 4 KB, passes allowlisted headers, relays the event stream uncompressed and closes the upstream when the browser leaves, and logs codes only. CSP uses a per-request nonce set in `proxy.ts`, so pages render dynamically. No headless primitives: native controls cover these screens. The frontend needs Node and pnpm to build; `fairrent web` runs the installed `next` binary directly and replaces itself with it, so no package manager sees the token and stopping the command stops the server.

## Consequences
- Good: one copy of the token, a fixed bind address, no model or database secret near the web process.
- **Accepted risk:** any local process that can reach the web port can approve a report. The browser is protected from other sites by the Host and Origin checks; other programs on the machine are not stopped.
- **Upgrade path, required before any non-local use:** a one-time launch link, printed by `fairrent web` as notebook servers do, which sets an `HttpOnly`, `SameSite=Strict` session cookie; requests without it are refused.
- Bad: pages cannot be static or cached.
- Bad: we own the keyboard and screen-reader behaviour of every control.
- Reversible: yes; the proxy and frontend can be replaced without changing the API.

## Stack (step 2, decision K31/K32)
Next.js 16 App Router, TypeScript strict (5.9: version 7 has no JavaScript API for the build and lint tools), pnpm with exact versions and no dependency build scripts. Tailwind 4 with every default removed and the theme generated from DESIGN.md (a test fails if they differ). Inter is served from the app through `next/font/local`, so neither the build nor the browser calls a font service. Vitest for unit tests; Playwright (dev only) for browser tests against the real API in replay mode (AC-105).

## Amendment 1 (2026-12-22, decision K36, user)
`--dev` removed from the token-holding launcher after a DNS-rebinding path to the Node inspector was reproduced. Next's development server answers its own paths before `proxy.ts` runs, so our Host check cannot cover them.

UI work uses plain `next dev` with no token, against a stub API. That server refuses to start with the token, and `scripts/no-inspector.cjs` stops it opening the inspector, which would otherwise give code execution (and so the env file) with or without a token. Next's MCP endpoint and its agent-file writers are off, and no editor is configured, because any web page could otherwise make the server open a local file in one. The token guard reads Next's phase, not the inherited `NODE_ENV`. A check in `pnpm check` covers each.

Remaining risk: while `pnpm dev` runs, a rebinding site could still reach Next's other development paths, such as reading source maps (no path found that runs code or writes files). Stop it when not in use. The built app is not affected.

## Amendment 2 (2026-12-22, decision K38, user)
Exception to "no storage": the client keeps the run id, a random UUID, in `sessionStorage`. Reason: there is no list of runs, so a reload would lose a run that already counted towards the hourly limit and may be waiting for approval. The id is kept once the run is accepted; a reload before the answer arrives still loses it. No renter text, value or report is stored; the browser clears it when the tab closes. A test holds `sessionStorage` to that one UUID.

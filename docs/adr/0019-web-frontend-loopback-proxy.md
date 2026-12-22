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

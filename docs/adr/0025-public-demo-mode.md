# 25. Public demo mode

Date: 2026-12-23
Status: Accepted (2026-12-24, by the user, after two rounds of review). Nothing is deployed. It supersedes ADR-0017 and ADR-0019 **for public mode only**; local mode is unchanged.

## Context
The app is built for one user on their own machine: a shared bearer token, one configured approver, a web server and API that listen on loopback only. A live demo has anonymous visitors.

The [Gemini API terms](https://ai.google.dev/gemini-api/terms) (effective 2026-03-23, read 2026-12-23) rule out serving visitors from a free key:
- "You may use only Paid Services when making API Clients available to users" in the EEA, Switzerland or the UK.
- Use is for "professional or business purposes, not for consumer use".
- On unpaid services "human reviewers may read, annotate, and process your API input and output".

## Decision

### No model in public mode
- `FAIRRENT_MODE=public`, off by default. Local behaviour, tests and evals do not change.
- Visitors get the code-written path only: real data, verdict, range bar, cheaper areas, caveats. No negotiation points, no model calls.
- Public mode holds **no model key at all**. Start-up fails if `GEMINI_API_KEY`, `GOOGLE_API_KEY` or `ANTHROPIC_API_KEY` is set, in the environment or the settings file, or if a model provider is configured. The error names the variable, never its value. The check reads the settings file before the allowlist drops unknown keys. The graph is built with an explicit `writer=False`: no model call, no points required, every other draft check unchanged (a change to the agent graph). A raising model client and no replay backend are the backstop.
- Public mode has its own settings loader: no model settings, and it keeps the refusal of tracing variables. `FAIRRENT_MODE` accepts only `local` or `public`, from the real environment; web and API both check it.
- Model-written drafts appear only in recorded examples: static pages, labelled "Recorded example" with "Made-up figures" where the recording used synthetic data. They call nothing.
- "Request changes" is not offered: with no writer there is nothing to rewrite. The visitor approves or rejects. This replaces the earlier preset-options requirement.

### Input
- The API accepts only the four form values. `message`, `notes` and `synthetic` are refused, and the decision is `approve` or `reject`. The web proxy forwards free text today, so the check is in the API.
- The area is typed text. It is matched to a known NSW postcode or suburb **before a run is created**; an unmatched value is refused and nothing is stored. Only the matched value is kept. The match uses the data-tool role, with no new grant to the API role, after the rate limit; it checks the area has data, and it defines what an ambiguous name does (choice 2).

### Who owns a run
- The first request sets a 256-bit random cookie: `__Host-` prefix, `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`, 24 hours. The run row stores its SHA-256 hash (new migration).
- Read, event stream and decision require the owner. Anything else answers 404, as an unknown run does.
- The run id is derived on the server from the owner and the idempotency key, so another visitor's id can never be replayed. A missing owner header, or a run with no stored owner, always denies. The owner is checked on the first read of a run in every route; the API role may insert the owner column, never update it.
- The report says the visitor approved it, never the operator's configured name.
- Approval still comes before any report is final.

### The web server is the only public door
- The API stays on `127.0.0.1` with its bearer token; the token never reaches the browser.
- In public mode the web server listens for the platform's proxy and accepts only the configured public host name and origin, in place of the loopback host check (ADR-0019). It sends HSTS.
- The web server takes the client address from the platform's header only, discards any such header of the visitor's own, and builds the owner and address headers itself on every request, never copying the browser's (the API hashes the address before storing it); it forwards no cookie to the API.
- One exact health path answers without the host check, without the API or database.

### Rate limit
No daily cap is needed without a model. Limits protect the machine and database:
- Per address (IPv6 by its /64; hashed with a secret salt): 20 runs an hour, 1 active run, 2 event streams; unmatched areas count. 120 other requests a minute, enforced in the web server.
- Global ceilings are set from measurement, not assumed higher: the API role allows 20 connections and two active runs plus requests already use about 17. A stream waits a bounded time for a connection, then answers 503. The hourly ceiling must also fit 24 hours of runs, with history, in the space left in Neon's 1 GB.
- Counters are in Postgres, so a restart does not reset them.
- Over a limit: 429 with a retry time.

### Data
- Runs and checkpoints expire after 24 hours (retention and approval time set by mode). An expired run is not readable even before it is deleted. The purge runs at start-up and hourly while the machine is awake, so a sleeping machine deletes at its next start; the privacy note says that. Spend rows go with their run.
- The database host may keep history for point-in-time restore; retention is set to 0 (see the history note below).
- Privacy note on the page: what is collected (area, bedrooms, type, rent; one cookie; a hashed address for limits), where it is held, 24-hour deletion, no account, no model reads it, the hosts (Fly.io, Neon) hold it and see network addresses, do not enter personal details, not advice.
- Logs hold no visitor input, cookie or address.
- The hosted database holds `rent.*` and `checkpoints.*` data. The `geo.*` boundary shapes are not copied (runtime reads none), so it is about 284 MB of the local 555 MB.
- TLS to Neon: `dbconfig` sets the root certificate for remote hosts, for every role including the data-tool child, and refuses a `-pooler` host. TLS is never weakened.
- Roles are created by SQL only, never in the Neon console (console roles can read and write everything). Public start-up refuses a runtime role with any membership, `CREATEDB`, `CREATEROLE` or `BYPASSRLS`, and refuses if a loader or admin password is present. The privilege tests run against a Neon branch before launch.
- A migration gives the API role statement, lock and idle timeouts.
- `fairrent migrate` cannot run against Neon today: it refuses remote and non-superuser admins, and migration 001 needs a superuser (choice 1).

## Hosting
Fly.io, one machine running the web server and API, and Neon Postgres in Sydney by its **direct** connection. Vendor pages read 2026-12-23:

| | Chosen | Not chosen |
|---|---|---|
| API | [Fly.io](https://docs.fly.io/about/pricing): $5 of usage a month with a card; shared-cpu-1x 512 MB $3.69, 1 GB $6.70 a month running (`iad` prices; Sydney below); egress $0.04/GB Asia-Pacific. A running machine keeps the background run | [Cloud Run](https://cloud.google.com/run/pricing): background work needs [instance-based billing](https://docs.cloud.google.com/run/docs/configuring/billing-settings) |
| Database | [Neon](https://neon.com/pricing): 1 GB and 100 CU-hours a month free, sleeps after 5 minutes, PostGIS, [Postgres 18](https://neon.com/docs/postgresql/postgres-version-policy), [Sydney](https://neon.com/docs/introduction/regions) | [Supabase](https://supabase.com/pricing): 500 MB free, paused after a week idle |
| Web | same machine: the API stays on loopback | [Vercel Hobby](https://vercel.com/docs/limits): the API would have to be public |

- [Pooled Neon connections lack session advisory locks](https://neon.com/docs/connect/connection-pooling), which the run lock uses; the direct connection is required and start-up refuses a `-pooler` host.
- Machine size: **1 GB** (user, 2026-12-24), stopping when idle and starting on a request, `min_machines_running = 0` (`fly.toml`, with a hard limit of 100 requests in flight).

### One user, three processes
The API, the data tools and the web server run as one non-root user. Each process that holds a database password makes itself non-dumpable (`hardening.py`), so the web server cannot read its environment. The flag is lost on exec: the data-tool process, started for each run, is readable for the few milliseconds of interpreter start-up. Closing that needs separate users under a root supervisor, which the non-root plan rules out. Accepted as a known limit.

### Measured 2026-12-24
`scripts/load_test.py`, arm64 container on a Mac, generated data about the size of the real set, database on loopback without TLS. Fly runs amd64, so figures carry about 25% headroom. Peak working set in MiB, sampled about twice a second (short spikes can be missed):

| Visitors at once | idle | 5 | 20 | 60 | 150 |
|---|---|---|---|---|---|
| 512 MiB limit | 207 | 429 | 475 | 512 (the limit) | OOM-killed |
| 1 GiB limit | 221 | 441 | 496 | 588 | 748 |

- 748 plus 25% is 935, inside 1 GiB with little to spare. 512 MiB is too small: 20 visitors plus 25% already exceed it.
- The frontend grows with traffic (to about 440); the API stays about 160 and each of the two working runs has a data-tool process of about 100.
- The frontend has no cap of its own on requests in flight: `fly.toml` sets the platform's hard limit to 100.
- A run takes about 10 seconds (median, start to approved) and keeps about 90 KB, hence the ceiling of 120 runs an hour from everyone together: about 260 MB over 24 hours. This counts tables and indexes, not the write-ahead history a host may also count; see the history note below.
- The cap of 64 connections to the API is a chosen bound, not derived from a measurement; it was in place for these figures.
- Run requests from everyone together are capped at 10,000 an hour (each is a row, kept one to two hours). A retry while the server is busy counts.

### Accepted risks (user, 2026-12-24)
- **Start-up window:** each data-tool process can be read by the web server's user for the few milliseconds before it protects itself. It needs code execution in the web server first.
- **Six addresses can use up everyone's hour:** 20 requests an hour each against 120 runs an hour together. The message then points to the recorded examples.

### Cost (Fly pricing read 2026-12-24)
<https://docs.fly.io/about/pricing>. The page computes prices from a formula in it: shared-cpu-1x with 1 GB is $6.70 per 30 days in `iad`, times 1.2692 in `syd`: **$0.0118 an hour, $8.50 per 30 days**. A stopped machine pays $0.15 per GB of root file system a month (image about 1.4 GB, under $0.21). Outbound data in Oceania $0.04 per GB; a shared IPv4 address is free. The page says a card gives $5 of usage a month on the Free plan (personal organisation).

| Awake a day | Machine | With stopped storage | Over $5 |
|---|---|---|---|
| 2 h | $0.71 | about $0.90 | no |
| 6 h | $2.13 | about $2.30 | no |
| 24 h | $8.50 | $8.50 | **yes, by about $3.50** |

Plus data out. Anything that keeps calling the site keeps it awake: **no outside uptime check**, and crawlers count.

### Waking
A container started on one CPU on a Mac had the web server ready in 2.5 to 3.5 s and the API in 3.7 to 4.7 s (three starts; a shared Fly CPU and waking Neon will be slower). So the web says it is waking and retries for up to a minute (SPEC AC-136). While stopped nothing is purged: an expired run is already unreadable and is deleted at the next start.

**A machine that cannot start** (2026-12-24, after Fly refused `syd`; SPEC AC-141): a page already loaded waits its minute and then shows the recorded example from its own code. A visitor arriving then gets Fly's error page: every page, the example included, is served by that one machine.

**Region** (2026-12-24): Fly refused to create a machine in `syd` ("deprecated"), though its regions page still lists it. Decided: check on 2026-12-24, -25 and -26; if it still cannot be used on the 26th, move the app and database to Singapore under a new ADR, keeping the Sydney Neon project until that works.

### Neon history and the certificate (before task 9)
- Read 2026-12-24: <https://neon.com/docs/introduction/plans> gives the free plan 1 GB of storage per project, and restore history as a separate line, free, up to 6 hours and capped at 1 GB of history. So history does not appear to count toward the 1 GB (the pages do not say so outright), and at first retention was left at its default. **Superseded the same day (user): retention is set to 0**, since the rent data reloads from its source and a deleted visitor run should not stay recoverable. This gives up point-in-time restore. To be confirmed in the console before launch (it read 6 hours on 2026-12-24).
- `hosted-setup` from the Mac: `FAIRRENT_DB_SSLROOTCERT=/etc/ssl/cert.pem` (Neon's chain ends at ISRG Root X1 / X2; that file holds both). Used against Neon on 2026-12-24. Do not use `system` with psycopg's bundled libpq.

### Deploy
`fly deploy --ha=false`. Without it Fly creates two machines (<https://docs.fly.io/launch/scale-count>), and the limits and running checks live in one process.

## Threat model
| Threat | Control |
|---|---|
| Read or decide another's run | owner cookie on every run route; 404; scoped idempotency key; a test per route |
| Cross-site request | `SameSite=Lax`, the Origin check, JSON bodies only |
| DNS rebinding or wrong host | exact public host name accepted |
| Prompt injection, quota theft | no model and no key |
| Text injection into a report | only matched postcodes, numbers and fixed choices are accepted |
| Database exhaustion | per-address and global limits; statement timeouts on both runtime roles; expiry; weekly manual check of size and compute hours |
| Spoofed client address | platform header only; the machine takes traffic only through the platform |
| Secret leak | host secret store; never in the image, repository or logs; built-bundle scan stays |
| Database exposure | TLS with certificate check (ADR-0012); no superuser at runtime; data-tool role read-only; API role without `CREATE`, separate purge role (choice 3) |
| Personal data kept | four values only; 24-hour expiry; no addresses in logs |
| Supply chain | actions and base images pinned by SHA or digest; frozen lockfiles; non-root container |
| Operator's machine or data | the hosted database is a separate copy of public data |

## Deploy, rollback, monitoring
Written 2026-12-24, not yet run: `.github/workflows/deploy.yml` and `docs/runbooks/deploy.md` (SPEC AC-140).
- **Deploy:** started by hand, from `master`, only for a commit whose CI passed; the GitHub environment `production` requires the owner's approval and holds a deploy token limited to the one app. One machine (`--ha=false`, checked after). Migrations are a separate hand-run step with credentials that are not on the machine.
- **Rollback:** the same workflow redeploys an earlier image of the app. Migrations only add, so old code still runs. Kill switch: scale to no machine.
- **Monitoring:** a health route that does not touch the database; no outside uptime check (it would keep the machine awake); a weekly look at Fly's metrics, Neon's usage and the day's run counts. **No automatic alerts**: Fly has none built in, and none are set up.
- **Agents:** this project's settings deny `fly`, `flyctl`, `gh workflow run`, `gh secret`, `gh variable` and `gh api` environment calls (2026-12-24). Not every route: the dispatch API, `gh run rerun` and GraphQL are not covered, and any rule can be worked around; signing `fly` out after setup is the stronger control, and `gh` stays signed in.

## Done by hand by the user
1. Fly.io account and card; the app; a deploy token; the machine's secrets (`fly secrets set`), typed by the user.
2. Neon account; a Sydney project; the database passwords.
3. GitHub: a deployment environment holding the deploy token.
4. Repository visibility: decided, public (2026-12-24).
5. Optional domain and DNS records; a `fly.dev` name needs none.
6. No Google account, project or key.

## Choices (user, 2026-12-23)
1. **Hosted schema:** a separate hosted baseline and an admin command that needs no superuser, `verify-full` only. A new ADR records it and amends ADR-0013. Local migrations are unchanged.
2. **Area matching:** the list of matched areas is loaded at start-up with the data-tool role, and reloaded only by a deploy.
3. **API role:** a separate, least-privilege purge role; the API role has no `CREATE` at run time.

Recorded examples are fixed content on a page that still renders per request; the content security policy is not relaxed.

## Consequences
- Good: no model cost, key or terms exposure; no visitor text reaches any third-party model; local mode untouched.
- Bad: visitors never see the agent write live; the agent part of the project shows only in recorded examples and the code.
- Bad: approval by an anonymous visitor shows the pause, not an independent check.
- Bad: a second mode roughly doubles the API's security tests.
- Reversible: yes. Delete the app and hosted database; the added column can stay.

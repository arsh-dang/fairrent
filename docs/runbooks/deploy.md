# Deploy, rollback and monitoring (public demo)

ADR-0025, ADR-0026, ADR-0027, SPEC AC-138 and AC-140. First deploy 2026-12-24; rollback drill run by the owner 2026-12-25. Commands marked *you* are typed by the owner in their own terminal; secrets never go to an agent or into a command line.

## Before the first deploy
- Neon: a project in **AWS Singapore (`aws-ap-southeast-1`)**, Postgres 18, with schema, roles and data (below). Settings > Postgres > History window must read **0**: the privacy page depends on it.
- The GitHub environment `production` exists (made 2026-12-24): the owner is its required reviewer and only `master` may use it. Verify in Settings > Environments, or `gh api repos/arsh-dang/fairrent/environments/production`; the approval gate is only as good as that setting. Admins can bypass it unless "Allow administrators to bypass" is unticked there.

## Neon project (*you*)
Do this in a terminal of its own and close it afterwards. You need `psql`, and the local `fairrent_dev_pg` container running with the rent data loaded.

1. Neon console > New project: Postgres **18**, region **AWS Asia Pacific (Singapore)**. The region cannot be changed later.
2. Settings > Postgres > History window: move the slider to **0**, Save.
3. Note the database name and the **direct** host (Connect, pooling off).
4. Schema and roles, from the repository, with new passwords:
   ```
   export FAIRRENT_DB_HOST=<neon direct host>
   export FAIRRENT_DB_NAME=neondb
   export FAIRRENT_DB_SSLROOTCERT=/etc/ssl/cert.pem
   export FAIRRENT_API_PASSWORD=$(openssl rand -hex 32)
   export FAIRRENT_TOOLS_PASSWORD=$(openssl rand -hex 32)
   export FAIRRENT_PURGE_PASSWORD=$(openssl rand -hex 32)
   uv run fairrent hosted-setup --admin-user neondb_owner
   ```
   Save the three passwords in your password manager: `print -rn -- "$FAIRRENT_API_PASSWORD" | pbcopy`, and so on.
5. Copy the rent data from the local database, in one transaction:
   ```
   read -rs "PGPASSWORD?Neon owner password: " && export PGPASSWORD
   docker exec fairrent_dev_pg pg_dump -U postgres -d fairrent_dev --data-only --no-owner \
     -t rent.nsw_bond_lodgements -t rent.vic_rent_medians \
     -t rent.suburb_postcode -t rent.postcode_adjacency \
   | psql "host=$FAIRRENT_DB_HOST dbname=neondb user=neondb_owner sslmode=verify-full sslrootcert=/etc/ssl/cert.pem channel_binding=require" \
     -q -v ON_ERROR_STOP=1 --single-transaction
   psql "host=$FAIRRENT_DB_HOST dbname=neondb user=neondb_owner sslmode=verify-full sslrootcert=/etc/ssl/cert.pem" \
     -c "select count(*) from rent.nsw_bond_lodgements" -c "select pg_size_pretty(pg_database_size(current_database()))"
   unset PGPASSWORD
   ```
6. When the passwords are saved: clear the clipboard (`pbcopy </dev/null`) and close this terminal, so that nothing started from it inherits them or points at Neon.
   On 2026-12-24 this gave 839996 rows and about 272 MB.

## One-time setup (*you*)
1. Fly.io account with a card; `brew install flyctl`, `fly auth login`.
2. Create the app. The name becomes `https://<app>.fly.dev`. If `fairrent` is taken, pick another and use it everywhere below:
   ```
   APP=fairrent
   fly apps create "$APP"
   ```
3. Give the app its settings. **If the app already has the Sydney settings, run this again before any deploy**, or it will use the old database. The three passwords come from your password manager; the token and address secret are new and need not be kept.
   ```
   read -rs "API?api password: "; echo
   read -rs "TOOLS?tools password: "; echo
   read -rs "PURGE?purge password: "; echo
   fly secrets import --stage --app "$APP" <<SECRETS
   FAIRRENT_API_PASSWORD=$API
   FAIRRENT_TOOLS_PASSWORD=$TOOLS
   FAIRRENT_PURGE_PASSWORD=$PURGE
   FAIRRENT_API_TOKEN=$(openssl rand -hex 32)
   FAIRRENT_ADDRESS_SECRET=$(openssl rand -hex 32)
   FAIRRENT_DB_HOST=<neon direct host>
   FAIRRENT_DB_NAME=neondb
   FAIRRENT_PUBLIC_HOST=$APP.fly.dev
   SECRETS
   unset API TOOLS PURGE
   ```
   `<neon direct host>` is in the Neon console under Connect, with pooling off; it has no `-pooler` in it. It is kept out of this public repository.
   Never put the Neon owner password or a model key on Fly: start-up refuses the loader and model settings.
4. The GitHub secret must be a **deploy token limited to this one app** (`fly tokens create deploy -a fairrent`), never your own login or an organisation token. Make it expire in 90 days and hand it to GitHub, pasting it at the prompt with its `FlyV1 ` prefix:
   ```
   fly tokens create deploy -a "$APP" --expiry 2160h
   gh secret set FLY_API_TOKEN --env production
   gh variable set FLY_APP_NAME --env production --body "$APP"
   ```
   Put a reminder in your calendar to replace it.
5. **Sign out: `fly auth logout`.** A signed-in `fly` on a machine where an agent has a shell can deploy, open a console on the app (which shows the database passwords) or change its secrets, with no approval. `gh` signed in as you can also start this workflow and approve it: approve only runs you started. `.claude/settings.json` denies these commands to agents in this project; they match command text, so they can be worked around (another path to `gh`, or `curl` with its token): sign out as well.

**Every later section that uses `fly` starts with `fly auth login` and ends with `fly auth logout`.**

## Deploy
1. The commit is on `master` and its CI run is green.
2. If `migrations/hosted/` changed since the last deploy, first run `fairrent hosted-setup` (*you*, as on 2026-12-24). It needs `FAIRRENT_DB_HOST`, `FAIRRENT_DB_NAME=neondb`, `FAIRRENT_DB_SSLROOTCERT=/etc/ssl/cert.pem` and the three role passwords exported, then `uv run fairrent hosted-setup --admin-user neondb_owner`, which asks for the owner password. It sets all three role passwords, so give it the current ones, typed at a prompt so none reaches the shell history (block below), and close the terminal afterwards. Hosted migrations only add: an older image must run on the newer schema.

   ```
   read -rs "FAIRRENT_API_PASSWORD?api password: "; echo; export FAIRRENT_API_PASSWORD
   read -rs "FAIRRENT_TOOLS_PASSWORD?tools password: "; echo; export FAIRRENT_TOOLS_PASSWORD
   read -rs "FAIRRENT_PURGE_PASSWORD?purge password: "; echo; export FAIRRENT_PURGE_PASSWORD
   ```

3. `gh workflow run deploy.yml`, then approve the waiting run in the Actions tab after checking the commit it shows.
4. The workflow fails unless `/healthz` answers and exactly one machine exists.
5. `/healthz` is the web server alone: **run one check on the site through to approval**, which also proves the API and database.

### Check after the first deploy (*you*)
- `fly machine list --app "$APP"`: one machine, region `sin`, 1 GB.
- `fly ips list --app "$APP"` shows a shared IPv4 and an IPv6. If not: `fly ips allocate-v4 --shared` and `fly ips allocate-v6`.
- In a browser: the landing page, `/privacy`, `/about`, `/robots.txt`; one check through to approval.
- `fly logs --app "$APP"`: no `config error`, no error lines, no address or suburb.
- Leave it alone for some minutes, confirm the machine shows `stopped`, then load the page and time the wake-up.
- The image was built and load-tested on arm64 only. This deploy is its first amd64 build: watch memory (below).

## Rollback
Fly has no rollback command; a rollback redeploys an earlier image (<https://docs.fly.io/blueprints/rollback-guide>). Database migrations are not undone, and only add, so old code still runs. The current `fly.toml` and secrets apply to the old image.

```
fly releases --app "$APP" --image          # pick the last good image
gh workflow run deploy.yml -f image=registry.fly.io/$APP:deployment-<id>
```
Give the image with its full `registry.fly.io/<app>:` prefix, or the run fails with "not an image of this app". The newest release is what is running now: pick an older one.

**Before approving, check `git diff <last good commit> <commit of the run> -- fly.toml`**: a rollback uses `master`'s `fly.toml`, whether or not CI passed for it. A rollback does not ask that `master`'s CI passed. If GitHub is unavailable: `fly deploy --app "$APP" --image <image> --rollback --ha=false`.

**Stop the site at once:** `fly scale count 0 --app "$APP"`. Bring it back with a deploy.
**A leaked deploy token:** whoever holds it can run their own image with every app secret, so revoking is not enough.
1. `fly tokens list --app "$APP"`, `fly tokens revoke <id>`.
2. Look at `fly releases --app "$APP" --image` and `fly machine list` for anything you did not deploy.
3. Rotate everything the app held: the three database passwords (`fairrent hosted-setup`), `FAIRRENT_API_TOKEN` and `FAIRRENT_ADDRESS_SECRET`.
4. Deploy a known-good commit, and give GitHub a new token.
**A leaked database password:** run `fairrent hosted-setup` again with new ones (it sets all three), then `fly secrets import`, then close that terminal.

## Rollback drill
Do it once, after the second deploy, when there are two images. Write the results in BUILD_LOG.md.

| Step | Expect |
|---|---|
| Note the time; `fly releases --app "$APP" --image` | two or more releases with images |
| Roll back to the previous image with the workflow, and approve | run succeeds; `/healthz` answers; one machine |
| One check through to approval | same result as before |
| Deploy the current `master` again | run succeeds |
| `fly scale count 0`, then load the page | the site is down |
| Deploy again | the site is back; one machine |
| Note the time | minutes from decision to restored service |

## Monitoring
**No automatic alert is set up.** Fly has no built-in alerting (<https://docs.fly.io/monitoring/metrics>). Nothing may call the site on a timer: that keeps the machine awake all month. Look weekly, and after a deploy or any report of trouble. None of this wakes the machine, except the database query, which wakes Neon briefly.

In <https://fly-metrics.net> (Explore), with the app's name:
| What | Query | Worry when |
|---|---|---|
| Answers by status, a day | `sum by (status) (increase(fly_edge_http_responses_count{app="<app>"}[24h]))` | many 429 or any steady 5xx |
| Memory left | `min_over_time(fly_instance_memory_mem_available{app="<app>"}[24h])` | under 150 MB |
| Killed for memory | `fly_instance_exit_oom{app="<app>"}` | ever |

In the Neon console: compute hours used this month (free: 100) and storage (free: 1 GB; about 272 MB is rent data).

Runs in the last day (rows live 24 hours), in Neon's SQL editor:
```
SELECT status, count(*) FROM checkpoints.runs GROUP BY status;
```
Fly's dashboard shows the month's spend; a machine awake all month is about $8.50.

To be alerted instead, add Grafana alert rules on the memory and status queries with an email contact point. Whether Fly's managed Grafana allows that is not checked.

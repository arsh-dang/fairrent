# 8. Automated source fetching with allowlisted HTTPS and quarantine

Date: 2026-12-21
Status: Accepted
Refines: ADR-0006 (sources and adapters). Supersedes nothing.

## Context
Source files were downloaded by hand into `data/raw/`. The user wants `uv run fairrent fetch [--source X] [--load]`: plain Python, no LLM, that finds the latest file for each source, stores it, records it, checks it, and optionally loads it. This is the first code with outbound network access and it feeds the rent tables, so a weak host check, a bad file name or an unchecked replaced file would reach the data unseen.

Facts checked on 2026-12-21 with one read-only request each to an allowlisted host (honest User-Agent, no redirects followed):
- DataVic CKAN `package_show` for the dataset exists and returns JSON: licence `cc-by` (CC BY 4.0), 27 quarterly resources, latest Jun 2026, metadata modified 2026-11-10.
- Every DataVic resource URL points to `www.dffh.vic.gov.au`, the host the user decided never to source from (restrictive site copyright), and it is not on the allowlist. So the Victoria files could not be fetched under the decisions then in force. Resolved the same day by the user: see Amendment B.
- The NSW bond page returns 200 HTML with direct links to `www.nsw.gov.au/sites/default/files/noindex/<yyyy-mm>/rentalbond_lodgements_<month>_<year>.xlsx` (93 file links).
- Earlier, the assistant's own web fetcher got HTTP 403 from official pages. The fetcher must fail clearly on 403, never evade.

decision-advisor (2026-12-21) recommended option B (the user's design plus hardening), medium confidence. The user chose B, with `--load` kept (refusing until adapters exist), TOML config, packaging for a `fairrent` command, and three value checks.

## Decision
- Config: `config/sources.toml` (stdlib `tomllib`; not YAML) with, per source: dataset page URL, discovery method (`ckan` or `html_links`), licence text, attribution, licence guard (CKAN `license_id`, or a licence page URL plus a marker phrase that must be present), file type, allowed content types, expected columns and header row, rent column, update frequency, and `enabled`.
- Network: `httpx` only. Exact-host allowlist (no suffix matching), https only, port 443 only, TLS verification never disabled, honest User-Agent, 30 s timeout, redirects followed manually with every hop re-checked (max 3), size capped while streaming (50 MB), content type checked. HTTP 403, 429 or any 4xx/5xx is a clear failure with no retry and no evasion.
- Files: names and paths are built by us; the source name and period are validated by regex; the resolved path must stay under `data/`; files are mode 0600; the manifest `data/manifest.json` is append-only and written atomically; a lock file stops concurrent runs.
- Flow: discover latest, download to quarantine, sha256, skip if equal to the last fetch of that source, run checks, then promote to `data/raw/<source>/<period>/` and append to the manifest, or leave in `data/quarantine/` with a report.
- Checks before any load (a finding quarantines the file, writes `data/drift/<source>-<date>.md` and exits 3): schema drift against the expected columns (order matters); row count changed by more than 30% against the last accepted file of the source; period not newer than the last accepted period; rent rows (see the amendment: bad rows are rejected and counted, and the file is quarantined only when more than 5% of rows are bad). A source with no expected columns yet is in learning mode: the file stays in quarantine and the report lists the observed columns.
- Licence guard: fetch refuses a source whose licence marker is missing or whose CKAN licence id changed.
- `--load` needs a registered adapter and loader; until then it exits with a clear message after a clean fetch. Loads go through the loader DB role with the 5% reject rule and delete-and-insert reload by `source_period`.
- Packaging: `package = true` and `[project.scripts] fairrent = "fairrent.cli:main"`. New dependencies: `httpx`, `openpyxl` (read-only header and value checks, zip expansion capped first); `respx` for tests.
- Tests use fixtures and respx mocks only.

## Consequences
- Value checks catch bad values in a replaced file; they cannot prove authenticity. A hostile file that passes all checks still loads, so `--load` stays explicit and the quarantine step is the review point.
- Victoria's files live on `dffh.vic.gov.au`. This was resolved by the user on 2026-12-21 (amendment B below).
- The licence marker for NSW depends on the wording of the NSW copyright page; if NSW rewords it, fetch refuses until the config is updated by a human.
- DNS rebinding is not handled beyond exact host names and TLS.
- Reversible: yes. Nothing loads without `--load`.

## Amendment 2026-12-21 (user decisions A and B)
**A. Rent rows, not a whole-file rent rule.** The first real run showed that the literal rule (any rent outside $50-$5,000 quarantines the file) would quarantine every NSW file: the November 2026 file has 31 of 24,222 numeric rents outside the range (21 below $50, 13 of them 0; 10 above $5,000, max $9,790) and 142 rents that are the text `U`. Decision: rows with a non-numeric rent or a rent outside $50-$5,000 are rejected and counted by reason; a cell equal to a configured unknown marker (`rent_unknown_values`, NSW `U`) is counted as unknown and not rejected; the file is quarantined only if rejected rows exceed 5% of data rows, the same 5% as the loader's reject rule. Counts are written to the manifest and the report, and the loader rejects the same rows. Advisor and user choice: user decision, no advisor brief.

**B. Victoria download host.** The DataVic CKAN resource listing returns file URLs on `www.dffh.vic.gov.au`. The user's earlier rule forbids sourcing from that site because its site copyright is restrictive. Decision: that exact host is allowed as a download host (`resource_hosts` in `config/sources.toml`) only for file URLs the DataVic CKAN resource listing returns, and never for links scraped from DFFH pages. Reasoning: the licence is a property of the DataVic dataset record (CC BY 4.0, checked on every run through CKAN `license_id`), not of the host that serves the bytes; the CKAN record is the authority for which URLs are the dataset's files; no page on the dffh host is discovered, parsed or followed, so the site's own copyright notice is never what we rely on. If a CKAN URL returns a page instead of a file, the content-type check refuses it and nothing is scraped. Risk accepted by the user: the dffh host serves content the dataset record points to; the checks in this ADR (size, content type, drift, value checks, quarantine) apply unchanged.

## Amendment C (user decision I, 2026-12-21): the 403 and manual acquisition
Config additions: `mode` (`auto`|`manual`), `layout` (`rows`|`wide_medians`), `subheader_row`, `expected_sheets`, `count_label`, `value_label`. Manifest additions: `acquired` (`fetch`|`manual`) and, for manual imports, `url: "manual"`. The CKAN listing had 28 resources at the time of the check (27 xlsx at the first look; one was added since). the first real fetch of Victoria returned HTTP 403 from `www.dffh.vic.gov.au`. A catalogue check showed all 28 CKAN resources point at dffh landing-page URLs (no `download_url`, no cache, no datastore), so no direct copy exists on a data.vic.gov.au host. The fetcher stopped, retried nothing, and used no other host or client identity; no host was added. The user supplied the file by hand. Decision: sources may be `mode = "manual"`; `fairrent import --source X --file PATH` runs the same drift, value, quarantine and manifest pipeline on that file and records `acquired: "manual"` and its sha256; cron skips manual sources (exit 0). Median-only sources get a `wide_medians` layout whose value checks run on median columns and whose learning report reads every sheet.

## Amendment G (user decision G, 2026-12-21): file type from the response
A download is identified by its content type, its `Content-Disposition` name (when sent) and its magic bytes (zip signature for xlsx), not by the URL, because DataVic resource URLs can look like pages and still return the file. A response that really is HTML stops the fetch with a clear message; nothing is scraped.

Second review round, same day: blank or short rent cells count as `missing`; strict number parsing; a header-only file is `no_rows`; a damaged zip is `unreadable`; duplicate URLs for one period block only the period that would be fetched; column names from a file appear only inside the report fence; a 5 minute whole-transfer limit.

Other review fixes made the same day (spec 9.1): a same-sha file with status `fetched` is loaded on the next `--load`; an empty `rent_column` is a finding once columns are set; `verified_by_user` is required in config; periods later than next month are ignored and two URLs for one period are refused; unreadable files are quarantined, not crashes; report text from files is stripped and fenced; logs are redacted at the CLI entry point; a corrected re-publication of an accepted period stays held (an `--accept-republication` flow is backlog).

## Amendment D (user decision K13 step A, 2026-12-22): backfill
`fetch --backfill N` (1..24, monthly page-link sources) fetches the newest N listed periods oldest first, through the same pipeline and the same host, size, content-type and signature rules. Discovery is no longer only "the latest": in backfill every chosen period is downloaded unless it already has an accepted entry (then it is skipped before any request). Two accepted checks change, in backfill only: "period newer than the last accepted" becomes "no accepted entry for this period" plus `duplicate_content` (same sha256 accepted under another period), and the 30% row-count rule compares with the accepted period nearest in time, at most 2 months away, and is skipped when none is that close. A held period does not stop the others; a download error stops the run. A normal fetch is unchanged. `last_accepted` now means the newest accepted period, not the last manifest entry. Reports for held periods are named with the period. See SPEC 9.1 and AC-71.

## Amendment E (K16, 2026-12-22): fixed-URL zip sources
A source may use `discovery = "fixed_url"` (one exact file under a URL prefix on an allowed host) and `file_type = "shapefile_zip"`, with a pinned `expected_sha256` and a per-source size cap of 1.5 x its declared real size, never above 1 GiB in code. The 50 MB cap stays for every other source. Zips are inspected, not extracted: entry-name allowlist and entry, total and ratio caps. See ADR-0014.

## Amendment F (K15.4 and K17, 2026-12-22): reload
`fetch --source NAME --reload` runs the loader again over files already in `raw/` (no network, sha256 re-checked against the manifest, oldest period first). It exists because the manifest records `loaded` even when the database is recreated; the loaders already replace one period atomically, so repeating them is safe. The manifest stays append-only: each reload adds a `loaded` entry marked `reload`.

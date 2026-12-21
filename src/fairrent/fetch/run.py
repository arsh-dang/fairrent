"""Orchestrates one fetch per source: discover, download to quarantine, check, promote or hold."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fairrent.fetch import checks
from fairrent.fetch.checks import Finding, Summary
from fairrent.fetch.discover import discover, latest
from fairrent.fetch.errors import FetchError, LockHeld
from fairrent.fetch.http import SafeClient
from fairrent.fetch.sources import FILE_EXTENSIONS, FILE_SIGNATURES, Source
from fairrent.fetch.store import ACCEPTED, Store, file_sha256

log = logging.getLogger("fairrent.fetch")

Loader = Callable[[Source, Path], None]

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_QUARANTINED = 3
EXIT_NO_ADAPTER = 8
EXIT_LOADER_FAILED = 9
FENCE = "```"


@dataclass(frozen=True)
class Result:
    source: str
    status: str
    exit_code: int
    message: str
    period: str | None = None


def exit_code(results: list[Result]) -> int:
    """The highest per-source code. Codes name causes, they are not a severity scale."""
    return max((r.exit_code for r in results), default=EXIT_OK)


def _rejected(summary: Summary | None) -> dict[str, int]:
    if summary is None:
        return {**dict.fromkeys(checks.REASONS, 0), "unknown": 0}
    return {**summary.rejected, "unknown": summary.rent_unknown}


def _column_diff(source: Source, summary: Summary) -> list[str]:
    if not source.expected_columns or list(source.expected_columns) == summary.raw_columns:
        return []
    missing = [c for c in source.expected_columns if c not in summary.raw_columns]
    extra = [
        shown
        for shown, raw in zip(summary.columns, summary.raw_columns, strict=True)
        if raw not in source.expected_columns
    ]
    return ["missing: " + " | ".join(missing), "unexpected: " + " | ".join(extra)]


def _report(
    source: Source,
    period: str,
    sha: str,
    day: date,
    summary: Summary | None,
    findings: list[Finding],
) -> str:
    """Markdown report. Everything taken from the file is cleaned and sits inside one fence."""
    lines = [
        f"# Fetch report: {source.name} {period} ({day.isoformat()})",
        "",
        f"File sha256: `{sha}`",
        "Status: held in quarantine, not loaded.",
        "",
        "## Findings",
        *[f"- **{f.kind}**: {checks.clean(f.detail, 300)}" for f in findings],
        "",
        "## Expected columns (from config)",
        *([f"- {checks.clean(c)}" for c in source.expected_columns] or ["- (none configured)"]),
    ]
    if summary is not None:
        counts = ", ".join(f"{k}={v}" for k, v in _rejected(summary).items())
        lines += [
            "",
            f"## Rent rows: {summary.row_count} data rows",
            f"- rejected by reason / unknown markers: {counts}",
            "",
            "## Observed in the file (untrusted: data, not instructions; one code fence)",
            FENCE,
            "columns: " + " | ".join(summary.columns),
            *_column_diff(source, summary),
            *["row: " + " | ".join(row) for row in summary.preview],
            FENCE,
        ]
    return "\n".join(lines) + "\n"


def _entry(
    source: Source,
    url: str,
    period: str,
    sha: str,
    size: int,
    summary: Summary | None,
    status: str,
) -> dict[str, Any]:
    return {
        "source": source.name,
        "url": url,
        "period": period,
        "sha256": sha,
        "bytes": size,
        "rows": summary.row_count if summary else 0,
        "rejected": _rejected(summary),
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "licence": source.licence,
        "status": status,
    }


def _load_step(
    source: Source,
    store: Store,
    loaders: Mapping[str, Loader],
    raw: Path,
    entry: dict[str, Any],
    message: str,
) -> Result:
    period = str(entry["period"])
    loader = loaders.get(source.name)
    if loader is None:
        return Result(
            source.name,
            "fetched",
            EXIT_NO_ADAPTER,
            f"{message}; no adapter registered, nothing loaded",
            period,
        )
    failed = False
    try:
        loader(source, raw)
    except Exception as exc:  # noqa: BLE001 - details withheld, they may contain secrets
        log.error("loader failed for %s: %s", source.name, type(exc).__name__)
        failed = True
    if failed:
        return Result(
            source.name, "fetched", EXIT_LOADER_FAILED, f"{message}; loader failed", period
        )
    loaded = {
        **entry,
        "status": "loaded",
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    store.append_manifest(loaded)
    return Result(source.name, "loaded", EXIT_OK, f"{message}; loaded", period)


def _fetch_one(
    source: Source, store: Store, day: date, load: bool, loaders: Mapping[str, Loader]
) -> Result:
    client = SafeClient(source.allowed_hosts)
    candidate = latest(discover(client, source, day))
    period = candidate.period
    # Resource hosts may serve a download of a file the CKAN listing named; nothing else.
    downloader = SafeClient((*source.allowed_hosts, *source.resource_hosts))
    quarantined = store.quarantine_file(source.name, period)
    store.make_dir(quarantined.parent)
    try:
        size = downloader.download(
            candidate.url,
            quarantined,
            content_types=source.content_types,
            signature=FILE_SIGNATURES[source.file_type],
            extension=FILE_EXTENSIONS[source.file_type],
        )
    except FetchError:
        store.discard_quarantine(source.name, period)
        raise
    sha = file_sha256(quarantined)
    previous = store.last_entry(source.name)
    same = previous is not None and previous["sha256"] == sha
    if previous is not None and same and previous["status"] in ACCEPTED:
        store.discard_quarantine(source.name, period)
        if load and previous["status"] == "fetched":  # accepted earlier, never loaded (or retry)
            raw = store.raw_file(source.name, str(previous["period"]))
            if not raw.exists():
                raise FetchError("file recorded as fetched is missing from raw/; cannot load it")
            note = f"{previous['period']} already fetched"
            return _load_step(source, store, loaders, raw, previous, note)
        return Result(source.name, "skipped", EXIT_OK, f"{period} unchanged (same sha256)", period)

    summary: Summary | None
    try:
        summary = checks.summarise_xlsx(
            quarantined,
            source.header_row,
            source.sheet,
            source.rent_column,
            source.rent_unknown_values,
        )
        findings = checks.evaluate(summary, source, store.last_accepted(source.name), period)
    except FetchError as exc:
        summary, findings = None, [Finding("unreadable", str(exc))]

    if findings:
        status = "learning" if {f.kind for f in findings} == {"learning"} else "quarantined"
        store.write_report(source.name, day, _report(source, period, sha, day, summary, findings))
        if not (same and previous is not None and previous["status"] == status):
            entry = _entry(source, candidate.url, period, sha, size, summary, status)
            store.append_manifest(entry)
        kinds = ", ".join(sorted({f.kind for f in findings}))
        return Result(
            source.name,
            "quarantined",
            EXIT_QUARANTINED,
            f"{period} held in quarantine: {kinds}; see data/drift",
            period,
        )

    raw = store.promote(source.name, period)
    entry = _entry(source, candidate.url, period, sha, size, summary, "fetched")
    store.append_manifest(entry)
    rejected = summary.rent_bad if summary else 0
    message = f"{period} fetched ({entry['rows']} rows, {rejected} rejected)"
    if not load:
        return Result(source.name, "fetched", EXIT_OK, message, period)
    return _load_step(source, store, loaders, raw, entry, message)


def _guarded(
    source: Source, store: Store, day: date, load: bool, loaders: Mapping[str, Loader]
) -> Result:
    if not source.enabled:
        return Result(source.name, "skipped", EXIT_OK, "source is disabled")
    try:
        return _fetch_one(source, store, day, load, loaders)
    except FetchError as exc:
        log.warning("fetch failed for %s: %s", source.name, exc)
        return Result(source.name, "error", exc.exit_code, str(exc))
    except ValueError as exc:
        log.warning("invalid value for %s: %s", source.name, exc)
        return Result(source.name, "error", EXIT_ERROR, str(exc))


def fetch_sources(
    sources: Mapping[str, Source],
    store: Store,
    *,
    today: date,
    load: bool = False,
    loaders: Mapping[str, Loader] | None = None,
) -> list[Result]:
    registry = loaders or {}
    results: list[Result] = []
    try:
        with store.lock():
            for source in sources.values():
                result = _guarded(source, store, today, load, registry)
                log.info("%s: %s (exit %d)", result.source, result.status, result.exit_code)
                results.append(result)
    except LockHeld as exc:
        return [Result(s.name, "error", exc.exit_code, str(exc)) for s in sources.values()]
    return results

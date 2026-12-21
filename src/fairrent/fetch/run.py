"""Orchestrates one fetch per source: discover, download to quarantine, check, promote or hold."""

from __future__ import annotations

import logging
import os
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from fairrent.fetch import checks, geozip, periods
from fairrent.fetch.checks import Finding, Summary
from fairrent.fetch.discover import Candidate, discover, latest, period_from_name
from fairrent.fetch.errors import FetchError, LockHeld, SourceConfigError
from fairrent.fetch.http import DEFAULT_MAX_BYTES, SafeClient
from fairrent.fetch.sources import FILE_EXTENSIONS, FILE_SIGNATURES, Source
from fairrent.fetch.store import ACCEPTED, Store, file_sha256

log = logging.getLogger("fairrent.fetch")

Loader = Callable[[Source, Path], Mapping[str, int] | None]

EXIT_OK = 0
EXIT_ERROR = 1
MAX_BACKFILL = 24
EXIT_USAGE = 2
EXIT_QUARANTINED = 3
MAX_IMPORT_BYTES = 50 * 1024 * 1024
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
    if source.layout == "wide_medians":
        if not source.expected_sheets:  # learning: still show structure problems for review
            return ["structure: " + p for p in summary.structure]
        found = [s.raw_name for s in summary.sheets]
        shown = [s.name for s in summary.sheets]
        missing = [c for c in source.expected_sheets if c not in found]
        extra = [
            n for n, raw in zip(shown, found, strict=True) if raw not in source.expected_sheets
        ]
        return [
            "missing sheets: " + " | ".join(missing),
            "unexpected sheets: " + " | ".join(extra),
            *["structure: " + p for p in summary.structure],
        ]
    if not source.expected_columns or list(source.expected_columns) == summary.raw_columns:
        return []
    missing = [c for c in source.expected_columns if c not in summary.raw_columns]
    extra = [
        shown
        for shown, raw in zip(summary.columns, summary.raw_columns, strict=True)
        if raw not in source.expected_columns
    ]
    return ["missing: " + " | ".join(missing), "unexpected: " + " | ".join(extra)]


def _observed(source: Source, summary: Summary) -> list[str]:
    if source.layout == "wide_medians":
        lines = [
            f"sheet: {sheet.name} | area rows: {sheet.area_rows} | period columns: "
            f"{sheet.columns} | periods: {sheet.first_label} .. {sheet.last_label} | "
            f"suppressed in latest period: {sheet.latest_unknown} of {sheet.latest_cells}"
            for sheet in summary.sheets[: checks.MAX_LISTED_SHEETS]
        ]
        if len(summary.sheets) > checks.MAX_LISTED_SHEETS:
            lines.append(
                f"... {len(summary.sheets) - checks.MAX_LISTED_SHEETS} more sheets not listed"
            )
        return [*lines, *_column_diff(source, summary)]
    return [
        "columns: " + " | ".join(summary.columns),
        *_column_diff(source, summary),
        *["row: " + " | ".join(row) for row in summary.preview],
    ]


def _report(
    source: Source,
    period: str,
    sha: str,
    day: date,
    summary: Summary | None,
    findings: list[Finding],
    acquired: str = "fetch",
) -> str:
    """Markdown report. Everything taken from the file is cleaned and sits inside one fence."""
    lines = [
        f"# Fetch report: {source.name} {period} ({day.isoformat()})",
        "",
        f"File sha256: `{sha}`",
        f"Acquired: {acquired}",
        "Status: held in quarantine, not loaded.",
        "",
        "## Findings",
        *[f"- **{f.kind}**: {checks.clean(f.detail, 300)}" for f in findings],
        "",
        "## Expected columns or sheets (from config)",
        *(
            [f"- {checks.clean(c)}" for c in (*source.expected_sheets, *source.expected_columns)]
            or ["- (none configured)"]
        ),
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
            *_observed(source, summary),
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
    acquired: str = "fetch",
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
        "acquired": acquired,
    }


def _load_fetched(
    source: Source,
    store: Store,
    loaders: Mapping[str, Loader],
    entry: dict[str, Any],
    message: str,
) -> Result:
    """Load a file that was accepted earlier and is waiting in raw/."""
    raw = store.raw_file(source.name, str(entry["period"]))
    if not raw.exists():
        raise FetchError("file recorded as fetched is missing from raw/; cannot load it")
    return _load_step(source, store, loaders, raw, entry, message)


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
    report: Mapping[str, int] | None = None
    try:
        report = loader(source, raw)
    except Exception as exc:  # noqa: BLE001 - details withheld, they may contain secrets
        log.error("loader failed for %s: %s", source.name, type(exc).__name__)
        failed = True
    if failed:
        return Result(
            source.name, "fetched", EXIT_LOADER_FAILED, f"{message}; loader failed", period
        )
    loaded = {
        **entry,
        **({"load": dict(report)} if report else {}),
        "status": "loaded",
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    store.append_manifest(loaded)
    return Result(source.name, "loaded", EXIT_OK, f"{message}; loaded", period)


def _fetch_one(
    source: Source,
    store: Store,
    day: date,
    load: bool,
    loaders: Mapping[str, Loader],
    backfill: int = 0,
) -> list[Result]:
    store.suffixes[source.name] = FILE_EXTENSIONS[source.file_type]
    client = SafeClient(source.allowed_hosts)
    found = discover(client, source, day)
    if not found:
        raise FetchError("no files found on the source page")
    if backfill:
        # the last N calendar months ending at the newest listed one, whatever the page skips
        newest = max(periods.key(c.period) for c in found)
        floor = newest[0] * 12 + newest[1] - backfill
        chosen = sorted(
            (c for c in found if periods.key(c.period)[0] * 12 + periods.key(c.period)[1] > floor),
            key=lambda c: periods.key(c.period),
        )  # oldest first
    else:
        chosen = [latest(found)]
    # Resource hosts may serve a download of a file the CKAN listing named; nothing else.
    downloader = SafeClient(
        (*source.allowed_hosts, *source.resource_hosts),
        max_bytes=source.max_bytes or DEFAULT_MAX_BYTES,
    )
    results: list[Result] = []
    for candidate in chosen:
        try:
            results.append(
                _acquire(source, store, day, load, loaders, downloader, candidate, backfill > 0)
            )
        except (FetchError, ValueError) as exc:
            if not backfill:
                raise
            code = exc.exit_code if isinstance(exc, FetchError) else EXIT_ERROR
            log.warning("backfill stopped at %s for %s: %s", candidate.period, source.name, exc)
            results.append(Result(source.name, "error", code, str(exc), candidate.period))
            break  # a download problem is not a held file: do not keep asking the host
    return results


def _acquire(
    source: Source,
    store: Store,
    day: date,
    load: bool,
    loaders: Mapping[str, Loader],
    downloader: SafeClient,
    candidate: Candidate,
    backfill: bool,
) -> Result:
    period = candidate.period
    if backfill:
        done = store.accepted_for_period(source.name, period)
        if done is not None:  # never download or overwrite an accepted period
            if load and done["status"] == "fetched":
                raw = store.raw_file(source.name, period)
                if not raw.exists():
                    raise FetchError(
                        "file recorded as fetched is missing from raw/; cannot load it"
                    )
                return _load_step(source, store, loaders, raw, done, f"{period} already fetched")
            return Result(source.name, "skipped", EXIT_OK, f"{period} already accepted", period)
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
    return _process(
        source,
        store,
        day,
        load,
        loaders,
        url=candidate.url,
        period=period,
        quarantined=quarantined,
        size=size,
        acquired="fetch",
        backfill=backfill,
    )


def _process(
    source: Source,
    store: Store,
    day: date,
    load: bool,
    loaders: Mapping[str, Loader],
    *,
    url: str,
    period: str,
    quarantined: Path,
    size: int,
    acquired: str,
    backfill: bool = False,
) -> Result:
    """The pipeline shared by fetch and import: sha, skip, check, report or promote."""
    sha = file_sha256(quarantined)
    if backfill:  # compare with what this period had before, not with the newest period
        mine = [
            e
            for e in store.read_manifest()
            if e.get("source") == source.name and e.get("period") == period
        ]
        previous = mine[-1] if mine else None
    else:
        previous = store.last_entry(source.name)
    same = previous is not None and previous["sha256"] == sha
    if previous is not None and same and previous["status"] in ACCEPTED:
        store.discard_quarantine(source.name, period)
        if load and previous["status"] == "fetched":  # accepted earlier, never loaded (or retry)
            note = f"{previous['period']} already fetched"
            return _load_fetched(source, store, loaders, previous, note)
        return Result(source.name, "skipped", EXIT_OK, f"{period} unchanged (same sha256)", period)

    summary: Summary | None
    try:
        if source.file_type == "shapefile_zip":
            summary = geozip.summarise(quarantined)
            findings = geozip.findings(quarantined, source, sha)
        else:
            summary = checks.summarise(quarantined, source)
            reference = (
                store.nearest_accepted(source.name, period)
                if backfill
                else store.last_accepted(source.name)
            )
            findings = checks.evaluate(summary, source, reference, period, ordered=not backfill)
            if backfill and any(
                e.get("sha256") == sha and e.get("period") != period
                for e in store.read_manifest()
                if e.get("source") == source.name and e.get("status") in ACCEPTED
            ):
                findings.append(
                    Finding(
                        "duplicate_content",
                        "identical file already accepted under another period; not labelling it",
                    )
                )
    except FetchError as exc:
        summary, findings = None, [Finding("unreadable", str(exc))]

    if findings:
        status = "learning" if {f.kind for f in findings} == {"learning"} else "quarantined"
        store.write_report(
            source.name,
            day,
            _report(source, period, sha, day, summary, findings, acquired),
            period if backfill else None,
        )
        if not (same and previous is not None and previous["status"] == status):
            entry = _entry(source, url, period, sha, size, summary, status, acquired)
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
    entry = _entry(source, url, period, sha, size, summary, "fetched", acquired)
    store.append_manifest(entry)
    rejected = summary.rent_bad if summary else 0
    message = f"{period} fetched ({entry['rows']} rows, {rejected} rejected)"
    if not load:
        return Result(source.name, "fetched", EXIT_OK, message, period)
    return _load_step(source, store, loaders, raw, entry, message)


def _reload(source: Source, store: Store, loaders: Mapping[str, Loader]) -> list[Result]:
    """Run the loader again over every period already in raw/ (AC-76). No network."""
    if not source.enabled or source.mode == "manual":
        return [Result(source.name, "skipped", EXIT_OK, "source is disabled or manual")]
    store.suffixes[source.name] = FILE_EXTENSIONS[source.file_type]
    latest: dict[str, dict[str, Any]] = {}
    for entry in store.read_manifest():  # append-only: the last entry per period wins
        if entry.get("source") == source.name:
            latest[str(entry["period"])] = entry
    todo = [(p, e) for p, e in sorted(latest.items()) if e.get("status") in ("fetched", "loaded")]
    if not todo:
        return [Result(source.name, "skipped", EXIT_OK, "nothing to reload")]
    results: list[Result] = []
    for period, entry in todo:
        raw = store.raw_file(source.name, period)
        try:
            intact = raw.is_file() and file_sha256(raw) == entry["sha256"]
        except OSError:
            intact = False
        if not intact:
            results.append(
                Result(
                    source.name,
                    "error",
                    EXIT_ERROR,
                    f"{period}: raw file is missing or no longer matches the manifest",
                    period,
                )
            )
            break
        result = _load_step(
            source,
            store,
            loaders,
            raw,
            {**{k: v for k, v in entry.items() if k != "load"}, "reload": True},  # no stale counts
            f"{period} reloaded",
        )
        results.append(result)
        if result.exit_code != EXIT_OK:
            break
    return results


def _guarded(
    source: Source,
    store: Store,
    day: date,
    load: bool,
    loaders: Mapping[str, Loader],
    backfill: int = 0,
) -> list[Result]:
    if not source.enabled:
        return [Result(source.name, "skipped", EXIT_OK, "source is disabled")]
    if source.mode == "manual":
        return [
            Result(
                source.name,
                "skipped",
                EXIT_OK,
                "manual source: use `fairrent import --source NAME --file PATH`",
            )
        ]
    if backfill and (
        source.discovery != "html_links"
        or source.update_frequency != "monthly"
        or not 1 <= backfill <= MAX_BACKFILL
    ):
        return [
            Result(
                source.name,
                "error",
                EXIT_USAGE,
                f"--backfill takes 1 to {MAX_BACKFILL}; monthly sources found by page links only",
            )
        ]
    try:
        return _fetch_one(source, store, day, load, loaders, backfill)
    except FetchError as exc:
        log.warning("fetch failed for %s: %s", source.name, exc)
        return [Result(source.name, "error", exc.exit_code, str(exc))]
    except ValueError as exc:
        log.warning("invalid value for %s: %s", source.name, exc)
        return [Result(source.name, "error", EXIT_ERROR, str(exc))]


def fetch_sources(
    sources: Mapping[str, Source],
    store: Store,
    *,
    today: date,
    load: bool = False,
    loaders: Mapping[str, Loader] | None = None,
    backfill: int = 0,
    reload: bool = False,
) -> list[Result]:
    registry = loaders or {}
    results: list[Result] = []
    try:
        with store.lock():
            for source in sources.values():
                if reload:
                    found = _reload(source, store, registry)
                else:
                    found = _guarded(source, store, today, load, registry, backfill)
                for result in found:
                    log.info("%s: %s (exit %d)", result.source, result.status, result.exit_code)
                    results.append(result)
    except LockHeld as exc:
        return [Result(s.name, "error", exc.exit_code, str(exc)) for s in sources.values()]
    return results


def _open_import(path: Path, max_bytes: int, signature: bytes, extension: str) -> int:
    """Open the user's file safely: regular file, no symlink, size and type checked."""
    if path.suffix.lower() != extension:
        raise FetchError(f"import needs a {extension} file")
    try:
        fd = os.open(
            path,
            os.O_RDONLY
            | os.O_NONBLOCK
            | getattr(os, "O_NOFOLLOW", 0),  # NONBLOCK: a FIFO cannot hang us
        )
    except OSError:
        raise FetchError("cannot open the file (missing, unreadable or a symbolic link)") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise FetchError("the path is not a regular file")
        if info.st_size > max_bytes:
            raise FetchError("file exceeds the size limit")
        if os.pread(fd, len(signature), 0) != signature:
            raise FetchError("file does not have the expected xlsx signature")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _import_period(source: Source, name: str, copy: Path) -> str:
    """Period from the file name, else from the header of our own copy (never the user's path)."""
    named = period_from_name(source, name)
    if named is not None:
        return named
    if source.layout == "wide_medians":
        derived = checks.period_from_label(checks.summarise(copy, source).latest_label)
        if derived is not None:
            return derived
    raise FetchError("cannot derive the period from the file name or its header")


def import_file(
    source: Source,
    store: Store,
    path: Path,
    day: date,
    *,
    load: bool = False,
    loaders: Mapping[str, Loader] | None = None,
    max_bytes: int = MAX_IMPORT_BYTES,
) -> Result:
    """Manual import (decision I): the same pipeline as fetch on a file the user supplied."""
    if source.mode != "manual":
        raise SourceConfigError(f"source {source.name} is not a manual source; use fetch")
    fd = _open_import(
        path, max_bytes, FILE_SIGNATURES[source.file_type], FILE_EXTENSIONS[source.file_type]
    )
    try:
        try:
            with store.lock():
                incoming = store.root / "quarantine" / f".incoming-{os.getpid()}.xlsx"
                store.make_dir(incoming.parent)
                for stale in incoming.parent.glob(".incoming-*"):  # left by a killed run
                    stale.unlink(missing_ok=True)
                size = _copy(fd, incoming, max_bytes)
                try:
                    period = _import_period(source, path.name, incoming)
                    quarantined = store.quarantine_file(source.name, period)
                    store.make_dir(quarantined.parent)
                    os.replace(incoming, quarantined)
                finally:
                    incoming.unlink(missing_ok=True)
                return _process(
                    source,
                    store,
                    day,
                    load,
                    loaders or {},
                    url="manual",
                    period=period,
                    quarantined=quarantined,
                    size=size,
                    acquired="manual",
                )
        except LockHeld as exc:
            return Result(source.name, "error", exc.exit_code, str(exc))
        except (OSError, ValueError) as exc:
            log.warning("import failed for %s: %s", source.name, type(exc).__name__)
            raise FetchError("import failed while copying or filing the file") from None
    finally:
        os.close(fd)


def _copy(fd: int, dest: Path, max_bytes: int) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    out = os.open(dest, flags, 0o600)  # exclusive: never writes through a planted link
    total = 0
    try:
        with os.fdopen(out, "wb") as handle:
            os.lseek(fd, 0, os.SEEK_SET)
            while chunk := os.read(fd, 1024 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise FetchError("file exceeds the size limit")
                handle.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return total

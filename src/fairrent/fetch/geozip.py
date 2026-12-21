"""Inspection of a shapefile zip from an untrusted source (ADR-0014).

The zip directory is read, never extracted to disk. Only plain shapefile parts are allowed, with
no path parts, and the number of entries, their sizes and the compression ratio are capped, so a
zip bomb or a surprise entry holds the file for review before anything parses it.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from fairrent.fetch.checks import Finding, Summary, clean
from fairrent.fetch.errors import FetchError
from fairrent.fetch.sources import Source

ENTRY_RE = re.compile(r"[A-Za-z0-9_]{1,80}\.(?:shp\.xml|shp|shx|dbf|prj|cpg|CPG|sbn|sbx|xml)")
MAX_ENTRIES = 12
MAX_TOTAL_BYTES = int(1.5 * 1024**3)
MAX_ENTRY_BYTES = int(1.2 * 1024**3)
MAX_RATIO = 200
SHA_PLACEHOLDER = ""


@dataclass(frozen=True)
class Part:
    name: str
    size: int
    compressed: int


def list_parts(path: Path) -> list[Part]:
    """The zip directory as plain data. Raises FetchError for anything that is not a zip."""
    if not zipfile.is_zipfile(path):
        raise FetchError("file is not a valid zip")
    try:
        with zipfile.ZipFile(path) as archive:
            return [Part(i.filename, i.file_size, i.compress_size) for i in archive.infolist()]
    except (zipfile.BadZipFile, OSError):
        raise FetchError("file is not a readable zip") from None


def summarise(path: Path) -> Summary:
    parts = list_parts(path)
    names = [clean(p.name, 80) for p in parts]
    return Summary(columns=names, row_count=len(parts), raw_columns=[p.name for p in parts])


def findings(path: Path, source: Source, sha: str) -> list[Finding]:
    """What holds the file: a changed or unpinned hash, a surprise entry, a size over a cap."""
    found: list[Finding] = []
    if not source.expected_sha256:
        found.append(
            Finding(
                "learning",
                "no sha256 is pinned yet; review the entries and the hash below, then pin it",
            )
        )
    elif sha != source.expected_sha256:
        found.append(Finding("sha256", "the file differs from the pinned sha256; review it"))
    parts = list_parts(path)
    if len(parts) > MAX_ENTRIES:
        found.append(Finding("zip_entries", f"{len(parts)} entries (limit {MAX_ENTRIES})"))
    total = sum(p.size for p in parts)
    if total > MAX_TOTAL_BYTES:
        found.append(Finding("zip_size", "the zip would expand beyond the total limit"))
    for part in parts:
        if not ENTRY_RE.fullmatch(part.name) or "/" in part.name or ".." in part.name:
            found.append(Finding("zip_entry", f"unexpected entry name: {clean(part.name, 80)}"))
        elif source.zip_stem and not part.name.startswith(source.zip_stem + "."):
            found.append(Finding("zip_entry", f"entry is not part of {source.zip_stem}"))
        if part.size > MAX_ENTRY_BYTES:
            found.append(Finding("zip_size", f"entry {clean(part.name, 80)} is too large"))
        if part.compressed > 0 and part.size / part.compressed > MAX_RATIO:
            found.append(Finding("zip_ratio", f"entry {clean(part.name, 80)} compresses too well"))
    stems = {p.name.rsplit(".", 1)[0] for p in parts if p.name.endswith((".shp", ".dbf"))}
    kinds = sorted(p.name.rsplit(".", 1)[-1] for p in parts if p.name.endswith((".shp", ".dbf")))
    if kinds != ["dbf", "shp"] or len(stems) != 1:
        found.append(Finding("zip_entry", "expected exactly one .shp and one .dbf of one name"))
    elif f"{next(iter(stems))}.shx" not in {p.name for p in parts}:
        found.append(Finding("zip_entry", "the .shx index file is missing"))
    return found

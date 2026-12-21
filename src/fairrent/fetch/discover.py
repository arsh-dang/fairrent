"""Find candidate files for a source. Page content and API fields are untrusted input."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode, urljoin, urlsplit

from fairrent.fetch import periods
from fairrent.fetch.errors import FetchError, LicenceError
from fairrent.fetch.http import SafeClient
from fairrent.fetch.sources import Source

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}  # fmt: skip
QUARTER_MONTHS = {
    "mar": 1, "march": 1, "jun": 2, "june": 2, "sep": 3, "sept": 3, "september": 3,
    "dec": 4, "december": 4,
}  # fmt: skip
QUARTER_RE = re.compile(
    r"\b(mar|march|jun|june|sep|sept|september|dec|december)\s+(?:quarter\s+)?(20\d{2})\b", re.I
)
HREF_RE = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)
TAG_RE = re.compile(r"<[^<>]{1,2000}>")  # bounded: no quadratic scan on hostile input
MAX_NAME = 120


@dataclass(frozen=True)
class Candidate:
    url: str
    period: str
    name: str


def period_from_name(source: Source, name: str, today: date | None = None) -> str | None:
    """Derive a validated period from a file or resource name, or None if it does not fit."""
    if source.discovery == "ckan":
        match = QUARTER_RE.search(name)
        if match is None:
            return None
        period = f"{match.group(2)}-Q{QUARTER_MONTHS[match.group(1).lower()]}"
    else:
        match = re.search(source.link_pattern, name, re.I | re.A)  # ASCII digits and letters only
        if match is None:
            return None
        month = MONTHS.get(match.groupdict().get("month", "").lower())
        year = match.groupdict().get("year", "")
        if month is None or not (year.isascii() and year.isdigit()):
            return None
        if len(year) == 2:  # the page has one file named like "september25"
            year = f"20{year}"
        period = f"{year}-{month:02d}"
    if not periods.is_valid(period):
        return None
    if today is not None and periods.key(period) > periods.limit(today):
        return None
    return period


def _plain_text(markup: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", markup))).strip()


def _clean_path(path: str) -> bool:
    if "%" in path or "\\" in path:
        return False
    return all(segment not in {".", ".."} for segment in path.split("/"))


def _same_file(a: str, b: str) -> bool:
    """Same file: scheme and host (case-insensitive, a leading `www.` ignored), path, query."""

    def norm(url: str) -> tuple[str, str, str, str]:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().removeprefix("www.")
        return parts.scheme.lower(), host, parts.path, parts.query

    return norm(a) == norm(b)


def _add(found: dict[str, Candidate], conflicts: set[str], candidate: Candidate) -> None:
    existing = found.get(candidate.period)
    if existing is None:
        found[candidate.period] = candidate
    elif not _same_file(existing.url, candidate.url):
        conflicts.add(candidate.period)


def _finish(found: dict[str, Candidate], conflicts: set[str]) -> list[Candidate]:
    """Two different files for one period only block the period that would be fetched."""
    if found and max(found, key=periods.key) in conflicts:
        raise FetchError(
            f"two different files claim period {max(found, key=periods.key)}; refusing to guess"
        )
    # a period with two different files is never fetched (the newest one raised above)
    return [c for period, c in found.items() if period not in conflicts]


def _html_candidates(client: SafeClient, source: Source, today: date) -> list[Candidate]:
    page = client.get_text(source.page_url, content_types=("text/html", "application/xhtml+xml"))
    licence_page = client.get_text(source.licence_url, content_types=("text/html",))
    if source.licence_marker.casefold() not in _plain_text(licence_page).casefold():
        raise LicenceError("licence marker phrase not found on the licence page; refusing source")
    found: dict[str, Candidate] = {}
    conflicts: set[str] = set()
    for href in HREF_RE.findall(page):
        url = urljoin(source.page_url, html.unescape(href).strip())
        try:
            parts = urlsplit(url)
        except ValueError:
            continue
        if parts.scheme != "https" or (parts.hostname or "").lower() not in source.allowed_hosts:
            continue
        if parts.query or parts.fragment or parts.port not in (None, 443) or parts.username:
            continue
        if not _clean_path(parts.path):
            continue
        base = parts.path.rsplit("/", 1)[-1]
        period = period_from_name(source, base, today)
        if period is not None:
            _add(found, conflicts, Candidate(url=url, period=period, name=base[:MAX_NAME]))
    return _finish(found, conflicts)


def _ckan_candidates(client: SafeClient, source: Source, today: date) -> list[Candidate]:
    url = f"{source.ckan_api}?{urlencode({'id': source.ckan_id})}"
    body = client.get_text(url, content_types=("application/json",))
    try:
        data = json.loads(body)
        result = data["result"]
        license_id = result["license_id"]
        resources = result["resources"]
        valid = data.get("success") is True and isinstance(resources, list)
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        raise FetchError("CKAN response is not in the expected shape")
    if license_id != source.ckan_license_id:
        raise LicenceError("CKAN licence id differs from the configured one; refusing source")
    found: dict[str, Candidate] = {}
    conflicts: set[str] = set()
    for resource in resources:
        if not isinstance(resource, dict):
            continue
        name, link = resource.get("name"), resource.get("url")
        fmt = str(resource.get("format", "")).lower()
        if not isinstance(name, str) or not isinstance(link, str) or fmt != source.file_type:
            continue
        period = period_from_name(source, name, today)
        if period is not None:
            _add(found, conflicts, Candidate(url=link, period=period, name=name[:MAX_NAME]))
    return _finish(found, conflicts)


def _fixed_candidates(client: SafeClient, source: Source) -> list[Candidate]:
    """One exact file named in the config (ADR-0014); the licence page is still checked."""
    licence_page = client.get_text(source.licence_url, content_types=("text/html",))
    if source.licence_marker.casefold() not in _plain_text(licence_page).casefold():
        raise LicenceError("licence marker phrase not found on the licence page; refusing source")
    name = urlsplit(source.file_url).path.rsplit("/", 1)[-1]
    return [Candidate(url=source.file_url, period=source.edition, name=name[:MAX_NAME])]


def discover(client: SafeClient, source: Source, today: date | None = None) -> list[Candidate]:
    day = today or date.today()
    if source.discovery == "fixed_url":
        return _fixed_candidates(client, source)
    if source.discovery == "ckan":
        return _ckan_candidates(client, source, day)
    return _html_candidates(client, source, day)


def latest(candidates: list[Candidate]) -> Candidate:
    if not candidates:
        raise FetchError("no files found on the source page")
    return max(candidates, key=lambda c: periods.key(c.period))

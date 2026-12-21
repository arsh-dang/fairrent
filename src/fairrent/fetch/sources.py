"""Load and validate `config/sources.toml`. Anything odd is refused (fail closed)."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fairrent.fetch.errors import SourceConfigError

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DISCOVERY = ("html_links", "ckan", "fixed_url")
FILE_TYPES = ("xlsx", "shapefile_zip")
MAX_SOURCE_BYTES = 1024**3  # hard ceiling in code: no config can raise a cap above 1 GiB
SIZE_MARGIN_PERCENT = 150  # cap = 1.5 x the real size, for sources that declare it
MODES = ("auto", "manual")
LAYOUTS = ("rows", "wide_medians")
FILE_SIGNATURES = {"xlsx": b"PK\x03\x04", "shapefile_zip": b"PK\x03\x04"}  # both are zips
FILE_EXTENSIONS = {"xlsx": ".xlsx", "shapefile_zip": ".zip"}


@dataclass(frozen=True)
class Source:
    name: str
    title: str
    page_url: str
    discovery: str
    allowed_hosts: tuple[str, ...]
    file_type: str
    content_types: tuple[str, ...]
    update_frequency: str
    licence: str
    attribution: str
    licence_url: str = ""
    licence_marker: str = ""
    link_pattern: str = ""
    ckan_api: str = ""
    ckan_id: str = ""
    ckan_license_id: str = ""
    header_row: int = 1
    sheet: str = ""
    expected_columns: tuple[str, ...] = ()
    rent_column: str = ""
    rent_unknown_values: tuple[str, ...] = ()
    resource_hosts: tuple[str, ...] = ()
    verified_by_user: str = ""
    enabled: bool = True
    mode: str = "auto"
    layout: str = "rows"
    subheader_row: int = 0
    expected_sheets: tuple[str, ...] = ()
    count_label: str = "Count"
    value_label: str = "Median"
    # fixed_url sources (ADR-0014): one exact file, pinned and size-capped
    file_url: str = ""
    url_prefix: str = ""
    expected_sha256: str = ""
    expected_bytes: int = 0
    max_bytes: int = 0  # 0 = the default 50 MB cap; else 1.5 x expected_bytes, never above 1 GiB
    zip_stem: str = ""
    edition: str = ""  # the period recorded for a fixed file, e.g. 2021-07


def _text(table: dict[str, Any], key: str, name: str, *, required: bool = True) -> str:
    value = table.get(key, "")
    if not isinstance(value, str):
        raise SourceConfigError(f"source {name}: {key} must be text")
    if required and not value.strip():
        raise SourceConfigError(f"source {name}: {key} is required")
    return value


def _list(
    table: dict[str, Any],
    key: str,
    name: str,
    *,
    required: bool = True,
    allow_empty_item: bool = False,
) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(
        isinstance(v, str) and (v or allow_empty_item) for v in value
    ):
        raise SourceConfigError(f"source {name}: {key} must be a list of text")
    if required and not value:
        raise SourceConfigError(f"source {name}: {key} must not be empty")
    return tuple(value)


def _https_host(url: str, name: str, key: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise SourceConfigError(f"source {name}: {key} must be an https URL")
    return parts.hostname.lower()


def _build(name: str, table: dict[str, Any]) -> Source:
    if not NAME_RE.fullmatch(name):
        raise SourceConfigError("source name is invalid")
    hosts = _list(table, "allowed_hosts", name)
    resource_hosts = _list(table, "resource_hosts", name, required=False)
    for host in (*hosts, *resource_hosts):
        if host != host.lower() or not HOST_RE.fullmatch(host):
            raise SourceConfigError(f"source {name}: hosts must be exact host names")
    verified = _text(table, "verified_by_user", name)
    try:
        if not DATE_RE.fullmatch(verified):
            raise ValueError
        date.fromisoformat(verified)
    except ValueError:
        raise SourceConfigError(
            f"source {name}: verified_by_user must be an ISO date (YYYY-MM-DD)"
        ) from None
    discovery = _text(table, "discovery", name)
    if discovery not in DISCOVERY:
        raise SourceConfigError(f"source {name}: discovery must be one of {DISCOVERY}")
    file_type = _text(table, "file_type", name)
    if file_type not in FILE_TYPES:
        raise SourceConfigError(f"source {name}: file_type must be one of {FILE_TYPES}")
    page_url = _text(table, "page_url", name)
    if _https_host(page_url, name, "page_url") not in hosts:
        raise SourceConfigError(f"source {name}: page_url host is not in allowed_hosts")
    header_row = table.get("header_row", 1)
    if not isinstance(header_row, int) or isinstance(header_row, bool) or header_row < 1:
        raise SourceConfigError(f"source {name}: header_row must be a positive integer")
    mode = _text(table, "mode", name, required=False) or "auto"
    layout = _text(table, "layout", name, required=False) or "rows"
    if mode not in MODES:
        raise SourceConfigError(f"source {name}: mode must be one of {MODES}")
    if layout not in LAYOUTS:
        raise SourceConfigError(f"source {name}: layout must be one of {LAYOUTS}")
    subheader_row = table.get("subheader_row", 0)
    if not isinstance(subheader_row, int) or isinstance(subheader_row, bool) or subheader_row < 0:
        raise SourceConfigError(f"source {name}: subheader_row must be a whole number")
    if layout == "wide_medians" and subheader_row <= header_row:
        raise SourceConfigError(f"source {name}: subheader_row must be below header_row")
    expected_bytes = table.get("expected_bytes", 0)
    if (
        not isinstance(expected_bytes, int)
        or isinstance(expected_bytes, bool)
        or not 0 <= expected_bytes
        or expected_bytes * SIZE_MARGIN_PERCENT // 100 > MAX_SOURCE_BYTES
    ):
        raise SourceConfigError(
            f"source {name}: expected_bytes must be a whole number whose 1.5x cap is under 1 GiB"
        )
    enabled = table.get("enabled", True)
    if not isinstance(enabled, bool):
        raise SourceConfigError(f"source {name}: enabled must be true or false")
    source = Source(
        name=name,
        title=_text(table, "title", name),
        page_url=page_url,
        discovery=discovery,
        allowed_hosts=hosts,
        file_type=file_type,
        content_types=_list(table, "content_types", name),
        update_frequency=_text(table, "update_frequency", name),
        licence=_text(table, "licence", name),
        attribution=_text(table, "attribution", name),
        licence_url=_text(table, "licence_url", name, required=False),
        licence_marker=_text(table, "licence_marker", name, required=False),
        link_pattern=_text(table, "link_pattern", name, required=False),
        ckan_api=_text(table, "ckan_api", name, required=False),
        ckan_id=_text(table, "ckan_id", name, required=False),
        ckan_license_id=_text(table, "ckan_license_id", name, required=False),
        header_row=header_row,
        sheet=_text(table, "sheet", name, required=False),
        expected_columns=_list(table, "expected_columns", name, required=False),
        rent_column=_text(table, "rent_column", name, required=False),
        rent_unknown_values=_list(
            table, "rent_unknown_values", name, required=False, allow_empty_item=True
        ),
        resource_hosts=resource_hosts,
        verified_by_user=verified,
        enabled=enabled,
        mode=mode,
        layout=layout,
        subheader_row=subheader_row,
        expected_sheets=_list(table, "expected_sheets", name, required=False),
        count_label=_text(table, "count_label", name, required=False) or "Count",
        value_label=_text(table, "value_label", name, required=False) or "Median",
        file_url=_text(table, "file_url", name, required=False),
        url_prefix=_text(table, "url_prefix", name, required=False),
        expected_sha256=_text(table, "expected_sha256", name, required=False),
        expected_bytes=expected_bytes,
        max_bytes=expected_bytes * SIZE_MARGIN_PERCENT // 100,
        zip_stem=_text(table, "zip_stem", name, required=False),
        edition=_text(table, "edition", name, required=False),
    )
    _check_discovery_fields(source)
    return source


def _check_fixed_url(source: Source) -> None:
    name = source.name
    if source.file_type != "shapefile_zip":
        raise SourceConfigError(f"source {name}: fixed_url sources are shapefile_zip files")
    if not (source.file_url and source.url_prefix and source.edition):
        raise SourceConfigError(f"source {name}: fixed_url needs file_url, url_prefix, edition")
    parts = urlsplit(source.file_url)
    if _https_host(source.file_url, name, "file_url") not in source.allowed_hosts:
        raise SourceConfigError(f"source {name}: file_url host is not in allowed_hosts")
    prefix = urlsplit(source.url_prefix)
    if not prefix.path.endswith("/"):
        raise SourceConfigError(f"source {name}: url_prefix must end with /")
    if (
        prefix.hostname != parts.hostname
        or parts.query
        or parts.fragment
        or "%" in parts.path
        or ".." in parts.path
        or not parts.path.startswith(prefix.path)
        or not parts.path.endswith(".zip")
    ):
        raise SourceConfigError(f"source {name}: file_url must be a plain .zip under url_prefix")
    if source.expected_bytes <= 0:
        raise SourceConfigError(f"source {name}: expected_bytes is required (the real size)")
    if source.expected_sha256 and not re.fullmatch(r"[0-9a-f]{64}", source.expected_sha256):
        raise SourceConfigError(f"source {name}: expected_sha256 must be 64 lowercase hex digits")
    if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", source.edition):
        raise SourceConfigError(f"source {name}: edition must look like 2021-07")
    if not (source.licence_url and source.licence_marker):
        raise SourceConfigError(f"source {name}: fixed_url needs licence_url and licence_marker")
    if _https_host(source.licence_url, name, "licence_url") not in source.allowed_hosts:
        raise SourceConfigError(f"source {name}: licence_url host is not allowed")


def _check_discovery_fields(source: Source) -> None:
    if source.discovery == "fixed_url":
        _check_fixed_url(source)
        return
    if source.file_type == "shapefile_zip" or source.max_bytes:
        raise SourceConfigError(
            f"source {source.name}: only fixed_url sources take a zip or a size"
        )
    if source.resource_hosts and source.discovery != "ckan":
        raise SourceConfigError(f"source {source.name}: resource_hosts only apply to ckan sources")
    wide = source.layout == "wide_medians"
    if source.expected_columns and not source.rent_column and not wide:
        raise SourceConfigError(
            f"source {source.name}: rent_column is required once expected_columns is set"
        )
    if (
        source.rent_column
        and source.expected_columns
        and not wide
        and (source.rent_column not in source.expected_columns)
    ):
        raise SourceConfigError(f"source {source.name}: rent_column is not in expected_columns")
    if source.discovery == "ckan":
        if not (source.ckan_api and source.ckan_id and source.ckan_license_id):
            raise SourceConfigError(
                f"source {source.name}: ckan discovery needs ckan_api, ckan_id, ckan_license_id"
            )
        if _https_host(source.ckan_api, source.name, "ckan_api") not in source.allowed_hosts:
            raise SourceConfigError(f"source {source.name}: ckan_api host is not allowed")
        return
    if not source.link_pattern:
        raise SourceConfigError(f"source {source.name}: html_links needs link_pattern")
    try:
        re.compile(source.link_pattern)
    except re.error:
        raise SourceConfigError(
            f"source {source.name}: link_pattern is not a valid regex"
        ) from None
    if not (source.licence_url and source.licence_marker):
        raise SourceConfigError(
            f"source {source.name}: html_links needs licence_url and licence_marker"
        )
    if _https_host(source.licence_url, source.name, "licence_url") not in source.allowed_hosts:
        raise SourceConfigError(f"source {source.name}: licence_url host is not allowed")


def load_sources(path: Path) -> dict[str, Source]:
    try:
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        raise SourceConfigError("sources config is missing or is not valid TOML") from None
    sources: dict[str, Source] = {}
    for name, table in raw.items():
        if not isinstance(table, dict):
            raise SourceConfigError("each source must be a table")
        sources[name] = _build(name, table)
    return sources

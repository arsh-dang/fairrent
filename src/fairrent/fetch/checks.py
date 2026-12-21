"""Read-only inspection of a downloaded xlsx and the value checks that gate a load.

The file is untrusted. The zip is size-checked before openpyxl sees it, the workbook is opened
read-only, and no formula or macro is evaluated. Every string taken from the file is stripped of
control characters and backticks and truncated before it reaches a report.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl

from fairrent.fetch import periods
from fairrent.fetch.errors import FetchError
from fairrent.fetch.sources import Source

PREVIEW_ROWS = 5
MAX_UNCOMPRESSED = 400 * 1024 * 1024
MAX_ZIP_ENTRIES = 2000
RENT_MIN = 50.0
RENT_MAX = 5000.0
ROW_CHANGE_PERCENT = 30
REJECT_PERCENT = 5
REASONS = ("below_min", "above_max", "non_numeric", "missing")
_NUMBER = re.compile(r"^\$?([1-9][0-9]{0,2}(,[0-9]{3})+|[0-9]+)(\.[0-9]+)?$")
UNKNOWN_PERCENT = 25  # more unknown rents than this share of rows: the column is not usable
_CONTROL = re.compile(r"[\x00-\x1f\x7f`]")


def clean(value: Any, limit: int = 60) -> str:
    """Make an untrusted value safe to print in a report: no control characters or backticks."""
    return _CONTROL.sub(" ", str(value))[:limit]


def _cell(value: Any) -> str:
    return "" if value is None else clean(value)


@dataclass
class Summary:
    columns: list[str]  # cleaned for printing
    row_count: int
    raw_columns: list[str] = field(default_factory=list)  # stripped, for exact matching
    rejected: dict[str, int] = field(default_factory=lambda: dict.fromkeys(REASONS, 0))
    rent_unknown: int = 0
    rent_checked: bool = False
    preview: list[list[str]] = field(default_factory=list)

    @property
    def rent_bad(self) -> int:
        return sum(self.rejected.values())


@dataclass(frozen=True)
class Finding:
    kind: str
    detail: str


def _rent_class(value: Any, unknown: frozenset[str]) -> str:
    """One of: empty, unknown, ok, below_min, above_max, non_numeric."""
    if isinstance(value, str) and value.strip() in unknown:
        return "unknown"
    if value is None or (isinstance(value, str) and not value.strip()):
        return "unknown" if "" in unknown else "missing"
    if isinstance(value, bool):
        return "non_numeric"
    if isinstance(value, int | float):
        number = float(value)
    else:
        text = str(value).strip()
        if not _NUMBER.fullmatch(text):
            return "non_numeric"
        number = float(text.replace("$", "").replace(",", ""))
    if number != number:  # NaN
        return "non_numeric"
    if number < RENT_MIN:
        return "below_min"
    return "above_max" if number > RENT_MAX else "ok"


def _check_zip(path: Path) -> None:
    if not zipfile.is_zipfile(path):
        raise FetchError("file is not a valid xlsx")
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_ZIP_ENTRIES or sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
            raise FetchError("xlsx would expand beyond the safety limit; refusing to open it")


def _read(
    path: Path, header_row: int, sheet: str, rent_column: str, unknown: frozenset[str]
) -> Summary:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet and sheet not in workbook.sheetnames:
            raise FetchError("configured sheet was not found in the workbook")
        worksheet = workbook[sheet] if sheet else workbook.worksheets[0]
        rows = worksheet.iter_rows(values_only=True)
        columns: list[str] = []
        raw: list[str] = []
        for index, row in enumerate(rows, start=1):
            if index == header_row:
                raw = ["" if v is None else str(v).strip() for v in row]
                while raw and not raw[-1]:
                    raw.pop()
                columns = [clean(v) for v in raw]
                break
        rent_index = raw.index(rent_column) if rent_column and rent_column in raw else -1
        summary = Summary(
            columns=columns, raw_columns=raw, row_count=0, rent_checked=rent_index >= 0
        )
        for row in rows:
            if all(v is None or (isinstance(v, str) and not v.strip()) for v in row):
                continue
            summary.row_count += 1
            if len(summary.preview) < PREVIEW_ROWS:
                summary.preview.append([_cell(v) for v in row[: len(columns) or 20]])
            if rent_index >= 0:
                value = row[rent_index] if rent_index < len(row) else None  # short row = blank
                kind = _rent_class(value, unknown)
                if kind in REASONS:
                    summary.rejected[kind] += 1
                elif kind == "unknown":
                    summary.rent_unknown += 1
        return summary
    finally:
        workbook.close()


def summarise_xlsx(
    path: Path,
    header_row: int,
    sheet: str,
    rent_column: str,
    rent_unknown: Iterable[str] = (),
) -> Summary:
    failed = False
    try:
        _check_zip(path)
        return _read(path, header_row, sheet, rent_column, frozenset(rent_unknown))
    except FetchError:
        raise
    except Exception:  # noqa: BLE001 - any parser failure means "not a readable xlsx"
        failed = True
    if failed:
        raise FetchError("file is not a readable xlsx")
    raise AssertionError("unreachable")  # pragma: no cover


def evaluate(
    summary: Summary, source: Source, last: dict[str, Any] | None, period: str
) -> list[Finding]:
    """Findings that quarantine the file. `last` is the last accepted manifest entry."""
    findings: list[Finding] = []
    expected = list(source.expected_columns)
    if not expected:
        findings.append(
            Finding(
                "learning", "no expected columns configured yet; review the report and set them"
            )
        )
    else:
        if summary.raw_columns != expected:
            missing = [c for c in expected if c not in summary.raw_columns]
            extra = [c for c in summary.raw_columns if c not in expected]
            findings.append(
                Finding(
                    "drift",
                    f"columns differ from expected: {len(missing)} missing, {len(extra)} "
                    "unexpected (names are listed inside the fenced section)",
                )
            )
        if not summary.rent_checked:
            findings.append(
                Finding("rent_column_missing", "rent_column is not set or not in the header")
            )
    if summary.rent_checked and summary.rent_unknown * 100 > UNKNOWN_PERCENT * summary.row_count:
        findings.append(
            Finding(
                "rent_unknown",
                f"{summary.rent_unknown} of {summary.row_count} rows have an unknown rent "
                f"(limit is {UNKNOWN_PERCENT}% of rows)",
            )
        )
    if summary.row_count == 0:
        findings.append(Finding("no_rows", "the file has a header but no data rows"))
    if summary.rent_checked and summary.rent_bad * 100 > REJECT_PERCENT * summary.row_count:
        reasons = ", ".join(f"{k}={v}" for k, v in summary.rejected.items())
        findings.append(
            Finding(
                "rent_rejects",
                f"{summary.rent_bad} of {summary.row_count} rows have a rejected rent ({reasons}); "
                f"limit is {REJECT_PERCENT}% of rows, ${RENT_MIN:.0f}..${RENT_MAX:,.0f} a week",
            )
        )
    if last is not None:
        last_rows = last.get("rows")
        if isinstance(last_rows, int) and last_rows > 0:
            if abs(summary.row_count - last_rows) * 100 > ROW_CHANGE_PERCENT * last_rows:
                findings.append(
                    Finding(
                        "row_count",
                        f"{summary.row_count} rows vs {last_rows} in the last accepted file "
                        f"(more than {ROW_CHANGE_PERCENT}% change)",
                    )
                )
        last_period = last.get("period")
        if isinstance(last_period, str) and periods.is_valid(last_period):
            if periods.key(period) <= periods.key(last_period):
                findings.append(
                    Finding(
                        "period",
                        f"period {period} is not newer than the last accepted {last_period}",
                    )
                )
    return findings

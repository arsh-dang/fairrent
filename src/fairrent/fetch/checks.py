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
QUARTER_MONTHS = {"mar": 1, "jun": 2, "sep": 3, "dec": 4}
UNKNOWN_PERCENT = 25  # more unknown rents than this share of rows: the column is not usable
_CONTROL = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e007f`]"
)
MAX_LISTED_SHEETS = 50


def clean(value: Any, limit: int = 60) -> str:
    """Make an untrusted value safe to print in a report: no control characters or backticks."""
    return _CONTROL.sub(" ", str(value))[:limit]


def _cell(value: Any) -> str:
    return "" if value is None else clean(value)


@dataclass
class SheetInfo:
    name: str  # cleaned for printing
    raw_name: str
    area_rows: int = 0
    columns: int = 0
    first_label: str = ""
    last_label: str = ""
    latest_cells: int = 0
    latest_unknown: int = 0
    latest_bad: int = 0


@dataclass
class Summary:
    columns: list[str]  # cleaned for printing
    row_count: int
    raw_columns: list[str] = field(default_factory=list)  # stripped, for exact matching
    rejected: dict[str, int] = field(default_factory=lambda: dict.fromkeys(REASONS, 0))
    rent_unknown: int = 0
    rent_checked: bool = False
    preview: list[list[str]] = field(default_factory=list)
    sheets: list[SheetInfo] = field(default_factory=list)  # wide layout only
    latest_label: str = ""
    median_cells: int = 0
    pair_mismatch: int = 0
    count_invalid: int = 0
    structure: list[str] = field(default_factory=list)

    @property
    def rent_bad(self) -> int:
        return sum(self.rejected.values())


@dataclass(frozen=True)
class Finding:
    kind: str
    detail: str


def rent_class(value: Any, unknown: frozenset[str]) -> str:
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


def check_zip(path: Path) -> None:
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
                kind = rent_class(value, unknown)
                if kind in REASONS:
                    summary.rejected[kind] += 1
                elif kind == "unknown":
                    summary.rent_unknown += 1
        return summary
    finally:
        workbook.close()


def period_from_label(label: str) -> str | None:
    """`Jun 2026` -> `2026-Q2`; only quarter-end months are valid."""
    parts = label.split()
    if len(parts) != 2 or not parts[1].isascii() or not parts[1].isdigit():
        return None
    quarter = QUARTER_MONTHS.get(parts[0].lower())
    period = f"{parts[1]}-Q{quarter}" if quarter else ""
    return period if periods.is_valid(period) else None


def _label(value: Any) -> str:
    """Trimmed text with internal whitespace (including NBSP) collapsed to single spaces."""
    return "" if value is None else " ".join(str(value).split())


def _read_wide(path: Path, source: Source) -> Summary:
    unknown = frozenset(source.rent_unknown_values)
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        summary = Summary(columns=[], row_count=0, rent_checked=True)
        label_sets: list[list[str]] = []
        for worksheet in workbook.worksheets:
            raw = worksheet.title
            info = SheetInfo(name=clean(raw), raw_name=raw)
            top: list[str] = []
            sub: list[str] = []
            for index, row in enumerate(worksheet.iter_rows(values_only=True), start=1):
                cells = list(row)
                if index == source.header_row:
                    top = [_label(v) for v in cells[2:]]
                    while top and not top[-1]:
                        top.pop()
                elif index == source.subheader_row:
                    sub = [_label(v) for v in cells[2:]]
                elif index > source.subheader_row:
                    _read_wide_row(cells, len(top), unknown, info, summary)
            info.columns = len(top)
            _check_structure(source, top, sub, info, summary)
            label_sets.append(top[::2])
            summary.sheets.append(info)
        if any(labels != label_sets[0] for labels in label_sets):
            summary.structure.append("period_labels_differ_between_sheets")
        summary.latest_label = summary.sheets[0].last_label if summary.sheets else ""
        summary.row_count = sum(s.area_rows for s in summary.sheets)
        return summary
    finally:
        workbook.close()


def _valid_count(value: Any) -> bool:
    """A median needs a whole-number count of at least 1."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _read_wide_row(
    cells: list[Any], width: int, unknown: frozenset[str], info: SheetInfo, summary: Summary
) -> None:
    name = _label(cells[1]) if len(cells) > 1 else ""
    if not name or name.casefold().endswith("total"):  # "Group Total" and variants: not areas
        return
    info.area_rows += 1
    padded = cells + [None] * max(0, 2 + width - len(cells))
    for k in range(0, width - width % 2, 2):
        count, median = padded[2 + k], padded[3 + k]
        kind = rent_class(median, unknown)
        summary.median_cells += 1
        count_unknown = isinstance(count, str) and count.strip() in unknown
        if count_unknown != (kind == "unknown"):
            summary.pair_mismatch += 1
        elif kind == "ok" and not _valid_count(count):
            summary.count_invalid += 1
        if kind in REASONS:
            summary.rejected[kind] += 1
        elif kind == "unknown":
            summary.rent_unknown += 1
        if k == width - width % 2 - 2:  # the latest period
            info.latest_cells += 1
            info.latest_unknown += kind == "unknown"
            info.latest_bad += kind in REASONS


def _check_structure(
    source: Source, top: list[str], sub: list[str], info: SheetInfo, summary: Summary
) -> None:
    problems: list[str] = []
    if not top or len(top) % 2:
        problems.append("period_header_not_in_pairs")
    elif any(top[k] != top[k + 1] for k in range(0, len(top), 2)):
        problems.append("period_header_not_in_pairs")
    expected_sub = [source.count_label, source.value_label] * (len(top) // 2)
    if sub[: len(top)] != expected_sub:
        problems.append("count_median_alternation")
    keys: list[tuple[int, int]] = []
    for label in top[::2]:
        period = period_from_label(label)
        if period is None:
            problems.append("bad_period_label")
            break
        keys.append(periods.key(period))
    else:
        steps = [
            (b[0] * 12 + b[1]) - (a[0] * 12 + a[1]) for a, b in zip(keys, keys[1:], strict=False)
        ]
        if any(step != 3 for step in steps):
            problems.append("periods_not_consecutive_quarters")
    info.first_label = clean(top[0]) if top else ""
    info.last_label = clean(top[-1]) if top else ""
    summary.structure += [f"{info.name}: {p}" for p in problems]


def summarise(path: Path, source: Source) -> Summary:
    """Layout-aware inspection of an untrusted file."""
    if source.layout != "wide_medians":
        return summarise_xlsx(
            path, source.header_row, source.sheet, source.rent_column, source.rent_unknown_values
        )
    failed = False
    try:
        check_zip(path)
        return _read_wide(path, source)
    except FetchError:
        raise
    except Exception:  # noqa: BLE001 - any parser failure means "not a readable xlsx"
        failed = True
    if failed:
        raise FetchError("file is not a readable xlsx")
    raise AssertionError("unreachable")  # pragma: no cover


def summarise_xlsx(
    path: Path,
    header_row: int,
    sheet: str,
    rent_column: str,
    rent_unknown: Iterable[str] = (),
) -> Summary:
    failed = False
    try:
        check_zip(path)
        return _read(path, header_row, sheet, rent_column, frozenset(rent_unknown))
    except FetchError:
        raise
    except Exception:  # noqa: BLE001 - any parser failure means "not a readable xlsx"
        failed = True
    if failed:
        raise FetchError("file is not a readable xlsx")
    raise AssertionError("unreachable")  # pragma: no cover


def evaluate(
    summary: Summary,
    source: Source,
    last: dict[str, Any] | None,
    period: str,
    *,
    ordered: bool = True,
) -> list[Finding]:
    """Findings that quarantine the file. `last` is the accepted manifest entry to compare with.

    `ordered=False` (backfill only) skips "newer than the last accepted period".
    """
    if source.layout == "wide_medians":
        return _wide_findings(summary, source, period) + _against_last(
            summary, last, period, ordered
        )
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
    return findings + _against_last(summary, last, period, ordered)


def _wide_findings(summary: Summary, source: Source, period: str) -> list[Finding]:
    findings: list[Finding] = []
    if not source.expected_sheets:
        findings.append(
            Finding("learning", "no expected sheets configured yet; review the report and set them")
        )
    else:
        found = {s.raw_name for s in summary.sheets}
        wanted = set(source.expected_sheets)
        if found != wanted:  # order does not matter; a missing or an extra sheet does
            findings.append(
                Finding(
                    "drift",
                    f"sheets differ from expected: {len(wanted - found)} missing, "
                    f"{len(found - wanted)} unexpected (names are inside the fenced section)",
                )
            )
        if summary.structure:
            findings.append(
                Finding("drift", f"{len(summary.structure)} structure problems (see the report)")
            )
    if summary.row_count == 0:
        findings.append(Finding("no_rows", "the file has no area rows"))
    elif any(sheet.area_rows == 0 for sheet in summary.sheets):
        findings.append(Finding("no_rows", "a sheet has no area rows"))
    cells = summary.median_cells
    if summary.rent_bad * 100 > REJECT_PERCENT * cells:
        reasons = ", ".join(f"{k}={v}" for k, v in summary.rejected.items())
        findings.append(
            Finding(
                "rent_rejects",
                f"{summary.rent_bad} of {cells} median cells are rejected ({reasons}); "
                f"limit is {REJECT_PERCENT}%, ${RENT_MIN:.0f}..${RENT_MAX:,.0f} a week",
            )
        )
    if summary.pair_mismatch:
        findings.append(
            Finding(
                "suppression_mismatch",
                f"{summary.pair_mismatch} Count/Median pairs are suppressed in only one cell",
            )
        )
    for sheet in summary.sheets:
        if sheet.latest_unknown * 100 > UNKNOWN_PERCENT * sheet.latest_cells:
            findings.append(
                Finding(
                    "rent_unknown",
                    f"{sheet.latest_unknown} of {sheet.latest_cells} medians are suppressed in "
                    f"the latest period of a sheet (limit is {UNKNOWN_PERCENT}% of a sheet)",
                )
            )
            break
    for sheet in summary.sheets:
        if sheet.latest_bad * 100 > REJECT_PERCENT * sheet.latest_cells:
            findings.append(
                Finding(
                    "rent_rejects",
                    f"{sheet.latest_bad} of {sheet.latest_cells} medians in the latest period of "
                    f"a sheet are rejected (limit is {REJECT_PERCENT}% of a sheet)",
                )
            )
            break
    if summary.count_invalid:
        findings.append(
            Finding(
                "count_invalid",
                f"{summary.count_invalid} medians have a count that is blank, not a whole "
                "number or below 1",
            )
        )
    label_period = period_from_label(summary.latest_label)
    if label_period is not None and label_period != period:
        findings.append(
            Finding(
                "period_mismatch",
                f"the file name gives {period} but the header's latest period is {label_period}",
            )
        )
    return findings


def _against_last(
    summary: Summary, last: dict[str, Any] | None, period: str, ordered: bool = True
) -> list[Finding]:
    findings: list[Finding] = []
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
        if ordered and isinstance(last_period, str) and periods.is_valid(last_period):
            if periods.key(period) <= periods.key(last_period):
                findings.append(
                    Finding(
                        "period",
                        f"period {period} is not newer than the last accepted {last_period}",
                    )
                )
    return findings

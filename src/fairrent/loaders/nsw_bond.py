"""NSW rental bond loader (SPEC 9.2): one accepted file -> `rent.nsw_bond_lodgements`.

The file is untrusted. It gets the same zip guard as the fetcher, is opened read-only without
evaluating formulas, and only the five schema columns are read. A row that breaks a rule is
rejected and counted by reason; nothing from a cell is ever put into SQL text (all statements are
parameterised) or into a log line (only counts are logged). The load is one transaction: delete the
period's rows, insert the new ones, or change nothing.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import openpyxl
import psycopg

from fairrent.fetch import checks, periods
from fairrent.fetch.errors import FetchError
from fairrent.fetch.sources import Source

log = logging.getLogger("fairrent.loader")

REQUIRED_COLUMNS = ("Lodgement Date", "Postcode", "Dwelling Type", "Bedrooms", "Weekly Rent")
# The file's Definitions sheet: F flat/unit, H house, T terrace/townhouse/semi-detached,
# O other (may include rooms and garages), U unknown. T -> house is TO CONFIRM with the user.
DWELLING = {"F": "unit", "H": "house", "T": "house", "O": "other"}
REJECT_PERCENT = 5
UNKNOWN_PERCENT = 10  # unknown rows are dropped data: a jump from ~2.5% is worth stopping for
MAX_ROWS = 250_000  # about ten times a normal month; blank rows count too
ALLOWED_SSLMODES = ("require", "verify-ca", "verify-full")
POSTCODE_RANGE = (2000, 2999)
BEDROOM_RANGE = (0, 10)
LOADER_ROLE = "fairrent_loader"
INSERT = (
    "INSERT INTO rent.nsw_bond_lodgements (lodgement_month, postcode, dwelling_type, bedrooms, "
    "bedrooms_is_cap, weekly_rent_aud, source, licence, source_period, row_hash, dup_seq) "
    "VALUES (%s, %s, %s, %s, false, %s, %s, %s, %s, %s, %s)"
)


class LoadError(Exception):
    """A load failed. Messages carry counts and names, never cell values or secrets."""


@dataclass(frozen=True)
class Row:
    lodgement_month: date
    postcode: str
    dwelling_type: str
    bedrooms: int
    weekly_rent: Decimal
    row_hash: str
    dup_seq: int


@dataclass
class Parsed:
    rows: list[Row] = field(default_factory=list)
    total: int = 0
    rejected: dict[str, int] = field(default_factory=dict)  # bad values, by first failing rule
    unknown: dict[str, int] = field(default_factory=dict)  # `U` markers, by column; never loaded


def period_of(path: Path) -> str:
    """The period is the directory name under data/raw/<source>/, validated (monthly only)."""
    period = path.parent.name
    if not periods.is_valid(period) or "Q" in period:
        raise LoadError("the file is not under a valid monthly period directory")
    return period


def _month(value: Any, year: int, month: int) -> date | None:
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date):
        return None
    return date(year, month, 1) if (value.year, value.month) == (year, month) else None


def _whole(value: Any, low: int, high: int, digits: int | None = None) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str):
        text = value.strip()
        if not (text.isascii() and text.isdigit() and len(text) <= 5):
            return None
        if digits is not None and len(text) != digits:
            return None
        value = int(text)
    if isinstance(value, int) and low <= value <= high:
        return value
    return None


def _is_unknown(value: Any, unknown: frozenset[str]) -> bool:
    return isinstance(value, str) and value.strip() in unknown


def _clean_row(
    cells: dict[str, Any], year: int, month: int, period: str, unknown: frozenset[str]
) -> tuple[Row | None, str, str]:
    """(row, "", "") or (None, bad_reason, "") or (None, "", unknown_column).

    A bad value anywhere makes the row `bad` (first failing rule wins); otherwise a `U` marker in
    dwelling, bedrooms or rent makes it `unknown` (the publisher's normal marker, not an error).
    `dup_seq` is set by the caller.
    """
    lodged = _month(cells["Lodgement Date"], year, month)
    if lodged is None:
        return None, "date", ""
    postcode = _whole(cells["Postcode"], *POSTCODE_RANGE, digits=4)
    if postcode is None:
        return None, "postcode", ""
    code, beds, rent_cell = cells["Dwelling Type"], cells["Bedrooms"], cells["Weekly Rent"]
    unknown_columns: list[str] = []
    dwelling = None
    if _is_unknown(code, unknown):
        unknown_columns.append("dwelling")
    else:
        dwelling = DWELLING.get(code.strip()) if isinstance(code, str) else None
        if dwelling is None:
            return None, "dwelling", ""
    bedrooms = None
    if _is_unknown(beds, unknown):
        unknown_columns.append("bedrooms")
    else:
        bedrooms = _whole(beds, *BEDROOM_RANGE)
        if bedrooms is None:
            return None, "bedrooms", ""
    kind = checks.rent_class(rent_cell, unknown)
    if kind == "unknown":
        unknown_columns.append("rent")
    elif kind != "ok":
        return None, "rent", ""
    if unknown_columns:
        return None, "", "unknown_" + unknown_columns[0]
    assert dwelling is not None and bedrooms is not None  # noqa: S101 - narrowed by the checks
    text = str(rent_cell).strip().replace("$", "").replace(",", "")
    rent = Decimal(text).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    digest = hashlib.sha256(
        f"{lodged.isoformat()}|{postcode:04d}|{dwelling}|{bedrooms}|{rent}|{period}".encode()
    ).hexdigest()
    return Row(lodged, f"{postcode:04d}", dwelling, bedrooms, rent, digest, 1), "", ""


def parse(path: Path, source: Source, period: str) -> Parsed:
    """Read and clean one file. Does not touch the database."""
    match = periods.PERIOD_RE.fullmatch(period)
    if match is None or match["month"] is None:
        raise LoadError("the period must be a month")
    year, month = int(match["year"]), int(match["month"])
    parsed = Parsed()
    unknown = frozenset(source.rent_unknown_values) - {""}
    if unknown & set(DWELLING):
        raise LoadError("an unknown marker in the source config clashes with a dwelling code")
    seen: dict[str, int] = {}
    try:
        checks.check_zip(path)
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = source.sheet or workbook.worksheets[0].title
            index: dict[str, int] = {}
            for number, row in enumerate(workbook[sheet].iter_rows(values_only=True), start=1):
                if number > MAX_ROWS:
                    raise LoadError("the file has too many rows")
                if number < source.header_row:
                    continue
                if number == source.header_row:
                    names = ["" if v is None else str(v).strip() for v in row]
                    missing = [c for c in REQUIRED_COLUMNS if c not in names]
                    if missing:
                        raise LoadError(f"required columns are missing: {', '.join(missing)}")
                    index = {c: names.index(c) for c in REQUIRED_COLUMNS}
                    continue
                cells = {c: row[i] if i < len(row) else None for c, i in index.items()}
                if all(v is None or (isinstance(v, str) and not v.strip()) for v in cells.values()):
                    continue  # blank, or notes outside the five schema columns
                parsed.total += 1
                clean_row, reason, unknown_column = _clean_row(cells, year, month, period, unknown)
                if clean_row is None:
                    if reason:
                        parsed.rejected[reason] = parsed.rejected.get(reason, 0) + 1
                    else:
                        parsed.unknown[unknown_column] = parsed.unknown.get(unknown_column, 0) + 1
                    continue
                seq = seen.get(clean_row.row_hash, 0) + 1
                seen[clean_row.row_hash] = seq
                parsed.rows.append(_with_seq(clean_row, seq))
        finally:
            workbook.close()
    except LoadError:
        raise
    except FetchError as exc:  # the zip guard: its message is fixed text
        raise LoadError(f"file refused by the safety check: {exc}") from None
    except Exception:  # noqa: BLE001 - any parser failure: not a readable xlsx, no details
        raise LoadError("file is not a readable xlsx") from None
    return parsed


def _with_seq(row: Row, seq: int) -> Row:
    return Row(
        row.lodgement_month, row.postcode, row.dwelling_type, row.bedrooms, row.weekly_rent,
        row.row_hash, seq,
    )  # fmt: skip


def check_reject_rate(*, total: int, rejected: int, valid: int, unknown: int = 0) -> None:
    """Bad values are capped at 5% of rows; `U` markers (never loaded) at 25%, as in fetch."""
    if valid == 0:
        raise LoadError("no valid rows in the file")
    if rejected * 100 > REJECT_PERCENT * total:
        raise LoadError(
            f"{rejected} of {total} rows rejected; the limit is {REJECT_PERCENT}% of rows"
        )
    if unknown * 100 > UNKNOWN_PERCENT * total:
        raise LoadError(
            f"{unknown} of {total} rows have an unknown marker; the limit is "
            f"{UNKNOWN_PERCENT}% of rows"
        )


def load_rows(conn: psycopg.Connection[Any], source: Source, period: str, parsed: Parsed) -> int:
    """Replace one period in one transaction. Returns the number of rows inserted."""
    params = [
        (r.lodgement_month, r.postcode, r.dwelling_type, r.bedrooms, r.weekly_rent, source.name,
         source.licence, period, r.row_hash, r.dup_seq)
        for r in parsed.rows
    ]  # fmt: skip
    failed = False
    try:
        with conn.transaction():
            conn.execute("DELETE FROM rent.nsw_bond_lodgements WHERE source_period = %s", (period,))
            with conn.cursor() as cursor:
                cursor.executemany(INSERT, params)
    except psycopg.Error as exc:
        log.error("nsw_bonds %s: database error %s", period, type(exc).__name__)
        failed = True
    if failed:
        raise LoadError("load failed; the previous data for this period is unchanged")
    return len(params)


def load_file(
    conn: psycopg.Connection[Any], source: Source, path: Path, report: dict[str, int] | None = None
) -> int:
    period = period_of(path)
    parsed = parse(path, source, period)
    rejected, unknown = sum(parsed.rejected.values()), sum(parsed.unknown.values())
    detail = " ".join(f"{k}={v}" for k, v in sorted({**parsed.rejected, **parsed.unknown}.items()))
    log.info("nsw_bonds %s: %d rows read, not loaded: %s", period, parsed.total, detail or "none")
    check_reject_rate(
        total=parsed.total, rejected=rejected, valid=len(parsed.rows), unknown=unknown
    )
    inserted = load_rows(conn, source, period, parsed)
    log.info("nsw_bonds %s: loaded %d rows", period, inserted)
    if report is not None:
        report.update({"loaded": inserted, "rejected": rejected, "unknown": unknown})
        report.update(parsed.rejected)
        report.update(parsed.unknown)
    return inserted


def connection_args(env: Mapping[str, str]) -> dict[str, Any]:
    """Connection settings for the loader role only. The password is never logged."""
    host = env.get("FAIRRENT_DB_HOST", "").strip()
    if not host:
        raise LoadError("FAIRRENT_DB_HOST is not set")
    password = env.get("FAIRRENT_LOADER_PASSWORD", "")
    if not password:
        raise LoadError("FAIRRENT_LOADER_PASSWORD is not set")
    port_text = env.get("FAIRRENT_DB_PORT", "5432").strip()
    if not (port_text.isascii() and port_text.isdigit() and 0 < int(port_text) < 65536):
        raise LoadError("FAIRRENT_DB_PORT must be a port number")
    if "," in host:
        raise LoadError("FAIRRENT_DB_HOST must be a single host")
    args: dict[str, Any] = {
        "host": host,
        "port": int(port_text),
        "dbname": env.get("FAIRRENT_DB_NAME", "fairrent").strip() or "fairrent",
        "user": LOADER_ROLE,
        "password": password,
    }
    local = host.startswith("/") or host in {"localhost", "127.0.0.1", "::1"}
    sslmode = env.get("FAIRRENT_DB_SSLMODE", "").strip()
    if sslmode and sslmode not in ALLOWED_SSLMODES:
        raise LoadError(f"FAIRRENT_DB_SSLMODE must be one of {', '.join(ALLOWED_SSLMODES)}")
    if sslmode or not local:  # a remote host is never reached without certificate-checked TLS
        args["sslmode"] = sslmode or "verify-full"
    return args


def loader_from_env(env: Mapping[str, str]) -> Callable[[Source, Path], Mapping[str, int]]:
    args = connection_args(env)

    def load(source: Source, path: Path) -> Mapping[str, int]:
        report: dict[str, int] = {}
        try:
            conn = psycopg.connect(**args, connect_timeout=10, autocommit=True)
        except psycopg.Error as exc:  # its text can name the host or user: log the type only
            log.error("nsw_bonds: could not connect (%s)", type(exc).__name__)
            raise LoadError("could not connect to the database as the loader role") from None
        with conn:
            load_file(conn, source, path, report)
        return report

    return load

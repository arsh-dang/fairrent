"""The figures the landing page shows about the data (SPEC AC-145)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg
import pytest

from fairrent import cli, coverage, db, envfile

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "web" / "src" / "lib" / "coverage.json"
MANIFEST = ROOT / "data" / "manifest.json"


class Rows:
    """Stands in for a connection: one row, and the SQL it was asked with."""

    def __init__(self, row: tuple[Any, ...]) -> None:
        self.row, self.asked = row, ""
        self.params: tuple[Any, ...] = ()

    def __enter__(self) -> Rows:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...]) -> Rows:
        self.asked, self.params = sql, params
        return self

    def fetchone(self) -> tuple[Any, ...]:
        return self.row


def test_the_figures_cover_the_last_24_months_held() -> None:
    from datetime import date

    rows = Rows((608849, 608, 24, date(2026, 11, 1)))
    found = coverage.figures(lambda: rows)  # type: ignore[arg-type,return-value]
    assert found == {"records": 608849, "postcodes": 608, "months": 24, "latest": "2026-11"}
    assert "rent.nsw_bond_lodgements" in rows.asked
    assert rows.params == (23,)  # the newest month and the 23 before it


def test_an_empty_database_is_not_written_down_as_coverage() -> None:
    with pytest.raises(SystemExit):
        coverage.figures(lambda: Rows((0, 0, 0, None)))  # type: ignore[arg-type,return-value]


def test_a_database_error_is_named_and_its_text_never_printed(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_: object, **__: object) -> int:
        raise psycopg.OperationalError('connection to host "db.internal" as user "someone" failed')

    monkeypatch.setattr(coverage, "write", refuse)
    monkeypatch.setattr(db, "tools_connector", lambda _: None)
    monkeypatch.setattr(envfile, "load", lambda _: {})
    assert cli.main(["coverage"]) == 1
    said = capsys.readouterr()
    assert "coverage: FAILED" in said.err
    assert "db.internal" not in said.err + said.out and "someone" not in said.err + said.out


@pytest.mark.skipif(not MANIFEST.exists(), reason="the data manifest is local, not in git")
def test_the_committed_figures_match_the_data_manifest() -> None:
    loaded = {
        entry["period"]: entry["load"]["loaded"]  # append-only: the last entry per period wins
        for entry in json.loads(MANIFEST.read_text(encoding="utf-8"))
        if entry["source"] == "nsw_bonds" and entry.get("load")
    }
    held = json.loads(FILE.read_text(encoding="utf-8"))
    # a clone with less or older data than the committed figures cannot judge them
    newest = max(loaded, default="")
    if newest < held["latest"]:
        pytest.skip("the local data is older than the committed figures")
    year, month = int(newest[:4]), int(newest[5:])
    oldest = year * 12 + month - 1 - (coverage.MONTHS - 1)
    first = f"{oldest // 12:04d}-{oldest % 12 + 1:02d}"
    window = [count for period, count in loaded.items() if period >= first]
    if len(window) < held["months"]:
        pytest.skip("the local data covers fewer months than the committed figures")
    assert (held["records"], held["months"], held["latest"]) == (
        sum(window),
        len(window),
        newest,
    ), "run `uv run fairrent coverage`"
    assert 0 < held["postcodes"] < 1000

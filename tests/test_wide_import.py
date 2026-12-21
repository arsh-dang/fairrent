"""Median (wide) sources, manual sources and `fairrent import`. Synthetic files only; no network."""

from __future__ import annotations

import dataclasses
import io
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl
import pytest
import respx

from fairrent import cli
from fairrent.fetch import checks, run
from fairrent.fetch.discover import period_from_name
from fairrent.fetch.errors import FetchError, SourceConfigError
from fairrent.fetch.sources import Source, load_sources
from fairrent.fetch.store import Store

SHEETS = ("1 bedroom flat", "3 bedroom house", "All properties")
LABELS = ("Mar 2026", "Jun 2026")  # two quarters keep the fixtures small
TODAY = date(2026, 12, 21)


def vic(**over: Any) -> Source:
    base = load_sources(Path("config/sources.toml"))["vic_moving_annual"]
    return dataclasses.replace(base, expected_sheets=SHEETS, **over)


UNSET: Any = object()


def wide_book(
    *,
    sheets: tuple[str, ...] = SHEETS,
    labels: tuple[str, ...] = LABELS,
    areas: int = 20,
    cell: Any = UNSET,
    latest_dash: int = 0,
    sub: tuple[str, ...] | None = None,
    pair_dash: bool = False,
) -> bytes:
    """Each sheet: title row, period labels (row 2), Count/Median (row 3), then area rows."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    for name in sheets:
        ws = wb.create_sheet(name)
        ws.append(["Moving annual median rent by suburb and town", None, "Lease commenced"])
        top: list[Any] = [name, None]
        for label in labels:
            top += [label, label]
        ws.append(top)
        pair = sub or ("Count", "Median")
        ws.append([None, None, *pair * len(labels)])
        for i in range(areas):
            row: list[Any] = ["Region" if i == 0 else None, f"Area {i}"]
            for q, _label in enumerate(labels):
                if q == len(labels) - 1 and i < latest_dash:
                    row += ["-", "-"]
                else:
                    row += [20 + i, 400 + i]
            if cell is not UNSET and i == 1:
                row[-1] = cell
            if pair_dash and i == 2:
                row[-2] = "-"  # count suppressed, median not
            ws.append(row)
        ws.append([None, "Group Total", 999, 450, 999, 450][: 2 + 2 * len(labels)])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write(
    tmp: Path, data: bytes, name: str = "Moving annual median rent - June Quarter 2026.xlsx"
) -> Path:
    path = tmp / name
    path.write_bytes(data)
    return path


def kinds(
    path: Path, source: Source | None = None, last: dict[str, Any] | None = None
) -> list[str]:
    source = source or vic()
    summary = checks.summarise(path, source)
    return [f.kind for f in checks.evaluate(summary, source, last, "2026-Q2")]


# ---- config -----------------------------------------------------------------------------------


def test_the_real_config_marks_victoria_manual_and_wide() -> None:
    source = load_sources(Path("config/sources.toml"))["vic_moving_annual"]
    assert source.mode == "manual" and source.layout == "wide_medians"
    assert (source.header_row, source.subheader_row) == (2, 3)
    assert source.rent_unknown_values == ("-",)
    assert load_sources(Path("config/sources.toml"))["nsw_bonds"].mode == "auto"


def test_config_rejects_bad_mode_layout_and_rows(tmp_path: Path) -> None:
    text = Path("config/sources.toml").read_text()
    for old, new in (
        ('mode = "manual"', 'mode = "sometimes"'),
        ('layout = "wide_medians"', 'layout = "grid"'),
        ("subheader_row = 3", "subheader_row = 2"),  # must be below header_row
    ):
        assert old in text
        cfg = tmp_path / "s.toml"
        cfg.write_text(text.replace(old, new))
        with pytest.raises(SourceConfigError):
            load_sources(cfg)


def test_wide_sources_do_not_need_a_rent_column() -> None:
    assert vic().rent_column == ""


# ---- wide checks ------------------------------------------------------------------------------


def test_a_clean_wide_file_has_no_findings(tmp_path: Path) -> None:
    assert kinds(write(tmp_path, wide_book())) == []


def test_every_sheet_is_read_and_area_rows_are_counted(tmp_path: Path) -> None:
    summary = checks.summarise(write(tmp_path, wide_book(areas=20)), vic())
    assert [s.name for s in summary.sheets] == list(SHEETS)
    assert all(s.area_rows == 20 for s in summary.sheets)
    assert summary.row_count == 60  # Group Total rows are not areas
    assert summary.latest_label == "Jun 2026"
    assert all((s.first_label, s.last_label) == ("Mar 2026", "Jun 2026") for s in summary.sheets)


def test_only_median_cells_are_rent_checked(tmp_path: Path) -> None:
    # counts of 0 or huge are never rent-checked; the medians are all in range
    assert kinds(write(tmp_path, wide_book(areas=20))) == []
    summary = checks.summarise(write(tmp_path, wide_book(areas=20)), vic())
    assert summary.rent_bad == 0 and summary.median_cells == 3 * 20 * 2


@pytest.mark.parametrize("bad", [10, 6000, "abc", None])
def test_one_bad_median_is_tolerated_but_counted(tmp_path: Path, bad: Any) -> None:
    summary = checks.summarise(write(tmp_path, wide_book(cell=bad)), vic())
    assert summary.rent_bad == 3  # the same cell on each of the three sheets
    assert "rent_rejects" not in kinds(write(tmp_path, wide_book(cell=bad)))


def test_more_than_five_percent_bad_medians_are_held(tmp_path: Path) -> None:
    data = wide_book(areas=2, cell=10)  # row 1 of 2 is bad in the latest period only: 3 of 12
    assert "rent_rejects" in kinds(write(tmp_path, data))


def test_suppressed_pairs_are_consistent_or_held(tmp_path: Path) -> None:
    assert kinds(write(tmp_path, wide_book(latest_dash=2))) == []
    assert "suppression_mismatch" in kinds(write(tmp_path, wide_book(pair_dash=True)))


def test_suppression_share_is_capped_in_the_latest_period_only(tmp_path: Path) -> None:
    assert "rent_unknown" not in kinds(write(tmp_path, wide_book(areas=20, latest_dash=5)))  # 25%
    assert "rent_unknown" in kinds(write(tmp_path, wide_book(areas=20, latest_dash=6)))  # 30%


@pytest.mark.parametrize(
    "data",
    [
        wide_book(sheets=("1 bedroom flat", "All properties")),
        wide_book(sheets=("1 bedroom flat", "3 bedroom house", "Other")),
        wide_book(sub=("Median", "Count")),
        wide_book(labels=("Mar 2026", "Sep 2026")),  # a quarter is missing
        wide_book(labels=("Jun 2026", "Mar 2026")),  # descending
        wide_book(labels=("Jan 2026", "Apr 2026")),  # not quarter ends
    ],
)
def test_structure_drift_is_held(tmp_path: Path, data: bytes) -> None:
    assert "drift" in kinds(write(tmp_path, data))


def test_empty_expected_sheets_means_learning_mode(tmp_path: Path) -> None:
    source = dataclasses.replace(vic(), expected_sheets=())
    assert kinds(write(tmp_path, wide_book()), source) == ["learning"]


def test_period_follows_the_last_label_and_must_match_the_name(tmp_path: Path) -> None:
    summary = checks.summarise(write(tmp_path, wide_book()), vic())
    assert checks.period_from_label(summary.latest_label) == "2026-Q2"
    source = vic()
    found = [f.kind for f in checks.evaluate(summary, source, None, "2026-Q1")]
    assert "period_mismatch" in found


def test_row_count_and_period_rules_still_apply(tmp_path: Path) -> None:
    path = write(tmp_path, wide_book())
    last = {"rows": 200, "period": "2026-Q1"}
    assert "row_count" in kinds(path, last=last)
    last = {"rows": 60, "period": "2026-Q2"}
    assert "period" in kinds(path, last=last)


def test_quarter_names_accept_the_word_quarter() -> None:
    source = vic()
    assert (
        period_from_name(source, "Moving annual median rent - June Quarter 2026.xlsx") == "2026-Q2"
    )
    assert period_from_name(source, "Moving Annual Rents by Suburb - Jun 2026") == "2026-Q2"


def test_a_corrupt_or_empty_wide_file_is_unreadable_not_a_crash(tmp_path: Path) -> None:
    bad = write(tmp_path, b"PK\x03\x04 broken", "bad.xlsx")
    with pytest.raises(Exception, match="xlsx"):
        checks.summarise(bad, vic())


# ---- the learning report ----------------------------------------------------------------------


def test_learning_report_lists_every_sheet_inside_the_fence(tmp_path: Path) -> None:
    store = Store(tmp_path / "data")
    source = dataclasses.replace(vic(), expected_sheets=())
    path = write(tmp_path, wide_book(sheets=("1 bedroom flat", "Evil`\n# sheet", "All properties")))
    result = run.import_file(source, store, path, TODAY)
    assert result.exit_code == 3
    report = next((store.root / "drift").glob("vic_moving_annual-*.md")).read_text()
    inside = report.split("```")[1]
    for name in ("1 bedroom flat", "All properties"):
        assert f"sheet: {name}" in inside
    assert "Evil" in inside and "Evil`" not in report and "\n# sheet" not in report
    assert "Mar 2026" in inside and "Jun 2026" in inside and "area rows: 20" in inside


# ---- import -----------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data")


def test_import_promotes_a_clean_file_and_records_it_as_manual(
    tmp_path: Path, store: Store
) -> None:
    path = write(tmp_path, wide_book())
    with respx.mock(assert_all_called=False) as router:
        result = run.import_file(vic(), store, path, TODAY)
        assert not router.calls  # no network at all
    assert result.exit_code == 0 and result.status == "fetched" and result.period == "2026-Q2"
    entry = store.last_entry("vic_moving_annual")
    assert entry is not None
    assert entry["acquired"] == "manual" and entry["url"] == "manual"
    assert entry["sha256"] == run.file_sha256(path) and entry["status"] == "fetched"
    assert store.raw_file("vic_moving_annual", "2026-Q2").read_bytes() == path.read_bytes()
    assert not store.quarantine_file("vic_moving_annual", "2026-Q2").exists()


def test_import_holds_a_bad_file_with_a_report(tmp_path: Path, store: Store) -> None:
    path = write(tmp_path, wide_book(sheets=("1 bedroom flat", "All properties")))
    result = run.import_file(vic(), store, path, TODAY)
    assert result.exit_code == 3 and "drift" in result.message
    assert store.quarantine_file("vic_moving_annual", "2026-Q2").exists()
    entry = store.last_entry("vic_moving_annual")
    assert entry is not None and entry["status"] == "quarantined" and entry["acquired"] == "manual"


def test_import_twice_is_idempotent(tmp_path: Path, store: Store) -> None:
    path = write(tmp_path, wide_book())
    run.import_file(vic(), store, path, TODAY)
    again = run.import_file(vic(), store, path, TODAY)
    assert again.status == "skipped" and again.exit_code == 0
    assert len(store.read_manifest()) == 1


def test_import_refuses_non_manual_sources(tmp_path: Path, store: Store) -> None:
    nsw = load_sources(Path("config/sources.toml"))["nsw_bonds"]
    with pytest.raises(Exception, match="manual"):
        run.import_file(nsw, store, write(tmp_path, wide_book()), TODAY)


def test_import_refuses_symlinks_wrong_type_missing_and_oversize(
    tmp_path: Path, store: Store
) -> None:
    real = write(tmp_path, wide_book())
    link = tmp_path / "link.xlsx"
    link.symlink_to(real)
    for bad in (link, tmp_path / "missing.xlsx", write(tmp_path, b"<html>", "page.xlsx")):
        with pytest.raises(Exception):  # noqa: B017 - FetchError subclass checked below
            run.import_file(vic(), store, bad, TODAY)
    text = write(tmp_path, wide_book(), "data.csv")
    with pytest.raises(Exception, match="xlsx"):
        run.import_file(vic(), store, text, TODAY)
    with pytest.raises(Exception, match="size"):
        run.import_file(vic(), store, real, TODAY, max_bytes=10)
    assert store.read_manifest() == []  # nothing recorded for refused files


def test_wide_period_comes_from_the_header_when_the_name_has_none(
    tmp_path: Path, store: Store
) -> None:
    data = wide_book()
    renamed = write(tmp_path, data, "mystery.xlsx")
    # the header gives the period (Jun 2026) so this works; a rows-layout file would not
    assert run.import_file(vic(), store, renamed, TODAY).period == "2026-Q2"


def test_a_filename_that_disagrees_with_the_header_is_held(tmp_path: Path, store: Store) -> None:
    path = write(tmp_path, wide_book(), "Moving annual median rent - March Quarter 2026.xlsx")
    result = run.import_file(vic(), store, path, TODAY)
    assert result.exit_code == 3 and "period_mismatch" in result.message


def test_fetch_skips_manual_sources_with_exit_zero(store: Store) -> None:
    with respx.mock(assert_all_called=False) as router:
        results = run.fetch_sources({"vic": vic()}, store, today=TODAY)
        assert not router.calls
    assert results[0].exit_code == 0 and "import" in results[0].message
    assert run.exit_code(results) == 0


def test_manual_import_obeys_the_run_lock(tmp_path: Path, store: Store) -> None:
    path = write(tmp_path, wide_book())
    with store.lock():
        result = run.import_file(vic(), store, path, TODAY)
    assert result.exit_code == 7


# ---- cli --------------------------------------------------------------------------------------


def test_cli_import_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write(tmp_path, wide_book())
    config = tmp_path / "s.toml"
    text = Path("config/sources.toml").read_text()
    approved = re.search(r"expected_sheets = \[[^\]]*\]", text)
    assert approved is not None  # the real config lists the approved sheets (DECISION K3)
    config.write_text(
        text.replace(
            approved.group(0),
            'expected_sheets = ["1 bedroom flat", "3 bedroom house", "All properties"]',
        )
    )
    data = tmp_path / "data"
    code = cli.main(
        [
            "import",
            "--source",
            "vic_moving_annual",
            "--file",
            str(path),
            "--config",
            str(config),
            "--data-dir",
            str(data),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0 and "vic_moving_annual: fetched" in out
    assert os.path.exists(data / "manifest.json")


def test_cli_import_unknown_source_is_a_usage_error(tmp_path: Path) -> None:
    code = cli.main(
        [
            "import",
            "--source",
            "nope",
            "--file",
            str(tmp_path / "x.xlsx"),
            "--data-dir",
            str(tmp_path),
        ]
    )
    assert code == SourceConfigError.exit_code


# ---- review round ---------------------------------------------------------------------------


def test_import_refuses_when_no_period_can_be_derived(tmp_path: Path, store: Store) -> None:
    rows_source = dataclasses.replace(
        load_sources(Path("config/sources.toml"))["nsw_bonds"], mode="manual"
    )
    path = write(tmp_path, wide_book(), "mystery.xlsx")
    with pytest.raises(FetchError, match="derive the period"):
        run.import_file(rows_source, store, path, TODAY)
    assert store.read_manifest() == []
    assert not list((store.root / "quarantine").glob(".incoming-*"))  # temp copy is removed


def test_refused_files_leave_no_temp_copy_and_a_fifo_does_not_hang(
    tmp_path: Path, store: Store
) -> None:
    fifo = tmp_path / "pipe.xlsx"
    os.mkfifo(fifo)
    with pytest.raises(FetchError, match="regular"):
        run.import_file(vic(), store, fifo, TODAY)


def test_the_period_comes_from_our_copy_not_the_users_path(tmp_path: Path, store: Store) -> None:
    path = write(tmp_path, wide_book(), "mystery.xlsx")
    seen: list[Path] = []
    real = checks.summarise

    def spy(target: Path, source: Source) -> Any:
        seen.append(target)
        return real(target, source)

    import fairrent.fetch.run as run_module

    run_module.checks.summarise = spy  # type: ignore[assignment]
    try:
        run.import_file(vic(), store, path, TODAY)
    finally:
        run_module.checks.summarise = real
    assert seen and all(p != path for p in seen)


def test_one_bad_sheet_over_the_suppression_cap_holds_the_file(tmp_path: Path) -> None:
    wb = openpyxl.load_workbook(io.BytesIO(wide_book(areas=20)))
    ws = wb["3 bedroom house"]
    for r in range(4, 4 + 8):  # 8 of 20 = 40% suppressed in the latest period, one sheet only
        ws.cell(r, 5).value, ws.cell(r, 6).value = "-", "-"
    out = tmp_path / "one.xlsx"
    wb.save(out)
    assert "rent_unknown" in kinds(out)


def test_an_empty_latest_period_is_held_even_though_history_is_fine(tmp_path: Path) -> None:
    # 30 quarters, blank the latest median for 3 of 20 rows: 3 of 1,200 cells overall (0.25%),
    # but 15% of that sheet's latest period, so only the per-sheet cap can catch it
    labels = tuple(f"{m} {y}" for y in range(2019, 2026) for m in ("Mar", "Jun", "Sep", "Dec"))[:30]
    wb = openpyxl.load_workbook(
        io.BytesIO(wide_book(areas=20, labels=labels, sheets=("1 bedroom flat",)))
    )
    ws = wb.worksheets[0]
    for r in range(4, 4 + 3):
        ws.cell(r, 2 + 2 * len(labels)).value = None
    out = tmp_path / "blank.xlsx"
    wb.save(out)
    source = dataclasses.replace(vic(), expected_sheets=("1 bedroom flat",))
    summary = checks.summarise(out, source)
    assert summary.rent_bad * 100 <= 5 * summary.median_cells  # overall cap would not fire
    assert "rent_rejects" in kinds(out, source, None)


def test_a_sheet_with_no_areas_is_held(tmp_path: Path) -> None:
    wb = openpyxl.load_workbook(io.BytesIO(wide_book(areas=5)))
    ws = wb["3 bedroom house"]
    ws.delete_rows(4, ws.max_row)
    out = tmp_path / "empty.xlsx"
    wb.save(out)
    assert "no_rows" in kinds(out)


def test_learning_report_still_shows_structure_problems(tmp_path: Path, store: Store) -> None:
    source = dataclasses.replace(vic(), expected_sheets=())
    path = write(tmp_path, wide_book(sub=("Median", "Count")))
    run.import_file(source, store, path, TODAY)
    report = next((store.root / "drift").glob("vic_moving_annual-*.md")).read_text()
    assert "structure: " in report.split("```")[1] and "count_median_alternation" in report


def test_sheet_order_does_not_matter_but_a_missing_or_extra_sheet_does(tmp_path: Path) -> None:
    assert kinds(write(tmp_path, wide_book(sheets=tuple(reversed(SHEETS))))) == []
    assert "drift" in kinds(write(tmp_path, wide_book(sheets=(*SHEETS, "Notes"))))


@pytest.mark.parametrize("label", ["Group total", "Total", "GROUP TOTALS"[:-1]])
def test_total_rows_are_not_areas(tmp_path: Path, label: str) -> None:
    wb = openpyxl.load_workbook(io.BytesIO(wide_book(areas=2)))
    for ws in wb.worksheets:
        ws.append([None, label, 5, 999, 5, 999])
    out = tmp_path / "t.xlsx"
    wb.save(out)
    assert checks.summarise(out, vic()).row_count == 6


def test_a_median_needs_a_real_count(tmp_path: Path) -> None:
    for bad in (None, "n/a", 0):
        wb = openpyxl.load_workbook(io.BytesIO(wide_book(areas=20)))
        wb["1 bedroom flat"].cell(5, 5).value = bad
        out = tmp_path / "c.xlsx"
        wb.save(out)
        assert "count_invalid" in kinds(out), bad


def test_labels_with_odd_whitespace_still_pair_up(tmp_path: Path) -> None:
    wb = openpyxl.load_workbook(io.BytesIO(wide_book()))
    ws = wb["1 bedroom flat"]
    ws.cell(2, 3).value = "Mar\u00a02026"
    out = tmp_path / "w.xlsx"
    wb.save(out)
    assert kinds(out) == []


def test_bidi_and_line_separators_are_stripped_from_report_text() -> None:
    assert checks.clean("a\u202eb\u2028c\u0085d`e") == "a b c d e"


def test_long_sheet_lists_are_capped_in_the_report(tmp_path: Path, store: Store) -> None:
    names = tuple(f"S{i}" for i in range(80))
    source = dataclasses.replace(vic(), expected_sheets=())
    path = write(tmp_path, wide_book(sheets=names, areas=2))
    run.import_file(source, store, path, TODAY)
    report = next((store.root / "drift").glob("vic_moving_annual-*.md")).read_text()
    assert report.count("sheet: S") == checks.MAX_LISTED_SHEETS and "30 more sheets" in report


def test_invisible_characters_are_stripped_from_report_text() -> None:
    hidden = "a\U000e0041\ufeff\u2060\u00adb"
    assert checks.clean(hidden) == "a" + " " * 4 + "b"


def test_stale_incoming_files_are_swept_and_a_planted_link_does_not_leak(
    tmp_path: Path, store: Store
) -> None:
    quarantine = store.root / "quarantine"
    quarantine.mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    (quarantine / f".incoming-{os.getpid()}.xlsx").symlink_to(victim)
    (quarantine / ".incoming-99999.xlsx").write_bytes(b"stale")
    result = run.import_file(vic(), store, write(tmp_path, wide_book()), TODAY)
    assert result.exit_code == 0
    assert victim.read_text() == "keep me"
    assert not list(quarantine.glob(".incoming-*"))


def test_filing_errors_become_a_clean_fetch_error(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise OSError("disk full: /secret/path")

    monkeypatch.setattr(run.os, "replace", boom)
    with pytest.raises(FetchError, match="import failed") as caught:
        run.import_file(vic(), store, write(tmp_path, wide_book()), TODAY)
    assert "secret" not in str(caught.value)
    assert not list((store.root / "quarantine").glob(".incoming-*"))


def test_the_real_config_lists_the_seven_approved_sheets() -> None:
    from fairrent.fetch import sources as src

    cfg = src.load_sources(Path("config/sources.toml"))["vic_moving_annual"]
    assert set(cfg.expected_sheets) == {
        "1 bedroom flat",
        "2 bedroom flat",
        "3 bedroom flat",
        "2 bedroom house",
        "3 bedroom house",
        "4 bedroom house",
        "All properties",
    }
    assert not any("town" in name.lower() for name in cfg.expected_sheets)  # no townhouse sheet

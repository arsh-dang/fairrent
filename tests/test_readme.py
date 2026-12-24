"""The README's first screen and what moved out of it (SPEC AC-146)."""

from __future__ import annotations

import importlib.util
import json
import re
import struct
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_top_of_the_readme_shows_the_product() -> None:
    top = README[: README.index("## Quickstart")]
    for part in ("https://fairrent.fly.dev", "button-live-demo.svg", "button-source.svg",
                 "docs/screenshots/readme-hero.png", "© State of New South Wales",
                 "```mermaid"):  # fmt: skip
        assert part in top
    assert len(re.findall(r"^- ", top, re.M)) == 3


def test_the_quickstart_is_three_commands() -> None:
    block = README.split("## Quickstart")[1].split("```")[1]
    assert len([line for line in block.splitlines()[1:] if line.strip()]) == 3


def test_the_detail_is_in_the_running_guide() -> None:
    running = (ROOT / "docs" / "RUNNING.md").read_text(encoding="utf-8")
    for part in ("fairrent migrate", "fairrent fetch", "fairrent purge --apply", "/runs",
                 "Before you type anything real"):  # fmt: skip
        assert part in running
    assert "0 6 1 * *" not in README and "docs/RUNNING.md" in README


def _results_script() -> Any:
    spec = importlib.util.spec_from_file_location("results_script", ROOT / "scripts" / "results.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _held() -> dict[str, Any]:
    held: dict[str, Any] = json.loads(
        (ROOT / "web/src/lib/results.json").read_text(encoding="utf-8")
    )
    return held


LIVE = {
    "date": "2027-01-02", "model": "m", "passed": 33, "total": 34, "latency_s": 1.8, "cost_usd": 0,
}  # fmt: skip


def test_the_eval_table_is_written_from_the_counted_results() -> None:
    script = _results_script()
    evals = _held()["evals"]
    assert script.with_eval_block(README, evals, script._live()) == README
    assert "| What's tested | Example | Tasks | Passing |" in README
    assert sum(c["total"] for c in evals["categories"].values()) == evals["total"]
    assert README.count("Victoria tasks are skipped") == 1
    assert not re.search(r"^\| \d{4}-\d{2}-\d{2} \|", README, re.M)


def test_the_live_line_is_labelled_and_only_shown_for_a_real_run() -> None:
    script = _results_script()
    evals = _held()["evals"]
    assert "live" not in script.eval_block(evals, None).lower()
    said = script.eval_block(evals, LIVE)
    assert "Latest **live** run (2027-01-02, m): 33/34 passed" in said
    assert "average 1.8 s of model time per task, cost $0 (free tier)." in said


def test_every_task_has_a_category_the_readme_can_name() -> None:
    tasks = json.loads((ROOT / "evals/tasks.json").read_text(encoding="utf-8"))["tasks"]
    assert {t.get("category") for t in tasks} == set(_results_script().CATEGORIES)


def test_the_history_table_has_no_latency_or_tokens_for_replay() -> None:
    running = (ROOT / "docs" / "RUNNING.md").read_text(encoding="utf-8")
    assert "| Date | Model | Mode | Passed | Skipped | Latency | Tokens |" in running
    rows = [r.split("|")[1:-1] for r in re.findall(r"^\| \d{4}-.*$", running, re.M)]
    assert rows and all(len(r) == 7 for r in rows)
    assert all(not r[5].strip() and not r[6].strip() for r in rows if r[2].strip() == "replay")


def test_the_check_fails_when_the_eval_table_is_out_of_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _results_script()
    held = _held()["evals"]
    stale = tmp_path / "README.md"
    stale.write_text("<!-- evals:start -->\nold\n<!-- evals:end -->\n")
    monkeypatch.setattr(script, "README", stale)
    monkeypatch.setattr(script, "count", lambda _: held)
    monkeypatch.setattr("sys.argv", ["results.py", "--check", "evals"])
    assert script.main() == 1
    assert "results: evals" in capsys.readouterr().out


def test_the_hero_picture_is_wide() -> None:
    data = (ROOT / "docs/screenshots/readme-hero.png").read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    assert width == 1440 and 650 <= height <= 750


def test_no_old_name_and_no_long_dash() -> None:
    assert "CompSight" not in README
    assert "\u2014" not in README

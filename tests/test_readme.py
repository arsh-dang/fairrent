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


def test_one_eval_line_written_from_the_counted_results() -> None:
    held = json.loads((ROOT / "web/src/lib/results.json").read_text(encoding="utf-8"))
    assert f"\n{_results_script().eval_line(held['evals'])}\n" in README
    assert not re.search(r"^\| \d{4}-\d{2}-\d{2} \|", README, re.M)
    running = (ROOT / "docs" / "RUNNING.md").read_text(encoding="utf-8")
    providers = re.findall(r"^\| \d{4}-\d{2}-\d{2} \| (\w+) \|", running, re.M)
    assert providers and len(providers) == len(set(providers))  # the latest row of each


def test_the_eval_line_follows_the_counts() -> None:
    script = _results_script()
    counted = {"passed": 40, "total": 41, "skipped": 2}
    line = "Evals: 40/41 passing on recorded replies (2 Victoria tasks skipped)"
    assert script.eval_line(counted) == line
    written = script.with_eval_line("a\nEvals: 1/1 passing on recorded replies (0)\nb\n", counted)
    assert written == f"a\n{line}\nb\n"
    with pytest.raises(SystemExit):
        script.with_eval_line("no line here\n", counted)


def test_the_check_fails_when_the_eval_line_is_out_of_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _results_script()
    held = json.loads((ROOT / "web/src/lib/results.json").read_text(encoding="utf-8"))
    stale = tmp_path / "README.md"
    stale.write_text("Evals: 1/1 passing on recorded replies (0 Victoria tasks skipped)\n")
    monkeypatch.setattr(script, "README", stale)
    monkeypatch.setattr(script, "count", lambda _: held["evals"])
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

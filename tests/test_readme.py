"""The README's first screen and what moved out of it (SPEC AC-146)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_top_of_the_readme_shows_the_product() -> None:
    top = README[: README.index("## Quickstart")]
    for part in ("https://fairrent.fly.dev", "button-live-demo.svg", "button-source.svg",
                 "docs/screenshots/live-report-2300.png", "© State of New South Wales",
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


def test_one_eval_row_and_no_old_name() -> None:
    assert len(re.findall(r"^\| \d{4}-\d{2}-\d{2} \|", README, re.M)) == 1
    assert "CompSight" not in README
    assert "\u2014" not in README

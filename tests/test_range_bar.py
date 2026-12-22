"""The report's range bar (SPEC AC-116): positions and words are worked out here, from the data."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from fairrent.agent import rules

ROOT = Path(__file__).resolve().parent.parent
CMP: dict[str, Any] = {
    "basis": "record", "band": "above", "median_weekly_aud": 740,
    "fair_range": {"low": 625, "high": 850},
}  # fmt: skip


def test_the_marks_sit_in_order_inside_the_bar() -> None:
    bar = rules.range_bar(CMP, 900)
    assert bar is not None
    assert 0 < bar["low_at"] < bar["median_at"] < bar["high_at"] < bar["asking_at"] < 100
    assert (bar["low"], bar["high"], bar["median"], bar["asking"]) == (
        "$625", "$850", "$740", "$900",
    )  # fmt: skip


def test_the_words_say_what_the_picture_shows() -> None:
    bar = rules.range_bar(CMP, 900)
    assert bar is not None
    assert bar["label"] == "Typical range"
    assert bar["text"] == (
        "Asking $900 is above the typical range of $625 to $850; the median is $740."
    )


def test_no_bar_for_median_data_the_draft_never_prints_that_range() -> None:
    cmp = {**CMP, "basis": "median", "fair_range": None,
           "indicative_range": {"low": 500, "high": 600}}  # fmt: skip
    assert rules.range_bar(cmp, 700) is None


@pytest.mark.parametrize("missing", ["fair_range", "median_weekly_aud", "band"])
def test_no_bar_without_the_figures_for_one(missing: str) -> None:
    assert rules.range_bar({**CMP, missing: None}, 900) is None


def test_one_price_everywhere_does_not_divide_by_zero() -> None:
    cmp = {**CMP, "band": "within", "fair_range": {"low": 500, "high": 500},
           "median_weekly_aud": 500}  # fmt: skip
    bar = rules.range_bar(cmp, 500)
    assert bar is not None and bar["low_at"] == bar["asking_at"] == 50.0


def test_the_landing_sample_is_what_this_code_would_draw() -> None:
    sample = json.loads((ROOT / "web/src/lib/sample.json").read_text(encoding="utf-8"))
    money = {
        k: int(re.sub(r"\D", "", sample["range"][k])) for k in ("low", "high", "median", "asking")
    }
    cmp = {**CMP, "median_weekly_aud": money["median"],
           "fair_range": {"low": money["low"], "high": money["high"]}}  # fmt: skip
    assert sample["range"] == rules.range_bar(cmp, money["asking"])


def test_the_about_page_links_only_to_decisions_that_exist() -> None:
    page = (ROOT / "web/src/app/about/page.tsx").read_text(encoding="utf-8")
    named = re.findall(r'"(00\d\d-[a-z0-9-]+\.md)"', page)
    assert len(named) >= 6
    for name in named:
        assert (ROOT / "docs/adr" / name).is_file(), name


def test_the_about_page_draws_the_graph_that_runs() -> None:
    page = (ROOT / "web/src/app/about/page.tsx").read_text(encoding="utf-8")
    graph = (ROOT / "src/fairrent/agent/graph.py").read_text(encoding="utf-8")
    drawn = re.findall(r'^  \["([a-z_]+)", "', page, re.M)
    assert drawn == re.findall(r'add_node\(\s*"([a-z_]+)"', graph)


def test_the_flow_diagram_uses_the_card_radius() -> None:
    design = (ROOT / "docs/design/DESIGN.md").read_text(encoding="utf-8")
    drawing = (ROOT / "web/src/components/FlowDiagram.tsx").read_text(encoding="utf-8")
    card = re.search(r"^  card: (\d+)px", design, re.M)
    assert card and f"const RADIUS = {card.group(1)};" in drawing


def test_the_landing_samples_other_figures_agree_with_its_bar() -> None:
    sample = json.loads((ROOT / "web/src/lib/sample.json").read_text(encoding="utf-8"))

    def number(text: str) -> int:
        return int(re.sub(r"\D", "", text))

    median, asking = number(sample["range"]["median"]), number(sample["range"]["asking"])
    gap = asking - median
    assert sample["headline"] == f"${gap} above median"
    share = f"{100 * gap / median:.1f}%"
    assert sample["detail"] == f"Asking ${asking} a week, {share} more than similar homes."
    assert len(sample["cheaper"]) == int(sample["stats"][2][0])
    for area in sample["cheaper"]:
        assert area["below"] == f"${median - number(area['median'])} below"

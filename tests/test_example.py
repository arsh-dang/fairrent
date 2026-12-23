"""The recorded example on the public site is what the code and the recording give (AC-134)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "web" / "src" / "lib" / "example.json"


def test_the_example_matches_the_recording() -> None:
    checked = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts" / "example.py"), "--check"],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_the_example_holds_a_model_written_draft_on_made_up_figures() -> None:
    shown = json.loads(EXAMPLE.read_text())
    titles = [section["title"] for section in shown["view"]["sections"]]
    assert "Negotiation points" in titles and shown["model"] and shown["request"]


def test_invented_figures_carry_no_real_place_or_credit() -> None:
    shown = EXAMPLE.read_text()
    assert not re.search(r"Merewether|New South Wales|Bureau of Statistics|CC BY|nsw\.gov", shown)
    assert not re.search(r"(?<![$\d-])2[0-9]{3}(?![-\d])(?! ?2)", json.loads(shown)["request"])
    view = json.loads(shown)["view"]
    assert not re.search(r"\b22[0-9]{2}\b", json.dumps(view))  # no postcode anywhere
    assert view["sources"] == [
        "Made-up figures, invented for this example. No rental data was used."
    ]
    assert view["basis_label"].startswith("Made-up")

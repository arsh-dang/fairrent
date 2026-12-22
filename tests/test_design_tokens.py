"""The design tokens in docs/design/DESIGN.md meet the accessibility rules (AC-93, ADR-0018)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

DOC = Path(__file__).resolve().parent.parent / "docs" / "design" / "DESIGN.md"
REFERENCE = re.compile(r"\{([a-z]+)\.([A-Za-z0-9-]+)\}")
SURFACES = (
    "canvas",
    "surface-soft",
    "selected-tint",
    "hero-tint",
)  # what a ring or a border can sit on
REQUIRED = (
    "rent-check-pill", "rent-check-segment", "search-orb", "demo-note", "step-stream-item",
    "report-card", "verdict-badge-below", "verdict-badge-within", "verdict-badge-above",
    "comparables-summary", "nearby-list-row", "approval-bar", "button-approve",
    "button-request-changes", "button-reject", "notes-field", "notes-counter",
    "error-state", "rate-limit-state", "quota-state", "api-down-state", "expired-state",
    "rejected-state", "out-of-scope-state", "needs-detail-state", "not-enough-data-state",
    "attribution-footer", "focus-ring",
)  # fmt: skip


def tokens() -> dict[str, Any]:
    text = DOC.read_text(encoding="utf-8")
    assert text.startswith("---\n"), "the tokens are YAML front matter"
    loaded = yaml.safe_load(text.split("---\n", 2)[1])
    assert isinstance(loaded, dict)
    return loaded


def resolve(value: Any) -> Any:
    found = REFERENCE.fullmatch(str(value))
    assert found, f"components use token references, not raw values: {value!r}"
    group, name = found.groups()
    return tokens()[group][name]


def luminance(colour: str) -> float:
    assert re.fullmatch(r"#[0-9A-Fa-f]{6}", colour), colour
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first: str, second: str) -> float:
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def large(style: dict[str, Any]) -> bool:
    size, weight = float(style["fontSize"].removesuffix("px")), int(style["fontWeight"])
    return size >= 24 or (size >= 18.66 and weight >= 700)


def with_text() -> list[str]:
    return [name for name, part in tokens()["components"].items() if "textColor" in part]


def test_the_contrast_formula_matches_known_values() -> None:
    assert contrast("#000000", "#FFFFFF") == pytest.approx(21.0)
    assert contrast("#0077CC", "#FFFFFF") == pytest.approx(4.66, abs=0.05)


def test_every_screen_component_is_defined() -> None:
    assert set(REQUIRED) <= set(tokens()["components"])


@pytest.mark.parametrize("name", with_text())
def test_text_meets_aa_on_its_background(name: str) -> None:
    part = tokens()["components"][name]
    needed = 3.0 if large(resolve(part["typography"])) else 4.5
    found = contrast(resolve(part["textColor"]), resolve(part["backgroundColor"]))
    assert found >= needed, f"{name}: {found:.2f} is under {needed}"


@pytest.mark.parametrize("surface", SURFACES)
def test_rings_and_control_borders_stand_out_on_every_surface(surface: str) -> None:
    made = tokens()
    behind = made["colors"][surface]
    ring = made["components"]["focus-ring"]
    assert ring["width"] == "2px" and ring["offset"] == "2px"
    assert resolve(ring["outlineColor"]) == "#0077CC"
    assert contrast(resolve(ring["outlineColor"]), resolve(ring["offsetColor"])) >= 3.0
    assert contrast(resolve(ring["outlineColor"]), behind) >= 3.0, surface
    assert contrast(made["colors"]["border-control"], behind) >= 3.0


def test_the_ring_stands_out_on_the_dark_call_to_action() -> None:
    colours = tokens()["colors"]
    assert contrast(colours["primary"], colours["ink"]) >= 3.0  # a ring only: no field sits there


def test_the_accent_and_its_states() -> None:
    colours = tokens()["colors"]
    assert (colours["primary"], colours["ink"]) == ("#0077CC", "#222222")
    assert luminance(colours["primary-active"]) < luminance(colours["primary-hover"])
    assert luminance(colours["primary-hover"]) < luminance(colours["primary"])
    for name in ("primary", "primary-hover", "primary-active"):
        assert contrast(colours["on-primary"], colours[name]) >= 4.5
    assert contrast(colours["on-primary-disabled"], colours["primary-disabled"]) >= 4.5


def test_verdicts_never_rely_on_colour_alone_and_are_never_blue() -> None:
    components = tokens()["components"]
    for name in (n for n in components if n.startswith("verdict-badge")):
        part = components[name]
        assert part["icon"] and part["label"]
        assert "primary" not in part["textColor"] + part["backgroundColor"]


def test_the_pale_tint_is_only_for_selection_and_row_hover() -> None:
    for name, part in tokens()["components"].items():
        if part.get("backgroundColor") == "{colors.selected-tint}":
            assert name.endswith(("-selected", "-hover")), name


def test_components_use_references_and_the_scale_is_consistent() -> None:
    made = tokens()
    for part in made["components"].values():
        for key, value in part.items():
            if key not in ("icon", "label", "width", "offset", "height"):
                resolve(value)
    assert all(int(v.removesuffix("px")) % 4 == 0 for v in made["spacing"].values())
    assert made["spacing"]["base"] == "8px"
    assert (made["rounded"]["button"], made["rounded"]["card"]) == ("8px", "14px")
    assert list(made["shadows"]) == ["raised"]
    for name, style in made["typography"].items():
        if name == "code":  # the one other family: code names in the flow diagram
            assert style["fontFamily"].endswith("monospace")
        else:
            assert style["fontFamily"].startswith("Inter, ") and "sans-serif" in style["fontFamily"]
        assert int(style["fontWeight"]) <= 600

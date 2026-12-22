"""The landing page's footer credits are the report's own words (SPEC AC-115)."""

from __future__ import annotations

from pathlib import Path

from fairrent.agent import rules

SOURCE = Path(__file__).resolve().parent.parent / "web" / "src" / "lib" / "credits.ts"


def test_the_footer_uses_the_report_credit_licence_and_disclaimer_lines() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    for line in (*rules.CREDITS["NSW"], rules.LICENCE_LINE, rules.GENERAL_INFORMATION):
        assert f'"{line}"' in text, line


ROOT = SOURCE.parents[3]


def test_the_readme_swaps_in_a_white_wordmark_on_a_dark_theme() -> None:
    brand = ROOT / "docs" / "brand"
    light = (brand / "fairrent-logo.svg").read_text(encoding="utf-8")
    dark = (brand / "fairrent-logo-dark.svg").read_text(encoding="utf-8")
    drawing = light.split("<metadata")[0].rstrip()
    assert dark.split("</svg>")[0].rstrip() == drawing.replace('fill="#222222"', 'fill="#FFFFFF"')
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert (
        '<source media="(prefers-color-scheme: dark)" srcset="docs/brand/fairrent-logo-dark.svg">'
        in readme
    )
    assert "Icon designed with Claude." in readme

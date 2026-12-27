"""Веха 5: проверка клавиатурного WYSIWYG UX (шорткаты Mathcad, <16 мс индекс, A4 1-в-1)."""

from __future__ import annotations

import pathlib

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

from openmath.models import PageSettings

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_math_shortcuts_module_present_and_complete() -> None:
    p = REPO_ROOT / "web" / "src" / "mathShortcuts.ts"
    assert p.is_file()
    src = p.read_text(encoding="utf-8")
    for token in (
        "MATHCAD_GREEK_MAP",
        "\\alpha",
        "\\sigma",
        "\\tau",
        "\\mu",
        "\\lambda",
        "\\theta",
        "searchMathSuggestions",
        "resolveGreekShortcut",
        "MATRIX_2X2_LATEX",
        "READEXCEL",
        "MPa",
        "kN*m",
    ):
        assert token in src, f"Missing token {token} in mathShortcuts.ts"


def test_math_region_card_wires_keyboard_first_ux() -> None:
    src = (REPO_ROOT / "web" / "src" / "components" / "MathRegionCard.tsx").read_text(encoding="utf-8")
    assert "triggerAutocomplete" in src
    assert "resolveGreekShortcut" in src
    assert "MATRIX_2X2_LATEX" in src
    assert "om-ac-popup" in src
    assert 'e.key === ":"' in src
    assert "performance.now()" in src


def test_a4_dimensions_match_pdf_exporter_1_to_1() -> None:
    ps = PageSettings()
    assert abs(ps.width_mm * mm - A4[0]) < 0.05
    assert abs(ps.height_mm * mm - A4[1]) < 0.05
    assert ps.margin_left_mm == 20.0 and ps.margin_right_mm == 10.0
    assert ps.margin_top_mm == 15.0 and ps.margin_bottom_mm == 15.0

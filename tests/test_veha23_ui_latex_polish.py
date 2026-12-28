"""Unit tests for LaTeX rendering of __om_unit__, BoolOp/Compare, and MCDX show_substitution."""

from __future__ import annotations

from openmath.engine.latex_parser import expr_to_latex


def test_om_unit_renders_clean_latex_without_internal_token() -> None:
    """Internal __om_unit__("tf") wrapper renders as clean engineering LaTeX."""
    tex = expr_to_latex('w6 := 829.458 * __om_unit__("tf")')
    assert "__om_unit__" not in tex
    assert r"\mathrm{tf}" in tex


def test_boolop_and_compare_have_spacing_in_latex() -> None:
    """Boolean `and`/`or` inside conditional expressions never collapse into adjacent identifiers."""
    tex = expr_to_latex("C(x) := if_cond(x < TP, 2.5, if_cond(TP < x and x < TL, 2.5 * TP / x, 1.0))")
    assert "xandx" not in tex
    assert r"\mathrm{and}" in tex
    assert r"\mathrm{if}" in tex
    assert "if_cond" not in tex

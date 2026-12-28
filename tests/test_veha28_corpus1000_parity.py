"""Regression tests for corpus-1000 parity fixes (MCDX + Mathcad 15 XMCD)."""

from __future__ import annotations

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.xmcd import parse_xmcd_xml


def test_transpose_1d_vector_to_row_matrix_for_stack() -> None:
    ws = Worksheet(
        title="Transpose 1D",
        regions=[
            Region(id="r1", kind="math", expression="M := matrix([[1, 2], [3, 4], [5, 6]])", operator="define", y=10),
            Region(id="r2", kind="math", expression="c0 := transpose(matcol(M, 0))", operator="define", y=20),
            Region(id="r3", kind="math", expression="c1 := transpose(matcol(M, 1))", operator="define", y=30),
            Region(id="r4", kind="math", expression="S := stack(c0, c1)", operator="define", y=40),
            Region(id="r5", kind="math", expression="rows(S)", operator="eval", y=50),
            Region(id="r6", kind="math", expression="cols(S)", operator="eval", y=60),
            Region(id="r7", kind="math", expression="min(matcol(transpose(S), 1))", operator="eval", y=70),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r5"].result is not None and float(by_id["r5"].result.value) == pytest.approx(2.0)
    assert by_id["r6"].result is not None and float(by_id["r6"].result.value) == pytest.approx(3.0)
    assert by_id["r7"].result is not None and float(by_id["r7"].result.value) == pytest.approx(2.0)


def test_program_trunc_and_diff_builtins() -> None:
    ws = Worksheet(
        title="Program trunc & diff",
        regions=[
            Region(
                id="p1",
                kind="program",
                program_lang="mathcad",
                program_target="f_slope(x0)",
                program_code="d ← diff(x**2 + 3*x, x, x0)\nreturn d + trunc(2.9)",
                y=10,
            ),
            Region(id="e1", kind="math", expression="f_slope(4)", operator="eval", y=40),
            Region(id="e2", kind="math", expression="trunc(-3.7)", operator="eval", y=50),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    # d/dx(x^2 + 3x) at x=4 is 11; trunc(2.9) is 2 -> 13
    assert by_id["e1"].result is not None and by_id["e1"].result.ok
    assert float(by_id["e1"].result.value) == pytest.approx(13.0, abs=1e-4)
    assert by_id["e2"].result is not None and by_id["e2"].result.ok
    assert float(by_id["e2"].result.value) == pytest.approx(-3.0, abs=1e-9)


def test_unicode_cyrillic_and_phi_user_functions() -> None:
    ws = Worksheet(
        title="Unicode funcs",
        regions=[
            Region(id="f1", kind="math", expression="П_ср(x) := 2 * x + 1", operator="define", y=10),
            Region(id="f2", kind="math", expression="R_пер(ϕ) := cos(ϕ)", operator="define", y=20),
            Region(id="e1", kind="math", expression="П_ср(5)", operator="eval", y=30),
            Region(id="e2", kind="math", expression="R_пер(0)", operator="eval", y=40),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["e1"].result is not None and float(by_id["e1"].result.value) == pytest.approx(11.0, abs=1e-9)
    assert by_id["e2"].result is not None and float(by_id["e2"].result.value) == pytest.approx(1.0, abs=1e-9)


def test_xmcd_negative_top_align_y_and_given_with_plot() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<worksheet version="3.0.3"
  xmlns="http://schemas.mathsoft.com/worksheet30"
  xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="600" top="-30.75" width="120" align-y="18">
      <math><ml:define><ml:id>eps_top</ml:id><ml:real>5</ml:real></ml:define></math>
    </region>
    <region region-id="2" left="100" top="20" width="120" align-y="28">
      <math><ml:eval><ml:apply><ml:mult/><ml:id>eps_top</ml:id><ml:real>3</ml:real></ml:apply></ml:eval></math>
    </region>
    <region region-id="3" left="20" top="60" width="80" align-y="70">
      <math><ml:define><ml:id>x1</ml:id><ml:real>3.0</ml:real></ml:define></math>
    </region>
    <region region-id="4" left="20" top="90" width="80" align-y="100">
      <math><ml:id>Given</ml:id></math>
    </region>
    <region region-id="5" left="200" top="95" width="120" align-y="110">
      <plot/>
    </region>
    <region region-id="6" left="20" top="120" width="120" align-y="130">
      <math><ml:apply><ml:equal/><ml:apply><ml:pow/><ml:id>x1</ml:id><ml:real>2</ml:real></ml:apply><ml:real>9</ml:real></ml:apply></math>
    </region>
    <region region-id="7" left="20" top="150" width="120" align-y="160">
      <math><ml:eval><ml:apply><ml:id>Find</ml:id><ml:id>x1</ml:id></ml:apply></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    ws = parse_xmcd_xml(xml)
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    # Negative top with align-y="18" must stay near top of page 1 (~6.35 mm), never wrap to bottom
    assert by_id["x1"].y < by_id["x2"].y < 15.0
    assert by_id["x2"].result is not None and by_id["x2"].result.ok
    assert float(by_id["x2"].result.value) == pytest.approx(15.0, abs=1e-6)
    # Solve block with plot between Given and Find folds cleanly and preserves prior guess 3.0
    assert by_id["x7"].kind == "solve"
    assert by_id["x7"].guesses.get("x1") == "3.0"
    assert by_id["x7"].result is not None and by_id["x7"].result.ok


def test_xmcd_same_baseline_fraction_uses_align_y() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<worksheet version="3.0.3"
  xmlns="http://schemas.mathsoft.com/worksheet30"
  xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="72" top="54" width="60" align-y="62">
      <math><ml:define><ml:id>phi_g</ml:id><ml:real>50</ml:real></ml:define></math>
    </region>
    <region region-id="2" left="180" top="44" width="90" align-y="62">
      <math><ml:eval><ml:apply><ml:div/><ml:id>phi_g</ml:id><ml:real>2</ml:real></ml:apply></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    ev = evaluate_worksheet(parse_xmcd_xml(xml))
    by_id = {r.id: r for r in ev.regions}
    assert by_id["x2"].result is not None and by_id["x2"].result.ok
    assert float(by_id["x2"].result.value) == pytest.approx(25.0, abs=1e-6)

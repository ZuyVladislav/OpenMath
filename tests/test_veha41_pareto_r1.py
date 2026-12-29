"""Regression unit tests for Pareto Round 1: on_error/tryCatch, Coulomb unit, large CFFT range, and vectorize shapes."""

from __future__ import annotations

import math
import pathlib

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.xmcd.reader import read_xmcd


def test_inline_on_error_and_xmcd_trycatch(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="On Error Check",
        regions=[
            Region(id="r1", kind="math", expression="a := on_error(1 / 0, 42)", operator="define_eval"),
            Region(id="r2", kind="math", expression="b := on_error(on_error(1 / 0, 2 / 0), 7.5)", operator="define_eval"),
            Region(id="r3", kind="math", expression="c := on_error(10 / 2, 99)", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    res = {r.id: r.result for r in ev.regions}
    assert res["r1"].ok and math.isclose(float(res["r1"].value), 42.0)
    assert res["r2"].ok and math.isclose(float(res["r2"].value), 7.5)
    assert res["r3"].ok and math.isclose(float(res["r3"].value), 5.0)

    # XMCD <ml:tryCatch> inline inside <ml:define>
    xmcd_xml = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet version="3.0.3" xmlns="http://schemas.mathsoft.com/worksheet30" xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="10" top="10" width="100" height="20">
      <math>
        <ml:define>
          <ml:id>x</ml:id>
          <ml:tryCatch>
            <ml:apply><ml:div/><ml:real>1</ml:real><ml:real>0</ml:real></ml:apply>
            <ml:real>123</ml:real>
          </ml:tryCatch>
        </ml:define>
      </math>
    </region>
    <region region-id="2" left="10" top="40" width="100" height="20">
      <math><ml:eval><ml:id>x</ml:id></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    p = tmp_path / "trycatch.xmcd"
    p.write_text(xmcd_xml, encoding="utf-8")
    ev_x = evaluate_worksheet(read_xmcd(p))
    rx = next(r for r in ev_x.regions if r.operator == "eval")
    assert rx.result is not None and rx.result.ok
    assert math.isclose(float(rx.result.value), 123.0)


def test_coulomb_unit_and_variable_override() -> None:
    ws = Worksheet(
        title="Coulomb Unit",
        regions=[
            Region(id="q1", kind="math", expression="q := 2 * C", operator="define"),
            Region(id="i1", kind="math", expression="I_val := q / (4 * s)", operator="define_eval", result_unit="A"),
            Region(id="c1", kind="math", expression="C := 15", operator="define"),
            Region(id="c2", kind="math", expression="res_c := C + 5", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    res = {r.id: r.result for r in ev.regions}
    assert res["i1"].ok and math.isclose(float(res["i1"].value), 0.5, rel_tol=1e-9)
    assert res["c2"].ok and math.isclose(float(res["c2"].value), 20.0, rel_tol=1e-9)


def test_large_mrange_cfft_and_complex_range_in_place() -> None:
    ws = Worksheet(
        title="Large CFFT Range",
        regions=[
            Region(id="t1", kind="math", expression="t := mrange(0, 39999)", operator="define"),
            Region(id="y1", kind="math", expression="y[t] := cos(2 * π * 40 / 40000 * t)", operator="define"),
            Region(id="z1", kind="math", expression="Z := CFFT(y)", operator="define"),
            Region(id="f1", kind="math", expression="f := mrange(0, 100)", operator="define"),
            Region(id="z2", kind="math", expression="Z[f] := 2 * abs(Z[f])", operator="define"),
            Region(id="p1", kind="math", expression="peak := Z[40]", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    p1 = next(r for r in ev.regions if r.id == "p1")
    assert p1.result is not None and p1.result.ok
    assert math.isclose(float(p1.result.value), 1.0, rel_tol=1e-3)


def test_vectorize_nested_matmul_and_column_vector_div_alignment() -> None:
    ws = Worksheet(
        title="Vectorize Nested Matmul & Div Alignment",
        regions=[
            Region(id="m1", kind="math", expression="X := matrix([[1, 2], [3, 4], [5, 6]])", operator="define"),
            Region(id="f1", kind="math", expression="lin(a, b) := X * matrix([[a], [b]])", operator="define"),
            Region(id="f2", kind="math", expression="clip(v) := max(0, v)", operator="define"),
            Region(id="v1", kind="math", expression="out_v := vectorize(clip(lin(1, 2)))", operator="define_eval"),
            Region(id="d1", kind="math", expression="col_a := matrix([[10], [20], [30]])", operator="define"),
            Region(id="d2", kind="math", expression="vec_b := mrange(2, 4)", operator="define"),
            Region(id="d3", kind="math", expression="q := col_a / vec_b", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    res = {r.id: r.result for r in ev.regions}
    assert res["v1"].ok
    # X * [1; 2] = [[5], [11], [17]]
    assert res["v1"].value == [[5.0], [11.0], [17.0]]
    assert res["d3"].ok
    # Column (3,1) / 1D (3,) must stay (3,1) and not outer-broadcast to (3,3)
    assert res["d3"].value == [[5.0], [20.0 / 3.0], [7.5]] or (
        len(res["d3"].value) == 3 and len(res["d3"].value[0]) == 1
    )

"""Regression locks for systemic Mathcad parity fixes in v0.9.2."""

from __future__ import annotations

import math

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import _sanitize_var_name
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_sanitize_var_name_preserves_indexed_lhs_expressions() -> None:
    assert _sanitize_var_name("x[i + 1]") == "x[i + 1]"
    assert _sanitize_var_name("M[m, n]") == "M[m, n]"
    assert _sanitize_var_name("M.a[i + 1, j]") == "M_dot_a[i + 1, j]"
    assert _sanitize_var_name("plain,name") == "plain_cm_name"


def test_mproduct_uses_mathcad_vector_dot_product() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="n := 2", operator="define"),
            Region(id="r1", kind="math", x=10, y=30, expression="x := matrix([[1], [3], [6]])", operator="define"),
            Region(
                id="r2",
                kind="math",
                x=10,
                y=50,
                expression="p := mproduct(x - x[q], q, 0, n)",
                operator="define_eval",
            ),
            Region(
                id="r3",
                kind="math",
                x=10,
                y=70,
                expression="p_norm := abs(p)",
                operator="define_eval",
            ),
        ]
    )
    out = evaluate_worksheet(ws)
    # (x - x[0]) = [0, 2, 5]; (x - x[1]) = [-2, 0, 3]; dot = 15
    # 15 * (x - x[2]) = 15 * [-5, -3, 0] = [-75, -45, 0]
    p_res = out.regions[2].result
    n_res = out.regions[3].result
    assert p_res is not None and p_res.ok, p_res
    assert n_res is not None and n_res.ok, n_res
    assert math.isclose(float(n_res.value), math.hypot(75.0, 45.0), rel_tol=1e-6)


def test_rnd_stateful_across_large_range_and_seed_reproducible() -> None:
    ws = Worksheet(
        regions=[
            Region(id="s0", kind="math", x=10, y=10, expression="Seed(77)", operator="eval"),
            Region(id="r0", kind="math", x=10, y=30, expression="i := mrange(0, 63)", operator="define"),
            Region(id="r1", kind="math", x=10, y=50, expression="y[i] := rnd(1)", operator="define"),
            Region(id="r2", kind="math", x=10, y=70, expression="span := max(y) - min(y)", operator="define_eval"),
            Region(id="s1", kind="math", x=10, y=90, expression="Seed(77)", operator="eval"),
            Region(id="r3", kind="math", x=10, y=110, expression="y2[i] := rnd(1)", operator="define"),
            Region(id="r4", kind="math", x=10, y=130, expression="diff := max(abs(y - y2))", operator="define_eval"),
        ]
    )
    out = evaluate_worksheet(ws)
    span_res = out.regions[3].result
    diff_res = out.regions[6].result
    assert span_res is not None and span_res.ok, span_res
    assert float(span_res.value) > 0.5
    assert diff_res is not None and diff_res.ok, diff_res
    assert float(diff_res.value) == pytest.approx(0.0, abs=1e-12)


def test_tropical_year_definition_matches_mathcad() -> None:
    ureg = get_ureg()
    assert ureg.Quantity(50, "yr").to("s").magnitude == pytest.approx(1577846298.735, rel=1e-12)


def test_program_on_error_inline_rewrite_handles_nested_parens() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="p0",
                kind="program",
                x=10,
                y=10,
                program_target="safe(x)",
                operator="define",
                program_code="acc ← on_error(((1) / (x)), (99))\nacc",
            ),
            Region(id="e0", kind="math", x=10, y=40, expression="safe(0)", operator="eval"),
            Region(id="e1", kind="math", x=10, y=60, expression="safe(4)", operator="eval"),
        ]
    )
    out = evaluate_worksheet(ws)
    r0 = out.regions[1].result
    r1 = out.regions[2].result
    assert r0 is not None and r0.ok and float(r0.value) == pytest.approx(99.0)
    assert r1 is not None and r1.ok and float(r1.value) == pytest.approx(0.25)


def test_solve_block_accepts_named_constraint_labels() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="sb0",
                kind="solve",
                x=10,
                y=10,
                solve_mode="find",
                guesses={"x": "0", "y": "0"},
                constraints=["y1 := x + y = 3", "y2 := x - y = 1"],
                targets=["x", "y"],
            ),
        ]
    )
    out = evaluate_worksheet(ws)
    res = out.regions[0].result
    assert res is not None and res.ok, res
    assert res.value["x"]["value"] == pytest.approx(2.0, abs=1e-6)
    assert res.value["y"]["value"] == pytest.approx(1.0, abs=1e-6)


def test_mproduct_keeps_1d_range_slices_elementwise() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="M := matrix([[1, 2, 3], [4, 5, 6]])", operator="define"),
            Region(id="r1", kind="math", x=10, y=30, expression="j := mrange(0, 2)", operator="define"),
            Region(id="r2", kind="math", x=10, y=50, expression="p := mproduct(M[i, j], i, 0, 1)", operator="define_eval"),
        ]
    )
    out = evaluate_worksheet(ws)
    res = out.regions[2].result
    assert res is not None and res.ok, res
    assert res.value == [4.0, 10.0, 18.0]

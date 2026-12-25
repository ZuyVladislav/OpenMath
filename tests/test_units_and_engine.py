"""Tests for physical units, reactive evaluation, symbolic math, calculus, matrices, and plotting."""

from __future__ import annotations

import math

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.latex_parser import latex_to_expr
from openmath.models import Region, Worksheet
from openmath.units import format_unit_short, make_quantity, normalize_unit_expr


def test_russian_and_si_unit_normalization():
    assert normalize_unit_expr("МПа") == "MPa"
    assert normalize_unit_expr("кН·м") == "kN*m"
    assert normalize_unit_expr("1500 об/мин") == "1500 rpm"
    assert normalize_unit_expr("мм²") == "mm**2"
    assert normalize_unit_expr("чел.-ч") == "man_hour"

    q = make_quantity(250, "мм").to("m")
    assert math.isclose(q.magnitude, 0.25, rel_tol=1e-9)
    assert format_unit_short(q.units) == "m"


def test_beam_bending_with_units_and_substitution():
    ws = Worksheet(
        title="Beam Bending Check",
        regions=[
            Region(id="r1", kind="math", x=20, y=20, expression="q := 12 kN/m", operator="define"),
            Region(id="r2", kind="math", x=20, y=35, expression="L := 4 m", operator="define"),
            Region(id="r3", kind="math", x=20, y=50, expression="M_max := q * L^2 / 8", operator="define_eval", result_unit="kN*m"),
            Region(id="r4", kind="math", x=20, y=65, expression="W_x := 200 cm^3", operator="define"),
            Region(id="r5", kind="math", x=20, y=80, expression="sigma := M_max / W_x", operator="define_eval", result_unit="MPa"),
        ],
    )
    res = evaluate_worksheet(ws)
    m_reg = next(r for r in res.regions if r.id == "r3")
    s_reg = next(r for r in res.regions if r.id == "r5")

    assert m_reg.result and m_reg.result.ok
    assert math.isclose(m_reg.result.value, 24.0, rel_tol=1e-6)
    assert "kN" in m_reg.result.unit and "m" in m_reg.result.unit

    assert s_reg.result and s_reg.result.ok
    assert math.isclose(s_reg.result.value, 120.0, rel_tol=1e-6)
    assert s_reg.result.unit == "MPa"
    assert s_reg.result.substitution_latex  # handcalcs-style substitution populated


def test_russian_units_in_expressions():
    ws = Worksheet(
        title="Russian GOST Units",
        regions=[
            Region(id="r1", kind="math", y=20, expression="P := 15 кВт", operator="define"),
            Region(id="r2", kind="math", y=35, expression="n := 1500 об/мин", operator="define"),
            Region(id="r3", kind="math", y=50, expression="omega := 2 * pi * n", operator="define_eval", result_unit="rad/s"),
            Region(id="r4", kind="math", y=65, expression="T := P / omega", operator="define_eval", result_unit="N*m"),
        ],
    )
    res = evaluate_worksheet(ws)
    t_reg = next(r for r in res.regions if r.id == "r4")
    assert t_reg.result and t_reg.result.ok
    # T = 15000 / (2*pi*1500/60) = 95.492965855 N*m
    assert math.isclose(t_reg.result.value, 95.492965855, rel_tol=1e-4)


def test_dimensionality_mismatch_detected():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=20, expression="a := 5 m", operator="define"),
            Region(id="r2", kind="math", y=35, expression="F := 10 kN", operator="define"),
            Region(id="r3", kind="math", y=50, expression="bad := a + F", operator="define_eval"),
        ]
    )
    res = evaluate_worksheet(ws)
    bad = next(r for r in res.regions if r.id == "r3")
    assert bad.result and not bad.result.ok
    assert "Dimensionality error" in (bad.result.error or "")


def test_spatial_evaluation_order_top_to_bottom_left_to_right():
    # Regions intentionally stored out of order in JSON list
    ws = Worksheet(
        regions=[
            Region(id="r_out", kind="math", x=100, y=40, expression="z := x + y", operator="define_eval"),
            Region(id="r_y", kind="math", x=90, y=20, expression="y := x * 3", operator="define"),
            Region(id="r_x", kind="math", x=20, y=20, expression="x := 4", operator="define"),
        ]
    )
    res = evaluate_worksheet(ws)
    z = next(r for r in res.regions if r.id == "r_out")
    assert z.result and z.result.ok
    assert math.isclose(z.result.value, 16.0, rel_tol=1e-9)


def test_symbolic_math_matrices_calculus_and_interpolation():
    ws = Worksheet(
        regions=[
            Region(id="s1", kind="math", y=10, expression="(x + 1)^2 -> expand", operator="symbolic"),
            Region(id="s2", kind="math", y=20, expression="x^3 -> diff, x", operator="symbolic"),
            Region(id="m1", kind="math", y=30, expression="A := matrix([[2, 1], [1, 3]])", operator="define"),
            Region(id="m2", kind="math", y=40, expression="d := det(A)", operator="define_eval"),
            Region(id="c1", kind="math", y=50, expression="area := integrate(2*x, x, 0 m, 3 m)", operator="define_eval", result_unit="m^2"),
            Region(id="c2", kind="math", y=60, expression="slope := diff(x^2, x, 3)", operator="define_eval"),
            Region(id="c3", kind="math", y=70, expression="s_tot := summation(k^2, k, 1, 4)", operator="define_eval"),
            Region(id="i1", kind="math", y=80, expression="val := linterp([0, 2, 4], [0, 10, 30], 3)", operator="define_eval"),
        ]
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}

    assert by_id["s1"].ok and "x**2 + 2*x + 1" == by_id["s1"].value
    assert by_id["s2"].ok and "3*x**2" == by_id["s2"].value
    assert by_id["m2"].ok and math.isclose(by_id["m2"].value, 5.0, rel_tol=1e-6)
    assert by_id["c1"].ok and math.isclose(by_id["c1"].value, 9.0, rel_tol=1e-5)
    assert by_id["c2"].ok and math.isclose(by_id["c2"].value, 6.0, rel_tol=1e-4)
    assert by_id["c3"].ok and math.isclose(by_id["c3"].value, 30.0, rel_tol=1e-9)
    assert by_id["i1"].ok and math.isclose(by_id["i1"].value, 20.0, rel_tol=1e-9)


def test_user_function_and_svg_plot():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="q := 10 kN/m", operator="define"),
            Region(id="r2", kind="math", y=20, expression="L := 6 m", operator="define"),
            Region(id="r3", kind="math", y=30, expression="M(x) := q * x * (L - x) / 2", operator="define"),
            Region(id="r4", kind="math", y=40, expression="M_mid := M(L / 2)", operator="define_eval", result_unit="kN*m"),
            Region(
                id="p1",
                kind="plot",
                y=60,
                plot_title="Bending Moment M(x)",
                plot_exprs=["M(x)"],
                plot_var="x",
                x_min="0 m",
                x_max="L",
                x_unit="m",
                y_unit="kN*m",
                x_label="x",
                y_label="M(x)",
                samples=40,
            ),
        ]
    )
    res = evaluate_worksheet(ws)
    m_mid = next(r for r in res.regions if r.id == "r4")
    p1 = next(r for r in res.regions if r.id == "p1")

    assert m_mid.result and m_mid.result.ok
    assert math.isclose(m_mid.result.value, 45.0, rel_tol=1e-6)
    assert p1.result and p1.result.ok
    assert p1.result.plot_svg and "<svg" in p1.result.plot_svg and "<polyline" in p1.result.plot_svg
    assert len(p1.result.plot_series[0]["x"]) == 40

    # Log-scale plot verification
    ws_log = Worksheet(
        regions=[
            Region(
                id="p_log",
                kind="plot",
                y=20,
                plot_title="Bode Log Scale",
                plot_exprs=["100 / x"],
                plot_var="x",
                x_min="1",
                x_max="1000",
                log_x=True,
                log_y=True,
                samples=30,
            )
        ]
    )
    res_log = evaluate_worksheet(ws_log)
    assert res_log.regions[0].result and res_log.regions[0].result.ok
    assert "<polyline" in (res_log.regions[0].result.plot_svg or "")


def test_mathlive_latex_to_canonical_expr():
    assert latex_to_expr(r"\sigma_{max} := \frac{M}{W_x}") == "σ_max := ((M)/(W_x))"
    assert latex_to_expr(r"d := \sqrt[3]{\frac{16 \cdot T}{\pi \cdot \tau}}") == "d := ((((16 * T)/(π * τ)))**(1/(3)))"
    assert "matrix([[1, 2], [3, 4]])" in latex_to_expr(r"A := \begin{bmatrix} 1 & 2 \\ 3 & 4 \end{bmatrix}")

"""Tests for W16 advanced symbolic calculus, Fourier series, HiGHS LP, and curve_fit_stats."""

from __future__ import annotations

import math

import numpy as np
import sympy as sp

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.symbolic_advanced import (
    curve_fit_stats,
    dsolve_ode,
    fourier_coeffs,
    hessian,
    jacobian,
    linprog_solve,
    linprog_val,
    linprog_x,
    taylor_series,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_dsolve_ode_first_and_second_order_with_ics():
    # 1st order: y'(x) + 2*y(x) = 0, y(0) = 3 -> 3*exp(-2*x)
    sol1 = dsolve_ode("y'(x) + 2*y(x) = 0", "y", "x", ics={"y(0)": 3})
    x = sp.Symbol("x")
    assert sp.simplify(sol1 - 3 * sp.exp(-2 * x)) == 0

    # 2nd order harmonic oscillator: y'' + 4*y = 0, y(0)=1, y'(0)=0 -> cos(2*x)
    sol2 = dsolve_ode("y'' + 4*y == 0", "y", "x", ics="y(0)=1, y'(0)=0")
    assert sp.simplify(sol2 - sp.cos(2 * x)) == 0

    # General solution without ICs contains integration constant C1
    sol_gen = dsolve_ode("dy/dx - 3*y = 0", "y", "x")
    assert "C1" in str(sol_gen) and "exp(3*x)" in str(sol_gen)


def test_jacobian_hessian_and_taylor_series():
    # Jacobian of [x^2 + y, x * y] w.r.t. [x, y] -> [[2x, 1], [y, x]]
    j_sym = jacobian(["x^2 + y", "x * y"], ["x", "y"])
    x, y = sp.Symbol("x"), sp.Symbol("y")
    assert j_sym[0, 0] == 2 * x and j_sym[0, 1] == 1
    assert j_sym[1, 0] == y and j_sym[1, 1] == x

    j_num = jacobian(["x^2 + y", "x * y"], ["x", "y"], point=[3.0, 4.0])
    assert np.allclose(j_num, [[6.0, 1.0], [4.0, 3.0]])

    # Hessian of x^3 + 2*x*y + y^2 -> [[6x, 2], [2, 2]]
    h_num = hessian("x^3 + 2*x*y + y^2", ["x", "y"], point={"x": 2.0, "y": 5.0})
    assert np.allclose(h_num, [[12.0, 2.0], [2.0, 2.0]])

    # Taylor series of sin(x) around 0 up to order 6 -> x - x^3/6 + x^5/120
    ts = taylor_series("sin(x)", "x", 0, 6)
    assert sp.simplify(ts - (x - x ** 3 / 6 + x ** 5 / 120)) == 0


def test_fourier_coeffs_with_pint_units_matches_analytical():
    ureg = get_ureg()
    T = ureg.Quantity(20.0, "ms")  # 50 Hz mains period

    # f(t) = 1.5 + 3*cos(w*t) + 4*sin(w*t) + 2*sin(3*w*t) [V]
    def signal_fn(t):
        th = 2.0 * math.pi * (t / T).to("dimensionless").magnitude
        return ureg.Quantity(1.5 + 3.0 * np.cos(th) + 4.0 * np.sin(th) + 2.0 * np.sin(3.0 * th), "V")

    tbl = fourier_coeffs(signal_fn, T, n_harm=5)
    assert tbl.shape == (6, 4)
    # k=0: DC = a0/2 = 1.5 -> a0 = 3.0, amp0 = 1.5
    assert math.isclose(float(tbl[0, 1]), 3.0, abs_tol=1e-6)
    assert math.isclose(float(tbl[0, 3]), 1.5, abs_tol=1e-6)
    # k=1: a1 = 3.0, b1 = 4.0, amp1 = 5.0
    assert math.isclose(float(tbl[1, 1]), 3.0, abs_tol=1e-6)
    assert math.isclose(float(tbl[1, 2]), 4.0, abs_tol=1e-6)
    assert math.isclose(float(tbl[1, 3]), 5.0, abs_tol=1e-6)
    # k=2: ~0; k=3: b3 = 2.0, amp3 = 2.0
    assert abs(float(tbl[2, 3])) < 1e-6
    assert math.isclose(float(tbl[3, 2]), 2.0, abs_tol=1e-6)


def test_linprog_highs_production_optimization_and_curve_fit_stats():
    # Maximize profit 40*x1 + 30*x2 subject to x1 + x2 <= 12, 2*x1 + x2 <= 16, x1,x2 >= 0
    # Optimum: x1 = 4, x2 = 8, profit = 40*4 + 30*8 = 400
    res = linprog_solve(
        c=[40, 30],
        A_ub=[[1, 1], [2, 1]],
        b_ub=[12, 16],
        bounds=[(0, None), (0, None)],
        maximize=True,
    )
    assert res["success"] is True
    assert np.allclose(linprog_x(res), [4.0, 8.0], atol=1e-6)
    assert math.isclose(linprog_val(res), 400.0, rel_tol=1e-6)

    # Nonlinear exponential decay fit y = a * exp(-b * x) + c with tiny noise
    xs = np.linspace(0.0, 4.0, 40)
    rng = np.random.default_rng(123)
    ys = 5.0 * np.exp(-0.8 * xs) + 1.2 + rng.normal(0.0, 0.01, size=xs.shape)
    params, std_errs, r2 = curve_fit_stats(lambda x, a, b, c: a * np.exp(-b * x) + c, xs, ys, [4.0, 0.5, 1.0])
    assert math.isclose(params[0], 5.0, abs_tol=0.05)
    assert math.isclose(params[1], 0.8, abs_tol=0.03)
    assert math.isclose(params[2], 1.2, abs_tol=0.05)
    assert all(e < 0.05 for e in std_errs)
    assert r2 > 0.999


def test_worksheet_symbolic_advanced_and_lp_pipeline():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression='ode_sol := dsolve_ode("y\' + 2*y = 0", "y", "x", "y(0)=5")', operator="define_eval"),
            Region(id="r2", kind="math", y=30, expression='tay := taylor_series("exp(x)", "x", 0, 4)', operator="define_eval"),
            Region(id="r3", kind="math", y=50, expression='J_sym := jacobian(["x^2 + y", "x*y"], ["x", "y"])', operator="define_eval"),
            Region(id="r4", kind="math", y=70, expression='H := hessian("x^2 + 3*y^2", ["x", "y"], [1, 1])', operator="define"),
            Region(id="r5", kind="math", y=90, expression="H[1, 1]", operator="eval"),
            Region(id="r6", kind="math", y=110, expression="lp := linprog_solve([-3, -5], [[1, 0], [0, 2], [3, 2]], [4, 12, 18])", operator="define"),
            Region(id="r7", kind="math", y=130, expression="opt_val := -linprog_val(lp)", operator="define_eval"),
            Region(id="r8", kind="math", y=150, expression="lp_eq := linprog_solve([2, 3], [[1, 0]], [10], None, [[1, 1]], [6])", operator="define"),
            Region(id="r9", kind="math", y=170, expression="eq_val := linprog_val(lp_eq)", operator="define_eval"),
            Region(id="r10", kind="math", y=190, expression="sig(t) := 2 + 3*cos(2*pi*t/1)", operator="define"),
            Region(id="r11", kind="math", y=210, expression="fc := fourier_coeffs(sig, 1, 2)", operator="define"),
            Region(id="r12", kind="math", y=230, expression="fc[1, 3]", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r1"].result and by_id["r1"].result.ok and "5" in str(by_id["r1"].result.display_value)
    assert by_id["r2"].result and by_id["r2"].result.ok and "x**3/6" in str(by_id["r2"].result.display_value)
    assert by_id["r3"].result and by_id["r3"].result.ok and "2*x" in str(by_id["r3"].result.display_value)
    assert math.isclose(float(by_id["r5"].result.value), 6.0, rel_tol=1e-9)
    # Max 3x + 5y s.t. x<=4, 2y<=12, 3x+2y<=18 -> (2, 6) -> 36
    assert math.isclose(float(by_id["r7"].result.value), 36.0, rel_tol=1e-6)
    # Min 2x + 3y s.t. x + y = 6, 0 <= x <= 10, y >= 0 -> (6, 0) -> 12
    assert math.isclose(float(by_id["r9"].result.value), 12.0, rel_tol=1e-6)
    assert math.isclose(float(by_id["r12"].result.value), 3.0, abs_tol=1e-5)
    assert len(ev.model_dump_json()) > 500

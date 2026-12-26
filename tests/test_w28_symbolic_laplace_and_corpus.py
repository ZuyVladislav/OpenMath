"""Wave W28 tests: symbolic Laplace / inverse Laplace transforms, partial fractions,
and closed-form symbolic equation solver (`openmath/engine/symbolic_transforms.py`).
"""

from __future__ import annotations

import sympy as sp

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.symbolic_transforms import (
    inv_laplace_transform,
    laplace_transform,
    partial_fractions,
    solve_symbolic,
)
from openmath.models import Region, Worksheet


def test_laplace_and_inverse_laplace_transforms_standard_pairs() -> None:
    s, t, a, w = sp.symbols("s t a w")

    # L{exp(-a*t)} = 1/(s + a)
    L1 = laplace_transform("exp(-a*t)", "t", "s")
    assert sp.simplify(L1 - 1 / (s + a)) == 0

    # L{sin(w*t)} = w/(s^2 + w^2)
    L2 = laplace_transform("sin(w*t)", "t", "s")
    assert sp.simplify(L2 - w / (s ** 2 + w ** 2)) == 0

    # L{t^2} = 2/s^3
    L3 = laplace_transform("t^2", "t", "s")
    assert sp.simplify(L3 - 2 / (s ** 3)) == 0

    # L^-1{1/(s + 3)} = exp(-3*t)
    iL1 = inv_laplace_transform("1 / (s + 3)", "s", "t")
    assert sp.simplify(iL1 - sp.exp(-3 * t)) == 0

    # L^-1{1/(s*(s + 2))} = (1 - exp(-2*t))/2
    iL2 = inv_laplace_transform("1 / (s * (s + 2))", "s", "t")
    assert sp.simplify(iL2 - (1 - sp.exp(-2 * t)) / 2) == 0

    # L^-1{w/(s^2 + w^2)} = sin(w*t)
    iL3 = inv_laplace_transform("w / (s^2 + w^2)", "s", "t")
    assert sp.simplify(iL3 - sp.sin(w * t)) == 0


def test_partial_fractions_and_solve_symbolic() -> None:
    s, x, a, b = sp.symbols("s x a b")

    pf = partial_fractions("1 / ((s + 1) * (s + 3))", "s")
    assert sp.simplify(pf - (sp.Rational(1, 2) / (s + 1) - sp.Rational(1, 2) / (s + 3))) == 0
    # Must actually be expanded into sum of fractions (Add), not single Mul
    assert isinstance(pf, sp.Add)

    sol_quad = solve_symbolic("x^2 - 5*x + 6 = 0", "x")
    assert set(sol_quad) == {sp.Integer(2), sp.Integer(3)}

    sol_lin = solve_symbolic("a * x + b == 0", "x")
    assert len(sol_lin) == 1
    assert sp.simplify(sol_lin[0] + b / a) == 0


def test_symbolic_transforms_inside_openmath_worksheet() -> None:
    ws = Worksheet(
        title="Laplace and partial fractions worksheet",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression='F_s := laplace_transform("exp(-2*t)", "t", "s")', operator="define_eval"),
            Region(id="r2", kind="math", x=10, y=30, expression='f_t := inv_laplace_transform("1 / (s * (s + 4))", "s", "t")', operator="define_eval"),
            Region(id="r3", kind="math", x=10, y=50, expression='pf := partial_fractions("2 / ((s + 1) * (s + 3))", "s")', operator="define_eval"),
            Region(id="r4", kind="math", x=10, y=70, expression='roots := solve_symbolic("x^2 - 7*x + 12 = 0", "x")', operator="define_eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    by_id = {r.id: r for r in out.regions}
    for rid in ("r1", "r2", "r3", "r4"):
        assert by_id[rid].result is not None and by_id[rid].result.ok, f"{rid}: {by_id[rid].result}"

    assert "s + 2" in str(by_id["r1"].result.display_value)
    assert "exp(-4*t)" in str(by_id["r2"].result.display_value)
    assert "s + 1" in str(by_id["r3"].result.display_value) and "s + 3" in str(by_id["r3"].result.display_value)
    assert "3" in str(by_id["r4"].result.display_value) and "4" in str(by_id["r4"].result.display_value)


def test_pareto_pack3_nested_diff_sheet_matcol_and_lu() -> None:
    import numpy as np
    import pytest

    ws = Worksheet(
        title="Pareto Pack 3 regression",
        regions=[
            # 1. Nested 4th-order differentiation f1 -> f2 -> f3 -> f4 on sqrt(1 + x) at x=0
            # d^4/dx^4 sqrt(1+x) at x=0 = (1/2)*(-1/2)*(-3/2)*(-5/2) = -15/16 = -0.9375
            Region(id="r1", kind="math", x=10, y=10, expression="f0(x) := sqrt(1 + x)", operator="define"),
            Region(id="r2", kind="math", x=10, y=22, expression="f1(x) := diff(f0(x), x, x, 1)", operator="define"),
            Region(id="r3", kind="math", x=10, y=34, expression="f2(x) := diff(f1(x), x, x, 1)", operator="define"),
            Region(id="r4", kind="math", x=10, y=46, expression="f3(x) := diff(f2(x), x, x, 1)", operator="define"),
            Region(id="r5", kind="math", x=10, y=58, expression="f4(x) := diff(f3(x), x, x, 1)", operator="define"),
            Region(id="r6", kind="math", x=10, y=70, expression="v4 := f4(0)", operator="define_eval"),
            Region(id="r7", kind="math", x=10, y=82, expression="d3 := diff(x^4, x, 2, 3)", operator="define_eval"),
            # 2. Sheet-level matcol(T, k) := ... with range variable k (Chebyshev recurrence)
            Region(id="r8", kind="math", x=10, y=96, expression="ii := mrange(0, 1)", operator="define"),
            Region(id="r8b", kind="math", x=10, y=102, expression="xv[ii] := 0.5 * (ii + 1)", operator="define"),
            Region(id="r9", kind="math", x=10, y=108, expression="T[ii, 0] := 1.0", operator="define"),
            Region(id="r10", kind="math", x=10, y=120, expression="T[ii, 1] := xv[ii]", operator="define"),
            Region(id="r11", kind="math", x=10, y=132, expression="k := mrange(2, 3)", operator="define"),
            Region(id="r12", kind="math", x=10, y=144, expression="matcol(T, k) := vectorize(2 * xv * matcol(T, k - 1) - matcol(T, k - 2))", operator="define"),
            Region(id="r13", kind="math", x=10, y=156, expression="t3_val := T[0, 3]", operator="define_eval"),
            # 3. LU decomposition [P | L | U] satisfying P @ M = L @ U
            Region(id="r14", kind="math", x=10, y=170, expression="M_lu := [[2, 1], [4, 3]]", operator="define"),
            Region(id="r15", kind="math", x=10, y=182, expression="PLU := lu(M_lu)", operator="define_eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    by_id = {r.id: r for r in out.regions}

    assert by_id["r6"].result is not None and by_id["r6"].result.ok, by_id["r6"].result
    assert float(by_id["r6"].result.value) == pytest.approx(-15.0 / 16.0, rel=1e-2)

    assert by_id["r7"].result is not None and by_id["r7"].result.ok, by_id["r7"].result
    assert float(by_id["r7"].result.value) == pytest.approx(48.0, rel=1e-3)

    # T_3(0.5) = 4*(0.5)^3 - 3*(0.5) = 0.5 - 1.5 = -1.0
    assert by_id["r13"].result is not None and by_id["r13"].result.ok, by_id["r13"].result
    assert float(by_id["r13"].result.value) == pytest.approx(-1.0, rel=1e-5)

    assert by_id["r15"].result is not None and by_id["r15"].result.ok, by_id["r15"].result
    plu = np.asarray(by_id["r15"].result.value, dtype=float)
    assert plu.shape == (2, 6)
    P, L, U = plu[:, :2], plu[:, 2:4], plu[:, 4:6]
    M_lu = np.array([[2.0, 1.0], [4.0, 3.0]])
    assert np.allclose(P @ M_lu, L @ U, atol=1e-9)


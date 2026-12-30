"""Unit tests for Milestone 46 Pareto Round 1 core math parity fixes:
- Relative imaginary-noise snapping (preserving small complex phasors |z| < 1e-13)
- Mathcad non-vectorized `scalar / SquareMatrix -> scalar * inv(SquareMatrix)`
- Infinite-bound `summation(..., inf)` / `mproduct(..., inf)` and native `limit(...)` in `eval`
- Complex-safe numerical `diff(...)`
"""

from __future__ import annotations

import math
import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_small_complex_phasors_preserve_imaginary_part_and_arg() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="U1 := -5.304e-12"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="define", expression="Z := 387 - 355j"),
            Region(id="r3", kind="math", page=1, x=20, y=45, operator="define_eval", expression="I1 := U1 / Z"),
            Region(id="r4", kind="math", page=1, x=20, y=60, operator="define_eval", expression="phi := arg(I1) / deg"),
            Region(id="r5", kind="math", page=1, x=20, y=75, operator="define_eval", expression="c_real := (3 + 4j) * (3 - 4j)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    i1_res = ev.regions[2].result
    phi_res = ev.regions[3].result
    creal_res = ev.regions[4].result
    assert i1_res is not None and i1_res.ok
    assert isinstance(i1_res.value, dict) and math.isclose(i1_res.value["imag"], -6.82726962878e-15, rel_tol=1e-4)
    assert phi_res is not None and phi_res.ok
    # arg((-5.304e-12) / (387 - 355j)) = -180 + atan2(355, 387) ~= -137.48 deg
    assert math.isclose(float(phi_res.value), -137.47, abs_tol=0.15)
    assert creal_res is not None and creal_res.ok and math.isclose(float(creal_res.value), 25.0, rel_tol=1e-12)


def test_scalar_divided_by_square_matrix_uses_matrix_inverse() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="R := matrix([[2, 0], [0, 4]])"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="define_eval", expression="G := 1 / R"),
            Region(id="r3", kind="math", page=1, x=20, y=45, operator="define_eval", expression="G2 := 6 / R"),
            Region(id="r4", kind="math", page=1, x=20, y=60, operator="define_eval", expression="Z := matrix([[1, 1j], [0, 2]])"),
            Region(id="r5", kind="math", page=1, x=20, y=75, operator="define_eval", expression="Y := 1 / Z"),
            Region(id="r6", kind="math", page=1, x=20, y=90, operator="define_eval", expression="chk := Z * Y"),
        ]
    )
    ev = evaluate_worksheet(ws)
    g = np.asarray(ev.regions[1].result.value, dtype=float)
    assert np.allclose(g, [[0.5, 0.0], [0.0, 0.25]])
    g2 = np.asarray(ev.regions[2].result.value, dtype=float)
    assert np.allclose(g2, [[3.0, 0.0], [0.0, 1.5]])
    chk = ev.regions[5].result
    assert chk is not None and chk.ok
    assert np.allclose(np.asarray(chk.value, dtype=float), np.eye(2), atol=1e-9)


def test_infinite_summation_product_and_native_limit_in_eval() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="eval", expression="summation(e^(-k), k, 1, inf)"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="eval", expression="mproduct(1 - 1 / (2*k + 1)^2, k, 1, inf)"),
            Region(id="r3", kind="math", page=1, x=20, y=45, operator="eval", expression="limit(sin(x) / x, x, 0)"),
            Region(id="r4", kind="math", page=1, x=20, y=60, operator="eval", expression="limit((ln(x) - 1) / (x - e), x, e)"),
            Region(id="r5", kind="math", page=1, x=20, y=75, operator="eval", expression="limit(x * ln(x), x, 0, \"+\")"),
            Region(id="r6", kind="math", page=1, x=20, y=90, operator="eval", expression="limit((1 + 1/n)^n, n, inf)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    expected = [
        1.0 / (math.e - 1.0),
        math.pi / 4.0,
        1.0,
        1.0 / math.e,
        0.0,
        math.e,
    ]
    for reg, exp_v in zip(ev.regions, expected):
        assert reg.result is not None and reg.result.ok, (reg.expression, reg.result)
        assert math.isclose(float(reg.result.value), exp_v, rel_tol=1e-4, abs_tol=1e-4), (reg.expression, reg.result.value, exp_v)


def test_complex_safe_numerical_diff() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="f(t) := exp((1 + 2j) * t)"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="eval", expression="diff(f(t), t, 0.5)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    res = ev.regions[1].result
    assert res is not None and res.ok
    # Analytical derivative: (1 + 2j) * exp((1 + 2j) * 0.5) ~= -1.8839 + 3.1690j
    assert isinstance(res.value, dict)
    assert math.isclose(res.value["real"], -1.8838943, abs_tol=1e-3)
    assert math.isclose(res.value["imag"], 3.1689669, abs_tol=1e-3)

"""Unit tests for general Mathcad Prime parity improvements (Iteration 1)."""

from __future__ import annotations

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def _eval_ws(regions: list[Region]) -> Worksheet:
    ws = Worksheet(title="parity_tests", regions=regions)
    return evaluate_worksheet(ws)


def test_bool_quantity_arithmetic_macaulay_beam() -> None:
    """Boolean step comparisons multiply/divide Pint quantities as 0/1."""
    ws = _eval_ws(
        [
            Region(id="r1", kind="math", expression="a := 2 * m"),
            Region(id="r2", kind="math", expression="q := 10 * kN / m"),
            Region(id="r3", kind="math", expression="M(x) := (x >= a) * q * a * (x - a / 2)"),
            Region(id="r4", kind="math", expression="m1 := M(1 * m)", result_unit="kN * m"),
            Region(id="r5", kind="math", expression="m2 := M(3 * m)", result_unit="kN * m"),
            Region(id="r6", kind="math", expression="r_div := (3 > 1) / (2 * m)"),
        ]
    )
    by_id = {r.id: r.result for r in ws.regions}
    assert by_id["r4"] is not None and by_id["r4"].ok and abs(by_id["r4"].value - 0.0) < 1e-9
    assert by_id["r5"] is not None and by_id["r5"].ok and abs(by_id["r5"].value - 40.0) < 1e-6
    assert by_id["r6"] is not None and by_id["r6"].ok and abs(by_id["r6"].value - 0.5) < 1e-9


def test_solve_block_matrix_destructuring() -> None:
    """Matrix-destructured solve blocks `matrix([[u1], [u2]]) := Find(u, v)` bind outputs."""
    ws = _eval_ws(
        [
            Region(
                id="s1",
                kind="solve",
                solve_mode="find",
                solve_func_name="matrix",
                solve_func_params=["[[u1]", "[u2]]"],
                guesses={"u": "1", "v": "1"},
                constraints=["u + v = 10", "u - v = 2"],
                targets=["u", "v"],
            ),
            Region(id="r1", kind="math", expression="u1"),
            Region(id="r2", kind="math", expression="u2"),
            Region(id="r3", kind="math", expression="u1 + u2"),
        ]
    )
    by_id = {r.id: r.result for r in ws.regions}
    assert by_id["s1"] is not None and by_id["s1"].ok
    assert by_id["r1"] is not None and by_id["r1"].ok and abs(by_id["r1"].value - 6.0) < 1e-6
    assert by_id["r2"] is not None and by_id["r2"].ok and abs(by_id["r2"].value - 4.0) < 1e-6
    assert by_id["r3"] is not None and by_id["r3"].ok and abs(by_id["r3"].value - 10.0) < 1e-6


def test_symbolic_user_fn_solve_coeffs_and_assume_realrange() -> None:
    """Symbolic `solve`, `coeffs`, and `assume RealRange` inline user functions safely."""
    ws = _eval_ws(
        [
            Region(id="f1", kind="math", expression="f(t) := 8 + 10 * t - 4.9 * t**2"),
            Region(id="r1", kind="math", operator="symbolic", expression="tp := f(t) -> solve, t, assume, t > 0"),
            Region(id="r2", kind="math", operator="symbolic", expression="tr := f(t) -> solve, t, assume, t == RealRange(2.5, 3)"),
            Region(id="r3", kind="math", operator="symbolic", expression="C := f(t) -> coeffs"),
            Region(id="r4", kind="math", expression="roots_c := polyroots(C)"),
            Region(id="r5", kind="math", expression="f(tr)"),
            Region(id="g1", kind="math", expression="h(d) := 0.02 + 0.006 * ln(1 + d / 0.006) - d"),
            Region(id="r6", kind="math", operator="symbolic", expression="dr := h(d) -> solve, d, assume, d == RealRange(0.02, 0.05)"),
        ]
    )
    by_id = {r.id: r.result for r in ws.regions}
    expected_root = (10.0 + (100.0 + 4.0 * 4.9 * 8.0) ** 0.5) / 9.8
    assert by_id["r1"] is not None and by_id["r1"].ok and abs(by_id["r1"].value - expected_root) < 1e-6
    assert by_id["r2"] is not None and by_id["r2"].ok and abs(by_id["r2"].value - expected_root) < 1e-6
    assert by_id["r3"] is not None and by_id["r3"].ok
    assert np.allclose(np.asarray(by_id["r3"].value, dtype=float).ravel(), [8.0, 10.0, -4.9], atol=1e-6)
    assert by_id["r4"] is not None and by_id["r4"].ok
    roots = sorted(np.asarray(by_id["r4"].value, dtype=float).ravel().tolist())
    assert abs(roots[1] - expected_root) < 1e-4
    assert by_id["r5"] is not None and by_id["r5"].ok and abs(by_id["r5"].value) < 1e-6
    assert by_id["r6"] is not None and by_id["r6"].ok and 0.02 <= by_id["r6"].value <= 0.05


def test_symbolic_unit_names_min_sec_do_not_collide() -> None:
    """Symbols named `min` / `sec` in symbolic expressions never collide with SymPy functions."""
    ws = _eval_ws(
        [
            Region(id="r1", kind="math", operator="symbolic", expression="x := 60 * min / sec -> simplify"),
        ]
    )
    r1 = ws.regions[0].result
    assert r1 is not None and r1.ok
    assert "min" in str(r1.display_value) and "sec" in str(r1.display_value)

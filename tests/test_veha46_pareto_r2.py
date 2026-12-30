"""Unit tests for Milestone 46 Pareto Round 2 fixes:
- Lazy (short-circuit) `if_cond(cond, a, b)` preventing ZeroDivisionError in untaken branch (Lagrange/sinc)
- 2-arg regression `stderr(vx, vy)` alongside 1-arg `stderr(v)`
- Complex-safe `norm`/`norm1`/`norm2`/`norme`/`normi`/`cond*`/`rank` and `min`/`max`
- Mathcad numeric `1`/`0` output for boolean comparison expressions
"""

from __future__ import annotations

import math

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_lazy_if_cond_short_circuits_division_by_zero_in_lagrange_and_sinc() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="x := [0, 1, 2]"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="define", expression="y := [1, 3, 7]"),
            Region(
                id="r3",
                kind="math",
                page=1,
                x=20,
                y=45,
                operator="define",
                expression="Ln(t) := summation(y[k] * mproduct(if_cond(k == j, 1, (t - x[j]) / (x[k] - x[j])), j, 0, 2), k, 0, 2)",
            ),
            Region(id="r4", kind="math", page=1, x=20, y=60, operator="eval", expression="Ln(1.5)"),
            Region(id="r5", kind="math", page=1, x=20, y=75, operator="eval", expression="if_cond(0 == 0, 1, sin(0) / 0)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    # Quadratic through (0,1), (1,3), (2,7) is t^2 + t + 1; at t=1.5 -> 2.25 + 1.5 + 1 = 4.75
    assert ev.regions[3].result is not None and ev.regions[3].result.ok
    assert math.isclose(float(ev.regions[3].result.value), 4.75, rel_tol=1e-9)
    assert ev.regions[4].result is not None and ev.regions[4].result.ok
    assert math.isclose(float(ev.regions[4].result.value), 1.0, rel_tol=1e-9)


def test_stderr_two_arg_linear_regression_and_one_arg_mean() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="vx := [1, 2, 3, 4, 5]"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="define", expression="vy := [2.1, 3.9, 6.2, 7.8, 10.1]"),
            Region(id="r3", kind="math", page=1, x=20, y=45, operator="eval", expression="stderr(vx, vy)"),
            Region(id="r4", kind="math", page=1, x=20, y=60, operator="eval", expression="stderr(vx)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    se2 = ev.regions[2].result
    se1 = ev.regions[3].result
    assert se2 is not None and se2.ok
    # Exact OLS for vx=[1..5], vy=[2.1, 3.9, 6.2, 7.8, 10.1]: b=1.99, a=0.05 -> sqrt(SSE/3) = 0.188856206
    assert math.isclose(float(se2.value), 0.188856206, rel_tol=1e-4)
    assert se1 is not None and se1.ok
    assert math.isclose(float(se1.value), math.sqrt(2.5 / 5.0), rel_tol=1e-6)


def test_complex_safe_norms_cond_rank_and_min_max() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="T := matrix([[3 + 4j], [0]])"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="eval", expression="norm(T)"),
            Region(id="r3", kind="math", page=1, x=20, y=45, operator="eval", expression="min(4.5 + 0j, 2.0 + 0j)"),
            Region(id="r4", kind="math", page=1, x=20, y=60, operator="eval", expression="max(4.5 + 0j, 2.0 + 0j)"),
            Region(id="r5", kind="math", page=1, x=20, y=75, operator="eval", expression="rank(matrix([[1, 1j], [0, 2]]))"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert math.isclose(float(ev.regions[1].result.value), 5.0, rel_tol=1e-9)
    assert math.isclose(float(ev.regions[2].result.value), 2.0, rel_tol=1e-9)
    assert math.isclose(float(ev.regions[3].result.value), 4.5, rel_tol=1e-9)
    assert int(ev.regions[4].result.value) == 2


def test_boolean_comparisons_work_in_arithmetic_and_preserve_bool_display() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="eval", expression="2 < 3 and 3 < 4"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="eval", expression="5 < 2"),
            Region(id="r3", kind="math", page=1, x=20, y=45, operator="eval", expression="(2 < 3) + (3 < 4) + (5 < 2)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.value is True and ev.regions[0].result.display_value == "true"
    assert ev.regions[1].result.value is False and ev.regions[1].result.display_value == "false"
    assert math.isclose(float(ev.regions[2].result.value), 2.0, rel_tol=1e-9)

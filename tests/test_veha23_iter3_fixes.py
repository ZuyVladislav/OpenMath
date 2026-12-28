"""Unit tests for csort column shape, real odd roots, and one-sided boundary diff."""

from __future__ import annotations

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_csort_preserves_column_vector_shape_for_matrow() -> None:
    """Sorting a 1D vector with csort keeps column shape (n, 1) so matrow selects each element."""
    ws = Worksheet(
        title="csort_col",
        regions=[
            Region(id="r1", kind="math", expression="v := eigenvals(matrix([[5, 0], [0, 2]]))"),
            Region(id="r2", kind="math", expression="vs := csort(v, 0)"),
            Region(id="r3", kind="math", expression="w0 := det(sqrt(matrow(vs, 0)))"),
            Region(id="r4", kind="math", expression="w1 := det(sqrt(matrow(vs, 1)))"),
        ],
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r3"] is not None and by_id["r3"].ok and abs(by_id["r3"].value - np.sqrt(2.0)) < 1e-6
    assert by_id["r4"] is not None and by_id["r4"].ok and abs(by_id["r4"].value - np.sqrt(5.0)) < 1e-6


def test_real_odd_root_convention() -> None:
    """Real negative base raised to 1/3 or 2/3 returns the real root as in Mathcad Prime."""
    ws = Worksheet(
        title="odd_root",
        regions=[
            Region(id="r1", kind="math", expression="a := (-8)**(1 / 3)"),
            Region(id="r2", kind="math", expression="b := (-8)**(2 / 3)"),
            Region(id="r3", kind="math", expression="c := (-27 * m**3)**(1 / 3)", result_unit="m"),
        ],
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r1"] is not None and by_id["r1"].ok and abs(by_id["r1"].value - (-2.0)) < 1e-9
    assert by_id["r2"] is not None and by_id["r2"].ok and abs(by_id["r2"].value - 4.0) < 1e-9
    assert by_id["r3"] is not None and by_id["r3"].ok and abs(by_id["r3"].value - (-3.0)) < 1e-9


def test_integrate_with_boundary_diff_sqrt() -> None:
    """Integrating an arc-length expression involving diff(sqrt(-t), t) stays real near t = 0."""
    ws = Worksheet(
        title="boundary_diff",
        regions=[
            Region(id="f1", kind="math", expression="y(t) := -sqrt(-t)"),
            Region(id="f2", kind="math", expression="ds(t) := sqrt(1 + (diff(y(t), t, t, 1))**2)"),
            Region(id="r1", kind="math", expression="L := integrate(ds(t), t, -1, 0)"),
        ],
    )
    res = evaluate_worksheet(ws)
    r1 = res.regions[-1].result
    assert r1 is not None and r1.ok
    # Analytical arc length of y = -sqrt(-t) on [-1, 0]: ~1.4789
    assert abs(float(r1.value) - 1.47894) < 0.02

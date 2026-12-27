"""Regression tests for milestone 22 BLIND_WEB_179 systemic fixes."""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import _sanitize_var_name
from openmath.models import Region, Worksheet


def test_sanitize_var_name_replaces_legacy_yen_infinity_glyph() -> None:
    assert _sanitize_var_name("norm¥") == "norm_inf"
    assert _sanitize_var_name("a_¥") == "a__inf"


def test_column_vector_plus_1d_array_preserves_column_shape() -> None:
    ws = Worksheet(
        title="ColVec Add",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="T := matrix([[0, 0.5], [0.5, 0]])"),
            Region(id="r2", kind="math", x=10, y=25, expression="t := matrix([[1], [2]])"),
            Region(id="r3", kind="math", x=10, y=40, expression="z := matrix([[0], [0]])"),
            Region(id="r4", kind="math", x=10, y=55, expression="m := mrange(0, 2)"),
            Region(id="r5", kind="math", x=10, y=70, expression="matcol(z, m + 1) := T * matcol(z, m) + t"),
            Region(id="r6", kind="math", x=10, y=85, expression="rows(z)", operator="eval"),
            Region(id="r7", kind="math", x=10, y=100, expression="z[0, 1]", operator="eval"),
            Region(id="r8", kind="math", x=10, y=115, expression="z[1, 1]", operator="eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    by_id = {r.id: r for r in out.regions}
    assert by_id["r5"].result is not None and by_id["r5"].result.ok, by_id["r5"].result
    assert math.isclose(float(by_id["r6"].result.value), 2.0)
    assert math.isclose(float(by_id["r7"].result.value), 1.0)
    assert math.isclose(float(by_id["r8"].result.value), 2.0)


def test_range_indexed_matrix_destructuring_assignment() -> None:
    ws = Worksheet(
        title="Destructure Range",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="i := mrange(0, 2)"),
            Region(id="r2", kind="math", x=10, y=25, expression="X := matrix([[1, 2, 3], [10, 20, 30]])"),
            Region(id="r3", kind="math", x=10, y=40, expression="matrix([[a[i]], [b[i]]]) := matrix([[X[0, i]], [X[1, i]]])"),
            Region(id="r4", kind="math", x=10, y=55, expression="a[2]", operator="eval"),
            Region(id="r5", kind="math", x=10, y=70, expression="b[1]", operator="eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    by_id = {r.id: r for r in out.regions}
    assert by_id["r3"].result is not None and by_id["r3"].result.ok, by_id["r3"].result
    assert math.isclose(float(by_id["r4"].result.value), 3.0)
    assert math.isclose(float(by_id["r5"].result.value), 20.0)


def test_indexed_assignment_clears_range_var_status() -> None:
    ws = Worksheet(
        title="Range To Vector",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="f(u) := u * 2"),
            Region(id="r2", kind="math", x=10, y=25, expression="x := mrange(0, 3)"),
            Region(id="r3", kind="math", x=10, y=40, expression="x[0] := 5"),
            Region(id="r4", kind="math", x=10, y=55, expression="f(2 * x[0])", operator="eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    r4 = out.regions[-1].result
    assert r4 is not None and r4.ok, r4
    assert np.isclose(float(r4.value), 20.0)

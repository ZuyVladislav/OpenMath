"""Unit tests for Milestone 41 Pareto Round 4 fixes:
- Complex phasors with dimensionless angle units: e**(1j * 259 * deg), exp(1j * 30 * deg)
- Complex object-array packing and matrix multiplication without discarding imaginary parts
- 2D matrix subscripting with 1D range vectors: M[idx_vec, col] and M[row, idx_vec]
- Russian amount-of-substance and thermal units: моль, кмоль, ммоль, мкмоль, кал, ккал
"""

from __future__ import annotations

import math

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def _eval_exprs(exprs: list[tuple[str, str]], origin: int = 0) -> dict[str, Region]:
    regions = [
        Region(id=rid, kind="math", expression=expr, operator="eval", x=10, y=20 + idx * 30)
        for idx, (rid, expr) in enumerate(exprs)
    ]
    ws = Worksheet(title="r4_test", regions=regions)
    ws.page_settings.origin = origin
    out = evaluate_worksheet(ws)
    return {r.id: r for r in out.regions}


def test_complex_phasor_with_degree_units():
    res = _eval_exprs([
        ("r1", "E2 := 75 * (e)**(1j * 259 * deg)"),
        ("r2", "abs(E2)"),
        ("r3", "Re(E2)"),
        ("r4", "Im(E2)"),
        ("r5", "Z := exp(1j * 60 * deg)"),
        ("r6", "Re(Z)"),
    ])
    for rid in ("r1", "r2", "r3", "r4", "r5", "r6"):
        assert res[rid].result is not None and res[rid].result.ok, f"{rid} failed: {res[rid].result}"
    assert math.isclose(float(res["r2"].result.value), 75.0, rel_tol=1e-6)
    assert math.isclose(float(res["r3"].result.value), 75.0 * math.cos(math.radians(259.0)), rel_tol=1e-5)
    assert math.isclose(float(res["r4"].result.value), 75.0 * math.sin(math.radians(259.0)), rel_tol=1e-5)
    assert math.isclose(float(res["r6"].result.value), 0.5, rel_tol=1e-6)


def test_complex_matrix_multiplication_preserves_imaginary():
    res = _eval_exprs([
        ("r1", "A := matrix([[1 + 2i, 0], [0, 3 - 4i]])"),
        ("r2", "v := matrix([[1], [1i]])"),
        ("r3", "w := A * v"),
        ("r4", "Im(w[0, 0])"),
        ("r5", "Re(w[1, 0])"),
        ("r6", "Im(w[1, 0])"),
    ])
    for rid in ("r1", "r2", "r3", "r4", "r5", "r6"):
        assert res[rid].result is not None and res[rid].result.ok, f"{rid} failed: {res[rid].result}"
    # (1+2i)*1 = 1+2i -> Im = 2; (3-4i)*i = 4+3i -> Re = 4, Im = 3
    assert math.isclose(float(res["r4"].result.value), 2.0, rel_tol=1e-6)
    assert math.isclose(float(res["r5"].result.value), 4.0, rel_tol=1e-6)
    assert math.isclose(float(res["r6"].result.value), 3.0, rel_tol=1e-6)


def test_2d_matrix_subscript_with_range_vector():
    res = _eval_exprs([
        ("r1", "M := matrix([[10, 20, 30], [40, 50, 60], [70, 80, 90]])"),
        ("r2", "k := mrange(0, 2)"),
        ("r3", "c := M[k, 1]"),
        ("r4", "mean(c)"),
        ("r5", "rw := M[2, k]"),
        ("r6", "mean(rw)"),
    ])
    for rid in ("r1", "r2", "r3", "r4", "r5", "r6"):
        assert res[rid].result is not None and res[rid].result.ok, f"{rid} failed: {res[rid].result}"
    assert math.isclose(float(res["r4"].result.value), 50.0, rel_tol=1e-6)
    assert math.isclose(float(res["r6"].result.value), 80.0, rel_tol=1e-6)


def test_russian_mole_and_calorie_units():
    res = _eval_exprs([
        ("r1", "M_air := 28.97 * (г / моль)"),
        ("r2", "Q_th := 10 * ккал"),
    ])
    assert res["r1"].result is not None and res["r1"].result.ok, res["r1"].result
    assert res["r2"].result is not None and res["r2"].result.ok, res["r2"].result

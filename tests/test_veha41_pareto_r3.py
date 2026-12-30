"""Unit tests for Milestone 41 Pareto Round 3 fixes:
- complex-safe log/ln/hyperbolic/inverse trig functions
- binary arithmetic zero-imaginary snapping (without breaking cmath unary functions)
- rows(scalar) == 0 / cols(scalar) == 0 Mathcad convention
- variadic mean/stdev/Stdev with scalars, arrays, Quantities, and complex numbers
- parenthesized symbolic expressions `(expr -> )`
- bounded 1D Minimize(f, x0, a, b) / Maximize(f, x0, a, b)
- vectorized 1D range assignment with outer summation()
- Mathcad program scalar local default initialization to 0 (no NoneType + int)
"""

from __future__ import annotations

import math
import time

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def _eval_exprs(exprs: list[tuple[str, str]], origin: int = 0) -> dict[str, Region]:
    regions = [
        Region(id=rid, kind="math", expression=expr, operator="eval", x=10, y=20 + idx * 30)
        for idx, (rid, expr) in enumerate(exprs)
    ]
    ws = Worksheet(title="r3_test", regions=regions)
    ws.page_settings.origin = origin
    out = evaluate_worksheet(ws)
    return {r.id: r for r in out.regions}


def test_complex_safe_log_ln_and_hyperbolic():
    res = _eval_exprs([
        ("r1", "log(-10)"),
        ("r2", "log(1 + 2i)"),
        ("r3", "ln(3 + 4i)"),
        ("r4", "asinh(1 + 2i)"),
        ("r5", "acosh(0.5)"),
        ("r6", "atanh(2)"),
        ("r7", "csch(1 + 1i)"),
    ])
    for rid in ("r1", "r2", "r3", "r4", "r5", "r6", "r7"):
        assert res[rid].result is not None and res[rid].result.ok, f"{rid} failed: {res[rid].result}"
    assert isinstance(res["r1"].result.value, dict)
    assert math.isclose(res["r1"].result.value["real"], 1.0, rel_tol=1e-6)
    assert math.isclose(res["r1"].result.value["imag"], math.pi / math.log(10.0), rel_tol=1e-6)
    assert math.isclose(res["r5"].result.value["real"], 0.0, abs_tol=1e-9)
    assert math.isclose(res["r5"].result.value["imag"], math.pi / 3.0, rel_tol=1e-6)


def test_zero_imag_snap_in_binary_arithmetic_preserves_unary_complex():
    res = _eval_exprs([
        ("r1", "(3 + 2i) * (3 - 2i)"),
        ("r2", "(1 + 4i) + (2 - 4i)"),
        ("r3", "cos(1i * 0.5)"),
    ])
    assert res["r1"].result.ok and res["r1"].result.value == 13.0
    assert "i" not in str(res["r1"].result.display_value)
    assert res["r2"].result.ok and res["r2"].result.value == 3.0
    # Unary math function with complex argument must remain complex dict
    assert res["r3"].result.ok and isinstance(res["r3"].result.value, dict)


def test_rows_cols_scalar_zero_and_variadic_mean_stdev():
    res = _eval_exprs([
        ("r1", "rows(42)"),
        ("r2", "cols(42)"),
        ("r3", "rows(matrix([[1, 2], [3, 4], [5, 6]]))"),
        ("r4", "cols(matrix([[1, 2], [3, 4], [5, 6]]))"),
        ("r5", "mean(10, 20, 30)"),
        ("r6", "stdev(10, 20, 30)"),
        ("r7", "mean(10 * mm, 20 * mm, 30 * mm)"),
    ])
    assert res["r1"].result.ok and res["r1"].result.value == 0
    assert res["r2"].result.ok and res["r2"].result.value == 0
    assert res["r3"].result.ok and res["r3"].result.value == 3
    assert res["r4"].result.ok and res["r4"].result.value == 2
    assert res["r5"].result.ok and math.isclose(float(res["r5"].result.value), 20.0, rel_tol=1e-9)
    assert res["r6"].result.ok and math.isclose(float(res["r6"].result.value), math.sqrt(200.0 / 3.0), rel_tol=1e-6)
    assert res["r7"].result.ok and math.isclose(float(res["r7"].result.value), 20.0, rel_tol=1e-6)


def test_parenthesized_empty_symbolic_eval_and_bounded_opt():
    ws = Worksheet(
        title="r3_sym_opt",
        regions=[
            Region(id=rid, kind="math", expression=expr, operator="eval", x=10, y=20 + idx * 30)
            for idx, (rid, expr) in enumerate([
                ("r1", "LSB := (((5) / ((2)**(12))) -> )"),
                ("r2", "LSB"),
                ("r3", "f(x) := x * sin(x)"),
                ("r4", "x := 4"),
                ("r5", "Minimize(f, x, 0, 10)"),
                ("r6", "x2 := 2"),
                ("r7", "Maximize(f, x2, 0, 10)"),
            ])
        ],
    )
    ws.page_settings.precision = 8
    out = evaluate_worksheet(ws)
    res = {r.id: r for r in out.regions}
    assert res["r1"].result.ok
    assert res["r2"].result.ok and math.isclose(float(res["r2"].result.value), 5.0 / 4096.0, rel_tol=1e-6)
    # Mathcad keeps extra trailing arguments unchanged in the output vector
    assert res["r5"].result.ok and isinstance(res["r5"].result.value, list)
    assert math.isclose(float(res["r5"].result.value[0]), 4.9131804, rel_tol=1e-4)
    assert res["r5"].result.value[1:] == [0.0, 10.0]
    assert res["r7"].result.ok and isinstance(res["r7"].result.value, list)
    assert math.isclose(float(res["r7"].result.value[0]), 2.0287578, rel_tol=1e-4)
    assert res["r7"].result.value[1:] == [0.0, 10.0]


def test_vectorized_1d_range_summation_fast_path():
    t0 = time.monotonic()
    res = _eval_exprs([
        ("r1", "A := matrix([[1], [0.5], [0.25], [0.1]])"),
        ("r2", "F := matrix([[100], [200], [300], [400]])"),
        ("r3", "T := 44100"),
        ("r4", "t := mrange(0, 10000)"),
        ("r5", "s[t] := summation(A[i] * cos(2 * pi * F[i] * t / T), i, 0, length(A) - 1)"),
        ("r6", "s[0]"),
        ("r7", "s[100]"),
    ])
    dt = time.monotonic() - t0
    assert dt < 2.0, f"Vectorized range summation was too slow: {dt:.2f}s"
    assert res["r5"].result.ok
    assert res["r6"].result.ok and math.isclose(float(res["r6"].result.value), 1.85, rel_tol=1e-9)
    expected_100 = sum(
        a * math.cos(2 * math.pi * f * 100 / 44100.0)
        for a, f in [(1.0, 100.0), (0.5, 200.0), (0.25, 300.0), (0.1, 400.0)]
    )
    assert res["r7"].result.ok and math.isclose(float(res["r7"].result.value), expected_100, rel_tol=1e-6)


def test_program_local_counter_defaults_to_zero():
    ws = Worksheet(
        title="prog_zero_init",
        regions=[
            Region(
                id="p1",
                kind="program",
                program_lang="mathcad",
                program_target="imatch(vin, val)",
                program_code=(
                    "vout[1] ← NaN\n"
                    "for i in mrange(1, rows(vin))\n"
                    "    if vin[i] == val\n"
                    "        count ← count + 1\n"
                    "        vout[count] ← i\n"
                    "vout"
                ),
                x=10,
                y=20,
            ),
            Region(
                id="r2",
                kind="math",
                expression="imatch(matrix([[40], [2], [30], [4], [30]]), 30)",
                operator="eval",
                x=10,
                y=120,
            ),
        ],
    )
    ws.page_settings.origin = 1
    out = evaluate_worksheet(ws)
    r2 = out.regions[1]
    assert r2.result is not None and r2.result.ok, f"imatch failed: {r2.result}"
    assert r2.result.value == [3.0, 5.0]


def test_compiled_range_program_assignment_speed_and_accuracy():
    t0 = time.monotonic()
    ws = Worksheet(
        title="compiled_range_prog",
        regions=[
            Region(id="r1", kind="math", expression="t := mrange(0, 3839)", operator="eval", x=10, y=20),
            Region(
                id="p1",
                kind="program",
                program_lang="mathcad",
                program_target="e[t]",
                program_code="if mod(t, 20) < 5\n    1\nelse\n    0",
                x=10,
                y=60,
            ),
            Region(id="r2", kind="math", expression="mean(e) * length(e)", operator="eval", x=10, y=120),
        ],
    )
    out = evaluate_worksheet(ws)
    dt = time.monotonic() - t0
    assert dt < 1.5, f"Compiled range program was too slow: {dt:.2f}s"
    assert out.regions[2].result is not None and out.regions[2].result.ok
    assert float(out.regions[2].result.value) == 960.0


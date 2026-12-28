"""Unit tests for milestone 24 iteration-2 Pareto fixes."""

from __future__ import annotations

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_sign_and_stderr_builtins() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="sign(-3.5)"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="sign(0)"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="sign(4.2)"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="v := matrix([[2], [4], [4], [4], [5], [5], [7], [9]])"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression="stderr(v)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert float(ev.regions[0].result.value) == -1.0
    assert float(ev.regions[1].result.value) == 0.0
    assert float(ev.regions[2].result.value) == 1.0
    expected_se = float(np.std([2, 4, 4, 4, 5, 5, 7, 9], ddof=1) / np.sqrt(8))
    assert abs(float(ev.regions[4].result.value) - expected_se) < 1e-5


def test_qr_tuple_returns_pivoted_p_q_r() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="M := matrix([[1, 2, 3], [4, 5, 6], [7, 8, 10]])"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="P := QR(M)[0]"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="Q := QR(M)[1]"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="R := QR(M)[2]"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression="norme(M * P - Q * R)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[4].result.ok
    assert float(ev.regions[4].result.value) < 1e-9


def test_symbolic_callable_vectorizes_only_free_params() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="f(x) := x**3"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="fp(x) := diff(f(x), x, x, 1) ->"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="xs := matrix([[1], [2], [3]])"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="ys := fp(xs)"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression="ys[2]"),
            Region(id="r6", kind="math", page=1, x=10, y=110, expression="c(A) := det(λ * identity(2) - matrix([[A[0, 0], A[0, 1]], [A[1, 0], A[1, 1]]])) -> collect, λ -> coeffs, λ"),
            Region(id="r7", kind="math", page=1, x=10, y=130, expression="M := matrix([[1, 2], [3, 4]])"),
            Region(id="r8", kind="math", page=1, x=10, y=150, expression="c2(A) := c(A)[2] ->"),
            Region(id="r9", kind="math", page=1, x=10, y=170, expression="c2(M)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[4].result.ok
    assert abs(float(ev.regions[4].result.value) - 27.0) < 1e-6
    assert ev.regions[8].result.ok
    assert abs(float(ev.regions[8].result.value) - 1.0) < 1e-6


def test_program_cmp_unwraps_1x1_array() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="m := matrix([[1.5]])"),
            Region(
                id="r2",
                kind="program",
                page=1,
                x=10,
                y=30,
                program_lang="mathcad",
                program_target="phi",
                program_code="v ← 1 + m\nif v > 2\n    v ← 2\nelse\n    v\nv",
            ),
            Region(id="r3", kind="math", page=1, x=10, y=60, expression="phi"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    assert ev.regions[2].result.ok
    assert abs(float(ev.regions[2].result.value) - 2.0) < 1e-9


def test_complex_array_zero_imag_cleaned_to_real() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="z := matrix([[3 + 0j], [4 - 0j]])"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="z"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    val = ev.regions[1].result.value
    assert isinstance(val, list)
    assert isinstance(val[0][0], float)
    assert abs(val[0][0] - 3.0) < 1e-9


def test_polyfitc_floor_ceil_and_offset_temp_average() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="vx := matrix([[0], [1], [2], [3]])"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="vy := matrix([[1], [3], [7], [13]])"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="cf := polyfitc(vx, vy, 2)"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="cf[1, 1]"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression="cf[3, 1]"),
            Region(id="r6", kind="math", page=1, x=10, y=110, expression="Floor(3.7) + Ceil(3.2)"),
            Region(id="r7", kind="math", page=1, x=10, y=130, expression='t1 := 100 * __om_unit__("degF")'),
            Region(id="r8", kind="math", page=1, x=10, y=150, expression='t2 := 140 * __om_unit__("degF")'),
            Region(id="r9", kind="math", page=1, x=10, y=170, expression="(t1 + t2) / 2", result_unit="degF"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[3].result.ok and abs(float(ev.regions[3].result.value) - 1.0) < 1e-6
    assert ev.regions[4].result.ok and abs(float(ev.regions[4].result.value) - 1.0) < 1e-6
    assert ev.regions[5].result.ok and abs(float(ev.regions[5].result.value) - 7.0) < 1e-9
    assert ev.regions[8].result.ok and abs(float(ev.regions[8].result.value) - 120.0) < 1e-6

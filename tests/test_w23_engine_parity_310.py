"""Synthetic regression tests for W23 engine parity improvements (MCDX-310 Pack 1)."""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_scalar_2d_and_1d_indexed_assignments_preserve_pint_units_and_float_promotion():
    ws = Worksheet(
        regions=[
            # Scalar 2D element assignments build matrix D with Pint units
            Region(id="r1", kind="math", y=10, expression="D[0, 0] := 2 * mm / kN", operator="define"),
            Region(id="r2", kind="math", y=20, expression="D[0, 1] := 1 * mm / kN", operator="define"),
            Region(id="r3", kind="math", y=30, expression="D[1, 0] := 1 * mm / kN", operator="define"),
            Region(id="r4", kind="math", y=40, expression="D[1, 1] := 3 * mm / kN", operator="define"),
            Region(id="r5", kind="math", y=50, expression="D_tr := D[0, 0] + D[1, 1]", operator="define_eval"),
            # Integer scalar redefined as 1D vector with fractional values must promote to float
            Region(id="r6", kind="math", y=70, expression="a := 100", operator="define"),
            Region(id="r7", kind="math", y=80, expression="a[0] := 0", operator="define"),
            Region(id="r8", kind="math", y=90, expression="a[1] := 1.75", operator="define"),
            Region(id="r9", kind="math", y=100, expression="a_check := a[1]", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r5"].result and by_id["r5"].result.ok
    assert math.isclose(float(by_id["r5"].result.value), 5.0, rel_tol=1e-6)
    assert by_id["r9"].result and by_id["r9"].result.ok
    assert math.isclose(float(by_id["r9"].result.value), 1.75, rel_tol=1e-6)


def test_destructuring_matrix_assignment_and_array_boolop():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="V := matrix([[10], [20], [30]]) * mm", operator="define"),
            Region(id="r2", kind="math", y=30, expression="matrix([[vx], [vy], [vz]]) := V", operator="define"),
            Region(id="r3", kind="math", y=50, expression="s_v := vx + vy + vz", operator="define_eval"),
            Region(id="r4", kind="math", y=70, expression="A1 := matrix([[5]])", operator="define"),
            Region(id="r5", kind="math", y=90, expression="chk := (A1 > 2 and A1 < 10)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r3"].result and by_id["r3"].result.ok
    assert math.isclose(float(by_id["r3"].result.value), 60.0, rel_tol=1e-6)
    assert by_id["r5"].result and by_id["r5"].result.ok
    assert bool(by_id["r5"].result.value) is True


def test_sec_time_unit_and_root_special_form_with_pint():
    ws = Worksheet(
        regions=[
            # `sec` multiplied/divided as time unit, while `sec(0)` remains trigonometric secant
            Region(id="r1", kind="math", y=10, expression="dt := 72 * sec", operator="define_eval"),
            Region(id="r2", kind="math", y=30, expression="v_spd := 144 * m / dt", operator="define_eval"),
            Region(id="r3", kind="math", y=50, expression="sec_0 := sec(0)", operator="define_eval"),
            # Mathcad special form `root(expr, var, a, b)` with bound variable `t` not previously defined
            Region(id="r4", kind="math", y=70, expression="f(x) := x^2 - 9", operator="define"),
            Region(id="r5", kind="math", y=90, expression="r_b := root(f(t), t, 1, 5)", operator="define_eval"),
            # 2-arg `root(expr, var)` using initial guess
            Region(id="r6", kind="math", y=110, expression="z := 2.5", operator="define"),
            Region(id="r7", kind="math", y=130, expression="r_g := root(f(z), z)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert math.isclose(float(by_id["r2"].result.value), 2.0, rel_tol=1e-6)
    assert math.isclose(float(by_id["r3"].result.value), 1.0, rel_tol=1e-6)
    assert math.isclose(float(by_id["r5"].result.value), 3.0, rel_tol=1e-6)
    assert math.isclose(float(by_id["r7"].result.value), 3.0, rel_tol=1e-6)


def test_eigenvals_sorted_descending_and_program_vdot_summation_nested_vectors():
    ws = Worksheet(
        regions=[
            # eigenvals sorted descending by |lambda| to match eigenvecs & Mathcad Prime
            Region(id="r1", kind="math", y=10, expression="M_e := matrix([[1, 0], [0, 5]])", operator="define"),
            Region(id="r2", kind="math", y=30, expression="ev := eigenvals(M_e)", operator="define_eval"),
            Region(id="r3", kind="math", y=50, expression="ev0 := ev[0]", operator="define_eval"),
            # Program using summation(...) with vectorized fast path
            Region(
                id="r4",
                kind="program",
                y=70,
                program_lang="mathcad",
                program_target="sum_sq(N)",
                program_code="A ← mrange(1, N)\ns ← summation(A[j - 1] * A[j - 1], j, 1, N)\ns",
            ),
            Region(id="r5", kind="math", y=90, expression="s_5 := sum_sq(5)", operator="define_eval"),
            # Program using vector dot product + nested Quantity vectors
            Region(
                id="r6",
                kind="program",
                y=110,
                program_lang="mathcad",
                program_target="modal_eta()",
                program_code=(
                    "U ← matrix([[1, 0], [0, 1]])\n"
                    "G ← matrix([[2, 0], [0, 3]]) * kN\n"
                    "E1 ← matrix([[1], [1]])\n"
                    "for i in mrange(0, 1)\n"
                    "    ui ← matcol(U, i)\n"
                    "    eta[i] ← (transpose(ui) * G * E1) / (transpose(ui) * G * ui) * ui\n"
                    "eta"
                ),
            ),
            Region(id="r7", kind="math", y=130, expression="e_res := modal_eta()", operator="define"),
            Region(id="r8", kind="math", y=150, expression="e_sum := (e_res[0])[0] + (e_res[1])[0]", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert math.isclose(float(by_id["r3"].result.value), 5.0, rel_tol=1e-9)
    # 1^2 + 2^2 + 3^2 + 4^2 + 5^2 = 55
    assert math.isclose(float(by_id["r5"].result.value), 55.0, rel_tol=1e-9)
    assert by_id["r8"].result and by_id["r8"].result.ok
    assert math.isclose(float(by_id["r8"].result.value), 1.0, rel_tol=1e-6)

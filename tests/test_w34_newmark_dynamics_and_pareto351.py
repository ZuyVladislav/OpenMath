"""Wave W34 tests: Structural Dynamics (Rayleigh proportional damping, SDOF & MDOF
Newmark-beta time integration) and synthetic regressions for MCDX-351 Pareto Pack 4.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_dynamics_newmark import (
    newmark_beta_mdof,
    newmark_beta_sdof,
    rayleigh_damping,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_rayleigh_damping_exact_modal_ratios() -> None:
    """Verify Rayleigh damping C = alpha*M + beta*K hits target damping ratios zeta1, zeta2."""
    ureg = get_ureg()
    M = np.diag([2.0, 1.0])
    K = np.array([[600.0, -200.0], [-200.0, 200.0]])
    f1, f2 = 2.0, 8.0
    z1, z2 = 0.05, 0.03

    res = rayleigh_damping(M, K, f1 * ureg.Hz, f2 * ureg.Hz, z1, z2)
    assert res["kind"] == "rayleigh_damping_result"
    alpha = res["alpha"]
    beta = res["beta"]
    w1, w2 = 2.0 * math.pi * f1, 2.0 * math.pi * f2
    assert 0.5 * (alpha / w1 + beta * w1) == pytest.approx(z1, rel=1e-9)
    assert 0.5 * (alpha / w2 + beta * w2) == pytest.approx(z2, rel=1e-9)

    C = np.asarray(res["C"], dtype=float)
    assert np.allclose(C, alpha * M + beta * K, atol=1e-12)


def test_newmark_beta_sdof_step_load_daf_2_00_and_damped_decay() -> None:
    """Undamped SDOF under constant step force F0 has exact Dynamic Amplification Factor DAF = 2.00 (< 0.5%)."""
    ureg = get_ureg()
    m = 10.0  # kg
    k = 1000.0  # N/m => omega_n = 10 rad/s, T_n = 2*pi/10 ~ 0.6283 s
    F0 = 100.0  # N => u_static = F0 / k = 0.1 m
    u_static = F0 / k
    dt = 0.002  # s (~ T_n / 314)
    n_steps = 600
    f_step = np.full(n_steps, F0, dtype=float)

    res = newmark_beta_sdof(m * ureg.kg, 0.0, k * ureg("N/m"), f_step * ureg.N, dt * ureg.s)
    assert res["kind"] == "newmark_sdof_result"
    daf = res["u_max"] / u_static
    assert daf == pytest.approx(2.0, rel=0.005)
    # Peak acceleration equals F0/m = 10 m/s^2
    assert res["a_max"] == pytest.approx(F0 / m, rel=0.01)

    # Underdamped case (zeta = 0.05): analytical overshoot = 1 + exp(-pi*zeta / sqrt(1 - zeta^2))
    zeta = 0.05
    c_damp = 2.0 * zeta * math.sqrt(k * m)
    res_d = newmark_beta_sdof(m, c_damp, k, f_step, dt)
    daf_damped_exact = 1.0 + math.exp(-math.pi * zeta / math.sqrt(1.0 - zeta * zeta))
    assert (res_d["u_max"] / u_static) == pytest.approx(daf_damped_exact, rel=0.005)


def test_newmark_beta_mdof_2dof_shear_building_and_worksheet() -> None:
    """2-DOF shear building with Rayleigh damping under impulse / step excitation."""
    M = np.diag([1000.0, 1000.0])
    K = np.array([[4.0e5, -2.0e5], [-2.0e5, 2.0e5]])
    ray = rayleigh_damping(M, K, 1.5, 4.5, 0.05, 0.05)
    C = np.asarray(ray["C"], dtype=float)

    n_steps = 400
    dt = 0.005
    F_mat = np.zeros((n_steps, 2), dtype=float)
    F_mat[:, 1] = 10_000.0  # 10 kN step load at top story

    res = newmark_beta_mdof(M, C, K, F_mat, dt)
    assert res["kind"] == "newmark_mdof_result"
    assert res["n_dof"] == 2
    assert len(res["u_hist"]) == n_steps

    # Static equilibrium displacement u_st = K^-1 * [0, 10000] = [0.05, 0.10] m
    u_st = np.linalg.solve(K, np.array([0.0, 10_000.0]))
    # Top story moves further than lower story and overshoots static deflection
    assert res["u_max_per_dof"][1] > res["u_max_per_dof"][0] > 0.05
    assert res["u_max_per_dof"][1] > u_st[1]
    assert res["u_max"] == pytest.approx(res["u_max_per_dof"][1], rel=1e-12)

    # Worksheet integration check
    ws = Worksheet(
        title="W34 Newmark Dynamics",
        regions=[
            Region(id="r1", kind="math", y=15, expression="M := [[10, 0], [0, 10]]", operator="define"),
            Region(id="r2", kind="math", y=30, expression="K := [[2000, -1000], [-1000, 1000]]", operator="define"),
            Region(id="r3", kind="math", y=45, expression="rd := rayleigh_damping(M, K, 1.0, 3.0, 0.05, 0.05)", operator="define"),
            Region(id="r4", kind="math", y=60, expression="sd := newmark_beta_sdof(10 kg, 0, 1000 N/m, [100, 100, 100, 100, 100], 0.01 s)", operator="define"),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"


def test_pareto_pack4_stack_units_program_shadowing_and_object_array_format() -> None:
    """Synthetic regressions for Pareto Pack 4 engine improvements:
    1) Pint-preserving stack(0, qty_vec) so subsequent unit comparisons succeed.
    2) Local program variable shadowing an outer function (`Si <- Si(U)`).
    3) Program `sqrt` over nested Pint Quantity object arrays.
    4) Nested Pint Quantity object-array conversion in `_format_value` (`result_unit`).
    """
    ws = Worksheet(
        title="Pareto Pack 4 Synthetic Regressions",
        regions=[
            # 1) stack(0, qty_vec) preserves meters
            Region(id="r1", kind="math", y=15, expression="xi := matrix([[4], [8]]) * m", operator="define"),
            Region(id="r2", kind="math", y=30, expression="zi := stack(0, xi)", operator="define_eval", result_unit="m"),
            Region(
                id="r3",
                kind="program",
                y=45,
                program_lang="mathcad",
                program_target="clamp_z(zv)",
                program_code="for i in mrange(0, 2)\n    if zv[i] <= 5 * m\n        out[i] ← 5 * m\n    else\n        out[i] ← zv[i]\nout",
            ),
            Region(id="r4", kind="math", y=65, expression="zc := clamp_z(zi)", operator="define_eval", result_unit="m"),
            # 2) Outer function shadowed by local variable of the same name `Si <- Si(u)`
            Region(id="r5", kind="math", y=80, expression="Si(u) := u * 2", operator="define"),
            Region(
                id="r6",
                kind="program",
                y=95,
                program_lang="mathcad",
                program_target="use_shadow(u)",
                program_code="Si ← Si(u)\nSi + 3",
            ),
            Region(id="r7", kind="math", y=115, expression="sh := use_shadow(5)", operator="define_eval"),
            # 3) Program sqrt on nested Quantity object array + 4) result_unit conversion
            Region(
                id="r8",
                kind="program",
                y=130,
                program_lang="mathcad",
                program_target="q_arr",
                program_code="for i in mrange(0, 1)\n    Q[i] ← matrix([[9, 16]]) * kN * kN\nsqrt(Q)",
            ),
            Region(id="r9", kind="math", y=150, expression="q_n := q_arr", operator="define_eval", result_unit="N"),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    r4 = next(r for r in ev.regions if r.id == "r4")
    assert r4.result.value == pytest.approx([5.0, 5.0, 8.0], rel=1e-4)

    r7 = next(r for r in ev.regions if r.id == "r7")
    assert float(r7.result.value) == pytest.approx(13.0, rel=1e-6)

    r9 = next(r for r in ev.regions if r.id == "r9")
    # sqrt(9 kN^2) = 3 kN = 3000 N, sqrt(16 kN^2) = 4 kN = 4000 N
    assert r9.result.value[0][0][0] == pytest.approx(3000.0, rel=1e-4)
    assert r9.result.value[0][0][1] == pytest.approx(4000.0, rel=1e-4)

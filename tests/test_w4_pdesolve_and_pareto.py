"""Synthetic regression tests for Wave 4: Pdesolve (1D parabolic/hyperbolic PDEs with Pint)
and final Pareto fixes (rkfixed, Heaviside Φ, local functions in Mathcad programs, object arrays).
"""

from __future__ import annotations

import math

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.pdesolve import pdesolve_fn, pdesolve_heat, pdesolve_wave
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_pdesolve_heat_dirichlet_matches_analytical_with_pint_units():
    """u_t = alpha * u_xx on [0, L], u(x,0) = T0 * sin(pi*x/L), u(0,t)=u(L,t)=0.

    Exact solution: u(x, t) = T0 * exp(-alpha * (pi/L)^2 * t) * sin(pi*x/L).
    """
    ureg = get_ureg()
    L = ureg.Quantity(1.0, "m")
    alpha = ureg.Quantity(0.01, "m**2 / s")
    T0 = ureg.Quantity(100.0, "K")
    t_end = ureg.Quantity(10.0, "s")

    u_sol = pdesolve_heat(
        alpha=alpha,
        x_domain=[ureg.Quantity(0.0, "m"), L],
        t_domain=[ureg.Quantity(0.0, "s"), t_end],
        u0=lambda x: T0 * math.sin(math.pi * float((x / L).to("dimensionless").magnitude)),
        bc_left=ureg.Quantity(0.0, "K"),
        bc_right=ureg.Quantity(0.0, "K"),
        nx=51,
        nt=51,
    )

    val = u_sol(ureg.Quantity(500.0, "mm"), ureg.Quantity(5.0, "s"))
    exact = 100.0 * math.exp(-0.01 * (math.pi ** 2) * 5.0) * math.sin(math.pi * 0.5)
    assert math.isclose(float(val.to("K").magnitude), exact, rel_tol=1.5e-2)


def test_pdesolve_heat_insulated_neumann_conserves_total_energy():
    """Insulated rod (Neumann u_x=0 at both ends) relaxes toward the spatial mean temperature."""
    u_sol = pdesolve_fn(
        lambda x, t, u, ux, uxx: 0.05 * uxx,
        x_domain=[0.0, 1.0],
        t_domain=[0.0, 20.0],
        u0=lambda x: 50.0 + 30.0 * math.cos(math.pi * x),
        bc_left=("neumann", 0.0),
        bc_right=("neumann", 0.0),
        nx=41,
        nt=41,
        order=1,
    )
    # At t=20s, cos(pi*x) mode decays by exp(-0.05*pi^2*20) ~ 5e-5 -> uniform 50.0
    for xq in (0.0, 0.25, 0.5, 0.75, 1.0):
        assert math.isclose(float(u_sol(xq, 20.0)), 50.0, rel_tol=2e-2)


def test_pdesolve_wave_hyperbolic_matches_standing_wave_analytical():
    """u_tt = c^2 * u_xx on [0, L], u(x,0)=A*sin(pi*x/L), u_t(x,0)=0, Dirichlet 0 BCs.

    Exact solution: u(x, t) = A * cos(pi*c*t/L) * sin(pi*x/L).
    """
    ureg = get_ureg()
    L = ureg.Quantity(2.0, "m")
    c = ureg.Quantity(1.0, "m / s")
    A = ureg.Quantity(0.1, "m")

    u_sol = pdesolve_wave(
        c=c,
        x_domain=[ureg.Quantity(0.0, "m"), L],
        t_domain=[ureg.Quantity(0.0, "s"), ureg.Quantity(2.0, "s")],
        u0=lambda x: A * math.sin(math.pi * float((x / L).to("dimensionless").magnitude)),
        v0=ureg.Quantity(0.0, "m / s"),
        bc_left=ureg.Quantity(0.0, "m"),
        bc_right=ureg.Quantity(0.0, "m"),
        nx=61,
        nt=81,
    )

    # At t = 1.0 s: cos(pi * 1 * 1 / 2) = 0; at t = 2.0 s: cos(pi) = -1 -> -0.1 m at midpoint x = 1 m
    mid_t2 = u_sol(ureg.Quantity(1.0, "m"), ureg.Quantity(2.0, "s"))
    assert math.isclose(float(mid_t2.to("m").magnitude), -0.1, abs_tol=5e-3)


def test_worksheet_pdesolve_rkfixed_heaviside_and_program_local_fn():
    ws = Worksheet(
        regions=[
            # Pdesolve directly inside worksheet expression
            Region(id="r1", kind="math", y=10, expression="u0(x) := sin(pi * x)", operator="define"),
            Region(id="r2", kind="math", y=20, expression="U := pdesolve_heat(0.02, 1, 2, u0, 0, 0, 31, 31)", operator="define"),
            Region(id="r3", kind="math", y=30, expression="U(0.5, 1.0)", operator="eval"),
            # rkfixed for dy/dt = y, y(0) = 1 -> y(1) = e
            Region(id="r4", kind="math", y=40, expression="dy(t, y) := y", operator="define"),
            Region(id="r5", kind="math", y=50, expression="sol := rkfixed(1, 0, 1, 100, dy)", operator="define"),
            Region(id="r6", kind="math", y=60, expression="sol[100, 1]", operator="eval"),
            # Heaviside step function Φ(x)
            Region(id="r7", kind="math", y=70, expression="Φ(-2) + 5 * Φ(3)", operator="eval"),
            # Local function inside Mathcad program + tonne unit + object array
            Region(
                id="r8",
                kind="program",
                y=80,
                program_lang="mathcad",
                program_target="calc_load",
                program_code="scale(x) ← 2 * x\nfor i in mrange(0, 2)\n    v[i] ← scale(i + 1) * tonne\nreturn v",
            ),
            Region(id="r9", kind="math", y=110, expression="calc_load[2]", operator="eval", result_unit="kg"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    exact_heat = math.exp(-0.02 * (math.pi ** 2) * 1.0)
    assert by_id["r3"].result and by_id["r3"].result.ok
    assert math.isclose(float(by_id["r3"].result.value), exact_heat, rel_tol=2e-2)

    assert by_id["r6"].result and by_id["r6"].result.ok
    assert math.isclose(float(by_id["r6"].result.value), math.e, rel_tol=1e-5)

    assert by_id["r7"].result and by_id["r7"].result.ok
    assert math.isclose(float(by_id["r7"].result.value), 5.0, rel_tol=1e-6)

    # scale(3) * tonne = 6 tonne = 6000 kg
    assert by_id["r9"].result and by_id["r9"].result.ok
    assert math.isclose(float(by_id["r9"].result.value), 6000.0, rel_tol=1e-6)


def test_program_function_local_array_same_name_preserves_pint_units():
    """Program function `M(w)` populating local array `M[i]` with Pint units (including M[0] = 0)."""
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="L := 10 m", operator="define"),
            Region(id="r2", kind="math", y=20, expression="w0 := 2 kN / m", operator="define"),
            Region(
                id="r3",
                kind="program",
                y=30,
                program_lang="mathcad",
                program_target="M(w)",
                program_code="for i in mrange(0, 2)\n    x ← (i / 2) * L\n    M[i] ← 0.5 * w * (x * L - x**2)\nreturn M",
            ),
            Region(id="r4", kind="math", y=60, expression="M(w0)[1]", operator="eval", result_unit="kN * m"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    # At midspan x = L/2 = 5 m: M = w * L^2 / 8 = 2 * 100 / 8 = 25 kN*m
    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 25.0, rel_tol=1e-6)

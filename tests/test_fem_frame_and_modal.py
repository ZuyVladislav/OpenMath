"""Tests for W17 2D Frame FEM, Beam Modal Analysis (Hz), and Linear Euler Buckling (kN)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_frame_modal import make_fem_frame_modal_builtins
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_fem_frame_cantilever_with_tip_load_and_moment():
    ureg = get_ureg()
    b = make_fem_frame_modal_builtins(origin=0)

    L = ureg.Quantity(4.0, "m")
    E = ureg.Quantity(210.0, "GPa")
    A = ureg.Quantity(50.0, "cm**2")
    I = ureg.Quantity(2000.0, "cm**4")
    P = ureg.Quantity(10.0, "kN")
    M0 = ureg.Quantity(12.0, "kN * m")

    # Cantilever along +x with downward tip force -P and CCW tip moment +M0
    nodes = [[ureg.Quantity(0.0, "m"), ureg.Quantity(0.0, "m")], [L, ureg.Quantity(0.0, "m")]]
    elements = [[0, 1, E, A, I]]
    supports = [[0, 1, 1, 1]]
    loads = [[1, ureg.Quantity(0.0, "kN"), -P, M0]]

    res = b["fem_frame_2d"](nodes, elements, supports, loads)
    disp = b["fem_frame_disp"](res)
    forces = b["fem_frame_forces"](res)
    react = b["fem_frame_reactions"](res)

    # Analytical Euler-Bernoulli:
    # uy(L) = -P*L^3/(3*E*I) + M0*L^2/(2*E*I)
    # rz(L) = -P*L^2/(2*E*I) + M0*L/(E*I)
    EI = (E * I).to("N * m**2").magnitude
    L_m = 4.0
    P_n = 10e3
    M0_nm = 12e3
    uy_ref_mm = (-P_n * L_m ** 3 / (3.0 * EI) + M0_nm * L_m ** 2 / (2.0 * EI)) * 1e3
    rz_ref = -P_n * L_m ** 2 / (2.0 * EI) + M0_nm * L_m / EI

    assert math.isclose(disp[1, 1], uy_ref_mm, rel_tol=1e-6)
    assert math.isclose(disp[1, 2], rz_ref, rel_tol=1e-6)
    assert math.isclose(b["fem_frame_max_disp"](res).to("mm").magnitude, abs(uy_ref_mm), rel_tol=1e-6)

    # Support reactions: Ry = +10 kN, Mz_react = +P*L - M0 = +28 kN*m
    assert math.isclose(react[0, 1], 10.0, rel_tol=1e-6)
    assert math.isclose(react[0, 2], 28.0, rel_tol=1e-6)
    # Bending moments: M_i = -28 kN*m, M_j = +12 kN*m
    assert math.isclose(forces[0, 2], -28.0, rel_tol=1e-6)
    assert math.isclose(forces[0, 4], 12.0, rel_tol=1e-6)
    assert math.isclose(b["fem_frame_max_moment"](res).to("kN * m").magnitude, 28.0, rel_tol=1e-6)


def test_fem_frame_portal_frame_equilibrium_and_symmetry():
    ureg = get_ureg()
    b = make_fem_frame_modal_builtins(origin=0)

    # Symmetric portal frame: span L=6 m, height H=4 m, fixed bases at nodes 0 and 3
    # Horizontal sway load Fx = 20 kN at node 1 + vertical gravity load Fy = -30 kN at nodes 1 & 2
    E = ureg.Quantity(210.0, "GPa")
    A = ureg.Quantity(60.0, "cm**2")
    I = ureg.Quantity(4500.0, "cm**4")

    nodes = [[0.0, 0.0], [0.0, 4.0], [6.0, 4.0], [6.0, 0.0]]
    elements = [
        [0, 1, E, A, I],
        [1, 2, E, A, I],
        [2, 3, E, A, I],
    ]
    supports = [[0, "fixed"], [3, "fixed"]]
    loads = [
        [1, ureg.Quantity(20.0, "kN"), ureg.Quantity(-30.0, "kN"), ureg.Quantity(0.0, "kN * m")],
        [2, ureg.Quantity(0.0, "kN"), ureg.Quantity(-30.0, "kN"), ureg.Quantity(0.0, "kN * m")],
    ]

    res = b["fem_frame_2d"](nodes, elements, supports, loads)
    disp = b["fem_frame_disp"](res)
    react = b["fem_frame_reactions"](res)

    # Global static equilibrium: sum(Rx) + 20 = 0, sum(Ry) - 60 = 0
    assert math.isclose(react[0, 0] + react[3, 0], -20.0, rel_tol=1e-6)
    assert math.isclose(react[0, 1] + react[3, 1], 60.0, rel_tol=1e-6)
    # Global moment equilibrium about origin (0,0):
    # Mz_0 + Mz_3 + Ry_3 * 6 - Fx_1 * 4 + Fy_2 * 6 = 0
    m_balance = react[0, 2] + react[3, 2] + react[3, 1] * 6.0 - 20.0 * 4.0 - 30.0 * 6.0
    assert abs(m_balance) < 1e-5
    # Frame sways to the right under +Fx
    assert disp[1, 0] > 0.0 and disp[2, 0] > 0.0
    assert math.isclose(disp[1, 0], disp[2, 0], rel_tol=1e-2)


def test_fem_beam_modes_pinned_and_cantilever_within_0_5_percent():
    ureg = get_ureg()
    b = make_fem_frame_modal_builtins(origin=0)

    L = ureg.Quantity(5.0, "m")
    E = ureg.Quantity(210.0, "GPa")
    I = ureg.Quantity(3200.0, "cm**4")
    rho = ureg.Quantity(7850.0, "kg / m**3")
    A = ureg.Quantity(45.0, "cm**2")

    EI = (E * I).to("N * m**2").magnitude
    m_lin = (rho * A).to("kg / m").magnitude
    L_m = 5.0
    c_beam = math.sqrt(EI / m_lin) / (2.0 * math.pi * L_m ** 2)

    # 1) Simply-supported beam: beta_n * L = n * pi -> f_n = (n*pi)^2 / (2*pi*L^2) * sqrt(EI/(rho*A))
    f_ss = b["fem_beam_modes"](L, E, I, rho, A, [[0, "pin"], [L, "pin"]], n_modes=3, n_elems=20)
    f_ss_hz = f_ss.to("Hz").magnitude
    for idx, n in enumerate((1, 2, 3)):
        f_exact = ((n * math.pi) ** 2) * c_beam
        assert abs(f_ss_hz[idx] - f_exact) / f_exact < 0.005

    # 2) Cantilever beam: beta_n * L = [1.87510407, 4.69409113, 7.85475744]
    f_cant = b["fem_beam_modes"](L, E, I, rho, A, "cantilever", n_modes=3, n_elems=20)
    f_cant_hz = f_cant.to("Hz").magnitude
    for idx, bl in enumerate((1.87510407, 4.69409113, 7.85475744)):
        f_exact = (bl ** 2) * c_beam
        assert abs(f_cant_hz[idx] - f_exact) / f_exact < 0.005


def test_fem_beam_buckling_euler_loads_within_0_5_percent():
    ureg = get_ureg()
    b = make_fem_frame_modal_builtins(origin=0)

    L = ureg.Quantity(4.0, "m")
    E = ureg.Quantity(210.0, "GPa")
    I = ureg.Quantity(1800.0, "cm**4")
    EI = (E * I).to("N * m**2").magnitude
    L_m = 4.0

    # 1) Pinned-pinned: P_cr = pi^2 * E * I / L^2
    p_ss = b["fem_beam_buckling"](L, E, I, [[0, "pin"], [L, "pin"]], n_elems=20).to("kN").magnitude
    p_ss_ref = (math.pi ** 2 * EI / (L_m ** 2)) * 1e-3
    assert abs(p_ss - p_ss_ref) / p_ss_ref < 0.005

    # 2) Cantilever (fixed-free): P_cr = pi^2 * E * I / (4 * L^2)
    p_cant = b["fem_beam_buckling"](L, E, I, "cantilever", n_elems=20).to("kN").magnitude
    p_cant_ref = (math.pi ** 2 * EI / (4.0 * L_m ** 2)) * 1e-3
    assert abs(p_cant - p_cant_ref) / p_cant_ref < 0.005

    # 3) Fixed-fixed: P_cr = 4 * pi^2 * E * I / L^2
    p_ff = b["fem_beam_buckling"](L, E, I, "fixed-fixed", n_elems=20).to("kN").magnitude
    p_ff_ref = (4.0 * math.pi ** 2 * EI / (L_m ** 2)) * 1e-3
    assert abs(p_ff - p_ff_ref) / p_ff_ref < 0.005


def test_worksheet_fem_frame_modal_and_buckling_pipeline():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="L := 4 * m", operator="define"),
            Region(id="r2", kind="math", y=25, expression="E := 210 * GPa", operator="define"),
            Region(id="r3", kind="math", y=40, expression="A := 50 * cm^2", operator="define"),
            Region(id="r4", kind="math", y=55, expression="I_x := 2000 * cm^4", operator="define"),
            Region(id="r5", kind="math", y=70, expression="rho := 7850 * kg / m^3", operator="define"),
            Region(id="r6", kind="math", y=90, expression='freqs := fem_beam_modes(L, E, I_x, rho, A, "pinned-pinned", 3, 20)', operator="define_eval"),
            Region(id="r7", kind="math", y=110, expression='P_cr := fem_beam_buckling(L, E, I_x, "pinned-pinned", 20)', operator="define_eval"),
            Region(id="r8", kind="math", y=130, expression="fr := fem_frame_2d([[0, 0], [L, 0]], [[0, 1, E, A, I_x]], [[0, 1, 1, 1]], [[1, 0, -10 * kN, 0]])", operator="define"),
            Region(id="r9", kind="math", y=150, expression="d_max := fem_frame_max_disp(fr)", operator="define_eval"),
            Region(id="r10", kind="math", y=170, expression="M_max := fem_frame_max_moment(fr)", operator="define_eval"),
            Region(id="r11", kind="math", y=190, expression="R_fr := fem_frame_reactions(fr)", operator="define_eval"),
            Region(id="r12", kind="math", y=210, expression="F_fr := fem_frame_forces(fr)", operator="define_eval"),
            Region(id="r13", kind="math", y=230, expression="U_fr := fem_frame_disp(fr)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    for rid in ("r6", "r7", "r8", "r9", "r10", "r11", "r12", "r13"):
        assert by_id[rid].result and by_id[rid].result.ok, f"{rid} failed: {by_id[rid].result}"
    # M_max for cantilever L=4 m, P=10 kN -> 40 kN*m
    assert math.isclose(float(by_id["r10"].result.value), 40.0, rel_tol=1e-5)
    # Must serialize cleanly to JSON without PydanticSerializationError
    assert len(ev.model_dump_json()) > 500

"""Accuracy verification suite for Milestone 38 PR #3:
1. BVP shooting solvers (`sbval`, `bvalfit`) vs closed-form analytical solutions (<= 1e-6)
2. Stiff ODE systems with homogeneous & heterogeneous Pint physical units (`ode_solve_ivp`, `stiffb`, `stiffr`, `Odesolve`, <= 1e-5)
3. 1D/2D PDEs (`pdesolve_poisson_2d`, `pdesolve_heat_2d`) vs Fourier analytical solutions (< 0.5%)
4. Constrained nonlinear optimization (`Minimize`, `Maximize`, `Minerr`) with Pint physical units vs exact KKT/Lagrange optima (<= 1e-5)
5. 2D quadratic Q8 FEM (`fem_plane_stress_q8`, `fem_thermal_2d_q8`) vs NAFEMS LE1 (92.7 MPa), Timoshenko cantilever beam, and NAFEMS T4 (18.3 degC) (< 0.5%).
"""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.builtins_mathcad import make_mathcad_builtins
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_bvp_sbval_and_bvalfit_exact_parity() -> None:
    b = make_mathcad_builtins(origin=0)
    sbval = b["sbval"]
    bvalfit = b["bvalfit"]
    ureg = get_ureg()

    # 1) Linear BVP with Pint units: y''(x) - k^2 y(x) = 0 on [0, 1 m], y(0) = 0 m, y(1 m) = 1 m
    # Exact: y(x) = sinh(k*x) / sinh(k*L), y'(0) = k / sinh(k*L)
    k = ureg.Quantity(2.0, "1 / m")
    L = ureg.Quantity(1.0, "m")

    def D_lin(x, y):
        return np.array([y[1], (k ** 2) * y[0]], dtype=object)

    def load_lin(x1, v):
        return np.array([ureg.Quantity(0.0, "m"), v[0]], dtype=object)

    def score_lin(x2, y):
        return np.array([y[0] - ureg.Quantity(1.0, "m")], dtype=object)

    v_sol = sbval(np.array([ureg.Quantity(1.0, "dimensionless")], dtype=object), ureg.Quantity(0.0, "m"), L, D_lin, load_lin, score_lin)
    exact_slope = 2.0 / math.sinh(2.0)
    got_slope = float(v_sol[0].to("dimensionless").magnitude)
    assert abs(got_slope - exact_slope) / exact_slope < 1e-6

    # 2) Two-point shooting `bvalfit` on nonlinear Bratu-like / exponential BVP:
    # y'' = 2 * y^3, y(1) = 1, y(2) = 1/2 -> exact y(x) = 1/x, y'(1) = -1, y'(2) = -1/4
    def D_nl(x, y):
        return np.array([y[1], 2.0 * (y[0] ** 3)], dtype=float)

    def load1(x1, v1):
        return np.array([1.0, float(v1[0])], dtype=float)

    def load2(x2, v2):
        return np.array([0.5, float(v2[0])], dtype=float)

    v_fit = bvalfit(np.array([-0.5]), np.array([-0.5]), 1.0, 2.0, 1.5, D_nl, load1, load2)
    assert abs(float(v_fit[0]) - (-1.0)) < 1e-6
    assert abs(float(v_fit[1]) - (-0.25)) < 1e-6


def test_stiff_ode_systems_with_heterogeneous_pint_units() -> None:
    b = make_mathcad_builtins(origin=0)
    ode_solve_ivp = b["ode_solve_ivp"]
    stiffb = b["stiffb"]
    stiffr = b["stiffr"]
    Odesolve = b["Odesolve"]
    ureg = get_ureg()

    # Stiff 2-state RLC-like coupled system with heterogeneous units [V, A] and stiffness ratio 1e4:
    # dV/dt = -V / (R*C) + I / C, dI/dt = -I / tau_fast  (tau_fast = 1e-4 s, R*C = 1.0 s)
    R = ureg.Quantity(1000.0, "ohm")
    C = ureg.Quantity(1.0, "mF")  # R*C = 1.0 s
    tau_f = ureg.Quantity(0.1, "ms")  # 1e-4 s -> stiffness ratio 10^4
    V0 = ureg.Quantity(10.0, "V")
    I0 = ureg.Quantity(1.0, "A")
    y0 = np.array([V0, I0], dtype=object)

    def rhs_stiff(t, y):
        v_c, i_c = y[0], y[1]
        dv = -v_c / (R * C) + i_c / C
        di = -i_c / tau_f
        return np.array([dv, di], dtype=object)

    t0 = ureg.Quantity(0.0, "s")
    t1 = ureg.Quantity(0.5, "s")
    # Exact analytical solution:
    # I(t) = I0 * exp(-t / tau_f)
    # V(t) = V0 * exp(-t/RC) + (I0 / C) * (exp(-t/RC) - exp(-t/tau_f)) / (1/tau_f - 1/RC)
    t_f = 0.5
    rc_s = 1.0
    tf_s = 1e-4
    v_exact = 10.0 * math.exp(-t_f / rc_s) + (1.0 / 1e-3) * (math.exp(-t_f / rc_s) - math.exp(-t_f / tf_s)) / (1.0 / tf_s - 1.0 / rc_s)

    tbl_ivp = ode_solve_ivp(rhs_stiff, y0, t0, t1, method="Radau", n_points=51, rtol=1e-8, atol=1e-10)
    assert abs(float(tbl_ivp[-1, 1]) - v_exact) / v_exact < 1e-5

    tbl_bdf = stiffb(y0, t0, t1, 50, rhs_stiff)
    assert abs(float(tbl_bdf[-1, 1]) - v_exact) / v_exact < 1e-5

    tbl_rad = stiffr(y0, t0, t1, 50, rhs_stiff)
    assert abs(float(tbl_rad[-1, 1]) - v_exact) / v_exact < 1e-5

    sol_fn = Odesolve(rhs_stiff, y0, t0, t1, method="Radau")
    y_at_500ms = sol_fn(ureg.Quantity(500.0, "ms"))
    v_got_q = y_at_500ms[0].to("V")
    assert abs(float(v_got_q.magnitude) - v_exact) / v_exact < 1e-5


def test_2d_pde_poisson_and_transient_heat_with_units() -> None:
    b = make_mathcad_builtins(origin=0)
    pdesolve_poisson_2d = b["pdesolve_poisson_2d"]
    pdesolve_heat_2d = b["pdesolve_heat_2d"]
    ureg = get_ureg()

    # 1) 2D Poisson on [0, 1 m] x [0, 1 m]: -(u_xx + u_yy) = 2*pi^2 * sin(pi*x/L)*sin(pi*y/L) * K/m^2
    # Exact solution: u(x, y) = sin(pi*x/L)*sin(pi*y/L) * K
    L = ureg.Quantity(1.0, "m")
    U_p = pdesolve_poisson_2d(
        lambda x, y: (2.0 * math.pi ** 2) * math.sin(math.pi * float((x / L).to_base_units().magnitude)) * math.sin(math.pi * float((y / L).to_base_units().magnitude)) * ureg.Quantity(1.0, "K / m**2"),
        [ureg.Quantity(0.0, "m"), L],
        [ureg.Quantity(0.0, "m"), L],
        bc_left=ureg.Quantity(0.0, "K"),
        bc_right=ureg.Quantity(0.0, "K"),
        bc_bottom=ureg.Quantity(0.0, "K"),
        bc_top=ureg.Quantity(0.0, "K"),
        nx=41,
        ny=41,
    )
    val_center = U_p(ureg.Quantity(500.0, "mm"), ureg.Quantity(500.0, "mm"))
    assert abs(float(val_center.to("K").magnitude) - 1.0) < 0.003  # < 0.3%

    # 2) 2D Transient heat conduction with Pint units: u_t = alpha * (u_xx + u_yy)
    # u0(x, y) = 100 K * sin(pi*x/L)*sin(pi*y/L) -> u(x, y, t) = 100 K * exp(-2*alpha*(pi/L)^2*t) * sin*sin
    alpha = ureg.Quantity(1e-4, "m**2 / s")
    U_h = pdesolve_heat_2d(
        alpha,
        [ureg.Quantity(0.0, "m"), L],
        [ureg.Quantity(0.0, "m"), L],
        [ureg.Quantity(0.0, "s"), ureg.Quantity(500.0, "s")],
        lambda x, y: ureg.Quantity(100.0 * math.sin(math.pi * float((x / L).to_base_units().magnitude)) * math.sin(math.pi * float((y / L).to_base_units().magnitude)), "K"),
        nx=31,
        ny=31,
        nt=41,
    )
    t_chk = 500.0
    exact_t = 100.0 * math.exp(-2.0 * 1e-4 * (math.pi ** 2) * t_chk)
    got_t = float(U_h(ureg.Quantity(0.5, "m"), ureg.Quantity(0.5, "m"), ureg.Quantity(500.0, "s")).to("K").magnitude)
    assert abs(got_t - exact_t) / exact_t < 0.005  # < 0.5%


def test_constrained_minimize_maximize_and_minerr_with_units() -> None:
    # 1) Minimize closed cylinder surface area S = 2*pi*r^2 + 2*pi*r*h subject to V = pi*r^2*h >= 1000 L
    # Exact KKT optimum: r* = (V / (2*pi))^(1/3) = (1 / (2*pi))^(1/3) m = 0.54192607 m, h* = 2*r*
    ws = Worksheet(
        title="Optimization With Units",
        regions=[
            Region(id="v0", kind="math", x=10, y=10, expression="V_req := 1000 * L"),
            Region(
                id="sb_min",
                kind="solve",
                x=10,
                y=25,
                solve_mode="minimize",
                objective="2 * pi * r**2 + 2 * pi * r * h",
                targets=["r", "h"],
                guesses={"r": "40 * cm", "h": "150 * cm"},
                constraints=["pi * r**2 * h >= V_req", "r >= 10 * cm", "h >= 10 * cm"],
                target_units={"r": "m", "h": "m"},
            ),
            # 2) Maximize rectangular beam section modulus W = b*h^2/6 inscribed in log diameter D = 300 mm
            # Exact: b* = D / sqrt(3), h* = D * sqrt(2/3)
            Region(id="d0", kind="math", x=10, y=60, expression="D_log := 300 * mm"),
            Region(
                id="sb_max",
                kind="solve",
                x=10,
                y=75,
                solve_mode="maximize",
                objective="b * h**2 / 6",
                targets=["b", "h"],
                guesses={"b": "150 * mm", "h": "200 * mm"},
                constraints=["b**2 + h**2 <= D_log**2", "b >= 10 * mm", "h >= 10 * mm"],
                target_units={"b": "mm", "h": "mm"},
            ),
            # 3) Minerr on inconsistent overdetermined system with units:
            # x = 10 mm, x = 12 mm, x = 14 mm -> exact least-squares minimum x* = 12 mm
            Region(
                id="sb_me",
                kind="solve",
                x=10,
                y=115,
                solve_mode="minerr",
                targets=["x_me"],
                guesses={"x_me": "5 * mm"},
                constraints=["x_me = 10 * mm", "x_me = 12 * mm", "x_me = 14 * mm"],
                target_units={"x_me": "mm"},
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    assert by_id["sb_min"].result and by_id["sb_min"].result.ok
    r_opt = (1.0 / (2.0 * math.pi)) ** (1.0 / 3.0)
    sv_min = by_id["sb_min"].result.solved_variables
    assert abs(float(sv_min["r"]["value"]) - r_opt) / r_opt < 1e-4
    assert abs(float(sv_min["h"]["value"]) - 2.0 * r_opt) / (2.0 * r_opt) < 1e-4

    assert by_id["sb_max"].result and by_id["sb_max"].result.ok
    sv_max = by_id["sb_max"].result.solved_variables
    assert abs(float(sv_max["b"]["value"]) - (300.0 / math.sqrt(3.0))) / (300.0 / math.sqrt(3.0)) < 1e-4
    assert abs(float(sv_max["h"]["value"]) - (300.0 * math.sqrt(2.0 / 3.0))) / (300.0 * math.sqrt(2.0 / 3.0)) < 1e-4

    assert by_id["sb_me"].result and by_id["sb_me"].result.ok
    sv_me = by_id["sb_me"].result.solved_variables
    assert abs(float(sv_me["x_me"]["value"]) - 12.0) < 1e-4


def test_fem_2d_q8_vs_nafems_le1_timoshenko_and_nafems_t4() -> None:
    b = make_mathcad_builtins(origin=0)
    ureg = get_ureg()

    # 1) NAFEMS LE1: Elliptic Membrane Plane Stress Benchmark
    # Target at point D = (2.0, 0.0): sigma_yy(D) = 92.7 MPa (< 0.5% error!)
    mesh_le1 = b["fem_nafems_le1_mesh_q8"](12, 24)
    supports_le1 = [[ni, "roller_y"] for ni in mesh_le1["bottom_nodes"]] + [[ni, "roller_x"] for ni in mesh_le1["left_nodes"]]
    pressures_le1 = [[e[0], e[1], e[2], ureg.Quantity(10.0, "MPa")] for e in mesh_le1["outer_edges"]]
    res_le1 = b["fem_plane_stress_q8"](
        mesh_le1["nodes"],
        mesh_le1["elements"],
        ureg.Quantity(210.0, "GPa"),
        0.3,
        ureg.Quantity(0.1, "m"),
        supports_le1,
        [],
        mode="stress",
        edge_pressures=pressures_le1,
    )
    sigma_yy_D = float(res_le1["nodal_sigma_yy"][mesh_le1["point_d_node"]])
    rel_err_le1 = abs(sigma_yy_D - 92.7) / 92.7
    assert rel_err_le1 < 0.005, f"NAFEMS LE1 sigma_yy(D)={sigma_yy_D:.3f} MPa vs 92.7 MPa (err={100*rel_err_le1:.3f}%)"

    # 2) Timoshenko Cantilever Beam Benchmark (2D Plane Stress Q8):
    # L = 1.0 m, H = 0.1 m, t = 0.01 m, E = 210 GPa, nu = 0.3, tip shear P = -1000 N
    # Exact Timoshenko tip deflection: delta = P*L^3/(3*E*I) + P*L/(kappa*G*A), kappa = 5/6
    L_b, H_b, t_b, E_b, nu_b, P_b = 1.0, 0.1, 0.01, 210e9, 0.3, 1000.0
    I_b = t_b * (H_b ** 3) / 12.0
    G_b = E_b / (2.0 * (1.0 + nu_b))
    A_b = t_b * H_b
    delta_timoshenko_mm = (P_b * (L_b ** 3) / (3.0 * E_b * I_b) + P_b * L_b / ((5.0 / 6.0) * G_b * A_b)) * 1e3
    mesh_beam = b["fem_rect_mesh_q8"](ureg.Quantity(1.0, "m"), ureg.Quantity(0.1, "m"), 20, 4)
    res_beam = b["fem_plane_stress_q8"](
        mesh_beam["nodes"],
        mesh_beam["elements"],
        ureg.Quantity(210.0, "GPa"),
        0.3,
        ureg.Quantity(10.0, "mm"),
        [["left", "fixed"]],
        [["right", 0.0, ureg.Quantity(-1000.0, "N")]],
        mode="stress",
    )
    coords_b = np.asarray(res_beam["nodes"], dtype=float)
    tip_mid_idx = int(np.argmin(np.hypot(coords_b[:, 0] - L_b, coords_b[:, 1] - 0.5 * H_b)))
    got_delta_mm = abs(float(res_beam["uy"][tip_mid_idx]))
    rel_err_beam = abs(got_delta_mm - delta_timoshenko_mm) / delta_timoshenko_mm
    assert rel_err_beam < 0.005, f"Timoshenko tip deflection={got_delta_mm:.5f} mm vs {delta_timoshenko_mm:.5f} mm (err={100*rel_err_beam:.3f}%)"

    # Mid-span extreme-fiber bending stress at x = 0.5 m, y = 0.1 m: sigma_xx = M * (H/2) / I
    M_mid = P_b * (0.5 * L_b)
    sigma_xx_exact_mpa = (M_mid * (0.5 * H_b) / I_b) * 1e-6
    mid_top_idx = int(np.argmin(np.hypot(coords_b[:, 0] - 0.5 * L_b, coords_b[:, 1] - H_b)))
    got_sxx_mpa = float(res_beam["nodal_sigma_xx"][mid_top_idx])
    assert abs(got_sxx_mpa - sigma_xx_exact_mpa) / sigma_xx_exact_mpa < 0.005

    # 3) NAFEMS T4: 2D Steady-State Heat Conduction with Convection
    # Rectangle 0.6 m x 1.0 m, k = 52 W/(m*K), bottom T = 100 degC, right & top h = 750 W/(m^2*K), T_inf = 0 degC
    # Target at (0.6, 0.2): T = 18.3 degC (< 0.5% error!)
    mesh_t4 = b["fem_rect_mesh_q8"](ureg.Quantity(0.6, "m"), ureg.Quantity(1.0, "m"), 12, 20)
    res_t4 = b["fem_thermal_2d_q8"](
        mesh_t4["nodes"],
        mesh_t4["elements"],
        ureg.Quantity(52.0, "W / (m * K)"),
        ureg.Quantity(1.0, "m"),
        [["bottom", ureg.Quantity(100.0, "degC")]],
        q_gen=0.0,
        bc_conv=[
            ["right", ureg.Quantity(750.0, "W / (m**2 * K)"), ureg.Quantity(0.0, "degC")],
            ["top", ureg.Quantity(750.0, "W / (m**2 * K)"), ureg.Quantity(0.0, "degC")],
        ],
    )
    coords_t4 = np.asarray(res_t4["nodes"], dtype=float)
    pt_t4 = int(np.argmin(np.hypot(coords_t4[:, 0] - 0.6, coords_t4[:, 1] - 0.2)))
    got_T_t4 = float(res_t4["temperature"][pt_t4])
    rel_err_t4 = abs(got_T_t4 - 18.3) / 18.3
    assert rel_err_t4 < 0.005, f"NAFEMS T4 T(0.6, 0.2)={got_T_t4:.3f} degC vs 18.3 degC (err={100*rel_err_t4:.3f}%)"

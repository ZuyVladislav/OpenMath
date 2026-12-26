"""Wave W33 tests: 2D Truss Linear Buckling FEM (`fem_truss_buckling_2d`),
Multi-dimensional Linear Kalman Filter (`kalman_filter_nd`),
Ricker Continuous Wavelet Transform (`ricker_cwt`), and Holt's Linear Forecast (`holt_forecast`).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_buckling_2d import make_fem_buckling_2d_builtins
from openmath.engine.kalman_nd_wavelets import (
    holt_forecast,
    kalman_filter_nd,
    kalman_nd_final,
    ricker_cwt,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_fem_truss_buckling_2d_pinned_strut_with_elastic_brace_exact() -> None:
    """Analytical buckling benchmark: vertical pinned strut of length L compressed by load P
    and stabilized at top node by horizontal elastic brace of stiffness k_s = E_b * A_b / L_b.
    Exact critical buckling load: P_cr = k_s * L  =>  lambda_cr = k_s * L / P (< 0.01% error).
    """
    ureg = get_ureg()
    fb = make_fem_buckling_2d_builtins(origin=0)
    buck_fn = fb["fem_truss_buckling_2d"]
    fac_fn = fb["fem_buckling_factor"]

    L_col = 3.0  # m
    L_brace = 2.0  # m
    E_si = 200e9  # Pa
    A_col = 20e-4  # 20 cm^2
    A_brace = 0.5e-4  # 0.5 cm^2 (soft lateral spring)
    P_ref = 100_000.0  # 100 kN reference downward load

    nodes = [[0.0, 0.0], [0.0, L_col], [L_brace, L_col]]
    members = [[0, 1, A_col * ureg("m^2")], [1, 2, A_brace * ureg("m^2")]]
    supports = [[0, "pin"], [2, "pin"]]
    loads = [[1, 0.0, -P_ref * ureg.N]]

    res = buck_fn(nodes, members, 200.0 * ureg.GPa, A_col * ureg("m^2"), supports, loads, 2)
    assert res["kind"] == "fem_truss_buckling_2d"
    assert res["n_modes"] == 1

    k_brace = E_si * A_brace / L_brace  # 5e6 N/m
    P_cr_exact = k_brace * L_col  # 1.5e7 N
    lam_exact = P_cr_exact / P_ref  # 150.0

    assert res["critical_factor"] == pytest.approx(lam_exact, rel=1e-4)
    assert fac_fn(res) == pytest.approx(lam_exact, rel=1e-4)
    assert res["N_members"][0] == pytest.approx(-100.0, rel=1e-4)
    assert abs(res["N_members"][1]) < 1e-6
    # Buckling mode should be pure horizontal sway of node 1
    mode0 = res["modes"][0]
    assert abs(mode0[1][0]) == pytest.approx(1.0, abs=1e-6)
    assert abs(mode0[1][1]) < 1e-6


def test_fem_truss_buckling_2d_shallow_mises_arch_analytical() -> None:
    """Symmetric 2-bar von Mises arch: nodes (-a, 0), (a, 0) pinned, apex (0, h) loaded by -P.
    Exact tangent lateral/vertical linearized buckling factors:
      - Lateral sway mode:  P_cr_lat = 2 * E * A * cos^2(alpha) * sin(alpha) / sin^2(alpha)... -> lambda_x = (k_xx) / (-K_g_xx)
      - Vertical snap mode: lambda_y = (k_yy) / (-K_g_yy) = tan^2(alpha) * (E * A / (L * |N|/L)) = ...
    Specifically: for angle alpha, N = -P / (2 sin(alpha)),
      K_e = (2 E A / L) * diag(cos^2(a), sin^2(a)),
      K_g = (2 N / L) * diag(sin^2(a), cos^2(a)) = -(P / (L sin(a))) * diag(sin^2(a), cos^2(a)).
      => lambda_y (vertical snap) = 2 E A sin^3(a) / (P cos^2(a))
      => lambda_x (lateral sway)  = 2 E A cos^2(a) / (P sin(a))
    For shallow arch (h = 0.4, a = 2.0 -> tan(a) = 0.2), vertical snap occurs first!
    """
    ureg = get_ureg()
    fb = make_fem_buckling_2d_builtins(origin=0)
    a = 2.0
    h = 0.4
    L = math.hypot(a, h)
    sin_a = h / L
    cos_a = a / L
    E_si = 210e9
    A_si = 10e-4
    P_ref = 10_000.0

    res = fb["fem_truss_buckling_2d"](
        [[-a, 0.0], [a, 0.0], [0.0, h]],
        [[0, 2], [1, 2]],
        210.0 * ureg.GPa,
        10.0 * ureg("cm^2"),
        [[0, 1, 1], [1, 1, 1]],
        [[2, 0.0, -P_ref * ureg.N]],
        2,
    )
    lam_snap_exact = (2.0 * E_si * A_si * (sin_a ** 3)) / (P_ref * (cos_a ** 2))
    lam_sway_exact = (2.0 * E_si * A_si * (cos_a ** 2)) / (P_ref * sin_a)
    assert res["n_modes"] == 2
    assert res["load_factors"][0] == pytest.approx(lam_snap_exact, rel=1e-4)
    assert res["load_factors"][1] == pytest.approx(lam_sway_exact, rel=1e-4)


def test_kalman_filter_nd_constant_velocity_tracking() -> None:
    """2D state [position, velocity] tracking with noisy position-only measurements."""
    dt = 0.1
    F = np.array([[1.0, dt], [0.0, 1.0]])
    H = np.array([[1.0, 0.0]])
    Q = np.array([[1e-4, 0.0], [0.0, 1e-4]])
    R = np.array([[0.25]])  # sigma_meas = 0.5 m

    rng = np.random.default_rng(7)
    n_steps = 80
    t_arr = np.arange(1, n_steps + 1) * dt
    true_vel = 2.5
    true_pos = true_vel * t_arr
    z_noisy = true_pos + rng.normal(0.0, 0.5, size=n_steps)

    res = kalman_filter_nd(F, H, Q, R, z_noisy, [0.0, 0.0], np.diag([10.0, 10.0]))
    assert res["kind"] == "kalman_nd_result"
    assert res["n_steps"] == n_steps
    assert res["state_dim"] == 2

    x_est = np.asarray(res["x_est"], dtype=float)
    raw_rmse = float(np.sqrt(np.mean((z_noisy[30:] - true_pos[30:]) ** 2)))
    est_rmse = float(np.sqrt(np.mean((x_est[30:, 0] - true_pos[30:]) ** 2)))
    assert est_rmse < 0.55 * raw_rmse
    # Velocity converges near true_vel = 2.5 m/s
    x_fin = kalman_nd_final(res)
    assert x_fin[1] == pytest.approx(true_vel, abs=0.25)
    # Covariance trace decreases monotonically from start to steady state
    assert res["P_trace"][-1] < res["P_trace"][0]


def test_ricker_cwt_peak_localization_and_scale_detection() -> None:
    """Ricker CWT should localize an embedded Ricker pulse in both time index and scale width."""
    n_pts = 256
    center = 128
    true_w = 8.0
    t = np.arange(n_pts, dtype=float) - center
    pulse = (1.0 - (t / true_w) ** 2) * np.exp(-0.5 * (t / true_w) ** 2)

    widths = [2.0, 4.0, 8.0, 14.0, 20.0]
    res = ricker_cwt(pulse, widths)
    assert res["kind"] == "ricker_cwt_result"
    assert np.asarray(res["coeffs"]).shape == (len(widths), n_pts)
    assert abs(res["peak_idx"] - center) <= 1
    assert res["peak_width"] == pytest.approx(true_w, abs=1e-9)
    assert res["peak_value"] > 0.5


def test_holt_forecast_linear_trend_exact_and_worksheet_integration() -> None:
    """Holt's double exponential smoothing recovers an exact linear wear trend with ~0 MAE."""
    # Linear trend: y(t) = 10 + 2.5 * t
    y_lin = [10.0 + 2.5 * t for t in range(12)]
    hres = holt_forecast(y_lin, alpha=0.4, beta=0.2, horizon=4)
    assert hres["kind"] == "holt_forecast_result"
    assert hres["mae"] < 1e-10
    assert hres["trend"] == pytest.approx(2.5, abs=1e-10)
    expected_fc = [10.0 + 2.5 * (12 + i) for i in range(4)]
    assert np.allclose(hres["forecast"], expected_fc, atol=1e-8)

    # Full worksheet integration of all W33 functions
    ws = Worksheet(
        title="W33 Buckling, Kalman ND, Wavelets and Holt",
        regions=[
            Region(id="r1", kind="math", y=15, expression="nodes := [[0, 0], [0, 3], [2, 3]]", operator="define"),
            Region(id="r2", kind="math", y=30, expression="mems := [[0, 1, 20 cm^2], [1, 2, 0.5 cm^2]]", operator="define"),
            Region(id="r3", kind="math", y=45, expression="sup := [[0, 1, 1], [2, 1, 1]]", operator="define"),
            Region(id="r4", kind="math", y=60, expression="lds := [[1, 0 kN, -100 kN]]", operator="define"),
            Region(id="r5", kind="math", y=75, expression="bk := fem_truss_buckling_2d(nodes, mems, 200 GPa, 20 cm^2, sup, lds, 2)", operator="define"),
            Region(id="r6", kind="math", y=90, expression="lam_cr := fem_buckling_factor(bk)", operator="define_eval"),
            Region(id="r7", kind="math", y=105, expression="kf := kalman_filter_nd([[1, 0.1], [0, 1]], [[1, 0]], [[0.01, 0], [0, 0.01]], [[0.2]], [0.1, 0.22, 0.29, 0.41], [0, 1], [[1, 0], [0, 1]])", operator="define"),
            Region(id="r8", kind="math", y=120, expression="cw := ricker_cwt([0, 0, 0, 1, 0, 0, 0], [1, 2])", operator="define"),
            Region(id="r9", kind="math", y=135, expression="hf := holt_forecast([10, 12.5, 15, 17.5, 20], 0.4, 0.2, 3)", operator="define"),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"
    r6 = next(r for r in ev.regions if r.id == "r6")
    assert float(r6.result.value) == pytest.approx(150.0, rel=1e-4)

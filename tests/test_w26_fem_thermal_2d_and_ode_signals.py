"""Wave W26 tests: 2D steady-state thermal FEM (`fem_thermal_2d`, Dirichlet/Robin/q_gen,
mesh2d temperature field SVG) and stiff/non-stiff ODE integrator + transient step metrics
+ Hilbert envelope + cross-correlation lag (`ode_signals_pro`).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_plate_2d import fem_mesh_elements, fem_mesh_nodes, fem_rect_mesh
from openmath.engine.fem_thermal_2d import make_fem_thermal_2d_builtins
from openmath.engine.ode_signals_pro import hilbert_envelope, ode_solve_ivp, step_metrics, xcorr_lag
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_fem_thermal_2d_1d_wall_conduction_exact_within_0_01_pct() -> None:
    """1D steady conduction across a plane wall: T(x) = T1 + (T2 - T1)*x/L, q = k*(T1 - T2)/L."""
    ureg = get_ureg()
    th = make_fem_thermal_2d_builtins(origin=0)
    L = 0.25  # m
    H = 0.10  # m
    k = 50.0  # W/(m*K)
    T1, T2 = 120.0, 20.0  # degC

    mesh = fem_rect_mesh(L * ureg.m, H * ureg.m, 10, 4)
    nodes = fem_mesh_nodes(mesh)
    elems = fem_mesh_elements(mesh)

    res = th["fem_thermal_2d"](
        nodes,
        elems,
        k * ureg("W / (m * K)"),
        10.0 * ureg.mm,
        [["left", T1], ["right", T2]],
    )
    assert res["kind"] == "fem_thermal_2d"
    # Analytical temperature at every node
    for (xv, _yv), tv in zip(res["nodes"], res["temperature"]):
        t_exact = T1 + (T2 - T1) * (xv / L)
        assert tv == pytest.approx(t_exact, rel=1e-4, abs=1e-6)

    q_exact = k * (T1 - T2) / L  # 20000 W/m^2
    assert res["flux_max"] == pytest.approx(q_exact, rel=1e-4)
    for qx, qy in zip(res["flux_x"], res["flux_y"]):
        assert qx == pytest.approx(q_exact, rel=1e-4)
        assert abs(qy) < 1e-4

    assert th["fem_thermal_t_max"](res).to("degC").magnitude == pytest.approx(T1, rel=1e-4)
    assert th["fem_thermal_t_min"](res).to("degC").magnitude == pytest.approx(T2, rel=1e-4)
    assert th["fem_thermal_flux_max"](res).to("W / m**2").magnitude == pytest.approx(q_exact, rel=1e-4)


def test_fem_thermal_2d_internal_heat_generation_and_robin_convection() -> None:
    """Verify (1) slab with uniform volumetric heat generation (< 0.5% error)
    and (2) 1D wall with Robin convective boundary condition on right edge (< 0.1% error).
    """
    ureg = get_ureg()
    th = make_fem_thermal_2d_builtins(origin=0)

    # Case A: Symmetric plate with q_gen, T(0) = T(L) = 25 degC -> T_max = T0 + q_gen * L^2 / (8*k)
    L = 0.20  # m
    H = 0.04  # m
    k = 40.0  # W/(m*K)
    q_gen = 500_000.0  # W/m^3
    T0 = 25.0
    mesh = fem_rect_mesh(L, H, 20, 4)
    res_q = th["fem_thermal_2d"](
        fem_mesh_nodes(mesh),
        fem_mesh_elements(mesh),
        k,
        0.01,
        [["left", T0], ["right", T0]],
        q_gen=q_gen * ureg("W / m**3"),
    )
    t_max_exact = T0 + q_gen * (L ** 2) / (8.0 * k)  # 25 + 62.5 = 87.5 degC
    rel_err = abs(res_q["t_max"] - t_max_exact) / t_max_exact
    assert rel_err < 0.005, f"Expected < 0.5% error, got {rel_err * 100:.4f}%"

    # Case B: Left Dirichlet T1 = 100 degC, right Robin convection (h = 100 W/(m^2*K), T_inf = 20 degC)
    # Analytical: T(L) = ((k/L)*T1 + h*T_inf) / (k/L + h)
    h_conv = 100.0
    T_inf = 20.0
    T1 = 100.0
    res_c = th["fem_thermal_2d"](
        fem_mesh_nodes(mesh),
        fem_mesh_elements(mesh),
        k,
        0.01,
        [["left", T1]],
        q_gen=0.0,
        bc_conv=[["right", h_conv * ureg("W / (m**2 * K)"), T_inf]],
    )
    t_right_exact = ((k / L) * T1 + h_conv * T_inf) / ((k / L) + h_conv)  # (200*100 + 100*20)/300 = 73.3333 degC
    assert res_c["t_min"] == pytest.approx(t_right_exact, rel=1e-3)
    assert res_c["t_max"] == pytest.approx(T1, rel=1e-4)


def test_fem_thermal_2d_worksheet_and_mesh2d_temperature_svg() -> None:
    """Verify end-to-end worksheet evaluation + plot_type='mesh2d' rendering of thermal field."""
    ws = Worksheet(
        title="2D Thermal FEM SVG test",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="mesh := fem_rect_mesh(200 mm, 60 mm, 8, 4)", operator="define"),
            Region(id="r2", kind="math", x=10, y=25, expression="nodes := fem_mesh_nodes(mesh)", operator="define"),
            Region(id="r3", kind="math", x=10, y=40, expression="elems := fem_mesh_elements(mesh)", operator="define"),
            Region(
                id="r4",
                kind="math",
                x=10,
                y=55,
                expression='tres := fem_thermal_2d(nodes, elems, 45 W / (m * K), 10 mm, [["left", 150]], 0, [["right", 80 W / (m^2 * K), 20]])',
                operator="define",
            ),
            Region(id="r5", kind="math", x=10, y=75, expression="T_max := fem_thermal_t_max(tres)", operator="define_eval"),
            Region(id="r6", kind="math", x=10, y=95, expression="T_min := fem_thermal_t_min(tres)", operator="define_eval"),
            Region(id="r7", kind="math", x=10, y=115, expression="q_max := fem_thermal_flux_max(tres)", operator="define_eval"),
            Region(
                id="r8",
                kind="plot",
                x=10,
                y=140,
                width=170,
                height=105,
                plot_type="mesh2d",
                plot_title="Распределение температуры T [°C]",
                plot_exprs=["tres"],
            ),
        ],
    )
    out = evaluate_worksheet(ws)
    by_id = {r.id: r for r in out.regions}
    assert by_id["r5"].result is not None and by_id["r5"].result.ok, by_id["r5"].result
    assert by_id["r6"].result is not None and by_id["r6"].result.ok, by_id["r6"].result
    assert by_id["r7"].result is not None and by_id["r7"].result.ok, by_id["r7"].result
    assert float(by_id["r5"].result.value) == pytest.approx(150.0, rel=1e-3)
    assert 100.0 < float(by_id["r6"].result.value) < 130.0

    pr = by_id["r8"].result
    assert pr is not None and pr.ok, pr
    svg = pr.plot_svg or ""
    assert 'data-mesh2d-field="temperature"' in svg
    assert "T [°C]" in svg
    assert "T_max =" in svg and "T_min =" in svg and "q_max =" in svg
    assert svg.count("data-mesh2d-elem=") == 64  # 2 * 8 * 4
    assert pr.plot_grid is not None
    assert pr.plot_grid.get("type") == "mesh2d"
    assert pr.plot_grid.get("field") == "temperature"


def test_ode_solve_ivp_stiff_and_nonstiff_systems() -> None:
    """Verify stiff Radau/BDF and non-stiff RK45 ODE integration."""
    # Stiff 2-state decay: y1' = -1000*y1 + 999*y2, y2' = -y2, y(0) = [2, 1]
    # Exact: y2(t) = exp(-t), y1(t) = exp(-t) + exp(-1000*t)
    def stiff_rhs(_t: float, y: np.ndarray) -> np.ndarray:
        return np.array([-1000.0 * y[0] + 999.0 * y[1], -y[1]], dtype=float)

    for meth in ("Radau", "BDF"):
        sol = ode_solve_ivp(stiff_rhs, [2.0, 1.0], 0.0, 2.0, method=meth, n_points=51)
        assert sol.shape == (51, 3)
        t_end = sol[-1, 0]
        assert t_end == pytest.approx(2.0)
        assert sol[-1, 1] == pytest.approx(math.exp(-2.0), rel=1e-4)
        assert sol[-1, 2] == pytest.approx(math.exp(-2.0), rel=1e-4)

    # Scalar harmonic / exponential via RK45 inside a worksheet
    ws = Worksheet(
        title="ODE IVP worksheet",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="f_ode(t, y) := -0.5 * y", operator="define"),
            Region(id="r2", kind="math", x=10, y=25, expression='sol := ode_solve_ivp(f_ode, 10, 0, 4, "RK45", 41)', operator="define"),
            Region(id="r3", kind="math", x=10, y=45, expression="y_end := sol[40, 1]", operator="define_eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    r3 = next(r for r in out.regions if r.id == "r3")
    assert r3.result is not None and r3.result.ok, r3.result
    assert float(r3.result.value) == pytest.approx(10.0 * math.exp(-2.0), rel=1e-4)


def test_step_metrics_hilbert_envelope_and_xcorr_lag() -> None:
    """Verify analytical 2nd-order step response metrics, AM Hilbert envelope, and cross-correlation lag."""
    ureg = get_ureg()

    # 1. Underdamped 2nd-order system: wn = 5 rad/s, zeta = 0.25
    # Exact overshoot: exp(-pi * zeta / sqrt(1 - zeta^2)) * 100 = 44.434%
    wn = 5.0
    zeta = 0.25
    wd = wn * math.sqrt(1.0 - zeta ** 2)
    t = np.linspace(0.0, 6.0, 1201)
    y = 1.0 - (np.exp(-zeta * wn * t) / math.sqrt(1.0 - zeta ** 2)) * np.sin(wd * t + math.acos(zeta))
    m = step_metrics(t * ureg.s, y)
    ov_exact = math.exp(-math.pi * zeta / math.sqrt(1.0 - zeta ** 2)) * 100.0
    assert m["steady_state"] == pytest.approx(1.0, rel=1e-2)
    assert m["overshoot_pct"] == pytest.approx(ov_exact, rel=1e-2)
    assert 0.15 < m["rise_time"].to("s").magnitude < 0.40
    assert 2.5 < m["settling_time"].to("s").magnitude < 4.0

    # 2. Hilbert envelope of amplitude-modulated bearing vibration signal
    fs = 2000.0
    t_sig = np.arange(0, 1000) / fs
    true_env = 1.0 + 0.5 * np.sin(2.0 * np.pi * 10.0 * t_sig)
    carrier = true_env * np.cos(2.0 * np.pi * 300.0 * t_sig)
    env_q = hilbert_envelope(carrier * ureg("m / s**2"))
    # Compare interior (avoid FFT boundary transients)
    err_env = np.max(np.abs(env_q.magnitude[100:-100] - true_env[100:-100]))
    assert err_env < 0.03
    assert str(env_q.units) == "meter / second ** 2"

    # 3. Cross-correlation lag (exact known delay of 12.5 samples at 1000 Hz = 12.5 ms)
    t_lag = np.arange(0, 400) / 1000.0
    x_s = np.exp(-((t_lag - 0.10) / 0.015) ** 2) * np.cos(2.0 * np.pi * 40.0 * (t_lag - 0.10))
    delay_s = 0.0125  # 12.5 samples
    y_s = np.exp(-((t_lag - 0.10 - delay_s) / 0.015) ** 2) * np.cos(2.0 * np.pi * 40.0 * (t_lag - 0.10 - delay_s))
    xc = xcorr_lag(x_s, y_s, 1000.0 * ureg.Hz)
    assert xc["lag_samples"] == pytest.approx(12.5, abs=0.15)
    assert xc["lag_time"].to("ms").magnitude == pytest.approx(12.5, abs=0.15)
    assert xc["corr_peak"] > 0.99

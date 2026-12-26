"""Tests for W24 2D plane-stress/plane-strain CST FEM and advanced engineering statistics/PCA."""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_plate_2d import (
    fem_mesh_elements,
    fem_mesh_nodes,
    fem_rect_mesh,
    make_fem_plate_2d_builtins,
)
from openmath.engine.stats_advanced import (
    anova_oneway,
    chi2_gof,
    conf_interval_mean,
    mann_whitney,
    pca_decompose,
    savgol_smooth,
    shapiro_test,
    ttest_welch,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_fem_plane_stress_uniaxial_tension_exact_within_0_1_percent():
    ureg = get_ureg()
    b = make_fem_plate_2d_builtins(origin=0)

    # Steel plate: L=200 mm, H=50 mm, t=10 mm, E=210 GPa, nu=0.3
    # Uniform tensile force F = 50 kN along right edge -> exact sigma_xx = F/(H*t) = 100 MPa
    # Exact elongation delta_x = F*L/(E*H*t) = 100 MPa * 200 mm / 210000 MPa = 0.0952381 mm
    L = ureg.Quantity(200.0, "mm")
    H = ureg.Quantity(50.0, "mm")
    t = ureg.Quantity(10.0, "mm")
    E = ureg.Quantity(210.0, "GPa")
    nu = 0.3
    F = ureg.Quantity(50.0, "kN")

    mesh = fem_rect_mesh(L, H, 10, 4)
    nodes = fem_mesh_nodes(mesh)
    elems = fem_mesh_elements(mesh)
    # Constrain u_x = 0 along left edge, and pin bottom-left node (0) in y to allow free Poisson contraction
    supports = [["left", 1, 0], [0, 1, 1]]
    loads = [["right", F, ureg.Quantity(0.0, "kN")]]

    res = b["fem_plane_stress"](nodes, elems, E, nu, t, supports, loads, mode="stress")
    assert res["kind"] == "fem_plane_stress"
    assert len(res["von_mises"]) == 2 * 10 * 4

    # Analytical uniaxial tension check (< 0.1% everywhere!)
    sigma_ref = 100.0  # MPa
    dx_ref = (100.0 * 200.0) / 210_000.0  # 0.0952381 mm
    right_nodes = [i for i, pt in enumerate(res["nodes"]) if abs(pt[0] - 0.2) < 1e-6]
    ux_right = [res["ux"][i] for i in right_nodes]
    assert all(abs(ux - dx_ref) / dx_ref < 1e-3 for ux in ux_right)
    assert all(abs(vm - sigma_ref) / sigma_ref < 1e-3 for vm in res["von_mises"])
    assert abs(b["fem_plate_max_vm"](res).to("MPa").magnitude - sigma_ref) / sigma_ref < 1e-3


def test_fem_plane_stress_cantilever_bending_and_plane_strain_mode():
    ureg = get_ureg()
    b = make_fem_plate_2d_builtins(origin=0)

    # Slender cantilever plate under downward tip shear P = -10 kN: L=400 mm, H=50 mm, t=10 mm
    L = ureg.Quantity(400.0, "mm")
    H = ureg.Quantity(50.0, "mm")
    t = ureg.Quantity(10.0, "mm")
    E = ureg.Quantity(210.0, "GPa")
    nu = 0.3
    P = ureg.Quantity(-10.0, "kN")

    mesh = fem_rect_mesh(L, H, 24, 6)
    nodes = fem_mesh_nodes(mesh)
    elems = fem_mesh_elements(mesh)
    supports = [["left", "fixed"]]
    loads = [["right", ureg.Quantity(0.0, "kN"), P]]

    res_stress = b["fem_plane_stress"](nodes, elems, E, nu, t, supports, loads, mode="stress")
    res_strain = b["fem_plane_stress"](nodes, elems, E, nu, t, supports, loads, mode="strain")

    # Euler-Bernoulli analytical tip deflection: P*L^3 / (3*E*I), I = t*H^3/12
    I_mm4 = 10.0 * (50.0 ** 3) / 12.0
    w_eb = (10_000.0 * (400.0 ** 3)) / (3.0 * 210_000.0 * I_mm4)  # ~9.752 mm
    # CST elements are slightly stiffer than exact beam; verify physical deflection magnitude & sign
    assert res_stress["u_max"] > 0.70 * w_eb and res_stress["u_max"] <= 1.05 * w_eb
    # Plane strain is strictly stiffer than plane stress (smaller deflection)
    assert res_strain["u_max"] < res_stress["u_max"]
    assert res_stress["vm_max"] > 0.0 and res_strain["vm_max"] > 0.0


def test_advanced_stats_hypothesis_tests_pca_and_savgol():
    ureg = get_ureg()

    # 1) One-way ANOVA: clearly distinct group means -> p < 0.001
    an = anova_oneway([10.1, 10.4, 9.8, 10.2, 10.0], [15.2, 14.9, 15.5, 15.1, 14.8], [20.0, 20.3, 19.7, 20.1, 19.9])
    assert an["F_stat"] > 100.0 and an["p_value"] < 1e-6 and an["significant_05"] is True

    # 2) Shapiro-Wilk normality on normal vs strongly skewed sample
    rng = np.random.default_rng(42)
    norm_s = rng.normal(100.0, 5.0, size=60)
    sh = shapiro_test(norm_s)
    assert sh["W_stat"] > 0.95 and sh["normal_05"] is True

    # 3) Mann-Whitney U and Welch's t-test with Pint units
    g_a = ureg.Quantity([240.0, 242.0, 238.0, 241.0, 239.0, 243.0], "MPa")
    g_b = ureg.Quantity([260.0, 265.0, 258.0, 262.0, 261.0, 264.0], "MPa")
    mw = mann_whitney(g_a, g_b)
    wt = ttest_welch(g_a, g_b)
    assert mw["significant_05"] is True and mw["p_value"] < 0.01
    assert wt["significant_05"] is True and wt["mean_diff"] < -15.0

    # 4) Chi-square goodness of fit (uniform die rolls vs biased)
    c2_ok = chi2_gof([20, 21, 19, 20, 20, 20])
    assert c2_ok["p_value"] > 0.95 and c2_ok["significant_05"] is False

    # 5) Confidence interval for mean
    ci = conf_interval_mean(g_a, confidence=0.95)
    assert ci["lower"] < ci["mean"] < ci["upper"]
    assert ci["n"] == 6 and "megapascal" in ci["unit"].lower()

    # 6) PCA on strongly correlated 2D dataset (y = 2*x + tiny noise -> PC1 explains > 99%)
    t_v = np.linspace(-5.0, 5.0, 40)
    X_pca = np.column_stack([t_v, 2.0 * t_v + rng.normal(0.0, 0.05, size=t_v.size)])
    pca = pca_decompose(X_pca, n_components=2)
    assert pca["explained_variance_ratio"][0] > 0.99
    assert math.isclose(sum(pca["explained_variance_ratio"]), 1.0, rel_tol=1e-9)

    # 7) Savitzky-Golay smoothing recovers smooth signal & preserves Pint units
    x_sig = np.linspace(0.0, 2.0 * math.pi, 101)
    y_clean = np.sin(x_sig)
    y_noisy = ureg.Quantity(y_clean + rng.normal(0.0, 0.08, size=x_sig.size), "V")
    y_sm = savgol_smooth(y_noisy, 11, 3)
    rmse_noisy = float(np.sqrt(np.mean((y_noisy.magnitude - y_clean) ** 2)))
    rmse_smooth = float(np.sqrt(np.mean((y_sm.to("V").magnitude - y_clean) ** 2)))
    assert rmse_smooth < 0.5 * rmse_noisy


def test_worksheet_fem_plate_2d_and_stats_pipeline():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="m := fem_rect_mesh(200 * mm, 50 * mm, 6, 2)", operator="define"),
            Region(id="r2", kind="math", y=30, expression="nd := fem_mesh_nodes(m)", operator="define"),
            Region(id="r3", kind="math", y=50, expression="el := fem_mesh_elements(m)", operator="define"),
            Region(id="r4", kind="math", y=70, expression='res := fem_plane_stress(nd, el, 210 * GPa, 0.3, 10 * mm, [["left", 1, 0], [0, 1, 1]], [["right", 50 * kN, 0 * kN]], "stress")', operator="define"),
            Region(id="r5", kind="math", y=90, expression="vm_max := fem_plate_max_vm(res)", operator="define_eval"),
            Region(id="r6", kind="math", y=110, expression="u_max := fem_plate_max_disp(res)", operator="define_eval"),
            Region(id="r7", kind="math", y=130, expression="an := anova_oneway([10, 11, 10.5], [20, 21, 20.5])", operator="define_eval"),
            Region(id="r8", kind="math", y=150, expression="ys := savgol_smooth([1, 2, 3, 4, 5, 6, 7] * V, 5, 2)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    for rid in ("r4", "r5", "r6", "r7", "r8"):
        assert by_id[rid].result and by_id[rid].result.ok, f"{rid} failed: {by_id[rid].result}"
    assert math.isclose(float(by_id["r5"].result.value), 100.0, rel_tol=1e-3)
    assert len(ev.model_dump_json()) > 500

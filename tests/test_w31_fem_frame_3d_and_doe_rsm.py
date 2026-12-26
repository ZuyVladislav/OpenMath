"""Wave W31 tests: 3D Space Frame FEM (6 DOF/node: axial, torsion, bi-axial bending),
Design of Experiments (full factorial & Latin Hypercube), quadratic Response Surface
Methodology (RSM), and Sobol' global sensitivity indices (S1 / ST).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from openmath.engine.doe_rsm import (
    doe_full_factorial,
    doe_latin_hypercube,
    rsm_fit_quadratic,
    rsm_predict,
    sobol_indices,
)
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_frame_3d import make_fem_frame_3d_builtins
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_fem_frame_3d_cantilever_biaxial_bending_and_torsion_exact() -> None:
    """Analytical verification of 3D cantilever under simultaneous axial load,
    bi-axial bending (y and z planes), and St-Venant torsion (< 0.01% error).
    """
    ureg = get_ureg()
    ff3 = make_fem_frame_3d_builtins(origin=0)

    L = 2.0  # m
    E_si = 210e9  # Pa
    G_si = 80e9  # Pa
    A_si = 20e-4  # 20 cm^2 = 2e-3 m^2
    Iy_si = 400e-8  # 400 cm^4 (bending in x-z plane)
    Iz_si = 900e-8  # 900 cm^4 (bending in x-y plane)
    J_si = 650e-8  # 650 cm^4 (torsion about x)

    Fx = 15_000.0  # N
    Fy = 6_000.0  # N
    Fz = -10_000.0  # N
    Tx = 4_000.0  # N*m

    nodes = [[0.0, 0.0, 0.0], [L, 0.0, 0.0]]
    members = [[0, 1]]
    supports = [[0, "fixed"]]
    loads = [[1, Fx * ureg.N, Fy * ureg.N, Fz * ureg.N, Tx * ureg("N*m"), 0.0, 0.0]]

    res = ff3["fem_frame_3d"](
        nodes,
        members,
        210.0 * ureg.GPa,
        80.0 * ureg.GPa,
        20.0 * ureg("cm^2"),
        400.0 * ureg("cm^4"),
        900.0 * ureg("cm^4"),
        650.0 * ureg("cm^4"),
        supports,
        loads,
    )
    assert res["kind"] == "fem_frame_3d"

    # Analytical Euler-Bernoulli + St-Venant exact values
    ux_exact_mm = (Fx * L / (E_si * A_si)) * 1e3
    uy_exact_mm = (Fy * (L ** 3) / (3.0 * E_si * Iz_si)) * 1e3
    uz_exact_mm = (Fz * (L ** 3) / (3.0 * E_si * Iy_si)) * 1e3
    rx_exact = Tx * L / (G_si * J_si)
    ry_exact = -(Fz * (L ** 2) / (2.0 * E_si * Iy_si))
    rz_exact = Fy * (L ** 2) / (2.0 * E_si * Iz_si)
    u_mag_exact_mm = math.sqrt(ux_exact_mm ** 2 + uy_exact_mm ** 2 + uz_exact_mm ** 2)
    M_max_exact_knm = math.hypot(Fy * L, Fz * L) * 1e-3

    assert res["ux"][1] == pytest.approx(ux_exact_mm, rel=1e-4)
    assert res["uy"][1] == pytest.approx(uy_exact_mm, rel=1e-4)
    assert res["uz"][1] == pytest.approx(uz_exact_mm, rel=1e-4)
    assert res["rx"][1] == pytest.approx(rx_exact, rel=1e-4)
    assert res["ry"][1] == pytest.approx(ry_exact, rel=1e-4)
    assert res["rz"][1] == pytest.approx(rz_exact, rel=1e-4)
    assert res["N"][0] == pytest.approx(15.0, rel=1e-4)
    assert res["T_x"][0] == pytest.approx(4.0, rel=1e-4)
    assert res["M_max"] == pytest.approx(M_max_exact_knm, rel=1e-4)
    assert res["T_max"] == pytest.approx(4.0, rel=1e-4)

    assert ff3["fem_frame3d_max_disp"](res).to("mm").magnitude == pytest.approx(u_mag_exact_mm, rel=1e-4)
    assert ff3["fem_frame3d_max_moment"](res).to("kN*m").magnitude == pytest.approx(M_max_exact_knm, rel=1e-4)
    assert ff3["fem_frame3d_max_torque"](res).to("kN*m").magnitude == pytest.approx(4.0, rel=1e-4)


def test_fem_frame_3d_l_shaped_space_frame_bending_torsion_coupling() -> None:
    """3D L-frame: vertical column (0->1 along +Z) + horizontal arm (1->2 along +X)
    loaded laterally along +Y at node 2 induces bending + torsion in the column.
    """
    ureg = get_ureg()
    ff3 = make_fem_frame_3d_builtins(origin=0)

    H = 3.0
    a = 1.5
    F_y = 5_000.0  # N along +Y at free tip (node 2)

    nodes = [[0.0, 0.0, 0.0], [0.0, 0.0, H], [a, 0.0, H]]
    members = [[0, 1], [1, 2]]
    supports = [[0, 1, 1, 1, 1, 1, 1]]
    loads = [[2, 0.0, F_y * ureg.N, 0.0, 0.0, 0.0, 0.0]]

    res = ff3["fem_frame_3d"](
        nodes,
        members,
        210.0 * ureg.GPa,
        80.0 * ureg.GPa,
        25.0 * ureg("cm^2"),
        600.0 * ureg("cm^4"),
        600.0 * ureg("cm^4"),
        900.0 * ureg("cm^4"),
        supports,
        loads,
    )
    # Column experiences torsion equal to F_y * a = 7.5 kN*m and base moment F_y * H = 15.0 kN*m
    assert abs(res["T_x"][0]) == pytest.approx(F_y * a * 1e-3, rel=1e-4)
    assert abs(res["reactions"][0][5]) == pytest.approx(F_y * a * 1e-3, rel=1e-4)
    assert res["M_max"] == pytest.approx(F_y * H * 1e-3, rel=1e-4)
    assert res["uy"][2] > 0.0


def test_doe_full_factorial_and_latin_hypercube_stratification() -> None:
    bounds = [[0.0, 10.0], [-5.0, 5.0], [100.0, 200.0]]

    ff2 = doe_full_factorial(bounds, levels=2)
    assert ff2.shape == (8, 3)
    assert np.all(ff2[:, 0] >= 0.0) and np.all(ff2[:, 0] <= 10.0)
    assert np.all(ff2[:, 1] >= -5.0) and np.all(ff2[:, 1] <= 5.0)

    ff_mix = doe_full_factorial(bounds, levels=[2, 3, 2])
    assert ff_mix.shape == (12, 3)

    n_lhs = 40
    lhs1 = doe_latin_hypercube(bounds, n_lhs, seed=123)
    lhs2 = doe_latin_hypercube(bounds, n_lhs, seed=123)
    assert lhs1.shape == (n_lhs, 3)
    assert np.allclose(lhs1, lhs2)

    # Verify strict 1-sample-per-stratum LHS property on every dimension
    for d, (lo, hi) in enumerate(bounds):
        u_col = (lhs1[:, d] - lo) / (hi - lo)
        bins = np.floor(u_col * n_lhs).astype(int)
        bins = np.clip(bins, 0, n_lhs - 1)
        assert sorted(bins.tolist()) == list(range(n_lhs))


def test_rsm_fit_quadratic_exact_recovery_and_stationary_point() -> None:
    bounds = [[0.0, 6.0], [-4.0, 2.0]]
    X = doe_full_factorial(bounds, levels=3)

    def _true_f(x1: np.ndarray, x2: np.ndarray) -> np.ndarray:
        dx1 = x1 - 3.0
        dx2 = x2 + 1.0
        return 5.0 + 2.0 * (dx1 ** 2) + 4.0 * (dx2 ** 2) + 1.5 * dx1 * dx2

    y = _true_f(X[:, 0], X[:, 1])
    model = rsm_fit_quadratic(X, y)
    assert model["kind"] == "rsm_quadratic_model"
    assert model["R2"] == pytest.approx(1.0, abs=1e-10)
    assert model["rmse"] < 1e-10
    assert model["stationary_type"] == "minimum"
    assert model["stationary_point"][0] == pytest.approx(3.0, abs=1e-8)
    assert model["stationary_point"][1] == pytest.approx(-1.0, abs=1e-8)
    assert model["stationary_value"] == pytest.approx(5.0, abs=1e-8)

    # Single-point and batch predictions
    pt = [1.25, 0.75]
    assert rsm_predict(model, pt) == pytest.approx(float(_true_f(np.array(pt[0]), np.array(pt[1]))), abs=1e-8)
    batch = np.array([[0.5, -2.5], [3.0, -1.0], [5.5, 1.5]])
    preds = rsm_predict(model, batch)
    assert np.allclose(preds, _true_f(batch[:, 0], batch[:, 1]), atol=1e-8)

    # Saddle surface check
    y_saddle = (X[:, 0] - 2.0) ** 2 - (X[:, 1] + 0.5) ** 2
    m_sad = rsm_fit_quadratic(X, y_saddle)
    assert m_sad["stationary_type"] == "saddle"


def test_sobol_indices_ishigami_benchmark() -> None:
    """Ishigami function benchmark: f(x1,x2,x3) = sin(x1) + 7*sin^2(x2) + 0.1*x3^4*sin(x1).
    Exact analytical indices:
      S1 = [0.3139, 0.4424, 0.0000]
      ST = [0.5576, 0.4424, 0.2437]
    """
    def ishigami(x1: float, x2: float, x3: float) -> float:
        return math.sin(x1) + 7.0 * (math.sin(x2) ** 2) + 0.1 * (x3 ** 4) * math.sin(x1)

    pi = math.pi
    res = sobol_indices(ishigami, [[-pi, pi], [-pi, pi], [-pi, pi]], n_samples=1024, seed=42)
    assert res["kind"] == "sobol_indices_result"
    assert res["n_factors"] == 3

    s1_exact = [0.3139, 0.4424, 0.0000]
    st_exact = [0.5576, 0.4424, 0.2437]
    for i in range(3):
        assert res["S1"][i] == pytest.approx(s1_exact[i], abs=0.04)
        assert res["ST"][i] == pytest.approx(st_exact[i], abs=0.04)
    # x3 acts purely through interaction with x1 -> ST[2] >> S1[2]
    assert res["ST"][2] - res["S1"][2] > 0.18


def test_w31_worksheet_integration_and_frame3d_truss3d_plot() -> None:
    """End-to-end OpenMath worksheet evaluation of fem_frame_3d + plot_type='truss3d' + DoE/RSM/Sobol."""
    ws = Worksheet(
        title="W31 Space Frame and DoE/RSM/Sobol",
        regions=[
            Region(id="r1", kind="math", y=15, expression="nodes := [[0, 0, 0], [0, 0, 3], [2, 0, 3]]", operator="define"),
            Region(id="r2", kind="math", y=30, expression="mems := [[0, 1], [1, 2]]", operator="define"),
            Region(id="r3", kind="math", y=45, expression="sup := [[0, 1, 1, 1, 1, 1, 1]]", operator="define"),
            Region(id="r4", kind="math", y=60, expression="lds := [[2, 0 kN, 4 kN, -8 kN, 0 kN*m, 0 kN*m, 0 kN*m]]", operator="define"),
            Region(
                id="r5",
                kind="math",
                y=75,
                expression="fr := fem_frame_3d(nodes, mems, 210 GPa, 80 GPa, 25 cm^2, 600 cm^4, 600 cm^4, 900 cm^4, sup, lds)",
                operator="define",
            ),
            Region(id="r6", kind="math", y=90, expression="u_fr := fem_frame3d_max_disp(fr)", operator="define_eval", result_unit="mm"),
            Region(id="r7", kind="math", y=105, expression="M_fr := fem_frame3d_max_moment(fr)", operator="define_eval", result_unit="kN*m"),
            Region(
                id="r8",
                kind="plot",
                y=125,
                height=100,
                plot_type="truss3d",
                plot_title="3D рама",
                plot_exprs=["fr"],
            ),
            Region(id="r9", kind="math", y=235, expression="X_doe := doe_full_factorial([[0, 2], [0, 2]], 3)", operator="define"),
            Region(id="r10", kind="math", y=250, expression="X_lhs := doe_latin_hypercube([[0, 2], [0, 2]], 12, 7)", operator="define"),
            Region(id="r11", kind="math", y=265, expression="g_sens(a, b) := 3*a + b", operator="define"),
            Region(id="r12", kind="math", y=280, expression="sb := sobol_indices(g_sens, [[0, 1], [0, 1]], 128, 42)", operator="define"),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    plot_r = next(r for r in ev.regions if r.id == "r8")
    assert 'data-truss3d-mem="0"' in (plot_r.result.plot_svg or "")
    assert 'data-truss3d-axes="1"' in (plot_r.result.plot_svg or "")
    assert plot_r.result.plot_grid["type"] == "truss3d"
    assert plot_r.result.plot_grid["n_nodes"] == 3
    assert plot_r.result.plot_grid["n_members"] == 2

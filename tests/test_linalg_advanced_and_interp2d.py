"""Tests for W20 advanced linear algebra decompositions, 2D interpolation, dblquad, and peak detection."""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.linalg_advanced import (
    cholesky,
    cond_num,
    dblquad_num,
    expm_mat,
    find_peaks_sig,
    interp2d_grid,
    interp2d_scattered,
    nullspace,
    pinv,
    rank_mat,
    svd_decomp,
)
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_linalg_cholesky_svd_pinv_nullspace_rank_cond_expm():
    ureg = get_ureg()

    # 1) Cholesky: A = L @ L.T
    A_spd = np.array([[4.0, 2.0, 0.0], [2.0, 5.0, 1.0], [0.0, 1.0, 3.0]])
    L = cholesky(A_spd)
    assert np.allclose(L @ L.T, A_spd, atol=1e-12)
    assert np.allclose(np.triu(L, 1), 0.0)

    # 2) SVD: A = U @ diag(s) @ Vt
    M_rect = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    U, s, Vt = svd_decomp(M_rect)
    assert np.allclose(U @ np.diag(s) @ Vt, M_rect, atol=1e-12)
    assert rank_mat(M_rect) == 2

    # 3) Nullspace: A @ v = 0, orthonormal
    ns = nullspace(M_rect)
    assert ns.shape == (3, 1)
    assert np.allclose(M_rect @ ns, 0.0, atol=1e-12)
    assert math.isclose(float(np.linalg.norm(ns[:, 0])), 1.0, rel_tol=1e-12)

    # 4) Pseudoinverse with Pint units: A_q @ pinv(A_q) = I (dimensionless)
    K_q = ureg.Quantity(np.array([[2.0, 0.0], [0.0, 4.0]]), "N / m")
    K_inv = pinv(K_q)
    assert np.allclose(K_inv.to("m / N").magnitude, [[0.5, 0.0], [0.0, 0.25]], atol=1e-12)

    # 5) Condition number of diag(1, 100) is 100
    assert math.isclose(cond_num(np.diag([1.0, 100.0])), 100.0, rel_tol=1e-12)

    # 6) Matrix exponential for harmonic oscillator dx/dt = [[0, 1], [-1, 0]] x at t = pi/2
    # exp(A * pi/2) = [[0, 1], [-1, 0]]
    A_osc = np.array([[0.0, 1.0], [-1.0, 0.0]]) * (math.pi / 2.0)
    E_osc = expm_mat(A_osc)
    assert np.allclose(E_osc, [[0.0, 1.0], [-1.0, 0.0]], atol=1e-12)


def test_interp2d_grid_and_scattered_with_pint_units():
    ureg = get_ureg()

    # Exact cubic recovery of z(x, y) = x^2 + 2*y^2 + x*y on a 2D Pint grid
    vx = ureg.Quantity(np.linspace(0.0, 4.0, 9), "m")
    vy = ureg.Quantity(np.linspace(0.0, 3.0, 7), "m")
    XX, YY = np.meshgrid(vx.magnitude, vy.magnitude, indexing="ij")
    Z = ureg.Quantity(XX ** 2 + 2.0 * YY ** 2 + XX * YY, "kPa")

    zq = interp2d_grid(vx, vy, Z, ureg.Quantity(150.0, "cm"), ureg.Quantity(200.0, "cm"), method="cubic")
    # x = 1.5 m, y = 2.0 m -> 2.25 + 8.0 + 3.0 = 13.25 kPa
    assert math.isclose(zq.to("kPa").magnitude, 13.25, rel_tol=1e-5)

    # Scattered RBF interpolation of linear + smooth quadratic field z = 2*x + 3*y + 1
    rng = np.random.default_rng(7)
    pts = rng.uniform(0.0, 5.0, size=(35, 2))
    vals = 2.0 * pts[:, 0] + 3.0 * pts[:, 1] + 1.0
    v_q = interp2d_scattered(pts, vals, 2.5, 1.5)
    assert math.isclose(float(v_q), 2.0 * 2.5 + 3.0 * 1.5 + 1.0, abs_tol=1e-5)


def test_dblquad_num_with_pint_units_and_find_peaks_sig():
    ureg = get_ureg()

    # Integrate pressure p(x, y) = 10 kPa * (x/L) over rectangle [0, 2 m] x [0, 3 m]
    # Exact total force = 10 kPa * (1/2 * 2 m) * 3 m = 30 kN (30000 N)
    L_ref = ureg.Quantity(2.0, "m")
    p0 = ureg.Quantity(10.0, "kPa")
    F_tot = dblquad_num(
        lambda x, y: p0 * (x / L_ref),
        ureg.Quantity(0.0, "m"),
        ureg.Quantity(2.0, "m"),
        ureg.Quantity(0.0, "m"),
        ureg.Quantity(3.0, "m"),
    )
    assert math.isclose(F_tot.to("kN").magnitude, 30.0, rel_tol=1e-5)

    # Peak detection on multi-peak synthetic spectrum with Pint units
    sig = ureg.Quantity(np.array([0.1, 0.5, 4.2, 0.8, 0.2, 1.1, 0.3, 6.5, 1.0, 0.2]), "V")
    peaks = find_peaks_sig(sig, min_height=ureg.Quantity(2.0, "V"), min_dist=2)
    assert peaks.shape == (2, 2)
    assert np.allclose(peaks[:, 0], [2.0, 7.0])
    assert np.allclose(peaks[:, 1], [4.2, 6.5])


def test_worksheet_linalg_advanced_interp2d_and_peaks_pipeline():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="A := [[4, 2], [2, 5]]", operator="define"),
            Region(id="r2", kind="math", y=30, expression="L_ch := cholesky(A)", operator="define_eval"),
            Region(id="r3", kind="math", y=50, expression="rk := rank_mat([[1, 2], [2, 4]])", operator="define_eval"),
            Region(id="r4", kind="math", y=70, expression="cn := cond_num([[1, 0], [0, 50]])", operator="define_eval"),
            Region(id="r5", kind="math", y=90, expression="E_m := expm_mat([[0, 0], [0, 0]])", operator="define_eval"),
            Region(id="r6", kind="math", y=110, expression="f_2d(x, y) := x * y", operator="define"),
            Region(id="r7", kind="math", y=130, expression="I_2d := dblquad_num(f_2d, 0, 2, 0, 3)", operator="define_eval"),
            Region(id="r8", kind="math", y=150, expression="pk := find_peaks_sig([0, 3, 0, 7, 0, 1, 0], 2, 1)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    for rid in ("r2", "r3", "r4", "r5", "r7", "r8"):
        assert by_id[rid].result and by_id[rid].result.ok, f"{rid} failed: {by_id[rid].result}"
    assert math.isclose(float(by_id["r3"].result.value), 1.0, abs_tol=1e-9)
    assert math.isclose(float(by_id["r4"].result.value), 50.0, abs_tol=1e-9)
    # integral_{0..2} x dx * integral_{0..3} y dy = 2 * 4.5 = 9
    assert math.isclose(float(by_id["r7"].result.value), 9.0, rel_tol=1e-5)
    assert len(by_id["r8"].result.value) == 2
    assert len(ev.model_dump_json()) > 500

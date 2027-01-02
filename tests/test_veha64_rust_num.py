"""Milestone OM-M64 (OpenMath v0.9.9): Native Rust Numerical Core (`crates/openmath-num`)
1-to-1 verification suite against SciPy/NumPy.

Covers all 7 numerical domains (100+ parametrized assertions):
1. Pure-Rust Linear Algebra (`faer`): solve (real/complex + row-wise Re/Im residual checks),
   det, inv, cholesky, qr, svd, lstsq, eigh, eig, cond, rank, pinv, norm
2. Stiff & Non-Stiff ODE Solvers: RK45, DOP853, Radau IIA, BDF (including stiff Van der Pol
   mu=100/1000 and Robertson kinetics), dense output `t_eval`, and zero-crossing `events`
3. Root-Finding & Optimization: brentq (with flat-underflow rejection), bisect, newton, halley,
   poly_roots, Powell dogleg hybr, Levenberg-Marquardt, Nelder-Mead, L-BFGS-B (with scale-invariant
   unbounded detection), SLSQP (eq/ineq constraints + infeasibility rejection)
4. Adaptive Quadrature (G7K15/G10K21, infinite limits, breakpoints, dblquad, simpson, trapezoid)
5. 1D & 2D Interpolation (Linear, CubicSpline all 4 BCs + deriv/integrate, PCHIP, Akima, Bilinear/Bicubic)
6. Arbitrary-Length FFT / IFFT / RFFT / IRFFT / FFT2 / DCT / IDCT / Convolve
7. Special Functions (Gamma/Beta/Erf/Bessel/Airy/Orthogonal Polynomials) & All 12 Distributions + Stats
"""

from __future__ import annotations

import math
import os

import numpy as np
import pytest
from scipy import fft as sp_fft
from scipy import integrate as sp_integrate
from scipy import linalg as sp_linalg
from scipy import optimize as sp_optimize
from scipy import signal as sp_signal
from scipy import special as sp_special

from openmath.engine import linalg_advanced, num_rust
from openmath.units import get_ureg

_REQUIRE_RUST = os.environ.get("OPENMATH_REQUIRE_RUST_NUM", "").strip() == "1"
_RUST_SKIP = pytest.mark.skipif(
    not num_rust.is_rust_num_available() and not _REQUIRE_RUST,
    reason="Native openmath_num Rust extension is not installed in this environment",
)


# ---------------------------------------------------------------------------
# 0. Backend Metadata, Environment Switches & OpenMath Fast-Path Integration
# ---------------------------------------------------------------------------


@_RUST_SKIP
def test_backend_info_and_env_switches(monkeypatch: pytest.MonkeyPatch) -> None:
    assert num_rust.is_rust_num_available(), "OPENMATH_REQUIRE_RUST_NUM=1 requires openmath_num"
    info = num_rust.num_backend_info()
    assert info["backend"] == "rust_num"
    assert info["available"] is True
    assert info["info"]["name"] == "openmath_num"
    assert info["info"]["license"] == "Apache-2.0"
    assert info["info"]["unsafe_code"] == "forbidden"
    assert set(info["info"]["ode_methods"]) == {"RK45", "DOP853", "Radau", "BDF"}
    assert len(info["info"]["distributions"]) == 12

    monkeypatch.setenv("OPENMATH_REQUIRE_RUST_NUM", "0")
    monkeypatch.setenv("OPENMATH_NUM_BACKEND", "scipy")
    assert not num_rust.should_use_rust_num("auto")
    assert num_rust.num_backend_info()["backend"] == "scipy"

    monkeypatch.setenv("OPENMATH_NUM_BACKEND", "rust")
    assert num_rust.should_use_rust_num("auto")


@_RUST_SKIP
def test_linalg_advanced_fast_path_with_pint_units() -> None:
    ureg = get_ureg()
    spd = np.array([[4.0, 1.0, 0.5], [1.0, 5.0, 1.2], [0.5, 1.2, 6.0]])
    L = linalg_advanced.cholesky(spd)
    assert np.allclose(L @ L.T, spd, atol=1e-12)

    U, s, Vt = linalg_advanced.svd_decomp(spd)
    assert np.allclose(U @ np.diag(s) @ Vt, spd, atol=1e-12)

    pinv_q = linalg_advanced.pinv(spd * ureg.meter)
    assert abs(float((pinv_q @ (spd * ureg.meter)).to(ureg.dimensionless).magnitude[0, 0]) - 1.0) < 1e-12
    assert linalg_advanced.rank_mat(spd) == 3
    assert abs(linalg_advanced.cond_num(spd) - float(np.linalg.cond(spd))) < 1e-11


# ---------------------------------------------------------------------------
# 1. Pure-Rust Linear Algebra (`faer`) vs SciPy
# ---------------------------------------------------------------------------


@_RUST_SKIP
def test_linalg_solve_real_multi_and_rowwise_rejection() -> None:
    rng = np.random.default_rng(42)
    A = rng.standard_normal((12, 12)) + 3.0 * np.eye(12)
    b = rng.standard_normal(12)
    x_r = num_rust.solve(A, b, backend="rust")
    x_s = sp_linalg.solve(A, b)
    assert np.allclose(x_r, x_s, rtol=1e-12, atol=1e-12)

    B = rng.standard_normal((12, 4))
    X_r = num_rust.solve(A, B, backend="rust")
    X_s = sp_linalg.solve(A, B)
    assert np.allclose(X_r, X_s, rtol=1e-12, atol=1e-12)

    # Row-wise residual protection: inconsistent zero row masked by 1e14 row MUST raise
    A_bad = np.array([[1e14, 0.0], [0.0, 0.0]])
    b_bad = np.array([1e14, 1.0])
    with pytest.raises(ValueError):
        num_rust.solve(A_bad, b_bad, backend="rust")
    with pytest.raises(ValueError):
        num_rust.lstsq(A_bad, b_bad, require_consistent=True, backend="rust")


@_RUST_SKIP
def test_linalg_solve_complex_preserves_tiny_imag() -> None:
    # Real A with complex RHS: 1e14 real part must NOT contaminate 1e-16j imaginary part
    A_re = np.array([[3.0, 1.0], [1.0, 2.0]], dtype=complex)
    b_c = np.array([3e14 + 3e-16j, 2e14 + 2e-16j], dtype=complex)
    x_r = num_rust.solve(A_re, b_c, backend="rust")
    assert abs(x_r[0].real - 8e13) < 1.0
    assert abs(x_r[0].imag - 8e-17) < 1e-28
    assert abs(x_r[1].imag - 6e-17) < 1e-28

    # General complex A & b
    A_c = np.array([[2.0 + 1.0j, -1.0 + 0.5j], [0.3 - 2.0j, 4.0 + 1.5j]], dtype=complex)
    b2 = np.array([1.0 - 2.0j, 3.0 + 0.5j], dtype=complex)
    xc_r = num_rust.solve(A_c, b2, backend="rust")
    xc_s = sp_linalg.solve(A_c, b2)
    assert np.allclose(xc_r, xc_s, rtol=1e-12, atol=1e-12)
    assert abs(num_rust.det(A_c, backend="rust") - sp_linalg.det(A_c)) < 1e-12


@_RUST_SKIP
def test_linalg_det_inv_cholesky_qr_svd_lstsq_eig_cond_rank_pinv_norm() -> None:
    rng = np.random.default_rng(7)
    M = rng.standard_normal((8, 8))
    SPD = M.T @ M + 2.0 * np.eye(8)

    assert abs(num_rust.det(SPD, backend="rust") - float(sp_linalg.det(SPD))) < 1e-9
    assert np.allclose(num_rust.inv(SPD, backend="rust"), sp_linalg.inv(SPD), rtol=1e-11, atol=1e-11)
    assert np.allclose(
        num_rust.cholesky(SPD, backend="rust"),
        sp_linalg.cholesky(SPD, lower=True),
        rtol=1e-12,
        atol=1e-12,
    )

    R_rect = rng.standard_normal((10, 6))
    Q, R = num_rust.qr(R_rect, reduced=True, backend="rust")
    assert np.allclose(Q @ R, R_rect, atol=1e-12)
    assert np.allclose(Q.T @ Q, np.eye(6), atol=1e-12)

    U, s, Vt = num_rust.svd(R_rect, full_matrices=False, backend="rust")
    _, s_ref, _ = sp_linalg.svd(R_rect, full_matrices=False)
    assert np.allclose(s, s_ref, rtol=1e-12, atol=1e-12)
    assert np.allclose(U @ np.diag(s) @ Vt, R_rect, atol=1e-12)

    b_over = rng.standard_normal(10)
    ls_r = num_rust.lstsq(R_rect, b_over, backend="rust")
    x_ref, _, rank_ref, _ = sp_linalg.lstsq(R_rect, b_over)
    assert np.allclose(ls_r["x"], x_ref, rtol=1e-11, atol=1e-11)
    assert ls_r["rank"] == int(rank_ref)

    w_r, v_r = num_rust.eigh(SPD, backend="rust")
    w_s, _ = sp_linalg.eigh(SPD)
    assert np.allclose(w_r, w_s, rtol=1e-12, atol=1e-12)
    assert np.allclose(SPD @ v_r, v_r @ np.diag(w_r), atol=1e-11)

    # Non-symmetric eig with complex conjugate pairs
    N_ns = np.array([[0.0, -2.0, 1.0], [2.0, 0.0, -1.0], [0.5, 1.5, 3.0]])
    ev_r, vec_r = num_rust.eig(N_ns, backend="rust")
    ev_s, _ = sp_linalg.eig(N_ns)
    key = lambda z: (round(z.real, 8), round(z.imag, 8))
    assert np.allclose(sorted(ev_r, key=key), sorted(ev_s, key=key), rtol=1e-11, atol=1e-11)
    assert np.allclose(N_ns @ vec_r, vec_r @ np.diag(ev_r), atol=1e-11)

    # Rank-deficient pinv, rank, cond, norms
    RD = np.array([[1.0, 2.0, 3.0], [2.0, 4.0, 6.0], [0.0, 1.0, -1.0]])
    assert num_rust.rank(RD, backend="rust") == 2
    assert np.allclose(num_rust.pinv(RD, backend="rust"), sp_linalg.pinv(RD), rtol=1e-11, atol=1e-11)
    for k in ("2", "1", "inf", "fro"):
        assert abs(num_rust.cond(SPD, k, backend="rust") - num_rust.cond(SPD, k, backend="scipy")) < 1e-9
    for k in ("fro", "1", "2", "inf", "max", "nuc"):
        assert abs(num_rust.norm(R_rect, k, backend="rust") - num_rust.norm(R_rect, k, backend="scipy")) < 1e-11


# ---------------------------------------------------------------------------
# 2. ODE Solvers (RK45, DOP853, Radau, BDF, Stiff Systems, Events) vs SciPy
# ---------------------------------------------------------------------------


@_RUST_SKIP
@pytest.mark.parametrize("method", ["RK45", "DOP853", "Radau", "BDF"])
def test_ode_all_methods_harmonic_oscillator_and_t_eval(method: str) -> None:
    t_eval = np.linspace(0.0, 2.0 * math.pi, 25)
    sol_r = num_rust.solve_ivp(
        ["y1", "-y0"],
        (0.0, 2.0 * math.pi),
        [1.0, 0.0],
        method=method,
        rtol=1e-9,
        atol=1e-11,
        t_eval=t_eval,
        backend="rust",
    )
    assert sol_r["success"]
    assert sol_r["y"].shape == (2, 25)
    assert np.allclose(sol_r["y"][0], np.cos(t_eval), atol=1e-6)
    assert np.allclose(sol_r["y"][1], -np.sin(t_eval), atol=1e-6)


@_RUST_SKIP
def test_ode_dop853_high_precision_vs_scipy() -> None:
    def kepler(_t: float, y: list[float]) -> list[float]:
        r3 = (y[0] ** 2 + y[1] ** 2) ** 1.5
        return [y[2], y[3], -y[0] / r3, -y[1] / r3]

    e = 0.5
    y0 = [1.0 - e, 0.0, 0.0, math.sqrt((1.0 + e) / (1.0 - e))]
    t_end = 2.0 * math.pi
    sol_r = num_rust.solve_ivp(kepler, (0.0, t_end), y0, method="DOP853", rtol=1e-11, atol=1e-13, backend="rust")
    sol_s = sp_integrate.solve_ivp(kepler, (0.0, t_end), y0, method="DOP853", rtol=1e-11, atol=1e-13)
    assert np.allclose(sol_r["y"][:, -1], y0, atol=1e-9)
    assert np.allclose(sol_r["y"][:, -1], sol_s.y[:, -1], atol=1e-9)


@_RUST_SKIP
@pytest.mark.parametrize("method", ["Radau", "BDF"])
def test_ode_stiff_vanderpol_mu100_vs_scipy(method: str) -> None:
    mu = 100.0
    t_eval = np.linspace(0.0, 100.0, 21)
    sol_r = num_rust.solve_ivp(
        ["y1", f"{mu}*(1 - y0^2)*y1 - y0"],
        (0.0, 100.0),
        [2.0, 0.0],
        method=method,
        rtol=1e-7,
        atol=1e-9,
        t_eval=t_eval,
        backend="rust",
    )
    sol_s = sp_integrate.solve_ivp(
        lambda _t, y: [y[1], mu * (1.0 - y[0] ** 2) * y[1] - y[0]],
        (0.0, 100.0),
        [2.0, 0.0],
        method=method,
        rtol=1e-8,
        atol=1e-10,
        t_eval=t_eval,
    )
    assert sol_r["success"]
    assert np.allclose(sol_r["y"][0], sol_s.y[0], rtol=1e-4, atol=1e-4)


@_RUST_SKIP
@pytest.mark.parametrize("method", ["Radau", "BDF"])
def test_ode_stiff_robertson_kinetics_vs_scipy(method: str) -> None:
    rhs_expr = [
        "-0.04*y0 + 1e4*y1*y2",
        "0.04*y0 - 1e4*y1*y2 - 3e7*y1^2",
        "3e7*y1^2",
    ]
    sol_r = num_rust.solve_ivp(
        rhs_expr,
        (0.0, 1e4),
        [1.0, 0.0, 0.0],
        method=method,
        rtol=1e-7,
        atol=[1e-10, 1e-12, 1e-10],
        backend="rust",
    )
    sol_s = sp_integrate.solve_ivp(
        lambda _t, y: [
            -0.04 * y[0] + 1e4 * y[1] * y[2],
            0.04 * y[0] - 1e4 * y[1] * y[2] - 3e7 * y[1] ** 2,
            3e7 * y[1] ** 2,
        ],
        (0.0, 1e4),
        [1.0, 0.0, 0.0],
        method="Radau",
        rtol=1e-9,
        atol=[1e-12, 1e-14, 1e-12],
    )
    assert sol_r["success"]
    assert abs(float(np.sum(sol_r["y"][:, -1])) - 1.0) < 1e-8
    assert np.allclose(sol_r["y"][:, -1], sol_s.y[:, -1], rtol=5e-4, atol=1e-6)


@_RUST_SKIP
def test_ode_stiff_vanderpol_mu1000_radau_and_events_and_backward() -> None:
    # Van der Pol mu = 1000 (extreme stiffness)
    sol_vdp = num_rust.solve_ivp(
        ["y1", "1000*(1 - y0^2)*y1 - y0"],
        (0.0, 200.0),
        [2.0, 0.0],
        method="Radau",
        rtol=1e-6,
        atol=1e-9,
        backend="rust",
    )
    sol_ref = sp_integrate.solve_ivp(
        lambda _t, y: [y[1], 1000.0 * (1.0 - y[0] ** 2) * y[1] - y[0]],
        (0.0, 200.0),
        [2.0, 0.0],
        method="Radau",
        rtol=1e-8,
        atol=1e-10,
    )
    assert sol_vdp["success"]
    assert abs(sol_vdp["y"][0, -1] - sol_ref.y[0, -1]) < 1e-3

    # Ballistics terminal event: y'' = -9.81, y(0)=0, v(0)=20 -> hits ground at t = 40/9.81
    sol_ev = num_rust.solve_ivp(
        ["y1", "-9.81"],
        (0.0, 10.0),
        [0.0, 20.0],
        method="RK45",
        rtol=1e-10,
        atol=1e-12,
        events=[("y0", True, -1.0)],
        backend="rust",
    )
    assert sol_ev["status"] == 1
    assert abs(sol_ev["t_events"][0][0] - (40.0 / 9.81)) < 1e-9

    # Backward time integration t1 < t0
    sol_back = num_rust.solve_ivp(
        ["-y"], (1.0, 0.0), [math.exp(-1.0)], method="RK45", rtol=1e-10, atol=1e-12, backend="rust"
    )
    assert abs(sol_back["y"][0, -1] - 1.0) < 1e-9


# ---------------------------------------------------------------------------
# 3. Roots & Optimization vs SciPy (including v0.9.8 safety invariants)
# ---------------------------------------------------------------------------


@_RUST_SKIP
def test_roots_1d_poly_hybr_lm_vs_scipy() -> None:
    # brentq exact parity + underflow rejection
    r_r = num_rust.brentq("cos(x) - x", 0.0, 1.0, backend="rust")
    r_s = sp_optimize.brentq(lambda x: math.cos(x) - x, 0.0, 1.0)
    assert abs(r_r - r_s) < 1e-12

    with pytest.raises(ValueError):
        num_rust.brentq(lambda x: math.exp(-x), 1.0, 1000.0, backend="rust")
    with pytest.raises(ValueError):
        num_rust.brentq(lambda x: x * x + 1.0, -2.0, 2.0, backend="rust")

    assert abs(num_rust.bisect(lambda x: x**3 - 5.0, 1.0, 2.0, backend="rust") - 5.0 ** (1 / 3)) < 1e-11
    assert abs(num_rust.newton(lambda x: x**3 - 5.0, 1.5, fprime=lambda x: 3 * x**2, backend="rust") - 5.0 ** (1 / 3)) < 1e-12
    assert (
        abs(
            num_rust.newton(
                lambda x: math.exp(x) - 3.0,
                1.0,
                fprime=math.exp,
                fprime2=math.exp,
                backend="rust",
            )
            - math.log(3.0)
        )
        < 1e-12
    )

    # poly_roots degree 6 with complex conjugate pairs
    coeffs = [1.0, -3.0, 4.0, -2.0, 5.0, -1.0, 2.0]
    pr_r = num_rust.poly_roots(coeffs, backend="rust")
    pr_s = np.roots(coeffs)
    key = lambda z: (round(z.real, 7), round(z.imag, 7))
    assert np.allclose(sorted(pr_r, key=key), sorted(pr_s, key=key), rtol=1e-10, atol=1e-10)

    # Powell dogleg hybr
    h_r = num_rust.hybr(["x0*cos(x1) - 4", "x1*x0 - x1 - 5"], [1.0, 1.0], backend="rust")
    h_s = sp_optimize.root(lambda x: [x[0] * math.cos(x[1]) - 4.0, x[1] * x[0] - x[1] - 5.0], [1.0, 1.0], method="hybr")
    assert h_r["converged"]
    assert np.allclose(h_r["x"], h_s.x, rtol=1e-8, atol=1e-8)

    # Levenberg-Marquardt nonlinear least squares (exponential decay fit)
    ts = np.linspace(0.0, 4.0, 15)
    ys = 2.5 * np.exp(-0.7 * ts) + 0.3
    lm_r = num_rust.least_squares(
        lambda p: [p[0] * math.exp(-p[1] * float(t)) + p[2] - float(y) for t, y in zip(ts, ys)],
        [1.0, 0.5, 0.0],
        backend="rust",
    )
    lm_s = sp_optimize.least_squares(
        lambda p: p[0] * np.exp(-p[1] * ts) + p[2] - ys,
        [1.0, 0.5, 0.0],
        method="lm",
    )
    assert lm_r["converged"]
    assert np.allclose(lm_r["x"], lm_s.x, rtol=1e-8, atol=1e-8)


@_RUST_SKIP
def test_optimize_nelder_mead_lbfgsb_slsqp_and_safety() -> None:
    # Nelder-Mead on Rosenbrock
    nm = num_rust.minimize(
        "(1 - x0)^2 + 100*(x1 - x0^2)^2", [-1.2, 1.0], method="Nelder-Mead", backend="rust"
    )
    assert nm["converged"]
    assert np.allclose(nm["x"], [1.0, 1.0], atol=1e-4)

    # L-BFGS-B with box bounds vs SciPy
    bounds = [(0.0, 0.6), (0.2, 2.0)]
    lb_r = num_rust.minimize(
        "(1 - x0)^2 + 100*(x1 - x0^2)^2", [0.1, 0.5], method="L-BFGS-B", bounds=bounds, backend="rust"
    )
    lb_s = sp_optimize.minimize(
        lambda x: (1.0 - x[0]) ** 2 + 100.0 * (x[1] - x[0] ** 2) ** 2,
        [0.1, 0.5],
        method="L-BFGS-B",
        bounds=bounds,
    )
    assert lb_r["converged"]
    assert np.allclose(lb_r["x"], lb_s.x, rtol=1e-6, atol=1e-6)

    # Scale-invariant unbounded detection (1e-20 * x) MUST raise; bounded 1e-20*(x-3)^2 converges
    with pytest.raises(ValueError):
        num_rust.minimize("1e-20 * x0", [0.0], method="L-BFGS-B", backend="rust")
    scaled_ok = num_rust.minimize("1e-20 * (x0 - 3)^2", [0.0], method="L-BFGS-B", backend="rust")
    assert scaled_ok["converged"] and abs(scaled_ok["x"][0] - 3.0) < 1e-5

    # SLSQP with equality & inequality constraints vs SciPy
    # min (x0 - 2)^2 + (x1 - 2)^2 s.t. x0 + x1 = 3, x0 >= 0.5, x1 >= 0.5 -> (1.5, 1.5)
    sqp_r = num_rust.minimize(
        "(x0 - 2)^2 + (x1 - 2)^2",
        [0.0, 0.0],
        method="SLSQP",
        eq=["x0 + x1 - 3"],
        ineq=["x0 - 0.5", "x1 - 0.5"],
        backend="rust",
    )
    sqp_s = sp_optimize.minimize(
        lambda x: (x[0] - 2.0) ** 2 + (x[1] - 2.0) ** 2,
        [0.0, 0.0],
        method="SLSQP",
        constraints=[
            {"type": "eq", "fun": lambda x: x[0] + x[1] - 3.0},
            {"type": "ineq", "fun": lambda x: x[0] - 0.5},
            {"type": "ineq", "fun": lambda x: x[1] - 0.5},
        ],
    )
    assert sqp_r["converged"]
    assert np.allclose(sqp_r["x"], sqp_s.x, atol=1e-5)

    # Infeasible constraints x >= 2 and x <= 1 MUST raise
    with pytest.raises(ValueError):
        num_rust.minimize("x0^2", [1.5], method="SLSQP", ineq=["x0 - 2", "1 - x0"], backend="rust")


# ---------------------------------------------------------------------------
# 4. Quadrature, Interpolation & FFT vs SciPy
# ---------------------------------------------------------------------------


@_RUST_SKIP
def test_quad_dblquad_simpson_trapezoid_vs_scipy() -> None:
    # Finite smooth, breakpoint discontinuity, semi-infinite, doubly-infinite
    v1, _ = num_rust.quad("sin(x) * exp(-0.3*x)", 0.0, 10.0, rule="g10k21", backend="rust")
    s1, _ = sp_integrate.quad(lambda x: math.sin(x) * math.exp(-0.3 * x), 0.0, 10.0)
    assert abs(v1 - s1) < 1e-11

    v_gk15, _ = num_rust.quad("abs(x - 0.5)", 0.0, 1.0, rule="g7k15", points=[0.5], backend="rust")
    assert abs(v_gk15 - 0.25) < 1e-12

    v_inf, _ = num_rust.quad("exp(-x^2)", -math.inf, math.inf, backend="rust")
    assert abs(v_inf - math.sqrt(math.pi)) < 1e-10

    v_cauchy, _ = num_rust.quad("1 / (1 + x^2)", -math.inf, math.inf, backend="rust")
    assert abs(v_cauchy - math.pi) < 1e-9

    v_pos, _ = num_rust.quad("exp(-2*x) * cos(x)", 0.0, math.inf, backend="rust")
    assert abs(v_pos - 0.4) < 1e-10

    v_neg, _ = num_rust.quad("exp(3*x)", -math.inf, 0.0, backend="rust")
    assert abs(v_neg - (1.0 / 3.0)) < 1e-10

    v2, _ = num_rust.dblquad("x^2 + y", 0.0, 1.0, "0", "1 - x", backend="rust")
    s2, _ = sp_integrate.dblquad(lambda y, x: x**2 + y, 0.0, 1.0, lambda _x: 0.0, lambda x: 1.0 - x)
    assert abs(v2 - s2) < 1e-10

    # Non-uniform and even-length Simpson / trapezoid parity with SciPy
    xs = np.array([0.0, 0.2, 0.7, 1.1, 1.8, 2.5])
    ys = np.sin(xs) + 0.5 * xs**2
    assert abs(num_rust.trapezoid(ys, xs, backend="rust") - sp_integrate.trapezoid(ys, x=xs)) < 1e-13
    assert abs(num_rust.simpson(ys, xs, backend="rust") - sp_integrate.simpson(ys, x=xs)) < 1e-12


@_RUST_SKIP
@pytest.mark.parametrize("bc", ["not-a-knot", "natural", "clamped", "periodic"])
def test_cubic_spline_all_bcs_and_deriv_integrate_vs_scipy(bc: str) -> None:
    x = np.linspace(0.0, 2.0 * math.pi, 9)
    y = np.sin(x)
    if bc == "periodic":
        y[-1] = y[0]
    xq = np.linspace(0.1, 6.1, 30)

    yr = num_rust.interp1d(x, y, xq, kind="cubic", bc=bc, bc_left=1.0, bc_right=1.0, backend="rust")
    ys = num_rust.interp1d(x, y, xq, kind="cubic", bc=bc, bc_left=1.0, bc_right=1.0, backend="scipy")
    assert np.allclose(yr, ys, rtol=1e-11, atol=1e-11)

    dyr = num_rust.interp1d(x, y, xq, kind="cubic", bc=bc, bc_left=1.0, bc_right=1.0, deriv=1, backend="rust")
    dys = num_rust.interp1d(x, y, xq, kind="cubic", bc=bc, bc_left=1.0, bc_right=1.0, deriv=1, backend="scipy")
    assert np.allclose(dyr, dys, rtol=1e-10, atol=1e-10)

    ir = num_rust.spline_integrate(x, y, 0.5, 4.5, bc=bc, bc_left=1.0, bc_right=1.0, backend="rust")
    is_ = num_rust.spline_integrate(x, y, 0.5, 4.5, bc=bc, bc_left=1.0, bc_right=1.0, backend="scipy")
    assert abs(ir - is_) < 1e-11


@_RUST_SKIP
@pytest.mark.parametrize("kind", ["linear", "pchip", "akima", "makima"])
def test_interp1d_variants_and_interp2d_vs_scipy(kind: str) -> None:
    x = np.array([0.0, 0.5, 1.3, 2.0, 3.1, 4.0, 5.0])
    y = np.array([0.0, 0.2, 1.5, 1.5, 2.1, 3.8, 3.9])
    xq = np.linspace(0.0, 5.0, 41)
    yr = num_rust.interp1d(x, y, xq, kind=kind, backend="rust")
    ys = num_rust.interp1d(x, y, xq, kind=kind, backend="scipy")
    assert np.allclose(yr, ys, rtol=1e-11, atol=1e-11)

    # 2D bilinear & bicubic
    gx = np.linspace(0.0, 2.0, 6)
    gy = np.linspace(0.0, 3.0, 7)
    XX, YY = np.meshgrid(gx, gy, indexing="ij")
    Z = np.sin(XX) * np.cos(YY)
    qx = np.array([0.35, 1.15, 1.75])
    qy = np.array([0.45, 1.85, 2.65])
    bl_r = num_rust.interp2d(gx, gy, Z, qx, qy, kind="bilinear", backend="rust")
    bl_s = num_rust.interp2d(gx, gy, Z, qx, qy, kind="bilinear", backend="scipy")
    assert np.allclose(bl_r, bl_s, rtol=1e-12, atol=1e-12)
    bc_r = num_rust.interp2d(gx, gy, Z, qx, qy, kind="bicubic", backend="rust")
    bc_s = num_rust.interp2d(gx, gy, Z, qx, qy, kind="bicubic", backend="scipy")
    assert np.allclose(bc_r, bc_s, rtol=1e-5, atol=1e-5)


@_RUST_SKIP
@pytest.mark.parametrize("n_len", [16, 17, 100, 101, 257])
def test_fft_arbitrary_and_prime_lengths_vs_scipy(n_len: int) -> None:
    rng = np.random.default_rng(n_len)
    z = rng.standard_normal(n_len) + 1j * rng.standard_normal(n_len)
    assert np.allclose(num_rust.fft(z, backend="rust"), sp_fft.fft(z), rtol=1e-11, atol=1e-11)
    assert np.allclose(num_rust.ifft(z, backend="rust"), sp_fft.ifft(z), rtol=1e-11, atol=1e-11)

    x = rng.standard_normal(n_len)
    rf_r = num_rust.rfft(x, backend="rust")
    rf_s = sp_fft.rfft(x)
    assert np.allclose(rf_r, rf_s, rtol=1e-11, atol=1e-11)
    assert np.allclose(num_rust.irfft(rf_r, n=n_len, backend="rust"), x, rtol=1e-11, atol=1e-11)
    assert np.allclose(num_rust.dct(x, ortho=True, backend="rust"), sp_fft.dct(x, type=2, norm="ortho"), rtol=1e-11, atol=1e-11)
    assert np.allclose(num_rust.idct(num_rust.dct(x, ortho=False, backend="rust"), ortho=False, backend="rust"), x, rtol=1e-11, atol=1e-11)


@_RUST_SKIP
def test_fft2_and_convolve_vs_scipy() -> None:
    rng = np.random.default_rng(99)
    G = rng.standard_normal((11, 13)) + 1j * rng.standard_normal((11, 13))
    assert np.allclose(num_rust.fft2(G, backend="rust"), sp_fft.fft2(G), rtol=1e-11, atol=1e-11)
    assert np.allclose(num_rust.ifft2(num_rust.fft2(G, backend="rust"), backend="rust"), G, rtol=1e-11, atol=1e-11)

    a = rng.standard_normal(512)
    b = rng.standard_normal(129)
    for mode in ("full", "same", "valid"):
        assert np.allclose(
            num_rust.convolve(a, b, mode=mode, backend="rust"),
            sp_signal.convolve(a, b, mode=mode),
            rtol=1e-11,
            atol=1e-11,
        )


# ---------------------------------------------------------------------------
# 5. Special Functions vs `scipy.special` (<= 1e-11)
# ---------------------------------------------------------------------------


@_RUST_SKIP
@pytest.mark.parametrize(
    ("name", "xs", "param", "param2"),
    [
        ("gamma", [0.25, 0.5, 1.5, 4.0, 10.5, -1.5], 0.0, 0.0),
        ("lgamma", [0.1, 0.5, 3.2, 25.0, 100.0], 0.0, 0.0),
        ("digamma", [0.1, 0.5, 1.0, 3.7, 25.0, -0.3], 0.0, 0.0),
        ("beta", [0.5, 1.2, 3.5, 8.0], 2.5, 0.0),
        ("betainc", [0.05, 0.25, 0.5, 0.85, 0.98], 2.5, 4.0),
        ("gammainc", [0.1, 0.5, 2.0, 5.0, 15.0], 3.5, 0.0),
        ("gammaincc", [0.1, 0.5, 2.0, 5.0, 15.0], 3.5, 0.0),
        ("erf", [-3.5, -1.2, -0.2, 0.0, 0.5, 1.7, 4.0], 0.0, 0.0),
        ("erfc", [-2.0, 0.0, 0.5, 1.5, 3.0, 6.0, 12.0], 0.0, 0.0),
        ("erfinv", [-0.99, -0.5, 0.0, 0.3, 0.8, 0.9999], 0.0, 0.0),
        ("erfcinv", [1e-10, 1e-4, 0.1, 0.5, 1.0, 1.8], 0.0, 0.0),
        ("j0", [0.0, 0.5, 2.4, 8.0, 25.0], 0.0, 0.0),
        ("j1", [0.0, 0.5, 3.8, 12.0, 30.0], 0.0, 0.0),
        ("jn", [0.5, 2.5, 10.0, 25.0], 4.0, 0.0),
        ("jv", [0.3, 1.5, 5.0, 18.0], 2.5, 0.0),
        ("jv", [0.5, 3.0, 10.0], -1.3, 0.0),
        ("y0", [0.2, 1.0, 4.0, 15.0], 0.0, 0.0),
        ("y1", [0.2, 1.5, 6.0, 20.0], 0.0, 0.0),
        ("yn", [0.5, 3.0, 12.0], 3.0, 0.0),
        ("i0", [0.0, 0.5, 2.0, 8.0, 20.0], 0.0, 0.0),
        ("i1", [0.0, 0.5, 3.0, 10.0], 0.0, 0.0),
        ("iv", [0.4, 2.5, 9.0], 2.5, 0.0),
        ("k0", [0.1, 0.5, 2.0, 8.0, 20.0], 0.0, 0.0),
        ("k1", [0.1, 1.0, 5.0, 15.0], 0.0, 0.0),
        ("kv", [0.2, 1.5, 6.0], 2.5, 0.0),
        ("legendre_p", [-0.9, -0.3, 0.0, 0.5, 0.95], 6.0, 0.0),
        ("chebyshev_t", [-0.8, -0.2, 0.4, 0.9], 7.0, 0.0),
        ("chebyshev_u", [-0.7, 0.1, 0.6], 5.0, 0.0),
        ("hermite_h", [-2.0, -0.5, 0.5, 2.5], 5.0, 0.0),
        ("hermite_he", [-2.0, 0.0, 1.5], 6.0, 0.0),
        ("laguerre_l", [0.0, 0.5, 2.0, 6.0], 5.0, 0.0),
    ],
)
def test_special_functions_vs_scipy(name: str, xs: list[float], param: float, param2: float) -> None:
    arr = np.asarray(xs, dtype=float)
    val_r = num_rust.special_eval(name, arr, param=param, param2=param2, backend="rust")
    val_s = num_rust.special_eval(name, arr, param=param, param2=param2, backend="scipy")
    assert np.allclose(val_r, val_s, rtol=1e-10, atol=1e-11), f"{name}: rust={val_r} vs scipy={val_s}"


@_RUST_SKIP
@pytest.mark.parametrize("x", [-10.0, -3.5, -0.5, 0.0, 0.5, 2.5, 6.0])
def test_airy_functions_vs_scipy(x: float) -> None:
    r_ai, r_aip, r_bi, r_bip = num_rust.airy(x, backend="rust")
    s_ai, s_aip, s_bi, s_bip = sp_special.airy(x)
    assert np.allclose([r_ai, r_aip, r_bi, r_bip], [s_ai, s_aip, s_bi, s_bip], rtol=1e-10, atol=1e-11)


# ---------------------------------------------------------------------------
# 6. All 12 Probability Distributions & Descriptive / Regression Statistics
# ---------------------------------------------------------------------------


@_RUST_SKIP
@pytest.mark.parametrize(
    ("kind", "params", "xs", "ps"),
    [
        ("normal", {"mu": 2.5, "sigma": 1.4}, [-1.0, 2.5, 5.0], [0.01, 0.25, 0.5, 0.95]),
        ("student_t", {"df": 6.0}, [-2.5, 0.0, 1.8], [0.025, 0.2, 0.5, 0.975]),
        ("chi2", {"df": 7.0}, [0.5, 5.0, 14.0], [0.05, 0.5, 0.95, 0.99]),
        ("f", {"d1": 5.0, "d2": 12.0}, [0.3, 1.2, 3.5], [0.05, 0.5, 0.9, 0.99]),
        ("weibull", {"k": 2.2, "scale": 3.5}, [0.5, 2.5, 6.0], [0.05, 0.5, 0.9, 0.99]),
        ("log_normal", {"mu": 0.4, "sigma": 0.7}, [0.5, 1.5, 4.0], [0.05, 0.5, 0.9, 0.99]),
        ("exponential", {"scale": 2.5}, [0.2, 2.5, 8.0], [0.05, 0.5, 0.9, 0.99]),
        ("uniform", {"a": -2.0, "b": 6.0}, [-1.0, 2.0, 5.5], [0.0, 0.25, 0.5, 1.0]),
        ("gamma", {"alpha": 3.2, "scale": 1.5}, [0.5, 4.0, 10.0], [0.05, 0.5, 0.9, 0.99]),
        ("beta", {"a": 2.3, "b": 4.7}, [0.1, 0.35, 0.75], [0.05, 0.25, 0.5, 0.95]),
        ("poisson", {"lambda": 5.5}, [0.0, 3.0, 5.0, 9.0], [0.05, 0.25, 0.5, 0.95]),
        ("binomial", {"n": 25, "p": 0.35}, [0.0, 5.0, 9.0, 15.0], [0.05, 0.25, 0.5, 0.95]),
    ],
)
def test_all_12_distributions_vs_scipy(
    kind: str, params: dict[str, float], xs: list[float], ps: list[float]
) -> None:
    xa = np.asarray(xs, dtype=float)
    pa = np.asarray(ps, dtype=float)
    for op in ("pdf", "cdf", "sf"):
        vr = num_rust.dist_eval(kind, params, op, xa, backend="rust")
        vs = num_rust.dist_eval(kind, params, op, xa, backend="scipy")
        assert np.allclose(vr, vs, rtol=1e-10, atol=1e-11), f"{kind}.{op}: {vr} vs {vs}"

    pr = num_rust.dist_eval(kind, params, "ppf", pa, backend="rust")
    ps_ref = num_rust.dist_eval(kind, params, "ppf", pa, backend="scipy")
    assert np.allclose(pr, ps_ref, rtol=1e-9, atol=1e-10), f"{kind}.ppf: {pr} vs {ps_ref}"

    assert abs(float(num_rust.dist_eval(kind, params, "mean", backend="rust")) - float(num_rust.dist_eval(kind, params, "mean", backend="scipy"))) < 1e-11
    assert abs(float(num_rust.dist_eval(kind, params, "var", backend="rust")) - float(num_rust.dist_eval(kind, params, "var", backend="scipy"))) < 1e-11


@_RUST_SKIP
def test_descriptive_stats_pearsonr_linregress_polyfit_vs_scipy() -> None:
    rng = np.random.default_rng(123)
    x = np.linspace(0.0, 10.0, 50)
    y = 2.3 * x - 1.7 + rng.normal(0.0, 0.4, size=50)

    dr = num_rust.describe(y, ddof=1, backend="rust")
    ds = num_rust.describe(y, ddof=1, backend="scipy")
    for k in ("mean", "var", "std", "median"):
        assert abs(dr[k] - ds[k]) < 1e-12

    for q in (0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0):
        assert abs(num_rust.quantile(y, q, backend="rust") - float(np.quantile(y, q))) < 1e-12

    r_r, p_r = num_rust.pearsonr(x, y, backend="rust")
    r_s, p_s = num_rust.pearsonr(x, y, backend="scipy")
    assert abs(r_r - r_s) < 1e-12 and abs(p_r - p_s) < 1e-11

    lr_r = num_rust.linregress(x, y, backend="rust")
    lr_s = num_rust.linregress(x, y, backend="scipy")
    for k in ("slope", "intercept", "r_value", "p_value", "std_err", "intercept_stderr"):
        assert abs(lr_r[k] - lr_s[k]) < 1e-11

    y_poly = 1.5 * x**3 - 2.0 * x**2 + 0.7 * x - 4.0 + rng.normal(0.0, 0.1, size=50)
    pf_r = num_rust.polyfit(x, y_poly, 3, backend="rust")
    pf_s = np.polyfit(x, y_poly, 3)
    assert np.allclose(pf_r, pf_s, rtol=1e-10, atol=1e-10)

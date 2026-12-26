"""Wave W29 tests: 3D Space Truss FEM (`fem_truss_3d`), State-Space Controllability/Observability,
Continuous LQR (`lqr_gain`), 1D Kalman Filter (`kalman_filter_1d`), digital filter `freqz_response`,
and official LQR + Kalman worksheet example.
"""

from __future__ import annotations

import math
import pathlib

import numpy as np
import pytest
from scipy import signal as sp_signal

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_truss_3d import make_fem_truss_3d_builtins
from openmath.engine.state_space_kalman import (
    freqz_response,
    kalman_filter_1d,
    lqr_gain,
    ss_controllability,
    ss_observability,
)
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_fem_truss_3d_symmetric_tripod_analytical_exact_within_0_01_pct() -> None:
    """3-legged symmetric space tripod under vertical apex load P:
    N_member = -P * L / (3 * H),  u_z = -P * L^3 / (3 * E * A * H^2).
    """
    ureg = get_ureg()
    ft3 = make_fem_truss_3d_builtins(origin=0)

    R = 1.5  # m base radius
    H = 2.0  # m height
    L = math.hypot(R, H)  # 2.5 m
    E_si = 210e9  # Pa
    A_si = 10e-4  # 10 cm^2 = 1e-3 m^2
    P_si = 30_000.0  # 30 kN downward

    nodes = [
        [R * math.cos(0.0), R * math.sin(0.0), 0.0],
        [R * math.cos(2.0 * math.pi / 3.0), R * math.sin(2.0 * math.pi / 3.0), 0.0],
        [R * math.cos(4.0 * math.pi / 3.0), R * math.sin(4.0 * math.pi / 3.0), 0.0],
        [0.0, 0.0, H],
    ]
    members = [[0, 3], [1, 3], [2, 3]]
    supports = [[0, "pin"], [1, "pin"], [2, "pin"]]
    loads = [[3, 0.0, 0.0, -P_si * ureg.N]]

    res = ft3["fem_truss_3d"](nodes, members, 210.0 * ureg.GPa, 10.0 * ureg("cm^2"), supports, loads)
    assert res["kind"] == "fem_truss_3d"

    N_exact_kn = -(P_si * L / (3.0 * H)) * 1e-3  # -12.5 kN
    uz_exact_mm = -(P_si * (L ** 3) / (3.0 * E_si * A_si * (H ** 2))) * 1e3
    sigma_exact_mpa = abs(N_exact_kn * 1e3 / A_si) * 1e-6  # 12.5 MPa

    for nf in res["N_members"]:
        assert nf == pytest.approx(N_exact_kn, rel=1e-4)
    assert res["uz"][3] == pytest.approx(uz_exact_mm, rel=1e-4)
    assert abs(res["ux"][3]) < 1e-9
    assert abs(res["uy"][3]) < 1e-9

    assert ft3["fem_truss3d_max_disp"](res).to("mm").magnitude == pytest.approx(abs(uz_exact_mm), rel=1e-4)
    assert ft3["fem_truss3d_max_stress"](res).to("MPa").magnitude == pytest.approx(sigma_exact_mpa, rel=1e-4)


def test_state_space_controllability_observability_and_lqr_riccati() -> None:
    # Inverted pendulum on a cart (unstable open-loop, stabilized by LQR)
    A = np.array(
        [
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, -1.962, 0.0],
            [0.0, 0.0, 0.0, 1.0],
            [0.0, 0.0, 23.544, 0.0],
        ]
    )
    B = np.array([[0.0], [1.0], [0.0], [-2.0]])
    C = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]])
    Q = np.diag([10.0, 1.0, 50.0, 5.0])
    R = np.array([[1.0]])

    ct = ss_controllability(A, B)
    ob = ss_observability(A, C)
    assert ct["rank"] == 4 and ct["is_controllable"] is True
    assert ob["rank"] == 4 and ob["is_observable"] is True

    # Uncontrollable pair check
    ct_bad = ss_controllability([[1.0, 0.0], [0.0, 2.0]], [[1.0], [0.0]])
    assert ct_bad["rank"] == 1 and ct_bad["is_controllable"] is False

    lqr = lqr_gain(A, B, Q, R)
    assert lqr["is_stable"] is True
    assert lqr["max_real_pole"] < -0.5
    P = np.asarray(lqr["P"], dtype=float)
    # Verify Continuous Algebraic Riccati Equation residual ~ 0
    care_res = A.T @ P + P @ A - P @ B @ np.linalg.inv(R) @ B.T @ P + Q
    assert np.max(np.abs(care_res)) < 1e-8


def test_kalman_filter_1d_pint_units_and_freqz_response() -> None:
    ureg = get_ureg()
    rng = np.random.default_rng(123)
    true_angle = 15.0
    z_noisy = (true_angle + rng.normal(0.0, 1.2, size=80)) * ureg.deg

    kf = kalman_filter_1d(z_noisy, Q_proc=0.01, R_meas=1.44, x0=10.0 * ureg.deg, P0=4.0)
    x_est = kf["x_est"]
    assert str(x_est.units) == "degree"
    # Second half RMSE must be much smaller than raw sensor noise
    raw_rmse = float(np.sqrt(np.mean((z_noisy.magnitude[40:] - true_angle) ** 2)))
    est_rmse = float(np.sqrt(np.mean((x_est.magnitude[40:] - true_angle) ** 2)))
    assert est_rmse < 0.5 * raw_rmse
    assert kf["K_final"] > 0.0 and kf["K_final"] < 0.3

    # 2nd-order Butterworth lowpass filter at fc = 100 Hz, fs = 1000 Hz
    b, a = sp_signal.butter(2, 100.0, btype="low", fs=1000.0)
    fr = freqz_response(b, a, fs=1000.0 * ureg.Hz, n_pts=256)
    freqs = np.asarray(fr["freqs"])
    mags = np.asarray(fr["mag_db"])
    # DC gain ~ 0 dB, cutoff ~ -3 dB, high frequency strongly attenuated
    assert mags[0] == pytest.approx(0.0, abs=0.05)
    idx_fc = int(np.argmin(np.abs(freqs - 100.0)))
    assert mags[idx_fc] == pytest.approx(-3.01, abs=0.35)
    assert mags[-1] < -25.0


def test_official_lqr_pendulum_and_kalman_example_audit_checks_and_exports(tmp_path: pathlib.Path) -> None:
    ex_path = EXAMPLES_DIR / "lqr_pendulum_and_kalman_filter.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    out = evaluate_worksheet(ws)
    for r in out.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, f"Region {r.id} failed: {r.result}"

    checks_rep = extract_design_checks(out)
    assert checks_rep.total_checks >= 2
    assert checks_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A", f"Expected Grade A, got {audit_rep.grade} ({audit_rep.score}): {audit_rep.findings}"
    assert audit_rep.score == 100

    pdf_path = tmp_path / "lqr_kalman.pdf"
    docx_path = tmp_path / "lqr_kalman.docx"
    export_pdf(out, pdf_path)
    export_docx(out, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 2000
    assert docx_path.is_file() and docx_path.stat().st_size > 2000

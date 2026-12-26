"""Wave W32 tests: 2D Truss Modal Analysis (`fem_truss_modal_2d`),
official 3D gantry crane frame example (`examples/fem_frame_3d_gantry_crane.omath.json`),
and Ordinary Kriging / Gaussian Process + Bayesian Expected Improvement (`surrogate_kriging.py`).
"""

from __future__ import annotations

import math
import pathlib

import numpy as np
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_modal_2d import make_fem_modal_2d_builtins
from openmath.engine.surrogate_kriging import (
    bayesian_next_point,
    kriging_fit,
    kriging_predict,
)
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_fem_truss_modal_2d_axial_bar_and_sdof_analytical() -> None:
    """Verify 2D truss modal FEM against exact analytical frequencies (< 1% error):
    1) Fixed-free uniform axial bar: f1 = (1 / (4*L)) * sqrt(E / rho)
    2) Single-DOF spring-mass oscillator: f1 = (1 / (2*pi)) * sqrt((E*A/L) / m_added)
    """
    ureg = get_ureg()
    fm = make_fem_modal_2d_builtins(origin=0)
    modal_fn = fm["fem_truss_modal_2d"]
    first_fn = fm["fem_modal_first_freq"]

    # 1) 10-element fixed-free axial bar (steel)
    L_bar = 4.0
    n_el = 10
    nodes = [[L_bar * i / n_el, 0.0] for i in range(n_el + 1)]
    members = [[i, i + 1] for i in range(n_el)]
    supports = [[0, 1, 1]] + [[i, 0, 1] for i in range(1, n_el + 1)]

    res_cons = modal_fn(
        nodes,
        members,
        210.0 * ureg.GPa,
        10.0 * ureg("cm^2"),
        7850.0 * ureg("kg / m^3"),
        supports,
        3,
        "consistent",
    )
    assert res_cons["kind"] == "fem_truss_modal_2d"
    assert res_cons["n_modes"] == 3
    f1_exact = (1.0 / (4.0 * L_bar)) * math.sqrt(210e9 / 7850.0)
    f2_exact = 3.0 * f1_exact
    assert res_cons["freqs_hz"][0] == pytest.approx(f1_exact, rel=0.005)
    assert res_cons["freqs_hz"][1] == pytest.approx(f2_exact, rel=0.02)
    assert res_cons["periods_s"][0] == pytest.approx(1.0 / res_cons["freqs_hz"][0], rel=1e-9)
    assert first_fn(res_cons).to("Hz").magnitude == pytest.approx(f1_exact, rel=0.005)

    # Consistent mass overestimates slightly, lumped underestimates slightly
    res_lump = modal_fn(
        nodes, members, 210.0 * ureg.GPa, 10.0 * ureg("cm^2"), 7850.0 * ureg("kg / m^3"), supports, 2, "lumped"
    )
    assert res_lump["freqs_hz"][0] == pytest.approx(f1_exact, rel=0.01)
    assert res_lump["freqs_hz"][0] < f1_exact < res_cons["freqs_hz"][0]

    # 2) Pure SDOF spring-mass system (negligible rod mass + concentrated nodal mass 50 kg)
    k_ax = (200e9 * 1e-4) / 2.0  # E*A/L = 1e7 N/m
    m_tip = 50.0  # kg
    f_sdof_exact = (1.0 / (2.0 * math.pi)) * math.sqrt(k_ax / m_tip)
    res_sdof = modal_fn(
        [[0.0, 0.0], [2.0, 0.0]],
        [[0, 1]],
        200.0 * ureg.GPa,
        1.0 * ureg("cm^2"),
        0.0,
        [[0, 1, 1], [1, 0, 1]],
        1,
        "lumped",
        [[1, m_tip * ureg.kg]],
    )
    assert res_sdof["freqs_hz"][0] == pytest.approx(f_sdof_exact, rel=1e-6)


def test_fem_frame_3d_gantry_crane_example_audit_checks_and_exports(tmp_path: pathlib.Path) -> None:
    """Official 3D gantry crane frame example: 0E/0W lint, 3/3 checks PASS, Grade A 100/100, PDF & DOCX."""
    ex_path = EXAMPLES_DIR / "fem_frame_3d_gantry_crane.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    plot_r = next(r for r in ev.regions if r.id == "r_frame3d_plot")
    assert plot_r.result is not None
    assert plot_r.result.plot_grid is not None
    assert plot_r.result.plot_grid["type"] == "truss3d"
    assert plot_r.result.plot_grid["n_nodes"] == 6
    assert plot_r.result.plot_grid["n_members"] == 5
    assert 'data-truss3d-mem="4"' in (plot_r.result.plot_svg or "")

    checks_rep = extract_design_checks(ev)
    assert checks_rep.total_checks >= 3
    assert checks_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A", f"Expected Grade A, got {audit_rep.grade} ({audit_rep.score}): {audit_rep.findings}"
    assert audit_rep.score == 100

    pdf_path = tmp_path / "gantry_crane.pdf"
    docx_path = tmp_path / "gantry_crane.docx"
    export_pdf(ev, pdf_path)
    export_docx(ev, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 5000
    assert docx_path.is_file() and docx_path.stat().st_size > 5000


def test_kriging_surrogate_interpolation_uncertainty_and_bayesian_ei() -> None:
    """Verify RBF Kriging interpolation accuracy, posterior std behavior, and Bayesian EI search."""
    # 1D smooth objective with global minimum at x = 2.0
    X_train = np.array([[0.0], [1.0], [2.4], [3.5], [5.0]])
    y_train = (X_train[:, 0] - 2.0) ** 2 + 0.5 * np.sin(X_train[:, 0])

    model = kriging_fit(X_train, y_train, length_scale=1.2, noise=1e-8)
    assert model["kind"] == "kriging_model"

    # At training points: mean matches y_train closely, std ~ 0
    pred_tr = kriging_predict(model, X_train)
    assert np.allclose(pred_tr["mean"], y_train, atol=1e-4)
    assert max(pred_tr["std"]) < 1e-2

    # Away from training points (x = 4.25 vs x = 1.0): uncertainty is strictly larger
    pred_far = kriging_predict(model, [[1.0], [4.25]])
    assert pred_far["std"][1] > pred_far["std"][0] + 0.05

    # Bayesian EI (min mode) should propose a candidate near the minimum basin [1.2 .. 2.3]
    X_cand = np.linspace(0.0, 5.0, 101).reshape(-1, 1)
    nxt_min = bayesian_next_point(model, X_cand, mode="min")
    assert nxt_min["kind"] == "bayesian_next_point"
    assert nxt_min["ei"] > 0.0
    assert 1.1 <= nxt_min["x_next"][0] <= 2.4

    # Bayesian EI (max mode) should propose a candidate near the high-value right edge x > 4.0
    nxt_max = bayesian_next_point(model, X_cand, mode="max")
    assert nxt_max["ei"] >= 0.0
    assert nxt_max["x_next"][0] >= 4.0

    # 2D Kriging check
    X2 = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0], [0.5, 0.5]])
    y2 = np.array([1.0, 0.5, 0.5, 1.0, 0.0])
    m2 = kriging_fit(X2, y2, length_scale=[0.8, 0.8], noise=1e-6)
    p2 = kriging_predict(m2, [[0.5, 0.5], [0.25, 0.25]])
    assert p2["mean"][0] == pytest.approx(0.0, abs=1e-3)
    assert p2["std"][1] > p2["std"][0]


def test_w32_worksheet_integration_modal_and_kriging() -> None:
    """Verify worksheet evaluation of fem_truss_modal_2d and Kriging / Bayesian search."""
    ws = Worksheet(
        title="W32 Modal and Kriging",
        regions=[
            Region(id="r1", kind="math", y=15, expression="nodes := [[0, 0], [3, 0], [1.5, 2.0]]", operator="define"),
            Region(id="r2", kind="math", y=30, expression="mems := [[0, 1], [0, 2], [1, 2]]", operator="define"),
            Region(id="r3", kind="math", y=45, expression="sup := [[0, 1, 1], [1, 0, 1]]", operator="define"),
            Region(
                id="r4",
                kind="math",
                y=60,
                expression="mres := fem_truss_modal_2d(nodes, mems, 210 GPa, 12 cm^2, 7850 kg/m^3, sup, 2)",
                operator="define",
            ),
            Region(id="r5", kind="math", y=75, expression="f1 := fem_modal_first_freq(mres)", operator="define_eval", result_unit="Hz"),
            Region(id="r6", kind="math", y=95, expression="X_tr := [[0], [1], [2], [3], [4]]", operator="define"),
            Region(id="r7", kind="math", y=110, expression="y_tr := [4, 1, 0.2, 1.1, 4.2]", operator="define"),
            Region(id="r8", kind="math", y=125, expression="km := kriging_fit(X_tr, y_tr, 1.0, 1e-6)", operator="define"),
            Region(id="r9", kind="math", y=140, expression="kp := kriging_predict(km, [[1.8], [2.2]])", operator="define"),
            Region(id="r10", kind="math", y=155, expression="bn := bayesian_next_point(km, [[0.5], [1.6], [2.1], [3.5]], \"min\")", operator="define"),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"
    r5 = next(r for r in ev.regions if r.id == "r5")
    assert float(r5.result.value) > 50.0

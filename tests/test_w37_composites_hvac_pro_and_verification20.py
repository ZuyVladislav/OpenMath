"""Tests for W37: Composites (CLT), heat pump COP, control valve Kv/Cv, 20-case Verification Book & CFRP example."""

from __future__ import annotations

import math
import pathlib

import numpy as np
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.handbook_gen import collect_handbook_sections
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.standards.composites_hvac_pro import (
    clt_laminate_analysis,
    heat_pump_cop,
    valve_kv_cv,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_clt_laminate_analysis_quasi_isotropic_and_tsai_hill():
    # Quasi-isotropic CFRP [0/45/-45/90]_s: Ex_eff == Ey_eff strictly and B == 0
    ex = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "Ex_eff").to("GPa").magnitude
    ey = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "Ey_eff").to("GPa").magnitude
    gxy = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "Gxy_eff").to("GPa").magnitude
    nu = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "nu_xy_eff")
    h_mm = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "thickness").to("mm").magnitude
    a_mat = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "A")
    b_mat = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "B")
    d_mat = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "D")
    fi = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "tsai_hill_fi")
    sf = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "safety_factor")
    s1 = clt_laminate_analysis(135, 10, 5, 0.3, "[0/45/-45/90]_s", 0.125, 150, 25, 0, "sigma1_max").to("MPa").magnitude

    assert ex == pytest.approx(ey, rel=1e-6)
    # Isotropic relation G = E / (2*(1 + nu)) holds for quasi-isotropic laminates
    assert gxy == pytest.approx(ex / (2.0 * (1.0 + nu)), rel=1e-4)
    assert h_mm == pytest.approx(1.0, rel=1e-6)
    assert a_mat.shape == (3, 3) and d_mat.shape == (3, 3)
    assert np.allclose(b_mat, 0.0, atol=1e-6)
    assert 0.0 < fi < 1.0
    assert sf == pytest.approx(1.0 / math.sqrt(fi), rel=1e-4)
    assert sf > 1.5 and s1 > 100.0

    # Explicit numeric list matches string notation
    ex_list = clt_laminate_analysis(
        135, 10, 5, 0.3, [0, 45, -45, 90, 90, -45, 45, 0], 0.125, 0, 0, 0, "Ex_eff"
    ).to("GPa").magnitude
    assert ex_list == pytest.approx(ex, rel=1e-6)

    # Unsymmetric [0/90] laminate must have non-zero coupling matrix B
    b_unsym = clt_laminate_analysis(135, 10, 5, 0.3, [0, 90], 0.25, 0, 0, 0, "B")
    assert np.max(np.abs(b_unsym)) > 1e3


def test_heat_pump_cop_and_valve_kv_cv_with_pint():
    # Heat pump: T_evap=0 C (273.15 K), T_cond=55 C (328.15 K), eta_carnot=0.52, Q_heat=12 kW
    cop_c = heat_pump_cop(0, 55, 0.52, 12, "COP_carnot")
    cop_r = heat_pump_cop(0, 55, 0.52, 12, "COP_real")
    p_comp = heat_pump_cop(0, 55, 0.52, 12, "P_comp").to("kW").magnitude
    q_evap = heat_pump_cop(0, 55, 0.52, 12, "Q_evap").to("kW").magnitude
    eer = heat_pump_cop(0, 55, 0.52, 12, "EER")

    assert cop_c == pytest.approx(328.15 / 55.0, rel=1e-4)
    assert cop_r == pytest.approx(0.52 * cop_c, rel=1e-4)
    assert p_comp == pytest.approx(12.0 / cop_r, rel=1e-4)
    assert q_evap == pytest.approx(12.0 - p_comp, rel=1e-4)
    assert eer == pytest.approx(cop_r - 1.0, rel=1e-4)

    # Control valve Kv/Cv: Q=10 m^3/h, dP=1 bar, rho=1000 kg/m^3 -> Kv=10, Cv=11.561
    kv = valve_kv_cv(10, 1, 1000, "Kv")
    cv = valve_kv_cv(10, 1, 1000, "Cv")
    assert kv == pytest.approx(10.0, rel=1e-5)
    assert cv == pytest.approx(11.561, rel=1e-4)

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("Composites and HVAC Pro")
        .define_eval("cop_hp := тепловой_насос(273.15 K, 328.15 K, 0.52, 12 kW, 'COP_real')")
        .define_eval("kv_v := клапан_kv(10 m^3/hr, 100 kPa, 1000 kg/m^3, 'Kv')")
        .define_eval("ex_c := композит_clt(135 GPa, 10 GPa, 5 GPa, 0.3, '[0/45/-45/90]_s', 0.125 mm, 0, 0, 0, 'Ex_eff')", unit="GPa")
        .evaluate()
    )
    assert s["cop_hp"] == pytest.approx(cop_r, rel=1e-4)
    assert s["kv_v"] == pytest.approx(10.0, rel=1e-4)
    assert s["ex_c"] == pytest.approx(52.5, rel=0.05)


def test_verification_book_20_cases_and_32_handbook_domains():
    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 20
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 0.05

    ids = {c.id for c in rep.cases}
    assert "VB-19" in ids and "VB-20" in ids
    vb20 = next(c for c in rep.cases if c.id == "VB-20")
    assert vb20.passed and vb20.rel_error_pct < 0.01

    vb_doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-19" in vb_doc and "VB-20" in vb_doc and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_doc

    sections = collect_handbook_sections()
    assert len(sections) >= 32
    mods = {s["module"] for s in sections}
    assert "openmath.standards.composites_hvac_pro" in mods


def test_cfrp_composite_wing_spar_example_grade_a():
    fpath = EXAMPLES_DIR / "cfrp_composite_wing_spar.omath.json"
    assert fpath.is_file()
    ws = evaluate_worksheet(Sheet.from_file(fpath).worksheet)

    for r in ws.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, (
                f"Region {r.id} ({r.expression}) failed: {r.result.error if r.result else 'no result'}"
            )

    plots = [r for r in ws.regions if r.kind == "plot"]
    assert len(plots) == 1 and plots[0].result is not None and plots[0].result.plot_svg

    lint_rep = lint_worksheet(ws, source=fpath.name, strict=True)
    assert lint_rep.ok, f"Strict lint issues: {lint_rep.issues}"

    chk_rep = extract_design_checks(ws, auto_evaluate=False)
    assert chk_rep.total_checks >= 2 and chk_rep.ok, f"Design checks failed: {chk_rep.checks}"

    aud_rep = audit_worksheet(ws)
    assert aud_rep.ok is True and aud_rep.grade == "A" and aud_rep.score >= 95

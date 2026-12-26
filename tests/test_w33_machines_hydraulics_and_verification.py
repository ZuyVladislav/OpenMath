"""Tests for W33: Machine elements/hydraulics, 15-case Engineering Verification Book, and aerospace ISA/orbital example."""

from __future__ import annotations

import json
import pathlib

import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.standards.machines_hydraulics import (
    hydraulic_cylinder_calc,
    shaft_critical_rpm,
    shaft_equivalent_diameter,
    spline_gost1139_bearing,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_machines_shaft_spline_and_hydraulic_cylinder():
    # Combined bending M=400 N*m, T=300 N*m, sigma_allow=100 MPa -> Tresca > von Mises
    d_vm = shaft_equivalent_diameter(400, 300, 100, "von_mises").to("mm").magnitude
    d_tr = shaft_equivalent_diameter(400, 300, 100, "tresca").to("mm").magnitude
    assert 35.0 < d_vm < d_tr < 45.0

    # Critical speed of 40 mm, 0.8 m steel shaft -> ~7600 rpm
    n_cr = shaft_critical_rpm(0.04, 0.8).to("rpm").magnitude
    assert 7000.0 < n_cr < 8500.0

    # GOST 1139 spline 8x36x42, l=50 mm, T=450 N*m
    sig_cm = spline_gost1139_bearing(450, 36, 42, 8, 50).to("MPa").magnitude
    assert 20.0 < sig_cm < 60.0

    # Hydraulic cylinder: P=16 MPa, D=80 mm, d=45 mm, stroke=500 mm, flow=30 L/min
    f_push = hydraulic_cylinder_calc(16, 80, 45, 500, 30, "F_push").to("kN").magnitude
    f_pull = hydraulic_cylinder_calc(16, 80, 45, 500, 30, "F_pull").to("kN").magnitude
    v_ext = hydraulic_cylinder_calc(16, 80, 45, 500, 30, "v_extend").to("m / s").magnitude
    v_ret = hydraulic_cylinder_calc(16, 80, 45, 500, 30, "v_retract").to("m / s").magnitude
    p_cr = hydraulic_cylinder_calc(16, 80, 45, 500, 30, "P_cr_buckling").to("kN").magnitude
    sf = hydraulic_cylinder_calc(16, 80, 45, 500, 30, "safety_buckling")

    assert f_push == pytest.approx(80.4248, rel=1e-3)
    assert f_pull == pytest.approx(54.9779, rel=1e-3)
    assert v_ret > v_ext > 0.05
    assert p_cr > f_push * 5.0 and sf > 5.0

    # Engine invocation with Pint units
    s = (
        Sheet("Hydraulic Drive")
        .define_eval("d_s := shaft_equivalent_diameter(400 N*m, 300 N*m, 100 MPa, 'von_mises')", unit="mm")
        .define_eval("F_p := hydraulic_cylinder_calc(16 MPa, 80 mm, 45 mm, 500 mm, 30 L/min, 'F_push')", unit="kN")
        .evaluate()
    )
    assert s["d_s"] == pytest.approx(d_vm, rel=1e-3)
    assert s["F_p"] == pytest.approx(f_push, rel=1e-3)


def test_verification_book_15_benchmarks_cli_and_doc(capsys):
    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 15
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 1.0

    # CLI `openmath verify-benchmarks --json`
    assert cli_main(["verify-benchmarks", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True and payload["passed_cases"] == payload["total_cases"]

    # Committed docs/VERIFICATION_BOOK.md exists and lists all benchmark cases cleanly
    vb_doc = REPO_ROOT / "docs" / "VERIFICATION_BOOK.md"
    assert vb_doc.is_file(), "Missing docs/VERIFICATION_BOOK.md"
    txt = vb_doc.read_text(encoding="utf-8")
    assert "VB-01" in txt and "VB-15" in txt and f"{rep.total_cases}/{rep.total_cases} PASSED" in txt


def test_aerospace_isa_and_orbital_mission_example():
    fpath = EXAMPLES_DIR / "aerospace_isa_and_orbital_mission.omath.json"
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
    assert aud_rep.ok is True and aud_rep.grade == "A" and aud_rep.score >= 90

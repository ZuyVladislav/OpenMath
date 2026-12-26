"""Tests for W29: `openmath doctor` (CLI & GET /api/doctor), heat exchangers library, and 20th official example."""

from __future__ import annotations

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.checks import extract_design_checks
from openmath.cli import main as cli_main
from openmath.doctor import format_doctor_text, run_doctor
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.heat_exchangers import (
    hx_area_required,
    hx_ntu_effectiveness,
    hx_overall_U,
    lmtd_counterflow,
    lmtd_parallel,
    nusselt_pipe_turbulent,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
client = TestClient(app)


def test_doctor_function_cli_and_rest_api(capsys):
    rep = run_doctor()
    assert rep.ok is True
    assert rep.engine_selftest_ok is True
    assert rep.engine_selftest_ms >= 0.0
    assert rep.examples_count >= 20
    assert rep.packages["numpy"] != "not-installed"
    assert rep.packages["pint"] != "not-installed"
    assert rep.cad_bridges["stl_export"] is True
    assert rep.cad_bridges["freecad_headless_fcstd"] is True
    assert "OpenMath Doctor [OK]" in format_doctor_text(rep)

    # CLI `openmath doctor --json`
    assert cli_main(["doctor", "--json"]) == 0
    cli_payload = json.loads(capsys.readouterr().out)
    assert cli_payload["ok"] is True
    assert cli_payload["engine_selftest_ok"] is True

    # REST `GET /api/doctor`
    resp = client.get("/api/doctor")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["examples_count"] >= 20


def test_heat_exchangers_lmtd_ntu_nusselt_and_area():
    # Counterflow: dT1 = 85 - 45 = 40, dT2 = 55 - 20 = 35 => LMTD ~ 37.444 K
    dt_cf = lmtd_counterflow(85, 55, 20, 45)
    assert dt_cf.to("K").magnitude == pytest.approx(37.4443, rel=1e-3)
    # Equal end differences (degenerate log -> exact average)
    assert lmtd_counterflow(80, 50, 20, 50).to("K").magnitude == pytest.approx(30.0, rel=1e-6)

    # Parallel flow: dT1 = 85 - 20 = 65, dT2 = 55 - 45 = 10 => LMTD ~ 29.388 K
    dt_pf = lmtd_parallel(85, 55, 20, 45)
    assert dt_pf.to("K").magnitude == pytest.approx(29.3879, rel=1e-3)
    assert dt_cf.magnitude > dt_pf.magnitude

    # Effectiveness-NTU correlations (counterflow > shell_tube > parallel at same NTU, Cr)
    eps_cf = hx_ntu_effectiveness(1.5, 0.8, "counterflow")
    eps_st = hx_ntu_effectiveness(1.5, 0.8, "shell_tube_1_2")
    eps_pf = hx_ntu_effectiveness(1.5, 0.8, "parallel")
    eps_cr = hx_ntu_effectiveness(1.5, 0.8, "crossflow_unmixed")
    assert 0.5 < eps_pf < eps_st < eps_cf < 0.8
    assert 0.5 < eps_cr < eps_cf
    # Special cases Cr=0 and Cr=1
    assert hx_ntu_effectiveness(1.0, 0.0, "counterflow") == pytest.approx(1.0 - 2.718281828 ** (-1), rel=1e-4)
    assert hx_ntu_effectiveness(2.0, 1.0, "counterflow") == pytest.approx(2.0 / 3.0, rel=1e-4)

    # Nusselt (Dittus-Boelter & Gnielinski)
    nu_db_heat = nusselt_pipe_turbulent(50000, 3.0, heating=True)
    nu_db_cool = nusselt_pipe_turbulent(50000, 3.0, heating=False)
    nu_gn = nusselt_pipe_turbulent(50000, 3.0, heating=True, method="gnielinski")
    assert nu_db_heat > nu_db_cool > 150.0
    assert 150.0 < nu_gn < 300.0

    # Overall U & required area via engine with Pint units
    s = (
        Sheet("HX Engine Check")
        .define_eval("U := hx_overall_U(4500 W/(m^2*K), 3000 W/(m^2*K), 2 mm, 16 W/(m*K), 0.0001, 0.0001)", unit="W/(m^2*K)")
        .define_eval("dT := lmtd_counterflow(85, 55, 20, 45)", unit="K")
        .define_eval("A := hx_area_required(300 kW, U, dT, 0.92)", unit="m^2")
        .evaluate()
    )
    assert 1000.0 < s["U"] < 1400.0
    assert 5.0 < s["A"] < 10.0


def test_example20_shell_tube_heat_exchanger_and_20_official_examples():
    all_examples = sorted(EXAMPLES_DIR.glob("*.omath.json"))
    assert len(all_examples) >= 20

    fpath = EXAMPLES_DIR / "shell_tube_heat_exchanger.omath.json"
    assert fpath.is_file()
    ws = evaluate_worksheet(Sheet.from_file(fpath).worksheet)

    for r in ws.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, (
                f"Region {r.id} ({r.expression}) failed: {r.result.error if r.result else 'no result'}"
            )

    plots = [r for r in ws.regions if r.kind == "plot"]
    assert len(plots) == 1
    assert plots[0].result is not None and plots[0].result.plot_svg
    assert len(plots[0].plot_exprs) == 2

    lint_rep = lint_worksheet(ws, source=fpath.name, strict=True)
    assert lint_rep.ok, f"Strict lint issues: {lint_rep.issues}"

    chk_rep = extract_design_checks(ws, auto_evaluate=False)
    assert chk_rep.total_checks >= 2
    assert chk_rep.ok, f"Design checks failed: {chk_rep.checks}"

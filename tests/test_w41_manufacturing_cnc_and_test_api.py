"""Tests for W41: Manufacturing CNC (milling, turning, sheet-metal bending), POST /api/test/run, MCP 18 tools, official test suite & 26-case Verification Book."""

from __future__ import annotations

import math
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.handbook_gen import collect_handbook_sections
from openmath.mcp_server import TOOLS_SPEC, dispatch_tool_call
from openmath.sdk import Sheet
from openmath.server import app
from openmath.sheet_tester import run_sheet_tests
from openmath.standards.manufacturing_cnc import (
    cnc_milling_params,
    cnc_turning_params,
    sheet_metal_bending,
)
from openmath.verification import run_verification_benchmarks

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
client = TestClient(app)


def test_manufacturing_cnc_milling_turning_and_sheet_bending():
    # CNC milling: D=20 mm, z=4, Vc=150 m/min, fz=0.1 mm, ap=3 mm, ae=10 mm, kc=1800 MPa, eta=0.80
    n_rpm = cnc_milling_params(20, 4, 150, 0.1, 3, 10, 1800, 0.80, "n_rpm").to("rpm").magnitude
    vf = cnc_milling_params(20, 4, 150, 0.1, 3, 10, 1800, 0.80, "Vf").to("mm / minute").magnitude
    mrr = cnc_milling_params(20, 4, 150, 0.1, 3, 10, 1800, 0.80, "MRR").to("cm**3 / minute").magnitude
    fc = cnc_milling_params(20, 4, 150, 0.1, 3, 10, 1800, 0.80, "Fc").to("N").magnitude
    p_cut = cnc_milling_params(20, 4, 150, 0.1, 3, 10, 1800, 0.80, "P_cut").to("kW").magnitude
    t_sp = cnc_milling_params(20, 4, 150, 0.1, 3, 10, 1800, 0.80, "T_spindle").to("N * m").magnitude

    exp_n = 1000.0 * 150.0 / (math.pi * 20.0)
    exp_vf = 0.1 * 4.0 * exp_n
    exp_mrr = 3.0 * 10.0 * exp_vf / 1000.0
    exp_p = (exp_mrr * 1800.0) / (60000.0 * 0.80)
    assert n_rpm == pytest.approx(exp_n, rel=1e-4)
    assert vf == pytest.approx(exp_vf, rel=1e-4)
    assert mrr == pytest.approx(exp_mrr, rel=1e-4)
    assert p_cut == pytest.approx(exp_p, rel=1e-4)
    assert fc > 300.0 and t_sp == pytest.approx(fc * 0.010, rel=1e-3)

    # CNC turning: D=60 mm, Vc=180 m/min, f=0.2 mm/rev, ap=2 mm, kc=1800 MPa, eta=0.80, r_nose=0.8 mm
    t_n = cnc_turning_params(60, 180, 0.2, 2.0, 1800, 0.80, 0.8, "n_rpm").to("rpm").magnitude
    t_mrr = cnc_turning_params(60, 180, 0.2, 2.0, 1800, 0.80, 0.8, "MRR").to("cm**3 / minute").magnitude
    t_fc = cnc_turning_params(60, 180, 0.2, 2.0, 1800, 0.80, 0.8, "Fc").to("N").magnitude
    t_p = cnc_turning_params(60, 180, 0.2, 2.0, 1800, 0.80, 0.8, "P_cut").to("kW").magnitude
    t_ra = cnc_turning_params(60, 180, 0.2, 2.0, 1800, 0.80, 0.8, "Ra_um").to("um").magnitude
    assert t_n == pytest.approx(1000.0 * 180.0 / (math.pi * 60.0), rel=1e-4)
    assert t_mrr == pytest.approx(72.0, rel=1e-4)
    assert t_fc == pytest.approx(720.0, rel=1e-4)
    assert t_p == pytest.approx(720.0 * 180.0 / (60000.0 * 0.80), rel=1e-4)
    assert t_ra == pytest.approx(1.5625, rel=1e-4)

    # Sheet-metal bending: t=2 mm, R=3 mm, 90 deg, L=1000 mm, Rm=400 MPa, auto V_die=16 mm, K=0.40
    v_die = sheet_metal_bending(2, 3, 90, 1000, 400, 0, 0.40, "V_die").to("mm").magnitude
    ba = sheet_metal_bending(2, 3, 90, 1000, 400, 0, 0.40, "BA").to("mm").magnitude
    bd = sheet_metal_bending(2, 3, 90, 1000, 400, 0, 0.40, "BD").to("mm").magnitude
    f_b = sheet_metal_bending(2, 3, 90, 1000, 400, 0, 0.40, "F_bend").to("kN").magnitude
    assert v_die == pytest.approx(16.0, rel=1e-5)
    assert ba == pytest.approx((math.pi / 2.0) * 3.8, rel=1e-4)
    assert bd == pytest.approx(10.0 - ba, rel=1e-4)
    assert f_b == pytest.approx(133.0, rel=1e-4)

    # Engine invocation with Pint units & RU aliases
    s = (
        Sheet("CNC Manufacturing")
        .define_eval("pm := чпу_фрезерование(20 mm, 4, 150 m/min, 0.1 mm, 3 mm, 10 mm, 1800 MPa, 0.80, 'P_cut')", unit="kW")
        .define_eval("ra := чпу_точение(60 mm, 180 m/min, 0.2 mm, 2 mm, 1800 MPa, 0.80, 0.8 mm, 'Ra_um')", unit="um")
        .define_eval("fb := гибка_листа(2 mm, 3 mm, 90 deg, 1 m, 400 MPa, 0, 0.40, 'F_bend')", unit="kN")
        .evaluate()
    )
    assert s["pm"] == pytest.approx(p_cut, rel=1e-4)
    assert s["ra"] == pytest.approx(1.5625, rel=1e-4)
    assert s["fb"] == pytest.approx(133.0, rel=1e-4)


def test_official_suite_rest_api_and_mcp_18_tools(tmp_path: pathlib.Path):
    suite_path = EXAMPLES_DIR / "official_suite.omath.test.json"
    assert suite_path.is_file()

    # Local runner on official suite (>= 6 examples)
    rep = run_sheet_tests([suite_path])
    assert rep.ok is True
    assert rep.total_cases >= 6 and rep.passed_cases == rep.total_cases and rep.failed_assertions == 0

    # REST POST /api/test/run (default official suite + inline case)
    r_def = client.post("/api/test/run", json={})
    assert r_def.status_code == 200
    body = r_def.json()
    assert body["ok"] is True and body["total_cases"] >= 6 and body["passed_cases"] == body["total_cases"]

    r_inl = client.post(
        "/api/test/run",
        json={
            "cases": [
                {
                    "name": "Inline EV Battery Check",
                    "sheet": "ev_battery_pack_and_cooling.omath.json",
                    "assertions": [{"var": "E_pack", "expected": 1.008, "unit": "kWh", "rel_tol": 1e-3}],
                }
            ]
        },
    )
    assert r_inl.status_code == 200 and r_inl.json()["ok"] is True

    # MCP server has >= 18 tools including run_sheet_tests
    assert len(TOOLS_SPEC) >= 18
    assert "run_sheet_tests" in {t["name"] for t in TOOLS_SPEC}

    junit_out = tmp_path / "mcp_junit.xml"
    mcp_res = dispatch_tool_call("run_sheet_tests", {"paths": [str(suite_path)], "junit_xml": str(junit_out)})
    assert mcp_res["ok"] is True and mcp_res["passed_cases"] == mcp_res["total_cases"] and junit_out.is_file()


def test_verification_book_26_cases_and_36_handbook_domains():
    rep = run_verification_benchmarks()
    assert rep.ok is True
    assert rep.total_cases >= 26
    assert rep.passed_cases == rep.total_cases
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct < 0.05

    ids = {c.id for c in rep.cases}
    assert "VB-25" in ids and "VB-26" in ids

    vb_doc = (REPO_ROOT / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert "VB-25" in vb_doc and "VB-26" in vb_doc and f"{rep.total_cases}/{rep.total_cases} PASSED" in vb_doc

    sections = collect_handbook_sections()
    assert len(sections) >= 36
    total_fns = sum(len(s["functions"]) for s in sections)
    assert total_fns >= 180
    mods = {s["module"] for s in sections}
    assert "openmath.standards.manufacturing_cnc" in mods

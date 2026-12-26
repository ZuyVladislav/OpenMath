"""Tests for W32: Saturated steam (IAPWS-IF97), ISA atmosphere, aero/orbital mechanics, STEP/templates REST API, and hybrid microgrid example."""

from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.steam_aero import (
    aero_lift_drag,
    isa_atmosphere,
    mach_number,
    orbital_period,
    orbital_velocity,
    steam_sat_density,
    steam_sat_enthalpy,
    steam_sat_pressure,
    steam_sat_temp,
    tsiolkovsky_dv,
)

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"
client = TestClient(app)


def test_saturated_steam_iapws_if97():
    # At 100 C: P_sat ~ 0.1014 MPa, h_f ~ 419.2, h_g ~ 2675.6, h_fg ~ 2256.4 kJ/kg
    p100 = steam_sat_pressure(100.0).to("MPa").magnitude
    assert p100 == pytest.approx(0.10142, rel=1e-3)
    assert steam_sat_temp(p100).to("degC").magnitude == pytest.approx(100.0, abs=0.1)

    # Round-trip at 200 C (~1.5549 MPa)
    p200 = steam_sat_pressure(200.0).to("MPa").magnitude
    assert p200 == pytest.approx(1.5549, rel=1e-3)
    assert steam_sat_temp(1.5549).to("degC").magnitude == pytest.approx(200.0, abs=0.2)

    hf = steam_sat_enthalpy(100.0, "h_f").to("kJ / kg").magnitude
    hg = steam_sat_enthalpy(100.0, "h_g").to("kJ / kg").magnitude
    hfg = steam_sat_enthalpy(100.0, "h_fg").to("kJ / kg").magnitude
    assert hf == pytest.approx(419.17, rel=1e-3)
    assert hg == pytest.approx(2675.6, rel=1e-3)
    assert hfg == pytest.approx(hg - hf, rel=1e-4)

    assert steam_sat_density(100.0, "rho_f").to("kg / m**3").magnitude == pytest.approx(958.4, rel=1e-3)
    assert steam_sat_density(100.0, "rho_g").to("kg / m**3").magnitude == pytest.approx(0.598, rel=1e-2)


def test_isa_atmosphere_aero_and_orbital_mechanics():
    # Sea level ISA
    assert isa_atmosphere(0, "T").to("K").magnitude == pytest.approx(288.15, rel=1e-4)
    assert isa_atmosphere(0, "P").to("Pa").magnitude == pytest.approx(101325.0, rel=1e-4)
    assert isa_atmosphere(0, "rho").to("kg / m**3").magnitude == pytest.approx(1.225, rel=1e-3)
    assert isa_atmosphere(0, "a").to("m / s").magnitude == pytest.approx(340.29, rel=1e-3)
    assert isa_atmosphere(0, "mu").to("Pa * s").magnitude == pytest.approx(1.789e-5, rel=1e-2)

    # Tropopause 11 km (T = 216.65 K, P ~ 22632 Pa) & 30 km stratosphere
    assert isa_atmosphere(11000, "T").to("K").magnitude == pytest.approx(216.65, rel=1e-3)
    assert isa_atmosphere(11000, "P").to("Pa").magnitude == pytest.approx(22632.0, rel=1e-2)
    assert isa_atmosphere(30000, "P").to("Pa").magnitude < 1300.0

    # Aerodynamics & Mach
    lift = aero_lift_drag(1.225, 100.0, 20.0, 0.8, 0.05, "L").to("N").magnitude
    drag = aero_lift_drag(1.225, 100.0, 20.0, 0.8, 0.05, "D").to("N").magnitude
    assert lift == pytest.approx(0.5 * 1.225 * 10000 * 20 * 0.8, rel=1e-4)
    assert aero_lift_drag(1.225, 100.0, 20.0, 0.8, 0.05, "LD") == pytest.approx(16.0)
    assert drag > 0
    assert mach_number(340.294, 288.15) == pytest.approx(1.0, rel=1e-3)

    # Rocketry & ISS LEO (~400 km: v ~ 7.67 km/s, T ~ 92.6 min)
    dv = tsiolkovsky_dv(320, 10000, 2500).to("m / s").magnitude
    assert dv == pytest.approx(320 * 9.80665 * 1.38629436, rel=1e-3)
    assert orbital_velocity(400).to("km / s").magnitude == pytest.approx(7.67, rel=0.01)
    assert orbital_period(400).to("min").magnitude == pytest.approx(92.5, rel=0.02)

    # Engine invocation with Pint units
    s = (
        Sheet("Aero Pint Test")
        .define_eval("v_iss := orbital_velocity(400 km)", unit="km/s")
        .define_eval("rho_10 := isa_atmosphere(10 km, 'rho')", unit="kg/m^3")
        .evaluate()
    )
    assert s["v_iss"] == pytest.approx(7.67, rel=0.01)
    assert 0.35 < s["rho_10"] < 0.45


def test_cad_step_macro_and_templates_rest_endpoints():
    # POST /api/cad/export/step-macro (file & json modes)
    r_file = client.post(
        "/api/cad/export/step-macro",
        json={"kind": "shaft", "params": {"d_shaft": 45.0, "L_total": 300.0}, "response_format": "file"},
    )
    assert r_file.status_code == 200
    assert "exportStep" in r_file.text or "STEP" in r_file.text
    assert ".FCMacro" in r_file.headers.get("content-disposition", "")

    r_json = client.post(
        "/api/cad/export/step-macro",
        json={"kind": "flange", "params": {"D_outer": 220.0}, "response_format": "json"},
    )
    assert r_json.status_code == 200
    assert r_json.json()["kind"] == "flange"
    assert "macro_text" in r_json.json()

    # GET /api/templates & POST /api/templates/{name}
    r_list = client.get("/api/templates")
    assert r_list.status_code == 200
    tpl_names = {t["name"] for t in r_list.json()}
    assert len(tpl_names) >= 8
    assert {"fem", "control", "thermal", "optimization"} <= tpl_names

    r_create = client.post("/api/templates/thermal", json={"title": "Custom HX", "author": "Иванов И.И."})
    assert r_create.status_code == 200
    ws_data = r_create.json()
    assert ws_data["title"] == "Custom HX"
    assert any(r.get("alias") == "A_req" and r["result"]["ok"] for r in ws_data["regions"])

    assert client.post("/api/templates/does-not-exist").status_code == 404


def test_pv_wind_hybrid_microgrid_example_lint_checks_and_audit():
    fpath = EXAMPLES_DIR / "pv_wind_hybrid_microgrid.omath.json"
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

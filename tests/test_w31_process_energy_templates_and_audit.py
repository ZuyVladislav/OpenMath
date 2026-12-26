"""Tests for W31: Process/Energy engineering standards, 8 scaffold templates, and `openmath audit` (CLI & POST /api/audit)."""

from __future__ import annotations

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.audit_sheet import audit_worksheet, format_audit_text
from openmath.cli import main as cli_main
from openmath.linter import lint_worksheet
from openmath.scaffold import SCAFFOLD_CATALOG, list_scaffold_templates, scaffold_project
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.process_energy import (
    arrhenius_rate,
    corrosion_allowance,
    energy_co2_savings,
    eos_peng_robinson,
    ph_henderson,
    pv_array_output,
    wind_turbine_power,
)

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"
client = TestClient(app)


def test_process_engineering_eos_kinetics_ph_and_corrosion():
    # Methane (Tc=190.56 K, Pc=4.599 MPa, omega=0.0115) at 300 K, 5 MPa -> Z ~ 0.916
    z_ch4 = eos_peng_robinson(300.0, 5e6, 190.56, 4.599e6, 0.0115, prop="Z")
    vm_ch4 = eos_peng_robinson(300.0, 5e6, 190.56, 4.599e6, 0.0115, prop="V_m")
    assert 0.88 < z_ch4 < 0.95
    assert 0.00040 < vm_ch4.to("m**3 / mol").magnitude < 0.00052

    # Arrhenius rate at T=300 K vs T=350 K (higher T -> strictly faster)
    k300 = arrhenius_rate(1e10, 60000.0, 300.0)
    k350 = arrhenius_rate(1e10, 60000.0, 350.0)
    assert k350 > k300 * 10.0

    # Henderson-Hasselbalch buffer: equal concentrations -> pH == pKa
    assert ph_henderson(4.76, 0.1, 0.1) == pytest.approx(4.76, rel=1e-6)
    assert ph_henderson(4.76, 0.2, 0.1) == pytest.approx(5.061, rel=1e-3)

    # Corrosion allowance
    assert corrosion_allowance(0.15, 20).to("mm").magnitude == pytest.approx(3.0)
    assert corrosion_allowance(0.02, 10, min_allow_mm=1.5).to("mm").magnitude == pytest.approx(1.5)


def test_renewable_energy_pv_wind_and_co2():
    # 50 m^2 PV at 1000 W/m^2, eta=0.21, 25 C -> 10.5 kW; hotter 45 C -> ~9.765 kW
    p_stc = pv_array_output(50, 1000, 0.21, 25, -0.35).to("kW").magnitude
    p_hot = pv_array_output(50, 1000, 0.21, 45, -0.35).to("kW").magnitude
    assert p_stc == pytest.approx(10.5, rel=1e-4)
    assert p_hot == pytest.approx(10.5 * (1.0 - 0.07), rel=1e-4)

    # 80 m wind turbine at 10 m/s, Cp=0.42 -> ~1293 kW
    p_wind = wind_turbine_power(80, 10, 0.42, 1.225).to("kW").magnitude
    assert 1250.0 < p_wind < 1350.0
    with pytest.raises(ValueError, match="Betz"):
        wind_turbine_power(80, 10, Cp=0.70)

    # CO2 savings: 100,000 kWh * 0.45 kg/kWh = 45 tonnes
    co2 = energy_co2_savings(100_000, 0.45).to("tonne").magnitude
    assert co2 == pytest.approx(45.0, rel=1e-5)

    # Engine invocation with Pint units
    s = (
        Sheet("Energy Pint Test")
        .define_eval("P_pv := pv_array_output(50 m^2, 1000 W/m^2, 0.21, 25, -0.35)", unit="kW")
        .define_eval("P_wt := wind_turbine_power(80 m, 10 m/s, 0.42, 1.225 kg/m^3)", unit="kW")
        .evaluate()
    )
    assert s["P_pv"] == pytest.approx(10.5, rel=1e-4)
    assert 1250.0 < s["P_wt"] < 1350.0


def test_scaffold_8_templates_strict_lint_clean(tmp_path: pathlib.Path):
    templates = list_scaffold_templates()
    names = {t["name"] for t in templates}
    assert len(SCAFFOLD_CATALOG) == 8
    assert {"gost-report", "sopromat-beam", "cad-part", "batch-study", "fem", "control", "thermal", "optimization"} <= names

    for tpl in ("fem", "control", "thermal", "optimization"):
        out_p = tmp_path / f"{tpl}.omath.json"
        info = scaffold_project(tpl, out_p, author="Тест Инженер")
        assert pathlib.Path(info["sheet_path"]).is_file()
        s = Sheet.from_file(out_p).evaluate()
        rep = lint_worksheet(s.worksheet, source=tpl, strict=True)
        assert rep.ok, f"Template '{tpl}' failed strict lint: {rep.issues}"


def test_openmath_audit_cli_rest_and_scoring(capsys):
    # Official polished example should score Grade A (>= 90)
    ex_path = EXAMPLES_DIR / "shell_tube_heat_exchanger.omath.json"
    rep_good = audit_worksheet(ex_path)
    assert rep_good.ok is True
    assert rep_good.score >= 90
    assert rep_good.grade == "A"
    assert rep_good.gost_ready is True
    assert rep_good.has_visuals is True
    assert "Grade A" in format_audit_text(rep_good)

    # Broken / failing sheet should fail audit with low score and clear recommendations
    s_bad = (
        Sheet("")
        .define("x := 10")
        .define_eval("bad := x / 0")
        .define_eval("ok_check := x <= 5")
    )
    rep_bad = audit_worksheet(s_bad.worksheet)
    assert rep_bad.ok is False
    assert rep_bad.math_errors >= 1
    assert rep_bad.checks_failed >= 1
    assert rep_bad.score < 70
    assert len(rep_bad.recommendations) >= 2

    # CLI `openmath audit --json`
    assert cli_main(["audit", str(ex_path), "--json"]) == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["ok"] is True and cli_out["grade"] == "A"

    # REST `POST /api/audit`
    resp = client.post("/api/audit", json=Sheet.from_file(ex_path).worksheet.model_dump())
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["score"] >= 90 and body["grade"] == "A"

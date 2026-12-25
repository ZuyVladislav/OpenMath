"""Tests for piping/HVAC/pumps standards (`piping_hvac.py`) and Design Checks (`checks.py`, CLI, REST, portfolio)."""

from __future__ import annotations

import json
import math
import pathlib
import zipfile

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet
from openmath.checks import extract_design_checks
from openmath.cli import main as cli_main
from openmath.portfolio import build_project_bundle
from openmath.server import app
from openmath.standards.piping_hvac import (
    pipe_heat_loss_per_m,
    pipe_insulation_surface_temp,
    pipe_thermal_expansion,
    pipe_wall_thickness,
    pump_npsh_available,
    pump_shaft_power,
)
from openmath.units import get_ureg

ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestPipingHvacPumps:
    def test_pipe_wall_and_thermal_expansion(self) -> None:
        ureg = get_ureg()
        # GOST 32388: P=2.5 MPa, D_out=219 mm, sigma=140 MPa, phi=0.9, c=1.5 mm
        s = pipe_wall_thickness(
            ureg.Quantity(2.5, "MPa"),
            ureg.Quantity(219, "mm"),
            ureg.Quantity(140, "MPa"),
            phi_w=0.9,
            c=ureg.Quantity(1.5, "mm"),
        )
        expected_s = (2.5 * 219.0) / (2.0 * 140.0 * 0.9 + 2.5) + 1.5
        assert s.to("mm").magnitude == pytest.approx(expected_s, rel=1e-6)

        # Thermal expansion: L=50 m, dT=100 K, alpha=12e-6 1/K -> 60 mm
        dl = pipe_thermal_expansion(ureg.Quantity(50, "m"), ureg.Quantity(100, "K"), ureg.Quantity(12e-6, "1/K"))
        assert dl.to("mm").magnitude == pytest.approx(60.0, rel=1e-6)

    def test_pipe_insulation_heat_loss_and_surface_temp(self) -> None:
        ureg = get_ureg()
        # D_in=100 mm (r1=0.05 m), t_ins=50 mm (r2=0.10 m), k=0.04 W/(m*K), T_in=120 C, T_amb=20 C, h_out=10 W/(m^2*K)
        q_l = pipe_heat_loss_per_m(
            ureg.Quantity(100, "mm"),
            ureg.Quantity(50, "mm"),
            ureg.Quantity(0.04, "W/(m*K)"),
            120.0,
            20.0,
            ureg.Quantity(10.0, "W/(m**2*K)"),
        )
        r_ins = math.log(0.10 / 0.05) / (2.0 * math.pi * 0.04)
        r_ext = 1.0 / (2.0 * math.pi * 0.10 * 10.0)
        expected_q = 100.0 / (r_ins + r_ext)
        assert q_l.to("W/m").magnitude == pytest.approx(expected_q, rel=1e-5)

        t_surf = pipe_insulation_surface_temp(100, 50, 0.04, 120.0, 20.0, 10.0)
        expected_t = 20.0 + expected_q * r_ext
        assert t_surf.to("degC").magnitude == pytest.approx(expected_t, rel=1e-5)
        assert 20.0 < expected_t < 40.0

    def test_pump_npsh_and_shaft_power(self) -> None:
        ureg = get_ureg()
        # P_atm=101.325 kPa, P_vap=2.34 kPa, z_s=-2.0 m, h_loss=0.8 m, rho=998.2 kg/m^3
        npsh = pump_npsh_available(
            ureg.Quantity(101.325, "kPa"),
            ureg.Quantity(2.34, "kPa"),
            ureg.Quantity(-2.0, "m"),
            ureg.Quantity(0.8, "m"),
            ureg.Quantity(998.2, "kg/m**3"),
        )
        expected_npsh = (101325.0 - 2340.0) / (998.2 * 9.80665) - 2.0 - 0.8
        assert npsh.to("m").magnitude == pytest.approx(expected_npsh, rel=1e-5)

        # Q=120 m^3/h, H=35 m, rho=998.2 kg/m^3, eta=0.75 -> N = 998.2*9.80665*(120/3600)*35 / 0.75 / 1000 = 15.226 kW
        power = pump_shaft_power(
            ureg.Quantity(120, "m**3 / hour"),
            ureg.Quantity(35, "m"),
            ureg.Quantity(998.2, "kg/m**3"),
            eta=0.75,
        )
        expected_kw = (998.2 * 9.80665 * (120.0 / 3600.0) * 35.0) / 0.75 / 1000.0
        assert power.to("kW").magnitude == pytest.approx(expected_kw, rel=1e-5)

    def test_piping_hvac_inside_worksheet(self) -> None:
        s = (
            Sheet("Трубопровод и насос")
            .define("P_line := 2.5 MPa")
            .define("D_pipe := 219 mm")
            .define("Q_flow := 120 m^3/hour")
            .define("H_pump := 35 m")
            .define_eval("s_wall := pipe_wall_thickness(P_line, D_pipe, 140 MPa, 0.9, 1.5 mm)", unit="mm")
            .define_eval("dL_exp := pipe_thermal_expansion(50 m, 100 K, 12e-6 / K)", unit="mm")
            .define_eval("q_loss := pipe_heat_loss_per_m(100 mm, 50 mm, 0.04 W/(m*K), 120, 20, 10 W/(m^2*K))", unit="W/m")
            .define_eval("N_pump := pump_shaft_power(Q_flow, H_pump, 998.2 kg/m^3, 0.75)", unit="kW")
            .evaluate()
        )
        assert s["s_wall"] > 3.5
        assert s["dL_exp"] == pytest.approx(60.0, rel=1e-4)
        assert 30.0 < s["q_loss"] < 40.0
        assert s["N_pump"] == pytest.approx(15.226, rel=1e-3)
        assert s.lint(strict=True).ok


class TestDesignChecksAndPortfolioApi:
    def test_extract_design_checks_pass_and_fail(self) -> None:
        s_pass = (
            Sheet("Проверки балки (PASS)")
            .define("sigma_act := 180 MPa")
            .define("R_y := 240 MPa")
            .define_eval("util_M := sigma_act / R_y")
            .define_eval("k_safety := R_y / sigma_act")
            .define_eval("ok_stress := sigma_act <= R_y")
            .define_eval("verdict := if_cond(sigma_act <= R_y, 'ГОДЕН', 'НЕ ГОДЕН')")
            .evaluate()
        )
        rep = extract_design_checks(s_pass.worksheet, auto_evaluate=False)
        assert rep.ok is True
        assert rep.total_checks == 4
        assert rep.passed == 4
        assert rep.failed == 0
        assert rep.max_utilization_pct == pytest.approx(75.0, rel=1e-3)
        by_label = {c.label: c for c in rep.checks}
        assert by_label["util_M"].kind == "utilization" and by_label["util_M"].status == "PASS"
        assert by_label["k_safety"].kind == "safety_factor" and by_label["k_safety"].status == "PASS"
        assert by_label["ok_stress"].kind == "inequality" and by_label["ok_stress"].status == "PASS"
        assert by_label["verdict"].kind == "verdict" and by_label["verdict"].status == "PASS"

        # Now overload -> FAIL detection
        s_fail = (
            Sheet("Проверки балки (FAIL)")
            .define("sigma_act := 300 MPa")
            .define("R_y := 240 MPa")
            .define_eval("util_M := sigma_act / R_y")
            .define_eval("k_safety := R_y / sigma_act")
            .define_eval("verdict := if_cond(sigma_act <= R_y, 'ГОДЕН', 'НЕ ГОДЕН')")
            .evaluate()
        )
        rep_f = extract_design_checks(s_fail.worksheet, auto_evaluate=False)
        assert rep_f.ok is False
        assert rep_f.failed == 3
        assert rep_f.max_utilization_pct == pytest.approx(125.0, rel=1e-3)

    def test_cli_checks_and_rest_checks_and_portfolio_bundle(
        self, tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ec3_path = ROOT / "examples" / "eurocode3_steel_beam.omath.json"

        # 1. CLI `openmath checks <sheet> --strict --json`
        rc = cli_main(["checks", str(ec3_path), "--strict", "--json"])
        assert rc == 0
        cli_rep = json.loads(capsys.readouterr().out)
        assert cli_rep["ok"] is True
        assert cli_rep["total_checks"] >= 2  # util_M and k_def

        # 2. Portfolio bundle includes design_checks metadata & HTML column
        bundle_dir = tmp_path / "bundle_out"
        manifest = build_project_bundle([ec3_path], bundle_dir, strict=True)
        assert manifest["ok"] is True
        assert manifest["sheets"][0]["design_checks"]["total_checks"] >= 2
        assert "Проверки" in (bundle_dir / "index.html").read_text(encoding="utf-8")

        # 3. REST `POST /api/checks` & `POST /api/portfolio/bundle`
        client = TestClient(app)
        ws_dict = json.loads(ec3_path.read_text(encoding="utf-8"))

        r_chk = client.post("/api/checks", json=ws_dict)
        assert r_chk.status_code == 200
        assert r_chk.json()["ok"] is True
        assert r_chk.json()["total_checks"] >= 2

        r_bnd = client.post(
            "/api/portfolio/bundle",
            json={"worksheets": [ws_dict], "include_pdf": True, "strict": True},
        )
        assert r_bnd.status_code == 200
        assert r_bnd.content[:2] == b"PK"
        zpath = tmp_path / "api_bundle.zip"
        zpath.write_bytes(r_bnd.content)
        with zipfile.ZipFile(zpath, "r") as zf:
            names = set(zf.namelist())
            assert {"index.html", "summary.xlsx", "project_manifest.json", "pdfs/sheet_01.pdf"} <= names

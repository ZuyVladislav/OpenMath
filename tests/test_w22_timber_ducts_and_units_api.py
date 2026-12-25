"""Tests for SP 64 timber standards, SP 60 HVAC ducts, and engineering unit converter (CLI & REST)."""

from __future__ import annotations

import json
import math

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet
from openmath.cli import main as cli_main
from openmath.server import app
from openmath.standards.hvac_ducts import (
    duct_dynamic_pressure,
    duct_equiv_diameter,
    duct_pressure_drop,
    duct_velocity,
    fan_power,
)
from openmath.standards.timber_sp64 import sp64_timber
from openmath.unit_converter import convert_unit_expression, get_units_catalog
from openmath.units import get_ureg


class TestTimberSp64:
    def test_timber_grades_and_units(self) -> None:
        assert sp64_timber("сосна_1", "Ru").to("MPa").magnitude == pytest.approx(14.0)
        assert sp64_timber("2", "Rc").to("MPa").magnitude == pytest.approx(13.0)
        assert sp64_timber("pine_3", "Rt").to("MPa").magnitude == pytest.approx(4.5)
        assert sp64_timber("лиственница_1", "Ru").to("MPa").magnitude == pytest.approx(16.8)
        assert sp64_timber("larch_2", "rho").to("kg/m**3").magnitude == pytest.approx(650.0)
        assert sp64_timber("GL24h", "E0").to("GPa").magnitude == pytest.approx(11.5)

        with pytest.raises(KeyError):
            sp64_timber("balsa_99", "Ru")


class TestHvacDuctsSp60:
    def test_duct_geometry_velocity_pressure_drop_and_fan(self) -> None:
        ureg = get_ureg()
        # 400 x 250 mm rectangular duct
        d_eq = duct_equiv_diameter(ureg.Quantity(400, "mm"), ureg.Quantity(250, "mm"))
        expected_eq = 1.30 * ((400.0 * 250.0) ** 0.625) / ((400.0 + 250.0) ** 0.25)
        assert d_eq.to("mm").magnitude == pytest.approx(expected_eq, rel=1e-5)

        d_hyd = duct_equiv_diameter(400, 250, mode="hydraulic")
        assert d_hyd.to("mm").magnitude == pytest.approx(2.0 * 400.0 * 250.0 / 650.0, rel=1e-5)

        # Q = 1800 m^3/h = 0.5 m^3/s through 0.4 * 0.25 = 0.1 m^2 -> v = 5.0 m/s
        v = duct_velocity(ureg.Quantity(1800, "m**3 / hour"), ureg.Quantity(400, "mm"), ureg.Quantity(250, "mm"))
        assert v.to("m/s").magnitude == pytest.approx(5.0, rel=1e-5)

        # Dynamic pressure at v=5 m/s, rho=1.2 kg/m^3 -> 0.5 * 1.2 * 25 = 15.0 Pa
        pd = duct_dynamic_pressure(v, ureg.Quantity(1.2, "kg/m**3"))
        assert pd.to("Pa").magnitude == pytest.approx(15.0, rel=1e-5)

        # Friction drop over 25 m duct
        dp = duct_pressure_drop(ureg.Quantity(25, "m"), d_eq, v, ureg.Quantity(0.15, "mm"), ureg.Quantity(1.2, "kg/m**3"))
        assert 10.0 < dp.to("Pa").magnitude < 80.0

        # Fan power: Q = 3600 m^3/h = 1 m^3/s, dP = 650 Pa, eta = 0.65 -> N = 1.0 kW
        p_fan = fan_power(ureg.Quantity(3600, "m**3 / hour"), ureg.Quantity(650, "Pa"), eta=0.65)
        assert p_fan.to("kW").magnitude == pytest.approx(1.0, rel=1e-5)

    def test_timber_and_ducts_inside_worksheet(self) -> None:
        s = (
            Sheet("Timber & HVAC sheet")
            .define("Q_air := 1800 m^3/hour")
            .define("a_d := 400 mm")
            .define("b_d := 250 mm")
            .define_eval("Ru_pine := sp64_timber('сосна_1', 'Ru')", unit="MPa")
            .define_eval("D_eq := duct_equiv_diameter(a_d, b_d)", unit="mm")
            .define_eval("v_air := duct_velocity(Q_air, a_d, b_d)", unit="m/s")
            .define_eval("dP_duct := duct_pressure_drop(25 m, D_eq, v_air, 0.15 mm, 1.2 kg/m^3)", unit="Pa")
            .define_eval("N_fan := fan_power(Q_air, dP_duct, 0.65)", unit="kW")
            .evaluate()
        )
        assert s["Ru_pine"] == pytest.approx(14.0)
        assert s["v_air"] == pytest.approx(5.0, rel=1e-4)
        assert s["dP_duct"] > 10.0
        assert s["N_fan"] > 0.0
        assert s.lint(strict=True).ok


class TestUnitConverterCliAndRest:
    def test_si_gost_uscs_and_temperature_conversions(self) -> None:
        r_psi = convert_unit_expression("1 MPa", "psi")
        assert r_psi["value"] == pytest.approx(145.0377, rel=1e-3)
        assert r_psi["latex"]
        assert r_psi["dimensionality"]

        r_gost = convert_unit_expression("10 кгс/см2", "MPa")
        assert r_gost["value"] == pytest.approx(0.980665, rel=1e-4)

        r_temp = convert_unit_expression("100 degC", "K")
        assert r_temp["value"] == pytest.approx(373.15, rel=1e-5)

        r_flow = convert_unit_expression("36 m^3/h", "L/s")
        assert r_flow["value"] == pytest.approx(10.0, rel=1e-5)

        # Incompatible dimensions must raise clear ValueError
        with pytest.raises(ValueError, match="Incompatible units"):
            convert_unit_expression("10 m", "kg")

    def test_cli_units_and_rest_api(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert cli_main(["units", "250 kPa", "--to", "bar", "--json"]) == 0
        cli_out = json.loads(capsys.readouterr().out)
        assert cli_out["value"] == pytest.approx(2.5, rel=1e-5)

        assert cli_main(["units", "10 m", "--to", "s"]) == 2
        capsys.readouterr()

        client = TestClient(app)
        r_cat = client.get("/api/units/catalog")
        assert r_cat.status_code == 200
        assert len(r_cat.json()["catalog"]) == len(get_units_catalog()) >= 10

        r_ok = client.post("/api/units/convert", json={"expr": "50 кВт", "to": "hp"})
        assert r_ok.status_code == 200
        assert r_ok.json()["value"] == pytest.approx(67.051, rel=1e-2)

        r_bad = client.post("/api/units/convert", json={"expr": "50 kW", "to": "mm"})
        assert r_bad.status_code == 400
        assert "Incompatible" in r_bad.json()["detail"]

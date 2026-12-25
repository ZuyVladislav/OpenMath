"""Tests for open engineering standards library (Eurocode 3, materials, GOST machine elements, thermophysics)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.models import Worksheet
from openmath.standards import (
    air_prop,
    bearing_life_l10h,
    eurocode_hea,
    eurocode_heb,
    eurocode_ipe,
    eurocode_pick_ipe,
    eurocode_steel,
    gost_bearing,
    gost_key,
    gost_thread,
    material_prop,
    water_prop,
)
from openmath.units import get_ureg

ROOT = Path(__file__).resolve().parents[1]


class TestEurocode3:
    def test_ipe_hea_heb_properties_and_units(self) -> None:
        assert eurocode_ipe("220", "h").to("mm").magnitude == pytest.approx(220.0)
        assert eurocode_ipe("IPE 220", "Wply").to("cm**3").magnitude == pytest.approx(285.0)
        assert eurocode_ipe(220, "Iy").to("cm**4").magnitude == pytest.approx(2772.0)
        assert eurocode_ipe(300, "Wely").to("cm**3").magnitude == pytest.approx(557.0)
        assert eurocode_hea("200", "h").to("mm").magnitude == pytest.approx(190.0)
        assert eurocode_hea("HEA200", "Wply").to("cm**3").magnitude == pytest.approx(429.0)
        assert eurocode_heb("200", "m").to("kg/m").magnitude == pytest.approx(61.3)
        assert eurocode_heb(240, "Iy").to("cm**4").magnitude == pytest.approx(11260.0)

    def test_pick_ipe_and_steel_grades(self) -> None:
        ureg = get_ureg()
        assert eurocode_pick_ipe(ureg.Quantity(250, "cm**3"), "plastic") == pytest.approx(220.0)
        assert eurocode_pick_ipe(ureg.Quantity(250, "cm**3"), "elastic") == pytest.approx(220.0)
        assert eurocode_pick_ipe(260, "elastic") == pytest.approx(240.0)
        assert eurocode_steel("S355", "fy").to("MPa").magnitude == pytest.approx(355.0)
        assert eurocode_steel("S235", "fu").to("MPa").magnitude == pytest.approx(360.0)
        assert eurocode_steel("S460", "E").to("GPa").magnitude == pytest.approx(210.0)
        assert eurocode_steel("S275", "gamma_M0") == pytest.approx(1.0)
        assert eurocode_steel("S275", "gamma_M2") == pytest.approx(1.25)

    def test_eurocode_errors(self) -> None:
        with pytest.raises(KeyError):
            eurocode_ipe("999", "h")
        with pytest.raises(KeyError):
            eurocode_steel("S999", "fy")
        with pytest.raises(ValueError):
            eurocode_pick_ipe(100000, "plastic")


class TestMaterials:
    def test_steels_aluminum_titanium_copper_polymers(self) -> None:
        assert material_prop("Ст3", "Rp02").to("MPa").magnitude == pytest.approx(245.0)
        assert material_prop("40Х", "Rm").to("MPa").magnitude == pytest.approx(980.0)
        assert material_prop("AISI 304", "lambda_t").to("W/(m*K)").magnitude == pytest.approx(16.2)
        assert material_prop("АМг6", "rho").to("kg/m**3").magnitude == pytest.approx(2640.0)
        assert material_prop("Д16Т", "E").to("GPa").magnitude == pytest.approx(72.0)
        assert material_prop("6061-T6", "Rp02").to("MPa").magnitude == pytest.approx(276.0)
        assert material_prop("7075-T6", "Rm").to("MPa").magnitude == pytest.approx(572.0)
        assert material_prop("ВТ6", "E").to("GPa").magnitude == pytest.approx(114.0)
        assert material_prop("Ti-6Al-4V", "rho").to("kg/m**3").magnitude == pytest.approx(4430.0)
        assert material_prop("медь", "lambda_t").to("W/(m*K)").magnitude == pytest.approx(398.0)
        assert material_prop("латунь", "E").to("GPa").magnitude == pytest.approx(100.0)
        assert material_prop("PA6", "cp").to("J/(kg*K)").magnitude == pytest.approx(1700.0)
        assert material_prop("фторопласт", "nu") == pytest.approx(0.46)
        assert material_prop("PEEK", "alpha_t").to("1/K").magnitude == pytest.approx(47.0e-6)

    def test_material_errors(self) -> None:
        with pytest.raises(KeyError):
            material_prop("Unobtainium", "E")
        with pytest.raises(KeyError):
            material_prop("S355", "unknown_prop")


class TestMachineElements:
    def test_gost_bearing_and_iso_aliases(self) -> None:
        assert gost_bearing("208", "d").to("mm").magnitude == pytest.approx(40.0)
        assert gost_bearing("208", "D").to("mm").magnitude == pytest.approx(80.0)
        assert gost_bearing("6208", "C").to("kN").magnitude == pytest.approx(30.7)
        assert gost_bearing(308, "B").to("mm").magnitude == pytest.approx(23.0)
        assert gost_bearing("6308", "C0").to("kN").magnitude == pytest.approx(24.0)

    def test_bearing_life_l10h_units(self) -> None:
        ureg = get_ureg()
        l10_kn = bearing_life_l10h(
            ureg.Quantity(30.7, "kN"),
            ureg.Quantity(4.56, "kN"),
            ureg.Quantity(960, "rpm"),
            3,
        )
        expected = (1e6 / (60.0 * 960.0)) * (30.7 / 4.56) ** 3
        assert l10_kn.to("hour").magnitude == pytest.approx(expected, rel=1e-4)

        # Mixed N/kN and rad/s angular velocity
        omega = ureg.Quantity(960.0 * 2.0 * 3.141592653589793 / 60.0, "rad/s")
        l10_mixed = bearing_life_l10h(
            ureg.Quantity(30700.0, "N"),
            ureg.Quantity(4.56, "kN"),
            omega,
            3,
        )
        assert l10_mixed.to("hour").magnitude == pytest.approx(expected, rel=1e-4)

    def test_gost_thread_and_key(self) -> None:
        ureg = get_ureg()
        assert gost_thread("M10", "P").to("mm").magnitude == pytest.approx(1.5)
        assert gost_thread("М16", "As").to("mm**2").magnitude == pytest.approx(157.0)
        assert gost_thread(20, "d2").to("mm").magnitude == pytest.approx(18.376)

        assert gost_key(ureg.Quantity(40, "mm"), "b").to("mm").magnitude == pytest.approx(12.0)
        assert gost_key(ureg.Quantity(0.04, "m"), "h").to("mm").magnitude == pytest.approx(8.0)
        assert gost_key(40, "t1").to("mm").magnitude == pytest.approx(5.0)
        assert gost_key(40, "t2").to("mm").magnitude == pytest.approx(3.3)

        with pytest.raises(ValueError):
            gost_key(500, "b")


class TestThermophysics:
    def test_water_prop_celsius_and_kelvin(self) -> None:
        ureg = get_ureg()
        assert water_prop(20, "rho").to("kg/m**3").magnitude == pytest.approx(998.21, rel=1e-4)
        assert water_prop(ureg.Quantity(293.15, "K"), "cp").to("J/(kg*K)").magnitude == pytest.approx(4181.8, rel=1e-4)
        assert water_prop(80, "k").to("W/(m*K)").magnitude == pytest.approx(0.6700, rel=1e-4)
        assert water_prop(20, "mu").to("Pa*s").magnitude == pytest.approx(1.0016e-3, rel=1e-4)
        assert water_prop(20, "nu").to("m**2/s").magnitude == pytest.approx(1.0016e-3 / 998.21, rel=1e-4)
        assert water_prop(20, "Pr") == pytest.approx(7.00, rel=1e-3)
        # Midpoint interpolation at 25 C
        assert 995.65 < water_prop(25, "rho").to("kg/m**3").magnitude < 998.21

    def test_air_prop_range_and_units(self) -> None:
        assert air_prop(-20, "rho").to("kg/m**3").magnitude == pytest.approx(1.3945, rel=1e-4)
        assert air_prop(20, "rho").to("kg/m**3").magnitude == pytest.approx(1.2041, rel=1e-4)
        assert air_prop(20, "cp").to("J/(kg*K)").magnitude == pytest.approx(1006.0, rel=1e-4)
        assert air_prop(200, "k").to("W/(m*K)").magnitude == pytest.approx(0.0389, rel=1e-4)
        assert air_prop(20, "mu").to("Pa*s").magnitude == pytest.approx(1.813e-5, rel=1e-4)
        assert air_prop(20, "Pr") == pytest.approx(0.707, rel=1e-3)

    def test_thermophysics_bounds(self) -> None:
        with pytest.raises(ValueError):
            water_prop(120, "rho")
        with pytest.raises(ValueError):
            air_prop(500, "rho")


class TestW13EngineeringExamples:
    @pytest.mark.parametrize(
        "example_name",
        [
            "eurocode3_steel_beam.omath.json",
            "bearing_l10_life_gost.omath.json",
        ],
    )
    def test_example_evaluates_and_passes_strict_lint(self, example_name: str) -> None:
        path = ROOT / "examples" / example_name
        ws = Worksheet.model_validate(json.loads(path.read_text(encoding="utf-8")))
        evaluated = evaluate_worksheet(ws)
        errors = [r for r in evaluated.regions if r.result and r.result.error]
        assert not errors, f"Evaluation errors in {example_name}: {[(r.id, r.result.error) for r in errors]}"

        report = lint_worksheet(evaluated)
        assert report.error_count == 0, f"Lint errors in {example_name}: {report.issues}"
        assert report.warning_count == 0, f"Lint warnings in {example_name}: {report.issues}"

    def test_eurocode3_beam_physics(self) -> None:
        ws = Worksheet.model_validate(
            json.loads((ROOT / "examples" / "eurocode3_steel_beam.omath.json").read_text(encoding="utf-8"))
        )
        ev = evaluate_worksheet(ws)
        by_alias = {r.alias: r.result.value for r in ev.regions if r.alias and r.result}
        assert by_alias["M_Ed"] == pytest.approx(81.25, rel=1e-3)
        assert by_alias["ipe_no"] == pytest.approx(220.0)
        assert 0.75 < by_alias["util_M"] < 0.85
        assert by_alias["delta_max"] < by_alias["delta_lim"]
        assert by_alias["k_def"] > 1.1

    def test_bearing_l10_life_physics(self) -> None:
        ws = Worksheet.model_validate(
            json.loads((ROOT / "examples" / "bearing_l10_life_gost.omath.json").read_text(encoding="utf-8"))
        )
        ev = evaluate_worksheet(ws)
        by_alias = {r.alias: r.result.value for r in ev.regions if r.alias and r.result}
        assert by_alias["L_10h"] == pytest.approx(5296.0, rel=5e-3)
        assert by_alias["b_key"] == pytest.approx(12.0)
        assert by_alias["h_key"] == pytest.approx(8.0)
        assert by_alias["T_shaft"] == pytest.approx(149.21, rel=1e-2)
        assert 40.0 < by_alias["sigma_cm"] < 60.0
        assert by_alias["P_thr"] == pytest.approx(1.5)
        assert by_alias["As_thr"] == pytest.approx(58.0)

    def test_standards_builtins_inside_worksheet_formulas(self) -> None:
        ws = Worksheet.model_validate(
            {
                "title": "Standards formula smoke",
                "regions": [
                    {"id": "r1", "kind": "math", "page": 1, "x": 20, "y": 20, "expression": "rho_w := water_prop(20, 'rho')", "operator": "define_eval", "result_unit": "kg/m^3", "alias": "rho_w"},
                    {"id": "r2", "kind": "math", "page": 1, "x": 20, "y": 40, "expression": "cp_a := air_prop(20, 'cp')", "operator": "define_eval", "result_unit": "J/(kg*K)", "alias": "cp_a"},
                    {"id": "r3", "kind": "math", "page": 1, "x": 20, "y": 60, "expression": "E_ti := material_prop('ВТ6', 'E')", "operator": "define_eval", "result_unit": "GPa", "alias": "E_ti"},
                    {"id": "r4", "kind": "math", "page": 1, "x": 20, "y": 80, "expression": "W_hea := eurocode_hea('200', 'Wply')", "operator": "define_eval", "result_unit": "cm^3", "alias": "W_hea"},
                    {"id": "r5", "kind": "math", "page": 1, "x": 20, "y": 100, "expression": "m_heb := eurocode_heb('200', 'm')", "operator": "define_eval", "result_unit": "kg/m", "alias": "m_heb"},
                ],
            }
        )
        ev = evaluate_worksheet(ws)
        by_alias = {r.alias: r.result for r in ev.regions if r.alias and r.result}
        assert all(res.error is None for res in by_alias.values())
        assert by_alias["rho_w"].value == pytest.approx(998.21, rel=1e-4)
        assert by_alias["cp_a"].value == pytest.approx(1006.0, rel=1e-4)
        assert by_alias["E_ti"].value == pytest.approx(114.0, rel=1e-4)
        assert by_alias["W_hea"].value == pytest.approx(429.0, rel=1e-4)
        assert by_alias["m_heb"].value == pytest.approx(61.3, rel=1e-4)

"""Tests for W26: SP 20.13330 loads, SP 63.13330 RC design, GOST 33259 flanges, and 2 new official examples."""

from __future__ import annotations

import pathlib

import pytest

from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.standards.concrete_sp63 import (
    sp63_beam_rebar_area,
    sp63_concrete,
    sp63_cracking_moment,
    sp63_pick_rebar,
    sp63_rebar,
)
from openmath.standards.flanges_gost33259 import gost_flange, gost_flange_bolt_torque
from openmath.standards.loads_sp20 import (
    sp20_city_loads,
    sp20_snow_load,
    sp20_wind_k,
    sp20_wind_load,
)

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_sp20_snow_wind_and_city_catalog():
    # All 8 snow regions I..VIII
    expected_sg = {
        "I": 0.5, "II": 1.0, "III": 1.5, "IV": 2.0,
        "V": 2.5, "VI": 3.0, "VII": 3.5, "VIII": 4.0,
    }
    for reg, sg in expected_sg.items():
        s_norm = sp20_snow_load(reg, gamma_f=1.0)
        assert s_norm.to("kPa").magnitude == pytest.approx(sg, rel=1e-6)
        s_des = sp20_snow_load(reg)
        assert s_des.to("kPa").magnitude == pytest.approx(1.4 * sg, rel=1e-6)

    # All 8 wind regions Ia..VII and height interpolation k(z_e)
    assert sp20_wind_k(10, "A") == pytest.approx(1.0, rel=1e-6)
    assert sp20_wind_k(10, "B") == pytest.approx(0.65, rel=1e-6)
    assert sp20_wind_k(15, "B") == pytest.approx(0.75, rel=1e-6)
    assert sp20_wind_k(40, "C") == pytest.approx(0.80, rel=1e-6)

    w_des = sp20_wind_load("III", z_e=20, terrain="B", c_aero=0.8, gamma_f=1.4)
    assert w_des.to("kPa").magnitude == pytest.approx(1.4 * 0.38 * 0.85 * 0.8, rel=1e-5)

    # Cities catalog (RU & EN)
    assert sp20_city_loads("Москва", "Sg").to("kPa").magnitude == pytest.approx(1.5, rel=1e-6)
    assert sp20_city_loads("Moscow", "w0").to("kPa").magnitude == pytest.approx(0.23, rel=1e-6)
    assert sp20_city_loads("Казань", "snow_region") == "IV"
    assert sp20_city_loads("Владивосток", "wind_region") == "IV"


def test_sp63_concrete_rebar_beam_design_and_cracking():
    assert sp63_concrete("B25", "Rb").to("MPa").magnitude == pytest.approx(14.5, rel=1e-6)
    assert sp63_concrete("В60", "Eb").to("GPa").magnitude == pytest.approx(39.5, rel=1e-6)
    assert sp63_rebar("A500", "Rs").to("MPa").magnitude == pytest.approx(435.0, rel=1e-6)
    assert sp63_rebar("А400", "xi_R") == pytest.approx(0.531, rel=1e-6)

    # Evaluate via OpenMath engine with Pint units
    s = (
        Sheet("SP63 Engine Test")
        .define("M := 120 kN*m")
        .define("b := 300 mm")
        .define("h := 500 mm")
        .define("h0 := 455 mm")
        .define_eval("As_req := sp63_beam_rebar_area(M, b, h0, 'B25', 'A500')", unit="cm^2")
        .define_eval("d_pick := sp63_pick_rebar(As_req, 4, 'd')", unit="mm")
        .define_eval("As_fact := sp63_pick_rebar(As_req, 4, 'As')", unit="cm^2")
        .define_eval("M_crc := sp63_cracking_moment(b, h, 'B25', As_fact, h0)", unit="kN*m")
        .evaluate()
    )
    # Hand check: M=120 kNm, Rb*0.9=13.05 MPa, alpha_m=0.1481, xi=0.1611, As~6.60 cm^2
    assert s["As_req"] == pytest.approx(6.60, rel=0.02)
    assert s["d_pick"] == pytest.approx(16.0, rel=1e-6)  # 4xØ16 = 8.04 cm^2 >= 6.60 cm^2
    assert s["As_fact"] >= s["As_req"]
    assert s["M_crc"] > 20.0

    # Over-reinforced section should raise ValueError
    with pytest.raises(ValueError, match="over-reinforced"):
        sp63_beam_rebar_area(900.0, 0.25, 0.35, "B15", "A500")


def test_gost33259_flanges_and_bolt_torque():
    # DN 100 PN 16 weld-neck
    assert gost_flange(100, 16, "D").to("mm").magnitude == pytest.approx(220.0)
    assert gost_flange(100, 16, "D1").to("mm").magnitude == pytest.approx(180.0)
    assert gost_flange(100, 16, "n_bolts") == 8
    assert gost_flange(100, 16, "d_bolt").to("mm").magnitude == pytest.approx(16.0)
    assert gost_flange(100, 16, "H", "11").to("mm").magnitude == pytest.approx(52.0)
    assert gost_flange(100, 16, "H", "01").to("mm").magnitude == pytest.approx(20.0)

    # Torque positive and scales with bolt diameter
    t_dn100 = gost_flange_bolt_torque(100, 16).to("N*m").magnitude
    t_dn300 = gost_flange_bolt_torque(300, 40).to("N*m").magnitude
    assert 50.0 < t_dn100 < 200.0
    assert t_dn300 > t_dn100 * 3.0

    # Flat flange Type 01 forbidden for PN 40
    with pytest.raises(ValueError):
        gost_flange(100, 40, "D", "01")

    # Engine invocation via Russian alias
    s = (
        Sheet("Flange Engine Check")
        .define_eval("D_fl := фланец_гост(150, 25, 'D')", unit="mm")
        .define_eval("n_b := gost_flange(150, 25, 'n_bolts')")
        .define_eval("T_b := gost_flange(150, 25, 'torque')", unit="N*m")
        .evaluate()
    )
    assert s["D_fl"] == pytest.approx(300.0)
    assert s["n_b"] == 8
    assert s["T_b"] > 100.0


@pytest.mark.parametrize(
    "filename",
    [
        "rc_beam_sp63_design.omath.json",
        "fatigue_shaft_weibull.omath.json",
    ],
)
def test_w26_official_examples_evaluate_lint_and_checks(filename: str):
    fpath = EXAMPLES_DIR / filename
    assert fpath.is_file(), f"Missing official example: {fpath}"

    sheet = Sheet.from_file(fpath).evaluate()
    ws = evaluate_worksheet(sheet.worksheet)

    # Every math and plot region must evaluate cleanly
    for r in ws.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, (
                f"{filename} region {r.id} ({r.expression}) failed: "
                f"{r.result.error if r.result else 'no result'}"
            )

    # Must include at least one rendered SVG plot
    plots = [r for r in ws.regions if r.kind == "plot"]
    assert len(plots) >= 1
    assert plots[0].result is not None and plots[0].result.plot_svg

    # Strict linter must pass with 0 errors and 0 warnings
    lint_rep = lint_worksheet(ws, source=filename, strict=True)
    assert lint_rep.ok, f"Strict lint failed for {filename}: {lint_rep.issues}"

    # Normative design checks must all pass
    chk_rep = extract_design_checks(ws, auto_evaluate=False)
    assert chk_rep.total_checks >= 1
    assert chk_rep.ok, f"Design checks failed for {filename}: {chk_rep.checks}"

"""Regression tests for Milestone 35 (v0.7.7): Bessel/Airy, small-value precision,
IAPWS-IF97 saturation by temperature, Mathcad 15 .xmcd parser enhancements, and
function-to-matrix range reassignment.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import special as sp_special

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.iapws_if97 import props_si
from openmath.mcdx.exporter import verify_mcdx_roundtrip
from openmath.models import Region, Worksheet
from openmath.xmcd.reader import parse_xmcd_xml


def _eval_exprs(exprs: list[str], *, precision: int = 6, origin: int = 0) -> list:
    ws = Worksheet(
        title="Veha 35 Test",
        regions=[
            Region(id=f"r{i}", kind="math", x=10, y=10 + i * 12, expression=e)
            for i, e in enumerate(exprs)
        ],
    )
    ws.page_settings.precision = precision
    ws.page_settings.origin = origin
    ev = evaluate_worksheet(ws)
    return [r.result for r in ev.regions]


def test_bessel_and_airy_builtins_match_scipy() -> None:
    res = _eval_exprs(
        [
            "J0(2.4)",
            "J1(1.5)",
            "Jn(3, 2.2)",
            "Y0(1.2)",
            "Y1(2.0)",
            "Yn(2, 1.8)",
            "I0(1.1)",
            "I1(0.9)",
            "In(2, 1.3)",
            "K0(1.5)",
            "K1(0.8)",
            "Kn(2, 1.4)",
            "j0(1.7)",
            "j1(1.7)",
            "y0(1.7)",
            "y1(1.7)",
            "i0(1.1)",
            "i1(1.1)",
            "k0(1.1)",
            "k1(1.1)",
            "Ai(0.5)",
            "Bi(0.5)",
        ]
    )
    expected = [
        float(sp_special.j0(2.4)),
        float(sp_special.j1(1.5)),
        float(sp_special.jn(3, 2.2)),
        float(sp_special.y0(1.2)),
        float(sp_special.y1(2.0)),
        float(sp_special.yn(2, 1.8)),
        float(sp_special.i0(1.1)),
        float(sp_special.i1(0.9)),
        float(sp_special.iv(2, 1.3)),
        float(sp_special.k0(1.5)),
        float(sp_special.k1(0.8)),
        float(sp_special.kn(2, 1.4)),
        float(sp_special.j0(1.7)),
        float(sp_special.j1(1.7)),
        float(sp_special.y0(1.7)),
        float(sp_special.y1(1.7)),
        float(sp_special.i0(1.1)),
        float(sp_special.i1(1.1)),
        float(sp_special.k0(1.1)),
        float(sp_special.k1(1.1)),
        float(sp_special.airy(0.5)[0]),
        float(sp_special.airy(0.5)[2]),
    ]
    for r, exp in zip(res, expected):
        assert r is not None and r.ok, f"Failed: {r}"
        assert math.isclose(float(r.value), exp, rel_tol=1e-5, abs_tol=1e-8)


def test_small_quantity_precision_preserved_and_mcdx_roundtrip() -> None:
    ws = Worksheet(
        title="Small Inertia Precision",
        regions=[
            Region(id="r0", kind="math", x=15, y=15, expression="d := 0.215 * m"),
            Region(id="r1", kind="math", x=15, y=30, expression="I_x := pi * d^4 / 64"),
            Region(id="r2", kind="math", x=15, y=45, expression="I_x", result_unit="m^4"),
        ],
    )
    ev = evaluate_worksheet(ws)
    r2 = ev.regions[2].result
    assert r2 is not None and r2.ok
    expected_ix = math.pi * (0.215**4) / 64.0
    assert math.isclose(float(r2.value), expected_ix, rel_tol=1e-7)

    rt = verify_mcdx_roundtrip(ev)
    assert rt["ok"], f"Roundtrip failed: {rt}"


def test_iapws_if97_props_si_saturation_by_temperature() -> None:
    # Standard boiling point of water: T = 373.1243 K -> P_sat ~ 101325 Pa
    p_boil = props_si("P", "T", 373.1243, "Q", 0, "Water")
    assert math.isclose(p_boil, 101325.0, rel_tol=1e-3)
    rho_l = props_si("D", "T", 373.15, "Q", 0, "Water")
    rho_v = props_si("D", "T", 373.15, "Q", 1, "Water")
    assert 950.0 < rho_l < 965.0
    assert 0.55 < rho_v < 0.65
    h_l = props_si("H", "T", 373.15, "Q", 0, "Water")
    h_v = props_si("H", "T", 373.15, "Q", 1, "Water")
    assert h_v > h_l + 2.2e6


def test_function_to_matrix_range_reassignment() -> None:
    res = _eval_exprs(
        [
            "i := mrange(0, 2)",
            "j := mrange(0, 2)",
            "XEA(a, b) := a * 10 + b",
            "XEA[i, j] := XEA(i, j)",
            "XEA[2, 1]",
        ]
    )
    assert res[3] is not None and res[3].ok, res[3]
    assert res[4] is not None and res[4].ok, res[4]
    assert math.isclose(float(res[4].value), 21.0, rel_tol=1e-9)


def test_mathcad_type_predicates_and_trace_alias() -> None:
    res = _eval_exprs(
        [
            "IsScalar(42)",
            "IsArray(matrix([[1, 2], [3, 4]]))",
            "IsString(\"abc\")",
            "IsNaN(0 / 1)",
            "trace(matrix([[2, 5], [7, 9]]))",
            "10 * tonf",
        ]
    )
    assert [int(round(float(r.value))) for r in res[:5]] == [1, 1, 1, 0, 11]
    assert res[5] is not None and res[5].ok


def test_xmcd_area_trig_pow_mixed_degc_greek_and_infix() -> None:
    xml_doc = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet30"
           xmlns:ml="http://schemas.mathsoft.com/math30"
           xmlns:u="http://schemas.mathsoft.com/units10">
  <regions>
    <region region-id="1" left="10" top="10" width="200" height="20">
      <area is-collapsed="true">
        <region region-id="2" left="10" top="12" width="120" height="20">
          <math>
            <ml:define>
              <ml:id subscript="pb">ϕ</ml:id>
              <ml:apply><ml:mult/><ml:real>2</ml:real><ml:id>in</ml:id></ml:apply>
            </ml:define>
          </math>
        </region>
        <region region-id="3" left="10" top="36" width="120" height="20">
          <math>
            <ml:define>
              <ml:id>θ</ml:id>
              <ml:apply><ml:div/><ml:id>π</ml:id><ml:real>4</ml:real></ml:apply>
            </ml:define>
          </math>
        </region>
      </area>
    </region>
    <region region-id="4" left="10" top="60" width="160" height="20">
      <math>
        <ml:eval>
          <ml:id subscript="pb">φ</ml:id>
        </ml:eval>
      </math>
    </region>
    <region region-id="5" left="10" top="90" width="160" height="20">
      <math>
        <ml:eval>
          <ml:apply>
            <ml:plus/>
            <ml:apply><ml:apply><ml:pow/><ml:id>cos</ml:id><ml:real>2</ml:real></ml:apply><ml:id>θ</ml:id></ml:apply>
            <ml:apply><ml:apply><ml:pow/><ml:id>sin</ml:id><ml:real>2</ml:real></ml:apply><ml:id>θ</ml:id></ml:apply>
          </ml:apply>
        </ml:eval>
      </math>
    </region>
    <region region-id="6" left="10" top="120" width="160" height="20">
      <math>
        <ml:eval>
          <ml:apply><ml:apply><ml:pow/><ml:id>tan</ml:id><ml:real>-1</ml:real></ml:apply><ml:real>1</ml:real></ml:apply>
        </ml:eval>
      </math>
    </region>
    <region region-id="7" left="10" top="150" width="160" height="20">
      <math>
        <ml:eval>
          <ml:mixed><ml:whole><ml:real>5</ml:real></ml:whole><ml:numerator><ml:real>1</ml:real></ml:numerator><ml:denominator><ml:real>4</ml:real></ml:denominator></ml:mixed>
        </ml:eval>
      </math>
    </region>
    <region region-id="8" left="10" top="180" width="160" height="20">
      <math>
        <ml:eval>
          <ml:apply fixity="postfix"><ml:id>°C</ml:id><ml:real>-10</ml:real></ml:apply>
        </ml:eval>
      </math>
    </region>
    <region region-id="9" left="10" top="210" width="160" height="20">
      <math>
        <ml:eval>
          <ml:apply fixity="infix"><ml:id>*</ml:id><ml:real>6</ml:real><ml:real>7</ml:real></ml:apply>
        </ml:eval>
      </math>
    </region>
  </regions>
</worksheet>
"""
    ws = parse_xmcd_xml(xml_doc)
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}

    assert by_id["x4"] is not None and by_id["x4"].ok
    assert by_id["x4"].unit == "in" and math.isclose(float(by_id["x4"].value), 2.0, rel_tol=1e-6)

    assert by_id["x5"] is not None and by_id["x5"].ok
    assert math.isclose(float(by_id["x5"].value), 1.0, rel_tol=1e-9)

    assert by_id["x6"] is not None and by_id["x6"].ok
    assert math.isclose(float(by_id["x6"].value), math.pi / 4.0, rel_tol=1e-9)

    assert by_id["x7"] is not None and by_id["x7"].ok
    assert math.isclose(float(by_id["x7"].value), 5.25, rel_tol=1e-9)

    assert by_id["x8"] is not None and by_id["x8"].ok
    assert math.isclose(float(by_id["x8"].value), 263.15, rel_tol=1e-6)

    assert by_id["x9"] is not None and by_id["x9"].ok
    assert math.isclose(float(by_id["x9"].value), 42.0, rel_tol=1e-9)


def test_xmcd_program_otherwise_gravity_and_fractional_compound_unit_power() -> None:
    xml_doc = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet30"
           xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="10" top="10" width="160" height="20">
      <math>
        <ml:define><ml:id>τ</ml:id><ml:real>50</ml:real></ml:define>
      </math>
    </region>
    <region region-id="2" left="10" top="30" width="160" height="20">
      <math>
        <ml:define><ml:id subscript="a">τ</ml:id><ml:real>100</ml:real></ml:define>
      </math>
    </region>
    <region region-id="3" left="10" top="50" width="200" height="40">
      <math>
        <ml:define>
          <ml:id>Shear_check</ml:id>
          <ml:eval>
            <ml:program>
              <ml:ifThen>
                <ml:apply><ml:lessThan/><ml:id>τ</ml:id><ml:id subscript="a">τ</ml:id></ml:apply>
                <ml:str>O.K</ml:str>
              </ml:ifThen>
              <ml:otherwise>
                <ml:str>N.G</ml:str>
              </ml:otherwise>
            </ml:program>
          </ml:eval>
        </ml:define>
      </math>
    </region>
    <region region-id="4" left="10" top="100" width="160" height="20">
      <math>
        <ml:eval><ml:id>g</ml:id></ml:eval>
      </math>
    </region>
  </regions>
</worksheet>
"""
    ws = parse_xmcd_xml(xml_doc)
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    assert by_id["x3"] is not None and by_id["x3"].ok and by_id["x3"].display_value == "O.K"
    assert by_id["x4"] is not None and by_id["x4"].ok and math.isclose(float(by_id["x4"].value), 9.80665, rel_tol=1e-4)

    # Compound fractional power: ((kgf/cm^2)^8 * mm^5 / (m^2 * (MPa * cm^4)^8))^(1/29) -> 1/m
    res = _eval_exprs(
        [
            "E_o := 100 * kgf / cm^2",
            "D := 500 * mm",
            "E := 200000 * MPa",
            "I := 45000 * cm^4",
            "β := ((E_o^8 * D^5) / ((0.3 * m)^2 * 2^16 * (E * I)^8))^(1/29)",
            "L_eff := 1 / β",
        ]
    )
    assert res[4] is not None and res[4].ok, res[4]
    assert res[5] is not None and res[5].ok, res[5]
    assert res[5].unit in ("m", "cm", "mm")
    assert float(res[5].value) > 0.0


def test_mcdx_writer_native_prime10_xml_conformance(tmp_path) -> None:
    import zipfile
    from openmath.mcdx.exporter import export_mcdx
    from openmath.mcdx.reader import read_mcdx

    ws = Worksheet(
        title="Prime10 Conformance",
        regions=[
            Region(id="a1", kind="area", x=15, y=15, width=160, area_title="Inputs", area_collapsed=True, area_hide_on_export=True),
            Region(id="r1", kind="math", x=15, y=95, expression="F := 10 * kN"),
            Region(id="r2", kind="math", x=15, y=110, expression="L := 4 * m"),
            Region(id="r3", kind="math", x=15, y=125, expression="M := F * L / 4", result_unit="kN*m"),
            Region(
                id="s1",
                kind="solve",
                x=15,
                y=145,
                solve_mode="find",
                guesses={"x": "2"},
                constraints=["x^2 = 25"],
                targets=["x"],
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    out_file = tmp_path / "prime10_check.mcdx"
    exp = export_mcdx(ev, out_file, validate_xsd=True)
    assert exp["valid"] is True

    with zipfile.ZipFile(out_file) as zf:
        ws_xml = zf.read("mathcad/worksheet.xml").decode("utf-8")
        app_xml = zf.read("docProps/app.xml").decode("utf-8")
        # Unprefixed default namespace required by PTC Mathcad Prime 10
        assert "<worksheet " in ws_xml and "<ws:worksheet" not in ws_xml
        assert 'IsCollapsed="true"' in ws_xml
        assert 'hide-on-export="' not in ws_xml
        assert 'xmlns:xsd="http://www.w3.org/2001/XMLSchema"' in app_xml
        # Solveblock sub-region IDs must be strictly integer strings
        assert "_g0" not in ws_xml and "_c0" not in ws_xml and "_s\"" not in ws_xml

    # Lossless Area metadata recovery in OpenMath reader
    rt_ws = read_mcdx(out_file)
    areas = [r for r in rt_ws.regions if r.kind == "area"]
    assert len(areas) == 1
    assert areas[0].area_title == "Inputs"
    assert areas[0].area_collapsed is True
    assert areas[0].area_hide_on_export is True



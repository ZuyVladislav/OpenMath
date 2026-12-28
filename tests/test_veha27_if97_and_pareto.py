"""Unit tests for milestone 27: pure Apache-2.0 IAPWS-IF97, PropsSI/Props1SI, in_Hg, and indexed program targets."""

from __future__ import annotations

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.iapws_if97 import _r1_props, _r2_props, mu_trho, p_sat, props1_si, props_si, props_tp, t_sat
from openmath.models import Region, Worksheet


def test_iapws_if97_matches_official_tables() -> None:
    # Official IAPWS-IF97 Table 5 (Region 1, T=300 K, p=3 MPa)
    r1 = _r1_props(300.0, 3.0)
    assert abs(r1["v"] - 1.00215168e-3) / 1.00215168e-3 < 1e-7
    assert abs(r1["h"] - 115.331273) / 115.331273 < 1e-7
    assert abs(r1["s"] - 0.392294792) / 0.392294792 < 1e-7
    assert abs(r1["cp"] - 4.17301218) / 4.17301218 < 1e-7
    assert abs(r1["w"] - 1507.73921) / 1507.73921 < 1e-7

    # Official IAPWS-IF97 Table 15 (Region 2, T=300 K, p=0.0035 MPa)
    r2 = _r2_props(300.0, 0.0035)
    assert abs(r2["v"] - 39.4913866) / 39.4913866 < 1e-7
    assert abs(r2["h"] - 2549.91145) / 2549.91145 < 1e-7
    assert abs(r2["s"] - 8.52238967) / 8.52238967 < 1e-7
    assert abs(r2["cp"] - 1.91300162) / 1.91300162 < 1e-7
    assert abs(r2["w"] - 427.920172) / 427.920172 < 1e-7

    # Official IAPWS-IF97 Table 35 (Saturation line)
    assert abs(p_sat(300.0) - 0.353658941e-2) / 0.353658941e-2 < 1e-7
    assert abs(p_sat(500.0) - 2.63889776) / 2.63889776 < 1e-7
    assert abs(t_sat(0.1) - 372.755919) / 372.755919 < 1e-7
    assert abs(t_sat(10.0) - 584.149488) / 584.149488 < 1e-7

    # IAPWS-2008 viscosity at 20 C, 1 atm
    rho_20 = props_tp(293.15, 0.101325)["rho"]
    assert abs(mu_trho(293.15, rho_20) * 1000.0 - 1.001597) < 1e-4


def test_props_si_water_and_air() -> None:
    assert abs(props_si("T", "P", 10e6, "Q", 0, "Water") - 584.149488) < 1e-3
    assert abs(props_si("D", "T", 295.16, "P", 101325, "Air") - 1.1955) < 5e-3
    assert abs(props1_si("Water", "Tcrit") - 647.096) < 1e-6
    assert abs(props1_si("Tcrit", "Water") - 647.096) < 1e-6


def test_if97_and_in_hg_in_worksheet_evaluator() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="P := 30 * in_Hg"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="P / Pa"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="if97_tsatp((101325 * Pa) / (Pa))"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok and abs(float(ev.regions[1].result.value) - 101591.66) < 50.0
    assert ev.regions[2].result.ok and abs(float(ev.regions[2].result.value) - 373.124) < 0.05


def test_program_indexed_target_with_range_variable() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="i := mrange(0, 2)"),
            Region(
                id="r2",
                kind="program",
                page=1,
                x=10,
                y=30,
                program_lang="mathcad",
                program_target="out[i]",
                program_code="if i == 0\n    10\nelse\n    i * 100",
            ),
            Region(id="r3", kind="math", page=1, x=10, y=70, expression="out[2]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    assert ev.regions[2].result.ok and abs(float(ev.regions[2].result.value) - 200.0) < 1e-9


def test_unit_symbol_not_shadowed_by_user_function_in_arithmetic() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="kg(x) := x * 2"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="kg(5)"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="(1000 * g) / kg"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="1 * poise / (Pa * s)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok and abs(float(ev.regions[1].result.value) - 10.0) < 1e-9
    assert ev.regions[2].result.ok and abs(float(ev.regions[2].result.value) - 1.0) < 1e-9
    assert ev.regions[3].result.ok and abs(float(ev.regions[3].result.value) - 0.1) < 1e-9

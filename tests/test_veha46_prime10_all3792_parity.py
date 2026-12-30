"""Unit tests for Milestone 46 Round 3 fixes (Prime 10 all-3792 + SI units + integral accuracy):
- Missing SI/EM units (`T`, `mT`, `uT`, `nT`, `S`, `mS`, `uS`, `nH`, `mWb`, `Bq`, `Gy`, `Sv`, `year`)
- `result_unit='g'` on acceleration preserves acceleration dimensionality (`g_0` / `standard_gravity`)
- `writer.py`: `__om_unit__("...")` -> native `<ml:id labels="UNIT">`, `global_define` -> `<ml:globalDefine>`
  with pre-scan, bare `g` constant vs `120 * g` gram, `if_cond` -> `if`, non-contextual LHS define & monotonic `top`
- High-precision `integrate(x^2 * sqrt(1 - x^2), x, 0, 1)` matching `pi / 16` to <= 1e-6
"""

from __future__ import annotations

import math
import zipfile
from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_si_electromagnetic_units_tesla_siemens_and_user_var_override() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="L1 := 0.025 * mH"),
            Region(id="r2", kind="math", page=1, x=20, y=25, operator="define", expression="Ipico := 25 * A"),
            Region(id="r3", kind="math", page=1, x=20, y=35, operator="define", expression="Ief := 21.39 * A"),
            Region(id="r4", kind="math", page=1, x=20, y=45, operator="define", expression="Jmax := 350 * A * cm^(-2)"),
            Region(id="r5", kind="math", page=1, x=20, y=55, operator="define", expression="B := 0.3 * T"),
            Region(id="r6", kind="math", page=1, x=20, y=65, operator="define", expression="Ae := 1.20 * cm^2"),
            Region(id="r7", kind="math", page=1, x=20, y=75, operator="define", expression="N := (L1 * Ipico) / (B * Ae)"),
            Region(id="r8", kind="math", page=1, x=20, y=85, operator="eval", expression="N"),
            Region(id="r9", kind="math", page=1, x=20, y=95, operator="define", expression="G_cond := 2.5 * mS"),
            Region(id="r10", kind="math", page=1, x=20, y=105, operator="eval", expression="G_cond", result_unit="S"),
            # User variable `S` must cleanly override bare Siemens unit
            Region(id="r11", kind="math", page=1, x=20, y=115, operator="define", expression="S := Ief / Jmax"),
            Region(id="r12", kind="math", page=1, x=20, y=125, operator="eval", expression="S", result_unit="cm^2"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[7].result is not None and ev.regions[7].result.ok
    assert math.isclose(float(ev.regions[7].result.value), 17.36111111, rel_tol=1e-6)
    assert ev.regions[9].result is not None and ev.regions[9].result.ok
    assert math.isclose(float(ev.regions[9].result.value), 0.0025, rel_tol=1e-9)
    assert ev.regions[11].result is not None and ev.regions[11].result.ok
    assert math.isclose(float(ev.regions[11].result.value), 21.39 / 350.0, rel_tol=1e-6)


def test_acceleration_unit_override_g_preserves_standard_gravity_dimension() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="a := -0.700475 * m / s^2"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="eval", expression="a", result_unit="g"),
        ]
    )
    ev = evaluate_worksheet(ws)
    res = ev.regions[1].result
    assert res is not None and res.ok
    assert math.isclose(float(res.value), -0.700475 / 9.80665, rel_tol=1e-5)
    assert res.unit == "g_0"
    ureg = get_ureg()
    back_si = ureg.Quantity(float(res.value), "standard_gravity").to("m / s**2").magnitude
    assert math.isclose(float(back_si), -0.700475, rel_tol=1e-5)


def test_writer_emits_native_units_global_define_gravity_and_if(tmp_path) -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression='m1 := 120 * __om_unit__("g")'),
            Region(id="r2", kind="math", page=1, x=20, y=25, operator="define", expression="m2 := 50 * g"),
            Region(id="r3", kind="math", page=1, x=20, y=35, operator="eval", expression="m1 * g"),
            Region(id="r4", kind="math", page=1, x=20, y=45, operator="eval", expression="if_cond(1 < 2, 10, 20)"),
            Region(id="r5", kind="math", page=1, x=20, y=55, operator="eval", expression="g_glob * 2"),
            Region(id="r6", kind="math", page=1, x=20, y=65, operator="global_define", expression="g_glob := 9.81 * m / s^2"),
        ]
    )
    out = tmp_path / "native_emit.mcdx"
    write_mcdx(ws, out)
    with zipfile.ZipFile(out, "r") as zf:
        xml = zf.read("mathcad/worksheet.xml").decode("utf-8")
    assert "__om_unit__" not in xml
    assert "if_cond" not in xml
    assert "<ml:globalDefine>" in xml
    root = etree.fromstring(xml.encode("utf-8"))
    ml_ns = "{http://schemas.mathsoft.com/math50}"
    # r3 (`m1 * g`) must emit `g` as CONSTANT, whereas r1/r2 emit `gm` as UNIT
    ids = [(el.text, el.get("labels")) for el in root.iter(f"{ml_ns}id")]
    assert ("gm", "UNIT") in ids
    assert ("g", "CONSTANT") in ids
    assert ("if", "FUNCTION") in ids
    assert ("g_glob", "VARIABLE") in ids


def test_integral_with_endpoint_singularity_matches_analytic_within_1e6() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="math",
                page=1,
                x=20,
                y=15,
                operator="eval",
                expression="integrate(x^2 * sqrt(1 - x^2), x, 0, 1)",
            ),
            Region(
                id="r2",
                kind="math",
                page=1,
                x=20,
                y=30,
                operator="eval",
                expression="abs(integrate(x^2 * sqrt(1 - x^2), x, 0, 1) - pi / 16)",
            ),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result is not None and ev.regions[0].result.ok
    assert ev.regions[1].result is not None and ev.regions[1].result.ok
    assert float(ev.regions[1].result.value) < 1e-8

"""Unit tests for Milestone 46 Pareto Round 4 fixes:
- 1D & 2D indexed range assignments (`I[i] := ...`, `M[i, j] := ...`) when range variable `i`
  is a dimensionless Pint Quantity array (e.g. `mrange(0, (51 * deg) / (3 * deg))`)
- `in_v` alias in `UNIT_ALIASES` for sanitized Mathcad inch unit (expressions & `result_unit`)
- Bare contextual `g` in `.mcdx` worksheets maps to standard gravity `g_0` (9.80665 m/s^2)
  while explicit `<ml:id labels="UNIT">g</ml:id>` remains gram (`0.001 kg`)
"""

from __future__ import annotations

import math

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet


def test_dimensionless_quantity_range_variable_in_1d_and_2d_indexed_assignments() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="N_0 := (51 * deg) / (10 * deg)"),
            Region(id="r2", kind="math", page=1, x=20, y=25, operator="define", expression="dF := 30 * deg"),
            Region(id="r3", kind="math", page=1, x=20, y=35, operator="define", expression="j := sqrt(-1)"),
            Region(id="r4", kind="math", page=1, x=20, y=45, operator="define", expression="i := mrange(0, N_0)"),
            Region(id="r5", kind="math", page=1, x=20, y=55, operator="define", expression="I[i] := e^(j * i * dF)"),
            Region(id="r6", kind="math", page=1, x=20, y=65, operator="eval", expression="abs(I[3])"),
            Region(id="r7", kind="math", page=1, x=20, y=75, operator="define", expression="k := mrange(0, (6 * deg) / (3 * deg))"),
            Region(id="r8", kind="math", page=1, x=20, y=85, operator="define", expression="M[i, k] := i + 10 * k"),
            Region(id="r9", kind="math", page=1, x=20, y=95, operator="eval", expression="M[4, 2]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[4].result is not None and ev.regions[4].result.ok, ev.regions[4].result
    assert ev.regions[5].result is not None and ev.regions[5].result.ok
    assert math.isclose(float(ev.regions[5].result.value), 1.0, rel_tol=1e-9)
    assert ev.regions[7].result is not None and ev.regions[7].result.ok, ev.regions[7].result
    assert ev.regions[8].result is not None and ev.regions[8].result.ok
    assert math.isclose(float(ev.regions[8].result.value), 24.0, rel_tol=1e-9)


def test_in_v_sanitized_inch_unit_in_expression_and_result_unit() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="L := 6 * in_v"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="eval", expression="L", result_unit="mm"),
            Region(id="r3", kind="math", page=1, x=20, y=45, operator="eval", expression="0.179402221 * m", result_unit="in_v"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result is not None and ev.regions[1].result.ok
    assert math.isclose(float(ev.regions[1].result.value), 152.4, rel_tol=1e-6)
    assert ev.regions[2].result is not None and ev.regions[2].result.ok
    assert math.isclose(float(ev.regions[2].result.value), 7.06307957, rel_tol=1e-5)


def test_mcdx_bare_g_remaps_to_standard_gravity_while_explicit_unit_g_is_gram(tmp_path) -> None:
    import zipfile

    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=15, operator="define", expression="H := 0.013875 * m"),
            Region(id="r2", kind="math", page=1, x=20, y=30, operator="define", expression="V := sqrt(2 * g_0 * H)"),
            Region(id="r3", kind="math", page=1, x=20, y=45, operator="eval", expression="V", result_unit="m / s"),
            Region(id="r4", kind="math", page=1, x=20, y=60, operator="define", expression='m_s := 500 * __om_unit__("g")'),
            Region(id="r5", kind="math", page=1, x=20, y=75, operator="eval", expression="m_s", result_unit="kg"),
        ]
    )
    p_raw = tmp_path / "gravity_raw.mcdx"
    write_mcdx(ws, p_raw)
    # Simulate real-world Prime .mcdx where bare `g` is emitted with `label-is-contextual="true"` (no CONSTANT label)
    p_ctx = tmp_path / "gravity_ctx.mcdx"
    with zipfile.ZipFile(p_raw, "r") as zin, zipfile.ZipFile(p_ctx, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "mathcad/worksheet.xml":
                xml_s = data.decode("utf-8").replace(
                    'labels="CONSTANT" label-is-contextual="true" xml:space="preserve">g<',
                    'label-is-contextual="true" xml:space="preserve">g<',
                )
                data = xml_s.encode("utf-8")
            zout.writestr(item, data)
    ws_back = read_mcdx(p_ctx)
    ev = evaluate_worksheet(ws_back)
    assert ev.regions[2].result is not None and ev.regions[2].result.ok
    assert math.isclose(float(ev.regions[2].result.value), math.sqrt(2.0 * 9.80665 * 0.013875), rel_tol=1e-6)
    assert ev.regions[4].result is not None and ev.regions[4].result.ok
    assert math.isclose(float(ev.regions[4].result.value), 0.5, rel_tol=1e-9)

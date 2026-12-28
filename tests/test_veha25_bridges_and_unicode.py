"""Unit tests for milestone 25 globalDefine, Unicode indexing, mixed-unit match, and Floor/Ceil."""

from __future__ import annotations

import io
import zipfile

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def test_global_define_evaluated_before_spatial_regions(tmp_path) -> None:
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50" xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" left="10" top="10" actualWidth="120">
      <math><ml:eval><ml:apply><ml:mult /><ml:id labels="VARIABLE">Lspv</ml:id><ml:real>2</ml:real></ml:apply></ml:eval></math>
    </region>
    <region region-id="2" left="10" top="900" actualWidth="120">
      <math><ml:globalDefine><ml:id labels="VARIABLE">Lspv</ml:id><ml:real>40</ml:real></ml:globalDefine></math>
    </region>
  </regions>
</worksheet>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", ws_xml.encode("utf-8"))
        zf.writestr("mathcad/result.xml", b'<resultsList xmlns="http://schemas.mathsoft.com/result10" />')
    p = tmp_path / "global_def.mcdx"
    p.write_bytes(buf.getvalue())
    ws = read_mcdx(p)
    ev = evaluate_worksheet(ws)
    r1 = next(r for r in ev.regions if r.id == "r1")
    r2 = next(r for r in ev.regions if r.id == "r2")
    assert r2.operator == "global_define"
    assert r1.result.ok
    assert abs(float(r1.result.value) - 80.0) < 1e-9


def test_match_mixed_object_array_with_pint_quantities() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression='M := matrix([["L", 10], [20 * __om_unit__("m"), 1], [40 * __om_unit__("m"), 2]])'),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression='L0 := 40 * __om_unit__("m")'),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="match(L0, matcol(M, 0))[0]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[2].result.ok
    assert abs(float(ev.regions[2].result.value) - 2.0) < 1e-9


def test_unicode_diacritic_range_assignment_and_legacy_vector_call() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression='tw := matrix([[10 * __om_unit__("mm")], [20 * __om_unit__("mm")]])'),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="i := mrange(0, 1)"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="Mstål[i] := tw[i] * 3"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression='Mstål[1] / __om_unit__("mm")'),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression='tw(1) / __om_unit__("mm")'),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[2].result.ok
    assert ev.regions[3].result.ok
    assert abs(float(ev.regions[3].result.value) - 60.0) < 1e-9
    assert ev.regions[4].result.ok
    assert abs(float(ev.regions[4].result.value) - 20.0) < 1e-9


def test_program_setrow_handles_scalar_accumulator_and_floor_keeps_units() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="U",
                program_code="A ← 0\nfor i in mrange(0, 2)\n    matrow(A, i) ← i + 1\nA",
            ),
            Region(id="r2", kind="math", page=1, x=10, y=40, expression="U[2, 0]"),
            Region(id="r3", kind="math", page=1, x=10, y=60, expression='Floor(392.25 * __om_unit__("mm"), 50 * __om_unit__("mm"))', result_unit="mm"),
            Region(id="r4", kind="math", page=1, x=10, y=80, expression='Ceil(312 * __om_unit__("mm"), 50 * __om_unit__("mm"))', result_unit="mm"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 3.0) < 1e-9
    assert ev.regions[2].result.ok
    assert abs(float(ev.regions[2].result.value) - 350.0) < 1e-6
    assert ev.regions[3].result.ok
    assert abs(float(ev.regions[3].result.value) - 350.0) < 1e-6

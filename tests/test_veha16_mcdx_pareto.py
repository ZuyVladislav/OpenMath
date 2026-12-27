"""Regression tests for milestone 16 MCDX / evaluator systemic fixes."""

from __future__ import annotations

import math
import zipfile
from pathlib import Path

import numpy as np

from openmath.engine.builtins_mathcad import make_mathcad_builtins
from openmath.engine.evaluator import _mc_max, _mc_min, evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


def test_min_max_nested_object_arrays_with_quantities() -> None:
    ureg = get_ureg()
    arr = np.empty((2, 1), dtype=object)
    arr[0, 0] = np.array([ureg.Quantity(12.0, "kN*m"), ureg.Quantity(25.0, "kN*m")], dtype=object)
    arr[1, 0] = ureg.Quantity(30000.0, "N*m")

    mx = _mc_max(arr)
    mn = _mc_min(arr)
    assert math.isclose(mx.to("kN*m").magnitude, 30.0, rel_tol=1e-9)
    assert math.isclose(mn.to("kN*m").magnitude, 12.0, rel_tol=1e-9)


def test_string_builtins_respect_origin() -> None:
    b0 = make_mathcad_builtins(origin=0)
    assert b0["isstring"]("abc") == 1
    assert b0["isstring"](42) == 0
    assert b0["strlen"]("OpenMath") == 8
    assert b0["search"]("OpenMath", "Math") == 4
    assert b0["search"]("OpenMath", "xyz") == -1
    assert b0["substr"]("OpenMath", 4, 4) == "Math"
    assert b0["num2str"](3.5) == "3.5"
    assert math.isclose(b0["str2num"]("3,5"), 3.5)

    b1 = make_mathcad_builtins(origin=1)
    assert b1["search"]("OpenMath", "Math") == 5
    assert b1["substr"]("OpenMath", 5, 4) == "Math"


def test_lsolve_heterogeneous_object_array_with_1elem_ndarray() -> None:
    ureg = get_ureg()
    builtins = make_mathcad_builtins(origin=0)
    lsolve = builtins["lsolve"]

    A = np.empty((2, 2), dtype=object)
    A[0, 0] = ureg.Quantity(2.0, "N/m")
    A[0, 1] = ureg.Quantity(0.0, "N/m")
    A[1, 0] = ureg.Quantity(0.0, "N/m")
    A[1, 1] = ureg.Quantity(4.0, "N/m")

    b = np.empty((2, 1), dtype=object)
    b[0, 0] = ureg.Quantity(np.array([10.0]), "N")
    b[1, 0] = ureg.Quantity(np.array([[20.0]]), "N")

    x = lsolve(A, b)
    vals = [float(x[i].to("m").magnitude) for i in range(2)]
    assert math.isclose(vals[0], 5.0, rel_tol=1e-9)
    assert math.isclose(vals[1], 5.0, rel_tol=1e-9)


def test_solve_block_alias_vector_exposed_for_multi_target() -> None:
    ws = Worksheet(
        title="Solve Alias Vector",
        regions=[
            Region(
                id="sb1",
                kind="solve",
                alias="res1",
                solve_mode="find",
                guesses={"a": "1", "b": "1"},
                constraints=["2 * a + b = 7", "a - b = -1"],
                targets=["a", "b"],
            ),
            Region(id="m1", kind="math", expression="a1 := res1[0]", operator="define_eval"),
            Region(id="m2", kind="math", expression="b1 := res1[1]", operator="define_eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[0].result is not None and out.regions[0].result.ok
    assert out.regions[1].result is not None and out.regions[1].result.ok
    assert out.regions[2].result is not None and out.regions[2].result.ok
    assert math.isclose(float(out.regions[1].result.value), 2.0, rel_tol=1e-5)
    assert math.isclose(float(out.regions[2].result.value), 3.0, rel_tol=1e-5)


def test_reader_legacy_solveblock_symeval_and_cached_include(tmp_path: Path) -> None:
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" top="10" left="10" width="200">
      <reference item-idref="Rinc1" href="C:\\\\fake\\\\defs.mcdx"/>
    </region>
    <region region-id="2" top="40" left="10" width="220">
      <solveblock>
        <regions>
          <region region-id="3" top="0" left="0">
            <math>
              <ml:apply><ml:equal/>
                <ml:apply><ml:plus/><ml:id>k</ml:id><ml:id>u</ml:id></ml:apply>
                <ml:real>5</ml:real>
              </ml:apply>
            </math>
          </region>
          <region region-id="4" top="30" left="0">
            <math>
              <ml:apply><ml:equal/>
                <ml:apply><ml:minus/><ml:id>k</ml:id><ml:id>u</ml:id></ml:apply>
                <ml:real>1</ml:real>
              </ml:apply>
            </math>
          </region>
          <region region-id="5" top="60" left="0">
            <math>
              <ml:define>
                <ml:id>sol</ml:id>
                <ml:symEval>
                  <ml:apply>
                    <ml:id labels="KEYWORD">Find</ml:id>
                    <ml:sequence><ml:id>k</ml:id><ml:id>u</ml:id></ml:sequence>
                  </ml:apply>
                  <ml:command><ml:placeholder/></ml:command>
                  <ml:symResult><ml:real>0</ml:real></ml:symResult>
                </ml:symEval>
              </ml:define>
            </math>
          </region>
        </regions>
      </solveblock>
    </region>
    <region region-id="6" top="160" left="10" width="120">
      <math>
        <ml:eval><ml:apply><ml:plus/><ml:id>base_v</ml:id><ml:id>k</ml:id></ml:apply></ml:eval>
      </math>
    </region>
  </regions>
</worksheet>"""
    inc_xml = """<?xml version="1.0" encoding="utf-8"?>
<cachedWorksheet xmlns="http://schemas.mathsoft.com/worksheet50"
                 xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="0" top="10" left="10">
      <math>
        <ml:define><ml:id>base_v</ml:id><ml:real>10</ml:real></ml:define>
      </math>
    </region>
  </regions>
</cachedWorksheet>"""
    rels_xml = """<?xml version="1.0" encoding="utf-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="Rinc1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="/mathcad/include/include1.xml"/>
</Relationships>"""

    mcdx = tmp_path / "legacy_sb_inc.mcdx"
    with zipfile.ZipFile(mcdx, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", ws_xml.encode("utf-8"))
        zf.writestr("mathcad/_rels/worksheet.xml.rels", rels_xml.encode("utf-8"))
        zf.writestr("mathcad/include/include1.xml", inc_xml.encode("utf-8"))

    ws = read_mcdx(mcdx)
    out = evaluate_worksheet(ws)
    r6 = next(r for r in out.regions if r.id == "r6")
    assert r6.result is not None and r6.result.ok, r6.result
    assert math.isclose(float(r6.result.value), 13.0, rel_tol=1e-6)


def test_oscillatory_integral_completes_within_budget() -> None:
    ws = Worksheet(
        title="Oscillatory Integral",
        regions=[
            Region(
                id="i1",
                kind="math",
                expression="integrate(sin(400 * t) / (t + 1e-6), t, -0.5, 0.5)",
                operator="eval",
            )
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[0].result is not None
    assert out.regions[0].result.ok or out.regions[0].result.error is None
    assert math.isfinite(float(out.regions[0].result.value))

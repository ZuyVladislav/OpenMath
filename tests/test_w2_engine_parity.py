"""Synthetic regression tests for Wave 2 engine & MCDX reader parity improvements.

Covers all general Mathcad Prime semantics introduced in Wave 2 without bundling
any external third-party `.mcdx` files.
"""

from __future__ import annotations

import io
import math
import pathlib
import zipfile

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import write_excel_matrix
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def _write_mcdx(path: pathlib.Path, worksheet_xml: str, extra_files: dict[str, bytes] | None = None) -> pathlib.Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mathcad/worksheet.xml", worksheet_xml.encode("utf-8"))
        for name, data in (extra_files or {}).items():
            zf.writestr(name, data)
    return path


def test_sanitized_identifiers_units_and_no_false_pint_collisions(tmp_path: pathlib.Path):
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="1" left="10" top="10" width="200">
          <math>
            <ml:define><ml:id labels="VARIABLE">qG.k</ml:id><ml:apply><ml:scale/><ml:real>10</ml:real><ml:id labels="UNIT">kN</ml:id></ml:apply></ml:define>
          </math>
        </region>
        <region region-id="2" left="10" top="30" width="200">
          <math>
            <ml:define><ml:id labels="VARIABLE">fc.0.d</ml:id><ml:apply><ml:mult/><ml:real>1.5</ml:real><ml:id labels="VARIABLE">qG.k</ml:id></ml:apply></ml:define>
          </math>
        </region>
        <region region-id="3" left="10" top="50" width="200">
          <math>
            <ml:define><ml:id labels="VARIABLE">b</ml:id><ml:apply><ml:scale/><ml:real>12</ml:real><ml:id labels="UNIT">in</ml:id></ml:apply></ml:define>
          </math>
        </region>
        <region region-id="4" left="10" top="70" width="200">
          <math>
            <ml:define><ml:id labels="VARIABLE">gamma</ml:id><ml:apply><ml:scale/><ml:real>150</ml:real><ml:id labels="UNIT">pcf</ml:id></ml:apply></ml:define>
          </math>
        </region>
        <region region-id="5" left="10" top="90" width="200">
          <math>
            <ml:eval><ml:apply><ml:mult/><ml:apply><ml:pow/><ml:id labels="VARIABLE">b</ml:id><ml:real>2</ml:real></ml:apply><ml:id labels="VARIABLE">gamma</ml:id></ml:apply><ml:unitOverride><ml:id labels="UNIT">plf</ml:id></ml:unitOverride></ml:eval>
          </math>
        </region>
        <region region-id="6" left="10" top="110" width="200">
          <math>
            <ml:define><ml:id labels="VARIABLE">T;in</ml:id><ml:apply><ml:scale/><ml:real>60</ml:real><ml:id labels="UNIT">°C</ml:id></ml:apply></ml:define>
          </math>
        </region>
        <region region-id="7" left="10" top="130" width="200">
          <math>
            <ml:define><ml:id labels="VARIABLE">T;out</ml:id><ml:apply><ml:scale/><ml:real>25</ml:real><ml:id labels="UNIT">°C</ml:id></ml:apply></ml:define>
          </math>
        </region>
        <region region-id="8" left="10" top="150" width="200">
          <math>
            <ml:eval><ml:apply><ml:minus/><ml:id labels="VARIABLE">T;in</ml:id><ml:id labels="VARIABLE">T;out</ml:id></ml:apply></ml:eval>
          </math>
        </region>
        <region region-id="9" left="10" top="170" width="200">
          <math>
            <ml:eval><ml:id labels="VARIABLE">nb</ml:id></ml:eval>
          </math>
        </region>
      </regions>
    </worksheet>"""
    p = _write_mcdx(tmp_path / "units_ids.mcdx", ws_xml)
    ev = evaluate_worksheet(read_mcdx(p))
    by_id = {r.id: r for r in ev.regions}

    # fc.0.d = 15 kN -> coherent base SI = 15000 N in mcdx without unitOverride
    assert by_id["r2"].result and by_id["r2"].result.ok
    assert math.isclose(float(by_id["r2"].result.value), 15000.0, rel_tol=1e-4)

    # (12 in)^2 * 150 pcf = 1 ft^2 * 150 lbf/ft^3 = 150 plf
    assert by_id["r5"].result and by_id["r5"].result.ok
    assert math.isclose(float(by_id["r5"].result.value), 150.0, rel_tol=1e-4)

    # 60 degC - 25 degC = 35 K
    assert by_id["r8"].result and by_id["r8"].result.ok
    assert math.isclose(float(by_id["r8"].result.value), 35.0, rel_tol=1e-4)

    # Undefined variable `nb` must NOT resolve to Pint nanobarn
    assert by_id["r9"].result and not by_id["r9"].result.ok
    assert "Undefined variable" in (by_id["r9"].result.error or "")


def test_percent_product_inline_if_and_spec_table(tmp_path: pathlib.Path):
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="1" left="10" top="10" width="200">
          <spec-table>
            <math>
              <ml:define>
                <ml:id labels="VARIABLE">Force</ml:id>
                <ml:apply>
                  <ml:scale/>
                  <ml:matrix rows="2" cols="1"><ml:real>10</ml:real><ml:real>20</ml:real></ml:matrix>
                  <ml:id labels="UNIT">kN</ml:id>
                </ml:apply>
              </ml:define>
            </math>
            <math>
              <ml:define>
                <ml:id labels="VARIABLE">Tag</ml:id>
                <ml:apply>
                  <ml:scale/>
                  <ml:matrix rows="2" cols="1"><ml:str>A</ml:str><ml:str>B</ml:str></ml:matrix>
                  <ml:placeholder/>
                </ml:apply>
              </ml:define>
            </math>
          </spec-table>
        </region>
        <region region-id="2" left="10" top="40" width="200">
          <math>
            <ml:eval><ml:apply><ml:mult/><ml:apply><ml:percent/><ml:real>25</ml:real></ml:apply><ml:apply><ml:id>max</ml:id><ml:id>Force</ml:id></ml:apply></ml:apply><ml:unitOverride><ml:id labels="UNIT">kN</ml:id></ml:unitOverride></ml:eval>
          </math>
        </region>
        <region region-id="3" left="10" top="70" width="200">
          <math>
            <ml:eval>
              <ml:apply>
                <ml:product/>
                <ml:lambda><ml:boundVars><ml:id>k</ml:id></ml:boundVars><ml:id>k</ml:id></ml:lambda>
                <ml:lowerBound><ml:real>1</ml:real></ml:lowerBound>
                <ml:upperBound><ml:real>5</ml:real></ml:upperBound>
              </ml:apply>
            </ml:eval>
          </math>
        </region>
        <region region-id="4" left="10" top="100" width="200">
          <math>
            <ml:define>
              <ml:id>res</ml:id>
              <ml:eval>
                <ml:if>
                  <ml:test><ml:apply><ml:equal/><ml:apply><ml:id>rows</ml:id><ml:id>Force</ml:id></ml:apply><ml:real>2</ml:real></ml:apply></ml:test>
                  <ml:then><ml:program><ml:localDefine><ml:id>res</ml:id><ml:real>99</ml:real></ml:localDefine></ml:program></ml:then>
                  <ml:else><ml:program><ml:localDefine><ml:id>res</ml:id><ml:real>0</ml:real></ml:localDefine></ml:program></ml:else>
                </ml:if>
              </ml:eval>
            </ml:define>
          </math>
        </region>
      </regions>
    </worksheet>"""
    p = _write_mcdx(tmp_path / "tags_table.mcdx", ws_xml)
    ev = evaluate_worksheet(read_mcdx(p))
    by_id = {r.id: r for r in ev.regions}

    # 25% * max(10 kN, 20 kN) = 5 kN
    assert by_id["r2"].result and by_id["r2"].result.ok
    assert math.isclose(float(by_id["r2"].result.value), 5.0, rel_tol=1e-6)

    # prod_{k=1..5} k = 120
    assert by_id["r3"].result and by_id["r3"].result.ok
    assert math.isclose(float(by_id["r3"].result.value), 120.0, rel_tol=1e-6)

    # inline if -> 99
    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 99.0, rel_tol=1e-6)


def test_excel_component_cached_outputs(tmp_path: pathlib.Path):
    xlsx_path = tmp_path / "embed.xlsx"
    write_excel_matrix(xlsx_path, [[10.0], [20.0], [30.0]])
    xlsx_bytes = xlsx_path.read_bytes()

    rels_xml = """<?xml version="1.0" encoding="utf-8"?>
    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
      <Relationship Id="Rx1" Type="http://schemas.mathsoft.com/excel" Target="excel/sheet1.xlsx"/>
    </Relationships>"""

    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="1" left="10" top="10" width="300">
          <excelComponent>
            <regions>
              <region region-id="2" left="0" top="0" width="200">
                <excelTable item-idref="Rx1"/>
              </region>
              <region region-id="3" left="0" top="40" width="200">
                <math>
                  <ml:define>
                    <ml:id>vec</ml:id>
                    <ml:apply><ml:indexer/><ml:id>excel</ml:id><ml:str>A1:A3</ml:str></ml:apply>
                  </ml:define>
                </math>
              </region>
            </regions>
          </excelComponent>
        </region>
        <region region-id="4" left="10" top="80" width="200">
          <math>
            <ml:eval><ml:apply><ml:id>mean</ml:id><ml:id>vec</ml:id></ml:apply></ml:eval>
          </math>
        </region>
      </regions>
    </worksheet>"""

    p = _write_mcdx(
        tmp_path / "excel_comp.mcdx",
        ws_xml,
        extra_files={
            "mathcad/_rels/worksheet.xml.rels": rels_xml.encode("utf-8"),
            "mathcad/excel/sheet1.xlsx": xlsx_bytes,
        },
    )
    ev = evaluate_worksheet(read_mcdx(p))
    r4 = next(r for r in ev.regions if r.id == "r4")
    assert r4.result and r4.result.ok
    assert math.isclose(float(r4.result.value), 20.0, rel_tol=1e-6)


def test_program_autogrow_trycatch_and_destructuring(tmp_path: pathlib.Path):
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="1" left="10" top="10" width="250">
          <math>
            <ml:define>
              <ml:matrix rows="2" cols="1"><ml:id>Xs</ml:id><ml:id>cnt</ml:id></ml:matrix>
              <ml:program>
                <ml:program>
                  <ml:for>
                    <ml:id>i</ml:id>
                    <ml:range><ml:real>0</ml:real><ml:real>3</ml:real></ml:range>
                    <ml:tryCatch>
                      <ml:localDefine><ml:apply><ml:indexer/><ml:id>A</ml:id><ml:id>i</ml:id></ml:apply><ml:apply><ml:mult/><ml:id>i</ml:id><ml:real>2</ml:real></ml:apply></ml:localDefine>
                      <ml:localDefine><ml:apply><ml:indexer/><ml:id>A</ml:id><ml:id>i</ml:id></ml:apply><ml:real>-1</ml:real></ml:localDefine>
                    </ml:tryCatch>
                  </ml:for>
                </ml:program>
                <ml:matrix rows="2" cols="1"><ml:id>A</ml:id><ml:apply><ml:id>rows</ml:id><ml:id>A</ml:id></ml:apply></ml:matrix>
              </ml:program>
            </ml:define>
          </math>
        </region>
        <region region-id="2" left="10" top="90" width="200">
          <math><ml:eval><ml:apply><ml:indexer/><ml:id>Xs</ml:id><ml:real>3</ml:real></ml:apply></ml:eval></math>
        </region>
        <region region-id="3" left="10" top="120" width="200">
          <math><ml:eval><ml:id>cnt</ml:id></ml:eval></math>
        </region>
      </regions>
    </worksheet>"""
    p = _write_mcdx(tmp_path / "prog_destr.mcdx", ws_xml)
    ev = evaluate_worksheet(read_mcdx(p))
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r2"].result and by_id["r2"].result.ok
    assert math.isclose(float(by_id["r2"].result.value), 6.0, rel_tol=1e-6)
    assert by_id["r3"].result and by_id["r3"].result.ok
    assert math.isclose(float(by_id["r3"].result.value), 4.0, rel_tol=1e-6)


def test_vector_norm_dot_product_partial_unit_override_and_complex_range():
    ws = Worksheet(
        metadata={"source_format": "mcdx"},
        regions=[
            Region(id="r1", kind="math", y=10, expression="u := matrix([[3], [4], [0]])", operator="define"),
            Region(id="r2", kind="math", y=20, expression="v := matrix([[1], [2], [5]])", operator="define"),
            Region(id="r3", kind="math", y=30, expression="abs(u)", operator="eval"),
            Region(id="r4", kind="math", y=40, expression="u * v", operator="eval"),
            Region(id="r5", kind="math", y=50, expression="P := 2.5 * mA * 4 * V", operator="define_eval", result_unit="mA"),
            Region(id="r6", kind="math", y=60, expression="j := sqrt(-1)", operator="define"),
            Region(id="r7", kind="math", y=70, expression="k := mrange(0, 2)", operator="define"),
            Region(id="r8", kind="math", y=80, expression="Z[k] := 3 + j * (k + 4)", operator="define"),
            Region(id="r9", kind="math", y=90, expression="abs(Z[0])", operator="eval"),
            # Heterogeneous Quantity matrix inversion + multiplication
            Region(id="r10", kind="math", y=100, expression="M := matrix([[2, 0 * V^2], [0 * V^2, 4 * V^4]])", operator="define"),
            Region(id="r11", kind="math", y=110, expression="rhs := matrix([[6 * mA], [8 * mA * V^2]])", operator="define"),
            Region(id="r12", kind="math", y=120, expression="sol := (M)**(-1) * rhs", operator="define"),
            Region(id="r13", kind="math", y=130, expression="sol[0]", operator="eval", result_unit="mA"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    # Vector Euclidean norm |u| = 5
    assert by_id["r3"].result and by_id["r3"].result.ok
    assert math.isclose(float(by_id["r3"].result.value), 5.0, rel_tol=1e-6)

    # Vector dot product u * v = 3*1 + 4*2 + 0*5 = 11
    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 11.0, rel_tol=1e-6)

    # Partial unitOverride: 2.5 mA * 4 V = 10 mA·V -> magnitude 10.0
    assert by_id["r5"].result and by_id["r5"].result.ok
    assert math.isclose(float(by_id["r5"].result.value), 10.0, rel_tol=1e-6)

    # Complex sqrt(-1) + complex range array: |3 + 4j| = 5
    assert by_id["r9"].result and by_id["r9"].result.ok
    assert math.isclose(float(by_id["r9"].result.value), 5.0, rel_tol=1e-6)

    # Heterogeneous Quantity matrix inversion: (2)^-1 * 6 mA = 3 mA
    assert by_id["r13"].result and by_id["r13"].result.ok
    assert math.isclose(float(by_id["r13"].result.value), 3.0, rel_tol=1e-6)

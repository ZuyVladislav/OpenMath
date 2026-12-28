"""Unit tests for the Mathcad 12/13/14/15 (.xmcd XML) importer."""

from __future__ import annotations

import pathlib

from fastapi.testclient import TestClient
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.server import create_app
from openmath.xmcd import inspect_xmcd, parse_xmcd_xml, read_xmcd_with_cached_results

_SAMPLE_XMCD = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<worksheet version="3.0.3"
  xmlns="http://schemas.mathsoft.com/worksheet30"
  xmlns:ws="http://schemas.mathsoft.com/worksheet30"
  xmlns:ml="http://schemas.mathsoft.com/math30"
  xmlns:u="http://schemas.mathsoft.com/units10"
  xmlns:p="http://schemas.mathsoft.com/provenance10">
  <metadata>
    <generator>Mathcad Professional 15.0</generator>
    <userData>
      <title>Расчет балки MC15</title>
      <author>Инженер</author>
    </userData>
  </metadata>
  <settings>
    <presentation>
      <pageModel paper-code="A4" orientation="portrait"/>
      <general precision="3"/>
    </presentation>
    <calculation>
      <builtInVariables array-origin="1"/>
      <units>
        <currentUnitSystem name="si"/>
      </units>
    </calculation>
  </settings>
  <regions>
    <region region-id="1" left="36" top="18" width="240">
      <text><p style="Heading 1">Исходные данные</p></text>
    </region>
    <region region-id="2" left="36" top="54" width="120">
      <math><ml:define><ml:id>L</ml:id><ml:apply><ml:scale/><ml:real>4</ml:real><ml:id labels="UNIT">m</ml:id></ml:apply></ml:define></math>
    </region>
    <region region-id="3" left="36" top="80" width="120">
      <math><ml:define><ml:id>F</ml:id><ml:apply><ml:scale/><ml:real>10</ml:real><ml:id labels="UNIT">kN</ml:id></ml:apply></ml:define></math>
    </region>
    <region region-id="4" left="36" top="106" width="160">
      <math>
        <ml:define>
          <ml:id subscript="max">M</ml:id>
          <ml:apply><ml:div/><ml:apply><ml:mult/><ml:id>F</ml:id><ml:id>L</ml:id></ml:apply><ml:real>4</ml:real></ml:apply>
        </ml:define>
      </math>
    </region>
    <region region-id="5" left="36" top="132" width="180">
      <math>
        <ml:eval>
          <ml:id subscript="max">M</ml:id>
          <ml:unitOverride><u:unitMonomial><u:unitReference unit="kilonewton"/><u:unitReference unit="meter"/></u:unitMonomial></ml:unitOverride>
          <ml:result>
            <ml:unitedValue>
              <ml:real>10</ml:real>
              <u:unitMonomial><u:unitReference unit="kilonewton"/><u:unitReference unit="meter"/></u:unitMonomial>
            </ml:unitedValue>
          </ml:result>
        </ml:eval>
      </math>
    </region>
    <region region-id="6" left="36" top="160" width="140">
      <math>
        <ml:define>
          <ml:id>A</ml:id>
          <ml:matrix rows="2" cols="2">
            <ml:real>1</ml:real>
            <ml:real>3</ml:real>
            <ml:real>2</ml:real>
            <ml:real>4</ml:real>
          </ml:matrix>
        </ml:define>
      </math>
    </region>
    <region region-id="7" left="36" top="200" width="140">
      <math>
        <ml:eval>
          <ml:apply><ml:determinant/><ml:id>A</ml:id></ml:apply>
          <ml:result><ml:real>-2</ml:real></ml:result>
        </ml:eval>
      </math>
    </region>
    <region region-id="8" left="36" top="240" width="220">
      <math>
        <ml:define>
          <ml:function><ml:id>clamp_pos</ml:id><ml:boundVars><ml:id>v</ml:id></ml:boundVars></ml:function>
          <ml:program>
            <ml:if>
              <ml:apply><ml:greaterThan/><ml:id>v</ml:id><ml:real>0</ml:real></ml:apply>
              <ml:return><ml:id>v</ml:id></ml:return>
              <ml:otherwise><ml:real>0</ml:real></ml:otherwise>
            </ml:if>
          </ml:program>
        </ml:define>
      </math>
    </region>
    <region region-id="9" left="36" top="300" width="140">
      <math><ml:eval><ml:apply><ml:id>clamp_pos</ml:id><ml:real>-5</ml:real></ml:apply><ml:result><ml:real>0</ml:real></ml:result></ml:eval></math>
    </region>
    <region region-id="10" left="36" top="330" width="120">
      <math><ml:define><ml:id>x</ml:id><ml:real>1</ml:real></ml:define></math>
    </region>
    <region region-id="11" left="36" top="350" width="120">
      <math><ml:define><ml:id>y</ml:id><ml:real>1</ml:real></ml:define></math>
    </region>
    <region region-id="12" left="36" top="370" width="80">
      <math><ml:id>Given</ml:id></math>
    </region>
    <region region-id="13" left="36" top="390" width="120">
      <math><ml:apply><ml:equal/><ml:apply><ml:plus/><ml:id>x</ml:id><ml:id>y</ml:id></ml:apply><ml:real>5</ml:real></ml:apply></math>
    </region>
    <region region-id="14" left="36" top="410" width="120">
      <math><ml:apply><ml:equal/><ml:apply><ml:minus/><ml:id>x</ml:id><ml:id>y</ml:id></ml:apply><ml:real>1</ml:real></ml:apply></math>
    </region>
    <region region-id="15" left="36" top="430" width="160">
      <math>
        <ml:eval>
          <ml:apply><ml:id>Find</ml:id><ml:sequence><ml:id>x</ml:id><ml:id>y</ml:id></ml:sequence></ml:apply>
          <ml:result><ml:matrix rows="2" cols="1"><ml:real>3</ml:real><ml:real>2</ml:real></ml:matrix></ml:result>
        </ml:eval>
      </math>
    </region>
    <region region-id="16" left="36" top="470" width="220">
      <area>
        <regions>
          <region region-id="17" left="36" top="10" width="140">
            <math>
              <ml:symEval>
                <ml:apply><ml:plus/><ml:id>x</ml:id><ml:id>x</ml:id></ml:apply>
                <ml:command><ml:keyword>simplify</ml:keyword></ml:command>
                <ml:symResult><ml:apply><ml:mult/><ml:real>2</ml:real><ml:id>x</ml:id></ml:apply></ml:symResult>
              </ml:symEval>
            </math>
          </region>
        </regions>
      </area>
    </region>
  </regions>
</worksheet>
"""


def test_parse_xmcd_metadata_and_regions() -> None:
    ws = parse_xmcd_xml(_SAMPLE_XMCD, source_file="beam_mc15.xmcd")
    assert ws.title == "Расчет балки MC15"
    assert ws.author == "Инженер"
    assert ws.page_settings.origin == 1
    assert ws.page_settings.precision == 3
    assert ws.metadata["source_format"] == "xmcd"
    assert ws.regions[0].kind == "text"
    assert ws.regions[0].text_style == "heading"
    assert ws.regions[0].text == "Исходные данные"
    # 36 pt == 12.7 mm
    assert abs(ws.regions[0].x - 12.7) < 0.05

    # Program region parsed
    progs = [r for r in ws.regions if r.kind == "program"]
    assert len(progs) == 1
    assert "clamp_pos(v)" in progs[0].program_target
    assert "return v" in progs[0].program_code

    # Flat Given ... Find solve block folded into a single solve region
    solves = [r for r in ws.regions if r.kind == "solve"]
    assert len(solves) == 1
    assert solves[0].solve_mode == "find"
    assert solves[0].targets == ["x", "y"]
    assert len(solves[0].constraints) == 2

    # Area region unwrapped, symResult excluded from expression
    sym_regs = [r for r in ws.regions if r.operator == "symbolic"]
    assert len(sym_regs) == 1
    assert "simplify" in sym_regs[0].expression
    assert "2 * x" not in sym_regs[0].expression


def test_parse_and_evaluate_xmcd_parity() -> None:
    ws = parse_xmcd_xml(_SAMPLE_XMCD)
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    # M_max = 10 kN * 4 m / 4 = 10 kN*m
    m_eval = by_id["x5"]
    assert m_eval.result is not None and m_eval.result.ok
    assert float(m_eval.result.value) == pytest.approx(10.0, rel=1e-6)
    assert "kN" in m_eval.result_unit and "m" in m_eval.result_unit

    # det([[1, 2], [3, 4]]) == -2 (verifies column-major matrix decoding)
    det_eval = by_id["x7"]
    assert det_eval.result is not None and det_eval.result.ok
    assert float(det_eval.result.value) == pytest.approx(-2.0, rel=1e-6)

    # Program call clamp_pos(-5) == 0
    prog_eval = by_id["x9"]
    assert prog_eval.result is not None and prog_eval.result.ok
    assert float(prog_eval.result.value) == pytest.approx(0.0, abs=1e-9)

    # Solve block: x + y = 5, x - y = 1 -> x = 3, y = 2
    sb = by_id["x15"]
    assert sb.result is not None and sb.result.ok
    assert sb.result.solved_variables is not None
    assert float(sb.result.solved_variables["x"]["value"]) == pytest.approx(3.0, rel=1e-4)
    assert float(sb.result.solved_variables["y"]["value"]) == pytest.approx(2.0, rel=1e-4)


def test_read_xmcd_cached_and_inspect(tmp_path: pathlib.Path) -> None:
    xmcd_file = tmp_path / "sample.xmcd"
    xmcd_file.write_text(_SAMPLE_XMCD, encoding="utf-8")

    ws, cached = read_xmcd_with_cached_results(xmcd_file)
    assert len(ws.regions) >= 10
    assert cached["x5"] == ("10", "kN*m")
    assert cached["x7"] == ("-2", "")

    info = inspect_xmcd(xmcd_file)
    assert info["format"] == "xmcd"
    assert info["program_count"] == 1
    assert info["solve_count"] == 1
    assert info["cached_results_count"] >= 3


def test_xmcd_api_endpoints() -> None:
    client = TestClient(create_app())
    r_imp = client.post(
        "/api/import/xmcd",
        files={"file": ("beam.xmcd", _SAMPLE_XMCD.encode("utf-8"), "application/xml")},
    )
    assert r_imp.status_code == 200
    payload = r_imp.json()
    assert payload["title"] == "Расчет балки MC15"
    assert payload["metadata"]["source_format"] == "xmcd"

    r_ins = client.post(
        "/api/inspect/xmcd",
        files={"file": ("beam.xmcd", _SAMPLE_XMCD.encode("utf-8"), "application/xml")},
    )
    assert r_ins.status_code == 200
    ins = r_ins.json()
    assert ins["format"] == "xmcd"
    assert ins["solve_count"] == 1


def test_xmcd_provenance_comment_symeval_define_and_percent_id() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<worksheet version="3.0.3"
  xmlns="http://schemas.mathsoft.com/worksheet30"
  xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="10" top="10" width="120">
      <math>
        <ml:provenance expr-id="1">
          <originRef><hash/></originRef>
          <parentRef/>
          <comment/>
          <originComment/>
          <contentHash/>
          <ml:define>
            <ml:id>A</ml:id>
            <ml:matrix rows="2" cols="2">
              <ml:real>1</ml:real><ml:real>0</ml:real>
              <ml:real>0</ml:real><ml:real>4</ml:real>
            </ml:matrix>
          </ml:define>
        </ml:provenance>
      </math>
    </region>
    <region region-id="2" left="10" top="40" width="120">
      <math>
        <ml:define>
          <ml:id>L</ml:id>
          <ml:symEval>
            <ml:apply><ml:minus/><ml:id>A</ml:id><ml:apply><ml:id>identity</ml:id><ml:real>2</ml:real></ml:apply></ml:apply>
            <ml:symResult><ml:matrix rows="2" cols="2"><ml:real>0</ml:real><ml:real>0</ml:real><ml:real>0</ml:real><ml:real>3</ml:real></ml:matrix></ml:symResult>
          </ml:symEval>
        </ml:define>
      </math>
    </region>
    <region region-id="3" left="10" top="70" width="120">
      <math><ml:eval><ml:apply><ml:id>rank</ml:id><ml:id>L</ml:id></ml:apply></ml:eval></math>
    </region>
    <region region-id="4" left="10" top="100" width="120">
      <math><ml:define><ml:id subscript="N%">eta</ml:id><ml:real>92</ml:real></ml:define></math>
    </region>
    <region region-id="5" left="10" top="130" width="120">
      <math><ml:eval><ml:apply><ml:div/><ml:id subscript="N%">eta</ml:id><ml:real>100</ml:real></ml:apply></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    ev = evaluate_worksheet(parse_xmcd_xml(xml))
    by_id = {r.id: r for r in ev.regions}
    assert by_id["x3"].result is not None and by_id["x3"].result.ok
    assert float(by_id["x3"].result.value) == pytest.approx(1.0, abs=1e-6)
    assert by_id["x5"].result is not None and by_id["x5"].result.ok
    assert float(by_id["x5"].result.value) == pytest.approx(0.92, abs=1e-6)


def test_xmcd_resultformat_bounds_and_hyphen_id() -> None:
    xml = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<worksheet version="3.0.3"
  xmlns="http://schemas.mathsoft.com/worksheet30"
  xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="10" top="10" width="120">
      <math>
        <ml:provenance expr-id="1">
          <originRef><hash/></originRef>
          <parentRef/>
          <comment/>
          <originComment/>
          <contentHash/>
          <ml:define><ml:id>P_base</ml:id><ml:real>40</ml:real></ml:define>
        </ml:provenance>
        <resultFormat/>
      </math>
    </region>
    <region region-id="2" left="10" top="30" width="120">
      <math><ml:eval><ml:id>P_base</ml:id></ml:eval></math>
    </region>
    <region region-id="3" left="10" top="50" width="120">
      <math><ml:define><ml:id>Кол-во узлов</ml:id><ml:real>7</ml:real></ml:define></math>
    </region>
    <region region-id="4" left="10" top="70" width="120">
      <math><ml:eval><ml:id>Кол-во узлов</ml:id></ml:eval></math>
    </region>
    <region region-id="5" left="10" top="90" width="160">
      <math>
        <ml:eval>
          <ml:apply>
            <ml:summation/>
            <ml:lambda><ml:boundVars><ml:id>k</ml:id></ml:boundVars><ml:id>k</ml:id></ml:lambda>
            <ml:bounds><ml:real>1</ml:real><ml:real>4</ml:real></ml:bounds>
          </ml:apply>
        </ml:eval>
      </math>
    </region>
    <region region-id="6" left="10" top="120" width="160">
      <math>
        <ml:eval>
          <ml:apply>
            <ml:integral/>
            <ml:lambda><ml:boundVars><ml:id>x</ml:id></ml:boundVars><ml:apply><ml:mult/><ml:real>2</ml:real><ml:id>x</ml:id></ml:apply></ml:lambda>
            <ml:bounds><ml:real>0</ml:real><ml:real>3</ml:real></ml:bounds>
          </ml:apply>
        </ml:eval>
      </math>
    </region>
  </regions>
</worksheet>
"""
    ev = evaluate_worksheet(parse_xmcd_xml(xml))
    by_id = {r.id: r for r in ev.regions}
    assert by_id["x2"].result is not None and by_id["x2"].result.ok
    assert float(by_id["x2"].result.value) == pytest.approx(40.0, abs=1e-6)
    assert by_id["x4"].result is not None and by_id["x4"].result.ok
    assert float(by_id["x4"].result.value) == pytest.approx(7.0, abs=1e-6)
    assert by_id["x5"].result is not None and by_id["x5"].result.ok
    assert float(by_id["x5"].result.value) == pytest.approx(10.0, abs=1e-6)
    assert by_id["x6"].result is not None and by_id["x6"].result.ok
    assert float(by_id["x6"].result.value) == pytest.approx(9.0, abs=1e-4)



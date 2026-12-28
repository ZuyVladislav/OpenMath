"""Tests for lossless .omath -> .mcdx -> .omath round-trip (matrices, Area, units, plots, XSD) and corpus parity fixes."""

from __future__ import annotations

import pathlib
import zipfile

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import excel_sandbox_context
from openmath.mcdx.exporter import export_mcdx, verify_mcdx_roundtrip
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet
from openmath.xmcd.reader import read_xmcd


def test_lossless_mcdx_roundtrip_matrices_area_units_and_plots(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Beam & Matrix Roundtrip",
        author="Vladislav Zyuzin",
        regions=[
            Region(id="t1", kind="text", page=1, x=20, y=15, width=160, text="1. Исходные данные"),
            Region(id="m1", kind="math", page=1, x=20, y=30, width=90, expression="q := 14*kN/m"),
            Region(id="m2", kind="math", page=1, x=115, y=30, width=70, expression="L := 4.5*m"),
            Region(
                id="a1",
                kind="area",
                page=1,
                x=20,
                y=45,
                width=165,
                area_title="Промежуточные вычисления",
                area_collapsed=True,
                area_hide_on_export=True,
                area_height_mm=45.0,
            ),
            Region(
                id="m3",
                kind="math",
                page=1,
                x=20,
                y=95,
                width=140,
                expression="M_max := q * L^2 / 8",
                result_unit="kN*m",
            ),
            Region(
                id="m4",
                kind="math",
                page=1,
                x=20,
                y=115,
                width=140,
                expression="K := matrix([[10, -2], [-2, 6]])",
            ),
            Region(
                id="m5",
                kind="math",
                page=1,
                x=20,
                y=145,
                width=120,
                expression="d_K := det(K)",
            ),
            Region(
                id="p1",
                kind="plot",
                page=1,
                x=20,
                y=165,
                width=160,
                plot_type="xy",
                plot_title="Эпюра M(x)",
                plot_exprs=["q * x * (L - x) / 2"],
                plot_var="x",
                x_min="0",
                x_max="4.5",
                log_x=False,
                log_y=False,
            ),
            Region(
                id="p2",
                kind="plot",
                page=2,
                x=20,
                y=20,
                width=160,
                plot_type="surface3d",
                plot_title="Поверхность w(x, y)",
                plot_exprs=["sin(x) * cos(y)"],
                plot_var="x",
                plot_var_y="y",
                x_min="0",
                x_max="3.14",
                y_min="0",
                y_max="3.14",
                z_unit="mm",
            ),
        ],
    )

    out_mcdx = tmp_path / "beam_roundtrip.mcdx"
    exp = export_mcdx(ws, out_mcdx, evaluate_first=True, validate_xsd=True)
    assert exp["valid"] is True
    assert not exp["errors"]

    # Check cached matrix & compound unit inside result.xml
    with zipfile.ZipFile(out_mcdx, "r") as zf:
        res_xml = zf.read("mathcad/result.xml").decode("utf-8")
        assert "<ml:matrix" in res_xml
        assert "kilonewton" in res_xml and "meter" in res_xml

    rt = verify_mcdx_roundtrip(ws)
    assert rt["ok"] is True, f"Round-trip failed: {rt}"
    assert rt["xsd_valid"] is True
    assert rt["math_checked"] == 5 and rt["math_matched"] == 5
    assert rt["plots_orig"] == 2 and rt["plots_rt"] == 2
    assert rt["areas_orig"] == 1 and rt["areas_rt"] == 1

    # Verify detailed Area & Plot attributes preserved on re-import
    reimported = read_mcdx(out_mcdx)
    areas = [r for r in reimported.regions if r.kind == "area"]
    assert len(areas) == 1
    assert areas[0].area_title == "Промежуточные вычисления"
    assert areas[0].area_collapsed is True
    assert areas[0].area_hide_on_export is True

    plots = [r for r in reimported.regions if r.kind == "plot"]
    assert plots[0].plot_type == "xy" and plots[0].x_max == "4.5"
    assert plots[1].plot_type == "surface3d" and plots[1].plot_var_y == "y" and plots[1].z_unit == "mm"


def test_mcdx_bound_params_no_constant_shadowing_and_limit_parser() -> None:
    from openmath.mcdx.reader import _parse_ml_node

    # Function formal parameter `c` must not be rewritten to speed-of-light `c_0`
    xml_fn = etree.fromstring(
        '<ml:define xmlns:ml="http://schemas.mathsoft.com/math50">'
        '  <ml:function>'
        '    <ml:id labels="FUNCTION">RQ</ml:id>'
        '    <ml:boundVars>'
        '      <ml:id labels="VARIABLE">a</ml:id>'
        '      <ml:id labels="VARIABLE">b</ml:id>'
        '      <ml:id labels="CONSTANT">c</ml:id>'
        '    </ml:boundVars>'
        '  </ml:function>'
        '  <ml:apply><ml:plus/><ml:id labels="VARIABLE">a</ml:id><ml:id labels="CONSTANT">c</ml:id></ml:apply>'
        '</ml:define>'
    )
    parsed_fn = _parse_ml_node(xml_fn)
    assert "c_0" not in parsed_fn
    assert parsed_fn == "RQ(a, b, c) := a + c"

    # <ml:limit> with <ml:lambda> must emit valid comma-separated `limit(body, var, target)`
    xml_lim = etree.fromstring(
        '<ml:apply xmlns:ml="http://schemas.mathsoft.com/math50">'
        '  <ml:limit/>'
        '  <ml:lambda>'
        '    <ml:boundVars><ml:id labels="VARIABLE">x</ml:id></ml:boundVars>'
        '    <ml:apply><ml:div/><ml:apply><ml:id labels="FUNCTION">sin</ml:id><ml:id labels="VARIABLE">x</ml:id></ml:apply><ml:id labels="VARIABLE">x</ml:id></ml:apply>'
        '  </ml:lambda>'
        '  <ml:real>0</ml:real>'
        '</ml:apply>'
    )
    assert _parse_ml_node(xml_lim) == "limit((sin(x)) / (x), x, 0)"


def test_readfile_complex_zero_imag_and_2d_range_complex_and_xmcd_ifthen(tmp_path: pathlib.Path) -> None:
    # 1. READFILE parses '(0.98987-0j)' cleanly as real float array and feeds 2D range assignment
    prn = tmp_path / "ze1.PRN"
    prn.write_text("(0.9898745-0j)\n(-0.141668-0j)\n", encoding="utf-8")
    ws = Worksheet(
        title="PRN Complex & Range",
        regions=[
            Region(id="r1", kind="math", expression='v := READFILE("ze1.PRN", "delimited")'),
            Region(id="r2", kind="math", expression="l := mrange(0, 1)"),
            Region(id="r3", kind="math", expression="p[l, 0] := v[l]"),
            Region(id="r4", kind="math", expression="p[0, 0]"),
        ],
    )
    with excel_sandbox_context(tmp_path):
        ev = evaluate_worksheet(ws)
    assert ev.regions[3].result is not None and ev.regions[3].result.ok
    assert abs(float(ev.regions[3].result.value) - 0.9898745) < 1e-5

    # 2. Mathcad 15 .xmcd <ml:ifThen> inside program block
    xmcd_xml = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet30" xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="10" top="10" width="120" height="30">
      <math>
        <ml:define>
          <ml:id>res</ml:id>
          <ml:program>
            <ml:localDefine><ml:id>s</ml:id><ml:real>0</ml:real></ml:localDefine>
            <ml:for>
              <ml:id>i</ml:id>
              <ml:range><ml:real>1</ml:real><ml:real>5</ml:real></ml:range>
              <ml:ifThen>
                <ml:apply><ml:greaterThan/><ml:id>i</ml:id><ml:real>2</ml:real></ml:apply>
                <ml:localDefine><ml:id>s</ml:id><ml:apply><ml:plus/><ml:id>s</ml:id><ml:id>i</ml:id></ml:apply></ml:localDefine>
              </ml:ifThen>
            </ml:for>
            <ml:id>s</ml:id>
          </ml:program>
        </ml:define>
      </math>
    </region>
  </regions>
</worksheet>
"""
    xmcd_file = tmp_path / "ifthen.xmcd"
    xmcd_file.write_text(xmcd_xml, encoding="utf-8")
    ws_x = read_xmcd(xmcd_file)
    ev_x = evaluate_worksheet(ws_x)
    assert ev_x.regions[0].result is not None and ev_x.regions[0].result.ok
    assert abs(float(ev_x.regions[0].result.value) - 12.0) < 1e-6

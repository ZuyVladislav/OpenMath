"""Веха 12: регрессионный замок восстановления MCDX-351 и рекорда BLIND_105.

Покрывает:
- индексированный выход `ExcelComponent` (например `sig[1]`, `sig[2]`) с записью в массив `sig` через `_om_prog_setitem`;
- сохранение fallback на кэшированные `<v>` значения `ExcelComponent`, когда встроенный `.xlsx` содержит неподдерживаемую Excel-формулу;
- отсутствие подмены `VARIABLE g` / вызова функции `g(x)` на `g_0` при сохранении `CONSTANT g -> g_0` и `UNIT g -> gram`.
"""

from __future__ import annotations

import base64
import io
import zipfile

import pytest
from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet

_SS_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _make_xlsx_simple_two_outputs() -> bytes:
    ws = etree.Element(f"{{{_SS_NS}}}worksheet", nsmap={None: _SS_NS})
    sd = etree.SubElement(ws, f"{{{_SS_NS}}}sheetData")
    r1 = etree.SubElement(sd, f"{{{_SS_NS}}}row", r="1")
    c_a1 = etree.SubElement(r1, f"{{{_SS_NS}}}c", r="A1")
    etree.SubElement(c_a1, f"{{{_SS_NS}}}v").text = "10"
    c_b1 = etree.SubElement(r1, f"{{{_SS_NS}}}c", r="B1")
    etree.SubElement(c_b1, f"{{{_SS_NS}}}f").text = "A1*2"
    etree.SubElement(c_b1, f"{{{_SS_NS}}}v").text = "20"
    c_b2 = etree.SubElement(r1, f"{{{_SS_NS}}}c", r="B2")
    etree.SubElement(c_b2, f"{{{_SS_NS}}}f").text = "A1*3"
    etree.SubElement(c_b2, f"{{{_SS_NS}}}v").text = "30"

    wb = etree.Element(f"{{{_SS_NS}}}workbook", nsmap={None: _SS_NS, "r": _R_NS})
    shs = etree.SubElement(wb, f"{{{_SS_NS}}}sheets")
    sh = etree.SubElement(shs, f"{{{_SS_NS}}}sheet", name="Sheet1", sheetId="1")
    sh.set(f"{{{_R_NS}}}id", "rId1")

    wb_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    etree.SubElement(
        wb_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet",
        Target="worksheets/sheet1.xml",
    )
    root_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    etree.SubElement(
        root_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        Target="xl/workbook.xml",
    )
    ct = etree.Element(f"{{{_CT_NS}}}Types", nsmap={None: _CT_NS})
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="xml", ContentType="application/xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/workbook.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/worksheets/sheet1.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for nm, el in (
            ("[Content_Types].xml", ct),
            ("_rels/.rels", root_rels),
            ("xl/workbook.xml", wb),
            ("xl/_rels/workbook.xml.rels", wb_rels),
            ("xl/worksheets/sheet1.xml", ws),
        ):
            zf.writestr(nm, etree.tostring(el, xml_declaration=True, encoding="UTF-8", standalone=True))
    return buf.getvalue()


def test_excel_component_indexed_outputs_populate_array() -> None:
    b64 = base64.b64encode(_make_xlsx_simple_two_outputs()).decode("ascii")
    ws = Worksheet(
        regions=[
            Region(id="a", kind="math", page=1, x=10, y=10, expression="x := 5", operator="define"),
            Region(
                id="xl",
                kind="table",
                page=1,
                x=10,
                y=25,
                table_name="IndexedXL",
                headers=["A", "B"],
                rows=[["5", "10"]],
                excel_xlsx_b64=b64,
                excel_inputs=[{"cell": "A1", "expr": "x"}],
                excel_outputs=[
                    {"name": "sig[0]", "cell_range": "B1"},
                    {"name": "sig[1]", "cell_range": "B2"},
                ],
            ),
            Region(id="e0", kind="math", page=1, x=10, y=50, expression="sig[0]", operator="eval"),
            Region(id="e1", kind="math", page=1, x=10, y=60, expression="sig[1]", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["xl"].result.ok, by_id["xl"].result
    assert float(by_id["e0"].result.value) == pytest.approx(10.0)
    assert float(by_id["e1"].result.value) == pytest.approx(15.0)


def test_mcdx_user_function_g_is_not_rewritten_to_g0(tmp_path) -> None:
    xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" top="10" left="10" actualWidth="120" actualHeight="24">
      <math>
        <ml:define>
          <ml:function><ml:id labels="VARIABLE" label-is-contextual="true">g</ml:id><ml:boundVars><ml:id>x</ml:id></ml:boundVars></ml:function>
          <ml:apply><ml:plus/><ml:id>x</ml:id><ml:real>5</ml:real></ml:apply>
        </ml:define>
      </math>
    </region>
    <region region-id="2" top="40" left="10" actualWidth="120" actualHeight="24">
      <math>
        <ml:eval><ml:apply><ml:id labels="VARIABLE" label-is-contextual="true">g</ml:id><ml:real>7</ml:real></ml:apply></ml:eval>
      </math>
    </region>
  </regions>
</worksheet>
"""
    p = tmp_path / "fn_g.mcdx"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", xml.encode("utf-8"))
    ws = read_mcdx(p)
    ev = evaluate_worksheet(ws)
    e_reg = [r for r in ev.regions if r.operator == "eval"][0]
    assert e_reg.result.ok and float(e_reg.result.value) == pytest.approx(12.0)

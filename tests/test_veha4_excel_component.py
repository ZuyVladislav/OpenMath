"""Веха 4: тесты встроенных ExcelComponent (.xlsx) и двусторонней копипасты Excel/Word."""

from __future__ import annotations

import base64
import io
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import (
    format_table_clipboard,
    parse_clipboard_table,
    recalculate_embedded_xlsx,
)
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet
from openmath.server import create_app

_SS_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _make_xlsx_with_formulas() -> bytes:
    """Build a minimal OOXML .xlsx with inputs A1=10, A2=20, formulas B1=A1+A2, B2=SUM(A1:A2)*2, B3=IF(B1>25,100,50)."""
    ws = etree.Element(f"{{{_SS_NS}}}worksheet", nsmap={None: _SS_NS})
    sd = etree.SubElement(ws, f"{{{_SS_NS}}}sheetData")

    def _num(row_el: etree._Element, ref: str, val: float) -> None:
        c = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref)
        etree.SubElement(c, f"{{{_SS_NS}}}v").text = str(val)

    def _fml(row_el: etree._Element, ref: str, formula: str, cached: float) -> None:
        c = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref)
        etree.SubElement(c, f"{{{_SS_NS}}}f").text = formula
        etree.SubElement(c, f"{{{_SS_NS}}}v").text = str(cached)

    r1 = etree.SubElement(sd, f"{{{_SS_NS}}}row", r="1")
    _num(r1, "A1", 10.0)
    _fml(r1, "B1", "A1+A2", 30.0)
    r2 = etree.SubElement(sd, f"{{{_SS_NS}}}row", r="2")
    _num(r2, "A2", 20.0)
    _fml(r2, "B2", "SUM(A1:A2)*2", 60.0)
    r3 = etree.SubElement(sd, f"{{{_SS_NS}}}row", r="3")
    _fml(r3, "B3", "IF(B1>25,100,50)", 100.0)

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


def test_recalculate_embedded_xlsx_formulas_and_outputs() -> None:
    raw = _make_xlsx_with_formulas()
    res = recalculate_embedded_xlsx(
        raw,
        inputs={"A1": 5.0, "A2": 10.0},
        outputs=[
            {"name": "s", "cell_range": "B1"},
            {"name": "dbl", "cell_range": "B2"},
            {"name": "flag", "cell_range": "B3"},
            {"name": "vec", "cell_range": "B1:B3"},
        ],
    )
    assert not res["errors"]
    assert res["outputs"]["s"] == pytest.approx(15.0)
    assert res["outputs"]["dbl"] == pytest.approx(30.0)
    assert res["outputs"]["flag"] == pytest.approx(50.0)
    assert isinstance(res["outputs"]["vec"], np.ndarray)
    assert res["outputs"]["vec"].ravel().tolist() == pytest.approx([15.0, 30.0, 50.0])


def test_evaluate_worksheet_reactive_excel_component_with_units() -> None:
    raw = _make_xlsx_with_formulas()
    b64 = base64.b64encode(raw).decode("ascii")
    ws = Worksheet(
        regions=[
            Region(id="a", kind="math", page=1, x=10, y=10, expression="F1 := 40 * kN", operator="define"),
            Region(id="b", kind="math", page=1, x=10, y=20, expression="F2 := 60 * kN", operator="define"),
            Region(
                id="xl",
                kind="table",
                page=1,
                x=10,
                y=35,
                table_name="BeamExcel",
                headers=["A", "B"],
                rows=[["0", "0"]],
                excel_xlsx_b64=b64,
                excel_inputs=[
                    {"cell": "A1", "expr": "F1", "unit": "kN"},
                    {"cell": "A2", "expr": "F2", "unit": "kN"},
                ],
                excel_outputs=[
                    {"name": "F_sum", "cell_range": "B1", "unit": "kN"},
                    {"name": "F_dbl", "cell_range": "B2", "unit": "kN"},
                ],
            ),
            Region(id="e1", kind="math", page=1, x=10, y=60, expression="F_sum", operator="eval", result_unit="N"),
            Region(id="e2", kind="math", page=1, x=10, y=70, expression="F_dbl", operator="eval", result_unit="kN"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["xl"].result.ok
    assert float(by_id["e1"].result.value) == pytest.approx(100000.0)  # 100 kN = 100000 N
    assert float(by_id["e2"].result.value) == pytest.approx(200.0)


def test_mcdx_reader_recalculates_excel_component_live(tmp_path) -> None:
    raw = _make_xlsx_with_formulas()
    xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50"
           xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <regions>
    <region region-id="1" top="10" left="10" actualWidth="100" actualHeight="24">
      <math><ml:define><ml:id>x1</ml:id><ml:real>7</ml:real></ml:define></math>
    </region>
    <region region-id="2" top="40" left="10" actualWidth="200" actualHeight="80">
      <excel item-idref="rIdExcel1" name="CalcBox">
        <math><ml:define><ml:id>excel["A1"]</ml:id><ml:id>x1</ml:id></ml:define></math>
        <math><ml:define><ml:id>y_out</ml:id><ml:id>excel["B1"]</ml:id></ml:define></math>
      </excel>
    </region>
    <region region-id="3" top="130" left="10" actualWidth="100" actualHeight="24">
      <math><ml:eval><ml:id>y_out</ml:id></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    rels = """<?xml version="1.0" encoding="utf-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdExcel1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/package" Target="media/embedded.xlsx"/>
</Relationships>
"""
    mcdx_path = tmp_path / "excel_comp.mcdx"
    with zipfile.ZipFile(mcdx_path, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", xml.encode("utf-8"))
        zf.writestr("mathcad/_rels/worksheet.xml.rels", rels.encode("utf-8"))
        zf.writestr("mathcad/media/embedded.xlsx", raw)

    ws = read_mcdx(mcdx_path)
    ev = evaluate_worksheet(ws)
    e_reg = [r for r in ev.regions if r.kind == "math" and r.operator == "eval"][0]
    assert e_reg.result is not None and e_reg.result.ok, e_reg.result
    assert float(e_reg.result.value) == pytest.approx(27.0)  # A1=7 + A2=20 = 27


def test_clipboard_roundtrip_excel_tsv_and_word_html_with_units() -> None:
    headers = ["L", "F", "sigma"]
    units = ["m", "kN", "MPa"]
    rows = [["2.5", "120", "48.0"], ["3.0", "150", "55.5"]]

    out = format_table_clipboard(headers, rows, units)
    assert "L [m]\tF [kN]\tsigma [MPa]" in out["tsv"]
    assert "<table" in out["html"] and "sigma [MPa]" in out["html"]

    parsed_tsv = parse_clipboard_table(text=out["tsv"])
    assert parsed_tsv["headers"] == headers
    assert parsed_tsv["column_units"] == units
    assert parsed_tsv["rows"] == rows

    parsed_html = parse_clipboard_table(html_text=out["html"])
    assert parsed_html["source"] == "html_table"
    assert parsed_html["headers"] == headers
    assert parsed_html["column_units"] == units
    assert parsed_html["rows"] == rows


def test_clipboard_api_endpoints() -> None:
    client = TestClient(create_app())
    fmt = client.post(
        "/api/table/format-clipboard",
        json={
            "headers": ["d", "P"],
            "column_units": ["mm", "MPa"],
            "rows": [["20", "16"], ["40", "25"]],
        },
    )
    assert fmt.status_code == 200
    payload = fmt.json()
    parsed = client.post("/api/table/parse-clipboard", json={"text": payload["tsv"], "html": payload["html"]})
    assert parsed.status_code == 200
    data = parsed.json()
    assert data["column_units"] == ["mm", "MPa"]
    assert data["headers"] == ["d", "P"]
    assert data["rows"] == [["20", "16"], ["40", "25"]]

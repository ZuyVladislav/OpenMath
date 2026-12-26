"""Tests for W36: Native Excel (.xlsx) worksheet importer (SDK/CLI/REST), turbomachinery standards, 31-domain handbook, and CI hardening."""

from __future__ import annotations

import io
import pathlib
import zipfile

import pytest
from fastapi.testclient import TestClient

from openmath.cli import main as cli_main
from openmath.handbook_gen import collect_handbook_sections
from openmath.importers import parse_xlsx_bytes, read_xlsx
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.turbomachinery import (
    affinity_laws_pump,
    brayton_cycle_efficiency,
    compressor_isentropic,
    pump_specific_speed,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
client = TestClient(app)


def _make_sample_calc_xlsx_bytes() -> bytes:
    """Build a valid minimal OOXML .xlsx with a calculation sheet (formulas + units) and a data table sheet."""
    ct_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""

    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

    wb_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="BeamCalc" sheetId="1" r:id="rId1"/>
    <sheet name="LoadTable" sheetId="2" r:id="rId2"/>
  </sheets>
</workbook>"""

    wb_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>
</Relationships>"""

    strings = [
        "Variable", "Value", "Unit",
        "L", "m",
        "q", "kN/m",
        "M_max", "kN*m",
        "a", "b", "c_hyp", "tot_ab", "ok_flag",
        "Case", "P_kN", "L_m", "M_kNm", "Note",
        "C1", "OK", "C2", "Check",
    ]
    ss_items = "".join(f"<si><t>{s}</t></si>" for s in strings)
    ss_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{len(strings)}" uniqueCount="{len(strings)}">{ss_items}</sst>"""

    idx = {s: i for i, s in enumerate(strings)}
    sheet1_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1">
      <c r="A1" t="s"><v>{idx["Variable"]}</v></c>
      <c r="B1" t="s"><v>{idx["Value"]}</v></c>
      <c r="C1" t="s"><v>{idx["Unit"]}</v></c>
    </row>
    <row r="2">
      <c r="A2" t="s"><v>{idx["L"]}</v></c>
      <c r="B2"><v>6</v></c>
      <c r="C2" t="s"><v>{idx["m"]}</v></c>
    </row>
    <row r="3">
      <c r="A3" t="s"><v>{idx["q"]}</v></c>
      <c r="B3"><v>15</v></c>
      <c r="C3" t="s"><v>{idx["kN/m"]}</v></c>
    </row>
    <row r="4">
      <c r="A4" t="s"><v>{idx["M_max"]}</v></c>
      <c r="B4"><f>B3*B2^2/8</f><v>67.5</v></c>
      <c r="C4" t="s"><v>{idx["kN*m"]}</v></c>
    </row>
    <row r="5">
      <c r="A5" t="s"><v>{idx["a"]}</v></c>
      <c r="B5"><v>3</v></c>
    </row>
    <row r="6">
      <c r="A6" t="s"><v>{idx["b"]}</v></c>
      <c r="B6"><v>4</v></c>
    </row>
    <row r="7">
      <c r="A7" t="s"><v>{idx["c_hyp"]}</v></c>
      <c r="B7"><f>SQRT(B5^2+B6^2)</f><v>5</v></c>
    </row>
    <row r="8">
      <c r="A8" t="s"><v>{idx["tot_ab"]}</v></c>
      <c r="B8"><f>SUM(B5:B6)</f><v>7</v></c>
    </row>
    <row r="9">
      <c r="A9" t="s"><v>{idx["ok_flag"]}</v></c>
      <c r="B9"><f>IF(B7&lt;=10, 1, 0)</f><v>1</v></c>
    </row>
  </sheetData>
</worksheet>"""

    sheet2_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1">
      <c r="A1" t="s"><v>{idx["Case"]}</v></c>
      <c r="B1" t="s"><v>{idx["P_kN"]}</v></c>
      <c r="C1" t="s"><v>{idx["L_m"]}</v></c>
      <c r="D1" t="s"><v>{idx["M_kNm"]}</v></c>
      <c r="E1" t="s"><v>{idx["Note"]}</v></c>
    </row>
    <row r="2">
      <c r="A2" t="s"><v>{idx["C1"]}</v></c>
      <c r="B2"><v>10</v></c>
      <c r="C2"><v>4</v></c>
      <c r="D2"><v>20</v></c>
      <c r="E2" t="s"><v>{idx["OK"]}</v></c>
    </row>
    <row r="3">
      <c r="A3" t="s"><v>{idx["C2"]}</v></c>
      <c r="B3"><v>20</v></c>
      <c r="C3"><v>5</v></c>
      <c r="D3"><v>50</v></c>
      <c r="E3" t="s"><v>{idx["Check"]}</v></c>
    </row>
  </sheetData>
</worksheet>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/sharedStrings.xml", ss_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml)
    return buf.getvalue()


def test_xlsx_importer_formulas_units_sdk_cli_and_rest(tmp_path: pathlib.Path):
    xlsx_bytes = _make_sample_calc_xlsx_bytes()
    xlsx_file = tmp_path / "calc.xlsx"
    xlsx_file.write_bytes(xlsx_bytes)

    # Direct parse + Sheet.from_file(.xlsx)
    ws = parse_xlsx_bytes(xlsx_bytes, title="Excel Beam")
    s = Sheet.from_worksheet(ws).evaluate()
    assert s["M_max"] == pytest.approx(67.5, rel=1e-4)
    assert s["c_hyp"] == pytest.approx(5.0, rel=1e-6)
    assert s["tot_ab"] == pytest.approx(7.0, rel=1e-6)
    assert s["ok_flag"] == pytest.approx(1.0, rel=1e-6)
    # Second tab imported as table region
    tables = [r for r in ws.regions if r.kind == "table"]
    assert len(tables) == 1 and tables[0].table_name == "LoadTable" and len(tables[0].rows) == 2

    s_sdk = Sheet.from_file(xlsx_file).evaluate()
    assert s_sdk["M_max"] == pytest.approx(67.5, rel=1e-4)

    # CLI `openmath convert calc.xlsx out.omath.json` and `out.pdf`
    out_json = tmp_path / "out.omath.json"
    out_pdf = tmp_path / "out.pdf"
    assert cli_main(["convert", str(xlsx_file), str(out_json)]) == 0
    assert cli_main(["convert", str(xlsx_file), str(out_pdf)]) == 0
    assert out_json.is_file() and out_pdf.read_bytes().startswith(b"%PDF-")

    # REST `POST /api/import/xlsx`
    resp = client.post(
        "/api/import/xlsx",
        files={"file": ("calc.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert resp.status_code == 200
    body = resp.json()
    m_reg = next(r for r in body["regions"] if r.get("alias") == "M_max")
    assert m_reg["result"]["ok"] is True
    assert m_reg["result"]["value"] == pytest.approx(67.5, rel=1e-4)


def test_turbomachinery_compressor_pump_and_brayton():
    # Air compressor: P1=100 kPa -> P2=400 kPa, T1=300 K, k=1.4, eta_is=0.82, m_dot=2 kg/s
    t2 = compressor_isentropic(100e3, 400e3, 300.0, 1.4, 0.82, 2.0, 1005.0, "T2").to("K").magnitude
    w_sp = compressor_isentropic(100e3, 400e3, 300.0, 1.4, 0.82, 2.0, 1005.0, "w_spec").to("kJ / kg").magnitude
    p_sh = compressor_isentropic(100e3, 400e3, 300.0, 1.4, 0.82, 2.0, 1005.0, "P_shaft").to("kW").magnitude
    assert 470.0 < t2 < 490.0
    assert p_sh == pytest.approx(2.0 * w_sp, rel=1e-3)
    assert compressor_isentropic(100e3, 400e3, 300.0, prop="ratio") == pytest.approx(4.0)

    # Pump affinity laws: doubling speed -> Q*2, H*4, P*8
    assert affinity_laws_pump(50.0, 20.0, 5.0, 1500, 3000, prop="Q2") == pytest.approx(100.0)
    assert affinity_laws_pump(50.0, 20.0, 5.0, 1500, 3000, prop="H2") == pytest.approx(80.0)
    assert affinity_laws_pump(50.0, 20.0, 5.0, 1500, 3000, prop="P2") == pytest.approx(40.0)

    # Pump specific speed
    ns = pump_specific_speed(1450, 0.05, 32.0, "n_s")
    imp = pump_specific_speed(1450, 0.05, 32.0, "impeller_type")
    assert 80.0 < ns < 150.0 and imp == "radial_normal"

    # Brayton cycle: rp=10, k=1.4 -> eta_ideal = 1 - 10^(-0.2857) = 0.4821; eta_real ~ 0.32..0.37
    eta_id = brayton_cycle_efficiency(10, 1.4, 288, 1400, 0.85, 0.88, prop="eta_ideal")
    eta_re = brayton_cycle_efficiency(10, 1.4, 288, 1400, 0.85, 0.88, prop="eta_real")
    w_net = brayton_cycle_efficiency(10, 1.4, 288, 1400, 0.85, 0.88, prop="w_net").to("kJ / kg").magnitude
    bwr = brayton_cycle_efficiency(10, 1.4, 288, 1400, 0.85, 0.88, prop="back_work_ratio")
    assert eta_id == pytest.approx(0.48205, rel=1e-3)
    assert 0.28 < eta_re < eta_id
    assert w_net > 200.0 and 0.3 < bwr < 0.65

    # Engine invocation with Pint units & handbook 31 domains
    s = (
        Sheet("Turbo Engine")
        .define_eval("P_comp := compressor_isentropic(1 bar, 4 bar, 300 K, 1.4, 0.82, 2 kg/s, 1005 J/(kg*K), 'P_shaft')", unit="kW")
        .define_eval("Q_new := affinity_laws_pump(50 m^3/hr, 20 m, 5 kW, 1500 rpm, 3000 rpm, 1, 1, 'Q2')", unit="m^3/hr")
        .evaluate()
    )
    assert s["P_comp"] == pytest.approx(p_sh, rel=1e-3)
    assert s["Q_new"] == pytest.approx(100.0, rel=1e-3)

    assert len(collect_handbook_sections()) >= 31

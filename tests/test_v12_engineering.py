"""Tests for OpenMath v1.2 engineering features:
- GOST rolled steel & steel grade catalog (with Pint units)
- Native Excel (.xlsx) and CSV I/O (READEXCEL/WRITEEXCEL/READCSV/WRITECSV + /api/import/table)
- Multi-curve 2D plots with dual Y-axis and horizontal tolerance markers
- Contour and 3D Surface plots (SVG, PDF, DOCX export)
- Collapsible Area regions (hidden on render/export while math inside remains active)
"""

from __future__ import annotations

import pathlib

from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import read_csv_matrix, read_excel_matrix, write_csv_matrix, write_excel_matrix
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import Region, Worksheet
from openmath.server import app


def test_gost_steel_and_ibeam_auto_selection():
    ws = Worksheet(
        title="GOST Beam Check",
        regions=[
            Region(id="r1", kind="math", y=10, expression='R_y := gost_steel("С245", "Ry")', result_unit="MPa"),
            Region(id="r2", kind="math", y=20, expression="M := 81 kN*m"),
            Region(id="r3", kind="math", y=30, expression="W_req := M / R_y", result_unit="cm^3"),
            Region(id="r4", kind="math", y=40, expression="N_b := gost_pick_ibeam(W_req)"),
            Region(id="r5", kind="math", y=50, expression='W_x := gost_ibeam(N_b, "Wx")', result_unit="cm^3"),
            Region(id="r6", kind="math", y=60, expression="sigma := M / W_x", result_unit="MPa"),
            Region(id="r7", kind="math", y=70, expression='W_ch := gost_channel("16", "Wx")', result_unit="cm^3"),
            Region(id="r8", kind="math", y=80, expression='A_ang := gost_angle("63x5", "A")', result_unit="cm^2"),
            Region(id="r9", kind="math", y=90, expression='R_09 := gost_steel("09Г2С", "Ry")', result_unit="MPa"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    assert by_id["r1"].ok and abs(by_id["r1"].value - 240.0) < 1e-6
    # W_req = 81e3 / 240e6 m^3 = 337.5 cm^3 -> picks GOST 8239-89 I-beam #27 (Wx = 371 cm^3)
    assert by_id["r3"].ok and abs(by_id["r3"].value - 337.5) < 1e-2
    assert by_id["r4"].ok and by_id["r4"].value == 27.0
    assert by_id["r5"].ok and abs(by_id["r5"].value - 371.0) < 1e-6
    assert by_id["r6"].ok and by_id["r6"].value < 240.0
    assert by_id["r7"].ok and abs(by_id["r7"].value - 93.4) < 1e-6
    assert by_id["r8"].ok and abs(by_id["r8"].value - 6.13) < 1e-6
    assert by_id["r9"].ok and abs(by_id["r9"].value - 325.0) < 1e-6


def test_excel_and_csv_roundtrip_in_engine_and_api(tmp_path: pathlib.Path):
    xlsx_path = tmp_path / "loads.xlsx"
    csv_path = tmp_path / "loads.csv"
    write_excel_matrix(xlsx_path, [[10, 20, 30], [40, 50, 60]], sheet="Loads", start_cell="B2")
    mat_xl = read_excel_matrix(xlsx_path, sheet="Loads", cell_range="B2:D3")
    assert mat_xl.shape == (2, 3)
    assert mat_xl[0, 0] == 10.0 and mat_xl[1, 2] == 60.0

    write_csv_matrix(csv_path, [[1.5, 2.5], [3.5, 4.5]])
    mat_csv = read_csv_matrix(csv_path)
    assert mat_csv.shape == (2, 2) and mat_csv[1, 1] == 4.5

    # Call READEXCEL directly inside a Mathcad formula
    posix_xlsx = str(xlsx_path).replace("\\", "/")
    ws = Worksheet(
        title="Excel Formula Test",
        regions=[
            Region(id="r1", kind="math", y=10, expression=f'D := READEXCEL("{posix_xlsx}", "Loads", "B2:D3")'),
            Region(id="r2", kind="math", y=20, expression="s := mean(D)"),
        ],
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[1].result.ok and abs(ev.regions[1].result.value - 35.0) < 1e-6

    # Upload .xlsx to /api/import/table
    hdr_xlsx = tmp_path / "beam_table.xlsx"
    write_excel_matrix(hdr_xlsx, [["F [kN]", "L [m]"], [12.5, 4.0], [16.0, 5.0]], sheet="Data")
    client = TestClient(app)
    resp = client.post(
        "/api/import/table",
        files={"file": ("beam_table.xlsx", hdr_xlsx.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["headers"] == ["F", "L"]
    assert payload["column_units"] == ["kN", "m"]
    assert len(payload["rows"]) == 2


def test_dual_axis_markers_contour_surface3d_and_collapsed_area(tmp_path: pathlib.Path):
    ex_path = pathlib.Path(__file__).resolve().parent.parent / "examples" / "gost_beam_and_3d_plate.omath.json"
    ws = Worksheet.from_json(ex_path.read_text(encoding="utf-8"))
    # Collapse the auxiliary Area to verify formulas inside still evaluate!
    for r in ws.regions:
        if r.kind == "area":
            r.area_collapsed = True

    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    # Math inside collapsed Area must still feed downstream regions
    assert by_id["r_pick"].result.ok and by_id["r_pick"].result.value == 27.0
    assert by_id["r_sigma"].result.ok and 215.0 < by_id["r_sigma"].result.value < 222.0

    # Dual-Y + horizontal marker plot
    dual_svg = by_id["r_plot_dual"].result.plot_svg or ""
    assert "<svg" in dual_svg and "[Y2]" in dual_svg and "R_y" in dual_svg

    # 3D Surface and Contour SVG + plot_grid
    s3d = by_id["r_plot_3d"].result
    assert s3d.ok and s3d.plot_grid is not None and s3d.plot_grid["type"] == "surface3d"
    assert "<polygon" in (s3d.plot_svg or "")

    cnt = by_id["r_plot_contour"].result
    assert cnt.ok and cnt.plot_grid is not None and cnt.plot_grid["type"] == "contour"
    assert "<rect" in (cnt.plot_svg or "") and "<line" in (cnt.plot_svg or "")

    # Verify PDF and DOCX export handle collapsed Area + 3D + Contour cleanly
    pdf_out = export_pdf(ev, tmp_path / "GOST 3D Report.pdf")
    docx_out = export_docx(ev, tmp_path / "GOST 3D Report.docx")
    assert pdf_out.exists() and pdf_out.stat().st_size > 10_000
    assert docx_out.exists() and docx_out.stat().st_size > 10_000

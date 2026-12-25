"""Tests for W6 live tables (CSV/XLSX import), auto-fitted column widths,
and GOST 2.105 multi-page table continuation in PDF and DOCX exporters.
"""

from __future__ import annotations

import pathlib
import zipfile

from fastapi.testclient import TestClient
from lxml import etree
from reportlab.pdfgen import canvas as rl_canvas

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_io import write_excel_matrix
from openmath.exporters.docx_exporter import _compute_docx_col_widths_dxa, export_docx
from openmath.exporters.pdf_exporter import _compute_pdf_table_col_widths, export_pdf
from openmath.models import PageSettings, Region, Worksheet
from openmath.server import app


def _make_multipage_table_worksheet() -> Worksheet:
    rows = [
        [
            str(i),
            f"Расчетное сочетание усилий №{i} для стальной балки пролетом 6.0 м по СП 16.13330",
            f"{12.5 + i * 0.4:.2f}",
            f"{180.0 + i * 1.1:.1f}",
        ]
        for i in range(1, 43)
    ]
    ws = Worksheet(
        title="Многостраничная таблица ГОСТ с автоподбором ширины столбцов",
        author="Инженер-расчетчик",
        page_settings=PageSettings(
            gost_frame=False,
            header_text="Отчет по расчетным сочетаниям",
            footer_text="КБ Конструкций",
            show_page_numbers=True,
        ),
        regions=[
            Region(
                id="t_main",
                kind="table",
                y=20,
                table_name="Ведомость расчетных усилий",
                headers=["№", "Наименование расчетного параметра", "M", "sigma"],
                column_units=["", "", "kN*m", "MPa"],
                rows=rows,
            ),
        ],
    )
    return evaluate_worksheet(ws)


def test_pdf_table_autofit_and_gost_multipage_continuation(tmp_path: pathlib.Path):
    ws = _make_multipage_table_worksheet()
    out_pdf = tmp_path / "Multipage GOST Table.pdf"

    # 1. Verify column widths adapt proportionally (wide text column >> narrow index column)
    tmp_canvas = rl_canvas.Canvas(str(tmp_path / "probe.pdf"))
    tbl = ws.regions[0]
    hdr_cells = [
        f"{h}, {tbl.column_units[i]}" if tbl.column_units[i] else h
        for i, h in enumerate(tbl.headers)
    ]
    usable_w = 510.0
    col_w = _compute_pdf_table_col_widths(tmp_canvas, hdr_cells, tbl.rows, 4, usable_w)
    assert len(col_w) == 4
    assert abs(sum(col_w) - usable_w) < 1e-4
    assert col_w[1] > col_w[0] * 1.8, f"Expected wide description column > 1.8x index column, got {col_w}"

    # 2. Trace ReportLab draw calls on final pass to verify GOST continuation caption & repeated headers
    drawn: list[tuple[int, str]] = []
    cur_page = [1]
    orig_s = rl_canvas.Canvas.drawString
    orig_c = rl_canvas.Canvas.drawCentredString
    orig_r = rl_canvas.Canvas.drawRightString
    orig_sp = rl_canvas.Canvas.showPage

    import openmath.exporters.pdf_exporter as pdf_mod

    orig_pass = pdf_mod._render_pdf_pass

    def _rec_s(self, x, y, text, *a, **kw):
        drawn.append((cur_page[0], str(text)))
        return orig_s(self, x, y, text, *a, **kw)

    def _rec_c(self, x, y, text, *a, **kw):
        drawn.append((cur_page[0], str(text)))
        return orig_c(self, x, y, text, *a, **kw)

    def _rec_r(self, x, y, text, *a, **kw):
        drawn.append((cur_page[0], str(text)))
        return orig_r(self, x, y, text, *a, **kw)

    def _rec_sp(self):
        cur_page[0] += 1
        return orig_sp(self)

    def _wrap_pass(ws_in, dst_in, total_pages_hint):
        drawn.clear()
        cur_page[0] = 1
        return orig_pass(ws_in, dst_in, total_pages_hint)

    rl_canvas.Canvas.drawString = _rec_s
    rl_canvas.Canvas.drawCentredString = _rec_c
    rl_canvas.Canvas.drawRightString = _rec_r
    rl_canvas.Canvas.showPage = _rec_sp
    pdf_mod._render_pdf_pass = _wrap_pass
    try:
        export_pdf(ws, out_pdf)
    finally:
        rl_canvas.Canvas.drawString = orig_s
        rl_canvas.Canvas.drawCentredString = orig_c
        rl_canvas.Canvas.drawRightString = orig_r
        rl_canvas.Canvas.showPage = orig_sp
        pdf_mod._render_pdf_pass = orig_pass

    raw = out_pdf.read_bytes()
    assert raw.startswith(b"%PDF-") and b"%%EOF" in raw[-64:]
    total_pages = max(p for p, _ in drawn)
    assert total_pages >= 2, "Expected 42-row wrapped table to span multiple A4 pages"

    p1_texts = [t for p, t in drawn if p == 1]
    p2_texts = [t for p, t in drawn if p == 2]
    assert any("Таблица 1 — Ведомость расчетных усилий" in t for t in p1_texts)
    assert any("Продолжение таблицы 1" in t for t in p2_texts)
    assert any("M, kN*m" in t for t in p2_texts), "Expected repeating header row on continuation page"
    assert f"Лист 1 из {total_pages}" in p1_texts
    assert f"Лист 2 из {total_pages}" in p2_texts


def test_docx_table_autofit_fixed_layout_and_header_repeat(tmp_path: pathlib.Path):
    ws = _make_multipage_table_worksheet()
    out_docx = tmp_path / "Multipage GOST Table.docx"
    export_docx(ws, out_docx)
    assert out_docx.exists() and out_docx.stat().st_size > 4000

    tbl = ws.regions[0]
    widths_dxa = _compute_docx_col_widths_dxa(tbl.headers, tbl.rows, 4, total_dxa=9350)
    assert sum(widths_dxa) == 9350
    assert widths_dxa[1] > widths_dxa[0] * 2.0

    with zipfile.ZipFile(out_docx, "r") as zf:
        doc = etree.fromstring(zf.read("word/document.xml"))
        # Zero AI shading fills
        assert len(doc.xpath(".//*[local-name()='shd']")) == 0
        # Fixed table layout in strict CT_TblPr order: tblBorders -> tblLayout -> tblCellMar
        tbl_pr = doc.xpath(".//*[local-name()='tblPr']")[0]
        child_tags = [etree.QName(ch).localname for ch in tbl_pr]
        assert "tblLayout" in child_tags
        assert child_tags.index("tblBorders") < child_tags.index("tblLayout") < child_tags.index("tblCellMar")

        # Grid columns match auto-fitted widths
        grid_cols = [int(el.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}w")) for el in doc.xpath(".//*[local-name()='gridCol']")]
        assert len(grid_cols) == 4
        assert sum(grid_cols) == 9350
        assert grid_cols[1] > grid_cols[0] * 2.0

        # Repeating header and row cantSplit for clean Word pagination
        assert len(doc.xpath(".//*[local-name()='tblHeader']")) == 1
        assert len(doc.xpath(".//*[local-name()='cantSplit']")) == 43  # 1 header + 42 body rows


def test_csv_and_xlsx_table_import_endpoint_with_units(tmp_path: pathlib.Path):
    client = TestClient(app)

    # 1. UTF-8 BOM CSV with semicolon delimiter and column units
    csv_bytes = "\ufeff№;Параметр;Нагрузка [kN/m];Пролет [m]\r\n1;Балка Б1;14.5;6.0\r\n2;Балка Б2;18.2;7.5\r\n".encode("utf-8")
    r_csv = client.post(
        "/api/import/table",
        files={"file": ("loads_gost.csv", csv_bytes, "text/csv")},
    )
    assert r_csv.status_code == 200
    d_csv = r_csv.json()
    assert d_csv["headers"] == ["№", "Параметр", "Нагрузка", "Пролет"]
    assert d_csv["column_units"] == ["", "", "kN/m", "m"]
    assert len(d_csv["rows"]) == 2
    assert float(d_csv["rows"][1][2]) == 18.2

    # 2. XLSX upload round-trip
    xlsx_path = tmp_path / "sections.xlsx"
    write_excel_matrix(
        xlsx_path,
        [["Профиль", "Wx [cm^3]", "Ix [cm^4]"], ["20", 184, 1840], ["24", 289, 3460]],
        sheet="GOST",
    )
    r_xl = client.post(
        "/api/import/table",
        files={
            "file": (
                "sections.xlsx",
                xlsx_path.read_bytes(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_xl.status_code == 200
    d_xl = r_xl.json()
    assert d_xl["headers"] == ["Профиль", "Wx", "Ix"]
    assert d_xl["column_units"] == ["", "cm^3", "cm^4"]
    assert len(d_xl["rows"]) == 2

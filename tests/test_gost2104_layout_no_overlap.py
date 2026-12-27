"""Tests for GOST 2.104-2006 Form 2 (55 mm on page 1) & Form 2a (15 mm on page 2+) layout
and zero plot/table overlap in PDF and DOCX exporters.
"""

from __future__ import annotations

import json
import pathlib
import zipfile

from lxml import etree
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.exporters.pdf_exporter import (
    _gost_page_bottom_limit_mm,
    _gost_stamp_height_mm,
    export_pdf,
)
from openmath.models import Worksheet


def _load_beam_example() -> Worksheet:
    root = pathlib.Path(__file__).resolve().parents[1]
    raw = json.loads((root / "examples" / "beam_bending_sopromat.omath.json").read_text(encoding="utf-8"))
    return evaluate_worksheet(Worksheet.model_validate(raw))


def test_gost_2104_stamp_heights_and_bottom_limits() -> None:
    assert _gost_stamp_height_mm(1) == 55.0
    assert _gost_stamp_height_mm(2) == 15.0
    assert _gost_stamp_height_mm(5) == 15.0
    assert _gost_page_bottom_limit_mm(1) == 65.0
    assert _gost_page_bottom_limit_mm(2) == 25.0
    assert _gost_page_bottom_limit_mm(1, has_footer=True) == 69.0


def test_pdf_beam_plot_auto_moves_off_gost_form2_stamp(tmp_path: pathlib.Path) -> None:
    ws = _load_beam_example()
    assert ws.page_settings.gost_frame is True

    # Trace vector plot calls and GOST stamp geometry on the final PDF render pass
    import openmath.exporters.pdf_exporter as pdf_mod

    plot_calls: list[tuple[int, float, float]] = []
    frame_pages: list[int] = []
    cur_page = [1]

    orig_plot = pdf_mod._draw_vector_plot
    orig_frame = pdf_mod._draw_gost_frame
    orig_sp = rl_canvas.Canvas.showPage
    orig_pass = pdf_mod._render_pdf_pass

    def _rec_plot(c, region, x, y_top, w, h):
        plot_calls.append((cur_page[0], y_top, y_top - h))
        return orig_plot(c, region, x, y_top, w, h)

    def _rec_frame(c, page_w, page_h, stamp, page_num, total_pages):
        frame_pages.append(page_num)
        return orig_frame(c, page_w, page_h, stamp, page_num, total_pages)

    def _rec_sp(self):
        cur_page[0] += 1
        return orig_sp(self)

    def _wrap_pass(ws_in, dst_in, total_pages_hint, **kw):
        plot_calls.clear()
        frame_pages.clear()
        cur_page[0] = 1
        return orig_pass(ws_in, dst_in, total_pages_hint, **kw)

    pdf_mod._draw_vector_plot = _rec_plot
    pdf_mod._draw_gost_frame = _rec_frame
    rl_canvas.Canvas.showPage = _rec_sp
    pdf_mod._render_pdf_pass = _wrap_pass
    try:
        out_pdf = tmp_path / "Beam GOST Form2.pdf"
        export_pdf(ws, out_pdf)
    finally:
        pdf_mod._draw_vector_plot = orig_plot
        pdf_mod._draw_gost_frame = orig_frame
        rl_canvas.Canvas.showPage = orig_sp
        pdf_mod._render_pdf_pass = orig_pass

    assert out_pdf.is_file() and out_pdf.stat().st_size > 4000
    assert len(plot_calls) == 1
    plot_page, _y_top, y_bottom = plot_calls[0]
    stamp_top_pt = (5.0 + _gost_stamp_height_mm(plot_page)) * mm
    assert y_bottom >= stamp_top_pt + 4.0 * mm, (
        f"Plot bottom ({y_bottom / mm:.1f} mm) overlaps GOST stamp top ({stamp_top_pt / mm:.1f} mm) on page {plot_page}"
    )
    assert plot_page >= 2, "Plot must auto-paginate to page 2 above Form 2a rather than colliding with Form 2 (55 mm)"
    assert 1 in frame_pages and 2 in frame_pages


def test_docx_beam_plot_page_break_and_axis_label_dedup(tmp_path: pathlib.Path) -> None:
    ws = _load_beam_example()
    plot_region = next(r for r in ws.regions if r.kind == "plot")
    svg = plot_region.result.plot_svg or ""
    assert "M(x), кН·м" in svg
    assert "[kN·m]" not in svg and "[kN*m]" not in svg
    assert "Координата x, м" in svg
    assert "[m]" not in svg

    out_docx = tmp_path / "Beam GOST Form2.docx"
    export_docx(ws, out_docx, stamp_form="form2")
    audit = validate_docx_ooxml(out_docx)
    assert audit["ok"] is True, audit["errors"]
    assert audit["shading_count"] == 0

    with zipfile.ZipFile(out_docx, "r") as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    drawing_paras = root.xpath(".//*[local-name()='p'][.//*[local-name()='drawing']]")
    assert len(drawing_paras) == 1
    p_tags = [etree.QName(ch).localname for ch in drawing_paras[0].xpath("./*[local-name()='pPr']/*")]
    assert "keepNext" in p_tags
    assert "pageBreakBefore" in p_tags

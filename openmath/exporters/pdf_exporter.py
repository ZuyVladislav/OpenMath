"""Crisp vector PDF exporter (ReportLab) supporting A4 pages, Cyrillic TTF fonts,
optional GOST 2.104-2006 frame & title block, vector 2D plots, and clean monochrome tables.
"""

from __future__ import annotations

import io
import math
import os
import pathlib
import re
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from openmath.engine.latex_parser import expr_to_latex
from openmath.engine.plotting import _fmt_tick, _log_ticks, _nice_ticks
from openmath.exporters.pdf_math2d import PdfMathRenderer
from openmath.models import GostStamp, PageSettings, Region, Worksheet

_FONTS_REGISTERED = False
_FONT_REGULAR = "Helvetica"
_FONT_ITALIC = "Helvetica-Oblique"
_FONT_BOLD = "Helvetica-Bold"
_FONT_MONO = "Courier"


def _register_unicode_fonts() -> None:
    """Discover and register Cyrillic+Greek capable TrueType fonts across Windows & Linux."""
    global _FONTS_REGISTERED, _FONT_REGULAR, _FONT_ITALIC, _FONT_BOLD, _FONT_MONO
    if _FONTS_REGISTERED:
        return

    candidates = [
        # Linux DejaVu
        (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        ),
        # Windows Arial / Consolas
        (
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\ariali.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\consola.ttf",
        ),
        # Linux Liberation
        (
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        ),
    ]

    for reg_p, ital_p, bold_p, mono_p in candidates:
        if os.path.exists(reg_p):
            try:
                pdfmetrics.registerFont(TTFont("OpenMathSans", reg_p))
                _FONT_REGULAR = "OpenMathSans"
                if os.path.exists(ital_p):
                    pdfmetrics.registerFont(TTFont("OpenMathSans-Italic", ital_p))
                    _FONT_ITALIC = "OpenMathSans-Italic"
                else:
                    _FONT_ITALIC = _FONT_REGULAR
                if os.path.exists(bold_p):
                    pdfmetrics.registerFont(TTFont("OpenMathSans-Bold", bold_p))
                    _FONT_BOLD = "OpenMathSans-Bold"
                else:
                    _FONT_BOLD = _FONT_REGULAR
                if os.path.exists(mono_p):
                    pdfmetrics.registerFont(TTFont("OpenMathMono", mono_p))
                    _FONT_MONO = "OpenMathMono"
                else:
                    _FONT_MONO = _FONT_REGULAR
                break
            except Exception:
                continue

    _FONTS_REGISTERED = True


def _gost_stamp_height_mm(page_num: int) -> float:
    """Return GOST 2.104-2006 title block height in mm: Form 2 (55 mm) on sheet 1, Form 2a (15 mm) on sheets >= 2."""
    return 55.0 if page_num <= 1 else 15.0


def _gost_page_bottom_limit_mm(page_num: int, has_footer: bool = False) -> float:
    """Return safe bottom limit in mm from page bottom (5 mm border + Form 2/2a stamp + 5 mm clearance)."""
    return 5.0 + _gost_stamp_height_mm(page_num) + 5.0 + (4.0 if has_footer else 0.0)


def _draw_gost_frame(c: canvas.Canvas, page_w: float, page_h: float, stamp: GostStamp, page_num: int, total_pages: int) -> None:
    """Draw GOST 2.104-2006 drawing border and title block: Form 2 (55 mm) on sheet 1, Form 2a (15 mm) on sheets >= 2."""
    c.saveState()
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.7 * mm)
    left, right, top, bottom = 20 * mm, 5 * mm, 5 * mm, 5 * mm
    tb_w = page_w - left - right
    c.rect(left, bottom, tb_w, page_h - top - bottom)

    doc_code = (stamp.document_code or "ОМ-001").strip()
    doc_title = (stamp.title or "Инженерный расчет").strip()
    org = (stamp.organization or "").strip()
    author = (stamp.author or "").strip()
    checker = (stamp.checker or "").strip()

    c.setFillColor(colors.black)
    if page_num <= 1:
        # GOST 2.104-2006 Form 2 (55 mm height on first sheet)
        tb_h = 55 * mm
        c.setLineWidth(0.5 * mm)
        c.rect(left, bottom, tb_w, tb_h)

        # Left signature grid: 65 mm = 7 + 10 + 23 + 15 + 10 mm
        left_cols = [7, 10, 23, 15, 10]
        x_left_end = left + sum(left_cols) * mm
        x_right_blk = page_w - right - 50 * mm
        y_code_bot = bottom + 40 * mm

        # Major vertical and horizontal dividers
        c.line(x_left_end, bottom, x_left_end, bottom + tb_h)
        c.line(x_left_end, y_code_bot, page_w - right, y_code_bot)
        c.line(x_right_blk, bottom, x_right_blk, y_code_bot)

        # Left sub-columns (11 rows x 5 mm)
        c.setLineWidth(0.25 * mm)
        cx = left
        for idx, cw in enumerate(left_cols[:-1]):
            cx += cw * mm
            # Columns 0 (Изм.) and 1 (Лист) merge into 17 mm role column in bottom 6 rows (rows 0..5)
            y_start = (bottom + 30 * mm) if idx == 0 else bottom
            c.line(cx, y_start, cx, bottom + tb_h)

        for r in range(1, 11):
            ry = bottom + r * 5 * mm
            c.setLineWidth(0.45 * mm if r in (6, 7) else 0.22 * mm)
            c.line(left, ry, x_left_end, ry)

        # Right block sub-grid: Lit (15 mm) | Sheet (15 mm) | Sheets (20 mm) over Organization (25 mm)
        y_lit_hdr = bottom + 35 * mm
        y_org_top = bottom + 25 * mm
        c.setLineWidth(0.45 * mm)
        c.line(x_right_blk, y_org_top, page_w - right, y_org_top)
        c.setLineWidth(0.25 * mm)
        c.line(x_right_blk, y_lit_hdr, page_w - right, y_lit_hdr)
        c.line(x_right_blk + 15 * mm, y_org_top, x_right_blk + 15 * mm, y_code_bot)
        c.line(x_right_blk + 30 * mm, y_org_top, x_right_blk + 30 * mm, y_code_bot)

        # Labels inside left grid
        c.setFont(_FONT_REGULAR, 6.2)
        hdrs = ["Изм.", "Лист", "№ докум.", "Подп.", "Дата"]
        hx = left
        for lbl, cw in zip(hdrs, left_cols):
            c.drawCentredString(hx + cw * mm / 2.0, bottom + 31.3 * mm, lbl)
            hx += cw * mm

        roles = [
            (5, "Разраб.", author),
            (4, "Пров.", checker),
            (3, "Т.контр.", ""),
            (1, "Н.контр.", ""),
            (0, "Утв.", ""),
        ]
        for row_idx, role_lbl, person in roles:
            ty = bottom + row_idx * 5 * mm + 1.4 * mm
            c.setFont(_FONT_REGULAR, 6.4)
            c.drawString(left + 1.2 * mm, ty, role_lbl)
            if person:
                c.drawString(left + 18.0 * mm, ty, _truncate_pdf_text(c, person, _FONT_REGULAR, 6.4, 21.5 * mm))

        # Document code (top right span)
        c.setFont(_FONT_BOLD, 10.5)
        c.drawCentredString(
            (x_left_end + page_w - right) / 2.0,
            y_code_bot + 5.5 * mm,
            _truncate_pdf_text(c, doc_code, _FONT_BOLD, 10.5, (page_w - right - x_left_end) - 4 * mm),
        )

        # Document title (center box)
        mid_w = x_right_blk - x_left_end
        title_lines = _wrap_text(c, doc_title, _FONT_BOLD, 9.8, mid_w - 6 * mm)[:3]
        total_th = len(title_lines) * 4.6 * mm
        ty0 = bottom + (40 * mm + total_th) / 2.0 - 3.6 * mm
        c.setFont(_FONT_BOLD, 9.8)
        for idx, tline in enumerate(title_lines):
            c.drawCentredString((x_left_end + x_right_blk) / 2.0, ty0 - idx * 4.6 * mm, tline)

        # Lit / Sheet / Sheets
        c.setFont(_FONT_REGULAR, 6.5)
        c.drawCentredString(x_right_blk + 7.5 * mm, y_lit_hdr + 1.4 * mm, "Лит.")
        c.drawCentredString(x_right_blk + 22.5 * mm, y_lit_hdr + 1.4 * mm, "Лист")
        c.drawCentredString(x_right_blk + 40.0 * mm, y_lit_hdr + 1.4 * mm, "Листов")
        c.setFont(_FONT_BOLD, 8.8)
        c.drawCentredString(x_right_blk + 22.5 * mm, y_org_top + 3.4 * mm, str(page_num))
        c.drawCentredString(x_right_blk + 40.0 * mm, y_org_top + 3.4 * mm, str(total_pages))

        # Organization
        if org:
            org_lines = _wrap_text(c, org, _FONT_REGULAR, 8.0, 46 * mm)[:3]
            oh = len(org_lines) * 3.8 * mm
            oy0 = bottom + (25 * mm + oh) / 2.0 - 3.0 * mm
            c.setFont(_FONT_REGULAR, 8.0)
            for idx, oline in enumerate(org_lines):
                c.drawCentredString(x_right_blk + 25 * mm, oy0 - idx * 3.8 * mm, oline)
    else:
        # GOST 2.104-2006 Form 2a (15 mm height on subsequent sheets)
        tb_h = 15 * mm
        c.setLineWidth(0.5 * mm)
        c.rect(left, bottom, tb_w, tb_h)

        left_cols = [7, 10, 23, 15, 10]
        x_left_end = left + sum(left_cols) * mm
        x_sheet = page_w - right - 15 * mm

        c.line(x_left_end, bottom, x_left_end, bottom + tb_h)
        c.line(x_sheet, bottom, x_sheet, bottom + tb_h)

        c.setLineWidth(0.25 * mm)
        cx = left
        for cw in left_cols[:-1]:
            cx += cw * mm
            c.line(cx, bottom, cx, bottom + tb_h)
        c.line(left, bottom + 5 * mm, x_left_end, bottom + 5 * mm)
        c.line(left, bottom + 10 * mm, x_left_end, bottom + 10 * mm)
        c.line(x_sheet, bottom + 10 * mm, page_w - right, bottom + 10 * mm)

        c.setFont(_FONT_REGULAR, 6.2)
        hdrs = ["Изм.", "Лист", "№ докум.", "Подп.", "Дата"]
        hx = left
        for lbl, cw in zip(hdrs, left_cols):
            c.drawCentredString(hx + cw * mm / 2.0, bottom + 1.4 * mm, lbl)
            hx += cw * mm

        c.setFont(_FONT_BOLD, 9.6)
        c.drawCentredString(
            (x_left_end + x_sheet) / 2.0,
            bottom + 5.5 * mm,
            _truncate_pdf_text(c, doc_code, _FONT_BOLD, 9.6, (x_sheet - x_left_end) - 4 * mm),
        )
        c.setFont(_FONT_REGULAR, 6.5)
        c.drawCentredString(x_sheet + 7.5 * mm, bottom + 11.4 * mm, "Лист")
        c.setFont(_FONT_BOLD, 8.6)
        c.drawCentredString(x_sheet + 7.5 * mm, bottom + 3.4 * mm, str(page_num))
    c.restoreState()


def _truncate_pdf_text(c: canvas.Canvas, text: str, font_name: str, font_size: float, max_w: float) -> str:
    if not text or max_w <= 10:
        return ""
    if c.stringWidth(text, font_name, font_size) <= max_w:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if c.stringWidth(text[:mid] + ell, font_name, font_size) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo] + ell) if lo > 0 else ""


def _draw_page_headers_footers(
    c: canvas.Canvas,
    page_w: float,
    page_h: float,
    worksheet: Worksheet,
    page_num: int,
    total_pages: int,
    left_margin: float,
    right_margin: float,
) -> None:
    """Draw non-overlapping running header and footer respecting GOST frame geometry."""
    ps = worksheet.page_settings
    org_txt = (ps.gost_stamp.organization or "").strip()
    date_txt = (ps.header_date or str(worksheet.metadata.get("date", "") or "")).strip()
    hdr_right = " · ".join(p for p in (org_txt, date_txt) if p)
    hdr_left = (ps.header_text or ("" if ps.gost_frame else (worksheet.title or ""))).strip()
    ftr_left = (ps.footer_text or ("" if ps.gost_frame else (org_txt or worksheet.author or ""))).strip()
    page_lbl = f"Лист {page_num} из {total_pages}"

    c.saveState()
    c.setFont(_FONT_REGULAR, 8.0)
    c.setFillColor(colors.HexColor("#333333"))
    c.setStrokeColor(colors.HexColor("#999999"))
    c.setLineWidth(0.4)

    if ps.gost_frame:
        # Strictly inside GOST border (left=20mm, right=5mm, top=5mm, stamp top=20mm)
        inner_l = 22.5 * mm
        inner_r = page_w - 7.5 * mm
        inner_w = inner_r - inner_l
        if hdr_left or hdr_right:
            line_y = page_h - 11.2 * mm
            txt_y = page_h - 9.6 * mm
            right_w = c.stringWidth(hdr_right, _FONT_REGULAR, 8.0) if hdr_right else 0.0
            if hdr_right:
                c.drawRightString(inner_r, txt_y, hdr_right)
            if hdr_left:
                avail_l = inner_w - (right_w + 6 * mm if hdr_right else 0.0)
                c.drawString(inner_l, txt_y, _truncate_pdf_text(c, hdr_left, _FONT_REGULAR, 8.0, avail_l))
            c.line(inner_l, line_y, inner_r, line_y)
        if ftr_left:
            # Place custom footer cleanly above GOST title block (Form 2: 60mm on page 1, Form 2a: 20mm on page 2+)
            txt_y = (5.0 + _gost_stamp_height_mm(page_num) + 1.8) * mm
            c.drawString(inner_l, txt_y, _truncate_pdf_text(c, ftr_left, _FONT_REGULAR, 7.8, inner_w))
    else:
        x_l = left_margin
        x_r = page_w - right_margin
        span_w = x_r - x_l
        if hdr_left or hdr_right:
            line_y = page_h - 12.2 * mm
            txt_y = page_h - 10.2 * mm
            right_w = c.stringWidth(hdr_right, _FONT_REGULAR, 8.0) if hdr_right else 0.0
            if hdr_right:
                c.drawRightString(x_r, txt_y, hdr_right)
            if hdr_left:
                avail_l = span_w - (right_w + 6 * mm if hdr_right else 0.0)
                c.drawString(x_l, txt_y, _truncate_pdf_text(c, hdr_left, _FONT_REGULAR, 8.0, avail_l))
            c.line(x_l, line_y, x_r, line_y)

        if ps.show_page_numbers or ftr_left:
            line_y = 12.6 * mm
            txt_y = 8.8 * mm
            c.line(x_l, line_y, x_r, line_y)
            right_w = c.stringWidth(page_lbl, _FONT_REGULAR, 8.0) if ps.show_page_numbers else 0.0
            if ps.show_page_numbers:
                c.drawRightString(x_r, txt_y, page_lbl)
            if ftr_left:
                avail_l = span_w - (right_w + 6 * mm if ps.show_page_numbers else 0.0)
                c.drawString(x_l, txt_y, _truncate_pdf_text(c, ftr_left, _FONT_REGULAR, 8.0, avail_l))

    c.restoreState()


def _draw_pdf_decade_label(c: canvas.Canvas, x: float, y: float, exp: int, align: str = "center") -> None:
    """Draw clean `10^k` label with superscript exponent on ReportLab canvas."""
    base_sz = 7.4
    sup_sz = 5.4
    base_txt = "10"
    sup_txt = str(int(exp))
    bw = c.stringWidth(base_txt, _FONT_REGULAR, base_sz)
    sw = c.stringWidth(sup_txt, _FONT_REGULAR, sup_sz)
    tot = bw + sw
    if align == "right":
        start_x = x - tot
    elif align == "center":
        start_x = x - tot / 2.0
    else:
        start_x = x
    c.setFont(_FONT_REGULAR, base_sz)
    c.drawString(start_x, y, base_txt)
    c.setFont(_FONT_REGULAR, sup_sz)
    c.drawString(start_x + bw + 0.3, y + 2.4, sup_txt)


def _pdf_colormap(t: float) -> colors.Color:
    t = max(0.0, min(1.0, t))
    stops = [
        (0.00, (32, 74, 135)),
        (0.35, (44, 148, 158)),
        (0.68, (232, 189, 78)),
        (1.00, (186, 44, 44)),
    ]
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1:
            f = (t - t0) / max(t1 - t0, 1e-9)
            r = (c0[0] + f * (c1[0] - c0[0])) / 255.0
            g = (c0[1] + f * (c1[1] - c0[1])) / 255.0
            b = (c0[2] + f * (c1[2] - c0[2])) / 255.0
            return colors.Color(r, g, b)
    c_last = stops[-1][1]
    return colors.Color(c_last[0] / 255.0, c_last[1] / 255.0, c_last[2] / 255.0)


def _draw_vector_plot(c: canvas.Canvas, region: Region, x: float, y_top: float, w: float, h: float) -> None:
    """Draw a vector 2D (linear/log10/dual-Y/markers), Polar, Histogram, Quiver, Contour, or 3D Surface chart on PDF canvas."""
    if region.result and region.result.plot_grid:
        g = region.result.plot_grid
        gtype = g.get("type")

        # --- 2D FEM Continuum (`mesh2d`) & 3D Frame/Truss (`truss3d`) ---
        if gtype in ("mesh2d", "truss3d") and region.result.plot_svg:
            from reportlab.lib.utils import ImageReader

            from openmath.exporters.docx_exporter import _rasterize_plot_svg_png

            png_bytes = _rasterize_plot_svg_png(region.result.plot_svg, scale=2.5)
            if png_bytes:
                c.saveState()
                y_bot = y_top - h
                c.drawImage(
                    ImageReader(io.BytesIO(png_bytes)),
                    x,
                    y_bot,
                    width=w,
                    height=h,
                    preserveAspectRatio=True,
                    anchor="c",
                    mask="auto",
                )
                c.restoreState()
            return

        # --- 2D FEM Truss plot ---
        if gtype == "truss2d":
            nodes_m = g.get("nodes") or []
            elems = g.get("elements") or []
            disp_m = g.get("disp") or []
            forces_kn = g.get("forces_kn") or []
            supports = g.get("supports") or []
            scale = float(g.get("scale") or 1.0)
            max_disp_mm = float(g.get("max_disp_mm") or 0.0)
            if len(nodes_m) < 2 or not elems:
                return
            c.saveState()
            y_bot = y_top - h
            def_n = [
                [
                    nodes_m[i][0] + (disp_m[i][0] * scale if i < len(disp_m) else 0.0),
                    nodes_m[i][1] + (disp_m[i][1] * scale if i < len(disp_m) else 0.0),
                ]
                for i in range(len(nodes_m))
            ]
            all_x = [p[0] for p in nodes_m] + [p[0] for p in def_n]
            all_y = [p[1] for p in nodes_m] + [p[1] for p in def_n]
            xmin, xmax = min(all_x), max(all_x)
            ymin, ymax = min(all_y), max(all_y)
            xspan = max(xmax - xmin, 1e-6)
            yspan = max(ymax - ymin, 1e-6)

            pad_l, pad_r, pad_t, pad_b = 10 * mm, 10 * mm, 12 * mm, 14 * mm
            avail_w, avail_h = w - pad_l - pad_r, h - pad_t - pad_b
            ppm = min(avail_w / (xspan * 1.16), avail_h / (yspan * 1.24))
            cx_m, cy_m = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)
            cx_p, cy_p = x + pad_l + avail_w / 2.0, y_bot + pad_b + avail_h / 2.0

            def tsx(xm: float) -> float:
                return cx_p + (xm - cx_m) * ppm

            def tsy(ym: float) -> float:
                return cy_p + (ym - cy_m) * ppm

            max_f = max((abs(float(f)) for f in forces_kn), default=1.0) or 1.0

            # Undeformed dashed bars
            c.setStrokeColor(colors.HexColor("#9CA3AF"))
            c.setLineWidth(0.6)
            c.setDash([2.5, 2.0])
            for ni, nj in elems:
                if 0 <= ni < len(nodes_m) and 0 <= nj < len(nodes_m):
                    c.line(tsx(nodes_m[ni][0]), tsy(nodes_m[ni][1]), tsx(nodes_m[nj][0]), tsy(nodes_m[nj][1]))
            c.setDash([])

            # Supports
            c.setStrokeColor(colors.black)
            c.setFillColor(colors.white)
            c.setLineWidth(0.75)
            for sup in supports:
                if len(sup) >= 3 and 0 <= int(sup[0]) < len(nodes_m):
                    px, py = tsx(nodes_m[int(sup[0])][0]), tsy(nodes_m[int(sup[0])][1])
                    tri = c.beginPath()
                    tri.moveTo(px, py - 1.0 * mm)
                    tri.lineTo(px - 2.4 * mm, py - 4.4 * mm)
                    tri.lineTo(px + 2.4 * mm, py - 4.4 * mm)
                    tri.close()
                    c.drawPath(tri, stroke=1, fill=1)

            # Deformed colored bars
            for idx, (ni, nj) in enumerate(elems):
                if not (0 <= ni < len(def_n) and 0 <= nj < len(def_n)):
                    continue
                fk = float(forces_kn[idx]) if idx < len(forces_kn) else 0.0
                if abs(fk) < 0.01 * max_f:
                    col = colors.HexColor("#6B7280")
                elif fk > 0:
                    col = colors.HexColor("#B02A37")
                else:
                    col = colors.HexColor("#1B4F72")
                c.setStrokeColor(col)
                c.setLineWidth(1.0 + 1.1 * min(1.0, abs(fk) / max_f))
                c.line(tsx(def_n[ni][0]), tsy(def_n[ni][1]), tsx(def_n[nj][0]), tsy(def_n[nj][1]))

            # Nodes
            c.setStrokeColor(colors.black)
            c.setFillColor(colors.white)
            c.setLineWidth(0.7)
            for xn, yn in def_n:
                c.circle(tsx(xn), tsy(yn), 1.1 * mm, stroke=1, fill=1)

            # Title & caption
            c.setFillColor(colors.black)
            if region.plot_title:
                c.setFont(_FONT_BOLD, 8.8)
                c.drawCentredString(x + w / 2.0, y_top - 4.2 * mm, _truncate_pdf_text(c, region.plot_title, _FONT_BOLD, 8.8, w - 6 * mm))
            c.setFont(_FONT_REGULAR, 7.2)
            c.drawCentredString(
                x + w / 2.0,
                y_bot + 2.4 * mm,
                f"max |u| = {_fmt_tick(max_disp_mm)} mm · масштаб ×{_fmt_tick(scale)} · синий = сжатие (−{_fmt_tick(max_f)} кН), красный = растяжение (+{_fmt_tick(max_f)} кН)",
            )
            c.restoreState()
            return

        # --- Tornado sensitivity chart ---
        if gtype == "tornado":
            items = g.get("items") or []
            if not items:
                return
            base_v = float(g.get("base") or 0.0)
            unit_s = str(g.get("unit") or "")
            c.saveState()
            y_bot = y_top - h
            pad_l, pad_r, pad_t, pad_b = 34 * mm, 16 * mm, 10 * mm, 10 * mm
            px0, py0 = x + pad_l, y_bot + pad_b
            pw, ph = w - pad_l - pad_r, h - pad_t - pad_b

            all_v = [base_v] + [float(it["low"]) for it in items] + [float(it["high"]) for it in items]
            vmin, vmax = min(all_v), max(all_v)
            vspan = max(vmax - vmin, abs(base_v) * 0.1, 1e-6)
            xmin_d, xmax_d = vmin - 0.1 * vspan, vmax + 0.1 * vspan

            def sx_t(v: float) -> float:
                return px0 + (v - xmin_d) / max(xmax_d - xmin_d, 1e-12) * pw

            base_x = sx_t(base_v)
            step_y = ph / max(len(items), 1)
            bar_h = min(6.2 * mm, step_y * 0.62)

            c.setFont(_FONT_REGULAR, 7.2)
            for idx, it in enumerate(items):
                cy = py0 + ph - (idx + 0.5) * step_y
                by = cy - bar_h / 2.0
                x_lo, x_hi = sx_t(float(it["low"])), sx_t(float(it["high"]))
                lo0, lo1 = min(x_lo, base_x), max(x_lo, base_x)
                hi0, hi1 = min(x_hi, base_x), max(x_hi, base_x)
                c.setStrokeColor(colors.black)
                c.setLineWidth(0.45)
                if lo1 - lo0 > 0.3:
                    c.setFillColor(colors.HexColor("#1B4F72"))
                    c.rect(lo0, by, lo1 - lo0, bar_h, stroke=1, fill=1)
                if hi1 - hi0 > 0.3:
                    c.setFillColor(colors.HexColor("#B02A37"))
                    c.rect(hi0, by, hi1 - hi0, bar_h, stroke=1, fill=1)
                c.setFillColor(colors.black)
                c.drawRightString(px0 - 2 * mm, cy - 1.0 * mm, _truncate_pdf_text(c, str(it["name"]), _FONT_REGULAR, 7.2, pad_l - 4 * mm))
                c.drawString(px0 + pw + 1.8 * mm, cy - 1.0 * mm, f"{float(it.get('impact_pct', 0.0)):.1f}%")

            c.setStrokeColor(colors.black)
            c.setLineWidth(0.9)
            c.setDash([2.5, 1.8])
            c.line(base_x, py0, base_x, py0 + ph)
            c.setDash([])
            c.setLineWidth(0.75)
            c.rect(px0, py0, pw, ph, stroke=1, fill=0)

            c.setFillColor(colors.black)
            if region.plot_title:
                c.setFont(_FONT_BOLD, 8.8)
                c.drawCentredString(x + w / 2.0, y_top - 4.2 * mm, _truncate_pdf_text(c, region.plot_title, _FONT_BOLD, 8.8, w - 6 * mm))
            c.setFont(_FONT_REGULAR, 7.2)
            c.drawCentredString(px0 + pw / 2.0, y_bot + 2.0 * mm, f"{g.get('x_label') or 'Отклик'}{(' [' + unit_s + ']') if unit_s else ''} · База = {_fmt_tick(base_v)}")
            c.restoreState()
            return

        # --- Polar plot r(theta) ---
        if gtype == "polar":
            curves = [cv for cv in (g.get("curves") or []) if cv.get("theta_rad") and cv.get("r")]
            all_r = [abs(float(rv)) for cv in curves for rv in cv.get("r", []) if isinstance(rv, (int, float)) and math.isfinite(rv)]
            if not curves or not all_r:
                return
            c.saveState()
            y_bot = y_top - h
            r_max_raw = max(all_r) or 1.0
            ring_ticks = [t for t in _nice_ticks(0.0, r_max_raw, 5) if t > 0]
            if not ring_ticks:
                ring_ticks = [r_max_raw * 0.25, r_max_raw * 0.5, r_max_raw * 0.75, r_max_raw]
            r_max = max(r_max_raw, ring_ticks[-1])

            top_space = (10.0 * mm) if region.plot_title else (5.0 * mm)
            if len(curves) > 1:
                top_space += 4.5 * mm
            bot_space = 6.0 * mm
            avail_h = max(20.0 * mm, h - top_space - bot_space)
            radius = min((w - 22.0 * mm) / 2.0, avail_h / 2.0)
            cx = x + w / 2.0
            cy = y_bot + bot_space + avail_h / 2.0

            # Concentric rings + radius labels along 15 deg
            lbl_ang = math.radians(15.0)
            c.setFont(_FONT_REGULAR, 6.5)
            for idx, rt in enumerate(ring_ticks):
                rr = (rt / r_max) * radius
                is_outer = idx == len(ring_ticks) - 1
                c.setStrokeColor(colors.black if is_outer else colors.HexColor("#D0D0D0"))
                c.setLineWidth(0.75 if is_outer else 0.4)
                c.circle(cx, cy, rr, stroke=1, fill=0)
                c.setFillColor(colors.HexColor("#444444"))
                c.drawString(cx + rr * math.cos(lbl_ang) + 1.2 * mm, cy + rr * math.sin(lbl_ang) + 0.6 * mm, _fmt_tick(rt))

            # Radial spokes every 30 degrees
            c.setFont(_FONT_REGULAR, 7.0)
            for deg in range(0, 360, 30):
                ang = math.radians(deg)
                x2 = cx + radius * math.cos(ang)
                y2 = cy + radius * math.sin(ang)
                is_card = deg % 90 == 0
                c.setStrokeColor(colors.HexColor("#999999") if is_card else colors.HexColor("#DCDCDC"))
                c.setLineWidth(0.55 if is_card else 0.35)
                c.line(cx, cy, x2, y2)
                lx = cx + (radius + 4.2 * mm) * math.cos(ang)
                ly = cy + (radius + 4.2 * mm) * math.sin(ang) - 1.0 * mm
                c.setFillColor(colors.black)
                c.drawCentredString(lx, ly, f"{deg}°")

            # Polar curves
            palette = [
                colors.black,
                colors.HexColor("#1B4F72"),
                colors.HexColor("#1E6B3A"),
                colors.HexColor("#B02A37"),
                colors.HexColor("#6C3483"),
            ]
            dashes = [[], [4, 2], [1.5, 1.5], [5, 2, 1.5, 2], [3, 3]]
            for idx, cv in enumerate(curves):
                thetas = cv.get("theta_rad") or []
                rs = cv.get("r") or []
                pts = [
                    (cx + (rv / r_max) * radius * math.cos(th), cy + (rv / r_max) * radius * math.sin(th))
                    for th, rv in zip(thetas, rs)
                    if isinstance(th, (int, float)) and isinstance(rv, (int, float)) and math.isfinite(th) and math.isfinite(rv)
                ]
                if len(pts) >= 2:
                    c.setStrokeColor(palette[idx % len(palette)])
                    c.setLineWidth(1.15)
                    c.setDash(dashes[idx % len(dashes)])
                    p = c.beginPath()
                    p.moveTo(pts[0][0], pts[0][1])
                    for px_i, py_i in pts[1:]:
                        p.lineTo(px_i, py_i)
                    c.drawPath(p, stroke=1, fill=0)
            c.setDash([])

            # Title & compact top legend
            c.setFillColor(colors.black)
            if region.plot_title:
                c.setFont(_FONT_BOLD, 8.8)
                c.drawCentredString(x + w / 2.0, y_top - 4.2 * mm, _truncate_pdf_text(c, region.plot_title, _FONT_BOLD, 8.8, w - 6 * mm))
            if len(curves) > 1:
                c.setFont(_FONT_REGULAR, 7.0)
                leg_y = y_top - 8.8 * mm
                lx_cur = x + 12 * mm
                for idx, cv in enumerate(curves[:4]):
                    lbl = str(cv.get("label", f"r{idx + 1}"))[:22]
                    c.setStrokeColor(palette[idx % len(palette)])
                    c.setLineWidth(1.1)
                    c.setDash(dashes[idx % len(dashes)])
                    c.line(lx_cur, leg_y + 1.0, lx_cur + 5.5 * mm, leg_y + 1.0)
                    c.setDash([])
                    c.setFillColor(colors.black)
                    c.drawString(lx_cur + 6.8 * mm, leg_y, lbl)
                    lx_cur += 10 * mm + c.stringWidth(lbl, _FONT_REGULAR, 7.0)
            c.restoreState()
            return

        # --- Histogram plot ---
        # --- Boxplot (Tukey Q1..Q3, whiskers, median, mean, outliers) ---
        if gtype == "boxplot":
            groups = [gp for gp in (g.get("groups") or []) if gp.get("n", 0) > 0]
            if not groups:
                return
            all_v: list[float] = []
            for gp in groups:
                for k in ("whisker_low", "q1", "median", "q3", "whisker_high", "mean"):
                    v = gp.get(k)
                    if isinstance(v, (int, float)) and math.isfinite(v):
                        all_v.append(float(v))
                for ov in gp.get("outliers") or []:
                    if isinstance(ov, (int, float)) and math.isfinite(ov):
                        all_v.append(float(ov))
            if not all_v:
                return
            c.saveState()
            y_bot = y_top - h
            pad_l, pad_r, pad_t, pad_b = 16 * mm, 6 * mm, 9 * mm, 11 * mm
            px0, py0 = x + pad_l, y_bot + pad_b
            pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
            ymin_b, ymax_b = min(all_v), max(all_v)
            if abs(ymax_b - ymin_b) < 1e-12:
                ymin_b -= 1.0
                ymax_b += 1.0
            else:
                yp_b = (ymax_b - ymin_b) * 0.08
                ymin_b -= yp_b
                ymax_b += yp_b
            yticks_b = _nice_ticks(ymin_b, ymax_b, 5)
            ymin_d, ymax_d = min(ymin_b, yticks_b[0]), max(ymax_b, yticks_b[-1])

            def sy_b(yv: float) -> float:
                return py0 + (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * ph

            c.setFont(_FONT_REGULAR, 7.2)
            for yt in yticks_b:
                yp = sy_b(yt)
                if py0 - 0.5 <= yp <= py0 + ph + 0.5:
                    c.setStrokeColor(colors.HexColor("#D4D4D4"))
                    c.setLineWidth(0.45)
                    c.line(px0, yp, px0 + pw, yp)
                    c.setFillColor(colors.black)
                    c.drawRightString(px0 - 2.0 * mm, yp - 1.0 * mm, _fmt_tick(yt))

            c.setStrokeColor(colors.black)
            c.setLineWidth(0.8)
            c.rect(px0, py0, pw, ph, stroke=1, fill=0)

            bp_palette = [
                colors.HexColor("#135D9C"),
                colors.HexColor("#1E6B3A"),
                colors.HexColor("#9A4E16"),
                colors.HexColor("#6C3483"),
                colors.HexColor("#B02A37"),
            ]
            slot_w = pw / max(len(groups), 1)
            box_w = min(18 * mm, max(6 * mm, slot_w * 0.44))
            for i_g, gp in enumerate(groups):
                cx = px0 + (i_g + 0.5) * slot_w
                col_hex = str(gp.get("color") or "").strip()
                col_c = colors.HexColor(col_hex) if re.match(r"^#[0-9A-Fa-f]{6}$", col_hex) else bp_palette[i_g % len(bp_palette)]
                y_q1, y_q3 = sy_b(float(gp["q1"])), sy_b(float(gp["q3"]))
                y_med = sy_b(float(gp["median"]))
                y_wlo, y_whi = sy_b(float(gp["whisker_low"])), sy_b(float(gp["whisker_high"]))
                y_mean = sy_b(float(gp["mean"]))

                c.setStrokeColor(col_c)
                c.setLineWidth(0.9)
                c.setDash([3, 2])
                c.line(cx, y_wlo, cx, y_q1)
                c.line(cx, y_q3, cx, y_whi)
                c.setDash()
                cap_r = box_w * 0.3
                c.line(cx - cap_r, y_wlo, cx + cap_r, y_wlo)
                c.line(cx - cap_r, y_whi, cx + cap_r, y_whi)
                c.setFillColor(colors.HexColor("#EEF4FA"))
                c.rect(cx - box_w / 2, min(y_q1, y_q3), box_w, max(1.5, abs(y_q3 - y_q1)), stroke=1, fill=1)
                c.setStrokeColor(colors.HexColor("#B02A37"))
                c.setLineWidth(1.5)
                c.line(cx - box_w / 2, y_med, cx + box_w / 2, y_med)
                c.setStrokeColor(colors.black)
                c.setLineWidth(0.9)
                c.line(cx - 2.0, y_mean - 2.0, cx + 2.0, y_mean + 2.0)
                c.line(cx - 2.0, y_mean + 2.0, cx + 2.0, y_mean - 2.0)
                for ov in (gp.get("outliers") or [])[:30]:
                    yo = sy_b(float(ov))
                    if py0 <= yo <= py0 + ph:
                        c.setStrokeColor(colors.HexColor("#B02A37"))
                        c.setFillColor(colors.white)
                        c.circle(cx, yo, 1.8, stroke=1, fill=1)
                c.setFillColor(colors.black)
                c.setFont(_FONT_REGULAR, 7.2)
                c.drawCentredString(cx, py0 - 4.0 * mm, str(gp.get("label") or f"G{i_g + 1}")[:18])

            c.setFillColor(colors.black)
            if region.plot_title:
                c.setFont(_FONT_BOLD, 8.8)
                c.drawCentredString(x + w / 2, y_top - 4.2 * mm, _truncate_pdf_text(c, region.plot_title, _FONT_BOLD, 8.8, w - 6 * mm))
            c.saveState()
            c.translate(x + 3.5 * mm, py0 + ph / 2)
            c.rotate(90)
            c.setFont(_FONT_REGULAR, 7.8)
            c.drawCentredString(0, 0, str(g.get("y_label") or region.y_label or "Значение"))
            c.restoreState()
            c.restoreState()
            return

        if gtype == "histogram":
            edges = g.get("edges") or []
            counts = g.get("counts") or []
            if len(edges) < 2 or not counts:
                return
            mean_val = float(g.get("mean") or 0.0)
            std_val = float(g.get("std") or 0.0)
            n_tot = int(g.get("n") or sum(counts))
            c.saveState()
            y_bot = y_top - h
            pad_l, pad_r, pad_t, pad_b = 16 * mm, 6 * mm, 9 * mm, 11 * mm
            px0, py0 = x + pad_l, y_bot + pad_b
            pw, ph = w - pad_l - pad_r, h - pad_t - pad_b

            xmin, xmax = float(edges[0]), float(edges[-1])
            if abs(xmax - xmin) < 1e-12:
                xmin -= 0.5
                xmax += 0.5
            ymax = max(1.0, float(max(counts)) * 1.14)
            xticks = _nice_ticks(xmin, xmax, 6)
            yticks = [yt for yt in _nice_ticks(0.0, ymax, 5) if yt >= 0]
            xmin_d, xmax_d = min(xmin, xticks[0]), max(xmax, xticks[-1])
            ymin_d, ymax_d = 0.0, max(ymax, yticks[-1] if yticks else ymax)

            def hsx(xv: float) -> float:
                return px0 + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * pw

            def hsy(yv: float) -> float:
                return py0 + (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * ph

            c.setFont(_FONT_REGULAR, 7.2)
            for yt in yticks:
                yp = hsy(yt)
                if py0 - 0.5 <= yp <= py0 + ph + 0.5:
                    c.setStrokeColor(colors.HexColor("#E4E4E4"))
                    c.setLineWidth(0.35)
                    c.line(px0, yp, px0 + pw, yp)
                    c.setFillColor(colors.black)
                    c.drawRightString(px0 - 2 * mm, yp - 1 * mm, _fmt_tick(yt))
            for xt in xticks:
                xp = hsx(xt)
                if px0 - 0.5 <= xp <= px0 + pw + 0.5:
                    c.setStrokeColor(colors.HexColor("#EEEEEE"))
                    c.setLineWidth(0.35)
                    c.line(xp, py0, xp, py0 + ph)
                    c.setFillColor(colors.black)
                    c.drawCentredString(xp, py0 - 3.6 * mm, _fmt_tick(xt))

            # Histogram bars
            c.setFillColor(colors.HexColor("#1B4F72"))
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.55)
            for idx, cnt in enumerate(counts):
                bx0 = hsx(float(edges[idx]))
                bx1 = hsx(float(edges[idx + 1]))
                bw = max(0.5, bx1 - bx0 - 0.6)
                bh = max(0.0, hsy(float(cnt)) - py0)
                c.rect(bx0 + 0.3, py0, bw, bh, stroke=1, fill=1)

            # Mean dashed vertical line
            if math.isfinite(mean_val) and xmin_d <= mean_val <= xmax_d:
                mx = hsx(mean_val)
                c.setStrokeColor(colors.HexColor("#C62828"))
                c.setLineWidth(0.95)
                c.setDash([3.5, 2.2])
                c.line(mx, py0, mx, py0 + ph)
                c.setDash([])

            # Plot frame
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.8)
            c.rect(px0, py0, pw, ph, stroke=1, fill=0)

            # Stats box (N, mean, std)
            stat_lines = [f"N = {n_tot}", f"mean = {_fmt_tick(mean_val)}", f"std = {_fmt_tick(std_val)}"]
            c.setFont(_FONT_REGULAR, 7.0)
            box_w = max(c.stringWidth(s, _FONT_REGULAR, 7.0) for s in stat_lines) + 5.0 * mm
            box_h = 11.2 * mm
            bx_s = px0 + pw - box_w - 2.2 * mm
            by_s = py0 + ph - box_h - 2.2 * mm
            c.setFillColor(colors.white)
            c.setStrokeColor(colors.HexColor("#333333"))
            c.setLineWidth(0.55)
            c.rect(bx_s, by_s, box_w, box_h, stroke=1, fill=1)
            c.setFillColor(colors.black)
            for si, stxt in enumerate(stat_lines):
                c.drawString(bx_s + 2.2 * mm, by_s + box_h - (3.4 + si * 3.3) * mm, stxt)

            # Title & axis labels
            c.setFillColor(colors.black)
            if region.plot_title:
                c.setFont(_FONT_BOLD, 8.8)
                c.drawCentredString(x + w / 2.0, y_top - 4.2 * mm, _truncate_pdf_text(c, region.plot_title, _FONT_BOLD, 8.8, w - 6 * mm))
            c.setFont(_FONT_REGULAR, 7.8)
            c.drawCentredString(px0 + pw / 2.0, y_bot + 1.6 * mm, str(g.get("x_label") or region.x_label or "x"))
            c.saveState()
            c.translate(x + 3.5 * mm, py0 + ph / 2.0)
            c.rotate(90)
            c.drawCentredString(0, 0, str(g.get("y_label") or "Частота"))
            c.restoreState()
            c.restoreState()
            return

        xs = g.get("x") or []
        ys = g.get("y") or []

        # --- Quiver 2D vector field ---
        if gtype == "quiver":
            u_mat = g.get("u") or []
            v_mat = g.get("v") or []
            mag_mat = g.get("mag") or []
            finite_m = [m for row in mag_mat for m in row if isinstance(m, (int, float)) and math.isfinite(m)]
            if not xs or not ys or not finite_m:
                return
            c.saveState()
            y_bot = y_top - h
            pad_l, pad_r, pad_t, pad_b = 16 * mm, 24 * mm, 9 * mm, 11 * mm
            px0, py0 = x + pad_l, y_bot + pad_b
            pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
            xmin, xmax = min(xs), max(xs)
            ymin, ymax = min(ys), max(ys)
            xspan = max(xmax - xmin, 1e-12)
            yspan = max(ymax - ymin, 1e-12)
            dx_c = xspan / max(len(xs) - 1, 1)
            dy_c = yspan / max(len(ys) - 1, 1)
            xmin_d, xmax_d = xmin - 0.45 * dx_c, xmax + 0.45 * dx_c
            ymin_d, ymax_d = ymin - 0.45 * dy_c, ymax + 0.45 * dy_c
            mag_min, mag_max = min(finite_m), max(finite_m)
            mag_span = max(mag_max - mag_min, 1e-12)

            def qsx(xv: float) -> float:
                return px0 + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * pw

            def qsy(yv: float) -> float:
                return py0 + (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * ph

            # Grid & ticks
            c.setFont(_FONT_REGULAR, 7.2)
            for xt in _nice_ticks(xmin, xmax, 5):
                xp = qsx(xt)
                if px0 - 0.5 <= xp <= px0 + pw + 0.5:
                    c.setStrokeColor(colors.HexColor("#E4E4E4"))
                    c.setLineWidth(0.35)
                    c.line(xp, py0, xp, py0 + ph)
                    c.setFillColor(colors.black)
                    c.drawCentredString(xp, py0 - 3.6 * mm, _fmt_tick(xt))
            for yt in _nice_ticks(ymin, ymax, 5):
                yp = qsy(yt)
                if py0 - 0.5 <= yp <= py0 + ph + 0.5:
                    c.setStrokeColor(colors.HexColor("#E4E4E4"))
                    c.setLineWidth(0.35)
                    c.line(px0, yp, px0 + pw, yp)
                    c.setFillColor(colors.black)
                    c.drawRightString(px0 - 2 * mm, yp - 1 * mm, _fmt_tick(yt))

            # Clipped vector arrows
            c.saveState()
            clip = c.beginPath()
            clip.rect(px0, py0, pw, ph)
            c.clipPath(clip, stroke=0, fill=0)

            max_arrow = 0.85 * min(pw / max(len(xs), 1), ph / max(len(ys), 1))
            for j, yv in enumerate(ys):
                py = qsy(yv)
                for i, xv in enumerate(xs):
                    uv, vv, mv = u_mat[j][i], v_mat[j][i], mag_mat[j][i]
                    if uv is None or vv is None or mv is None:
                        continue
                    if not (math.isfinite(uv) and math.isfinite(vv) and math.isfinite(mv)):
                        continue
                    px = qsx(xv)
                    if mag_max <= 1e-15 or mv <= 1e-15:
                        c.setFillColor(colors.HexColor("#666666"))
                        c.circle(px, py, 0.7, stroke=0, fill=1)
                        continue
                    dx_p = (uv / xspan) * pw
                    dy_p = (vv / yspan) * ph
                    n_p = math.hypot(dx_p, dy_p)
                    if n_p <= 1e-15:
                        continue
                    ux, uy = dx_p / n_p, dy_p / n_p
                    alen = max(3.0, max_arrow * (0.28 + 0.72 * (mv / mag_max)))
                    t_c = (mv - mag_min) / mag_span if mag_max > mag_min else 0.5
                    col = _pdf_colormap(t_c)
                    x1, y1 = px - 0.38 * alen * ux, py - 0.38 * alen * uy
                    tx, ty = px + 0.62 * alen * ux, py + 0.62 * alen * uy
                    hlen = max(2.2, min(4.8, alen * 0.34))
                    hw = hlen * 0.48
                    bx, by = tx - hlen * ux, ty - hlen * uy
                    perpx, perpy = -uy, ux
                    c.setStrokeColor(col)
                    c.setFillColor(col)
                    c.setLineWidth(0.95)
                    c.line(x1, y1, bx, by)
                    tri = c.beginPath()
                    tri.moveTo(tx, ty)
                    tri.lineTo(bx + hw * perpx, by + hw * perpy)
                    tri.lineTo(bx - hw * perpx, by - hw * perpy)
                    tri.close()
                    c.drawPath(tri, stroke=0, fill=1)
            c.restoreState()

            # Plot frame
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.8)
            c.rect(px0, py0, pw, ph, stroke=1, fill=0)

            # Magnitude colorbar
            cb_x = px0 + pw + 4.5 * mm
            cb_w = 3.6 * mm
            steps = 24
            for si in range(steps):
                t = si / (steps - 1)
                cy0 = py0 + si * (ph / steps)
                c.setFillColor(_pdf_colormap(t))
                c.rect(cb_x, cy0, cb_w, ph / steps + 0.3, stroke=0, fill=1)
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.6)
            c.rect(cb_x, py0, cb_w, ph, stroke=1, fill=0)
            c.setFillColor(colors.black)
            c.setFont(_FONT_REGULAR, 6.8)
            for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
                zv = mag_min + frac * (mag_max - mag_min)
                zy = py0 + frac * ph
                c.drawString(cb_x + cb_w + 1.6 * mm, zy - 1.0 * mm, _fmt_tick(zv))
            v_lbl = str(g.get("v_label") or region.z_label or "|V|")
            c.setFont(_FONT_BOLD, 7.2)
            c.drawCentredString(cb_x + cb_w / 2, py0 + ph + 1.8 * mm, v_lbl[:14])

            # Title & axis labels
            c.setFillColor(colors.black)
            if region.plot_title:
                c.setFont(_FONT_BOLD, 8.8)
                c.drawCentredString(x + w / 2, y_top - 4.2 * mm, _truncate_pdf_text(c, region.plot_title, _FONT_BOLD, 8.8, w - 6 * mm))
            c.setFont(_FONT_REGULAR, 7.8)
            c.drawCentredString(px0 + pw / 2, y_bot + 1.6 * mm, region.x_label or "x")
            c.saveState()
            c.translate(x + 3.5 * mm, py0 + ph / 2)
            c.rotate(90)
            c.drawCentredString(0, 0, region.y_label or "y")
            c.restoreState()
            c.restoreState()
            return

        # --- Contour & 3D Surface ---
        z_mat = g.get("z") or []
        finite_z = [z for row in z_mat for z in row if isinstance(z, (int, float)) and math.isfinite(z)]
        if not xs or not ys or not finite_z:
            return
        c.saveState()
        y_bot = y_top - h
        zmin, zmax = min(finite_z), max(finite_z)
        zspan = max(zmax - zmin, 1e-12)
        xmin, xmax = min(xs), max(xs)
        ymin, ymax = min(ys), max(ys)
        xspan, yspan = max(xmax - xmin, 1e-12), max(ymax - ymin, 1e-12)

        if gtype == "surface3d":
            az = math.radians(float(region.azimuth or 40.0))
            el = math.radians(float(region.elevation or 28.0))
            ca, sa, ce, se = math.cos(az), math.sin(az), math.cos(el), math.sin(el)
            cx_p, cy_p = x + w * 0.48, y_bot + h * 0.48
            sc = min(w, h) * 0.34

            def proj(xv: float, yv: float, zv: float) -> tuple[float, float, float]:
                nx = 2.0 * (xv - xmin) / xspan - 1.0
                ny = 2.0 * (yv - ymin) / yspan - 1.0
                nz = 1.4 * (zv - zmin) / zspan - 0.7
                xr = nx * ca - ny * sa
                yr = nx * sa + ny * ca
                return cx_p + xr * sc, cy_p + (nz * ce - yr * se) * sc, yr * ce + nz * se

            quads = []
            for j in range(len(ys) - 1):
                for i in range(len(xs) - 1):
                    vals = (z_mat[j][i], z_mat[j][i + 1], z_mat[j + 1][i + 1], z_mat[j + 1][i])
                    if any(v is None or not math.isfinite(v) for v in vals):
                        continue
                    p00 = proj(xs[i], ys[j], vals[0])
                    p10 = proj(xs[i + 1], ys[j], vals[1])
                    p11 = proj(xs[i + 1], ys[j + 1], vals[2])
                    p01 = proj(xs[i], ys[j + 1], vals[3])
                    depth = 0.25 * (p00[2] + p10[2] + p11[2] + p01[2])
                    col = _pdf_colormap((0.25 * sum(vals) - zmin) / zspan)
                    quads.append((depth, [p00, p10, p11, p01], col))
            quads.sort(key=lambda q: q[0], reverse=True)
            c.setLineWidth(0.35)
            c.setStrokeColor(colors.HexColor("#222222"))
            for _d, pts, col in quads:
                c.setFillColor(col)
                p = c.beginPath()
                p.moveTo(pts[0][0], pts[0][1])
                for pt in pts[1:]:
                    p.lineTo(pt[0], pt[1])
                p.close()
                c.drawPath(p, stroke=1, fill=1)
        else:
            pad_l, pad_r, pad_t, pad_b = 14 * mm, 12 * mm, 8 * mm, 10 * mm
            px0, py0 = x + pad_l, y_bot + pad_b
            pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
            for j in range(len(ys) - 1):
                y0 = py0 + (ys[j] - ymin) / yspan * ph
                y1 = py0 + (ys[j + 1] - ymin) / yspan * ph
                for i in range(len(xs) - 1):
                    vals = (z_mat[j][i], z_mat[j][i + 1], z_mat[j + 1][i + 1], z_mat[j + 1][i])
                    if any(v is None or not math.isfinite(v) for v in vals):
                        continue
                    x0 = px0 + (xs[i] - xmin) / xspan * pw
                    x1 = px0 + (xs[i + 1] - xmin) / xspan * pw
                    c.setFillColor(_pdf_colormap((0.25 * sum(vals) - zmin) / zspan))
                    c.rect(x0, y0, max(0.3, x1 - x0), max(0.3, y1 - y0), stroke=0, fill=1)
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.8)
            c.rect(px0, py0, pw, ph, stroke=1, fill=0)

        c.setFillColor(colors.black)
        if region.plot_title:
            c.setFont(_FONT_BOLD, 9)
            c.drawCentredString(x + w / 2, y_top - 4.5 * mm, _truncate_pdf_text(c, region.plot_title, _FONT_BOLD, 9, w - 6 * mm))
        c.restoreState()
        return

    # --- 2D XY Plot (linear/log10 decade grid, dual-Y, markers, top legend) ---
    all_series = region.result.plot_series if (region.result and region.result.plot_series) else []
    prim_series = [s for s in all_series if s.get("axis", "y1") != "y2"]
    sec_series = [s for s in all_series if s.get("axis") == "y2" and s.get("x") and s.get("y")]
    has_y2 = len(sec_series) > 0
    markers = (all_series[0].get("markers") or []) if all_series else []

    log_x = bool(region.log_x)
    log_y = bool(region.log_y)

    def _tx(v: float) -> float:
        return math.log10(v) if log_x else v

    def _ty(v: float) -> float:
        return math.log10(v) if log_y else v

    all_x = [v for s in all_series for v in s.get("x", []) if math.isfinite(v) and (not log_x or v > 0)]
    all_y = [v for s in prim_series for v in s.get("y", []) if math.isfinite(v) and (not log_y or v > 0)]
    for mk in markers:
        mv = mk.get("value")
        if isinstance(mv, (int, float)) and math.isfinite(mv) and (not log_y or mv > 0):
            all_y.append(float(mv))
    if not all_x or not all_y:
        return

    c.saveState()
    y_bot = y_top - h
    has_legend = len(all_series) > 1
    pad_l = 18 * mm
    pad_r = (17 * mm) if has_y2 else (5 * mm)
    pad_t = (13.5 * mm) if has_legend else (8.5 * mm)
    pad_b = 11.5 * mm
    px0, py0 = x + pad_l, y_bot + pad_b
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b

    xmin, xmax = min(_tx(v) for v in all_x), max(_tx(v) for v in all_x)
    ymin, ymax = min(_ty(v) for v in all_y), max(_ty(v) for v in all_y)

    x_minor: list[float] = []
    if log_x:
        xticks, x_minor, xmin_d, xmax_d = _log_ticks(xmin, xmax)
    else:
        if abs(xmax - xmin) < 1e-12:
            xmin -= 1
            xmax += 1
        xticks = _nice_ticks(xmin, xmax, 6)
        xmin_d, xmax_d = min(xmin, xticks[0]), max(xmax, xticks[-1])

    y_minor: list[float] = []
    if log_y:
        yticks, y_minor, ymin_d, ymax_d = _log_ticks(ymin, ymax)
    else:
        if abs(ymax - ymin) < 1e-12:
            ymin -= 1
            ymax += 1
        else:
            yp = (ymax - ymin) * 0.06
            ymin = max(0.0, ymin - yp) if ymin >= 0 else (ymin - yp)
            ymax += yp
        yticks = _nice_ticks(ymin, ymax, 5)
        ymin_d, ymax_d = min(ymin, yticks[0]), max(ymax, yticks[-1])

    def sx(xv: float) -> float:
        return px0 + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * pw

    def sy(yv: float) -> float:
        return py0 + (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * ph

    y2_ticks: list[float] = []
    y2_min_d, y2_max_d = 0.0, 1.0
    if has_y2:
        all_y2 = [v for s in sec_series for v in s.get("y", []) if math.isfinite(v)]
        y2min, y2max = min(all_y2), max(all_y2)
        if abs(y2max - y2min) < 1e-12:
            y2min -= 1
            y2max += 1
        else:
            p2 = (y2max - y2min) * 0.06
            y2min = max(0.0, y2min - p2) if y2min >= 0 else (y2min - p2)
            y2max += p2
        y2_ticks = _nice_ticks(y2min, y2max, 5)
        y2_min_d, y2_max_d = min(y2min, y2_ticks[0]), max(y2max, y2_ticks[-1])

    def sy2(yv: float) -> float:
        return py0 + (yv - y2_min_d) / max(y2_max_d - y2_min_d, 1e-12) * ph

    # Minor log gridlines & ticks
    c.setStrokeColor(colors.HexColor("#EAEAEA"))
    c.setLineWidth(0.3)
    for xm in x_minor:
        xp = sx(xm)
        if px0 + 0.5 < xp < px0 + pw - 0.5:
            c.line(xp, py0, xp, py0 + ph)
            c.saveState()
            c.setStrokeColor(colors.HexColor("#555555"))
            c.line(xp, py0, xp, py0 + 1.0 * mm)
            c.restoreState()
    for ym in y_minor:
        yp = sy(ym)
        if py0 + 0.5 < yp < py0 + ph - 0.5:
            c.line(px0, yp, px0 + pw, yp)
            c.saveState()
            c.setStrokeColor(colors.HexColor("#555555"))
            c.line(px0, yp, px0 + 1.0 * mm, yp)
            c.restoreState()

    # Major grid & ticks
    c.setFont(_FONT_REGULAR, 7.2)
    last_x_r = -1e9
    for xt in xticks:
        xp = sx(xt)
        if px0 - 0.5 <= xp <= px0 + pw + 0.5:
            c.setStrokeColor(colors.HexColor("#D4D4D4"))
            c.setLineWidth(0.45)
            c.line(xp, py0, xp, py0 + ph)
            c.setStrokeColor(colors.black)
            c.line(xp, py0, xp, py0 - 1.2 * mm)
            c.setFillColor(colors.black)
            if log_x:
                if xp - 7 >= last_x_r + 3:
                    _draw_pdf_decade_label(c, xp, py0 - 4.0 * mm, int(round(xt)), align="center")
                    last_x_r = xp + 7
            else:
                lbl = _fmt_tick(xt)
                lw = c.stringWidth(lbl, _FONT_REGULAR, 7.2)
                if xp - lw / 2 >= last_x_r + 3:
                    c.drawCentredString(xp, py0 - 3.9 * mm, lbl)
                    last_x_r = xp + lw / 2

    last_y_p = -1e9
    for yt in yticks:
        yp = sy(yt)
        if py0 - 0.5 <= yp <= py0 + ph + 0.5:
            c.setStrokeColor(colors.HexColor("#D4D4D4"))
            c.setLineWidth(0.45)
            c.line(px0, yp, px0 + pw, yp)
            c.setStrokeColor(colors.black)
            c.line(px0 - 1.2 * mm, yp, px0, yp)
            c.setFillColor(colors.black)
            if abs(yp - last_y_p) >= 8.5:
                if log_y:
                    _draw_pdf_decade_label(c, px0 - 2.0 * mm, yp - 1.0 * mm, int(round(yt)), align="right")
                else:
                    c.setFont(_FONT_REGULAR, 7.2)
                    c.drawRightString(px0 - 2.0 * mm, yp - 1.0 * mm, _fmt_tick(yt))
                last_y_p = yp

    if has_y2:
        c.setFont(_FONT_REGULAR, 7.2)
        for y2t in y2_ticks:
            yp = sy2(y2t)
            if py0 - 0.5 <= yp <= py0 + ph + 0.5:
                c.setStrokeColor(colors.HexColor("#B02A37"))
                c.setLineWidth(0.6)
                c.line(px0 + pw, yp, px0 + pw + 1.2 * mm, yp)
                c.setFillColor(colors.HexColor("#B02A37"))
                c.drawString(px0 + pw + 2.0 * mm, yp - 1.0 * mm, _fmt_tick(y2t))

    # Clipped vector curves & markers
    palette = [
        colors.black,
        colors.HexColor("#1B4F72"),
        colors.HexColor("#1E6B3A"),
        colors.HexColor("#6C3483"),
        colors.HexColor("#A04000"),
    ]
    sec_palette = [colors.HexColor("#B02A37"), colors.HexColor("#0D6EFD")]
    dashes = [[], [4, 2], [1.5, 1.5], [5, 2, 1.5, 2]]

    c.saveState()
    clip = c.beginPath()
    clip.rect(px0, py0, pw, ph)
    c.clipPath(clip, stroke=0, fill=0)

    def _pdf_curve_style(s_obj: dict[str, Any], idx_i: int, *, secondary: bool = False):
        st = s_obj.get("style") if isinstance(s_obj.get("style"), dict) else {}
        def_col = sec_palette[idx_i % len(sec_palette)] if secondary else palette[idx_i % len(palette)]
        raw_c = str(st.get("color") or "").strip()
        col_c = colors.HexColor(raw_c) if re.match(r"^#[0-9A-Fa-f]{6}$", raw_c) else def_col
        raw_d = str(st.get("dash") or "").strip().lower()
        if raw_d in ("solid", "none"):
            d_pat: list[float] = []
        elif raw_d in ("dashed", "6,3"):
            d_pat = [4, 2]
        elif raw_d in ("dotted", "2,2"):
            d_pat = [1.5, 1.5]
        elif raw_d in ("dashdot", "8,3,2,3"):
            d_pat = [5, 2, 1.5, 2]
        else:
            d_pat = [4, 2] if secondary else dashes[idx_i % len(dashes)]
        raw_w = st.get("width")
        try:
            lw_v = max(0.6, min(3.5, float(raw_w) * 0.65)) if raw_w is not None else (1.1 if secondary else 1.3)
        except Exception:
            lw_v = 1.1 if secondary else 1.3
        return col_c, d_pat, lw_v

    for idx, s in enumerate(prim_series):
        pts = [
            (sx(_tx(xv)), sy(_ty(yv)))
            for xv, yv in zip(s.get("x", []), s.get("y", []))
            if math.isfinite(xv) and math.isfinite(yv) and (not log_x or xv > 0) and (not log_y or yv > 0)
        ]
        if len(pts) >= 2:
            col_c, dpat, lw_v = _pdf_curve_style(s, idx, secondary=False)
            c.setStrokeColor(col_c)
            c.setLineWidth(lw_v)
            c.setDash(dpat) if dpat else c.setDash()
            path = c.beginPath()
            path.moveTo(pts[0][0], pts[0][1])
            for pt in pts[1:]:
                path.lineTo(pt[0], pt[1])
            c.drawPath(path, stroke=1, fill=0)

    for idx, s in enumerate(sec_series):
        pts = [
            (sx(_tx(xv)), sy2(yv))
            for xv, yv in zip(s.get("x", []), s.get("y", []))
            if math.isfinite(xv) and math.isfinite(yv) and (not log_x or xv > 0)
        ]
        if len(pts) >= 2:
            col_c, dpat, lw_v = _pdf_curve_style(s, idx, secondary=True)
            c.setStrokeColor(col_c)
            c.setLineWidth(lw_v)
            c.setDash(dpat) if dpat else c.setDash()
            path = c.beginPath()
            path.moveTo(pts[0][0], pts[0][1])
            for pt in pts[1:]:
                path.lineTo(pt[0], pt[1])
            c.drawPath(path, stroke=1, fill=0)

    # Tolerance / limit markers
    placed_mk_ys: list[float] = []
    for mk in markers:
        mv = mk.get("value")
        if not isinstance(mv, (int, float)) or not math.isfinite(mv) or (log_y and mv <= 0):
            continue
        yp = sy(_ty(float(mv)))
        if py0 <= yp <= py0 + ph:
            c.setStrokeColor(colors.HexColor("#C62828"))
            c.setLineWidth(0.9)
            c.setDash([3.5, 2.5])
            c.line(px0, yp, px0 + pw, yp)
            c.setDash()
            mk_lbl = str(mk.get("label", _fmt_tick(float(mv))))
            c.setFont(_FONT_BOLD, 6.8)
            lw = c.stringWidth(mk_lbl, _FONT_BOLD, 6.8) + 4
            ly = (yp - 3.6 * mm) if (yp + 4.5 * mm > py0 + ph) else (yp + 1.4 * mm)
            for prev_y in placed_mk_ys:
                if abs(ly - prev_y) < 3.5 * mm:
                    ly = max(py0 + 1.5 * mm, ly - 3.8 * mm)
            placed_mk_ys.append(ly)
            bx = px0 + pw - lw - 1.5 * mm
            c.setFillColor(colors.white)
            c.rect(bx, ly - 0.8 * mm, lw, 3.2 * mm, stroke=0, fill=1)
            c.setFillColor(colors.HexColor("#C62828"))
            c.drawRightString(px0 + pw - 2.2 * mm, ly, mk_lbl)
    c.restoreState()

    # Plot frame
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    c.setDash()
    c.rect(px0, py0, pw, ph)

    # Top legend strip (above plot frame -> zero overlap with curves)
    if has_legend:
        leg_y = py0 + ph + 2.2 * mm
        c.setFont(_FONT_REGULAR, 7.0)
        cur_x = px0
        for idx, s in enumerate(prim_series):
            lbl = str(s.get("label", f"y{idx+1}"))[:22]
            item_w = 8 * mm + c.stringWidth(lbl, _FONT_REGULAR, 7.0) + 4 * mm
            if cur_x + item_w > px0 + pw:
                break
            c.setStrokeColor(palette[idx % len(palette)])
            c.setLineWidth(1.3)
            dpat = dashes[idx % len(dashes)]
            c.setDash(dpat) if dpat else c.setDash()
            c.line(cur_x, leg_y + 1.0 * mm, cur_x + 5.5 * mm, leg_y + 1.0 * mm)
            c.setDash()
            c.setFillColor(colors.black)
            c.drawString(cur_x + 7 * mm, leg_y, lbl)
            cur_x += item_w
        for idx, s in enumerate(sec_series):
            lbl = f"{str(s.get('label', f'y2_{idx+1}'))[:18]} [Y2]"
            item_w = 8 * mm + c.stringWidth(lbl, _FONT_REGULAR, 7.0) + 4 * mm
            if cur_x + item_w > px0 + pw:
                break
            c.setStrokeColor(sec_palette[idx % len(sec_palette)])
            c.setLineWidth(1.3)
            c.setDash([4, 2])
            c.line(cur_x, leg_y + 1.0 * mm, cur_x + 5.5 * mm, leg_y + 1.0 * mm)
            c.setDash()
            c.setFillColor(colors.HexColor("#B02A37"))
            c.drawString(cur_x + 7 * mm, leg_y, lbl)
            cur_x += item_w

    # Title & axis labels
    c.setFillColor(colors.black)
    if region.plot_title:
        c.setFont(_FONT_BOLD, 8.8)
        c.drawCentredString(px0 + pw / 2, y_top - 4.0 * mm, _truncate_pdf_text(c, region.plot_title, _FONT_BOLD, 8.8, w - 4 * mm))
    c.setFont(_FONT_REGULAR, 7.8)
    c.drawCentredString(px0 + pw / 2, y_bot + 1.6 * mm, region.x_label or "x")
    c.saveState()
    c.translate(x + 3.5 * mm, py0 + ph / 2)
    c.rotate(90)
    c.drawCentredString(0, 0, region.y_label or "y")
    c.restoreState()
    if has_y2 and region.y2_label:
        c.saveState()
        c.setFillColor(colors.HexColor("#B02A37"))
        c.translate(x + w - 3.2 * mm, py0 + ph / 2)
        c.rotate(-90)
        c.drawCentredString(0, 0, region.y2_label)
        c.restoreState()
    c.restoreState()


def _wrap_text(c: canvas.Canvas, text: str, font_name: str, font_size: float, max_w: float) -> list[str]:
    lines: list[str] = []
    safe_w = max(12.0, max_w)
    for para in text.splitlines() or [""]:
        words = para.split(" ")
        cur = ""
        for word in words:
            if c.stringWidth(word, font_name, font_size) > safe_w:
                if cur:
                    lines.append(cur)
                    cur = ""
                chunk = ""
                for ch in word:
                    if c.stringWidth(chunk + ch, font_name, font_size) <= safe_w or not chunk:
                        chunk += ch
                    else:
                        lines.append(chunk)
                        chunk = ch
                cur = chunk
                continue
            trial = f"{cur} {word}".strip()
            if c.stringWidth(trial, font_name, font_size) <= safe_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines or [""]


def _compute_pdf_table_col_widths(
    c: canvas.Canvas,
    hdr_cells: list[str] | None,
    rows: list[list[Any]],
    ncols: int,
    usable_w: float,
    font_size: float = 8.8,
) -> list[float]:
    """Auto-fit PDF table column widths from header and cell text measurements."""
    if ncols <= 1:
        return [usable_w]
    raw_widths: list[float] = []
    pad = 4.2 * mm
    for ci in range(ncols):
        max_w = 12.0 * mm
        if hdr_cells and ci < len(hdr_cells):
            hw = c.stringWidth(str(hdr_cells[ci]), _FONT_BOLD, font_size) + pad
            max_w = max(max_w, hw)
        for row in rows[:200]:
            if ci < len(row):
                txt = str(row[ci])
                # Measure longest line in cell
                for ln in txt.splitlines() or [""]:
                    rw = c.stringWidth(ln[:64], _FONT_REGULAR, font_size) + pad
                    max_w = max(max_w, rw)
        raw_widths.append(min(max_w, usable_w * 0.55))

    min_col = min(14.0 * mm, usable_w / (ncols * 1.6))
    clamped = [max(min_col, w) for w in raw_widths]
    total = sum(clamped)
    if total <= 0:
        return [usable_w / ncols] * ncols
    scaled = [w * (usable_w / total) for w in clamped]
    # Re-enforce minimum width if scaling compressed a narrow column too much
    if any(w < min_col * 0.85 for w in scaled):
        floor_w = min_col * 0.85
        scaled = [max(floor_w, w) for w in scaled]
        s_tot = sum(scaled)
        scaled = [w * (usable_w / s_tot) for w in scaled]
    return scaled


def _build_math_latex(region: Region) -> str:
    lhs_tex = region.latex or expr_to_latex(region.expression)
    if region.result and region.result.ok:
        if region.operator == "symbolic" and region.result.symbolic_latex:
            base = lhs_tex.split(r"\rightarrow")[0].strip()
            return rf"{base} \rightarrow {region.result.symbolic_latex}"
        if region.result.latex:
            if ":=" in region.expression and region.operator == "define":
                return lhs_tex
            if region.result.substitution_latex and region.show_substitution:
                return f"{lhs_tex} = {region.result.substitution_latex} = {region.result.latex}"
            clean_lhs = lhs_tex.rstrip("= ")
            return f"{clean_lhs} = {region.result.latex}"
    return lhs_tex


def _estimate_region_min_height(
    c: canvas.Canvas,
    math_renderer: PdfMathRenderer,
    region: Region,
    usable_w: float,
) -> float:
    """Estimate the minimum indivisible vertical height of a region for keep-together page breaks."""
    if region.kind == "area":
        return 10.0 * mm
    if region.kind == "text":
        is_hdr = region.text_style in ("title", "heading")
        fname = _FONT_BOLD if is_hdr else _FONT_REGULAR
        fsize = 12 if region.text_style == "title" else (11 if region.text_style == "heading" else 10)
        lines = _wrap_text(c, region.text or "", fname, fsize, usable_w)
        # Keep short paragraphs (<= 6 lines) and all headings intact; long paragraphs keep at least 2 lines
        keep_lines = len(lines) if (is_hdr or len(lines) <= 6) else 2
        return keep_lines * 5.0 * mm + 4.5 * mm
    if region.kind == "math":
        tex = _build_math_latex(region)
        box, scale = math_renderer.measure_latex(c, tex, max_width=usable_w - 6 * mm)
        err_h = (5.0 * mm) if (region.result and not region.result.ok and region.result.error) else 0.0
        return max(9.5 * mm, box.height * scale + 6.5) + err_h
    if region.kind == "plot":
        return 74.0 * mm + 6.0 * mm
    if region.kind == "table":
        row_h = 6.5 * mm
        return (
            (5.5 * mm if region.table_name else 0.0)
            + (row_h if region.headers else 0.0)
            + min(2, len(region.rows)) * row_h
            + 5.0 * mm
        )
    if region.kind == "solve":
        eq_texes = [expr_to_latex(f"{k} := {v}") for k, v in region.guesses.items()]
        eq_texes.extend(expr_to_latex(constr) for constr in region.constraints)
        if region.result and region.result.ok and region.result.latex:
            eq_texes.append(region.result.latex)
        return 12.0 * mm + sum(
            max(8.0 * mm, math_renderer.measure_latex(c, t, usable_w - 12 * mm)[0].height + 4.0)
            for t in eq_texes
        )
    if region.kind == "program":
        code_lines = (region.program_code or "").splitlines()
        return (len(code_lines) + 2) * 4.5 * mm + 10.0 * mm
    return 12.0 * mm


def _extract_toc_sections(worksheet: Worksheet) -> list[str]:
    """Collect document section headings for the automatic GOST title-page table of contents."""
    out: list[str] = []
    for r in worksheet.sorted_regions():
        if r.kind == "text" and r.text_style in ("title", "heading"):
            txt = " ".join((r.text or "").split()).strip()
            if txt and txt not in out:
                out.append(txt)
        elif r.kind == "area":
            txt = " ".join((r.area_title or "").split()).strip()
            if txt and txt not in out:
                out.append(txt)
    return out


def _draw_gost_title_page(
    c: canvas.Canvas,
    page_w: float,
    page_h: float,
    worksheet: Worksheet,
    left_margin: float,
    right_margin: float,
) -> None:
    """Draw a strict monochrome GOST title page with automatic table of contents (0 fills)."""
    import datetime as _dt

    ps = worksheet.page_settings
    stamp = ps.gost_stamp
    c.saveState()

    # Optional outer thin GOST title-page border (20mm left, 5mm other sides)
    if ps.gost_frame:
        c.setStrokeColor(colors.black)
        c.setLineWidth(1.0)
        c.rect(20 * mm, 5 * mm, page_w - 25 * mm, page_h - 10 * mm, stroke=1, fill=0)

    x_l = max(left_margin, 25 * mm)
    x_r = page_w - max(right_margin, 15 * mm)
    cx = (x_l + x_r) / 2.0
    usable_w = x_r - x_l

    # Organization header at top
    org = (stamp.organization or "").strip()
    y_cur = page_h - 24 * mm
    c.setFillColor(colors.black)
    if org:
        c.setFont(_FONT_BOLD, 11.5)
        for ln in _wrap_text(c, org.upper(), _FONT_BOLD, 11.5, usable_w)[:2]:
            c.drawCentredString(cx, y_cur, ln)
            y_cur -= 5.5 * mm
        c.setStrokeColor(colors.black)
        c.setLineWidth(0.7)
        c.line(x_l, y_cur + 1.5 * mm, x_r, y_cur + 1.5 * mm)
        y_cur -= 12 * mm
    else:
        y_cur -= 16 * mm

    # Document code
    doc_code = (stamp.document_code or "").strip()
    if doc_code:
        c.setFont(_FONT_REGULAR, 10.5)
        c.drawCentredString(cx, y_cur, f"Шифр документа: {doc_code}")
        y_cur -= 12 * mm

    # Document type + title
    c.setFont(_FONT_BOLD, 12.5)
    c.drawCentredString(cx, y_cur, "РАСЧЕТНО-ПОЯСНИТЕЛЬНАЯ ЗАПИСКА")
    y_cur -= 10 * mm

    title_txt = (worksheet.title or stamp.title or "Инженерный расчет").strip()
    c.setFont(_FONT_BOLD, 15.5)
    for ln in _wrap_text(c, title_txt, _FONT_BOLD, 15.5, usable_w)[:4]:
        c.drawCentredString(cx, y_cur, ln)
        y_cur -= 7.2 * mm

    if worksheet.description:
        y_cur -= 3 * mm
        c.setFont(_FONT_REGULAR, 10.0)
        for ln in _wrap_text(c, worksheet.description, _FONT_REGULAR, 10.0, usable_w - 10 * mm)[:4]:
            c.drawCentredString(cx, y_cur, ln)
            y_cur -= 4.8 * mm

    # Auto table of contents (sections)
    sections = _extract_toc_sections(worksheet)
    if sections:
        y_cur -= 10 * mm
        c.setFont(_FONT_BOLD, 11.0)
        c.drawString(x_l, y_cur, "СОДЕРЖАНИЕ")
        c.setLineWidth(0.6)
        c.line(x_l, y_cur - 1.8 * mm, x_r, y_cur - 1.8 * mm)
        y_cur -= 6.5 * mm
        c.setFont(_FONT_REGULAR, 9.8)
        for idx, sec in enumerate(sections[:16], start=1):
            if y_cur < 66 * mm:
                break
            entry = sec if sec[0].isdigit() else f"{idx}. {sec}"
            c.drawString(x_l + 2 * mm, y_cur, _truncate_pdf_text(c, entry, _FONT_REGULAR, 9.8, usable_w - 4 * mm))
            y_cur -= 5.0 * mm

    # Signatures block (bottom-right area, strict monochrome)
    sig_y = 48 * mm
    author_txt = (stamp.author or worksheet.author or "____________________").strip()
    checker_txt = (stamp.checker or "____________________").strip()
    c.setFont(_FONT_REGULAR, 10.5)
    c.drawString(x_l + usable_w * 0.36, sig_y, f"Разработал:  {author_txt}")
    c.drawRightString(x_r, sig_y, "______________")
    c.drawString(x_l + usable_w * 0.36, sig_y - 9 * mm, f"Проверил:    {checker_txt}")
    c.drawRightString(x_r, sig_y - 9 * mm, "______________")

    # Year / date at bottom center
    date_txt = (ps.header_date or "").strip()
    year_txt = date_txt if date_txt else str(_dt.datetime.now().year)
    c.setFont(_FONT_REGULAR, 10.5)
    c.drawCentredString(cx, 16 * mm, year_txt)

    c.restoreState()


def _draw_integrity_stamp(
    c: canvas.Canvas,
    worksheet: Worksheet,
    x: float,
    y_bottom: float,
    width: float,
    height: float,
) -> None:
    """Draw a strict monochrome SHA-256 verification stamp with vector barcode (0 color fills)."""
    from openmath.signoff import build_integrity_stamp_summary, sha256_barcode_bits

    info = build_integrity_stamp_summary(worksheet)
    digest = info["combined_sha256"]
    bits = sha256_barcode_bits(digest, max_bytes=14)

    c.saveState()
    c.setFillColor(colors.white)
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    c.rect(x, y_bottom, width, height, stroke=1, fill=1)

    pad = 2.6 * mm
    bc_w = min(56 * mm, width * 0.34)
    bc_x = x + width - pad - bc_w
    bc_y = y_bottom + 5.2 * mm
    bc_h = height - 9.2 * mm

    # Pure-Python monochrome vector SHA-256 barcode
    if bits:
        bar_w = bc_w / len(bits)
        c.setFillColor(colors.black)
        for idx, bit in enumerate(bits):
            if bit:
                c.rect(bc_x + idx * bar_w, bc_y, bar_w * 0.92, bc_h, stroke=0, fill=1)
    c.setFillColor(colors.black)
    c.setFont(_FONT_MONO, 6.2)
    c.drawCentredString(bc_x + bc_w / 2.0, y_bottom + 2.0 * mm, digest[:16].upper())

    # Left metadata text column
    tx = x + pad
    ty = y_bottom + height - 4.4 * mm
    c.setFont(_FONT_BOLD, 7.6)
    c.drawString(tx, ty, "ШТАМП ПОДЛИННОСТИ И ВЕРИФИКАЦИИ РАСЧЁТА (SHA-256)")

    c.setFont(_FONT_MONO, 6.6)
    c.drawString(tx, ty - 4.2 * mm, f"SHA-256: {digest[:32]}")
    c.drawString(tx, ty - 7.6 * mm, f"         {digest[32:]}")

    chk_txt = (
        f"{'PASS' if info['checks_ok'] else 'FAIL'} ({info['checks_passed']}/{info['checks_total']})"
        if info["checks_total"] > 0
        else "нет проверок"
    )
    c.setFont(_FONT_REGULAR, 7.0)
    c.drawString(
        tx,
        ty - 11.4 * mm,
        f"Проверки: {chk_txt} | Аудит: Grade {info['audit_grade']} ({info['audit_score']}/100)",
    )
    meta_tail = f"Дата: {info['signed_at_utc']}"
    if info["author"]:
        meta_tail += f" | Автор: {info['author'][:28]}"
    c.drawString(tx, ty - 15.0 * mm, meta_tail)
    c.restoreState()


def _render_pdf_pass(
    worksheet: Worksheet,
    dst: pathlib.Path,
    total_pages_hint: int,
    *,
    existing_canvas: canvas.Canvas | None = None,
    bookmark_prefix: str = "",
    finalize: bool = True,
    signed: bool = False,
) -> int:
    ps: PageSettings = worksheet.page_settings
    base_size = LETTER if ps.paper_size == "Letter" else A4
    page_w, page_h = landscape(base_size) if ps.orientation == "landscape" else base_size

    if existing_canvas is not None:
        c = existing_canvas
        c.setPageSize((page_w, page_h))
    else:
        c = canvas.Canvas(str(dst), pagesize=(page_w, page_h))
        c.setTitle(worksheet.title or "OpenMath Calculation")
        c.setAuthor(worksheet.author or "")

    math_renderer = PdfMathRenderer(_FONT_REGULAR, _FONT_ITALIC, _FONT_BOLD, base_size=10.5)

    has_gost_header = bool(ps.header_text or ps.header_date or ps.gost_stamp.organization or worksheet.metadata.get("date"))
    has_std_header = bool(ps.header_text or worksheet.title or ps.header_date or ps.gost_stamp.organization or worksheet.metadata.get("date"))
    has_std_footer = bool(ps.show_page_numbers or ps.footer_text or ps.gost_stamp.organization or worksheet.author)

    left_margin = (25.0 if ps.gost_frame else ps.margin_left_mm) * mm
    right_margin = (10.0 if ps.gost_frame else ps.margin_right_mm) * mm
    if ps.gost_frame:
        top_margin = (16.5 if has_gost_header else 12.0) * mm
    else:
        top_margin = max(ps.margin_top_mm, 17.5 if has_std_header else ps.margin_top_mm) * mm

    usable_w = page_w - left_margin - right_margin
    pages_drawn = 1
    y = page_h - top_margin

    def _page_bottom_limit(page_no: int) -> float:
        if ps.gost_frame:
            return _gost_page_bottom_limit_mm(page_no, has_footer=bool(ps.footer_text)) * mm
        return max(ps.margin_bottom_mm, 17.5 if has_std_footer else ps.margin_bottom_mm) * mm

    def _cur_bottom() -> float:
        return _page_bottom_limit(pages_drawn)

    def _cur_usable_h() -> float:
        return max(40.0 * mm, page_h - top_margin - _cur_bottom())

    def _start_page(page_no: int) -> float:
        tot = max(total_pages_hint, page_no)
        if ps.gost_frame:
            stamp = ps.gost_stamp.model_copy()
            if not stamp.title:
                stamp.title = worksheet.title
            if not stamp.author:
                stamp.author = worksheet.author
            _draw_gost_frame(c, page_w, page_h, stamp, page_no, tot)
        _draw_page_headers_footers(c, page_w, page_h, worksheet, page_no, tot, left_margin, right_margin)
        return page_h - top_margin

    def _new_page() -> None:
        nonlocal y, pages_drawn
        c.showPage()
        pages_drawn += 1
        y = _start_page(pages_drawn)

    def _ensure_space(needed: float) -> None:
        # Never force an empty page if block itself exceeds total page height
        cur_bot = _cur_bottom()
        eff_needed = min(needed, _cur_usable_h() - 2 * mm)
        if y - eff_needed < cur_bot and y < (page_h - top_margin - 1.0 * mm):
            _new_page()

    if ps.include_title_page:
        _draw_gost_title_page(c, page_w, page_h, worksheet, left_margin, right_margin)
        c.bookmarkPage(f"{bookmark_prefix}openmath_title_page")
        c.addOutlineEntry("Титульный лист", f"{bookmark_prefix}openmath_title_page", level=0, closed=False)
        c.showPage()
        pages_drawn += 1

    y = _start_page(pages_drawn)

    # Document header + root outline bookmark
    has_root_bookmark = False
    if worksheet.title:
        c.bookmarkPage(f"{bookmark_prefix}openmath_doc_root")
        c.addOutlineEntry(worksheet.title, f"{bookmark_prefix}openmath_doc_root", level=0, closed=False)
        has_root_bookmark = True
        c.setFont(_FONT_BOLD, 14)
        c.setFillColor(colors.black)
        c.drawCentredString(left_margin + usable_w / 2, y - 5 * mm, _truncate_pdf_text(c, worksheet.title, _FONT_BOLD, 14, usable_w))
        y -= 11 * mm
    if worksheet.description:
        c.setFont(_FONT_REGULAR, 9.5)
        for line in _wrap_text(c, worksheet.description, _FONT_REGULAR, 9.5, usable_w):
            _ensure_space(5 * mm)
            c.drawString(left_margin, y, line)
            y -= 4.6 * mm
        y -= 3 * mm

    ordered_regions = worksheet.sorted_regions()
    hidden_areas = [
        r for r in ordered_regions if r.kind == "area" and (r.area_collapsed or r.area_hide_on_export)
    ]

    def _hidden_in_area(r: Region) -> bool:
        if r.kind == "area":
            return False
        for a in hidden_areas:
            if a.page == r.page and a.y < r.y < a.y + (a.area_height_mm or 70.0):
                return True
        return False

    visible_regions = [r for r in ordered_regions if not _hidden_in_area(r)]
    tbl_counter = 0

    for r_idx, region in enumerate(visible_regions):
        next_region = visible_regions[r_idx + 1] if (r_idx + 1) < len(visible_regions) else None

        if region.kind == "area":
            hdr_h = _estimate_region_min_height(c, math_renderer, region, usable_w)
            keep_h = hdr_h
            if next_region is not None and not (region.area_collapsed or region.area_hide_on_export):
                next_h = _estimate_region_min_height(c, math_renderer, next_region, usable_w)
                if hdr_h + next_h <= _cur_usable_h():
                    keep_h = hdr_h + next_h
            _ensure_space(keep_h)
            bm_key = f"{bookmark_prefix}openmath_area_{r_idx}"
            area_label = " ".join((region.area_title or "Область расчёта").split()).strip()
            c.bookmarkPage(bm_key)
            c.addOutlineEntry(area_label, bm_key, level=1 if has_root_bookmark else 0, closed=False)
            c.setFont(_FONT_BOLD, 10.5)
            c.setFillColor(colors.black)
            suffix = (
                " [свёрнуто]"
                if region.area_collapsed
                else (" [промежуточные вычисления скрыты]" if region.area_hide_on_export else "")
            )
            c.drawString(left_margin, y, f"{region.area_title or 'Область расчёта'}{suffix}")
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.6)
            c.line(left_margin, y - 1.8 * mm, left_margin + usable_w, y - 1.8 * mm)
            y -= 7 * mm
            continue

        if region.kind == "text":
            is_hdr = region.text_style in ("title", "heading")
            pre_gap = (4.5 * mm) if (is_hdr and y < page_h - top_margin - 10 * mm) else 0.0
            fname = _FONT_BOLD if is_hdr else _FONT_REGULAR
            fsize = 12 if region.text_style == "title" else (11 if region.text_style == "heading" else 10)
            lines = _wrap_text(c, region.text or "", fname, fsize, usable_w)
            text_h = len(lines) * 5.0 * mm + 3.5 * mm

            # Keep headings/titles together with the following formula, plot, table, or paragraph
            if is_hdr and next_region is not None:
                next_h = _estimate_region_min_height(c, math_renderer, next_region, usable_w)
                if pre_gap + text_h + next_h <= _cur_usable_h() and y - (pre_gap + text_h + next_h) < _cur_bottom():
                    _new_page()
                    pre_gap = 0.0
            elif len(lines) <= 6:
                _ensure_space(pre_gap + text_h)
            else:
                _ensure_space(pre_gap + 2 * 5.0 * mm + 3.0 * mm)

            if pre_gap > 0 and y < page_h - top_margin - 10 * mm:
                y -= pre_gap
            if is_hdr:
                hdr_label = " ".join((region.text or "").split()).strip()
                if hdr_label:
                    bm_key = f"{bookmark_prefix}openmath_hdr_{r_idx}"
                    c.bookmarkPage(bm_key)
                    c.addOutlineEntry(hdr_label, bm_key, level=1 if has_root_bookmark else 0, closed=False)
            c.setFont(fname, fsize)
            c.setFillColor(colors.black)
            for li, line in enumerate(lines):
                if y - 5.0 * mm < _cur_bottom():
                    _new_page()
                    c.setFont(fname, fsize)
                    c.setFillColor(colors.black)
                c.drawString(left_margin, y, line)
                y -= 5.0 * mm
            y -= 3.0 * mm

        elif region.kind == "math":
            val_raw = region.result.value if (region.result and region.result.ok) else None
            is_large_matrix = (
                isinstance(val_raw, list)
                and len(val_raw) > 10
                and region.operator in ("define_eval", "eval")
            )
            if is_large_matrix and isinstance(val_raw, list):
                mat_rows = [
                    [f"{float(c):.4g}" if isinstance(c, (int, float)) else str(c) for c in (row if isinstance(row, list) else [row])]
                    for row in val_raw
                ]
                ncols = max((len(r) for r in mat_rows), default=1)
                lhs_name = region.expression.split(":=", 1)[0].strip() if ":=" in region.expression else (region.expression or "M")
                u_sfx = f", {region.result.unit}" if (region.result and region.result.unit) else ""
                hdr_cells = ["№"] + [f"[{ci}]" for ci in range(ncols)]
                numbered_rows = [[str(ri)] + r for ri, r in enumerate(mat_rows)]
                tbl_font_sz = 8.4
                col_widths = _compute_pdf_table_col_widths(c, hdr_cells, numbered_rows, ncols + 1, usable_w, tbl_font_sz)

                def _draw_mat_row(cells: list[str], is_hdr: bool) -> None:
                    nonlocal y
                    rh = 5.8 * mm
                    c.setStrokeColor(colors.black)
                    c.setLineWidth(0.45)
                    c.setFillColor(colors.black)
                    c.setFont(_FONT_BOLD if is_hdr else _FONT_REGULAR, tbl_font_sz)
                    cx = left_margin
                    for ci in range(ncols + 1):
                        cw = col_widths[ci]
                        c.rect(cx, y - rh, cw, rh, stroke=1, fill=0)
                        txt = cells[ci] if ci < len(cells) else ""
                        if is_hdr:
                            c.drawCentredString(cx + cw / 2.0, y - rh + 1.8 * mm, _truncate_pdf_text(c, txt, _FONT_BOLD, tbl_font_sz, cw - 2 * mm))
                        else:
                            c.drawString(cx + 1.5 * mm, y - rh + 1.8 * mm, _truncate_pdf_text(c, txt, _FONT_REGULAR, tbl_font_sz, cw - 2.5 * mm))
                        cx += cw
                    y -= rh

                _ensure_space(5.5 * mm + 5.8 * mm * 3 + 4 * mm)
                c.setFont(_FONT_BOLD, 9.6)
                c.setFillColor(colors.black)
                mat_title = f"Матрица {lhs_name} ({len(mat_rows)}×{ncols}{u_sfx})"
                c.drawString(left_margin, y, _truncate_pdf_text(c, mat_title, _FONT_BOLD, 9.6, usable_w))
                y -= 5.0 * mm
                _draw_mat_row(hdr_cells, is_hdr=True)
                for row_cells in numbered_rows:
                    if y - 5.8 * mm < _cur_bottom():
                        _new_page()
                        c.setFont(_FONT_ITALIC, 9.0)
                        c.setFillColor(colors.black)
                        c.drawString(left_margin, y, f"Продолжение матрицы {lhs_name}")
                        y -= 4.6 * mm
                        _draw_mat_row(hdr_cells, is_hdr=True)
                    _draw_mat_row(row_cells, is_hdr=False)
                y -= 4.5 * mm
                continue

            tex = _build_math_latex(region)
            box, scale = math_renderer.measure_latex(c, tex, max_width=usable_w - 6 * mm)
            err_h = (5.0 * mm) if (region.result and not region.result.ok and region.result.error) else 0.0
            needed = max(9.5 * mm, box.height * scale + 6.5) + err_h
            _ensure_space(needed)
            used = math_renderer.draw_latex(c, tex, left_margin + 3 * mm, y, max_width=usable_w - 6 * mm)
            y -= used + 2.5
            if region.result and not region.result.ok and region.result.error:
                c.setFont(_FONT_ITALIC, 8.5)
                c.setFillColor(colors.HexColor("#8B0000"))
                c.drawString(left_margin + 4 * mm, y, f"Error: {region.result.error}")
                c.setFillColor(colors.black)
                y -= 4.5 * mm

        elif region.kind == "table":
            tbl_counter += 1
            ncols = max(len(region.headers), max((len(r) for r in region.rows), default=1))
            tbl_font_sz = 8.8
            line_h = 3.9 * mm
            hdr_cells: list[str] | None = None
            if region.headers:
                hdr_cells = [
                    f"{h}, {region.column_units[i]}" if (i < len(region.column_units) and region.column_units[i]) else h
                    for i, h in enumerate(region.headers)
                ]
            col_widths = _compute_pdf_table_col_widths(c, hdr_cells, region.rows, ncols, usable_w, tbl_font_sz)

            def _measure_tbl_row(cells: list[Any], is_hdr: bool) -> tuple[float, list[list[str]]]:
                fname = _FONT_BOLD if is_hdr else _FONT_REGULAR
                wrapped_cols: list[list[str]] = []
                max_lines = 1
                for ci in range(ncols):
                    txt = str(cells[ci]) if ci < len(cells) else ""
                    wlines = _wrap_text(c, txt, fname, tbl_font_sz, col_widths[ci] - 3.2 * mm)
                    wrapped_cols.append(wlines)
                    if len(wlines) > max_lines:
                        max_lines = len(wlines)
                rh = max(6.4 * mm, max_lines * line_h + 2.4 * mm)
                return rh, wrapped_cols

            def _draw_tbl_row(cells: list[Any], is_hdr: bool, precomputed: tuple[float, list[list[str]]] | None = None) -> None:
                nonlocal y
                rh, wrapped_cols = precomputed if precomputed is not None else _measure_tbl_row(cells, is_hdr)
                fname = _FONT_BOLD if is_hdr else _FONT_REGULAR
                c.setStrokeColor(colors.black)
                c.setLineWidth(0.5)
                c.setFillColor(colors.black)
                c.setFont(fname, tbl_font_sz)
                cx = left_margin
                for ci in range(ncols):
                    cw = col_widths[ci]
                    c.rect(cx, y - rh, cw, rh, stroke=1, fill=0)
                    wlines = wrapped_cols[ci]
                    total_text_h = len(wlines) * line_h
                    top_pad = max(1.2 * mm, (rh - total_text_h) / 2.0)
                    ty = y - top_pad - 2.9 * mm
                    for ln in wlines:
                        if is_hdr:
                            c.drawCentredString(cx + cw / 2.0, ty, ln)
                        else:
                            c.drawString(cx + 1.6 * mm, ty, ln)
                        ty -= line_h
                    cx += cw
                y -= rh

            hdr_measured = _measure_tbl_row(hdr_cells, True) if hdr_cells is not None else None
            hdr_h = hdr_measured[0] if hdr_measured else 0.0
            first_rows_h = sum(_measure_tbl_row(r, False)[0] for r in region.rows[:2])
            fresh_page_usable_h = (page_h - top_margin) - _page_bottom_limit(pages_drawn + 1) - 4.8 * mm
            hdr_compact_measured: tuple[float, list[list[str]]] | None = None
            if hdr_measured is not None:
                compact_cols = [
                    ([f"{col[0][: max(1, len(col[0]) - 1)]}…" if len(col) > 1 else col[0]] if col else [""])
                    for col in hdr_measured[1]
                ]
                hdr_compact_measured = (max(6.4 * mm, line_h + 2.4 * mm), compact_cols)

            # Repeat full header on continuation pages ONLY if it fits cleanly within <= 45% of printable height
            repeat_hdr_full = hdr_measured is not None and hdr_h <= 0.45 * fresh_page_usable_h
            cont_hdr_measured = hdr_measured if repeat_hdr_full else hdr_compact_measured
            cont_hdr_h = cont_hdr_measured[0] if cont_hdr_measured is not None else 0.0

            def _start_table_continuation(*, draw_hdr: bool = True) -> None:
                nonlocal y
                _new_page()
                c.setFont(_FONT_ITALIC, 9.2)
                c.setFillColor(colors.black)
                c.drawString(left_margin, y, f"Продолжение таблицы {tbl_counter}")
                y -= 4.8 * mm
                if draw_hdr and cont_hdr_measured is not None:
                    _draw_tbl_row(hdr_cells or [], is_hdr=True, precomputed=cont_hdr_measured)

            def _draw_row_paginated(
                row_vals: list[Any],
                *,
                is_hdr: bool,
                measured: tuple[float, list[list[str]]],
            ) -> None:
                nonlocal y
                rh_full, wrapped_full = measured
                avail_now = y - _cur_bottom()
                if rh_full <= avail_now:
                    _draw_tbl_row(row_vals, is_hdr=is_hdr, precomputed=measured)
                    return
                fresh_avail = (page_h - top_margin) - _page_bottom_limit(pages_drawn + 1) - 4.8 * mm - (
                    0.0 if is_hdr else cont_hdr_h
                )
                if rh_full <= fresh_avail:
                    _start_table_continuation(draw_hdr=not is_hdr)
                    _draw_tbl_row(row_vals, is_hdr=is_hdr, precomputed=measured)
                    return
                # Tall row/header exceeds printable height -> slice wrapped cell lines across pages safely
                max_lines_total = max((len(col) for col in wrapped_full), default=1)
                line_idx = 0
                while line_idx < max_lines_total:
                    avail_chunk = y - _cur_bottom()
                    if avail_chunk < max(6.4 * mm, line_h + 2.4 * mm):
                        _start_table_continuation(draw_hdr=not is_hdr)
                        avail_chunk = y - _cur_bottom()
                    fit_lines = max(1, int((avail_chunk - 2.4 * mm) // line_h))
                    chunk_cols = [col[line_idx : line_idx + fit_lines] for col in wrapped_full]
                    chunk_max = max((len(col) for col in chunk_cols), default=1)
                    chunk_rh = max(6.4 * mm, chunk_max * line_h + 2.4 * mm)
                    if y - chunk_rh < _cur_bottom() and y < (page_h - top_margin - 1.0 * mm):
                        _start_table_continuation(draw_hdr=not is_hdr)
                        avail_chunk = y - _cur_bottom()
                        fit_lines = max(1, int((avail_chunk - 2.4 * mm) // line_h))
                        chunk_cols = [col[line_idx : line_idx + fit_lines] for col in wrapped_full]
                        chunk_max = max((len(col) for col in chunk_cols), default=1)
                        chunk_rh = max(6.4 * mm, chunk_max * line_h + 2.4 * mm)
                    _draw_tbl_row(row_vals, is_hdr=is_hdr, precomputed=(chunk_rh, chunk_cols))
                    line_idx += fit_lines

            min_start_h = min(
                (5.5 * mm) + min(hdr_h, 24.0 * mm) + first_rows_h + 4.0 * mm,
                (5.5 * mm) + min(hdr_h, 24.0 * mm) + 12.0 * mm,
            )
            _ensure_space(min_start_h)

            c.setFont(_FONT_BOLD, 9.8)
            c.setFillColor(colors.black)
            tbl_title = f"Таблица {tbl_counter} — {region.table_name}" if region.table_name else f"Таблица {tbl_counter}"
            c.drawString(left_margin, y, _truncate_pdf_text(c, tbl_title, _FONT_BOLD, 9.8, usable_w))
            y -= 5.2 * mm
            if hdr_cells is not None and hdr_measured is not None:
                _draw_row_paginated(hdr_cells, is_hdr=True, measured=hdr_measured)

            for r in region.rows:
                row_m = _measure_tbl_row(r, is_hdr=False)
                _draw_row_paginated(r, is_hdr=False, measured=row_m)
            y -= 5 * mm

        elif region.kind == "solve":
            # Render Solve Block with crisp 2D equations inside a bordered engineering box (with page-break safety)
            eq_texes = [expr_to_latex(f"{k} := {v}") for k, v in region.guesses.items()]
            eq_texes.extend(expr_to_latex(constr) for constr in region.constraints)
            if region.result and region.result.ok and region.result.latex:
                eq_texes.append(region.result.latex)
            eq_heights = [
                max(8 * mm, math_renderer.measure_latex(c, t, usable_w - 12 * mm)[0].height + 4.0)
                for t in eq_texes
            ]
            est_h = 10 * mm + sum(eq_heights)
            if est_h + 6 * mm <= _cur_usable_h():
                _ensure_space(est_h + 6 * mm)
            else:
                _ensure_space(20 * mm)
            box_top = y + 3 * mm
            c.setFont(_FONT_BOLD, 9.5)
            c.setFillColor(colors.black)
            c.drawString(left_margin + 3 * mm, y - 1 * mm, f"Блок решения (Solve Block — {region.solve_mode.upper()})")
            y -= 6.5 * mm
            for t, eh in zip(eq_texes, eq_heights):
                if y - eh < _cur_bottom():
                    c.setStrokeColor(colors.black)
                    c.setLineWidth(0.6)
                    c.rect(left_margin, y - 1 * mm, usable_w, box_top - (y - 1 * mm), stroke=1, fill=0)
                    _new_page()
                    box_top = y + 3 * mm
                    c.setFont(_FONT_BOLD, 9.2)
                    c.setFillColor(colors.black)
                    c.drawString(
                        left_margin + 3 * mm,
                        y - 1 * mm,
                        f"Блок решения (продолжение — {region.solve_mode.upper()})",
                    )
                    y -= 6.5 * mm
                used = math_renderer.draw_latex(c, t, left_margin + 6 * mm, y, max_width=usable_w - 12 * mm)
                y -= used + 2.0
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.6)
            c.rect(left_margin, y - 1 * mm, usable_w, box_top - (y - 1 * mm), stroke=1, fill=0)
            y -= 6 * mm

        elif region.kind == "program":
            code_lines = (region.program_code or "").splitlines()
            hdr = f"Программный блок ({region.program_lang}): {region.program_target}" if region.program_target else f"Программный блок ({region.program_lang})"
            total_h = (len(code_lines) + 2) * 4.5 * mm + 10 * mm
            if total_h <= _cur_usable_h():
                _ensure_space(total_h)
            else:
                _ensure_space(20 * mm)
            if y < page_h - top_margin - 10 * mm:
                y -= 4.5 * mm
            c.setFont(_FONT_BOLD, 9.5)
            c.setFillColor(colors.black)
            c.drawString(left_margin, y, hdr)
            y -= 4.8 * mm
            bar_top = y + 2 * mm
            c.setFont(_FONT_MONO, 8.5)
            for cl in code_lines:
                if y - 4.5 * mm < _cur_bottom():
                    c.setStrokeColor(colors.black)
                    c.setLineWidth(1.2)
                    c.line(left_margin + 2.5 * mm, bar_top, left_margin + 2.5 * mm, y + 2 * mm)
                    _new_page()
                    bar_top = y + 2 * mm
                    c.setFont(_FONT_MONO, 8.5)
                c.drawString(left_margin + 5 * mm, y, cl[:95])
                y -= 4.2 * mm
            c.setStrokeColor(colors.black)
            c.setLineWidth(1.2)
            c.line(left_margin + 2.5 * mm, bar_top, left_margin + 2.5 * mm, y + 2 * mm)
            if region.result and region.result.ok and region.result.latex:
                tgt = f"{expr_to_latex(region.program_target)} = " if region.program_target else ""
                res_tex = f"{tgt}{region.result.latex}"
                rbox, rscale = math_renderer.measure_latex(c, res_tex, max_width=usable_w - 10 * mm)
                _ensure_space(max(9 * mm, rbox.height * rscale + 5))
                used = math_renderer.draw_latex(c, res_tex, left_margin + 5 * mm, y, max_width=usable_w - 10 * mm)
                y -= used + 2.0
            y -= 4 * mm

        elif region.kind == "plot":
            plot_h = 74 * mm
            _ensure_space(plot_h + 6 * mm)
            _draw_vector_plot(c, region, left_margin, y, usable_w, plot_h)
            y -= plot_h + 6 * mm

    if signed:
        stamp_h = 22 * mm
        _ensure_space(stamp_h + 4 * mm)
        stamp_y = max(_cur_bottom(), y - stamp_h - 2 * mm)
        _draw_integrity_stamp(c, worksheet, left_margin, stamp_y, usable_w, stamp_h)

    if finalize:
        c.save()
    else:
        c.showPage()
    return pages_drawn


def export_pdf(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    signed: bool = False,
) -> pathlib.Path:
    """Export an evaluated OpenMath `Worksheet` into a vector 2D-math PDF (A4/Letter, optional GOST frame & SHA-256 stamp)."""
    _register_unicode_fonts()
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    # Two-pass render whenever document has >1 page so `Лист X из Y` is exact on every page
    if signed:
        pages = _render_pdf_pass(worksheet, dst, total_pages_hint=1, signed=True)
        if pages > 1:
            _render_pdf_pass(worksheet, dst, total_pages_hint=pages, signed=True)
    else:
        pages = _render_pdf_pass(worksheet, dst, total_pages_hint=1)
        if pages > 1:
            _render_pdf_pass(worksheet, dst, total_pages_hint=pages)
    return dst


def export_merged_pdf(
    worksheets: list[Worksheet],
    out_path: str | pathlib.Path,
    *,
    album_title: str = "OpenMath Batch Album",
) -> pathlib.Path:
    """Assemble multiple evaluated OpenMath worksheets into a single vector PDF album with per-variant bookmarks."""
    if not worksheets:
        raise ValueError("worksheets list must not be empty for export_merged_pdf")
    _register_unicode_fonts()
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    first_ps = worksheets[0].page_settings
    base_size = LETTER if first_ps.paper_size == "Letter" else A4
    page_w, page_h = landscape(base_size) if first_ps.orientation == "landscape" else base_size

    c = canvas.Canvas(str(dst), pagesize=(page_w, page_h))
    c.setTitle(album_title or "OpenMath Batch Album")
    c.setAuthor(worksheets[0].author or "")

    for idx, ws in enumerate(worksheets, start=1):
        _render_pdf_pass(
            ws,
            dst,
            total_pages_hint=1,
            existing_canvas=c,
            bookmark_prefix=f"var{idx}_",
            finalize=False,
        )

    c.save()
    return dst

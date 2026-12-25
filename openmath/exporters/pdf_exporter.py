"""Crisp vector PDF exporter (ReportLab) supporting A4 pages, Cyrillic TTF fonts,
optional GOST 2.104-2006 frame & title block, vector 2D plots, and clean monochrome tables.
"""

from __future__ import annotations

import math
import os
import pathlib
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER, landscape
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from openmath.engine.latex_parser import expr_to_latex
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


def _draw_gost_frame(c: canvas.Canvas, page_w: float, page_h: float, stamp: GostStamp, page_num: int, total_pages: int) -> None:
    """Draw GOST 2.104-2006 / SPDS drawing border and title block (Form 2a on sheets >= 1)."""
    c.saveState()
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.7 * mm)
    left, right, top, bottom = 20 * mm, 5 * mm, 5 * mm, 5 * mm
    c.rect(left, bottom, page_w - left - right, page_h - top - bottom)

    # Compact GOST title block at bottom (height 15mm on all pages)
    tb_h = 15 * mm
    tb_w = page_w - left - right
    c.setLineWidth(0.5 * mm)
    c.rect(left, bottom, tb_w, tb_h)

    # Vertical divisions
    x_author = left + 55 * mm
    x_code = page_w - right - 55 * mm
    x_sheet = page_w - right - 15 * mm

    c.line(x_author, bottom, x_author, bottom + tb_h)
    c.line(x_code, bottom, x_code, bottom + tb_h)
    c.line(x_sheet, bottom, x_sheet, bottom + tb_h)
    c.line(left, bottom + tb_h / 2, x_author, bottom + tb_h / 2)
    c.line(x_sheet, bottom + tb_h / 2, page_w - right, bottom + tb_h / 2)

    c.setFillColor(colors.black)
    c.setFont(_FONT_REGULAR, 8)
    c.drawString(left + 2 * mm, bottom + tb_h - 5.5 * mm, f"Разраб.: {stamp.author or '—'}")
    c.drawString(left + 2 * mm, bottom + 2.5 * mm, f"Пров.: {stamp.checker or '—'}")

    c.setFont(_FONT_BOLD, 9.5)
    c.drawCentredString((x_author + x_code) / 2, bottom + 5.5 * mm, (stamp.title or "Инженерный расчет")[:42])
    c.setFont(_FONT_REGULAR, 8.5)
    c.drawCentredString((x_code + x_sheet) / 2, bottom + 5.5 * mm, stamp.document_code or "ОМ-001")

    c.setFont(_FONT_REGULAR, 7.5)
    c.drawCentredString(x_sheet + 7.5 * mm, bottom + tb_h - 5.0 * mm, "Лист")
    c.setFont(_FONT_BOLD, 9)
    c.drawCentredString(x_sheet + 7.5 * mm, bottom + 2.2 * mm, f"{page_num}/{total_pages}")
    c.restoreState()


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
    """Draw a vector 2D, Contour, or 3D Surface chart directly onto the ReportLab PDF canvas."""
    if region.result and region.result.plot_grid:
        g = region.result.plot_grid
        xs = g.get("x") or []
        ys = g.get("y") or []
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

        if g.get("type") == "surface3d":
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
            c.drawCentredString(x + w / 2, y_top - 4.5 * mm, region.plot_title)
        c.restoreState()
        return

    series = region.result.plot_series if (region.result and region.result.plot_series) else []
    all_x = [v for s in series for v in s.get("x", []) if math.isfinite(v)]
    all_y = [v for s in series for v in s.get("y", []) if math.isfinite(v)]
    if not all_x or not all_y:
        return

    c.saveState()
    y_bot = y_top - h
    pad_l, pad_r, pad_t, pad_b = 14 * mm, 5 * mm, 8 * mm, 11 * mm
    px0, py0 = x + pad_l, y_bot + pad_b
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b

    xmin, xmax = min(all_x), max(all_x)
    ymin, ymax = min(all_y), max(all_y)
    if abs(xmax - xmin) < 1e-12:
        xmin -= 1
        xmax += 1
    if abs(ymax - ymin) < 1e-12:
        ymin -= 1
        ymax += 1
    else:
        yp = (ymax - ymin) * 0.06
        ymin = max(0.0, ymin - yp) if ymin >= 0 else (ymin - yp)
        ymax += yp

    def sx(xv: float) -> float:
        return px0 + (xv - xmin) / (xmax - xmin) * pw

    def sy(yv: float) -> float:
        return py0 + (yv - ymin) / (ymax - ymin) * ph

    # Grid & ticks
    c.setFont(_FONT_REGULAR, 7.5)
    for i in range(6):
        fx = xmin + (xmax - xmin) * i / 5
        xp = sx(fx)
        c.setStrokeColor(colors.HexColor("#DCDCDC"))
        c.setLineWidth(0.4)
        c.line(xp, py0, xp, py0 + ph)
        c.setFillColor(colors.black)
        c.drawCentredString(xp, py0 - 3.8 * mm, f"{fx:.3g}")
    for i in range(5):
        fy = ymin + (ymax - ymin) * i / 4
        yp = sy(fy)
        c.setStrokeColor(colors.HexColor("#DCDCDC"))
        c.setLineWidth(0.4)
        c.line(px0, yp, px0 + pw, yp)
        c.setFillColor(colors.black)
        c.drawRightString(px0 - 2 * mm, yp - 1 * mm, f"{fy:.3g}")

    # Plot frame
    c.setStrokeColor(colors.black)
    c.setLineWidth(0.8)
    c.rect(px0, py0, pw, ph)

    # Vector curves
    palette = [colors.black, colors.HexColor("#1B4F72"), colors.HexColor("#8E1B1B"), colors.HexColor("#1E6B3A")]
    for idx, s in enumerate(series):
        pts = [(sx(xv), sy(yv)) for xv, yv in zip(s.get("x", []), s.get("y", [])) if math.isfinite(xv) and math.isfinite(yv)]
        if len(pts) >= 2:
            c.setStrokeColor(palette[idx % len(palette)])
            c.setLineWidth(1.3)
            path = c.beginPath()
            path.moveTo(pts[0][0], pts[0][1])
            for pt in pts[1:]:
                path.lineTo(pt[0], pt[1])
            c.drawPath(path, stroke=1, fill=0)

    c.setFillColor(colors.black)
    if region.plot_title:
        c.setFont(_FONT_BOLD, 9)
        c.drawCentredString(px0 + pw / 2, y_top - 4.5 * mm, region.plot_title)
    c.setFont(_FONT_REGULAR, 8)
    c.drawCentredString(px0 + pw / 2, y_bot + 1.5 * mm, region.x_label or "x")
    c.restoreState()


def _wrap_text(c: canvas.Canvas, text: str, font_name: str, font_size: float, max_w: float) -> list[str]:
    lines: list[str] = []
    for para in text.splitlines() or [""]:
        words = para.split(" ")
        cur = ""
        for word in words:
            trial = f"{cur} {word}".strip()
            if c.stringWidth(trial, font_name, font_size) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines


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


def _render_pdf_pass(worksheet: Worksheet, dst: pathlib.Path, total_pages_hint: int) -> int:
    ps: PageSettings = worksheet.page_settings
    base_size = LETTER if ps.paper_size == "Letter" else A4
    page_w, page_h = landscape(base_size) if ps.orientation == "landscape" else base_size

    c = canvas.Canvas(str(dst), pagesize=(page_w, page_h))
    c.setTitle(worksheet.title or "OpenMath Calculation")
    c.setAuthor(worksheet.author or "")

    math_renderer = PdfMathRenderer(_FONT_REGULAR, _FONT_ITALIC, _FONT_BOLD, base_size=10.5)

    left_margin = (25 if ps.gost_frame else ps.margin_left_mm) * mm
    right_margin = (10 if ps.gost_frame else ps.margin_right_mm) * mm
    top_margin = (12 if ps.gost_frame else ps.margin_top_mm) * mm
    bottom_limit = (25 if ps.gost_frame else ps.margin_bottom_mm) * mm
    usable_w = page_w - left_margin - right_margin

    pages_drawn = 1
    y = page_h - top_margin

    def _start_page(page_no: int) -> float:
        if ps.gost_frame:
            stamp = ps.gost_stamp.model_copy()
            if not stamp.title:
                stamp.title = worksheet.title
            if not stamp.author:
                stamp.author = worksheet.author
            _draw_gost_frame(c, page_w, page_h, stamp, page_no, max(total_pages_hint, page_no))
        return page_h - top_margin

    def _ensure_space(needed: float) -> None:
        nonlocal y, pages_drawn
        if y - needed < bottom_limit:
            c.showPage()
            pages_drawn += 1
            y = _start_page(pages_drawn)

    y = _start_page(1)

    # Document header
    if worksheet.title:
        c.setFont(_FONT_BOLD, 14)
        c.setFillColor(colors.black)
        c.drawCentredString(left_margin + usable_w / 2, y - 5 * mm, worksheet.title)
        y -= 11 * mm
    if worksheet.description:
        c.setFont(_FONT_REGULAR, 9.5)
        for line in _wrap_text(c, worksheet.description, _FONT_REGULAR, 9.5, usable_w):
            _ensure_space(5 * mm)
            c.drawString(left_margin, y, line)
            y -= 4.6 * mm
        y -= 3 * mm

    ordered_regions = worksheet.sorted_regions()
    collapsed_areas = [r for r in ordered_regions if r.kind == "area" and r.area_collapsed]

    def _hidden_in_area(r: Region) -> bool:
        if r.kind == "area":
            return False
        for a in collapsed_areas:
            if a.page == r.page and a.y < r.y < a.y + (a.area_height_mm or 70.0):
                return True
        return False

    for region in ordered_regions:
        if _hidden_in_area(region):
            continue
        if region.kind == "area":
            _ensure_space(10 * mm)
            c.setFont(_FONT_BOLD, 10.5)
            c.setFillColor(colors.black)
            suffix = " [свёрнуто]" if region.area_collapsed else ""
            c.drawString(left_margin, y, f"{region.area_title or 'Область расчёта'}{suffix}")
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.6)
            c.line(left_margin, y - 1.8 * mm, left_margin + usable_w, y - 1.8 * mm)
            y -= 7 * mm
            continue
        if region.kind == "text":
            is_hdr = region.text_style in ("title", "heading")
            if is_hdr and y < page_h - top_margin - 10 * mm:
                y -= 4.5 * mm
            fname = _FONT_BOLD if is_hdr else _FONT_REGULAR
            fsize = 12 if region.text_style == "title" else (11 if region.text_style == "heading" else 10)
            lines = _wrap_text(c, region.text or "", fname, fsize, usable_w)
            _ensure_space(len(lines) * 5.2 * mm + 5 * mm)
            c.setFont(fname, fsize)
            c.setFillColor(colors.black)
            for line in lines:
                c.drawString(left_margin, y, line)
                y -= 5.0 * mm
            y -= 3.0 * mm

        elif region.kind == "math":
            tex = _build_math_latex(region)
            box, scale = math_renderer.measure_latex(c, tex, max_width=usable_w - 6 * mm)
            needed = max(9 * mm, box.height * scale + 5.0)
            _ensure_space(needed + (5 * mm if region.result and not region.result.ok else 0))
            used = math_renderer.draw_latex(c, tex, left_margin + 3 * mm, y, max_width=usable_w - 6 * mm)
            y -= used + 2.5
            if region.result and not region.result.ok and region.result.error:
                c.setFont(_FONT_ITALIC, 8.5)
                c.setFillColor(colors.HexColor("#8B0000"))
                c.drawString(left_margin + 4 * mm, y, f"Error: {region.result.error}")
                c.setFillColor(colors.black)
                y -= 4.5 * mm

        elif region.kind == "table":
            ncols = max(len(region.headers), max((len(r) for r in region.rows), default=1))
            row_h = 6.5 * mm
            col_w = usable_w / max(ncols, 1)
            hdr_cells: list[str] | None = None
            if region.headers:
                hdr_cells = [
                    f"{h}, {region.column_units[i]}" if (i < len(region.column_units) and region.column_units[i]) else h
                    for i, h in enumerate(region.headers)
                ]

            def _draw_tbl_row(cells: list[Any], is_hdr: bool) -> None:
                nonlocal y
                c.setStrokeColor(colors.black)
                c.setLineWidth(0.5)
                c.setFillColor(colors.black)
                c.setFont(_FONT_BOLD if is_hdr else _FONT_REGULAR, 9)
                for ci in range(ncols):
                    cx = left_margin + ci * col_w
                    c.rect(cx, y - row_h, col_w, row_h, stroke=1, fill=0)
                    txt = str(cells[ci]) if ci < len(cells) else ""
                    c.drawString(cx + 1.8 * mm, y - row_h + 2.0 * mm, txt[:32])
                y -= row_h

            # Keep title + header + at least 2 body rows together on start page
            min_start_h = (5 * mm if region.table_name else 0) + (row_h if hdr_cells else 0) + min(2, len(region.rows)) * row_h + 4 * mm
            _ensure_space(min_start_h)
            if region.table_name:
                c.setFont(_FONT_BOLD, 10)
                c.setFillColor(colors.black)
                c.drawString(left_margin, y, region.table_name)
                y -= 5 * mm
            if hdr_cells is not None:
                _draw_tbl_row(hdr_cells, is_hdr=True)
            for r in region.rows:
                if y - row_h < bottom_limit:
                    c.showPage()
                    pages_drawn += 1
                    y = _start_page(pages_drawn)
                    if hdr_cells is not None:
                        _draw_tbl_row(hdr_cells, is_hdr=True)
                _draw_tbl_row(r, is_hdr=False)
            y -= 5 * mm

        elif region.kind == "solve":
            # Render Solve Block with crisp 2D equations inside a bordered engineering box
            eq_texes = [expr_to_latex(f"{k} := {v}") for k, v in region.guesses.items()]
            eq_texes.extend(expr_to_latex(constr) for constr in region.constraints)
            if region.result and region.result.ok and region.result.latex:
                eq_texes.append(region.result.latex)
            est_h = 10 * mm + sum(
                max(8 * mm, math_renderer.measure_latex(c, t, usable_w - 12 * mm)[0].height + 4)
                for t in eq_texes
            )
            _ensure_space(est_h + 6 * mm)
            box_top = y + 3 * mm
            c.setFont(_FONT_BOLD, 9.5)
            c.setFillColor(colors.black)
            c.drawString(left_margin + 3 * mm, y - 1 * mm, f"Блок решения (Solve Block — {region.solve_mode.upper()})")
            y -= 6.5 * mm
            for t in eq_texes:
                used = math_renderer.draw_latex(c, t, left_margin + 6 * mm, y, max_width=usable_w - 12 * mm)
                y -= used + 2.0
            c.setStrokeColor(colors.black)
            c.setLineWidth(0.6)
            c.rect(left_margin, y - 1 * mm, usable_w, box_top - (y - 1 * mm), stroke=1, fill=0)
            y -= 6 * mm

        elif region.kind == "program":
            if y < page_h - top_margin - 10 * mm:
                y -= 4.5 * mm
            code_lines = (region.program_code or "").splitlines()
            hdr = f"Программный блок ({region.program_lang}): {region.program_target}" if region.program_target else f"Программный блок ({region.program_lang})"
            total_h = (len(code_lines) + 2) * 4.5 * mm + 8 * mm
            _ensure_space(total_h)
            c.setFont(_FONT_BOLD, 9.5)
            c.setFillColor(colors.black)
            c.drawString(left_margin, y, hdr)
            y -= 4.8 * mm
            bar_top = y + 2 * mm
            c.setFont(_FONT_MONO, 8.5)
            for cl in code_lines:
                c.drawString(left_margin + 5 * mm, y, cl[:95])
                y -= 4.2 * mm
            c.setStrokeColor(colors.black)
            c.setLineWidth(1.2)
            c.line(left_margin + 2.5 * mm, bar_top, left_margin + 2.5 * mm, y + 2 * mm)
            if region.result and region.result.ok and region.result.latex:
                tgt = f"{expr_to_latex(region.program_target)} = " if region.program_target else ""
                used = math_renderer.draw_latex(c, f"{tgt}{region.result.latex}", left_margin + 5 * mm, y, max_width=usable_w - 10 * mm)
                y -= used + 2.0
            y -= 4 * mm

        elif region.kind == "plot":
            plot_h = 68 * mm
            _ensure_space(plot_h + 6 * mm)
            _draw_vector_plot(c, region, left_margin, y, usable_w, plot_h)
            y -= plot_h + 6 * mm

    c.save()
    return pages_drawn


def export_pdf(worksheet: Worksheet, out_path: str | pathlib.Path) -> pathlib.Path:
    """Export an evaluated OpenMath `Worksheet` into a vector 2D-math PDF (A4/Letter, optional GOST frame)."""
    _register_unicode_fonts()
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    # Two-pass render when GOST frame is enabled so page counter shows exact `Лист N / Total`
    pages = _render_pdf_pass(worksheet, dst, total_pages_hint=1)
    if worksheet.page_settings.gost_frame and pages > 1:
        _render_pdf_pass(worksheet, dst, total_pages_hint=pages)
    return dst

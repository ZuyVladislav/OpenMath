"""Clean standalone OOXML (.docx) exporter with native Word OMML (<m:oMath>) equations.

Design standards:
- Built strictly with `lxml.etree` (full ECMA-376 namespaces and CT_PPr/CT_RPr XSD child order).
- Classic engineering styling: white background, black Times New Roman text, Cambria Math native
  OMML equations, crisp thin black table borders (no gray/colored shading fills).
- Blank separator paragraph after every table and figure/plot.
- Word 365 / Word 2024 full compatibility (complete styles, settings, fontTable, theme, core/app).
"""

from __future__ import annotations

import datetime
import io
import math
import pathlib
import re
import zipfile
from typing import Any

from lxml import etree
from PIL import Image, ImageDraw, ImageFont

from openmath.engine.latex_parser import expr_to_latex
from openmath.engine.plotting import _fmt_decade_unicode, _fmt_tick, _log_ticks, _nice_ticks
from openmath.exporters.omml import M_NS, W_NS, latex_to_omml_para
from openmath.models import Region, Worksheet

R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DC_NS = "http://purl.org/dc/elements/1.1/"
DCTERMS_NS = "http://purl.org/dc/terms/"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
EP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
XML_NS = "http://www.w3.org/XML/1998/namespace"

_W = f"{{{W_NS}}}"
_R = f"{{{R_NS}}}"
_WP = f"{{{WP_NS}}}"
_A = f"{{{A_NS}}}"
_PIC = f"{{{PIC_NS}}}"

DOC_NSMAP = {
    "w": W_NS,
    "r": R_NS,
    "m": M_NS,
    "wp": WP_NS,
    "a": A_NS,
    "pic": PIC_NS,
    "mc": MC_NS,
    "w14": W14_NS,
}


def _xml_standalone(root: etree._Element) -> bytes:
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def _add_run(
    p: etree._Element,
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    size_pt: float = 12.0,
    font: str = "Times New Roman",
    color: str = "000000",
) -> etree._Element:
    """Append a <w:r> with strict ECMA-376 CT_RPr child order: rFonts -> b -> i -> color -> sz -> szCs -> lang."""
    r = etree.SubElement(p, f"{_W}r")
    rpr = etree.SubElement(r, f"{_W}rPr")
    rf = etree.SubElement(rpr, f"{_W}rFonts")
    rf.set(f"{_W}ascii", font)
    rf.set(f"{_W}hAnsi", font)
    rf.set(f"{_W}cs", font)
    if bold:
        etree.SubElement(rpr, f"{_W}b")
    if italic:
        etree.SubElement(rpr, f"{_W}i")
    col = etree.SubElement(rpr, f"{_W}color")
    col.set(f"{_W}val", color)
    hp = str(int(round(size_pt * 2)))
    sz = etree.SubElement(rpr, f"{_W}sz")
    sz.set(f"{_W}val", hp)
    szcs = etree.SubElement(rpr, f"{_W}szCs")
    szcs.set(f"{_W}val", hp)
    lang = etree.SubElement(rpr, f"{_W}lang")
    lang.set(f"{_W}val", "ru-RU")
    lang.set(f"{_W}eastAsia", "en-US")

    t = etree.SubElement(r, f"{_W}t")
    t.set(f"{{{XML_NS}}}space", "preserve")
    t.text = text
    return r


def _make_p(
    body: etree._Element,
    *,
    jc: str = "left",
    space_before: int = 0,
    space_after: int = 120,
    line: int = 276,
    keep_next: bool = False,
    page_break_before: bool = False,
    first_line: int = 0,
) -> etree._Element:
    """Create <w:p> with strict ECMA-376 CT_PPr order: keepNext -> pageBreakBefore -> spacing -> ind -> jc."""
    p = etree.SubElement(body, f"{_W}p")
    ppr = etree.SubElement(p, f"{_W}pPr")
    if keep_next:
        etree.SubElement(ppr, f"{_W}keepNext")
    if page_break_before:
        etree.SubElement(ppr, f"{_W}pageBreakBefore")
    sp = etree.SubElement(ppr, f"{_W}spacing")
    sp.set(f"{_W}before", str(space_before))
    sp.set(f"{_W}after", str(space_after))
    sp.set(f"{_W}line", str(line))
    sp.set(f"{_W}lineRule", "auto")
    if first_line:
        ind = etree.SubElement(ppr, f"{_W}ind")
        ind.set(f"{_W}firstLine", str(first_line))
    jc_el = etree.SubElement(ppr, f"{_W}jc")
    jc_el.set(f"{_W}val", jc)
    return p


def _add_blank_line(body: etree._Element) -> None:
    p = _make_p(body, jc="left", space_before=0, space_after=0, line=240)
    _add_run(p, "")


def _compute_docx_col_widths_dxa(
    headers: list[str],
    rows: list[list[Any]],
    ncols: int,
    total_dxa: int = 9350,
) -> list[int]:
    """Auto-fit DOCX column widths in twips (dxa) based on header & content lengths."""
    if ncols <= 1:
        return [total_dxa]
    weights: list[float] = []
    for ci in range(ncols):
        max_len = 5.0
        if ci < len(headers):
            max_len = max(max_len, len(str(headers[ci])) * 1.15)
        for row in rows[:200]:
            if ci < len(row):
                txt = str(row[ci])
                longest_line = max((len(ln) for ln in txt.splitlines()), default=0)
                max_len = max(max_len, float(longest_line))
        weights.append(min(max_len, 42.0))

    min_dxa = min(900, int(total_dxa / (ncols * 1.7)))
    w_sum = sum(weights) or float(ncols)
    widths = [max(min_dxa, int(round(total_dxa * (w / w_sum)))) for w in weights]
    cur_sum = sum(widths)
    if cur_sum != total_dxa:
        scale = total_dxa / max(cur_sum, 1)
        widths = [max(450, int(round(w * scale))) for w in widths]
        diff = total_dxa - sum(widths)
        widest_idx = max(range(ncols), key=lambda idx: widths[idx])
        widths[widest_idx] += diff
    return widths


def _add_table(body: etree._Element, headers: list[str], rows: list[list[Any]]) -> None:
    """Add a classic white-background table with thin black borders, auto-fitted columns, and repeating GOST header."""
    ncols = max(len(headers), max((len(r) for r in rows), default=1))
    col_widths = _compute_docx_col_widths_dxa(headers, rows, ncols, total_dxa=9350)
    total_w = sum(col_widths)

    tbl = etree.SubElement(body, f"{_W}tbl")
    tblpr = etree.SubElement(tbl, f"{_W}tblPr")
    tblw = etree.SubElement(tblpr, f"{_W}tblW")
    tblw.set(f"{_W}w", str(total_w))
    tblw.set(f"{_W}type", "dxa")
    jc = etree.SubElement(tblpr, f"{_W}jc")
    jc.set(f"{_W}val", "center")

    borders = etree.SubElement(tblpr, f"{_W}tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = etree.SubElement(borders, f"{_W}{side}")
        b.set(f"{_W}val", "single")
        b.set(f"{_W}sz", "4")
        b.set(f"{_W}space", "0")
        b.set(f"{_W}color", "000000")

    # Strict ECMA-376 CT_TblPr order: tblBorders -> tblLayout -> tblCellMar
    layout = etree.SubElement(tblpr, f"{_W}tblLayout")
    layout.set(f"{_W}type", "fixed")

    cell_mar = etree.SubElement(tblpr, f"{_W}tblCellMar")
    for side, val in (("top", "60"), ("left", "100"), ("bottom", "60"), ("right", "100")):
        m = etree.SubElement(cell_mar, f"{_W}{side}")
        m.set(f"{_W}w", val)
        m.set(f"{_W}type", "dxa")

    grid = etree.SubElement(tbl, f"{_W}tblGrid")
    for cw in col_widths:
        gc = etree.SubElement(grid, f"{_W}gridCol")
        gc.set(f"{_W}w", str(cw))

    def _emit_row(cells: list[Any], is_header: bool) -> None:
        tr = etree.SubElement(tbl, f"{_W}tr")
        trpr = etree.SubElement(tr, f"{_W}trPr")
        etree.SubElement(trpr, f"{_W}cantSplit")
        if is_header:
            etree.SubElement(trpr, f"{_W}tblHeader")
        for c_idx in range(ncols):
            tc = etree.SubElement(tr, f"{_W}tc")
            tcpr = etree.SubElement(tc, f"{_W}tcPr")
            tcw = etree.SubElement(tcpr, f"{_W}tcW")
            tcw.set(f"{_W}w", str(col_widths[c_idx]))
            tcw.set(f"{_W}type", "dxa")
            txt = str(cells[c_idx]) if c_idx < len(cells) else ""
            p = _make_p(tc, jc="center" if is_header else "left", space_before=0, space_after=0, line=240)
            _add_run(p, txt, bold=is_header, size_pt=11.0)

    if headers:
        _emit_row(headers, is_header=True)
    for row in rows:
        _emit_row(row, is_header=False)


def _colormap_rgb(t: float) -> tuple[int, int, int]:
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
            return (
                int(round(c0[0] + f * (c1[0] - c0[0]))),
                int(round(c0[1] + f * (c1[1] - c0[1]))),
                int(round(c0[2] + f * (c1[2] - c0[2]))),
            )
    return stops[-1][1]


def _parse_svg_color(raw: str | None) -> tuple[int, int, int] | None:
    if not raw:
        return None
    s = raw.strip().lower()
    if s in ("none", "transparent", ""):
        return None
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) == 6:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            except ValueError:
                return None
    m = re.match(r"rgb\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", s)
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    named = {"white": (255, 255, 255), "black": (0, 0, 0), "gray": (128, 128, 128), "grey": (128, 128, 128)}
    return named.get(s)


_SAFE_DOCX_XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)
_MAX_RASTER_DIM_PX = 4096


def _rasterize_plot_svg_png(svg_text: str, scale: float = 2.0) -> bytes | None:
    """Zero-GPL Pillow rasterizer for OpenMath SVG plots (mesh2d, truss3d, etc.) into crisp PNG bytes."""
    if not svg_text or "<svg" not in svg_text:
        return None
    try:
        root = etree.fromstring(svg_text.encode("utf-8"), parser=_SAFE_DOCX_XML_PARSER)
    except Exception:
        return None

    vb = (root.get("viewBox") or "").replace(",", " ").split()
    if len(vb) == 4:
        vx, vy, vw, vh = (float(x) for x in vb)
    else:
        vx, vy = 0.0, 0.0
        vw = float(re.sub(r"[^0-9.]", "", root.get("width") or "560") or 560)
        vh = float(re.sub(r"[^0-9.]", "", root.get("height") or "340") or 340)
    if vw <= 0 or vh <= 0 or not math.isfinite(vw) or not math.isfinite(vh):
        return None

    w = min(_MAX_RASTER_DIM_PX, max(160, int(round(vw * scale))))
    h = min(_MAX_RASTER_DIM_PX, max(120, int(round(vh * scale))))
    sx = w / vw
    sy = h / vh
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)

    font_cache: dict[int, Any] = {}

    def _get_font(px: int) -> Any:
        key = max(9, min(48, px))
        if key not in font_cache:
            try:
                font_cache[key] = ImageFont.truetype("arial.ttf", key)
            except Exception:
                font_cache[key] = ImageFont.load_default()
        return font_cache[key]

    def _pt(x_v: float, y_v: float) -> tuple[float, float]:
        return ((x_v - vx) * sx, (y_v - vy) * sy)

    def _parse_pts(raw_pts: str) -> list[tuple[float, float]]:
        nums = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", raw_pts or "")
        out: list[tuple[float, float]] = []
        for i in range(0, len(nums) - 1, 2):
            out.append(_pt(float(nums[i]), float(nums[i + 1])))
        return out

    def _num(el: etree._Element, attr: str, default: float = 0.0) -> float:
        raw = el.get(attr)
        if raw is None:
            return default
        m = re.search(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", raw)
        return float(m.group(0)) if m else default

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.rsplit("}", 1)[-1]
        fill = _parse_svg_color(el.get("fill"))
        stroke = _parse_svg_color(el.get("stroke"))
        sw = max(1, int(round(_num(el, "stroke-width", 1.0) * sx))) if stroke else 0

        if tag == "rect":
            x0, y0 = _pt(_num(el, "x"), _num(el, "y"))
            rw, rh = _num(el, "width") * sx, _num(el, "height") * sy
            if rw > 0 and rh > 0:
                draw.rectangle([x0, y0, x0 + rw, y0 + rh], fill=fill, outline=stroke, width=sw)
        elif tag == "polygon":
            pts = _parse_pts(el.get("points") or "")
            if len(pts) >= 3:
                draw.polygon(pts, fill=fill, outline=stroke)
                if stroke and sw > 1:
                    draw.line(pts + [pts[0]], fill=stroke, width=sw)
        elif tag == "polyline":
            pts = _parse_pts(el.get("points") or "")
            if len(pts) >= 2 and stroke:
                draw.line(pts, fill=stroke, width=sw)
        elif tag == "line" and stroke:
            p1 = _pt(_num(el, "x1"), _num(el, "y1"))
            p2 = _pt(_num(el, "x2"), _num(el, "y2"))
            draw.line([p1, p2], fill=stroke, width=sw)
        elif tag == "circle":
            cx, cy = _pt(_num(el, "cx"), _num(el, "cy"))
            r = _num(el, "r") * min(sx, sy)
            if r > 0:
                draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=stroke, width=sw)
        elif tag == "text":
            txt = ("".join(el.itertext()) or "").strip()
            if not txt:
                continue
            tx, ty = _pt(_num(el, "x"), _num(el, "y"))
            fs = _get_font(int(round(_num(el, "font-size", 10.0) * sy)))
            anchor = (el.get("text-anchor") or "start").strip()
            pil_anchor = "ms" if anchor == "middle" else ("rs" if anchor == "end" else "ls")
            txt_fill = fill or (17, 24, 39)
            try:
                draw.text((tx, ty), txt, fill=txt_fill, font=fs, anchor=pil_anchor)
            except Exception:
                draw.text((tx, ty - 8), txt, fill=txt_fill, font=fs)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _render_plot_png(region: Region) -> bytes | None:
    """Render a high-resolution crisp PNG chart (2D XY linear/log10/dual-Y/markers, Quiver, Contour, 3D Surface) via Pillow."""
    if not region.result:
        return None

    try:
        font = ImageFont.truetype("arial.ttf", 21)
        font_sm = ImageFont.truetype("arial.ttf", 16)
        font_xs = ImageFont.truetype("arial.ttf", 13)
    except Exception:
        font = ImageFont.load_default()
        font_sm = font
        font_xs = font

    # Polar / Histogram / Quiver / Contour / 3D Surface / FEM mesh2d / truss3d rendering from plot_grid
    if region.result.plot_grid:
        g = region.result.plot_grid
        gtype = g.get("type")

        if gtype in ("mesh2d", "truss3d", "boxplot") and region.result.plot_svg:
            return _rasterize_plot_svg_png(region.result.plot_svg)

        if gtype == "truss2d":
            nodes_m = g.get("nodes") or []
            elems = g.get("elements") or []
            disp_m = g.get("disp") or []
            forces_kn = g.get("forces_kn") or []
            scale = float(g.get("scale") or 1.0)
            if len(nodes_m) < 2 or not elems:
                return None
            w, h = 1120, 680
            img = Image.new("RGB", (w, h), "white")
            draw = ImageDraw.Draw(img)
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
            ppm = min((w - 140) / max((xmax - xmin) * 1.16, 1e-6), (h - 170) / max((ymax - ymin) * 1.24, 1e-6))
            cx_m, cy_m = 0.5 * (xmin + xmax), 0.5 * (ymin + ymax)
            cx_p, cy_p = w / 2.0, h / 2.0 + 10

            def tsx(xm: float) -> float:
                return cx_p + (xm - cx_m) * ppm

            def tsy(ym: float) -> float:
                return cy_p - (ym - cy_m) * ppm

            max_f = max((abs(float(f)) for f in forces_kn), default=1.0) or 1.0
            for ni, nj in elems:
                if 0 <= ni < len(nodes_m) and 0 <= nj < len(nodes_m):
                    draw.line([(tsx(nodes_m[ni][0]), tsy(nodes_m[ni][1])), (tsx(nodes_m[nj][0]), tsy(nodes_m[nj][1]))], fill=(160, 160, 160), width=2)
            for idx, (ni, nj) in enumerate(elems):
                if 0 <= ni < len(def_n) and 0 <= nj < len(def_n):
                    fk = float(forces_kn[idx]) if idx < len(forces_kn) else 0.0
                    col = (107, 114, 128) if abs(fk) < 0.01 * max_f else ((176, 42, 55) if fk > 0 else (27, 79, 114))
                    draw.line([(tsx(def_n[ni][0]), tsy(def_n[ni][1])), (tsx(def_n[nj][0]), tsy(def_n[nj][1]))], fill=col, width=4)
            for xn, yn in def_n:
                px, py = tsx(xn), tsy(yn)
                draw.ellipse([(px - 5, py - 5), (px + 5, py + 5)], fill=(255, 255, 255), outline=(0, 0, 0), width=2)
            if region.plot_title:
                draw.text((w // 2 - len(region.plot_title) * 5, 16), region.plot_title, fill=(0, 0, 0), font=font)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()

        if gtype == "tornado":
            items = g.get("items") or []
            if not items:
                return None
            base_v = float(g.get("base") or 0.0)
            w, h = 1120, 640
            img = Image.new("RGB", (w, h), "white")
            draw = ImageDraw.Draw(img)
            pad_l, pad_r, pad_t, pad_b = 260, 120, 68, 72
            pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
            all_v = [base_v] + [float(it["low"]) for it in items] + [float(it["high"]) for it in items]
            vmin, vmax = min(all_v), max(all_v)
            vspan = max(vmax - vmin, abs(base_v) * 0.1, 1e-6)
            xmin_d, xmax_d = vmin - 0.1 * vspan, vmax + 0.1 * vspan

            def sx_t(v: float) -> float:
                return pad_l + (v - xmin_d) / max(xmax_d - xmin_d, 1e-12) * pw

            base_x = sx_t(base_v)
            step_y = ph / max(len(items), 1)
            bh = min(44, int(step_y * 0.62))
            for idx, it in enumerate(items):
                cy = pad_t + (idx + 0.5) * step_y
                y0, y1 = cy - bh / 2, cy + bh / 2
                x_lo, x_hi = sx_t(float(it["low"])), sx_t(float(it["high"]))
                draw.rectangle([(min(x_lo, base_x), y0), (max(x_lo, base_x), y1)], fill=(27, 79, 114), outline=(0, 0, 0), width=1)
                draw.rectangle([(min(x_hi, base_x), y0), (max(x_hi, base_x), y1)], fill=(176, 42, 55), outline=(0, 0, 0), width=1)
                draw.text((16, cy - 9), str(it["name"])[:24], fill=(0, 0, 0), font=font_sm)
                draw.text((pad_l + pw + 12, cy - 9), f"{float(it.get('impact_pct', 0.0)):.1f}%", fill=(0, 0, 0), font=font_sm)
            draw.line([(base_x, pad_t), (base_x, pad_t + ph)], fill=(0, 0, 0), width=2)
            draw.rectangle([(pad_l, pad_t), (pad_l + pw, pad_t + ph)], outline=(0, 0, 0), width=2)
            if region.plot_title:
                draw.text((w // 2 - len(region.plot_title) * 5, 16), region.plot_title, fill=(0, 0, 0), font=font)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()

        if gtype == "polar":
            curves = [cv for cv in (g.get("curves") or []) if cv.get("theta_rad") and cv.get("r")]
            all_r = [abs(float(rv)) for cv in curves for rv in cv.get("r", []) if isinstance(rv, (int, float)) and math.isfinite(rv)]
            if not curves or not all_r:
                return None
            w, h = 1120, 720
            img = Image.new("RGB", (w, h), "white")
            draw = ImageDraw.Draw(img)
            r_max_raw = max(all_r) or 1.0
            ring_ticks = [t for t in _nice_ticks(0.0, r_max_raw, 5) if t > 0]
            if not ring_ticks:
                ring_ticks = [r_max_raw * 0.25, r_max_raw * 0.5, r_max_raw * 0.75, r_max_raw]
            r_max = max(r_max_raw, ring_ticks[-1])
            cx, cy = w // 2, h // 2 + 16
            radius = min(w - 220, h - 150) // 2

            for idx, rt in enumerate(ring_ticks):
                rr = int(round((rt / r_max) * radius))
                col = (0, 0, 0) if idx == len(ring_ticks) - 1 else (208, 208, 208)
                draw.ellipse([(cx - rr, cy - rr), (cx + rr, cy + rr)], outline=col, width=2 if idx == len(ring_ticks) - 1 else 1)
                ang_l = math.radians(15.0)
                draw.text((cx + rr * math.cos(ang_l) + 5, cy - rr * math.sin(ang_l) - 12), _fmt_tick(rt), fill=(68, 68, 68), font=font_xs)

            for deg in range(0, 360, 30):
                ang = math.radians(deg)
                x2 = cx + radius * math.cos(ang)
                y2 = cy - radius * math.sin(ang)
                draw.line([(cx, cy), (x2, y2)], fill=(150, 150, 150) if deg % 90 == 0 else (220, 220, 220), width=1)
                lx = cx + (radius + 26) * math.cos(ang) - 14
                ly = cy - (radius + 26) * math.sin(ang) - 8
                draw.text((lx, ly), f"{deg}°", fill=(0, 0, 0), font=font_sm)

            palette = [(17, 17, 17), (27, 79, 114), (30, 107, 58), (176, 42, 55), (108, 52, 131)]
            for idx, cv in enumerate(curves):
                pts = [
                    (cx + (rv / r_max) * radius * math.cos(th), cy - (rv / r_max) * radius * math.sin(th))
                    for th, rv in zip(cv.get("theta_rad") or [], cv.get("r") or [])
                    if isinstance(th, (int, float)) and isinstance(rv, (int, float)) and math.isfinite(th) and math.isfinite(rv)
                ]
                if len(pts) >= 2:
                    draw.line(pts, fill=palette[idx % len(palette)], width=3)

            if region.plot_title:
                draw.text((w // 2 - len(region.plot_title) * 5, 16), region.plot_title, fill=(0, 0, 0), font=font)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()

        if gtype == "histogram":
            edges = g.get("edges") or []
            counts = g.get("counts") or []
            if len(edges) < 2 or not counts:
                return None
            mean_val = float(g.get("mean") or 0.0)
            std_val = float(g.get("std") or 0.0)
            n_tot = int(g.get("n") or sum(counts))
            w, h = 1120, 660
            img = Image.new("RGB", (w, h), "white")
            draw = ImageDraw.Draw(img)
            pad_l, pad_r, pad_t, pad_b = 110, 48, 62, 82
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
                return pad_l + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * pw

            def hsy(yv: float) -> float:
                return pad_t + ph - (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * ph

            for yt in yticks:
                yp = hsy(yt)
                draw.line([(pad_l, yp), (pad_l + pw, yp)], fill=(230, 230, 230), width=1)
                draw.text((20, yp - 9), _fmt_tick(yt), fill=(0, 0, 0), font=font_sm)
            for xt in xticks:
                xp = hsx(xt)
                draw.line([(xp, pad_t), (xp, pad_t + ph)], fill=(238, 238, 238), width=1)
                draw.text((xp - 16, pad_t + ph + 10), _fmt_tick(xt), fill=(0, 0, 0), font=font_sm)

            base_y = hsy(0.0)
            for idx, cnt in enumerate(counts):
                bx0 = hsx(float(edges[idx])) + 1
                bx1 = hsx(float(edges[idx + 1])) - 1
                by = hsy(float(cnt))
                draw.rectangle([(bx0, by), (max(bx0 + 2, bx1), base_y)], fill=(27, 79, 114), outline=(0, 0, 0), width=1)

            if math.isfinite(mean_val) and xmin_d <= mean_val <= xmax_d:
                mx = hsx(mean_val)
                draw.line([(mx, pad_t), (mx, pad_t + ph)], fill=(198, 40, 40), width=2)

            draw.rectangle([(pad_l, pad_t), (pad_l + pw, pad_t + ph)], outline=(0, 0, 0), width=2)
            box_x, box_y = pad_l + pw - 210, pad_t + 12
            draw.rectangle([(box_x, box_y), (box_x + 196, box_y + 78)], fill=(255, 255, 255), outline=(50, 50, 50), width=1)
            draw.text((box_x + 12, box_y + 8), f"N = {n_tot}", fill=(0, 0, 0), font=font_sm)
            draw.text((box_x + 12, box_y + 30), f"mean = {_fmt_tick(mean_val)}", fill=(0, 0, 0), font=font_sm)
            draw.text((box_x + 12, box_y + 52), f"std = {_fmt_tick(std_val)}", fill=(0, 0, 0), font=font_sm)
            if region.plot_title:
                draw.text((pad_l + pw // 2 - len(region.plot_title) * 5, 16), region.plot_title, fill=(0, 0, 0), font=font)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()

        xs = g.get("x") or []
        ys = g.get("y") or []

        if gtype == "quiver":
            u_mat = g.get("u") or []
            v_mat = g.get("v") or []
            mag_mat = g.get("mag") or []
            finite_m = [m for row in mag_mat for m in row if isinstance(m, (int, float)) and math.isfinite(m)]
            if not xs or not ys or not finite_m:
                return None
            w, h = 1120, 680
            img = Image.new("RGB", (w, h), "white")
            draw = ImageDraw.Draw(img)
            pad_l, pad_r, pad_t, pad_b = 115, 170, 62, 84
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
                return pad_l + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * pw

            def qsy(yv: float) -> float:
                return pad_t + ph - (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * ph

            for xt in _nice_ticks(xmin, xmax, 5):
                xp = qsx(xt)
                if pad_l <= xp <= pad_l + pw:
                    draw.line([(xp, pad_t), (xp, pad_t + ph)], fill=(230, 230, 230), width=1)
                    draw.text((xp - 16, pad_t + ph + 10), _fmt_tick(xt), fill=(0, 0, 0), font=font_sm)
            for yt in _nice_ticks(ymin, ymax, 5):
                yp = qsy(yt)
                if pad_t <= yp <= pad_t + ph:
                    draw.line([(pad_l, yp), (pad_l + pw, yp)], fill=(230, 230, 230), width=1)
                    draw.text((16, yp - 9), _fmt_tick(yt), fill=(0, 0, 0), font=font_sm)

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
                        draw.ellipse([px - 2, py - 2, px + 2, py + 2], fill=(100, 100, 100))
                        continue
                    dx_s = (uv / xspan) * pw
                    dy_s = -(vv / yspan) * ph
                    n_s = math.hypot(dx_s, dy_s)
                    if n_s <= 1e-15:
                        continue
                    ux, uy = dx_s / n_s, dy_s / n_s
                    alen = max(9.0, max_arrow * (0.28 + 0.72 * (mv / mag_max)))
                    col = _colormap_rgb((mv - mag_min) / mag_span if mag_max > mag_min else 0.5)
                    x1, y1 = px - 0.38 * alen * ux, py - 0.38 * alen * uy
                    tx, ty = px + 0.62 * alen * ux, py + 0.62 * alen * uy
                    hlen = max(7.0, min(15.0, alen * 0.34))
                    hw = hlen * 0.48
                    bx, by = tx - hlen * ux, ty - hlen * uy
                    perpx, perpy = -uy, ux
                    draw.line([(x1, y1), (bx, by)], fill=col, width=3)
                    draw.polygon(
                        [(tx, ty), (bx + hw * perpx, by + hw * perpy), (bx - hw * perpx, by - hw * perpy)],
                        fill=col,
                    )

            draw.rectangle([pad_l, pad_t, pad_l + pw, pad_t + ph], outline=(0, 0, 0), width=2)

            # Colorbar
            cb_x = pad_l + pw + 28
            cb_w = 24
            steps = 32
            for si in range(steps):
                t = si / (steps - 1)
                cy_top = pad_t + ph - (si + 1) * (ph / steps)
                cy_bot = pad_t + ph - si * (ph / steps)
                draw.rectangle([cb_x, cy_top, cb_x + cb_w, cy_bot], fill=_colormap_rgb(t))
            draw.rectangle([cb_x, pad_t, cb_x + cb_w, pad_t + ph], outline=(0, 0, 0), width=2)
            for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
                zv = mag_min + frac * (mag_max - mag_min)
                zy = pad_t + ph - frac * ph
                draw.text((cb_x + cb_w + 10, zy - 9), _fmt_tick(zv), fill=(0, 0, 0), font=font_sm)
            v_lbl = str(g.get("v_label") or region.z_label or "|V|")
            draw.text((cb_x - 4, pad_t - 26), v_lbl[:16], fill=(0, 0, 0), font=font_sm)

            if region.plot_title:
                draw.text((max(20, w // 2 - len(region.plot_title) * 5), 16), region.plot_title[:75], fill=(0, 0, 0), font=font)
            draw.text((pad_l + pw // 2 - 20, h - 38), region.x_label or "x", fill=(0, 0, 0), font=font_sm)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()

        z_mat = g.get("z") or []
        finite_z = [z for row in z_mat for z in row if isinstance(z, (int, float)) and math.isfinite(z)]
        if not xs or not ys or not finite_z:
            return None
        w, h = 1120, 640
        img = Image.new("RGB", (w, h), "white")
        draw = ImageDraw.Draw(img)

        zmin, zmax = min(finite_z), max(finite_z)
        zspan = max(zmax - zmin, 1e-12)
        if region.plot_title:
            draw.text((max(20, w // 2 - len(region.plot_title) * 5), 14), region.plot_title[:75], fill=(0, 0, 0), font=font)

        if gtype == "surface3d":
            xmin, xmax = min(xs), max(xs)
            ymin, ymax = min(ys), max(ys)
            xspan, yspan = max(xmax - xmin, 1e-12), max(ymax - ymin, 1e-12)
            az = math.radians(float(region.azimuth or 40.0))
            el = math.radians(float(region.elevation or 28.0))
            ca, sa, ce, se = math.cos(az), math.sin(az), math.cos(el), math.sin(el)
            cx, cy, sc = w * 0.48, h * 0.56, min(w, h) * 0.36

            def proj(xv: float, yv: float, zv: float) -> tuple[float, float, float]:
                nx = 2.0 * (xv - xmin) / xspan - 1.0
                ny = 2.0 * (yv - ymin) / yspan - 1.0
                nz = 1.4 * (zv - zmin) / zspan - 0.7
                xr = nx * ca - ny * sa
                yr = nx * sa + ny * ca
                return cx + xr * sc, cy - (nz * ce - yr * se) * sc, yr * ce + nz * se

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
                    col = _colormap_rgb((0.25 * sum(vals) - zmin) / zspan)
                    quads.append((depth, [(p00[0], p00[1]), (p10[0], p10[1]), (p11[0], p11[1]), (p01[0], p01[1])], col))
            quads.sort(key=lambda q: q[0], reverse=True)
            for _d, poly, col in quads:
                draw.polygon(poly, fill=col, outline=(30, 30, 30))
        else:
            pad_l, pad_r, pad_t, pad_b = 100, 120, 60, 75
            pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
            xmin, xmax = min(xs), max(xs)
            ymin, ymax = min(ys), max(ys)
            xspan, yspan = max(xmax - xmin, 1e-12), max(ymax - ymin, 1e-12)
            for j in range(len(ys) - 1):
                y_top = pad_t + ph - (ys[j + 1] - ymin) / yspan * ph
                y_bot = pad_t + ph - (ys[j] - ymin) / yspan * ph
                for i in range(len(xs) - 1):
                    vals = (z_mat[j][i], z_mat[j][i + 1], z_mat[j + 1][i + 1], z_mat[j + 1][i])
                    if any(v is None or not math.isfinite(v) for v in vals):
                        continue
                    x_l = pad_l + (xs[i] - xmin) / xspan * pw
                    x_r = pad_l + (xs[i + 1] - xmin) / xspan * pw
                    col = _colormap_rgb((0.25 * sum(vals) - zmin) / zspan)
                    draw.rectangle([x_l, y_top, x_r, y_bot], fill=col)
            draw.rectangle([pad_l, pad_t, pad_l + pw, pad_t + ph], outline=(0, 0, 0), width=2)
            draw.text((pad_l + pw // 2 - 20, h - 36), region.x_label or "x", fill=(0, 0, 0), font=font_sm)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    if not region.result.plot_series:
        if region.result.plot_svg:
            return _rasterize_plot_svg_png(region.result.plot_svg)
        return None
    all_series = region.result.plot_series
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
        return None

    w, h = 1120, 640
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    has_legend = len(all_series) > 1
    pad_l = 128
    pad_r = 120 if has_y2 else 45
    pad_t = 96 if has_legend else 62
    pad_b = 88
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
            ypad = (ymax - ymin) * 0.06
            ymin = max(0.0, ymin - ypad) if ymin >= 0 else (ymin - ypad)
            ymax += ypad
        yticks = _nice_ticks(ymin, ymax, 5)
        ymin_d, ymax_d = min(ymin, yticks[0]), max(ymax, yticks[-1])

    def sx(xv: float) -> float:
        return pad_l + (xv - xmin_d) / max(xmax_d - xmin_d, 1e-12) * pw

    def sy(yv: float) -> float:
        return pad_t + ph - (yv - ymin_d) / max(ymax_d - ymin_d, 1e-12) * ph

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
        return pad_t + ph - (yv - y2_min_d) / max(y2_max_d - y2_min_d, 1e-12) * ph

    # Minor log gridlines
    for xm in x_minor:
        xp = sx(xm)
        if pad_l < xp < pad_l + pw:
            draw.line([(xp, pad_t), (xp, pad_t + ph)], fill=(238, 238, 238), width=1)
    for ym in y_minor:
        yp = sy(ym)
        if pad_t < yp < pad_t + ph:
            draw.line([(pad_l, yp), (pad_l + pw, yp)], fill=(238, 238, 238), width=1)

    # Major grid & ticks
    for xt in xticks:
        xp = sx(xt)
        if pad_l - 1 <= xp <= pad_l + pw + 1:
            draw.line([(xp, pad_t), (xp, pad_t + ph)], fill=(214, 214, 214), width=1)
            lbl = _fmt_decade_unicode(int(round(xt))) if log_x else _fmt_tick(xt)
            draw.text((xp - len(lbl) * 4, pad_t + ph + 10), lbl, fill=(0, 0, 0), font=font_sm)
    for yt in yticks:
        yp = sy(yt)
        if pad_t - 1 <= yp <= pad_t + ph + 1:
            draw.line([(pad_l, yp), (pad_l + pw, yp)], fill=(214, 214, 214), width=1)
            lbl = _fmt_decade_unicode(int(round(yt))) if log_y else _fmt_tick(yt)
            draw.text((16, yp - 9), lbl, fill=(0, 0, 0), font=font_sm)
    if has_y2:
        for y2t in y2_ticks:
            yp = sy2(y2t)
            if pad_t - 1 <= yp <= pad_t + ph + 1:
                draw.text((pad_l + pw + 10, yp - 9), _fmt_tick(y2t), fill=(176, 42, 55), font=font_sm)

    # Frame
    draw.rectangle([pad_l, pad_t, pad_l + pw, pad_t + ph], outline=(0, 0, 0), width=2)

    palette = [(17, 17, 17), (27, 79, 114), (30, 107, 58), (108, 52, 131)]
    sec_palette = [(176, 42, 55), (13, 110, 253)]
    for idx, s in enumerate(prim_series):
        pts = [
            (sx(_tx(xv)), sy(_ty(yv)))
            for xv, yv in zip(s.get("x", []), s.get("y", []))
            if math.isfinite(xv) and math.isfinite(yv) and (not log_x or xv > 0) and (not log_y or yv > 0)
        ]
        if len(pts) >= 2:
            draw.line(pts, fill=palette[idx % len(palette)], width=3)
    for idx, s in enumerate(sec_series):
        pts = [
            (sx(_tx(xv)), sy2(yv))
            for xv, yv in zip(s.get("x", []), s.get("y", []))
            if math.isfinite(xv) and math.isfinite(yv) and (not log_x or xv > 0)
        ]
        if len(pts) >= 2:
            draw.line(pts, fill=sec_palette[idx % len(sec_palette)], width=3)

    # Tolerance markers
    for mk in markers:
        mv = mk.get("value")
        if not isinstance(mv, (int, float)) or not math.isfinite(mv) or (log_y and mv <= 0):
            continue
        yp = sy(_ty(float(mv)))
        if pad_t <= yp <= pad_t + ph:
            for seg_x in range(pad_l, pad_l + pw, 18):
                draw.line([(seg_x, yp), (min(pad_l + pw, seg_x + 10), yp)], fill=(198, 40, 40), width=2)
            mk_lbl = str(mk.get("label", _fmt_tick(float(mv))))
            ly = (yp + 6) if (yp - 24 < pad_t) else (yp - 22)
            draw.text((pad_l + pw - min(pw - 20, len(mk_lbl) * 9 + 12), ly), mk_lbl, fill=(198, 40, 40), font=font_xs)

    # Top legend strip
    if has_legend:
        lx = pad_l
        ly = pad_t - 30
        for idx, s in enumerate(prim_series):
            lbl = str(s.get("label", f"y{idx+1}"))[:24]
            col = palette[idx % len(palette)]
            draw.line([(lx, ly + 8), (lx + 28, ly + 8)], fill=col, width=3)
            draw.text((lx + 34, ly), lbl, fill=(0, 0, 0), font=font_xs)
            lx += 48 + len(lbl) * 8
        for idx, s in enumerate(sec_series):
            lbl = f"{str(s.get('label', f'y2_{idx+1}'))[:20]} [Y2]"
            col = sec_palette[idx % len(sec_palette)]
            draw.line([(lx, ly + 8), (lx + 28, ly + 8)], fill=col, width=3)
            draw.text((lx + 34, ly), lbl, fill=(176, 42, 55), font=font_xs)
            lx += 48 + len(lbl) * 8

    if region.plot_title:
        draw.text((max(20, pad_l + pw // 2 - len(region.plot_title) * 5), 16), region.plot_title[:75], fill=(0, 0, 0), font=font)
    draw.text((pad_l + pw // 2 - 20, h - 38), region.x_label or "x", fill=(0, 0, 0), font=font_sm)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _add_image_paragraph(
    body: etree._Element,
    rel_id: str,
    doc_pr_id: int,
    width_cm: float = 14.5,
    height_cm: float = 7.8,
    *,
    page_break_before: bool = False,
    svg_rel_id: str | None = None,
) -> None:
    cx = int(width_cm * 360000)
    cy = int(height_cm * 360000)
    p = _make_p(body, jc="center", space_before=120, space_after=60, keep_next=True)
    if page_break_before:
        ppr = p.find(f"{_W}pPr")
        if ppr is not None:
            # Strict ECMA-376 CT_PPr order: pageBreakBefore right after keepNext
            pbb = etree.Element(f"{_W}pageBreakBefore")
            kn = ppr.find(f"{_W}keepNext")
            if kn is not None:
                ppr.insert(list(ppr).index(kn) + 1, pbb)
            else:
                ppr.insert(0, pbb)
    r = etree.SubElement(p, f"{_W}r")
    drawing = etree.SubElement(r, f"{_W}drawing")
    inline = etree.SubElement(drawing, f"{_WP}inline", distT="0", distB="0", distL="0", distR="0")
    etree.SubElement(inline, f"{_WP}extent", cx=str(cx), cy=str(cy))
    etree.SubElement(inline, f"{_WP}effectExtent", l="0", t="0", r="0", b="0")
    etree.SubElement(inline, f"{_WP}docPr", id=str(doc_pr_id), name=f"Plot {doc_pr_id}")
    c_nv = etree.SubElement(inline, f"{_WP}cNvGraphicFramePr")
    etree.SubElement(c_nv, f"{_A}graphicFrameLocks", noChangeAspect="1")

    graphic = etree.SubElement(inline, f"{_A}graphic")
    gdata = etree.SubElement(graphic, f"{_A}graphicData", uri=PIC_NS)
    pic = etree.SubElement(gdata, f"{_PIC}pic")
    nv = etree.SubElement(pic, f"{_PIC}nvPicPr")
    etree.SubElement(nv, f"{_PIC}cNvPr", id=str(doc_pr_id), name=f"plot_{doc_pr_id}.png")
    etree.SubElement(nv, f"{_PIC}cNvPicPr")
    blip_fill = etree.SubElement(pic, f"{_PIC}blipFill")
    blip = etree.SubElement(blip_fill, f"{_A}blip")
    blip.set(f"{_R}embed", rel_id)
    if svg_rel_id:
        _ASVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
        ext_lst = etree.SubElement(blip, f"{_A}extLst")
        ext_el = etree.SubElement(ext_lst, f"{_A}ext", uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}")
        svg_blip = etree.SubElement(ext_el, f"{{{_ASVG_NS}}}svgBlip", nsmap={"asvg": _ASVG_NS})
        svg_blip.set(f"{_R}embed", svg_rel_id)
    stretch = etree.SubElement(blip_fill, f"{_A}stretch")
    etree.SubElement(stretch, f"{_A}fillRect")
    sp_pr = etree.SubElement(pic, f"{_PIC}spPr")
    xfrm = etree.SubElement(sp_pr, f"{_A}xfrm")
    etree.SubElement(xfrm, f"{_A}off", x="0", y="0")
    etree.SubElement(xfrm, f"{_A}ext", cx=str(cx), cy=str(cy))
    prst = etree.SubElement(sp_pr, f"{_A}prstGeom", prst="rect")
    etree.SubElement(prst, f"{_A}avLst")


def _build_styles_xml() -> bytes:
    root = etree.Element(f"{_W}styles", nsmap={"w": W_NS})
    dd = etree.SubElement(root, f"{_W}docDefaults")
    rprd = etree.SubElement(dd, f"{_W}rPrDefault")
    rpr = etree.SubElement(rprd, f"{_W}rPr")
    rf = etree.SubElement(rpr, f"{_W}rFonts")
    rf.set(f"{_W}ascii", "Times New Roman")
    rf.set(f"{_W}hAnsi", "Times New Roman")
    rf.set(f"{_W}cs", "Times New Roman")
    sz = etree.SubElement(rpr, f"{_W}sz")
    sz.set(f"{_W}val", "24")
    szcs = etree.SubElement(rpr, f"{_W}szCs")
    szcs.set(f"{_W}val", "24")
    lang = etree.SubElement(rpr, f"{_W}lang")
    lang.set(f"{_W}val", "ru-RU")

    st = etree.SubElement(root, f"{_W}style")
    st.set(f"{_W}type", "paragraph")
    st.set(f"{_W}default", "1")
    st.set(f"{_W}styleId", "Normal")
    nm = etree.SubElement(st, f"{_W}name")
    nm.set(f"{_W}val", "Normal")
    return _xml_standalone(root)


def _build_settings_xml() -> bytes:
    root = etree.Element(f"{_W}settings", nsmap={"w": W_NS, "m": M_NS})
    etree.SubElement(root, f"{_W}zoom").set(f"{_W}percent", "100")
    etree.SubElement(root, f"{_W}defaultTabStop").set(f"{_W}val", "708")
    mpr = etree.SubElement(root, f"{{{M_NS}}}mathPr")
    etree.SubElement(mpr, f"{{{M_NS}}}mathFont").set(f"{{{M_NS}}}val", "Cambria Math")
    etree.SubElement(mpr, f"{{{M_NS}}}defJc").set(f"{{{M_NS}}}val", "centerGroup")
    compat = etree.SubElement(root, f"{_W}compat")
    cs = etree.SubElement(compat, f"{_W}compatSetting")
    cs.set(f"{_W}name", "compatibilityMode")
    cs.set(f"{_W}uri", "http://schemas.microsoft.com/office/word")
    cs.set(f"{_W}val", "15")
    return _xml_standalone(root)


def _build_font_table_xml() -> bytes:
    root = etree.Element(f"{_W}fonts", nsmap={"w": W_NS})
    for fname, fam in (("Times New Roman", "roman"), ("Cambria Math", "roman"), ("Arial", "swiss")):
        f = etree.SubElement(root, f"{_W}font")
        f.set(f"{_W}name", fname)
        etree.SubElement(f, f"{_W}family").set(f"{_W}val", fam)
    return _xml_standalone(root)


def _build_core_xml(ws: Worksheet) -> bytes:
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    nsmap = {"cp": CP_NS, "dc": DC_NS, "dcterms": DCTERMS_NS, "xsi": XSI_NS}
    root = etree.Element(f"{{{CP_NS}}}coreProperties", nsmap=nsmap)
    etree.SubElement(root, f"{{{DC_NS}}}title").text = ws.title or ""
    etree.SubElement(root, f"{{{DC_NS}}}creator").text = ws.author or ""
    etree.SubElement(root, f"{{{DC_NS}}}description").text = ""
    etree.SubElement(root, f"{{{CP_NS}}}lastModifiedBy").text = ws.author or ""
    cr = etree.SubElement(root, f"{{{DCTERMS_NS}}}created")
    cr.set(f"{{{XSI_NS}}}type", "dcterms:W3CDTF")
    cr.text = now
    md = etree.SubElement(root, f"{{{DCTERMS_NS}}}modified")
    md.set(f"{{{XSI_NS}}}type", "dcterms:W3CDTF")
    md.text = now
    return _xml_standalone(root)


def _build_app_xml() -> bytes:
    root = etree.Element(f"{{{EP_NS}}}Properties", nsmap={None: EP_NS})
    etree.SubElement(root, f"{{{EP_NS}}}Application").text = "Microsoft Office Word"
    etree.SubElement(root, f"{{{EP_NS}}}AppVersion").text = "16.0000"
    return _xml_standalone(root)


def _append_gost_title_page(body: etree._Element, worksheet: Worksheet) -> None:
    """Insert a strict monochrome GOST title page + auto TOC before the calculation body (0 shading)."""
    ps = worksheet.page_settings
    stamp = ps.gost_stamp

    org = (stamp.organization or "").strip()
    if org:
        op = _make_p(body, jc="center", space_before=0, space_after=240)
        _add_run(op, org.upper(), bold=True, size_pt=12.0)

    doc_code = (stamp.document_code or "").strip()
    if doc_code:
        cp = _make_p(body, jc="center", space_before=120, space_after=200)
        _add_run(cp, f"Шифр документа: {doc_code}", size_pt=11.0)

    kp = _make_p(body, jc="center", space_before=600, space_after=180)
    _add_run(kp, "РАСЧЕТНО-ПОЯСНИТЕЛЬНАЯ ЗАПИСКА", bold=True, size_pt=13.0)

    tp = _make_p(body, jc="center", space_before=80, space_after=240)
    _add_run(tp, (worksheet.title or stamp.title or "Инженерный расчет").strip(), bold=True, size_pt=16.0)

    if worksheet.description:
        dp = _make_p(body, jc="center", space_before=0, space_after=300)
        _add_run(dp, worksheet.description, size_pt=11.0)

    # Automatic table of contents from heading/area regions
    sections: list[str] = []
    for r in worksheet.sorted_regions():
        if r.kind == "text" and r.text_style in ("title", "heading"):
            txt = " ".join((r.text or "").split()).strip()
            if txt and txt not in sections:
                sections.append(txt)
        elif r.kind == "area":
            txt = " ".join((r.area_title or "").split()).strip()
            if txt and txt not in sections:
                sections.append(txt)

    if sections:
        th = _make_p(body, jc="left", space_before=240, space_after=100, keep_next=True)
        _add_run(th, "СОДЕРЖАНИЕ", bold=True, size_pt=12.0)
        for idx, sec in enumerate(sections[:20], start=1):
            sp = _make_p(body, jc="left", space_before=20, space_after=40)
            entry = sec if sec[0].isdigit() else f"{idx}. {sec}"
            _add_run(sp, entry, size_pt=11.0)

    # Signatures table (strict white background, thin black borders, 0 shading)
    author_txt = (stamp.author or worksheet.author or "").strip() or "________________"
    checker_txt = (stamp.checker or "").strip() or "________________"
    _add_blank_line(body)
    _add_table(
        body,
        headers=["Роль", "ФИО", "Подпись"],
        rows=[
            ["Разработал", author_txt, ""],
            ["Проверил", checker_txt, ""],
        ],
    )
    _add_blank_line(body)

    year_txt = (ps.header_date or "").strip() or str(datetime.datetime.now().year)
    yp = _make_p(body, jc="center", space_before=360, space_after=0)
    _add_run(yp, year_txt, size_pt=12.0)

    # Explicit page break after title page
    pb_p = etree.SubElement(body, f"{_W}p")
    pb_r = etree.SubElement(pb_p, f"{_W}r")
    br = etree.SubElement(pb_r, f"{_W}br")
    br.set(f"{_W}type", "page")


_GOST_CHECK_KIND_LABELS: dict[str, str] = {
    "inequality": "Неравенство",
    "verdict": "Условие",
    "utilization": "Коэф. использования",
    "safety_factor": "Коэф. запаса",
}


def _append_gost_checks_summary(body: etree._Element, worksheet: Worksheet, tbl_counter: int) -> int:
    """Append a strict monochrome GOST Design Checks summary table when checks exist (0 shading)."""
    # Lazy import avoids circular dependency: batch -> docx_exporter -> checks -> batch
    from openmath.checks import extract_design_checks

    report = extract_design_checks(worksheet, auto_evaluate=False)
    if report.total_checks <= 0:
        return tbl_counter

    sec_p = _make_p(body, jc="left", space_before=180, space_after=80, keep_next=True)
    _add_run(sec_p, "Ведомость проверок расчёта (ГОСТ)", bold=True, size_pt=12.0)

    tbl_counter += 1
    cap = _make_p(body, jc="left", space_before=80, space_after=60, keep_next=True)
    _add_run(cap, f"Таблица {tbl_counter} — Ведомость проверок расчёта (ГОСТ)", bold=True, size_pt=11.5)

    rows: list[list[str]] = []
    for chk in report.checks:
        kind_lbl = _GOST_CHECK_KIND_LABELS.get(chk.kind, chk.kind)
        val_txt = chk.display_value or str(chk.value)
        if chk.unit:
            val_txt = f"{val_txt} {chk.unit}"
        metric_parts: list[str] = []
        if chk.utilization_pct is not None:
            metric_parts.append(f"{chk.utilization_pct:.1f}%")
        if chk.margin is not None:
            metric_parts.append(f"запас {chk.margin:+.3g}")
        metric_txt = " / ".join(metric_parts) if metric_parts else "-"
        status_txt = "Выполнено (PASS)" if chk.status == "PASS" else "Нарушено (FAIL)"
        rows.append([chk.label, kind_lbl, val_txt, metric_txt, status_txt])

    _add_table(
        body,
        headers=["Проверка", "Тип", "Значение", "Коэф. исп. / Запас", "Статус"],
        rows=rows,
    )
    _add_blank_line(body)

    summary_parts = [
        f"Итого проверок: {report.total_checks}",
        f"выполнено: {report.passed}",
        f"нарушено: {report.failed}",
    ]
    if report.max_utilization_pct is not None:
        summary_parts.append(f"макс. коэффициент использования: {report.max_utilization_pct:.1f}%")
    verdict_txt = "РАСЧЁТ ВЫПОЛНЕН (PASS)" if report.ok else "ТРЕБУЕТСЯ ДОРАБОТКА (FAIL)"
    sp = _make_p(body, jc="both", space_before=0, space_after=120, first_line=708)
    _add_run(sp, f"{', '.join(summary_parts)}. Итог: {verdict_txt}.", size_pt=11.5)
    return tbl_counter


def validate_docx_ooxml(docx_path: str | pathlib.Path) -> dict[str, Any]:
    """Audit generated `.docx` OOXML integrity, Word 365 compatibility, OMML equations, and styling hygiene."""
    p = pathlib.Path(docx_path).resolve()
    errors: list[str] = []
    xml_parts = 0
    omath_count = 0
    shading_count = 0
    pg_borders_count = 0
    header_parts = 0
    footer_parts = 0
    has_title_pg = False
    table_count = 0
    tbl_header_count = 0
    cant_split_count = 0
    tables_with_blank_after = 0
    figures_with_blank_after = 0
    figure_count = 0
    metadata: dict[str, str] = {}

    def _is_blank_para(el: etree._Element | None) -> bool:
        if el is None or el.tag != f"{_W}p":
            return False
        if el.findall(f".//{{{W_NS}}}drawing") or el.findall(f".//{{{M_NS}}}oMath"):
            return False
        text = "".join(t.text or "" for t in el.findall(f".//{{{W_NS}}}t")).strip()
        return text == ""

    with zipfile.ZipFile(p, "r") as zf:
        names = set(zf.namelist())
        required = {
            "[Content_Types].xml",
            "_rels/.rels",
            "word/document.xml",
            "word/_rels/document.xml.rels",
            "word/styles.xml",
            "word/settings.xml",
            "word/fontTable.xml",
            "docProps/core.xml",
            "docProps/app.xml",
        }
        missing = sorted(required - names)
        if missing:
            errors.append(f"Missing required OOXML parts: {missing}")

        for name in sorted(names):
            if not (name.endswith(".xml") or name.endswith(".rels")):
                continue
            xml_parts += 1
            raw = zf.read(name)
            try:
                root = etree.fromstring(raw, parser=_SAFE_DOCX_XML_PARSER)
            except Exception as exc:
                errors.append(f"Invalid XML in {name}: {exc}")
                continue

            # Word 365 compatibility check: every prefix listed in mc:Ignorable must be declared in nsmap
            ign = root.get(f"{{{MC_NS}}}Ignorable")
            if ign:
                declared = {k for k in root.nsmap.keys() if k}
                undeclared = [pref for pref in ign.split() if pref not in declared]
                if undeclared:
                    errors.append(f"{name}: undeclared mc:Ignorable prefixes {undeclared}")

            if name == "word/document.xml":
                omath_count = len(root.findall(f".//{{{M_NS}}}oMath"))
                shading_count += len(root.findall(f".//{{{W_NS}}}shd"))
                pg_borders_count = len(root.findall(f".//{{{W_NS}}}pgBorders"))
                has_title_pg = bool(root.findall(f".//{{{W_NS}}}titlePg"))
                body = root.find(f"{{{W_NS}}}body")
                if body is None:
                    errors.append("word/document.xml missing <w:body>")
                else:
                    children = list(body)
                    for idx, child in enumerate(children):
                        nxt = children[idx + 1] if idx + 1 < len(children) else None
                        if child.tag == f"{_W}tbl":
                            table_count += 1
                            if child.findall(f".//{{{W_NS}}}tblHeader"):
                                tbl_header_count += 1
                            cant_split_count += len(child.findall(f".//{{{W_NS}}}cantSplit"))
                            if _is_blank_para(nxt):
                                tables_with_blank_after += 1
                            else:
                                errors.append(f"Table #{table_count} is not followed by a blank separator paragraph")
                        elif child.tag == f"{_W}p" and child.findall(f".//{{{W_NS}}}drawing"):
                            figure_count += 1
                            # Next paragraph is caption; paragraph after caption must be blank
                            after_cap = children[idx + 2] if idx + 2 < len(children) else None
                            if _is_blank_para(after_cap):
                                figures_with_blank_after += 1
                            else:
                                errors.append(f"Figure #{figure_count} caption is not followed by a blank separator paragraph")

            elif name.startswith("word/header") and name.endswith(".xml"):
                header_parts += 1
                shading_count += len(root.findall(f".//{{{W_NS}}}shd"))

            elif name.startswith("word/footer") and name.endswith(".xml"):
                footer_parts += 1
                shading_count += len(root.findall(f".//{{{W_NS}}}shd"))

            elif name == "docProps/core.xml":
                for tag_name, ns in (
                    ("title", DC_NS),
                    ("creator", DC_NS),
                    ("description", DC_NS),
                    ("lastModifiedBy", CP_NS),
                ):
                    el = root.find(f"{{{ns}}}{tag_name}")
                    metadata[tag_name] = (el.text or "") if el is not None else ""

            elif name == "docProps/app.xml":
                for tag_name in ("Application", "AppVersion"):
                    el = root.find(f"{{{EP_NS}}}{tag_name}")
                    metadata[tag_name] = (el.text or "") if el is not None else ""

    # Check metadata hygiene (zero third-party generator footprints)
    meta_blob = " ".join(metadata.values()).lower()
    for forbidden in ("python-docx", "2013-12-23", "macintosh word", "libreoffice"):
        if forbidden in meta_blob:
            errors.append(f"Forbidden metadata footprint detected: {forbidden!r}")

    return {
        "ok": len(errors) == 0,
        "word365_compatible": len(errors) == 0,
        "xml_parts": xml_parts,
        "omath_count": omath_count,
        "shading_count": shading_count,
        "pg_borders_count": pg_borders_count,
        "header_parts": header_parts,
        "footer_parts": footer_parts,
        "has_title_pg": has_title_pg,
        "table_count": table_count,
        "tbl_header_count": tbl_header_count,
        "cant_split_count": cant_split_count,
        "tables_with_blank_after": tables_with_blank_after,
        "figure_count": figure_count,
        "figures_with_blank_after": figures_with_blank_after,
        "metadata": metadata,
        "errors": errors,
    }


def _add_numbered_equation(body: etree._Element, tex: str, eq_num: int) -> None:
    """Append a native OOXML paragraph with center/right tab stops: `<tab/><m:oMath><tab/>(n)` (zero tables)."""
    p = etree.SubElement(body, f"{_W}p")
    ppr = etree.SubElement(p, f"{_W}pPr")
    tabs = etree.SubElement(ppr, f"{_W}tabs")
    t_center = etree.SubElement(tabs, f"{_W}tab")
    t_center.set(f"{_W}val", "center")
    t_center.set(f"{_W}pos", "5100")
    t_right = etree.SubElement(tabs, f"{_W}tab")
    t_right.set(f"{_W}val", "right")
    t_right.set(f"{_W}pos", "10200")
    sp = etree.SubElement(ppr, f"{_W}spacing")
    sp.set(f"{_W}before", "80")
    sp.set(f"{_W}after", "100")
    jc = etree.SubElement(ppr, f"{_W}jc")
    jc.set(f"{_W}val", "left")

    r_tab1 = etree.SubElement(p, f"{_W}r")
    etree.SubElement(r_tab1, f"{_W}tab")
    p.append(latex_to_omml_para(tex))
    r_tab2 = etree.SubElement(p, f"{_W}r")
    etree.SubElement(r_tab2, f"{_W}tab")
    _add_run(p, f"({eq_num})", size_pt=12.0)


def _add_gost_stamp_table(
    body: etree._Element,
    headers: list[str],
    rows: list[list[str]],
    col_widths_dxa: list[int],
    font_pt: float = 9.5,
) -> None:
    """Append a crisp monochrome GOST 2.104 title block table with explicit column widths and 0 shading."""
    total_w = sum(col_widths_dxa)
    tbl = etree.SubElement(body, f"{_W}tbl")
    tbl_pr = etree.SubElement(tbl, f"{_W}tblPr")
    tbl_w = etree.SubElement(tbl_pr, f"{_W}tblW")
    tbl_w.set(f"{_W}w", str(total_w))
    tbl_w.set(f"{_W}type", "dxa")
    borders = etree.SubElement(tbl_pr, f"{_W}tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = etree.SubElement(borders, f"{_W}{side}")
        b.set(f"{_W}val", "single")
        b.set(f"{_W}sz", "8" if side in ("top", "left", "bottom", "right") else "4")
        b.set(f"{_W}space", "0")
        b.set(f"{_W}color", "000000")
    layout = etree.SubElement(tbl_pr, f"{_W}tblLayout")
    layout.set(f"{_W}type", "fixed")

    grid = etree.SubElement(tbl, f"{_W}tblGrid")
    for w_val in col_widths_dxa:
        gc = etree.SubElement(grid, f"{_W}gridCol")
        gc.set(f"{_W}w", str(w_val))

    def _emit_row(vals: list[str], *, is_hdr: bool) -> None:
        tr = etree.SubElement(tbl, f"{_W}tr")
        tr_pr = etree.SubElement(tr, f"{_W}trPr")
        etree.SubElement(tr_pr, f"{_W}cantSplit")
        if is_hdr:
            etree.SubElement(tr_pr, f"{_W}tblHeader")
        for idx, txt in enumerate(vals):
            tc = etree.SubElement(tr, f"{_W}tc")
            tc_pr = etree.SubElement(tc, f"{_W}tcPr")
            tc_w = etree.SubElement(tc_pr, f"{_W}tcW")
            tc_w.set(f"{_W}w", str(col_widths_dxa[idx]))
            tc_w.set(f"{_W}type", "dxa")
            va = etree.SubElement(tc_pr, f"{_W}vAlign")
            va.set(f"{_W}val", "center")
            p = _make_p(tc, jc="center" if (is_hdr or idx in (0, 1, 2, 3, 4, 6)) else "left", space_before=20, space_after=20, line=220)
            _add_run(p, str(txt), bold=is_hdr, size_pt=font_pt)

    _emit_row(headers, is_hdr=True)
    for row in rows:
        _emit_row(row, is_hdr=False)


def _add_word_field_runs(p: etree._Element, instr: str, fallback_text: str, *, size_pt: float = 9.0, bold: bool = False) -> None:
    """Append native OOXML `<w:fldChar>` field (e.g. PAGE / NUMPAGES) compliant with Word 365."""
    half_pts = str(int(round(size_pt * 2)))

    def _rpr(run: etree._Element) -> None:
        rpr = etree.SubElement(run, f"{_W}rPr")
        rf = etree.SubElement(rpr, f"{_W}rFonts")
        rf.set(f"{_W}ascii", "Times New Roman")
        rf.set(f"{_W}hAnsi", "Times New Roman")
        rf.set(f"{_W}cs", "Times New Roman")
        if bold:
            etree.SubElement(rpr, f"{_W}b")
        sz = etree.SubElement(rpr, f"{_W}sz")
        sz.set(f"{_W}val", half_pts)
        szcs = etree.SubElement(rpr, f"{_W}szCs")
        szcs.set(f"{_W}val", half_pts)

    r_beg = etree.SubElement(p, f"{_W}r")
    _rpr(r_beg)
    fc_beg = etree.SubElement(r_beg, f"{_W}fldChar")
    fc_beg.set(f"{_W}fldCharType", "begin")

    r_ins = etree.SubElement(p, f"{_W}r")
    _rpr(r_ins)
    it = etree.SubElement(r_ins, f"{_W}instrText")
    it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    it.text = f" {instr.strip()} "

    r_sep = etree.SubElement(p, f"{_W}r")
    _rpr(r_sep)
    fc_sep = etree.SubElement(r_sep, f"{_W}fldChar")
    fc_sep.set(f"{_W}fldCharType", "separate")

    r_val = etree.SubElement(p, f"{_W}r")
    _rpr(r_val)
    t_el = etree.SubElement(r_val, f"{_W}t")
    t_el.text = fallback_text

    r_end = etree.SubElement(p, f"{_W}r")
    _rpr(r_end)
    fc_end = etree.SubElement(r_end, f"{_W}fldChar")
    fc_end.set(f"{_W}fldCharType", "end")


def _build_gost_header_xml(worksheet: Worksheet, *, is_first: bool = False) -> bytes:
    """Build monochrome GOST 2.104 repeatable page header (`header1.xml` / `header2.xml`, 0 shading)."""
    hdr = etree.Element(f"{_W}hdr", nsmap=DOC_NSMAP)
    hdr.set(f"{{{MC_NS}}}Ignorable", "w14")
    st = worksheet.page_settings.gost_stamp
    doc_code = (st.document_code or "ОМ-001 РР").strip()
    p = _make_p(hdr, jc="right", space_before=0, space_after=40, line=220)
    if is_first:
        _add_run(p, doc_code, size_pt=9.0)
    else:
        _add_run(p, f"{doc_code}   Лист ", size_pt=9.0)
        _add_word_field_runs(p, "PAGE", "2", size_pt=9.0)
    return _xml_standalone(hdr)


def _build_gost_footer_xml(worksheet: Worksheet, *, stamp_form: str = "form2a") -> bytes:
    """Build exact GOST 2.104-2006 Form 2 (55 mm, 11x5 mm on page 1) or Form 2a (15 mm, 3x5 mm on pages 2+) footer."""
    ftr = etree.Element(f"{_W}ftr", nsmap=DOC_NSMAP)
    ftr.set(f"{{{MC_NS}}}Ignorable", "w14")
    ps = worksheet.page_settings
    st = ps.gost_stamp
    doc_code = (st.document_code or "ОМ-001 РР").strip()
    doc_title = (st.title or worksheet.title or "Расчетно-пояснительная записка").strip()
    org = (st.organization or "").strip()
    author = (st.author or worksheet.author or "").strip()
    checker = (st.checker or "").strip()
    sheet_no = str(st.sheet_number or 1)
    sheets_total = str(st.sheets_total or 1)

    is_landscape = ps.orientation == "landscape"
    # Frame inner width: A4 portrait 210 - 20 - 5 = 185 mm (10488 dxa); landscape 297 - 20 - 5 = 272 mm (15420 dxa)
    is_form2a = str(stamp_form).lower() == "form2a"
    if is_form2a:
        # GOST 2.104 Form 2a (15 mm = 3 rows x 5 mm): 7 | 10 | 23 | 15 | 10 | 110 (or 197) | 10 mm
        mid_mm = 197.0 if is_landscape else 110.0
        col_widths_mm = [7.0, 10.0, 23.0, 15.0, 10.0, mid_mm, 10.0]
    else:
        # GOST 2.104 Form 2 (55 mm = 11 rows x 5 mm): 7 | 10 | 23 | 15 | 10 | 70 (or 157) | 15 | 15 | 20 mm
        mid_mm = 157.0 if is_landscape else 70.0
        col_widths_mm = [7.0, 10.0, 23.0, 15.0, 10.0, mid_mm, 15.0, 15.0, 20.0]

    col_widths = [int(round(w * 56.692913)) for w in col_widths_mm]
    total_w = sum(col_widths)

    tbl = etree.SubElement(ftr, f"{_W}tbl")
    tbl_pr = etree.SubElement(tbl, f"{_W}tblPr")
    tbl_w = etree.SubElement(tbl_pr, f"{_W}tblW")
    tbl_w.set(f"{_W}w", str(total_w))
    tbl_w.set(f"{_W}type", "dxa")
    tbl_jc = etree.SubElement(tbl_pr, f"{_W}jc")
    tbl_jc.set(f"{_W}val", "center")
    borders = etree.SubElement(tbl_pr, f"{_W}tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = etree.SubElement(borders, f"{_W}{side}")
        b.set(f"{_W}val", "single")
        # Outer border 0.5-0.7 mm (12-16 eighth-pt), inner grid 0.25-0.35 mm (4-6 eighth-pt)
        b.set(f"{_W}sz", "12" if side in ("top", "left", "bottom", "right") else "4")
        b.set(f"{_W}space", "0")
        b.set(f"{_W}color", "000000")
    layout = etree.SubElement(tbl_pr, f"{_W}tblLayout")
    layout.set(f"{_W}type", "fixed")
    # Compact zero cell margins so 5 mm exact row height fits 7-8 pt GOST typography cleanly
    tbl_cell_mar = etree.SubElement(tbl_pr, f"{_W}tblCellMar")
    for side_m, val_m in (("top", "0"), ("left", "35"), ("bottom", "0"), ("right", "35")):
        cm = etree.SubElement(tbl_cell_mar, f"{_W}{side_m}")
        cm.set(f"{_W}w", val_m)
        cm.set(f"{_W}type", "dxa")

    grid = etree.SubElement(tbl, f"{_W}tblGrid")
    for w_val in col_widths:
        gc = etree.SubElement(grid, f"{_W}gridCol")
        gc.set(f"{_W}w", str(w_val))

    def _emit_cell(
        tr: etree._Element,
        col_idx: int,
        text_spec: Any,
        *,
        span: int = 1,
        vmerge: str | None = None,
        jc: str = "center",
        size_pt: float = 7.5,
        bold: bool = False,
    ) -> None:
        tc = etree.SubElement(tr, f"{_W}tc")
        tc_pr = etree.SubElement(tc, f"{_W}tcPr")
        w_sum = sum(col_widths[col_idx : col_idx + span])
        tc_w = etree.SubElement(tc_pr, f"{_W}tcW")
        tc_w.set(f"{_W}w", str(w_sum))
        tc_w.set(f"{_W}type", "dxa")
        if span > 1:
            gs = etree.SubElement(tc_pr, f"{_W}gridSpan")
            gs.set(f"{_W}val", str(span))
        if vmerge is not None:
            vm = etree.SubElement(tc_pr, f"{_W}vMerge")
            if vmerge == "restart":
                vm.set(f"{_W}val", "restart")
        va = etree.SubElement(tc_pr, f"{_W}vAlign")
        va.set(f"{_W}val", "center")
        p = _make_p(tc, jc=jc, space_before=0, space_after=0, line=160)
        if text_spec == "__PAGE__":
            _add_word_field_runs(p, "PAGE", "2" if is_form2a else sheet_no, size_pt=size_pt)
        elif text_spec == "__NUMPAGES__":
            _add_word_field_runs(p, "NUMPAGES", sheets_total, size_pt=size_pt)
        elif text_spec:
            _add_run(p, str(text_spec), bold=bold, size_pt=size_pt)

    def _new_exact_row(height_dxa: int) -> etree._Element:
        tr = etree.SubElement(tbl, f"{_W}tr")
        tr_pr = etree.SubElement(tr, f"{_W}trPr")
        etree.SubElement(tr_pr, f"{_W}cantSplit")
        tr_h = etree.SubElement(tr_pr, f"{_W}trHeight")
        tr_h.set(f"{_W}val", str(height_dxa))
        tr_h.set(f"{_W}hRule", "exact")
        return tr

    if is_form2a:
        # GOST 2.104-2006 Form 2a: exact 15 mm height (3 rows: 283 + 283 + 284 = 850 dxa = 15.0 mm)
        row_heights_2a = [283, 283, 284]
        for r_i, rh in enumerate(row_heights_2a):
            tr = _new_exact_row(rh)
            if r_i < 2:
                for c_i in range(5):
                    _emit_cell(tr, c_i, "")
            else:
                for c_i, lbl in enumerate(("Изм.", "Лист", "№ докум.", "Подп.", "Дата")):
                    _emit_cell(tr, c_i, lbl, size_pt=7.0)
            if r_i == 0:
                _emit_cell(tr, 5, doc_code, vmerge="restart", jc="center", size_pt=10.0, bold=True)
                _emit_cell(tr, 6, "Лист", size_pt=7.0)
            elif r_i == 1:
                _emit_cell(tr, 5, "", vmerge="continue")
                _emit_cell(tr, 6, "__PAGE__", vmerge="restart", jc="center", size_pt=9.0)
            else:
                _emit_cell(tr, 5, "", vmerge="continue")
                _emit_cell(tr, 6, "", vmerge="continue")
    else:
        # GOST 2.104-2006 Form 2: exact 55 mm height (11 rows: 10*283 + 288 = 3118 dxa = 55.0 mm)
        row_heights_2 = [283, 283, 283, 283, 283, 283, 283, 283, 283, 283, 288]
        role_rows = {
            5: ("Разраб.", author),
            6: ("Пров.", checker),
            7: ("Т.контр.", ""),
            8: ("", ""),
            9: ("Н.контр.", ""),
            10: ("Утв.", ""),
        }
        for r_i, rh in enumerate(row_heights_2):
            tr = _new_exact_row(rh)
            # Left 65 mm block (cols 0..4)
            if r_i <= 3:
                for c_i in range(5):
                    _emit_cell(tr, c_i, "")
            elif r_i == 4:
                for c_i, lbl in enumerate(("Изм.", "Лист", "№ докум.", "Подп.", "Дата")):
                    _emit_cell(tr, c_i, lbl, size_pt=6.8)
            else:
                role_lbl, person = role_rows[r_i]
                _emit_cell(tr, 0, role_lbl, span=2, jc="left", size_pt=7.0)
                _emit_cell(tr, 2, person, jc="left", size_pt=7.0)
                _emit_cell(tr, 3, "")
                _emit_cell(tr, 4, "")

            # Right 120 mm block (cols 5..8):
            # Rows 0..2 (15 mm): Document code spanning cols 5..8 (120 mm)
            if r_i == 0:
                _emit_cell(tr, 5, doc_code, span=4, vmerge="restart", jc="center", size_pt=11.0, bold=True)
            elif r_i in (1, 2):
                _emit_cell(tr, 5, "", span=4, vmerge="continue")
            # Rows 3..10 (40 mm): Col 5 (70 mm) = Document title; Cols 6..8 (50 mm) = Lit/Sheet/Sheets + Org
            elif r_i == 3:
                _emit_cell(tr, 5, doc_title, vmerge="restart", jc="center", size_pt=9.5)
                _emit_cell(tr, 6, "Лит.", size_pt=7.0)
                _emit_cell(tr, 7, "Лист", size_pt=7.0)
                _emit_cell(tr, 8, "Листов", size_pt=7.0)
            elif r_i == 4:
                _emit_cell(tr, 5, "", vmerge="continue")
                _emit_cell(tr, 6, "", vmerge="restart")
                _emit_cell(tr, 7, "__PAGE__", vmerge="restart", jc="center", size_pt=8.5)
                _emit_cell(tr, 8, "__NUMPAGES__", vmerge="restart", jc="center", size_pt=8.5)
            elif r_i == 5:
                _emit_cell(tr, 5, "", vmerge="continue")
                _emit_cell(tr, 6, "", vmerge="continue")
                _emit_cell(tr, 7, "", vmerge="continue")
                _emit_cell(tr, 8, "", vmerge="continue")
            elif r_i == 6:
                _emit_cell(tr, 5, "", vmerge="continue")
                _emit_cell(tr, 6, org, span=3, vmerge="restart", jc="center", size_pt=8.5)
            else:
                _emit_cell(tr, 5, "", vmerge="continue")
                _emit_cell(tr, 6, "", span=3, vmerge="continue")

    # Trailing compact paragraph required by OOXML CT_HdrFtr after a table
    _make_p(ftr, jc="left", space_before=0, space_after=0, line=160)
    return _xml_standalone(ftr)


def _append_gost_2104_stamp(
    body: etree._Element,
    worksheet: Worksheet,
    stamp_form: str = "form2",
) -> None:
    """Append a strict monochrome GOST 2.104-2006 title block (Form 2 or Form 2a, 0 shading)."""
    ps = worksheet.page_settings
    st = ps.gost_stamp
    doc_code = (st.document_code or "ОМ-001 РР").strip()
    doc_title = (st.title or worksheet.title or "Расчетно-пояснительная записка").strip()
    org = (st.organization or "").strip()
    author = (st.author or worksheet.author or "").strip()
    checker = (st.checker or "").strip()
    sheet_no = str(st.sheet_number or 1)
    sheets_total = str(st.sheets_total or 1)

    _add_blank_line(body)
    # Exact width sums to 10200 dxa (180 mm usable A4 width with 20mm left / 10mm right margins)
    col_widths = [950, 1300, 1050, 820, 720, 3460, 1900]
    if str(stamp_form).lower() == "form2a":
        _add_gost_stamp_table(
            body,
            headers=["Изм.", "Лист", "№ докум.", "Подп.", "Дата", "Обозначение документа", "Лист"],
            rows=[["", "", "", "", "", doc_code, sheet_no]],
            col_widths_dxa=col_widths,
        )
    else:
        _add_gost_stamp_table(
            body,
            headers=["Изм.", "Лист", "№ докум.", "Подп.", "Дата", "Обозначение", "Лист / Листов"],
            rows=[
                ["", "", "", "", "", doc_code, f"{sheet_no} / {sheets_total}"],
                ["Разраб.", author, "", "", "", doc_title, org],
                ["Пров.", checker, "", "", "", "ГОСТ 2.104-2006 (Форма 2)", ""],
            ],
            col_widths_dxa=col_widths,
        )
    _add_blank_line(body)


def export_docx(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    include_checks_summary: bool = True,
    number_equations: bool | None = None,
    stamp_form: str | None = None,
) -> pathlib.Path:
    """Export an evaluated OpenMath `Worksheet` into a clean Word 2024 `.docx` with native OMML formulas."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    use_eq_numbers = (
        bool(worksheet.page_settings.include_title_page or stamp_form)
        if number_equations is None
        else bool(number_equations)
    )

    doc = etree.Element(f"{_W}document", nsmap=DOC_NSMAP)
    doc.set(f"{{{MC_NS}}}Ignorable", "w14")
    body = etree.SubElement(doc, f"{_W}body")

    if worksheet.page_settings.include_title_page:
        _append_gost_title_page(body, worksheet)

    # Document title
    if worksheet.title:
        tp = _make_p(body, jc="center", space_before=0, space_after=180, keep_next=True)
        _add_run(tp, worksheet.title, bold=True, size_pt=14.0)

    if worksheet.description:
        dp = _make_p(body, jc="both", space_before=0, space_after=160)
        _add_run(dp, worksheet.description, size_pt=12.0)

    media_files: dict[str, bytes] = {}
    doc_rels: list[tuple[str, str, str]] = [
        ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles", "styles.xml"),
        ("rId2", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings", "settings.xml"),
        ("rId3", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable", "fontTable.xml"),
    ]
    next_rid = 4
    fig_counter = 0
    tbl_counter = 0
    eq_counter = 0

    ordered_regions = worksheet.sorted_regions()
    hidden_areas = [
        r for r in ordered_regions if r.kind == "area" and (r.area_collapsed or r.area_hide_on_export)
    ]

    # GOST 2.104 vertical flow budget: Form 2 (55 mm on page 1) + Form 2a (15 mm on page 2+) + bottom margin
    ps_doc = worksheet.page_settings
    page_h_mm = 210.0 if ps_doc.orientation == "landscape" else 297.0
    top_m_mm = max(ps_doc.margin_top_mm, 15.0)
    cur_doc_page = 1
    used_y_mm = 16.0 if worksheet.title else 0.0
    if worksheet.description:
        used_y_mm += max(8.0, (len(worksheet.description) / 75.0) * 5.0)

    def _docx_page_usable_mm(pg: int) -> float:
        if ps_doc.gost_frame or stamp_form:
            stamp_h = 55.0 if pg <= 1 else 15.0
            bot = 5.0 + stamp_h + max(5.0, min(ps_doc.margin_bottom_mm, 15.0))
        else:
            bot = max(ps_doc.margin_bottom_mm, 15.0)
        return max(80.0, page_h_mm - top_m_mm - bot)

    def _hidden_in_area(r: Region) -> bool:
        if r.kind == "area":
            return False
        for a in hidden_areas:
            if a.page == r.page and a.y < r.y < a.y + (a.area_height_mm or 70.0):
                return True
        return False

    for region in ordered_regions:
        if _hidden_in_area(region):
            continue
        if region.kind == "area":
            p = _make_p(body, jc="left", space_before=140, space_after=60, keep_next=True)
            suffix = (
                " [свёрнуто]"
                if region.area_collapsed
                else (" [промежуточные вычисления скрыты]" if region.area_hide_on_export else "")
            )
            _add_run(p, f"{region.area_title or 'Область расчёта'}{suffix}", bold=True, size_pt=12.0)
            used_y_mm += 10.0
            continue
        if region.kind == "text":
            if region.text_style in ("title", "heading"):
                p = _make_p(body, jc="left", space_before=160, space_after=80, keep_next=True)
                _add_run(p, region.text, bold=True, size_pt=13.0 if region.text_style == "title" else 12.0)
                used_y_mm += 11.0
            else:
                p = _make_p(body, jc="both", space_before=40, space_after=100, first_line=708)
                _add_run(p, region.text, italic=(region.text_style == "note"), size_pt=12.0)
                used_y_mm += max(7.0, (len(region.text or "") / 75.0 + 1.0) * 5.0)

        elif region.kind == "math":
            val_raw = region.result.value if (region.result and region.result.ok) else None
            is_large_matrix = (
                isinstance(val_raw, list)
                and len(val_raw) > 12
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
                need_pb_mat = (ps_doc.gost_frame or bool(stamp_form)) and used_y_mm > 15.0 and (used_y_mm + 35.0 > _docx_page_usable_mm(cur_doc_page))
                if need_pb_mat:
                    cur_doc_page += 1
                    used_y_mm = 0.0
                cap_m = _make_p(
                    body,
                    jc="left",
                    space_before=120,
                    space_after=60,
                    keep_next=True,
                    page_break_before=need_pb_mat,
                )
                _add_run(cap_m, f"Матрица {lhs_name} ({len(mat_rows)}×{ncols}{u_sfx})", bold=True, size_pt=11.5)
                _add_table(body, ["№"] + [f"[{ci}]" for ci in range(ncols)], [[str(ri)] + r for ri, r in enumerate(mat_rows)])
                _add_blank_line(body)
                used_y_mm += 18.0 + len(mat_rows) * 6.5
                continue

            lhs_tex = region.latex or expr_to_latex(region.expression)
            full_tex = lhs_tex
            if region.result and region.result.ok:
                if region.operator == "symbolic" and region.result.symbolic_latex:
                    base = lhs_tex.split(r"\rightarrow")[0].strip()
                    full_tex = rf"{base} \rightarrow {region.result.symbolic_latex}"
                elif region.result.latex:
                    if region.result.substitution_latex and region.show_substitution:
                        full_tex = f"{lhs_tex} = {region.result.substitution_latex} = {region.result.latex}"
                    elif ":=" in region.expression and region.operator == "define":
                        full_tex = lhs_tex
                    else:
                        clean_lhs = lhs_tex.rstrip("= ")
                        full_tex = f"{clean_lhs} = {region.result.latex}"

            if use_eq_numbers:
                eq_counter += 1
                _add_numbered_equation(body, full_tex, eq_counter)
            else:
                p = _make_p(body, jc="center", space_before=80, space_after=100)
                p.append(latex_to_omml_para(full_tex))
            used_y_mm += 14.0 if ("\\frac" in full_tex or "/" in region.expression) else 10.5

            if region.result and not region.result.ok and region.result.error:
                ep = _make_p(body, jc="left", space_before=0, space_after=80)
                _add_run(ep, f"Error: {region.result.error}", italic=True, size_pt=10.5, color="8B0000")
                used_y_mm += 6.0

        elif region.kind == "table":
            tbl_counter += 1
            need_pb_tbl = (ps_doc.gost_frame or bool(stamp_form)) and used_y_mm > 15.0 and (used_y_mm + 35.0 > _docx_page_usable_mm(cur_doc_page))
            if need_pb_tbl:
                cur_doc_page += 1
                used_y_mm = 0.0
            cap = _make_p(
                body,
                jc="left",
                space_before=120,
                space_after=60,
                keep_next=True,
                page_break_before=need_pb_tbl,
            )
            title_t = f"Таблица {tbl_counter} — {region.table_name}" if region.table_name else f"Таблица {tbl_counter}"
            _add_run(cap, title_t, bold=True, size_pt=11.5)
            hdrs_with_units = [
                f"{h}, {region.column_units[i]}" if (i < len(region.column_units) and region.column_units[i]) else h
                for i, h in enumerate(region.headers)
            ]
            _add_table(body, hdrs_with_units, region.rows)
            _add_blank_line(body)
            used_y_mm += 18.0 + max(1, len(region.rows)) * 7.5

        elif region.kind == "solve":
            hp = _make_p(body, jc="left", space_before=120, space_after=60, keep_next=True)
            _add_run(hp, f"Блок решения (Solve Block — {region.solve_mode.upper()})", bold=True, size_pt=12.0)
            for c in region.constraints:
                cp = _make_p(body, jc="center", space_before=40, space_after=40)
                cp.append(latex_to_omml_para(expr_to_latex(c)))
            if region.result and region.result.ok and region.result.latex:
                rp = _make_p(body, jc="center", space_before=60, space_after=120)
                rp.append(latex_to_omml_para(region.result.latex))
            used_y_mm += 16.0 + max(1, len(region.constraints)) * 10.0

        elif region.kind == "program":
            hp = _make_p(body, jc="left", space_before=120, space_after=60, keep_next=True)
            lbl = f"Программный блок ({region.program_target})" if region.program_target else "Программный блок"
            _add_run(hp, lbl, bold=True, size_pt=12.0)
            code_lines = (region.program_code or "").splitlines()
            for line in code_lines:
                lp = _make_p(body, jc="left", space_before=0, space_after=20, line=240)
                _add_run(lp, line, font="Courier New", size_pt=10.0)
            if region.result and region.result.ok and region.result.latex:
                rp = _make_p(body, jc="center", space_before=60, space_after=120)
                tgt = f"{region.program_target} = " if region.program_target else ""
                rp.append(latex_to_omml_para(f"{tgt}{region.result.latex}"))
            used_y_mm += 16.0 + max(1, len(code_lines)) * 5.0

        elif region.kind == "plot":
            png_bytes = _render_plot_png(region)
            if png_bytes:
                fig_counter += 1
                rid = f"rId{next_rid}"
                next_rid += 1
                img_name = f"media/plot_{fig_counter}.png"
                media_files[f"word/{img_name}"] = png_bytes
                doc_rels.append(
                    (rid, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image", img_name)
                )
                svg_rid: str | None = None
                if region.result and region.result.plot_svg and "<svg" in region.result.plot_svg:
                    svg_rid = f"rId{next_rid}"
                    next_rid += 1
                    svg_name = f"media/plot_{fig_counter}.svg"
                    svg_text = region.result.plot_svg.strip()
                    if not svg_text.startswith("<?xml"):
                        svg_text = '<?xml version="1.0" encoding="UTF-8"?>\n' + svg_text
                    media_files[f"word/{svg_name}"] = svg_text.encode("utf-8")
                    doc_rels.append(
                        (svg_rid, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image", svg_name)
                    )
                plot_need_mm = 90.0
                need_pb = (ps_doc.gost_frame or bool(stamp_form)) and used_y_mm > 15.0 and (used_y_mm + plot_need_mm > _docx_page_usable_mm(cur_doc_page))
                if need_pb:
                    cur_doc_page += 1
                    used_y_mm = 0.0
                _add_image_paragraph(body, rid, fig_counter, page_break_before=need_pb, svg_rel_id=svg_rid)
                cap = _make_p(body, jc="center", space_before=40, space_after=80)
                cap_txt = f"Рисунок {fig_counter} — {region.plot_title}" if region.plot_title else f"Рисунок {fig_counter}"
                _add_run(cap, cap_txt, size_pt=11.0)
                _add_blank_line(body)
                used_y_mm += plot_need_mm
        if used_y_mm > _docx_page_usable_mm(cur_doc_page):
            cur_doc_page += 1
            used_y_mm = used_y_mm - _docx_page_usable_mm(cur_doc_page - 1)

    if include_checks_summary:
        tbl_counter = _append_gost_checks_summary(body, worksheet, tbl_counter)

    if stamp_form:
        _append_gost_2104_stamp(body, worksheet, stamp_form=stamp_form)

    # Section properties (A4 + repeatable GOST 2.104 headers/footers/pgBorders + explicit cols space=720)
    ps = worksheet.page_settings
    has_gost_chrome = bool(ps.gost_frame or stamp_form)
    extra_parts: dict[str, bytes] = {}
    extra_ct_overrides: list[tuple[str, str]] = []

    sect = etree.SubElement(body, f"{_W}sectPr")
    if has_gost_chrome:
        hdr_def_rid = f"rId{next_rid}"
        next_rid += 1
        hdr_first_rid = f"rId{next_rid}"
        next_rid += 1
        ftr_def_rid = f"rId{next_rid}"
        next_rid += 1
        ftr_first_rid = f"rId{next_rid}"
        next_rid += 1

        extra_parts["word/header1.xml"] = _build_gost_header_xml(worksheet, is_first=False)
        extra_parts["word/header2.xml"] = _build_gost_header_xml(worksheet, is_first=True)
        extra_parts["word/footer1.xml"] = _build_gost_footer_xml(worksheet, stamp_form="form2a")
        first_form = str(stamp_form).lower() if stamp_form else "form2"
        extra_parts["word/footer2.xml"] = _build_gost_footer_xml(worksheet, stamp_form=first_form)

        doc_rels.extend(
            [
                (hdr_def_rid, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header", "header1.xml"),
                (hdr_first_rid, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header", "header2.xml"),
                (ftr_def_rid, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer", "footer1.xml"),
                (ftr_first_rid, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer", "footer2.xml"),
            ]
        )
        extra_ct_overrides.extend(
            [
                ("/word/header1.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"),
                ("/word/header2.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"),
                ("/word/footer1.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"),
                ("/word/footer2.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"),
            ]
        )

        # Strict ECMA-376 CT_SectPr order: headerReference / footerReference BEFORE pgSz / pgMar / pgBorders / cols / titlePg
        hr_def = etree.SubElement(sect, f"{_W}headerReference")
        hr_def.set(f"{_W}type", "default")
        hr_def.set(f"{{{R_NS}}}id", hdr_def_rid)
        hr_first = etree.SubElement(sect, f"{_W}headerReference")
        hr_first.set(f"{_W}type", "first")
        hr_first.set(f"{{{R_NS}}}id", hdr_first_rid)
        fr_def = etree.SubElement(sect, f"{_W}footerReference")
        fr_def.set(f"{_W}type", "default")
        fr_def.set(f"{{{R_NS}}}id", ftr_def_rid)
        fr_first = etree.SubElement(sect, f"{_W}footerReference")
        fr_first.set(f"{_W}type", "first")
        fr_first.set(f"{{{R_NS}}}id", ftr_first_rid)

    pgsz = etree.SubElement(sect, f"{_W}pgSz")
    if ps.orientation == "landscape":
        pgsz.set(f"{_W}w", "16838")
        pgsz.set(f"{_W}h", "11906")
        pgsz.set(f"{_W}orient", "landscape")
    else:
        pgsz.set(f"{_W}w", "11906")
        pgsz.set(f"{_W}h", "16838")

    # GOST 2.104-2006 exact frame geometry matching PDF profile:
    # Frame border at left=20 mm, right=5 mm, top=5 mm, bottom=5 mm, line width=0.7 mm (sz=16 -> 2.0 pt = 0.706 mm).
    # Because ECMA-376 caps pgBorders/@space at 31 pt (10.94 mm), we use offsetFrom="text" with 14 pt (4.94 mm)
    # border-to-text offset and margins (left=25 mm, right=10 mm, top=10 mm, bottom=10 mm) so
    # pageMargin - borderSpace = exactly 20 mm (left) and 5 mm (top/right/bottom) in Word 365 & LibreOffice!
    pgmar = etree.SubElement(sect, f"{_W}pgMar")
    if has_gost_chrome:
        pgmar.set(f"{_W}top", str(int(round(max(ps.margin_top_mm, 10.0) * 56.692913))))
        pgmar.set(f"{_W}right", str(int(round(max(ps.margin_right_mm, 10.0) * 56.692913))))
        pgmar.set(f"{_W}bottom", str(int(round(max(ps.margin_bottom_mm, 10.0) * 56.692913))))
        pgmar.set(f"{_W}left", str(int(round(max(ps.margin_left_mm, 25.0) * 56.692913))))
        pgmar.set(f"{_W}header", "284")  # 5.0 mm from page top
        pgmar.set(f"{_W}footer", "284")  # 5.0 mm from page bottom (stamp sits flush on bottom 5 mm frame)
    else:
        pgmar.set(f"{_W}top", str(int(ps.margin_top_mm * 56.7)))
        pgmar.set(f"{_W}right", str(int(ps.margin_right_mm * 56.7)))
        pgmar.set(f"{_W}bottom", str(int(ps.margin_bottom_mm * 56.7)))
        pgmar.set(f"{_W}left", str(int(ps.margin_left_mm * 56.7)))
        pgmar.set(f"{_W}header", "708")
        pgmar.set(f"{_W}footer", "708")
    pgmar.set(f"{_W}gutter", "0")

    if has_gost_chrome:
        pg_borders = etree.SubElement(sect, f"{_W}pgBorders")
        pg_borders.set(f"{_W}offsetFrom", "text")
        pg_borders.set(f"{_W}zOrder", "front")
        for side in ("top", "left", "bottom", "right"):
            b_el = etree.SubElement(pg_borders, f"{_W}{side}")
            b_el.set(f"{_W}val", "single")
            b_el.set(f"{_W}sz", "16")  # 16 eighth-pt = 2.0 pt ≈ 0.706 mm (GOST 2.104 0.7 mm primary line)
            b_el.set(f"{_W}space", "14")  # 14 pt ≈ 4.94 mm from text -> 25-5=20 mm left, 10-5=5 mm top/right/bottom
            b_el.set(f"{_W}color", "000000")

    cols = etree.SubElement(sect, f"{_W}cols")
    cols.set(f"{_W}space", "720")

    if has_gost_chrome:
        etree.SubElement(sect, f"{_W}titlePg")

    # Package parts
    ct_root = etree.Element(f"{{{CT_NS}}}Types", nsmap={None: CT_NS})
    ct_defaults = [
        ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
        ("xml", "application/xml"),
        ("png", "image/png"),
    ]
    if any(k.endswith(".svg") for k in media_files):
        ct_defaults.append(("svg", "image/svg+xml"))
    for ext, ctype in ct_defaults:
        d = etree.SubElement(ct_root, f"{{{CT_NS}}}Default")
        d.set("Extension", ext)
        d.set("ContentType", ctype)
    for part, ctype in [
        ("/word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"),
        ("/word/styles.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"),
        ("/word/settings.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"),
        ("/word/fontTable.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"),
        ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        ("/docProps/app.xml", "application/vnd.openxmlformats-officedocument.extended-properties+xml"),
        *extra_ct_overrides,
    ]:
        ov = etree.SubElement(ct_root, f"{{{CT_NS}}}Override")
        ov.set("PartName", part)
        ov.set("ContentType", ctype)

    pkg_rels = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})
    for rid, rtype, tgt in [
        ("rId1", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "word/document.xml"),
        ("rId2", "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties", "docProps/core.xml"),
        ("rId3", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties", "docProps/app.xml"),
    ]:
        rel = etree.SubElement(pkg_rels, f"{{{REL_NS}}}Relationship")
        rel.set("Id", rid)
        rel.set("Type", rtype)
        rel.set("Target", tgt)

    d_rels = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})
    for rid, rtype, tgt in doc_rels:
        rel = etree.SubElement(d_rels, f"{{{REL_NS}}}Relationship")
        rel.set("Id", rid)
        rel.set("Type", rtype)
        rel.set("Target", tgt)

    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _xml_standalone(ct_root))
        zf.writestr("_rels/.rels", _xml_standalone(pkg_rels))
        zf.writestr("docProps/core.xml", _build_core_xml(worksheet))
        zf.writestr("docProps/app.xml", _build_app_xml())
        zf.writestr("word/document.xml", _xml_standalone(doc))
        zf.writestr("word/_rels/document.xml.rels", _xml_standalone(d_rels))
        zf.writestr("word/styles.xml", _build_styles_xml())
        zf.writestr("word/settings.xml", _build_settings_xml())
        zf.writestr("word/fontTable.xml", _build_font_table_xml())
        for epath, ebytes in extra_parts.items():
            zf.writestr(epath, ebytes)
        for mpath, mbytes in media_files.items():
            zf.writestr(mpath, mbytes)

    return dst

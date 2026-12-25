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
import zipfile
from typing import Any

from lxml import etree
from PIL import Image, ImageDraw, ImageFont

from openmath.engine.latex_parser import expr_to_latex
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
    first_line: int = 0,
) -> etree._Element:
    """Create <w:p> with strict ECMA-376 CT_PPr order: keepNext -> spacing -> ind -> jc."""
    p = etree.SubElement(body, f"{_W}p")
    ppr = etree.SubElement(p, f"{_W}pPr")
    if keep_next:
        etree.SubElement(ppr, f"{_W}keepNext")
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


def _add_table(body: etree._Element, headers: list[str], rows: list[list[Any]]) -> None:
    """Add a classic white-background table with thin black borders (no gray fills)."""
    ncols = max(len(headers), max((len(r) for r in rows), default=1))
    col_w = int(9350 / max(ncols, 1))

    tbl = etree.SubElement(body, f"{_W}tbl")
    tblpr = etree.SubElement(tbl, f"{_W}tblPr")
    tblw = etree.SubElement(tblpr, f"{_W}tblW")
    tblw.set(f"{_W}w", str(col_w * ncols))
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

    cell_mar = etree.SubElement(tblpr, f"{_W}tblCellMar")
    for side, val in (("top", "60"), ("left", "100"), ("bottom", "60"), ("right", "100")):
        m = etree.SubElement(cell_mar, f"{_W}{side}")
        m.set(f"{_W}w", val)
        m.set(f"{_W}type", "dxa")

    grid = etree.SubElement(tbl, f"{_W}tblGrid")
    for _ in range(ncols):
        gc = etree.SubElement(grid, f"{_W}gridCol")
        gc.set(f"{_W}w", str(col_w))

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
            tcw.set(f"{_W}w", str(col_w))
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


def _render_plot_png(region: Region) -> bytes | None:
    """Render a high-resolution crisp PNG chart (2D XY, Contour, or 3D Surface) via Pillow."""
    if not region.result:
        return None

    # Contour / 3D Surface rendering from plot_grid
    if region.result.plot_grid:
        g = region.result.plot_grid
        xs = g.get("x") or []
        ys = g.get("y") or []
        z_mat = g.get("z") or []
        finite_z = [z for row in z_mat for z in row if isinstance(z, (int, float)) and math.isfinite(z)]
        if not xs or not ys or not finite_z:
            return None
        w, h = 1120, 640
        img = Image.new("RGB", (w, h), "white")
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("arial.ttf", 20)
            font_sm = ImageFont.truetype("arial.ttf", 16)
        except Exception:
            font = ImageFont.load_default()
            font_sm = font

        zmin, zmax = min(finite_z), max(finite_z)
        zspan = max(zmax - zmin, 1e-12)
        if region.plot_title:
            draw.text((w // 2 - len(region.plot_title) * 5, 14), region.plot_title, fill=(0, 0, 0), font=font)

        if g.get("type") == "surface3d":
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
        return None
    series = region.result.plot_series
    all_x = [v for s in series for v in s.get("x", []) if math.isfinite(v)]
    all_y = [v for s in series for v in s.get("y", []) if math.isfinite(v)]
    if not all_x or not all_y:
        return None

    w, h = 1120, 600
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    pad_l, pad_r, pad_t, pad_b = 115, 40, 60, 85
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
        ypad = (ymax - ymin) * 0.06
        ymin = max(0.0, ymin - ypad) if ymin >= 0 else (ymin - ypad)
        ymax += ypad

    def sx(xv: float) -> float:
        return pad_l + (xv - xmin) / (xmax - xmin) * pw

    def sy(yv: float) -> float:
        return pad_t + ph - (yv - ymin) / (ymax - ymin) * ph

    try:
        font = ImageFont.truetype("arial.ttf", 20)
        font_sm = ImageFont.truetype("arial.ttf", 17)
    except Exception:
        font = ImageFont.load_default()
        font_sm = font

    # Grid
    for i in range(6):
        fx = xmin + (xmax - xmin) * i / 5
        xp = sx(fx)
        draw.line([(xp, pad_t), (xp, pad_t + ph)], fill=(220, 220, 220), width=1)
        draw.text((xp - 18, pad_t + ph + 10), f"{fx:.3g}", fill=(0, 0, 0), font=font_sm)
    for i in range(5):
        fy = ymin + (ymax - ymin) * i / 4
        yp = sy(fy)
        draw.line([(pad_l, yp), (pad_l + pw, yp)], fill=(220, 220, 220), width=1)
        draw.text((14, yp - 10), f"{fy:.3g}", fill=(0, 0, 0), font=font_sm)

    # Frame
    draw.rectangle([pad_l, pad_t, pad_l + pw, pad_t + ph], outline=(0, 0, 0), width=2)

    palette = [(17, 17, 17), (27, 79, 114), (142, 27, 27), (30, 107, 58)]
    for idx, s in enumerate(series):
        pts = [(sx(xv), sy(yv)) for xv, yv in zip(s.get("x", []), s.get("y", [])) if math.isfinite(xv) and math.isfinite(yv)]
        if len(pts) >= 2:
            draw.line(pts, fill=palette[idx % len(palette)], width=3)

    if region.plot_title:
        draw.text((pad_l + pw // 2 - len(region.plot_title) * 5, 16), region.plot_title, fill=(0, 0, 0), font=font)
    draw.text((pad_l + pw // 2 - 20, h - 38), region.x_label or "x", fill=(0, 0, 0), font=font_sm)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _add_image_paragraph(body: etree._Element, rel_id: str, doc_pr_id: int, width_cm: float = 14.5, height_cm: float = 7.8) -> None:
    cx = int(width_cm * 360000)
    cy = int(height_cm * 360000)
    p = _make_p(body, jc="center", space_before=120, space_after=60, keep_next=True)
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


def export_docx(worksheet: Worksheet, out_path: str | pathlib.Path) -> pathlib.Path:
    """Export an evaluated OpenMath `Worksheet` into a clean Word 2024 `.docx` with native OMML formulas."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    doc = etree.Element(f"{_W}document", nsmap=DOC_NSMAP)
    doc.set(f"{{{MC_NS}}}Ignorable", "w14")
    body = etree.SubElement(doc, f"{_W}body")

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
            p = _make_p(body, jc="left", space_before=140, space_after=60, keep_next=True)
            suffix = " [свёрнуто]" if region.area_collapsed else ""
            _add_run(p, f"{region.area_title or 'Область расчёта'}{suffix}", bold=True, size_pt=12.0)
            continue
        if region.kind == "text":
            if region.text_style in ("title", "heading"):
                p = _make_p(body, jc="left", space_before=160, space_after=80, keep_next=True)
                _add_run(p, region.text, bold=True, size_pt=13.0 if region.text_style == "title" else 12.0)
            else:
                p = _make_p(body, jc="both", space_before=40, space_after=100, first_line=708)
                _add_run(p, region.text, italic=(region.text_style == "note"), size_pt=12.0)

        elif region.kind == "math":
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

            p = _make_p(body, jc="center", space_before=80, space_after=100)
            p.append(latex_to_omml_para(full_tex))

            if region.result and not region.result.ok and region.result.error:
                ep = _make_p(body, jc="left", space_before=0, space_after=80)
                _add_run(ep, f"Error: {region.result.error}", italic=True, size_pt=10.5, color="8B0000")

        elif region.kind == "table":
            tbl_counter += 1
            cap = _make_p(body, jc="left", space_before=120, space_after=60, keep_next=True)
            title_t = f"Таблица {tbl_counter} — {region.table_name}" if region.table_name else f"Таблица {tbl_counter}"
            _add_run(cap, title_t, bold=True, size_pt=11.5)
            hdrs_with_units = [
                f"{h}, {region.column_units[i]}" if (i < len(region.column_units) and region.column_units[i]) else h
                for i, h in enumerate(region.headers)
            ]
            _add_table(body, hdrs_with_units, region.rows)
            _add_blank_line(body)

        elif region.kind == "solve":
            hp = _make_p(body, jc="left", space_before=120, space_after=60, keep_next=True)
            _add_run(hp, f"Блок решения (Solve Block — {region.solve_mode.upper()})", bold=True, size_pt=12.0)
            for c in region.constraints:
                cp = _make_p(body, jc="center", space_before=40, space_after=40)
                cp.append(latex_to_omml_para(expr_to_latex(c)))
            if region.result and region.result.ok and region.result.latex:
                rp = _make_p(body, jc="center", space_before=60, space_after=120)
                rp.append(latex_to_omml_para(region.result.latex))

        elif region.kind == "program":
            hp = _make_p(body, jc="left", space_before=120, space_after=60, keep_next=True)
            lbl = f"Программный блок ({region.program_target})" if region.program_target else "Программный блок"
            _add_run(hp, lbl, bold=True, size_pt=12.0)
            for line in (region.program_code or "").splitlines():
                lp = _make_p(body, jc="left", space_before=0, space_after=20, line=240)
                _add_run(lp, line, font="Courier New", size_pt=10.0)
            if region.result and region.result.ok and region.result.latex:
                rp = _make_p(body, jc="center", space_before=60, space_after=120)
                tgt = f"{region.program_target} = " if region.program_target else ""
                rp.append(latex_to_omml_para(f"{tgt}{region.result.latex}"))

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
                _add_image_paragraph(body, rid, fig_counter)
                cap = _make_p(body, jc="center", space_before=40, space_after=80)
                cap_txt = f"Рисунок {fig_counter} — {region.plot_title}" if region.plot_title else f"Рисунок {fig_counter}"
                _add_run(cap, cap_txt, size_pt=11.0)
                _add_blank_line(body)

    # Section properties (A4 + explicit cols space=720 for Word 365 compatibility)
    ps = worksheet.page_settings
    sect = etree.SubElement(body, f"{_W}sectPr")
    pgsz = etree.SubElement(sect, f"{_W}pgSz")
    if ps.orientation == "landscape":
        pgsz.set(f"{_W}w", "16838")
        pgsz.set(f"{_W}h", "11906")
        pgsz.set(f"{_W}orient", "landscape")
    else:
        pgsz.set(f"{_W}w", "11906")
        pgsz.set(f"{_W}h", "16838")

    pgmar = etree.SubElement(sect, f"{_W}pgMar")
    pgmar.set(f"{_W}top", str(int(ps.margin_top_mm * 56.7)))
    pgmar.set(f"{_W}right", str(int(ps.margin_right_mm * 56.7)))
    pgmar.set(f"{_W}bottom", str(int(ps.margin_bottom_mm * 56.7)))
    pgmar.set(f"{_W}left", str(int(ps.margin_left_mm * 56.7)))
    pgmar.set(f"{_W}header", "708")
    pgmar.set(f"{_W}footer", "708")
    pgmar.set(f"{_W}gutter", "0")

    cols = etree.SubElement(sect, f"{_W}cols")
    cols.set(f"{_W}space", "720")

    # Package parts
    ct_root = etree.Element(f"{{{CT_NS}}}Types", nsmap={None: CT_NS})
    for ext, ctype in [
        ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
        ("xml", "application/xml"),
        ("png", "image/png"),
    ]:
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
        for mpath, mbytes in media_files.items():
            zf.writestr(mpath, mbytes)

    return dst

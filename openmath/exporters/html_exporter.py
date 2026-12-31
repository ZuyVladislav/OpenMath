"""Standalone offline HTML (.html) engineering report exporter for OpenMath.

Produces a self-contained A4/GOST classic black-and-white business HTML document:
- Zero external CDN links, zero JavaScript required, works 100% offline in any browser
- Native Presentation MathML (`<math>`) rendered from LaTeX via `latex2mathml`
- Inline crisp vector `<svg>` plots
- Strict classic monochrome business styling (white background, black text, thin black borders)
- Clean `@media print` A4 page setup and optional GOST 2.104 title block
"""

from __future__ import annotations

import html
import pathlib
import re

import latex2mathml.converter

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.latex_parser import expr_to_latex
from openmath.exporters.latex_exporter import _format_math_equation_latex
from openmath.models import Region, Worksheet
from openmath.units import unit_to_latex

def _sanitize_inline_svg(svg_raw: str) -> str:
    """Strip executable tags, DOCTYPE/ENTITY declarations, and event handlers from inline SVG."""
    s = svg_raw or ""
    s = re.sub(r"<!DOCTYPE[^>]*>", "", s, flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"<!ENTITY[^>]*>", "", s, flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"<script[\s\S]*?>[\s\S]*?</script>", "", s, flags=re.IGNORECASE)
    s = re.sub(r"<foreignObject[\s\S]*?>[\s\S]*?</foreignObject>", "", s, flags=re.IGNORECASE)
    s = re.sub(r"<iframe[\s\S]*?>[\s\S]*?</iframe>", "", s, flags=re.IGNORECASE)
    s = re.sub(r"""\son[a-z0-9_-]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", "", s, flags=re.IGNORECASE)
    s = re.sub(r"javascript\s*:", "", s, flags=re.IGNORECASE)
    return s


_CLASSIC_CSS = """
@page { size: A4 portrait; margin: 15mm 10mm 15mm 20mm; }
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: #ffffff;
  color: #000000;
  font-family: "Times New Roman", "Liberation Serif", Georgia, serif;
  font-size: 12pt;
  line-height: 1.45;
}
.om-sheet {
  max-width: 210mm;
  margin: 12mm auto;
  padding: 15mm 12mm 15mm 20mm;
  background: #ffffff;
  border: 1px solid #000000;
}
.om-sheet.gost-frame {
  border: 2px solid #000000;
}
.om-header {
  border-bottom: 1px solid #000000;
  padding-bottom: 8px;
  margin-bottom: 14px;
}
.om-header h1 {
  margin: 0 0 4px 0;
  font-size: 15pt;
  font-weight: 700;
  color: #000000;
}
.om-meta {
  font-size: 10pt;
  color: #000000;
}
.om-desc {
  margin: 0 0 12px 0;
  font-size: 11pt;
}
h2.om-heading {
  font-size: 13pt;
  font-weight: 700;
  margin: 16px 0 8px 0;
  page-break-after: avoid;
}
p.om-body { margin: 6px 0; }
p.om-note { margin: 6px 0; font-style: italic; }
.om-math-block {
  margin: 8px 0 10px 0;
  padding: 4px 0;
  overflow-x: auto;
  page-break-inside: avoid;
}
.om-math-block math {
  font-size: 12pt;
}
.om-error {
  border: 1px solid #000000;
  padding: 4px 8px;
  font-family: "Courier New", monospace;
  font-size: 10pt;
}
table.om-table {
  width: 100%;
  border-collapse: collapse;
  margin: 10px 0 14px 0;
  font-size: 10.5pt;
  page-break-inside: avoid;
}
table.om-table caption {
  text-align: left;
  font-weight: 700;
  margin-bottom: 4px;
}
table.om-table th, table.om-table td {
  border: 1px solid #000000;
  padding: 4px 8px;
  background: #ffffff;
  color: #000000;
  text-align: left;
}
table.om-table th {
  font-weight: 700;
  text-align: center;
}
.om-figure {
  margin: 12px 0 14px 0;
  text-align: center;
  page-break-inside: avoid;
}
.om-figure svg {
  max-width: 100%;
  height: auto;
  border: 1px solid #000000;
}
.om-figcaption {
  margin-top: 4px;
  font-size: 10.5pt;
  font-style: italic;
}
.om-program {
  margin: 8px 0 12px 0;
  border: 1px solid #000000;
  padding: 8px 10px;
  background: #ffffff;
  font-family: "Consolas", "Courier New", monospace;
  font-size: 10pt;
  white-space: pre-wrap;
  page-break-inside: avoid;
}
.om-gost-stamp {
  width: 100%;
  border-collapse: collapse;
  margin-top: 18px;
  font-size: 9.5pt;
  page-break-inside: avoid;
}
.om-gost-stamp td {
  border: 1px solid #000000;
  padding: 3px 6px;
}
@media print {
  .om-sheet {
    margin: 0;
    border: none;
    padding: 0;
    max-width: none;
  }
  .om-sheet.gost-frame {
    border: 2px solid #000000;
    padding: 8mm;
  }
}
"""


def _latex_to_mathml_safe(latex_str: str) -> str:
    """Convert LaTeX to native HTML5 Presentation MathML with safe fallback."""
    src = (latex_str or "").strip()
    if not src:
        return ""
    try:
        mml = latex2mathml.converter.convert(src)
        return mml.replace('<math xmlns="http://www.w3.org/1998/Math/MathML"', '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block"', 1)
    except Exception:
        return f"<code>{html.escape(src)}</code>"


def _render_table_html(region: Region) -> str:
    headers = region.headers or []
    rows = region.rows or []
    ncols = max(len(headers), max((len(r) for r in rows), default=0))
    if ncols == 0:
        return ""
    parts = ['<table class="om-table">']
    if region.table_name:
        parts.append(f"<caption>{html.escape(region.table_name)}</caption>")
    if headers:
        parts.append("<thead><tr>")
        for idx in range(ncols):
            h = headers[idx] if idx < len(headers) else ""
            u = region.column_units[idx] if idx < len(region.column_units) else ""
            lbl = f"{h} [{u}]" if u else h
            parts.append(f"<th>{html.escape(lbl)}</th>")
        parts.append("</tr></thead>")
    parts.append("<tbody>")
    for row in rows:
        parts.append("<tr>")
        for idx in range(ncols):
            cell = str(row[idx] if idx < len(row) else "")
            parts.append(f"<td>{html.escape(cell)}</td>")
        parts.append("</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def _render_integrity_stamp_html(ws: Worksheet) -> str:
    """Render a strict monochrome SHA-256 verification stamp with pure vector SVG barcode."""
    from openmath.signoff import build_integrity_stamp_summary, sha256_barcode_bits

    info = build_integrity_stamp_summary(ws)
    digest = info["combined_sha256"]
    bits = sha256_barcode_bits(digest, max_bytes=14)
    bar_w = 1.6
    svg_w = round(len(bits) * bar_w + 8.0, 2)
    svg_h = 34
    rects = "".join(
        f'<rect x="{4.0 + i * bar_w:.2f}" y="2" width="{bar_w:.2f}" height="28" fill="#111"/>'
        for i, bit in enumerate(bits)
        if bit
    )
    barcode_svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" '
        f'viewBox="0 0 {svg_w} {svg_h}" role="img" aria-label="SHA-256 barcode">'
        f'<rect x="0" y="0" width="{svg_w}" height="{svg_h}" fill="#fff"/>{rects}</svg>'
    )
    chk_txt = (
        f"{'PASS' if info['checks_ok'] else 'FAIL'} ({info['checks_passed']}/{info['checks_total']})"
        if info["checks_total"] > 0
        else "нет проверок"
    )
    author_line = f" | Автор: {html.escape(info['author'])}" if info["author"] else ""
    return (
        '<section class="om-integrity-stamp" style="margin-top:20px;border:1px solid #111;padding:10px 12px;'
        'background:#fff;color:#111;font-size:11px;display:flex;justify-content:space-between;align-items:center;gap:12px;">'
        '<div>'
        '<div style="font-weight:700;letter-spacing:0.3px;margin-bottom:4px;">'
        'ШТАМП ПОДЛИННОСТИ И ВЕРИФИКАЦИИ РАСЧЁТА (SHA-256)</div>'
        f'<div style="font-family:monospace;font-size:10px;">SHA-256: {html.escape(digest)}</div>'
        f'<div>Проверки (Design Checks): <strong>{html.escape(chk_txt)}</strong> | '
        f'Аудит качества: <strong>Grade {html.escape(str(info["audit_grade"]))} ({info["audit_score"]}/100)</strong></div>'
        f'<div>Сформировано: {html.escape(info["signed_at_utc"])}{author_line}</div>'
        '</div>'
        f'<div style="flex-shrink:0;text-align:right;">{barcode_svg}'
        f'<div style="font-family:monospace;font-size:9px;margin-top:2px;">{html.escape(digest[:16].upper())}</div>'
        '</div>'
        '</section>'
    )


def worksheet_to_html(
    worksheet: Worksheet,
    *,
    auto_evaluate: bool = True,
    signed: bool = False,
) -> str:
    """Render an OpenMath Worksheet as a 100% standalone offline HTML5 + MathML + SVG report."""
    ws = evaluate_worksheet(worksheet) if auto_evaluate else worksheet
    title = ws.title or "OpenMath Engineering Report"
    frame_cls = "om-sheet gost-frame" if ws.page_settings.gost_frame else "om-sheet"

    body_parts: list[str] = [f'<main class="{frame_cls}">']
    body_parts.append('<header class="om-header">')
    body_parts.append(f"<h1>{html.escape(title)}</h1>")

    meta_items: list[str] = []
    if ws.author:
        meta_items.append(f"Автор: {html.escape(ws.author)}")
    if ws.page_settings.gost_stamp.document_code:
        meta_items.append(f"Обозначение: {html.escape(ws.page_settings.gost_stamp.document_code)}")
    if ws.page_settings.header_text:
        meta_items.append(html.escape(ws.page_settings.header_text))
    if meta_items:
        body_parts.append(f'<div class="om-meta">{" | ".join(meta_items)}</div>')
    body_parts.append("</header>")

    if ws.description:
        body_parts.append(f'<p class="om-desc">{html.escape(ws.description)}</p>')

    ordered_regions = ws.sorted_regions()
    hidden_areas = [
        r for r in ordered_regions if r.kind == "area" and (r.area_collapsed or r.area_hide_on_export)
    ]

    def _hidden_in_area(r: Region) -> bool:
        if r.kind == "area":
            return False
        return any(a.page == r.page and a.y < r.y < a.y + (a.area_height_mm or 70.0) for a in hidden_areas)

    fig_idx = 0
    for region in ordered_regions:
        if _hidden_in_area(region):
            continue
        if region.kind == "text":
            txt = (region.text or "").strip()
            if not txt:
                continue
            if region.text_style in ("title", "heading"):
                body_parts.append(f'<h2 class="om-heading">{html.escape(txt)}</h2>')
            elif region.text_style == "note":
                body_parts.append(f'<p class="om-note">{html.escape(txt)}</p>')
            else:
                body_parts.append(f'<p class="om-body">{html.escape(txt)}</p>')

        elif region.kind == "math":
            if region.result and not region.result.ok:
                body_parts.append(
                    f'<div class="om-error">{html.escape(region.expression)} — {html.escape(region.result.error or "Error")}</div>'
                )
            else:
                eq = _format_math_equation_latex(region)
                if eq:
                    body_parts.append(f'<div class="om-math-block">{_latex_to_mathml_safe(eq)}</div>')

        elif region.kind == "table":
            tbl = _render_table_html(region)
            if tbl:
                body_parts.append(tbl)

        elif region.kind == "solve":
            body_parts.append(f'<h2 class="om-heading">Solve Block ({html.escape(region.solve_mode.upper())})</h2>')
            for c in region.constraints:
                body_parts.append(f'<div class="om-math-block">{_latex_to_mathml_safe(expr_to_latex(c))}</div>')
            if region.result and region.result.ok and region.result.solved_variables:
                for k, info in region.result.solved_variables.items():
                    u_tex = unit_to_latex(str(info.get("unit") or ""))
                    disp = str(info.get("display") or info.get("value") or "")
                    val_s = rf"{disp}\,{u_tex}" if u_tex else disp
                    eq = rf"{expr_to_latex(k)} = {val_s}"
                    body_parts.append(f'<div class="om-math-block">{_latex_to_mathml_safe(eq)}</div>')

        elif region.kind == "program":
            tgt = region.program_target or "program"
            body_parts.append(f'<pre class="om-program">{html.escape(region.program_code or "")}</pre>')
            if region.result and region.result.ok and region.result.display_value:
                u_tex = unit_to_latex(region.result.unit) if region.result.unit else ""
                val_s = rf"{region.result.display_value}\,{u_tex}" if u_tex else region.result.display_value
                eq = rf"{expr_to_latex(tgt)} = {val_s}"
                body_parts.append(f'<div class="om-math-block">{_latex_to_mathml_safe(eq)}</div>')

        elif region.kind == "plot":
            fig_idx += 1
            caption = region.plot_title or f"Рисунок {fig_idx}"
            svg_data = _sanitize_inline_svg(region.result.plot_svg) if (region.result and region.result.plot_svg) else ""
            if svg_data:
                body_parts.append(
                    f'<figure class="om-figure">{svg_data}'
                    f'<figcaption class="om-figcaption">Рисунок {fig_idx} — {html.escape(caption)}</figcaption>'
                    f"</figure>"
                )
            else:
                body_parts.append(f'<p class="om-note">[График: {html.escape(caption)}]</p>')

        elif region.kind == "area":
            suffix = (
                " [свёрнуто]"
                if region.area_collapsed
                else (" [промежуточные вычисления скрыты]" if region.area_hide_on_export else "")
            )
            body_parts.append(
                f'<h2 class="om-heading">{html.escape((region.area_title or "Область расчёта") + suffix)}</h2>'
            )

    if ws.page_settings.gost_frame:
        st = ws.page_settings.gost_stamp
        body_parts.append(
            '<table class="om-gost-stamp"><tbody>'
            f"<tr><td><strong>Разраб.</strong></td><td>{html.escape(st.author or ws.author)}</td>"
            f'<td rowspan="2" style="text-align:center;"><strong>{html.escape(st.document_code or "ОМ-01")}</strong></td>'
            f"<td><strong>Лист</strong> {st.sheet_number}</td></tr>"
            f"<tr><td><strong>Пров.</strong></td><td>{html.escape(st.checker)}</td>"
            f"<td><strong>Листов</strong> {st.sheets_total}</td></tr>"
            f'<tr><td colspan="2">{html.escape(st.organization)}</td>'
            f'<td colspan="2"><strong>{html.escape(st.title or title)}</strong></td></tr>'
            "</tbody></table>"
        )

    if signed:
        body_parts.append(_render_integrity_stamp_html(ws))

    body_parts.append("</main>")

    return (
        "<!DOCTYPE html>\n"
        '<html lang="ru">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        f"  <title>{html.escape(title)}</title>\n"
        f"  <style>{_CLASSIC_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        + "\n".join(body_parts)
        + "\n</body>\n</html>\n"
    )


def export_html(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    auto_evaluate: bool = True,
    signed: bool = False,
) -> pathlib.Path:
    """Export an OpenMath Worksheet to a standalone offline `.html` file."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    html_text = worksheet_to_html(worksheet, auto_evaluate=auto_evaluate, signed=signed)
    dst.write_text(html_text, encoding="utf-8", newline="\n")
    return dst

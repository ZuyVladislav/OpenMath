"""Semantic engineering revision diff for OpenMath (.omath.json / .mcdx) worksheets.

Compares two revisions of a calculation sheet by stable region identity (`alias`, variable name,
or region `id`), computes physical unit-aware numeric deltas (`delta_abs`, `delta_pct`), classifies
semantic status changes, and renders JSON, Markdown, and monochrome business HTML diff reports.
"""

from __future__ import annotations

import hashlib
import html
import math
import pathlib
from typing import Any, Literal

from pydantic import BaseModel, Field

from openmath.batch import load_template
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.units import format_unit_short, make_quantity, parse_unit

DiffStatus = Literal[
    "unchanged",
    "value_changed",
    "formula_changed",
    "unit_changed",
    "added",
    "removed",
    "error_introduced",
    "error_fixed",
]


class RegionDiffItem(BaseModel):
    """Semantic comparison record for a single matched/added/removed calculation region."""

    key: str
    label: str
    region_id_old: str = ""
    region_id_new: str = ""
    kind: str = "math"
    alias: str = ""
    status: DiffStatus = "unchanged"
    old_expression: str = ""
    new_expression: str = ""
    old_value: Any = None
    new_value: Any = None
    old_display: str = ""
    new_display: str = ""
    old_unit: str = ""
    new_unit: str = ""
    delta_abs: float | None = None
    delta_pct: float | None = None
    old_error: str | None = None
    new_error: str | None = None


class WorksheetDiffReport(BaseModel):
    """Structured semantic diff report between two worksheet revisions."""

    old_title: str = ""
    new_title: str = ""
    old_source: str = ""
    new_source: str = ""
    old_sha256: str = ""
    new_sha256: str = ""
    total_items: int = 0
    changed_count: int = 0
    summary: dict[str, int] = Field(default_factory=dict)
    items: list[RegionDiffItem] = Field(default_factory=list)


def _region_expr_signature(region: Region) -> str:
    if region.kind == "math":
        return " ".join((region.expression or "").split())
    if region.kind == "program":
        return f"{region.program_target}: " + "\n".join(
            ln.rstrip() for ln in (region.program_code or "").splitlines()
        ).strip()
    if region.kind == "solve":
        return f"{region.solve_mode}({', '.join(region.targets)}): {'; '.join(region.constraints)}"
    if region.kind == "text":
        return (region.text or "").strip()
    if region.kind == "table":
        return f"table:{region.table_name}:{len(region.rows)}x{len(region.headers)}"
    if region.kind == "plot":
        return f"plot:{region.plot_type}:{','.join(region.plot_exprs)}"
    return region.id


def _region_match_key(region: Region) -> tuple[str, str]:
    """Return `(canonical_key, human_label)` for matching regions across revisions."""
    if region.alias and region.alias.strip():
        al = region.alias.strip()
        return f"alias:{al}", al
    if region.kind == "math" and ":=" in (region.expression or ""):
        lhs = region.expression.split(":=", 1)[0].strip()
        if lhs and "(" not in lhs:
            return f"var:{lhs}", lhs
    if region.kind == "program" and region.program_target and region.program_target.strip():
        tgt = region.program_target.strip()
        return f"var:{tgt}", tgt
    if region.kind == "solve" and region.targets:
        t_lbl = ",".join(region.targets)
        return f"solve:{t_lbl}", f"Solve({t_lbl})"
    return f"id:{region.id}", region.id


def _index_regions(ws: Worksheet) -> tuple[list[str], dict[str, tuple[str, Region]]]:
    order: list[str] = []
    mapping: dict[str, tuple[str, Region]] = {}
    counts: dict[str, int] = {}
    for region in ws.sorted_regions():
        if region.kind in ("text", "area"):
            continue
        base_key, label = _region_match_key(region)
        idx = counts.get(base_key, 0) + 1
        counts[base_key] = idx
        key = base_key if idx == 1 else f"{base_key}#{idx}"
        order.append(key)
        mapping[key] = (label, region)
    return order, mapping


def _norm_unit(u: str) -> str:
    s = (u or "").strip()
    if not s:
        return ""
    try:
        return format_unit_short(parse_unit(s))
    except Exception:
        return s


def _as_finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    return None


def _compute_numeric_delta(
    old_val: Any,
    old_unit: str,
    new_val: Any,
    new_unit: str,
) -> tuple[float | None, float | None, bool]:
    """Return `(delta_abs, delta_pct, units_compatible)` converting old_val into new_unit via Pint."""
    v0 = _as_finite_float(old_val)
    v1 = _as_finite_float(new_val)
    if v0 is None or v1 is None:
        return None, None, (old_unit == new_unit)

    u0 = _norm_unit(old_unit)
    u1 = _norm_unit(new_unit)

    v0_in_new = v0
    compatible = True
    if u0 != u1:
        if u0 and u1:
            try:
                v0_in_new = float(make_quantity(v0, u0).to(parse_unit(u1)).magnitude)
            except Exception:
                return None, None, False
        else:
            return None, None, False

    delta_abs = v1 - v0_in_new
    delta_pct = (delta_abs / abs(v0_in_new) * 100.0) if abs(v0_in_new) > 1e-15 else None
    return delta_abs, delta_pct, compatible


def _resolve_ws(src: Worksheet | str | pathlib.Path, label: str) -> tuple[Worksheet, str]:
    if isinstance(src, Worksheet):
        return src, label or src.title
    p = pathlib.Path(src).resolve()
    return load_template(p), label or p.name


def diff_worksheets(
    old_ws: Worksheet | str | pathlib.Path,
    new_ws: Worksheet | str | pathlib.Path,
    *,
    old_source: str = "",
    new_source: str = "",
    auto_evaluate: bool = True,
    rel_tol: float = 1e-6,
    abs_tol: float = 1e-9,
    include_unchanged: bool = True,
) -> WorksheetDiffReport:
    """Perform semantic engineering diff between two OpenMath / Mathcad revisions."""
    ws_old, src_old = _resolve_ws(old_ws, old_source)
    ws_new, src_new = _resolve_ws(new_ws, new_source)

    if auto_evaluate:
        ws_old = evaluate_worksheet(ws_old)
        ws_new = evaluate_worksheet(ws_new)

    old_order, old_map = _index_regions(ws_old)
    new_order, new_map = _index_regions(ws_new)

    all_keys: list[str] = list(old_order)
    for k in new_order:
        if k not in old_map:
            all_keys.append(k)

    items: list[RegionDiffItem] = []
    counts: dict[str, int] = {
        "unchanged": 0,
        "value_changed": 0,
        "formula_changed": 0,
        "unit_changed": 0,
        "added": 0,
        "removed": 0,
        "error_introduced": 0,
        "error_fixed": 0,
    }

    for key in all_keys:
        in_old = key in old_map
        in_new = key in new_map

        if in_new and not in_old:
            lbl, r_new = new_map[key]
            res_n = r_new.result
            item = RegionDiffItem(
                key=key,
                label=lbl,
                region_id_new=r_new.id,
                kind=r_new.kind,
                alias=r_new.alias or "",
                status="added",
                new_expression=_region_expr_signature(r_new),
                new_value=res_n.value if res_n else None,
                new_display=res_n.display_value if res_n else "",
                new_unit=_norm_unit(res_n.unit) if res_n else "",
                new_error=res_n.error if (res_n and not res_n.ok) else None,
            )
            counts["added"] += 1
            items.append(item)
            continue

        if in_old and not in_new:
            lbl, r_old = old_map[key]
            res_o = r_old.result
            item = RegionDiffItem(
                key=key,
                label=lbl,
                region_id_old=r_old.id,
                kind=r_old.kind,
                alias=r_old.alias or "",
                status="removed",
                old_expression=_region_expr_signature(r_old),
                old_value=res_o.value if res_o else None,
                old_display=res_o.display_value if res_o else "",
                old_unit=_norm_unit(res_o.unit) if res_o else "",
                old_error=res_o.error if (res_o and not res_o.ok) else None,
            )
            counts["removed"] += 1
            items.append(item)
            continue

        lbl, r_old = old_map[key]
        _, r_new = new_map[key]
        res_o = r_old.result
        res_n = r_new.result

        expr_o = _region_expr_signature(r_old)
        expr_n = _region_expr_signature(r_new)
        old_ok = bool(res_o.ok) if res_o is not None else True
        new_ok = bool(res_n.ok) if res_n is not None else True
        u_o = _norm_unit(res_o.unit) if res_o else ""
        u_n = _norm_unit(res_n.unit) if res_n else ""
        val_o = res_o.value if res_o else None
        val_n = res_n.value if res_n else None

        delta_abs, delta_pct, units_compat = _compute_numeric_delta(val_o, u_o, val_n, u_n)

        status: DiffStatus = "unchanged"
        if old_ok and not new_ok:
            status = "error_introduced"
        elif not old_ok and new_ok:
            status = "error_fixed"
        elif u_o != u_n:
            status = "unit_changed"
        elif expr_o != expr_n:
            status = "formula_changed"
        elif delta_abs is not None:
            v0 = _as_finite_float(val_o)
            v1 = _as_finite_float(val_n)
            if v0 is not None and v1 is not None and not math.isclose(v0, v1, rel_tol=rel_tol, abs_tol=abs_tol):
                status = "value_changed"
        elif (res_o.display_value if res_o else "") != (res_n.display_value if res_n else ""):
            status = "value_changed"
        elif not units_compat:
            status = "unit_changed"

        counts[status] += 1
        if status == "unchanged" and not include_unchanged:
            continue

        items.append(
            RegionDiffItem(
                key=key,
                label=lbl,
                region_id_old=r_old.id,
                region_id_new=r_new.id,
                kind=r_new.kind,
                alias=r_new.alias or r_old.alias or "",
                status=status,
                old_expression=expr_o,
                new_expression=expr_n,
                old_value=val_o,
                new_value=val_n,
                old_display=res_o.display_value if res_o else "",
                new_display=res_n.display_value if res_n else "",
                old_unit=u_o,
                new_unit=u_n,
                delta_abs=round(delta_abs, 10) if delta_abs is not None else None,
                delta_pct=round(delta_pct, 4) if delta_pct is not None else None,
                old_error=res_o.error if (res_o and not res_o.ok) else None,
                new_error=res_n.error if (res_n and not res_n.ok) else None,
            )
        )

    changed_count = sum(v for k, v in counts.items() if k != "unchanged")
    old_sha = hashlib.sha256(ws_old.to_json(indent=None).encode("utf-8")).hexdigest()
    new_sha = hashlib.sha256(ws_new.to_json(indent=None).encode("utf-8")).hexdigest()
    return WorksheetDiffReport(
        old_title=ws_old.title,
        new_title=ws_new.title,
        old_source=src_old,
        new_source=src_new,
        old_sha256=old_sha,
        new_sha256=new_sha,
        total_items=sum(counts.values()),
        changed_count=changed_count,
        summary=counts,
        items=items,
    )


def _fmt_val_unit(disp: str, unit: str, err: str | None) -> str:
    if err:
        return f"ERROR: {err}"
    return f"{disp} {unit}".strip() if disp else "—"


def _fmt_delta(item: RegionDiffItem) -> str:
    if item.delta_abs is None:
        return "—"
    sign = "+" if item.delta_abs > 0 else ""
    u = f" {item.new_unit}" if item.new_unit else ""
    pct = f" ({sign}{item.delta_pct:.2f}%)" if item.delta_pct is not None else ""
    return f"{sign}{item.delta_abs:.6g}{u}{pct}"


def format_diff_text(report: WorksheetDiffReport) -> str:
    """Format WorksheetDiffReport for concise CLI console display."""
    lines = [
        f"OpenMath Diff: {report.old_source or report.old_title} -> {report.new_source or report.new_title}",
        f"Total: {report.total_items} | Changed: {report.changed_count} | Summary: {report.summary}",
    ]
    for it in report.items:
        if it.status == "unchanged":
            continue
        old_s = _fmt_val_unit(it.old_display, it.old_unit, it.old_error)
        new_s = _fmt_val_unit(it.new_display, it.new_unit, it.new_error)
        delta_s = _fmt_delta(it)
        lines.append(f"  [{it.status.upper():16s}] {it.label}: {old_s} -> {new_s} | Δ={delta_s}")
    if report.changed_count == 0:
        lines.append("  No engineering changes detected.")
    return "\n".join(lines)


def diff_to_markdown(report: WorksheetDiffReport) -> str:
    """Render WorksheetDiffReport as a GitHub-Flavored Markdown table."""
    lines = [
        f"# Протокол сравнения ревизий: {report.new_title or report.new_source}",
        "",
        f"- **Базовая ревизия:** `{report.old_source or report.old_title}`",
        f"- **Новая ревизия:** `{report.new_source or report.new_title}`",
        f"- **Проверено позиций:** {report.total_items} | **Изменений:** {report.changed_count}",
        "",
        "| Переменная | Статус | Было (формула) | Стало (формула) | Было (знач.) | Стало (знач.) | Δ / Δ% |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]

    def _esc(s: str) -> str:
        return str(s or "").replace("|", r"\|").replace("\n", "<br>")

    for it in report.items:
        old_v = _fmt_val_unit(it.old_display, it.old_unit, it.old_error)
        new_v = _fmt_val_unit(it.new_display, it.new_unit, it.new_error)
        lines.append(
            f"| `{_esc(it.label)}` | `{it.status}` | `{_esc(it.old_expression)}` | "
            f"`{_esc(it.new_expression)}` | {_esc(old_v)} | {_esc(new_v)} | {_esc(_fmt_delta(it))} |"
        )
    return "\n".join(lines) + "\n"


_DIFF_HTML_CSS = """
@page { size: A4 landscape; margin: 12mm; }
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: #ffffff;
  color: #000000;
  font-family: "Times New Roman", "Liberation Serif", Georgia, serif;
  font-size: 11pt;
  line-height: 1.4;
}
main { max-width: 280mm; margin: 10mm auto; padding: 10mm; border: 1px solid #000000; background: #ffffff; }
h1 { margin: 0 0 6px 0; font-size: 14pt; }
.meta { font-size: 10pt; margin-bottom: 10px; border-bottom: 1px solid #000000; padding-bottom: 6px; }
table { width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 9.5pt; }
th, td { border: 1px solid #000000; padding: 4px 6px; background: #ffffff; color: #000000; text-align: left; vertical-align: top; }
th { font-weight: 700; text-align: center; }
code { font-family: "Consolas", "Courier New", monospace; font-size: 9pt; }
.st-changed { font-weight: 700; }
@media print { main { margin: 0; border: none; padding: 0; max-width: none; } }
"""


def diff_to_html(report: WorksheetDiffReport) -> str:
    """Render WorksheetDiffReport as a strict classic monochrome offline HTML report."""
    rows_html: list[str] = []
    for it in report.items:
        cls = ' class="st-changed"' if it.status != "unchanged" else ""
        old_v = _fmt_val_unit(it.old_display, it.old_unit, it.old_error)
        new_v = _fmt_val_unit(it.new_display, it.new_unit, it.new_error)
        rows_html.append(
            "<tr>"
            f"<td><code>{html.escape(it.label)}</code></td>"
            f"<td{cls}>{html.escape(it.status)}</td>"
            f"<td><code>{html.escape(it.old_expression)}</code></td>"
            f"<td><code>{html.escape(it.new_expression)}</code></td>"
            f"<td>{html.escape(old_v)}</td>"
            f"<td>{html.escape(new_v)}</td>"
            f"<td>{html.escape(_fmt_delta(it))}</td>"
            "</tr>"
        )

    title = f"OpenMath Diff Report — {report.new_title or report.new_source}"
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ru">\n<head>\n'
        '  <meta charset="utf-8">\n'
        f"  <title>{html.escape(title)}</title>\n"
        f"  <style>{_DIFF_HTML_CSS}</style>\n"
        "</head>\n<body>\n<main>\n"
        f"  <h1>{html.escape(title)}</h1>\n"
        '  <div class="meta">'
        f"<strong>Было:</strong> {html.escape(report.old_source or report.old_title)} | "
        f"<strong>Стало:</strong> {html.escape(report.new_source or report.new_title)} | "
        f"<strong>Всего позиций:</strong> {report.total_items} | "
        f"<strong>Изменений:</strong> {report.changed_count}"
        "</div>\n"
        "  <table>\n"
        "    <thead><tr>"
        "<th>Переменная</th><th>Статус</th><th>Было (формула)</th><th>Стало (формула)</th>"
        "<th>Было (значение)</th><th>Стало (значение)</th><th>Δ / Δ%</th>"
        "</tr></thead>\n"
        "    <tbody>\n" + "\n".join(rows_html) + "\n    </tbody>\n"
        "  </table>\n"
        "</main>\n</body>\n</html>\n"
    )


def _trunc(text: str, max_len: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= max_len else (s[: max_len - 1] + "…")


def diff_to_pdf(report: WorksheetDiffReport, out_path: str | pathlib.Path) -> pathlib.Path:
    """Render WorksheetDiffReport as a strict monochrome landscape A4 business PDF via ReportLab."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    from openmath.exporters import pdf_exporter

    pdf_exporter._register_unicode_fonts()
    f_reg = pdf_exporter._FONT_REGULAR
    f_bold = pdf_exporter._FONT_BOLD
    f_mono = pdf_exporter._FONT_MONO

    dst = pathlib.Path(out_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    page_w, page_h = landscape(A4)
    margin_x = 14 * mm
    margin_top = 14 * mm
    margin_bottom = 14 * mm
    usable_w = page_w - 2 * margin_x

    # Column widths summing to usable_w (~269 mm)
    col_specs = [
        ("Переменная", 32 * mm, f_mono),
        ("Статус", 26 * mm, f_reg),
        ("Было (формула)", 56 * mm, f_mono),
        ("Стало (формула)", 56 * mm, f_mono),
        ("Было (знач.)", 32 * mm, f_reg),
        ("Стало (знач.)", 32 * mm, f_reg),
        ("Δ / Δ%", usable_w - (32 + 26 + 56 + 56 + 32 + 32) * mm, f_reg),
    ]

    c = canvas.Canvas(str(dst), pagesize=landscape(A4))
    c.setTitle(f"Протокол сравнения ревизий — {report.new_title or report.new_source}")
    c.setAuthor("OpenMath")
    c.setStrokeColor(colors.black)
    c.setFillColor(colors.black)

    page_num = 1

    def _draw_header(y_start: float, first_page: bool) -> float:
        y = y_start
        c.setFont(f_bold, 12.5)
        c.drawString(margin_x, y, "ПРОТОКОЛ СРАВНЕНИЯ РЕВИЗИЙ ИНЖЕНЕРНОГО РАСЧЕТА")
        c.setFont(f_reg, 8.5)
        c.drawRightString(page_w - margin_x, y, f"Стр. {page_num}")
        y -= 4.5 * mm
        c.setLineWidth(0.8)
        c.line(margin_x, y, page_w - margin_x, y)
        y -= 5.0 * mm

        if first_page:
            c.setFont(f_reg, 8.8)
            old_lbl = _trunc(report.old_source or report.old_title or "-", 80)
            new_lbl = _trunc(report.new_source or report.new_title or "-", 80)
            c.drawString(margin_x, y, f"Ревизия А (базовая): {old_lbl}")
            if report.old_sha256:
                c.setFont(f_mono, 7.6)
                c.drawRightString(page_w - margin_x, y, f"SHA-256: {report.old_sha256[:16]}")
            y -= 4.5 * mm
            c.setFont(f_reg, 8.8)
            c.drawString(margin_x, y, f"Ревизия Б (новая):   {new_lbl}")
            if report.new_sha256:
                c.setFont(f_mono, 7.6)
                c.drawRightString(page_w - margin_x, y, f"SHA-256: {report.new_sha256[:16]}")
            y -= 5.0 * mm
            c.setFont(f_bold, 8.8)
            c.drawString(
                margin_x,
                y,
                f"Всего позиций: {report.total_items}  |  Изменено: {report.changed_count}  |  "
                f"Сводка: {', '.join(f'{k}={v}' for k, v in report.summary.items() if v)}",
            )
            y -= 5.5 * mm

        # Table header row (strict monochrome: white fill, black border, bold text)
        row_h = 7.2 * mm
        c.setLineWidth(0.6)
        c.rect(margin_x, y - row_h, usable_w, row_h, stroke=1, fill=0)
        cx = margin_x
        c.setFont(f_bold, 8.2)
        for col_title, col_w, _ in col_specs:
            if cx > margin_x:
                c.line(cx, y, cx, y - row_h)
            c.drawString(cx + 1.8 * mm, y - row_h + 2.2 * mm, col_title)
            cx += col_w
        return y - row_h

    y_cur = _draw_header(page_h - margin_top, first_page=True)
    row_h = 6.6 * mm
    c.setLineWidth(0.4)

    rows_to_draw = report.items
    if not rows_to_draw:
        c.setFont(f_reg, 9.0)
        c.drawString(margin_x + 2 * mm, y_cur - 6 * mm, "Изменений между ревизиями не обнаружено.")
    else:
        for it in rows_to_draw:
            if y_cur - row_h < margin_bottom:
                c.showPage()
                page_num += 1
                c.setStrokeColor(colors.black)
                c.setFillColor(colors.black)
                y_cur = _draw_header(page_h - margin_top, first_page=False)
                c.setLineWidth(0.4)

            old_v = _fmt_val_unit(it.old_display, it.old_unit, it.old_error)
            new_v = _fmt_val_unit(it.new_display, it.new_unit, it.new_error)
            vals = [
                _trunc(it.label, 22),
                _trunc(it.status, 18),
                _trunc(it.old_expression, 36),
                _trunc(it.new_expression, 36),
                _trunc(old_v, 22),
                _trunc(new_v, 22),
                _trunc(_fmt_delta(it), 24),
            ]
            c.rect(margin_x, y_cur - row_h, usable_w, row_h, stroke=1, fill=0)
            cx = margin_x
            is_chg = it.status != "unchanged"
            for idx_c, ((_, col_w, base_font), cell_text) in enumerate(zip(col_specs, vals)):
                if cx > margin_x:
                    c.line(cx, y_cur, cx, y_cur - row_h)
                font_use = f_bold if (is_chg and idx_c in (0, 1, 6)) else base_font
                f_sz = 7.4 if font_use == f_mono else 7.8
                c.setFont(font_use, f_sz)
                c.drawString(cx + 1.5 * mm, y_cur - row_h + 2.0 * mm, cell_text)
                cx += col_w
            y_cur -= row_h

    c.save()
    return dst

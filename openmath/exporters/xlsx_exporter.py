"""Multi-sheet Excel (.xlsx) calculation report exporter for OpenMath (pure OOXML, zero external/GPL deps).

Produces a classic monochrome business workbook with 4 worksheets:
1. ``Исходные данные`` (input variables and definitions)
2. ``Результаты расчета`` (all evaluated expressions, values, units, statuses)
3. ``Таблицы`` (all ``TableRegion`` blocks in the calculation sheet)
4. ``Проверки`` (Design Checks summary with live Excel ``=IF(...)``, ``=MAX(...)``, ``=MIN(...)``, ``=COUNTIF(...)`` formulas)

Strict classic business styling: white background (0 colored fills), black text, bold headers,
thin black borders on all cells, auto-computed column widths, and frozen header rows.
"""

from __future__ import annotations

import io
import math
import pathlib
import re
import zipfile
from typing import Any

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.excel_io import (
    _CT_NS,
    _R_NS,
    _REL_NS,
    _SS_NS,
    _build_business_styles_xml,
    _index_to_col,
)
from openmath.models import Region, Worksheet

_LHS_RE = re.compile(r"^\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s*(?::=|=)")

_XLSX_CHECK_KIND_LABELS: dict[str, str] = {
    "inequality": "Неравенство",
    "verdict": "Условие",
    "utilization": "Коэф. использования",
    "safety_factor": "Коэф. запаса",
}


class _ExcelFormula:
    """Represents a live OOXML `<f>` formula cell with its precomputed cached `<v>` value."""

    __slots__ = ("formula", "cached")

    def __init__(self, formula: str, cached: Any = "") -> None:
        self.formula = formula.lstrip("=")
        self.cached = cached


def _extract_var_name(r: Region) -> str:
    if r.alias:
        return r.alias
    if r.program_target:
        return r.program_target
    m = _LHS_RE.match(r.expression or "")
    return m.group(1) if m else ""


def _build_sheet_xml(
    rows: list[list[Any]],
    *,
    header_row_indices: set[int] | None = None,
    freeze_top: bool = True,
    add_autofilter: bool = True,
) -> bytes:
    """Build a single OOXML worksheet XML with classic black-and-white business borders."""
    hdr_rows = header_row_indices if header_row_indices is not None else {1}
    num_cols = max((len(r) for r in rows), default=1)

    col_widths: list[float] = []
    for c_i in range(num_cols):
        max_len = 10
        for r in rows:
            if c_i < len(r):
                v = r[c_i]
                if isinstance(v, _ExcelFormula):
                    s = str(v.cached)
                else:
                    s = f"{v:.6g}" if isinstance(v, float) else str(v)
                max_len = max(max_len, len(s))
        col_widths.append(min(52.0, max(12.0, float(max_len) + 4.0)))

    ws = etree.Element(f"{{{_SS_NS}}}worksheet", nsmap={None: _SS_NS})

    if freeze_top and rows:
        views = etree.SubElement(ws, f"{{{_SS_NS}}}sheetViews")
        view = etree.SubElement(views, f"{{{_SS_NS}}}sheetView", workbookViewId="0")
        etree.SubElement(
            view,
            f"{{{_SS_NS}}}pane",
            ySplit="1",
            topLeftCell="A2",
            activePane="bottomLeft",
            state="frozen",
        )

    cols_el = etree.SubElement(ws, f"{{{_SS_NS}}}cols")
    for idx, width in enumerate(col_widths, start=1):
        etree.SubElement(
            cols_el,
            f"{{{_SS_NS}}}col",
            min=str(idx),
            max=str(idx),
            width=f"{width:.2f}",
            customWidth="1",
        )

    sheet_data = etree.SubElement(ws, f"{{{_SS_NS}}}sheetData")
    for r_idx, row in enumerate(rows, start=1):
        row_attrs = {"r": str(r_idx)}
        is_hdr = r_idx in hdr_rows
        if is_hdr:
            row_attrs["ht"] = "22"
            row_attrs["customHeight"] = "1"
        row_el = etree.SubElement(sheet_data, f"{{{_SS_NS}}}row", **row_attrs)
        for c_idx in range(num_cols):
            val = row[c_idx] if c_idx < len(row) else ""
            ref = f"{_index_to_col(c_idx)}{r_idx}"
            if isinstance(val, _ExcelFormula):
                cached = val.cached
                if isinstance(cached, (int, float)) and not isinstance(cached, bool) and math.isfinite(float(cached)):
                    c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, s="1" if is_hdr else "3")
                    f_el = etree.SubElement(c_el, f"{{{_SS_NS}}}f")
                    f_el.text = val.formula
                    v_el = etree.SubElement(c_el, f"{{{_SS_NS}}}v")
                    v_el.text = f"{float(cached):.12g}"
                else:
                    c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, t="str", s="1" if is_hdr else "2")
                    f_el = etree.SubElement(c_el, f"{{{_SS_NS}}}f")
                    f_el.text = val.formula
                    v_el = etree.SubElement(c_el, f"{{{_SS_NS}}}v")
                    v_el.text = "" if cached is None else str(cached)
            elif is_hdr:
                c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, t="inlineStr", s="1")
                is_el = etree.SubElement(c_el, f"{{{_SS_NS}}}is")
                t_el = etree.SubElement(is_el, f"{{{_SS_NS}}}t")
                t_el.text = str(val)
            elif isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
                c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, s="3")
                v_el = etree.SubElement(c_el, f"{{{_SS_NS}}}v")
                v_el.text = f"{float(val):.12g}"
            else:
                c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, t="inlineStr", s="2")
                is_el = etree.SubElement(c_el, f"{{{_SS_NS}}}is")
                t_el = etree.SubElement(is_el, f"{{{_SS_NS}}}t")
                t_el.text = "" if val is None else str(val)

    if add_autofilter and num_cols > 0 and len(rows) > 1:
        last_ref = f"{_index_to_col(num_cols - 1)}{len(rows)}"
        etree.SubElement(ws, f"{{{_SS_NS}}}autoFilter", ref=f"A1:{last_ref}")

    return etree.tostring(ws, xml_declaration=True, encoding="UTF-8", standalone=True)


def _format_cell_value(r: Region) -> Any:
    if r.result is None:
        return ""
    if not r.result.ok:
        return f"ERROR: {r.result.error or 'evaluation failed'}"
    val = r.result.value
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
        return float(val)
    return r.result.display_value or ("" if val is None else str(val))


def _build_checks_sheet_rows(ws: Worksheet) -> tuple[list[list[Any]], set[int]]:
    """Build the 4th worksheet ('Проверки') with live Excel =IF(...), =MAX(...), =MIN(...), =COUNTIF(...) formulas."""
    from openmath.checks import extract_design_checks

    rep = extract_design_checks(ws, auto_evaluate=False)
    rows: list[list[Any]] = [
        ["ID", "Проверка", "Тип", "Значение", "Использование, %", "Запас", "Статус"]
    ]
    header_rows: set[int] = {1}

    if rep.total_checks <= 0:
        rows.append(["—", "Нормативные проверки в расчёте не обнаружены", "", "", "", "", "N/A"])
        return rows, header_rows

    for idx, chk in enumerate(rep.checks, start=2):
        kind_lbl = _XLSX_CHECK_KIND_LABELS.get(chk.kind, chk.kind)
        raw_val: Any = chk.value
        if isinstance(raw_val, bool):
            cell_val: Any = 1.0 if raw_val else 0.0
        elif isinstance(raw_val, (int, float)) and math.isfinite(float(raw_val)):
            cell_val = float(raw_val)
        else:
            cell_val = chk.display_value or str(raw_val)

        util_cell: Any = float(chk.utilization_pct) if chk.utilization_pct is not None else ""
        margin_cell: Any = float(chk.margin) if chk.margin is not None else ""

        if chk.utilization_pct is not None:
            status_formula = _ExcelFormula(f'IF(E{idx}<=100,"PASS","FAIL")', chk.status)
        elif chk.kind == "safety_factor" and isinstance(cell_val, (int, float)):
            status_formula = _ExcelFormula(f'IF(D{idx}>=1,"PASS","FAIL")', chk.status)
        elif chk.kind == "inequality" and isinstance(cell_val, (int, float)):
            status_formula = _ExcelFormula(f'IF(D{idx}>0,"PASS","FAIL")', chk.status)
        else:
            status_formula = _ExcelFormula(f'IF(D{idx}<>"FAIL","PASS","FAIL")', chk.status)

        rows.append([chk.id, chk.label, kind_lbl, cell_val, util_cell, margin_cell, status_formula])

    last_row = len(rows)
    tot_row = last_row + 1
    header_rows.add(tot_row)
    has_utils = any(chk.utilization_pct is not None for chk in rep.checks)
    has_margins = any(chk.margin is not None for chk in rep.checks)
    max_util_cell: Any = (
        _ExcelFormula(f"MAX(E2:E{last_row})", float(rep.max_utilization_pct or 0.0)) if has_utils else ""
    )
    min_margin_val = min((chk.margin for chk in rep.checks if chk.margin is not None), default=0.0)
    min_margin_cell: Any = (
        _ExcelFormula(f"MIN(F2:F{last_row})", float(min_margin_val)) if has_margins else ""
    )
    overall_formula = _ExcelFormula(
        f'IF(COUNTIF(G2:G{last_row},"FAIL")=0,"PASS","FAIL")',
        "PASS" if rep.ok else "FAIL",
    )
    rows.append(
        [
            "ИТОГО",
            f"Проверок: {rep.total_checks} (выполнено: {rep.passed}, нарушено: {rep.failed})",
            "",
            "",
            max_util_cell,
            min_margin_cell,
            overall_formula,
        ]
    )
    return rows, header_rows


def worksheet_to_xlsx_bytes(
    worksheet: Worksheet,
    *,
    auto_evaluate: bool = True,
    include_checks_sheet: bool = True,
) -> bytes:
    """Export an OpenMath ``Worksheet`` into a 4-sheet business `.xlsx` workbook as bytes."""
    ws = evaluate_worksheet(worksheet) if auto_evaluate else worksheet
    regions = ws.sorted_regions()

    # Sheet 1: Inputs (alias_role == "input", or plain define math regions if none explicitly tagged)
    explicit_inputs = [r for r in regions if r.kind == "math" and r.alias_role == "input"]
    input_regions = explicit_inputs or [r for r in regions if r.kind == "math" and r.operator == "define"]

    in_rows: list[list[Any]] = [["ID", "Параметр", "Формула", "Значение", "Единица", "Роль"]]
    for r in input_regions:
        in_rows.append(
            [
                r.id,
                _extract_var_name(r),
                r.expression,
                _format_cell_value(r),
                r.result.unit if r.result else "",
                (r.alias_role or "input").upper(),
            ]
        )
    if len(in_rows) == 1:
        in_rows.append(["—", "Нет входных параметров", "", "", "", ""])

    # Sheet 2: All Calculation Results
    res_rows: list[list[Any]] = [["ID", "Переменная", "Формула", "Значение", "Единица", "Статус", "Роль"]]
    for r in regions:
        if r.kind not in ("math", "solve", "program"):
            continue
        expr_label = r.expression or r.program_target or r.kind
        status = "OK" if (r.result and r.result.ok) else ("ERR" if r.result else "N/A")
        res_rows.append(
            [
                r.id,
                _extract_var_name(r),
                expr_label,
                _format_cell_value(r),
                r.result.unit if r.result else "",
                status,
                (r.alias_role or "").upper(),
            ]
        )
    if len(res_rows) == 1:
        res_rows.append(["—", "Нет вычисляемых регионов", "", "", "", "N/A", ""])

    # Sheet 3: Tables
    table_regions = [r for r in regions if r.kind == "table"]
    tbl_rows: list[list[Any]] = []
    tbl_headers: set[int] = set()
    if not table_regions:
        tbl_rows = [["Таблицы расчетного листа"], ["В расчетном листе нет табличных регионов."]]
        tbl_headers = {1}
    else:
        for t_idx, tr in enumerate(table_regions, start=1):
            if tbl_rows:
                tbl_rows.append([""])
            title_row_num = len(tbl_rows) + 1
            tbl_rows.append([f"Таблица {t_idx}: {tr.table_name or tr.id}"])
            tbl_headers.add(title_row_num)

            hdrs: list[str] = []
            for c_i, h in enumerate(tr.headers):
                u = tr.column_units[c_i] if c_i < len(tr.column_units) else ""
                hdrs.append(f"{h} [{u}]" if u else str(h))
            if hdrs:
                hdr_row_num = len(tbl_rows) + 1
                tbl_rows.append(hdrs)
                tbl_headers.add(hdr_row_num)

            for data_row in tr.rows:
                row_out: list[Any] = []
                for cell in data_row:
                    if isinstance(cell, (int, float)) and not isinstance(cell, bool):
                        row_out.append(float(cell))
                    else:
                        row_out.append("" if cell is None else str(cell))
                tbl_rows.append(row_out)

    sheets_spec = [
        ("Исходные данные", _build_sheet_xml(in_rows, freeze_top=True, add_autofilter=True)),
        ("Результаты расчета", _build_sheet_xml(res_rows, freeze_top=True, add_autofilter=True)),
        ("Таблицы", _build_sheet_xml(tbl_rows, header_row_indices=tbl_headers, freeze_top=False, add_autofilter=False)),
    ]
    if include_checks_sheet:
        chk_rows, chk_headers = _build_checks_sheet_rows(ws)
        sheets_spec.append(
            ("Проверки", _build_sheet_xml(chk_rows, header_row_indices=chk_headers, freeze_top=True, add_autofilter=False))
        )

    wb = etree.Element(f"{{{_SS_NS}}}workbook", nsmap={None: _SS_NS, "r": _R_NS})
    sheets_el = etree.SubElement(wb, f"{{{_SS_NS}}}sheets")
    wb_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    ct = etree.Element(f"{{{_CT_NS}}}Types", nsmap={None: _CT_NS})
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="xml", ContentType="application/xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/workbook.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/styles.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml")

    for idx, (sheet_name, _xml) in enumerate(sheets_spec, start=1):
        sh_el = etree.SubElement(sheets_el, f"{{{_SS_NS}}}sheet", name=sheet_name[:31], sheetId=str(idx))
        sh_el.set(f"{{{_R_NS}}}id", f"rId{idx}")
        etree.SubElement(
            wb_rels,
            f"{{{_REL_NS}}}Relationship",
            Id=f"rId{idx}",
            Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet",
            Target=f"worksheets/sheet{idx}.xml",
        )
        etree.SubElement(
            ct,
            f"{{{_CT_NS}}}Override",
            PartName=f"/xl/worksheets/sheet{idx}.xml",
            ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
        )

    style_rid = f"rId{len(sheets_spec) + 1}"
    etree.SubElement(
        wb_rels,
        f"{{{_REL_NS}}}Relationship",
        Id=style_rid,
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
        Target="styles.xml",
    )

    root_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    etree.SubElement(
        root_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        Target="xl/workbook.xml",
    )

    def _ser(el: etree._Element) -> bytes:
        return etree.tostring(el, xml_declaration=True, encoding="UTF-8", standalone=True)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _ser(ct))
        zf.writestr("_rels/.rels", _ser(root_rels))
        zf.writestr("xl/workbook.xml", _ser(wb))
        zf.writestr("xl/_rels/workbook.xml.rels", _ser(wb_rels))
        zf.writestr("xl/styles.xml", _build_business_styles_xml())
        for idx, (_name, xml_bytes) in enumerate(sheets_spec, start=1):
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", xml_bytes)
    return buf.getvalue()


def export_xlsx(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    auto_evaluate: bool = True,
) -> pathlib.Path:
    """Export an evaluated OpenMath Worksheet to a 3-sheet business `.xlsx` workbook."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(worksheet_to_xlsx_bytes(worksheet, auto_evaluate=auto_evaluate))
    return dst

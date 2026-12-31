"""Bidirectional KOMPAS-3D external variables table exporter & importer (.csv / .xlsx).

Implements a platform-independent, zero-GPL interchange format compatible with
KOMPAS-3D's variables table workflow (`Переменные -> Экспорт / Импорт`):
columns ``Имя``, ``Выражение``, ``Значение``, ``Ед. изм.``, ``Внешняя``, ``Комментарий``.

- Export supports UTF-8 BOM semicolon-delimited ``.csv`` (ready for KOMPAS-3D & Russian Excel)
  and monochrome classic business OOXML ``.xlsx`` (no color/gray fills).
- Import parses ``.csv`` (auto-detecting delimiter and UTF-8 / Windows-1251 encoding)
  and ``.xlsx`` (pure ``zipfile`` + ``lxml.etree``), preserving physical units via Pint
  and variable comments in worksheet regions, then optionally recalculates the worksheet.
"""

from __future__ import annotations

import ast
import copy
import csv
import io
import math
import operator
import pathlib
import re
import zipfile
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from lxml import etree

from openmath.cad.base import (
    CadBridgeError,
    CadParameter,
    convert_parameter_for_cad,
)
from openmath.cad.sync import extract_worksheet_cad_parameters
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
from openmath.units import format_unit_short, get_ureg, make_quantity, normalize_unit_expr

KOMPAS_TABLE_HEADERS: tuple[str, ...] = (
    "Имя",
    "Выражение",
    "Значение",
    "Ед. изм.",
    "Внешняя",
    "Комментарий",
)

# Normalized mapping for common Russian/Latin header aliases across KOMPAS-3D versions
_HEADER_ALIASES: dict[str, str] = {
    "имя": "name",
    "name": "name",
    "переменная": "name",
    "выражение": "expression",
    "expression": "expression",
    "формула": "expression",
    "значение": "value",
    "value": "value",
    "ед. изм.": "unit",
    "ед.изм.": "unit",
    "ед изм": "unit",
    "единица измерения": "unit",
    "единицы": "unit",
    "размерность": "unit",
    "unit": "unit",
    "units": "unit",
    "внешняя": "external",
    "external": "external",
    "комментарий": "comment",
    "примечание": "comment",
    "comment": "comment",
    "note": "comment",
}

_UNIT_EN_TO_RU: dict[str, str] = {
    "mm": "мм",
    "cm": "см",
    "m": "м",
    "km": "км",
    "deg": "град",
    "°": "град",
    "rad": "рад",
    "N": "Н",
    "kN": "кН",
    "MN": "МН",
    "Pa": "Па",
    "kPa": "кПа",
    "MPa": "МПа",
    "GPa": "ГПа",
    "kg": "кг",
    "g": "г",
    "t": "т",
    "s": "с",
    "min": "мин",
    "h": "ч",
    "W": "Вт",
    "kW": "кВт",
    "MW": "МВт",
    "J": "Дж",
    "kJ": "кДж",
    "MJ": "МДж",
    "Hz": "Гц",
    "kHz": "кГц",
    "MHz": "МГц",
    "rpm": "об/мин",
    "N*m": "Н·м",
    "kN*m": "кН·м",
    "mm**2": "мм²",
    "mm²": "мм²",
    "mm^2": "мм²",
    "cm**2": "см²",
    "cm²": "см²",
    "m**2": "м²",
    "m²": "м²",
    "mm**3": "мм³",
    "mm³": "мм³",
    "cm**3": "см³",
    "cm³": "см³",
    "m**3": "м³",
    "m³": "м³",
    "mm**4": "мм⁴",
    "mm⁴": "мм⁴",
    "cm**4": "см⁴",
    "cm⁴": "см⁴",
    "m**4": "м⁴",
    "m⁴": "м⁴",
    "kg/m**3": "кг/м³",
    "m/s": "м/с",
    "m/s**2": "м/с²",
}

_UNIT_RU_TO_EN: dict[str, str] = {
    "мм": "mm",
    "см": "cm",
    "м": "m",
    "км": "km",
    "град": "deg",
    "°": "deg",
    "рад": "rad",
    "н": "N",
    "кн": "kN",
    "мн": "MN",
    "па": "Pa",
    "кпа": "kPa",
    "мпа": "MPa",
    "гпа": "GPa",
    "кг": "kg",
    "г": "g",
    "т": "t",
    "с": "s",
    "сек": "s",
    "мин": "min",
    "ч": "h",
    "вт": "W",
    "квт": "kW",
    "мвт": "MW",
    "дж": "J",
    "кдж": "kJ",
    "мдж": "MJ",
    "гц": "Hz",
    "кгц": "kHz",
    "мгц": "MHz",
    "об/мин": "rpm",
    "н·м": "N*m",
    "н*м": "N*m",
    "кн·м": "kN*m",
    "кн*м": "kN*m",
    "мм²": "mm**2",
    "мм^2": "mm**2",
    "см²": "cm**2",
    "см^2": "cm**2",
    "м²": "m**2",
    "м^2": "m**2",
    "мм³": "mm**3",
    "мм^3": "mm**3",
    "см³": "cm**3",
    "см^3": "cm**3",
    "м³": "m**3",
    "м^3": "m**3",
    "мм⁴": "mm**4",
    "мм^4": "mm**4",
    "см⁴": "cm**4",
    "см^4": "cm**4",
    "м⁴": "m**4",
    "м^4": "m**4",
    "кг/м³": "kg/m**3",
    "кг/м^3": "kg/m**3",
    "м/с": "m/s",
    "м/с²": "m/s**2",
    "м/с^2": "m/s**2",
}

_SAFE_DECIMAL_RE = re.compile(r"^[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?$")
_SAFE_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_SAFE_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _safe_eval_arithmetic(raw: str) -> float | None:
    """Safely evaluate simple numeric arithmetic expressions (no eval, no calls, no names)."""
    s = (raw or "").strip().replace("\u00a0", "").replace(" ", "").replace(",", ".").replace("^", "**")
    if not s or len(s) > 120:
        return None
    if re.search(r"[A-Za-zА-Яа-яΑ-Ωα-ω_]", s):
        return None
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError:
        return None

    def _eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval_node(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARY_OPS:
            return float(_SAFE_UNARY_OPS[type(node.op)](_eval_node(node.operand)))
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BIN_OPS:
            lv = _eval_node(node.left)
            rv = _eval_node(node.right)
            if isinstance(node.op, ast.Pow) and abs(rv) > 100:
                raise ValueError("Exponent too large")
            return float(_SAFE_BIN_OPS[type(node.op)](lv, rv))
        raise ValueError("Disallowed expression node")

    try:
        res = _eval_node(tree)
        return res if math.isfinite(res) else None
    except Exception:
        return None


def _clean_kompas_expression(param: CadParameter, num_str: str) -> str:
    """Preserve real formula RHS in KOMPAS-3D `Выражение` column when it is not a bare literal."""
    raw_expr = (param.expression or "").strip()
    if ":=" not in raw_expr:
        return num_str
    rhs = raw_expr.split(":=", 1)[1].strip()
    # Unwrap __om_unit__("mm") -> mm
    rhs = re.sub(r'__om_unit__\("([^"]+)"\)', r"\1", rhs)
    # Bare number or number * unit -> emit numeric value for clean KOMPAS import
    if re.match(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?(?:\s*\*\s*[A-Za-zА-Яа-яΑ-Ωα-ω°]+(?:\s*/\s*[A-Za-zА-Яа-яΑ-Ωα-ω°\d^]+)?)?$", rhs):
        return num_str
    return rhs


def _fmt_num_csv(val: float) -> str:
    if val == 0.0:
        return "0"
    return f"{float(val):.12g}"


def _format_unit_display(unit: str, unit_lang: Literal["ru", "en"] = "ru") -> str:
    u = (unit or "").strip()
    if not u:
        return ""
    short = format_unit_short(u)
    if unit_lang == "en":
        return short
    norm_key = short.replace(" ", "").replace("·", "*")
    return _UNIT_EN_TO_RU.get(short) or _UNIT_EN_TO_RU.get(norm_key) or short


def _parse_unit_token(unit_raw: str) -> str:
    u = (unit_raw or "").strip()
    if not u or u in ("-", "—", "б/р", "dimless", "dimensionless"):
        return ""
    low = u.lower().strip()
    if low in _UNIT_RU_TO_EN:
        return _UNIT_RU_TO_EN[low]
    mapped = normalize_unit_expr(u)
    # Also normalize common superscripts and middle dot
    mapped = (
        mapped.replace("·", "*")
        .replace("²", "**2")
        .replace("³", "**3")
        .replace("⁴", "**4")
    )
    return mapped.strip()


def _parse_float_token(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        f = float(raw)
        return f if math.isfinite(f) else None
    s = str(raw).strip().replace("\u00a0", "").replace(" ", "")
    if not s or not _SAFE_DECIMAL_RE.match(s):
        return None
    try:
        f = float(s.replace(",", "."))
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def _parse_external_flag(raw: Any) -> bool:
    if raw is None:
        return True
    s = str(raw).strip().lower()
    if s in ("нет", "no", "false", "0", "n", "-"):
        return False
    return True


def _collect_region_comments(worksheet: Worksheet) -> dict[str, str]:
    """Extract human comments attached to math regions by variable/alias name.

    Uses explicit `region.comment` when present, falling back to an adjacent
    text region on the same row (to the right of the formula, `|Δy| <= 8 mm`).
    """
    comments: dict[str, str] = {}
    sorted_regs = worksheet.sorted_regions()
    text_regs = [r for r in sorted_regs if r.kind == "text" and (r.text or "").strip()]
    for region in sorted_regs:
        if region.kind != "math":
            continue
        comment = (getattr(region, "comment", "") or "").strip()
        if not comment:
            # Look for inline descriptive text to the right on the same page/row
            candidates = [
                tr
                for tr in text_regs
                if tr.page == region.page and tr.x > region.x and abs(tr.y - region.y) <= 8.0
            ]
            if candidates:
                nearest = min(candidates, key=lambda tr: tr.x - region.x)
                raw_txt = (nearest.text or "").strip().splitlines()[0].strip()
                if 1 <= len(raw_txt) <= 120:
                    comment = raw_txt
        if not comment:
            continue
        if region.alias and region.alias.strip():
            comments[region.alias.strip()] = comment
        if ":=" in region.expression:
            lhs = region.expression.split(":=", 1)[0].strip()
            if "(" not in lhs and lhs:
                comments.setdefault(lhs, comment)
    return comments


def _prepare_kompas_params(
    worksheet: Worksheet,
    *,
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "all",
    unit_map: Mapping[str, str] | None = None,
    convert_to_cad_units: bool = True,
) -> list[CadParameter]:
    raw_params = extract_worksheet_cad_parameters(worksheet, names=names, role=role)
    comments = _collect_region_comments(worksheet)
    umap = dict(unit_map or {})
    prepared: list[CadParameter] = []
    for p in raw_params:
        target_u = umap.get(p.name, "").strip()
        if target_u or convert_to_cad_units:
            p = convert_parameter_for_cad(
                p,
                target_unit=target_u,
                default_length_unit="mm" if convert_to_cad_units else "",
                default_angle_unit="deg" if convert_to_cad_units else "",
            )
        if not p.comment and p.name in comments:
            p = p.model_copy(update={"comment": comments[p.name]})
        prepared.append(p)
    return prepared


def build_kompas_variables_csv_bytes(
    params: Sequence[CadParameter],
    *,
    delimiter: str = ";",
    decimal_comma: bool = False,
    unit_lang: Literal["ru", "en"] = "ru",
    include_bom: bool = True,
) -> bytes:
    """Serialize KOMPAS-3D external variables table to CSV bytes."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\r\n")
    writer.writerow(KOMPAS_TABLE_HEADERS)
    for p in params:
        num_str = _fmt_num_csv(p.value)
        if decimal_comma:
            num_str = num_str.replace(".", ",")
        expr_str = _clean_kompas_expression(p, num_str)
        unit_disp = _format_unit_display(p.unit, unit_lang=unit_lang)
        comment_clean = (p.comment or "").replace("\r", " ").replace("\n", " ").strip()
        writer.writerow([p.name, expr_str, num_str, unit_disp, "Да", comment_clean])
    text = buf.getvalue()
    encoding = "utf-8-sig" if include_bom else "utf-8"
    return text.encode(encoding)


def build_kompas_variables_xlsx_bytes(
    params: Sequence[CadParameter],
    *,
    title: str = "Переменные КОМПАС-3D",
    unit_lang: Literal["ru", "en"] = "ru",
) -> bytes:
    """Build a strict monochrome business OOXML `.xlsx` KOMPAS-3D external variables table."""
    table_rows: list[list[Any]] = [list(KOMPAS_TABLE_HEADERS)]
    for p in params:
        unit_disp = _format_unit_display(p.unit, unit_lang=unit_lang)
        comment_clean = (p.comment or "").replace("\r", " ").replace("\n", " ").strip()
        expr_str = _clean_kompas_expression(p, _fmt_num_csv(p.value))
        expr_cell: Any = float(p.value) if expr_str == _fmt_num_csv(p.value) else expr_str
        table_rows.append([p.name, expr_cell, float(p.value), unit_disp, "Да", comment_clean])

    col_widths = [18.0, 15.0, 15.0, 12.0, 11.0, 38.0]
    for row in table_rows:
        for ci, val in enumerate(row):
            s_len = len(f"{val:.6g}" if isinstance(val, float) else str(val))
            col_widths[ci] = max(col_widths[ci], min(54.0, float(s_len) + 4.0))

    ws = etree.Element(f"{{{_SS_NS}}}worksheet", nsmap={None: _SS_NS})
    views = etree.SubElement(ws, f"{{{_SS_NS}}}sheetViews")
    view = etree.SubElement(views, f"{{{_SS_NS}}}sheetView", tabSelected="1", workbookViewId="0")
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
    for r_idx, row in enumerate(table_rows, start=1):
        row_el = etree.SubElement(sheet_data, f"{{{_SS_NS}}}row", r=str(r_idx))
        for c_idx, val in enumerate(row, start=1):
            ref = f"{_index_to_col(c_idx)}{r_idx}"
            if r_idx == 1:
                c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, s="1", t="inlineStr")
                is_el = etree.SubElement(c_el, f"{{{_SS_NS}}}is")
                t_el = etree.SubElement(is_el, f"{{{_SS_NS}}}t")
                t_el.text = str(val)
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, s="2")
                v_el = etree.SubElement(c_el, f"{{{_SS_NS}}}v")
                v_el.text = f"{float(val):.12g}"
            else:
                c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, s="2", t="inlineStr")
                is_el = etree.SubElement(c_el, f"{{{_SS_NS}}}is")
                t_el = etree.SubElement(is_el, f"{{{_SS_NS}}}t")
                t_el.text = str(val)

    last_col = _index_to_col(len(KOMPAS_TABLE_HEADERS))
    etree.SubElement(ws, f"{{{_SS_NS}}}autoFilter", ref=f"A1:{last_col}{max(1, len(table_rows))}")

    sheet_xml = etree.tostring(ws, xml_declaration=True, encoding="UTF-8", standalone="yes")
    styles_xml = _build_business_styles_xml()

    wb = etree.Element(f"{{{_SS_NS}}}workbook", nsmap={None: _SS_NS, "r": _R_NS})
    sheets = etree.SubElement(wb, f"{{{_SS_NS}}}sheets")
    safe_sheet = re.sub(r'[:\\/?*\[\]]+', " ", title).strip()[:31] or "Переменные"
    etree.SubElement(sheets, f"{{{_SS_NS}}}sheet", name=safe_sheet, sheetId="1", **{f"{{{_R_NS}}}id": "rId1"})
    wb_xml = etree.tostring(wb, xml_declaration=True, encoding="UTF-8", standalone="yes")

    wb_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    etree.SubElement(
        wb_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet",
        Target="worksheets/sheet1.xml",
    )
    etree.SubElement(
        wb_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId2",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
        Target="styles.xml",
    )
    wb_rels_xml = etree.tostring(wb_rels, xml_declaration=True, encoding="UTF-8", standalone="yes")

    root_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    etree.SubElement(
        root_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        Target="xl/workbook.xml",
    )
    root_rels_xml = etree.tostring(root_rels, xml_declaration=True, encoding="UTF-8", standalone="yes")

    ct = etree.Element(f"{{{_CT_NS}}}Types", nsmap={None: _CT_NS})
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="xml", ContentType="application/xml")
    etree.SubElement(
        ct,
        f"{{{_CT_NS}}}Override",
        PartName="/xl/workbook.xml",
        ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    )
    etree.SubElement(
        ct,
        f"{{{_CT_NS}}}Override",
        PartName="/xl/worksheets/sheet1.xml",
        ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
    )
    etree.SubElement(
        ct,
        f"{{{_CT_NS}}}Override",
        PartName="/xl/styles.xml",
        ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml",
    )
    ct_xml = etree.tostring(ct, xml_declaration=True, encoding="UTF-8", standalone="yes")

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return out.getvalue()


def export_kompas_variables_table(
    worksheet: Worksheet,
    *,
    file_format: Literal["csv", "xlsx"] = "csv",
    output_path: str | pathlib.Path | None = None,
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "all",
    unit_map: Mapping[str, str] | None = None,
    unit_lang: Literal["ru", "en"] = "ru",
    convert_to_cad_units: bool = True,
    decimal_comma: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """Export worksheet parameters as a KOMPAS-3D external variables table (`.csv` or `.xlsx`)."""
    fmt = file_format.lower().strip()
    if fmt not in ("csv", "xlsx"):
        raise CadBridgeError(f"Unsupported KOMPAS-3D table format '{file_format}'. Expected 'csv' or 'xlsx'.")

    params = _prepare_kompas_params(
        worksheet,
        names=names,
        role=role,
        unit_map=unit_map,
        convert_to_cad_units=convert_to_cad_units,
    )
    if fmt == "xlsx":
        raw = build_kompas_variables_xlsx_bytes(
            params,
            title=worksheet.title or "Переменные КОМПАС-3D",
            unit_lang=unit_lang,
        )
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        raw = build_kompas_variables_csv_bytes(
            params,
            delimiter=";",
            decimal_comma=decimal_comma,
            unit_lang=unit_lang,
            include_bom=True,
        )
        media_type = "text/csv; charset=utf-8"

    if output_path is not None:
        out = pathlib.Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(raw)

    meta: dict[str, Any] = {
        "format": "kompas3d",
        "file_format": fmt,
        "media_type": media_type,
        "count": len(params),
        "bytes": len(raw),
        "parameters": [p.model_dump() for p in params],
    }
    if output_path is not None:
        meta["output_path"] = str(output_path)
    return raw, meta


def _rows_to_kompas_records(rows: list[list[Any]]) -> list[dict[str, Any]]:
    """Convert raw table rows (header + data) into normalized KOMPAS variable records."""
    if not rows:
        return []
    header_idx = -1
    col_map: dict[int, str] = {}
    for i, row in enumerate(rows[:10]):
        candidate: dict[int, str] = {}
        for j, cell in enumerate(row):
            key = _HEADER_ALIASES.get(str(cell or "").strip().lower())
            if key and key not in candidate.values():
                candidate[j] = key
        if "name" in candidate.values() and ("value" in candidate.values() or "expression" in candidate.values()):
            header_idx = i
            col_map = candidate
            break

    if header_idx < 0:
        raise CadBridgeError(
            "Unable to recognize KOMPAS-3D variables table headers. "
            "Expected columns including 'Имя' (Name) and 'Значение' (Value) or 'Выражение' (Expression)."
        )

    records: list[dict[str, Any]] = []
    for row in rows[header_idx + 1 :]:
        if not row or all(str(c or "").strip() == "" for c in row):
            continue
        rec: dict[str, Any] = {}
        for j, field in col_map.items():
            rec[field] = row[j] if j < len(row) else ""
        name = str(rec.get("name") or "").strip()
        if not name:
            continue
        val = _parse_float_token(rec.get("value"))
        if val is None:
            val = _parse_float_token(rec.get("expression"))
        if val is None:
            val = _safe_eval_arithmetic(str(rec.get("expression") or ""))
        if val is None:
            continue
        raw_unit = str(rec.get("unit") or "").strip()
        unit = _parse_unit_token(raw_unit)
        comment = str(rec.get("comment") or "").strip()
        external = _parse_external_flag(rec.get("external"))
        records.append(
            {
                "name": name,
                "value": val,
                "unit": unit,
                "unit_raw": raw_unit,
                "comment": comment,
                "external": external,
                "expression": str(rec.get("expression") or "").strip(),
            }
        )
    return records


def parse_kompas_variables_csv(data: bytes) -> list[dict[str, Any]]:
    """Parse a KOMPAS-3D variables table CSV (`utf-8-sig`, `utf-8`, or `cp1251`)."""
    text = ""
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        raise CadBridgeError("Unable to decode CSV file (tried utf-8-sig, utf-8, cp1251).")

    first_line = next((ln for ln in text.splitlines() if ln.strip()), "")
    delim = ";" if first_line.count(";") >= max(first_line.count(","), first_line.count("\t")) else (
        "\t" if first_line.count("\t") > first_line.count(",") else ","
    )
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [list(r) for r in reader]
    return _rows_to_kompas_records(rows)


def _col_letters_to_index(col_str: str) -> int:
    idx = 0
    for ch in col_str:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return max(0, idx - 1)


_SAFE_XLSX_XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)
_MAX_KOMPAS_XLSX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024


def parse_kompas_variables_xlsx(data: bytes) -> list[dict[str, Any]]:
    """Parse a KOMPAS-3D variables table `.xlsx` using pure stdlib `zipfile` + `lxml.etree`."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except Exception as exc:
        raise CadBridgeError(f"Invalid .xlsx archive: {exc}") from exc

    with zf:
        total_uncomp = sum(info.file_size for info in zf.infolist())
        if total_uncomp > _MAX_KOMPAS_XLSX_UNCOMPRESSED_BYTES:
            raise CadBridgeError("XLSX uncompressed size exceeds safety limit.")
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = etree.fromstring(zf.read("xl/sharedStrings.xml"), parser=_SAFE_XLSX_XML_PARSER)
            for si in ss_root.findall(f"{{{_SS_NS}}}si"):
                shared_strings.append("".join(t.text or "" for t in si.iter(f"{{{_SS_NS}}}t")))

        sheet_candidates = sorted(
            n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        if not sheet_candidates:
            raise CadBridgeError("No worksheet XML found inside .xlsx archive.")

        ws_root = etree.fromstring(zf.read(sheet_candidates[0]), parser=_SAFE_XLSX_XML_PARSER)
        rows: list[list[Any]] = []
        for row_el in ws_root.iter(f"{{{_SS_NS}}}row"):
            cells: dict[int, Any] = {}
            max_col = -1
            for c_el in row_el.findall(f"{{{_SS_NS}}}c"):
                ref = c_el.get("r") or ""
                col_letters = "".join(ch for ch in ref if ch.isalpha())
                c_idx = _col_letters_to_index(col_letters) if col_letters else (max_col + 1)
                max_col = max(max_col, c_idx)
                t_attr = c_el.get("t") or ""
                if t_attr == "inlineStr":
                    txt = "".join(t.text or "" for t in c_el.iter(f"{{{_SS_NS}}}t"))
                    cells[c_idx] = txt
                elif t_attr == "s":
                    v_el = c_el.find(f"{{{_SS_NS}}}v")
                    s_idx = int(v_el.text) if (v_el is not None and v_el.text and v_el.text.isdigit()) else -1
                    cells[c_idx] = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                elif t_attr == "str":
                    v_el = c_el.find(f"{{{_SS_NS}}}v")
                    cells[c_idx] = v_el.text if v_el is not None and v_el.text is not None else ""
                else:
                    v_el = c_el.find(f"{{{_SS_NS}}}v")
                    if v_el is None or v_el.text is None:
                        cells[c_idx] = ""
                    else:
                        parsed = _parse_float_token(v_el.text)
                        cells[c_idx] = parsed if parsed is not None else v_el.text
            if max_col >= 0:
                rows.append([cells.get(k, "") for k in range(max_col + 1)])
    return _rows_to_kompas_records(rows)


def _format_assignment_rhs(value: float, unit: str) -> str:
    num = _fmt_num_csv(value)
    return f"{num}*{unit}" if unit else num


def import_kompas_variables_table(
    worksheet: Worksheet,
    source: bytes | str | pathlib.Path,
    *,
    file_format: Literal["auto", "csv", "xlsx"] = "auto",
    names: Sequence[str] | None = None,
    only_inputs: bool = False,
    add_missing: bool = False,
    recalculate: bool = True,
) -> tuple[Worksheet, dict[str, Any]]:
    """Import a KOMPAS-3D variables table (`.csv` or `.xlsx`) into an OpenMath worksheet."""
    if isinstance(source, (str, pathlib.Path)):
        src_path = pathlib.Path(source)
        data = src_path.read_bytes()
        inferred = src_path.suffix.lower().lstrip(".")
    else:
        data = bytes(source)
        inferred = ""

    fmt = file_format.lower().strip()
    if fmt == "auto":
        if inferred in ("csv", "xlsx"):
            fmt = inferred
        elif data[:2] == b"PK":
            fmt = "xlsx"
        else:
            fmt = "csv"

    if fmt == "xlsx":
        records = parse_kompas_variables_xlsx(data)
    elif fmt == "csv":
        records = parse_kompas_variables_csv(data)
    else:
        raise CadBridgeError(f"Unsupported KOMPAS-3D import format '{file_format}'. Expected auto|csv|xlsx.")

    wanted = set(names) if names is not None else None
    ureg = get_ureg()
    ws = copy.deepcopy(worksheet)

    # Index existing math definitions by name/alias
    region_by_name: dict[str, Region] = {}
    for region in ws.sorted_regions():
        if region.kind != "math":
            continue
        if region.alias and region.alias.strip():
            region_by_name[region.alias.strip()] = region
        if ":=" in region.expression:
            lhs = region.expression.split(":=", 1)[0].strip()
            if "(" not in lhs and lhs:
                region_by_name.setdefault(lhs, region)

    updated: list[str] = []
    added: list[str] = []
    skipped: list[str] = []
    warnings: list[str] = []

    for rec in records:
        name = rec["name"]
        if wanted is not None and name not in wanted:
            continue
        val = float(rec["value"])
        unit = rec["unit"]
        comment = rec["comment"]

        reg = region_by_name.get(name)
        if reg is not None:
            if only_inputs and reg.alias_role != "input":
                skipped.append(name)
                continue
            target_unit = (reg.result_unit or "").strip()
            final_val = val
            final_unit = unit
            if unit and target_unit:
                try:
                    q_in = make_quantity(val, unit)
                    q_out = q_in.to(normalize_unit_expr(target_unit))
                    final_val = float(q_out.magnitude)
                    final_unit = format_unit_short(target_unit)
                except Exception:
                    warnings.append(f"Unit mismatch for '{name}': table '{unit}' vs sheet '{target_unit}', kept table unit.")
            elif unit:
                # Validate Pint unit token gracefully
                try:
                    _ = ureg.parse_units(unit)
                except Exception:
                    warnings.append(f"Unrecognized unit '{unit}' for '{name}'; kept raw unit string.")

            if ":=" in reg.expression:
                lhs = reg.expression.split(":=", 1)[0].strip()
            else:
                lhs = name
            reg.expression = f"{lhs} := {_format_assignment_rhs(final_val, final_unit)}"
            reg.latex = ""
            reg.result = None
            if comment:
                reg.comment = comment
            if final_unit:
                reg.result_unit = final_unit
            updated.append(name)
        elif add_missing:
            # Append new region cleanly below existing sheet content
            max_y = max((r.y for r in ws.regions), default=20.0)
            new_reg = Region(
                id=f"kmp_{len(ws.regions) + 1}_{name}",
                kind="math",
                x=24.0,
                y=max_y + 34.0,
                expression=f"{name} := {_format_assignment_rhs(val, unit)}",
                operator="define",
                alias=name,
                alias_role="input",
                result_unit=unit,
                comment=comment,
            )
            ws.regions.append(new_reg)
            region_by_name[name] = new_reg
            added.append(name)
        else:
            skipped.append(name)

    if recalculate:
        ws = evaluate_worksheet(ws)

    report: dict[str, Any] = {
        "format": "kompas3d",
        "file_format": fmt,
        "parsed_count": len(records),
        "updated": updated,
        "added": added,
        "skipped": skipped,
        "warnings": warnings,
        "recalculated": bool(recalculate),
    }
    return ws, report

"""Excel (.xlsx) and CSV variant table I/O + business-style `summary.xlsx` writer (zero external Excel deps).

Uses pure OOXML (`zipfile` + `lxml.etree`) with classic black-and-white business styling:
- White background (no colored or shaded fills)
- Black text, bold header row with units
- Thin black borders on all cells
- Auto-computed column widths and frozen header row
"""

from __future__ import annotations

import csv
import io
import json
import math
import pathlib
import re
import zipfile
from typing import Any

from lxml import etree

from openmath.engine.excel_io import read_xlsx_rows

_SS_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

_HEADER_UNIT_RE = re.compile(r"^(.*?)\s*[\[\(]\s*([^\[\]\(\)]+?)\s*[\]\)]\s*$")
_VARIANT_NAME_COLS = frozenset({"variant", "name", "вариант", "название", "label"})


def _index_to_col(idx: int) -> str:
    idx += 1
    chars: list[str] = []
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _split_header_and_unit(raw_header: str) -> tuple[str, str]:
    s = (raw_header or "").strip()
    m = _HEADER_UNIT_RE.match(s)
    if m and m.group(1).strip():
        return m.group(1).strip(), m.group(2).strip()
    return s, ""


def _parse_cell_to_variant_input(raw_val: Any, col_unit: str) -> Any:
    if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
        f = float(raw_val)
        if col_unit:
            return {"value": f, "units": col_unit}
        return int(f) if f.is_integer() else f

    text = str(raw_val).strip()
    if text == "":
        return None

    # Try plain numeric string (support Russian decimal comma)
    try:
        f = float(text.replace(",", "."))
        if col_unit:
            return {"value": f, "units": col_unit}
        return int(f) if f.is_integer() else f
    except ValueError:
        pass

    # If cell already has unit or expression (e.g. '18 kW' or '25 МПа'), keep it as string
    return text


def _rows_to_variants(rows: list[list[Any]]) -> list[dict[str, Any]]:
    non_empty = [r for r in rows if any(str(c).strip() != "" for c in r)]
    if len(non_empty) < 2:
        return []

    headers = [str(c).strip() for c in non_empty[0]]
    col_specs = [_split_header_and_unit(h) for h in headers]

    name_col_idx: int | None = None
    for idx, (col_name, _) in enumerate(col_specs):
        if col_name.lower() in _VARIANT_NAME_COLS:
            name_col_idx = idx
            break

    variants: list[dict[str, Any]] = []
    for row_num, row in enumerate(non_empty[1:], start=1):
        label = ""
        if name_col_idx is not None and name_col_idx < len(row):
            label = str(row[name_col_idx]).strip()
        if not label:
            label = f"Вариант {row_num}"

        inputs: dict[str, Any] = {}
        for c_idx, (col_name, col_unit) in enumerate(col_specs):
            if c_idx == name_col_idx or not col_name:
                continue
            if c_idx >= len(row):
                continue
            parsed = _parse_cell_to_variant_input(row[c_idx], col_unit)
            if parsed is not None:
                inputs[col_name] = parsed

        variants.append({"name": label, "inputs": inputs})
    return variants


def load_variants_file(
    path: str | pathlib.Path,
    *,
    sheet: str | int = "",
) -> list[dict[str, Any]]:
    """Load batch calculation variants from `.json`, `.csv`, or `.xlsx`."""
    p = pathlib.Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Variants file not found: {p}")

    ext = p.suffix.lower()
    if ext == ".json":
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(data, list):
            raise ValueError(f"JSON variants file '{p.name}' must contain a list of variant objects.")
        return data

    if ext == ".xlsx":
        rows = read_xlsx_rows(p, sheet=sheet)
        return _rows_to_variants(rows)

    if ext in (".csv", ".tsv", ".txt"):
        text = p.read_text(encoding="utf-8-sig")
        first = text.splitlines()[0] if text.splitlines() else ""
        delim = ";" if first.count(";") > first.count(",") else ("\t" if "\t" in first else ",")
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        return _rows_to_variants(rows)

    raise ValueError(f"Unsupported variants file extension '{ext}'. Expected .json, .csv, or .xlsx.")


def _build_business_styles_xml() -> bytes:
    """Build strict classic black-and-white styles.xml (white bg, black text, thin black borders)."""
    ss = etree.Element(f"{{{_SS_NS}}}styleSheet", nsmap={None: _SS_NS})

    fonts = etree.SubElement(ss, f"{{{_SS_NS}}}fonts", count="2")
    # Font 0: regular black 11pt Calibri
    f0 = etree.SubElement(fonts, f"{{{_SS_NS}}}font")
    etree.SubElement(f0, f"{{{_SS_NS}}}sz", val="11")
    etree.SubElement(f0, f"{{{_SS_NS}}}color", rgb="FF000000")
    etree.SubElement(f0, f"{{{_SS_NS}}}name", val="Calibri")
    # Font 1: bold black 11pt Calibri (headers)
    f1 = etree.SubElement(fonts, f"{{{_SS_NS}}}font")
    etree.SubElement(f1, f"{{{_SS_NS}}}b")
    etree.SubElement(f1, f"{{{_SS_NS}}}sz", val="11")
    etree.SubElement(f1, f"{{{_SS_NS}}}color", rgb="FF000000")
    etree.SubElement(f1, f"{{{_SS_NS}}}name", val="Calibri")

    # Fills: strictly no colored/gray shading (required 2 built-in entries only)
    fills = etree.SubElement(ss, f"{{{_SS_NS}}}fills", count="2")
    fill0 = etree.SubElement(fills, f"{{{_SS_NS}}}fill")
    etree.SubElement(fill0, f"{{{_SS_NS}}}patternFill", patternType="none")
    fill1 = etree.SubElement(fills, f"{{{_SS_NS}}}fill")
    etree.SubElement(fill1, f"{{{_SS_NS}}}patternFill", patternType="gray125")

    # Borders: 0=none, 1=thin black on all 4 sides
    borders = etree.SubElement(ss, f"{{{_SS_NS}}}borders", count="2")
    b0 = etree.SubElement(borders, f"{{{_SS_NS}}}border")
    for side in ("left", "right", "top", "bottom", "diagonal"):
        etree.SubElement(b0, f"{{{_SS_NS}}}{side}")
    b1 = etree.SubElement(borders, f"{{{_SS_NS}}}border")
    for side in ("left", "right", "top", "bottom"):
        s_el = etree.SubElement(b1, f"{{{_SS_NS}}}{side}", style="thin")
        etree.SubElement(s_el, f"{{{_SS_NS}}}color", rgb="FF000000")
    etree.SubElement(b1, f"{{{_SS_NS}}}diagonal")

    cell_style_xfs = etree.SubElement(ss, f"{{{_SS_NS}}}cellStyleXfs", count="1")
    etree.SubElement(cell_style_xfs, f"{{{_SS_NS}}}xf", numFmtId="0", fontId="0", fillId="0", borderId="0")

    # Cell formats:
    # 0 = default
    # 1 = bold header, centered, wrapText, thin black border
    # 2 = regular text cell, left-aligned, thin black border
    # 3 = regular numeric cell, right-aligned, thin black border
    cell_xfs = etree.SubElement(ss, f"{{{_SS_NS}}}cellXfs", count="4")
    etree.SubElement(cell_xfs, f"{{{_SS_NS}}}xf", numFmtId="0", fontId="0", fillId="0", borderId="0", xfId="0")

    xf_hdr = etree.SubElement(
        cell_xfs,
        f"{{{_SS_NS}}}xf",
        numFmtId="0",
        fontId="1",
        fillId="0",
        borderId="1",
        xfId="0",
        applyFont="1",
        applyBorder="1",
        applyAlignment="1",
    )
    etree.SubElement(xf_hdr, f"{{{_SS_NS}}}alignment", horizontal="center", vertical="center", wrapText="1")

    xf_txt = etree.SubElement(
        cell_xfs,
        f"{{{_SS_NS}}}xf",
        numFmtId="0",
        fontId="0",
        fillId="0",
        borderId="1",
        xfId="0",
        applyFont="1",
        applyBorder="1",
        applyAlignment="1",
    )
    etree.SubElement(xf_txt, f"{{{_SS_NS}}}alignment", horizontal="left", vertical="center")

    xf_num = etree.SubElement(
        cell_xfs,
        f"{{{_SS_NS}}}xf",
        numFmtId="0",
        fontId="0",
        fillId="0",
        borderId="1",
        xfId="0",
        applyFont="1",
        applyBorder="1",
        applyAlignment="1",
    )
    etree.SubElement(xf_num, f"{{{_SS_NS}}}alignment", horizontal="right", vertical="center")

    return etree.tostring(ss, xml_declaration=True, encoding="UTF-8", standalone=True)


def write_summary_xlsx(
    path: str | pathlib.Path,
    summary: list[dict[str, Any]],
    *,
    sheet_name: str = "Сводка",
) -> pathlib.Path:
    """Write a clean classic-business `summary.xlsx` report for `batch_variants`."""
    p = pathlib.Path(path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    safe_sheet = (sheet_name or "Summary").strip()[:31]

    # Collect ordered input and output columns with their units
    input_keys: list[str] = []
    input_units: dict[str, str] = {}
    output_keys: list[str] = []
    output_units: dict[str, str] = {}

    for row in summary:
        for k, v in (row.get("inputs") or {}).items():
            if k not in input_keys:
                input_keys.append(k)
            if isinstance(v, dict) and v.get("units") and not input_units.get(k):
                input_units[k] = str(v["units"])
        for k, info in (row.get("outputs") or {}).items():
            if k not in output_keys:
                output_keys.append(k)
            if isinstance(info, dict) and info.get("unit") and not output_units.get(k):
                output_units[k] = str(info["unit"])

    headers: list[str] = ["Вариант"]
    for k in input_keys:
        u = input_units.get(k, "")
        headers.append(f"{k} [{u}]" if u else k)
    for k in output_keys:
        u = output_units.get(k, "")
        headers.append(f"{k} [{u}]" if u else k)

    table_rows: list[list[Any]] = [headers]
    for row in summary:
        vals: list[Any] = [str(row.get("variant") or "")]
        in_map = row.get("inputs") or {}
        for k in input_keys:
            raw_v = in_map.get(k, "")
            if isinstance(raw_v, dict) and "value" in raw_v:
                vals.append(raw_v["value"])
            else:
                vals.append(raw_v)
        out_map = row.get("outputs") or {}
        for k in output_keys:
            info = out_map.get(k)
            if isinstance(info, dict):
                v = info.get("value")
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                    vals.append(float(v))
                else:
                    vals.append(str(info.get("display") or ("" if v is None else v)))
            else:
                vals.append("" if info is None else str(info))
        table_rows.append(vals)

    # Compute auto column widths
    col_widths: list[float] = []
    num_cols = len(headers)
    for c_i in range(num_cols):
        max_len = max(
            (len(f"{r[c_i]:.6g}" if isinstance(r[c_i], float) else str(r[c_i])) for r in table_rows),
            default=10,
        )
        col_widths.append(min(44.0, max(12.0, float(max_len) + 4.0)))

    # Build worksheet XML
    ws = etree.Element(f"{{{_SS_NS}}}worksheet", nsmap={None: _SS_NS})

    # Freeze top header row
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
        row_attrs = {"r": str(r_idx)}
        if r_idx == 1:
            row_attrs["ht"] = "24"
            row_attrs["customHeight"] = "1"
        row_el = etree.SubElement(sheet_data, f"{{{_SS_NS}}}row", **row_attrs)
        for c_idx, val in enumerate(row):
            ref = f"{_index_to_col(c_idx)}{r_idx}"
            if r_idx == 1:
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
                t_el.text = str(val)

    if num_cols > 0 and len(table_rows) > 0:
        last_ref = f"{_index_to_col(num_cols - 1)}{len(table_rows)}"
        etree.SubElement(ws, f"{{{_SS_NS}}}autoFilter", ref=f"A1:{last_ref}")

    wb = etree.Element(f"{{{_SS_NS}}}workbook", nsmap={None: _SS_NS, "r": _R_NS})
    sheets_el = etree.SubElement(wb, f"{{{_SS_NS}}}sheets")
    sh_el = etree.SubElement(sheets_el, f"{{{_SS_NS}}}sheet", name=safe_sheet, sheetId="1")
    sh_el.set(f"{{{_R_NS}}}id", "rId1")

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

    root_rels = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})
    etree.SubElement(
        root_rels,
        f"{{{_REL_NS}}}Relationship",
        Id="rId1",
        Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        Target="xl/workbook.xml",
    )

    ct = etree.Element(f"{{{_CT_NS}}}Types", nsmap={None: _CT_NS})
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Default", Extension="xml", ContentType="application/xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/workbook.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/worksheets/sheet1.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml")
    etree.SubElement(ct, f"{{{_CT_NS}}}Override", PartName="/xl/styles.xml", ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml")

    def _ser(el: etree._Element) -> bytes:
        return etree.tostring(el, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _ser(ct))
        zf.writestr("_rels/.rels", _ser(root_rels))
        zf.writestr("xl/workbook.xml", _ser(wb))
        zf.writestr("xl/_rels/workbook.xml.rels", _ser(wb_rels))
        zf.writestr("xl/styles.xml", _build_business_styles_xml())
        zf.writestr("xl/worksheets/sheet1.xml", _ser(ws))
    return p

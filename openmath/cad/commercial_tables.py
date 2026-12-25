"""Parametric table exporters for commercial MCAD systems: SolidWorks, Autodesk Inventor, T-FLEX CAD.

Supports:
- SolidWorks Design Table (tab-delimited ``.txt`` and classic business OOXML ``.xlsx`` via ``openmath.excel_io``)
- Autodesk Inventor Parameters XML (``.xml`` with Pint-mapped ``typeCode`` units)
- T-FLEX CAD Variables table (``.txt`` UTF-8)

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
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
    is_angle_unit,
    is_length_unit,
)
from openmath.cad.sync import extract_worksheet_cad_parameters
from openmath.excel_io import (
    _CT_NS,
    _R_NS,
    _REL_NS,
    _SS_NS,
    _build_business_styles_xml,
    _index_to_col,
)
from openmath.models import Worksheet

COMMERCIAL_TABLE_FORMATS: tuple[str, ...] = ("solidworks", "inventor", "tflex")

_SAFE_VAR_RE = re.compile(r"[^A-Za-zА-Яа-яЁё0-9_]+")


def _fmt_num(val: float) -> str:
    if val == 0.0:
        return "0"
    return f"{float(val):.12g}"


def _prepare_parameters(
    worksheet: Worksheet,
    *,
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "all",
    unit_map: Mapping[str, str] | None = None,
) -> list[CadParameter]:
    raw_params = extract_worksheet_cad_parameters(worksheet, names=names, role=role)
    converted: list[CadParameter] = []
    umap = dict(unit_map or {})
    for p in raw_params:
        target_u = umap.get(p.name)
        converted.append(
            convert_parameter_for_cad(
                p,
                target_unit=target_u,
                default_length_unit="mm",
                default_angle_unit="deg",
            )
        )
    return converted


def _inventor_type_code(unit: str) -> tuple[str, str]:
    """Map Pint unit string to Autodesk Inventor (typeName, typeCode)."""
    u = (unit or "").strip()
    if not u:
        return ("Unitless", "ul")
    if is_length_unit(u):
        return ("Length", "Length")
    if is_angle_unit(u):
        return ("Angle", "Angle")
    low = u.lower()
    if any(tok in low for tok in ("pa", "bar", "psi")):
        return ("Pressure", "Pressure")
    if low in ("n", "kn", "mn", "kgf", "tf", "lbf"):
        return ("Force", "Force")
    if low in ("kg", "g", "mg", "tonne", "metric_ton"):
        return ("Mass", "Mass")
    if low in ("s", "min", "hour", "hr", "ms"):
        return ("Time", "Time")
    return ("Text", "ul")


def build_solidworks_design_table_txt(
    params: Sequence[CadParameter],
    *,
    title: str = "OpenMath Part",
    configuration: str = "Default",
    variants: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Build a SolidWorks Design Table as tab-delimited text (.txt)."""
    headers = ["Configuration"] + [
        f"{p.name} [{p.unit}]" if p.unit else p.name for p in params
    ] + ["$USER_NOTES"]

    rows: list[list[str]] = [headers]
    default_vals = [configuration] + [_fmt_num(p.value) for p in params] + [title]
    rows.append(default_vals)

    if variants:
        for idx, var in enumerate(variants, start=1):
            cfg_name = str(var.get("name") or f"Config_{idx}")
            overrides = var.get("values") or var.get("inputs") or var
            row_vals = [cfg_name]
            for p in params:
                v = overrides.get(p.name, p.value) if isinstance(overrides, Mapping) else p.value
                if isinstance(v, Mapping) and "value" in v:
                    v = v["value"]
                row_vals.append(_fmt_num(float(v)) if isinstance(v, (int, float)) else str(v))
            row_vals.append(f"{title} ({cfg_name})")
            rows.append(row_vals)

    return "\n".join("\t".join(r) for r in rows) + "\n"


def build_solidworks_design_table_xlsx_bytes(
    params: Sequence[CadParameter],
    *,
    title: str = "OpenMath Part",
    configuration: str = "Default",
    variants: Sequence[Mapping[str, Any]] | None = None,
) -> bytes:
    """Build a classic business-styled SolidWorks Design Table `.xlsx` using pure OOXML (`openmath.excel_io`)."""
    headers = ["Configuration"] + [
        f"{p.name} [{p.unit}]" if p.unit else p.name for p in params
    ] + ["$USER_NOTES"]

    table_rows: list[list[Any]] = [headers]
    table_rows.append([configuration] + [float(p.value) for p in params] + [title])

    if variants:
        for idx, var in enumerate(variants, start=1):
            cfg_name = str(var.get("name") or f"Config_{idx}")
            overrides = var.get("values") or var.get("inputs") or var
            row_vals: list[Any] = [cfg_name]
            for p in params:
                v = overrides.get(p.name, p.value) if isinstance(overrides, Mapping) else p.value
                if isinstance(v, Mapping) and "value" in v:
                    v = v["value"]
                row_vals.append(float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v))
            row_vals.append(f"{title} ({cfg_name})")
            table_rows.append(row_vals)

    num_cols = len(headers)
    col_widths: list[float] = []
    for c_i in range(num_cols):
        max_len = max(
            (len(f"{r[c_i]:.6g}" if isinstance(r[c_i], float) else str(r[c_i])) for r in table_rows),
            default=10,
        )
        col_widths.append(min(40.0, max(14.0, float(max_len) + 4.0)))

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

    wb = etree.Element(f"{{{_SS_NS}}}workbook", nsmap={None: _SS_NS, "r": _R_NS})
    sheets_el = etree.SubElement(wb, f"{{{_SS_NS}}}sheets")
    sh_el = etree.SubElement(sheets_el, f"{{{_SS_NS}}}sheet", name="DesignTable", sheetId="1")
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

    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _ser(ct))
        zf.writestr("_rels/.rels", _ser(root_rels))
        zf.writestr("xl/workbook.xml", _ser(wb))
        zf.writestr("xl/_rels/workbook.xml.rels", _ser(wb_rels))
        zf.writestr("xl/styles.xml", _build_business_styles_xml())
        zf.writestr("xl/worksheets/sheet1.xml", _ser(ws))
    return buf.getvalue()


def build_inventor_parameters_xml(
    params: Sequence[CadParameter],
    *,
    title: str = "OpenMath Part",
) -> bytes:
    """Build Autodesk Inventor Parameters XML (`.xml`) compatible with Inventor Parameters Import."""
    xsi_ns = "http://www.w3.org/2001/XMLSchema-instance"
    root = etree.Element("ParamWithValueList", nsmap={"xsi": xsi_ns})
    ver = etree.SubElement(root, "version")
    ver.text = "20080502"

    # Emit distinct parameter types section
    types_el = etree.SubElement(root, "parameterTypes")
    seen_types: set[str] = set()
    for p in params:
        t_name, t_code = _inventor_type_code(p.unit)
        if t_code not in seen_types:
            seen_types.add(t_code)
            t_el = etree.SubElement(types_el, "type")
            etree.SubElement(t_el, "typeName").text = t_name
            etree.SubElement(t_el, "typeCode").text = t_code

    params_el = etree.SubElement(root, "parameters")
    for p in params:
        _, t_code = _inventor_type_code(p.unit)
        item = etree.SubElement(params_el, "ParamWithValue")
        etree.SubElement(item, "name").text = p.name
        etree.SubElement(item, "typeCode").text = t_code
        val_str = f"{_fmt_num(p.value)} {p.unit}".strip() if p.unit else _fmt_num(p.value)
        etree.SubElement(item, "value").text = val_str
        etree.SubElement(item, "comment").text = p.comment or title
        etree.SubElement(item, "isKey").text = "true"

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True, standalone=True)


def build_tflex_variables_txt(
    params: Sequence[CadParameter],
    *,
    title: str = "OpenMath Part",
) -> str:
    """Build T-FLEX CAD variables table (`.txt`, UTF-8) ready for Variable Editor import."""
    lines = [
        f"// OpenMath -> T-FLEX CAD Variables ({title})",
        "// Format: <VariableName> = <NumericValue> // [unit] comment",
        "",
    ]
    for p in params:
        safe_name = _SAFE_VAR_RE.sub("_", p.name).strip("_") or "var"
        if safe_name[0].isdigit():
            safe_name = f"v_{safe_name}"
        comment_parts: list[str] = []
        if p.unit:
            comment_parts.append(f"[{p.unit}]")
        if p.comment:
            comment_parts.append(p.comment)
        suffix = f" // {' '.join(comment_parts)}" if comment_parts else ""
        lines.append(f"{safe_name} = {_fmt_num(p.value)}{suffix}")
    return "\n".join(lines) + "\n"


def export_commercial_cad_table(
    worksheet: Worksheet,
    *,
    cad_format: Literal["solidworks", "inventor", "tflex"],
    output_path: str | pathlib.Path | None = None,
    file_format: Literal["txt", "xlsx", "xml", "auto"] = "auto",
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "all",
    unit_map: Mapping[str, str] | None = None,
    variants: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Export computed OpenMath worksheet parameters for SolidWorks, Autodesk Inventor, or T-FLEX CAD."""
    fmt = str(cad_format).strip().lower()
    if fmt not in COMMERCIAL_TABLE_FORMATS:
        raise CadBridgeError(
            f"Unsupported CAD table format '{cad_format}'. Available: {', '.join(COMMERCIAL_TABLE_FORMATS)}"
        )

    params = _prepare_parameters(worksheet, names=names, role=role, unit_map=unit_map)
    title = worksheet.title or "OpenMath Worksheet"

    resolved_ext = file_format
    if resolved_ext == "auto" and output_path is not None:
        ext = pathlib.Path(output_path).suffix.lower().lstrip(".")
        if ext in ("txt", "xlsx", "xml"):
            resolved_ext = ext  # type: ignore[assignment]

    if fmt == "solidworks":
        if resolved_ext == "xlsx":
            raw = build_solidworks_design_table_xlsx_bytes(params, title=title, variants=variants)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ext_out = "xlsx"
        else:
            raw = build_solidworks_design_table_txt(params, title=title, variants=variants).encode("utf-8")
            media_type = "text/plain; charset=utf-8"
            ext_out = "txt"
    elif fmt == "inventor":
        raw = build_inventor_parameters_xml(params, title=title)
        media_type = "application/xml; charset=utf-8"
        ext_out = "xml"
    else:
        raw = build_tflex_variables_txt(params, title=title).encode("utf-8")
        media_type = "text/plain; charset=utf-8"
        ext_out = "txt"

    meta: dict[str, Any] = {
        "cad_format": fmt,
        "file_format": ext_out,
        "media_type": media_type,
        "parameter_count": len(params),
        "parameters": [p.model_dump() for p in params],
        "bytes": len(raw),
    }

    if output_path is not None:
        out = pathlib.Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(raw)
        meta["output_path"] = str(out.resolve())

    return raw, meta

"""Cross-platform bidirectional parametric bridge between OpenMath and FreeCAD (.FCStd).

Works on Windows and Linux (Astra Linux, RED OS, Ubuntu) in two modes:
1. Native FreeCAD Python API (`import FreeCAD`, `Spreadsheet::Sheet` / `App::VarSet`, `doc.recompute()`).
2. Headless standalone `.FCStd` archive engine (ZIP + `Document.xml` via `lxml.etree`) that reads
   and updates `Spreadsheet::Sheet` aliases and `App::VarSet` properties without a running GUI
   or installed FreeCAD binaries, and optionally generates a `.FCMacro` recompute script.
"""

from __future__ import annotations

import importlib
import math
import os
import pathlib
import re
import sys
import tempfile
import zipfile
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from lxml import etree

from openmath.cad.base import (
    CadBridge,
    CadDocumentError,
    CadParameter,
    CadSyncReport,
    CadUnavailableError,
    convert_parameter_for_cad,
    extract_unit_from_comment,
    normalize_cad_parameters,
)
from openmath.units import format_unit_short, parse_unit

# FreeCAD internal XML storage units by App::Property* type
FREECAD_PROPERTY_UNITS: dict[str, str] = {
    "App::PropertyLength": "mm",
    "App::PropertyDistance": "mm",
    "App::PropertyLengthConstraint": "mm",
    "App::PropertyAngle": "deg",
    "App::PropertyArea": "mm^2",
    "App::PropertyVolume": "mm^3",
    "App::PropertySpeed": "mm/s",
    "App::PropertyForce": "N",
    "App::PropertyPressure": "MPa",
    "App::PropertyMass": "kg",
    "App::PropertyFloat": "",
    "App::PropertyFloatConstraint": "",
    "App::PropertyQuantity": "",
    "App::PropertyQuantityConstraint": "mm",
    "App::PropertyInteger": "",
    "App::PropertyIntegerConstraint": "",
}

# FreeCAD Sketcher dimensional constraint Type codes -> (xml_storage_unit, display_unit)
FREECAD_SKETCH_CONSTRAINT_TYPES: dict[int, tuple[str, str]] = {
    6: ("mm", "mm"),   # Distance
    7: ("mm", "mm"),   # DistanceX
    8: ("mm", "mm"),   # DistanceY
    9: ("rad", "deg"), # Angle (stored in radians in Document.xml, displayed in degrees)
    10: ("mm", "mm"),  # Radius
    18: ("mm", "mm"),  # Diameter
}

# Key PartDesign feature types and their editable dimensional properties -> unit
FREECAD_PARTDESIGN_PROPS: dict[str, dict[str, str]] = {
    "PartDesign::Pad": {"Length": "mm", "Length2": "mm"},
    "PartDesign::Pocket": {"Length": "mm", "Length2": "mm"},
    "PartDesign::Revolution": {"Angle": "deg"},
    "PartDesign::Groove": {"Angle": "deg"},
    "PartDesign::Fillet": {"Radius": "mm"},
    "PartDesign::Chamfer": {"Size": "mm", "Size2": "mm", "Angle": "deg"},
}

_VARSET_SYSTEM_PROPS: frozenset[str] = frozenset(
    {
        "Label",
        "Label2",
        "ExpressionEngine",
        "Visibility",
        "Proxy",
        "Group",
        "Shape",
        "Placement",
    }
)

_CELL_ADDR_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
_NUM_WITH_UNIT_RE = re.compile(
    r"^\s*=?\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*?)\s*$"
)


def _format_number(val: float, *, as_int: bool = False) -> str:
    if as_int:
        return str(int(round(val)))
    if val == 0.0:
        return "0"
    return f"{float(val):.12g}"


def _parse_cell_value_and_unit(content: str) -> tuple[float | None, str, bool]:
    """Parse a FreeCAD Spreadsheet cell content into (value, unit, is_formula).

    Returns (None, '', True) if the cell holds a non-constant formula like '=B1 * 2'.
    """
    raw = (content or "").strip()
    if not raw:
        return None, "", False
    # Check plain number or number + unit (optionally prefixed with '=')
    m = _NUM_WITH_UNIT_RE.match(raw)
    if not m:
        return None, "", raw.startswith("=")
    val = float(m.group(1))
    unit_raw = m.group(2).strip()
    if not unit_raw:
        return val, "", False
    # Verify unit_raw is a valid physical unit (not arithmetic like '+ 5' or '* B2')
    if any(ch in unit_raw for ch in ("+", "=", "(", ")")) or re.search(r"\b[A-Za-z]+\d+\b", unit_raw):
        return None, "", True
    try:
        parsed = parse_unit(unit_raw)
        return val, format_unit_short(parsed), False
    except Exception:
        # Unknown trailing token: treat as formula if prefixed with '=', else raw string
        return (None, "", raw.startswith("="))


def _col_to_index(col: str) -> int:
    idx = 0
    for ch in col.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx


def _index_to_col(idx: int) -> str:
    chars: list[str] = []
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _neighbor_comment(cells_by_addr: Mapping[str, etree._Element], address: str) -> str:
    """Return left-neighbor cell text (e.g. A1 for B1) as parameter comment if present."""
    m = _CELL_ADDR_RE.match(address or "")
    if not m:
        return ""
    col_idx = _col_to_index(m.group(1))
    row_str = m.group(2)
    if col_idx <= 1:
        return ""
    left_addr = f"{_index_to_col(col_idx - 1)}{row_str}"
    left_cell = cells_by_addr.get(left_addr)
    if left_cell is None or left_cell.get("alias"):
        return ""
    text = (left_cell.get("content") or "").strip()
    if text.startswith("'"):
        text = text[1:].strip()
    return text


def _load_freecad_module(lib_path: str | pathlib.Path | None = None) -> Any | None:
    """Lazy-import FreeCAD Python module if available."""
    if lib_path:
        lp = str(pathlib.Path(lib_path).resolve())
        if lp not in sys.path:
            sys.path.insert(0, lp)
    try:
        return importlib.import_module("FreeCAD")
    except Exception:
        return None


def generate_recompute_macro(
    doc_path: str | pathlib.Path,
    params: Sequence[CadParameter] | None = None,
    *,
    output_path: str | pathlib.Path | None = None,
    save: bool = True,
) -> pathlib.Path:
    """Generate a FreeCAD `.FCMacro` script that opens, updates (optional), recomputes, and saves `.FCStd`."""
    doc_p = pathlib.Path(doc_path).resolve()
    macro_p = (
        pathlib.Path(output_path).resolve()
        if output_path is not None
        else doc_p.with_suffix(".FCMacro")
    )

    lines = [
        "# -*- coding: utf-8 -*-",
        '"""OpenMath -> FreeCAD parametric recompute macro."""',
        "",
        "import FreeCAD",
        "",
        f"DOC_PATH = {str(doc_p)!r}",
        "doc = FreeCAD.openDocument(DOC_PATH)",
    ]

    if params:
        lines.append("")
        lines.append("# Apply computed OpenMath parameters to Spreadsheet::Sheet / App::VarSet")
        lines.append("UPDATES = [")
        for p in params:
            lines.append(f"    ({p.name!r}, {float(p.value)!r}, {p.unit!r}),")
        lines.append("]")
        lines.extend(
            [
                "for obj in doc.Objects:",
                "    if obj.TypeId == 'Spreadsheet::Sheet':",
                "        for name, val, unit in UPDATES:",
                "            try:",
                "                cell = obj.getCellFromAlias(name)",
                "            except Exception:",
                "                cell = None",
                "            if cell:",
                "                expr = f'{val:.12g} {unit}'.strip() if unit else f'{val:.12g}'",
                "                obj.set(cell, expr)",
                "    elif obj.TypeId == 'App::VarSet':",
                "        for name, val, unit in UPDATES:",
                "            if hasattr(obj, name):",
                "                setattr(obj, name, val)",
            ]
        )

    lines.extend(
        [
            "",
            "doc.recompute()",
        ]
    )
    if save:
        lines.append("doc.save()")
    lines.append("FreeCAD.closeDocument(doc.Name)")
    lines.append("")

    macro_p.parent.mkdir(parents=True, exist_ok=True)
    macro_p.write_text("\n".join(lines), encoding="utf-8")
    return macro_p


def create_fcstd_template(
    output_path: str | pathlib.Path,
    params: Sequence[CadParameter] | Mapping[str, Any],
    *,
    container: Literal["spreadsheet", "varset", "both", "partdesign"] = "spreadsheet",
    sheet_name: str = "Params",
    varset_name: str = "VarSet",
    sketch_name: str = "Sketch",
    pad_name: str = "Pad",
) -> pathlib.Path:
    """Create a valid minimal FreeCAD `.FCStd` archive with Spreadsheet::Sheet, App::VarSet, or PartDesign.

    Useful for demos, parametric starter models, and deterministic round-trip tests.
    """
    out = pathlib.Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    normalized = normalize_cad_parameters(params)

    doc_el = etree.Element(
        "Document",
        attrib={"SchemaVersion": "4", "ProgramVersion": "1.0.0", "FileVersion": "1"},
    )
    objects_el = etree.SubElement(doc_el, "Objects")
    obj_data_el = etree.SubElement(doc_el, "ObjectData")

    obj_count = 0

    if container in ("spreadsheet", "both"):
        obj_count += 1
        etree.SubElement(
            objects_el,
            "Object",
            attrib={"type": "Spreadsheet::Sheet", "name": sheet_name},
        )
        od = etree.SubElement(obj_data_el, "Object", attrib={"name": sheet_name})
        props = etree.SubElement(od, "Properties", attrib={"Count": "2"})
        p_label = etree.SubElement(props, "Property", attrib={"name": "Label", "type": "App::PropertyString"})
        etree.SubElement(p_label, "String", attrib={"value": sheet_name})

        p_cells = etree.SubElement(
            props,
            "Property",
            attrib={"name": "cells", "type": "Spreadsheet::PropertySheet"},
        )
        cells_el = etree.SubElement(p_cells, "Cells")
        cell_count = 0
        for row_idx, param in enumerate(normalized, start=1):
            if param.comment:
                etree.SubElement(
                    cells_el,
                    "Cell",
                    attrib={"address": f"A{row_idx}", "content": param.comment},
                )
                cell_count += 1
            content = param.to_openmath_rhs()
            attrs = {"address": f"B{row_idx}", "content": content, "alias": param.name}
            if param.unit:
                attrs["displayUnit"] = format_unit_short(param.unit)
            etree.SubElement(cells_el, "Cell", attrib=attrs)
            cell_count += 1
        cells_el.set("Count", str(cell_count))

    if container in ("varset", "both"):
        obj_count += 1
        etree.SubElement(
            objects_el,
            "Object",
            attrib={"type": "App::VarSet", "name": varset_name},
        )
        od = etree.SubElement(obj_data_el, "Object", attrib={"name": varset_name})
        props = etree.SubElement(od, "Properties", attrib={"Count": str(len(normalized) + 1)})
        p_label = etree.SubElement(props, "Property", attrib={"name": "Label", "type": "App::PropertyString"})
        etree.SubElement(p_label, "String", attrib={"value": varset_name})

        for param in normalized:
            prop_type = _infer_varset_property_type(param)
            target_unit = FREECAD_PROPERTY_UNITS.get(prop_type, "")
            conv = convert_parameter_for_cad(param, target_unit=target_unit)
            p_attrs = {
                "name": conv.name,
                "type": prop_type,
                "group": "Base",
                "doc": conv.comment or "",
            }
            prop_el = etree.SubElement(props, "Property", attrib=p_attrs)
            if "Integer" in prop_type:
                etree.SubElement(prop_el, "Integer", attrib={"value": _format_number(conv.value, as_int=True)})
            else:
                etree.SubElement(prop_el, "Float", attrib={"value": _format_number(conv.value)})

    if container == "partdesign":
        sketch_params = [p for p in normalized if "." not in p.name]
        feature_params = [p for p in normalized if "." in p.name]

        obj_count += 1
        etree.SubElement(
            objects_el,
            "Object",
            attrib={"type": "Sketcher::SketchObject", "name": sketch_name},
        )
        od_sk = etree.SubElement(obj_data_el, "Object", attrib={"name": sketch_name})
        sk_props = etree.SubElement(od_sk, "Properties", attrib={"Count": "1"})
        p_cons = etree.SubElement(
            sk_props,
            "Property",
            attrib={"name": "Constraints", "type": "Sketcher::PropertyConstraintList"},
        )
        clist = etree.SubElement(p_cons, "ConstraintList", attrib={"count": str(len(sketch_params))})
        for idx, param in enumerate(sketch_params):
            u_short = format_unit_short(param.unit) if param.unit else ""
            if u_short in ("deg", "rad", "turn"):
                ctype = 9
                conv = convert_parameter_for_cad(param, target_unit="rad")
            else:
                ctype = 18 if param.name.lower().startswith("d") else 6
                conv = convert_parameter_for_cad(param, target_unit="mm")
            etree.SubElement(
                clist,
                "Constrain",
                attrib={
                    "Name": param.name,
                    "Type": str(ctype),
                    "Value": _format_number(conv.value),
                    "First": str(idx),
                    "IsDriving": "1",
                },
            )

        # Group qualified feature params (e.g. Pad.Length, Fillet.Radius) by object name
        by_feat: dict[str, list[tuple[str, CadParameter]]] = {}
        for fp in feature_params:
            obj_n, prop_n = fp.name.split(".", 1)
            by_feat.setdefault(obj_n, []).append((prop_n, fp))
        if not by_feat:
            by_feat[pad_name] = [("Length", CadParameter(name=f"{pad_name}.Length", value=50.0, unit="mm"))]

        for feat_name, items in by_feat.items():
            lower_n = feat_name.lower()
            if "fillet" in lower_n:
                ftype = "PartDesign::Fillet"
            elif "chamfer" in lower_n:
                ftype = "PartDesign::Chamfer"
            elif "pocket" in lower_n:
                ftype = "PartDesign::Pocket"
            elif "rev" in lower_n:
                ftype = "PartDesign::Revolution"
            else:
                ftype = "PartDesign::Pad"
            obj_count += 1
            etree.SubElement(objects_el, "Object", attrib={"type": ftype, "name": feat_name})
            od_f = etree.SubElement(obj_data_el, "Object", attrib={"name": feat_name})
            f_props = etree.SubElement(od_f, "Properties", attrib={"Count": str(len(items))})
            for prop_n, fp in items:
                unit_def = FREECAD_PARTDESIGN_PROPS.get(ftype, {}).get(prop_n, "mm")
                ptype = "App::PropertyAngle" if unit_def == "deg" else "App::PropertyLength"
                conv = convert_parameter_for_cad(fp, target_unit=unit_def)
                pe = etree.SubElement(f_props, "Property", attrib={"name": prop_n, "type": ptype})
                etree.SubElement(pe, "Float", attrib={"value": _format_number(conv.value)})

    objects_el.set("Count", str(obj_count))
    obj_data_el.set("Count", str(obj_count))

    xml_bytes = etree.tostring(doc_el, xml_declaration=True, encoding="utf-8", pretty_print=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Document.xml", xml_bytes)
    return out


def _infer_varset_property_type(param: CadParameter) -> str:
    if not param.unit:
        if float(param.value).is_integer():
            return "App::PropertyFloat"
        return "App::PropertyFloat"
    u_short = format_unit_short(param.unit)
    if u_short in ("mm", "cm", "dm", "m", "km", "µm", "um", "in"):
        return "App::PropertyLength"
    if u_short in ("deg", "rad", "turn"):
        return "App::PropertyAngle"
    if u_short in ("Pa", "kPa", "MPa", "GPa"):
        return "App::PropertyPressure"
    if u_short in ("N", "kN", "MN"):
        return "App::PropertyForce"
    if u_short in ("kg", "g", "t"):
        return "App::PropertyMass"
    return "App::PropertyFloat"


class FreeCADBridge(CadBridge):
    """Cross-platform bidirectional OpenMath <-> FreeCAD (.FCStd) bridge.

    Modes:
    - `auto`: uses native FreeCAD Python API when available, otherwise falls back seamlessly
      to the standalone headless `.FCStd` archive engine.
    - `native`: forces FreeCAD Python API (`FreeCAD.openDocument`, `doc.recompute()`).
    - `archive`: forces standalone `.FCStd` ZIP + `Document.xml` engine (zero FreeCAD install required).
    """

    backend_name = "freecad"
    supported_extensions = (".fcstd",)

    def __init__(
        self,
        *,
        mode: Literal["auto", "native", "archive"] = "auto",
        freecad_module: Any | None = None,
        freecad_lib_path: str | pathlib.Path | None = None,
        default_length_unit: str = "mm",
        default_angle_unit: str = "deg",
        unit_map: Mapping[str, str] | None = None,
        close_after: bool = True,
    ) -> None:
        self.mode = mode
        self._injected_freecad = freecad_module
        self.freecad_lib_path = freecad_lib_path
        self.default_length_unit = default_length_unit
        self.default_angle_unit = default_angle_unit
        self.unit_map: dict[str, str] = dict(unit_map or {})
        self.close_after = close_after

    def _get_native_freecad(self) -> Any | None:
        if self._injected_freecad is not None:
            return self._injected_freecad
        return _load_freecad_module(self.freecad_lib_path)

    def _resolve_active_mode(self) -> Literal["native", "archive"]:
        if self.mode == "archive":
            return "archive"
        fc = self._get_native_freecad()
        if self.mode == "native":
            if fc is None:
                raise CadUnavailableError(
                    "FreeCAD Python API module 'FreeCAD' is not available. "
                    "Pass freecad_lib_path or use mode='auto'/'archive' for headless .FCStd editing."
                )
            return "native"
        return "native" if fc is not None else "archive"

    def is_available(self) -> bool:
        if self.mode == "native":
            return self._get_native_freecad() is not None
        return True

    def diagnostics(self) -> dict[str, Any]:
        fc = self._get_native_freecad()
        info = super().diagnostics()
        info.update(
            {
                "requested_mode": self.mode,
                "active_mode": "native" if (self.mode != "archive" and fc is not None) else "archive",
                "native_freecad_available": fc is not None,
                "archive_engine_available": True,
                "platform": sys.platform,
            }
        )
        return info

    def _validate_doc_path(self, doc_path: str | pathlib.Path) -> pathlib.Path:
        p = pathlib.Path(doc_path).resolve()
        if p.suffix.lower() not in self.supported_extensions:
            raise CadDocumentError(
                f"Unsupported FreeCAD extension '{p.suffix}'. Expected '.FCStd'."
            )
        if not p.is_file():
            raise CadDocumentError(f"FreeCAD document not found: {p}")
        return p

    # --- Public API ---

    def read_variables(
        self,
        doc_path: str | pathlib.Path,
        *,
        unit_map: Mapping[str, str] | None = None,
    ) -> list[CadParameter]:
        p = self._validate_doc_path(doc_path)
        merged_units = {**self.unit_map, **dict(unit_map or {})}
        active_mode = self._resolve_active_mode()
        if active_mode == "native":
            return self._read_native(p, merged_units)
        return self._read_archive(p, merged_units)

    def write_variables(
        self,
        doc_path: str | pathlib.Path,
        params: Sequence[CadParameter] | Mapping[str, Any],
        *,
        rebuild: bool = True,
        save: bool = False,
        unit_map: Mapping[str, str] | None = None,
        emit_macro: bool = False,
        macro_path: str | pathlib.Path | None = None,
    ) -> CadSyncReport:
        p = self._validate_doc_path(doc_path)
        merged_units = {**self.unit_map, **dict(unit_map or {})}
        normalized = normalize_cad_parameters(params)
        active_mode = self._resolve_active_mode()

        if active_mode == "native":
            report = self._write_native(
                p,
                normalized,
                merged_units=merged_units,
                rebuild=rebuild,
                save=save,
            )
        else:
            report = self._write_archive(
                p,
                normalized,
                merged_units=merged_units,
                rebuild=rebuild,
                save=save,
            )

        if emit_macro or macro_path is not None:
            mp = generate_recompute_macro(
                p,
                report.parameters if active_mode == "archive" and not save else None,
                output_path=macro_path,
                save=True,
            )
            report.macro_path = str(mp)

        return report

    # --- Headless .FCStd archive implementation ---

    def _load_document_xml(self, doc_path: pathlib.Path) -> etree._Element:
        try:
            with zipfile.ZipFile(doc_path, "r") as zf:
                if "Document.xml" not in zf.namelist():
                    raise CadDocumentError(f"Invalid .FCStd archive (missing Document.xml): {doc_path}")
                xml_bytes = zf.read("Document.xml")
        except zipfile.BadZipFile as exc:
            raise CadDocumentError(f"Corrupted .FCStd ZIP archive: {doc_path}") from exc
        try:
            parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
            return etree.fromstring(xml_bytes, parser=parser)
        except etree.XMLSyntaxError as exc:
            raise CadDocumentError(f"Invalid Document.xml inside '{doc_path}': {exc}") from exc

    def _object_types_map(self, root: etree._Element) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for obj in root.findall("./Objects/Object"):
            name = obj.get("name")
            otype = obj.get("type")
            if name and otype:
                mapping[name] = otype
        return mapping

    def _read_archive(
        self,
        doc_path: pathlib.Path,
        merged_units: Mapping[str, str],
    ) -> list[CadParameter]:
        root = self._load_document_xml(doc_path)
        obj_types = self._object_types_map(root)
        params: list[CadParameter] = []
        seen: set[str] = set()

        for od in root.findall("./ObjectData/Object"):
            obj_name = od.get("name") or ""
            obj_type = obj_types.get(obj_name, "")

            if obj_type == "Spreadsheet::Sheet":
                cells = od.findall("./Properties/Property[@name='cells']/Cells/Cell")
                cells_by_addr = {c.get("address", ""): c for c in cells if c.get("address")}
                for cell in cells:
                    alias = (cell.get("alias") or "").strip()
                    if not alias:
                        continue
                    content = (cell.get("content") or "").strip()
                    val, unit, is_formula = _parse_cell_value_and_unit(content)
                    if val is None:
                        continue
                    comment = _neighbor_comment(cells_by_addr, cell.get("address", ""))
                    if not unit:
                        display_u = (cell.get("displayUnit") or "").strip()
                        if display_u:
                            try:
                                unit = format_unit_short(parse_unit(display_u))
                            except Exception:
                                unit = ""
                    if alias in merged_units and merged_units[alias].strip():
                        unit = format_unit_short(merged_units[alias])
                    elif not unit and comment:
                        unit = extract_unit_from_comment(comment)
                    if alias not in seen:
                        seen.add(alias)
                        params.append(
                            CadParameter(
                                name=alias,
                                value=val,
                                unit=unit,
                                comment=comment,
                                expression=content,
                                external=True,
                                read_only=is_formula,
                            )
                        )

            elif obj_type == "App::VarSet":
                for prop in od.findall("./Properties/Property"):
                    pname = (prop.get("name") or "").strip()
                    ptype = (prop.get("type") or "").strip()
                    if not pname or pname in _VARSET_SYSTEM_PROPS:
                        continue
                    if ptype not in FREECAD_PROPERTY_UNITS:
                        continue
                    float_el = prop.find("Float")
                    int_el = prop.find("Integer")
                    raw_val: float | None = None
                    if float_el is not None and float_el.get("value") is not None:
                        raw_val = float(float_el.get("value"))  # type: ignore[arg-type]
                    elif int_el is not None and int_el.get("value") is not None:
                        raw_val = float(int(int_el.get("value")))  # type: ignore[arg-type]
                    if raw_val is None:
                        continue
                    comment = (prop.get("doc") or "").strip()
                    unit = FREECAD_PROPERTY_UNITS.get(ptype, "")
                    if pname in merged_units and merged_units[pname].strip():
                        unit = format_unit_short(merged_units[pname])
                    elif not unit and comment:
                        unit = extract_unit_from_comment(comment)
                    if pname not in seen:
                        seen.add(pname)
                        params.append(
                            CadParameter(
                                name=pname,
                                value=raw_val,
                                unit=unit,
                                comment=comment,
                                external=True,
                                read_only=False,
                            )
                        )

            elif obj_type == "Sketcher::SketchObject":
                for con in od.findall("./Properties/Property[@name='Constraints']/ConstraintList/Constrain"):
                    cname = (con.get("Name") or "").strip()
                    if not cname:
                        continue
                    try:
                        ctype = int(con.get("Type") or "-1")
                        raw_val = float(con.get("Value") or "nan")
                    except ValueError:
                        continue
                    if ctype not in FREECAD_SKETCH_CONSTRAINT_TYPES or not math.isfinite(raw_val):
                        continue
                    storage_unit, display_unit = FREECAD_SKETCH_CONSTRAINT_TYPES[ctype]
                    is_driving = (con.get("IsDriving") or "1") != "0"
                    val = math.degrees(raw_val) if (storage_unit == "rad" and display_unit == "deg") else raw_val
                    unit = display_unit
                    if cname in merged_units and merged_units[cname].strip():
                        p_tmp = CadParameter(name=cname, value=val, unit=unit).to_unit(merged_units[cname])
                        val, unit = p_tmp.value, p_tmp.unit
                    if cname not in seen:
                        seen.add(cname)
                        params.append(
                            CadParameter(
                                name=cname,
                                value=val,
                                unit=unit,
                                comment=f"{obj_name} constraint",
                                external=True,
                                read_only=not is_driving,
                            )
                        )

            elif obj_type in FREECAD_PARTDESIGN_PROPS:
                allowed_props = FREECAD_PARTDESIGN_PROPS[obj_type]
                for prop in od.findall("./Properties/Property"):
                    pname = (prop.get("name") or "").strip()
                    if pname not in allowed_props:
                        continue
                    float_el = prop.find("Float")
                    if float_el is None or float_el.get("value") is None:
                        continue
                    raw_val = float(float_el.get("value"))  # type: ignore[arg-type]
                    qual_name = f"{obj_name}.{pname}"
                    unit = allowed_props[pname]
                    if qual_name in merged_units and merged_units[qual_name].strip():
                        unit = format_unit_short(merged_units[qual_name])
                    if qual_name not in seen:
                        seen.add(qual_name)
                        params.append(
                            CadParameter(
                                name=qual_name,
                                value=raw_val,
                                unit=unit,
                                comment=f"{obj_type} {pname}",
                                external=True,
                                read_only=False,
                            )
                        )
        return params

    def _write_archive(
        self,
        doc_path: pathlib.Path,
        params: Sequence[CadParameter],
        *,
        merged_units: Mapping[str, str],
        rebuild: bool,
        save: bool,
    ) -> CadSyncReport:
        root = self._load_document_xml(doc_path)
        obj_types = self._object_types_map(root)

        # Index all Spreadsheet::Sheet aliases, App::VarSet properties, Sketcher constraints, and PartDesign props
        sheet_targets: dict[str, tuple[etree._Element, str]] = {}
        varset_targets: dict[str, tuple[etree._Element, str]] = {}
        sketch_targets: dict[str, tuple[etree._Element, str, str, bool]] = {}
        partdesign_targets: dict[str, tuple[etree._Element, str]] = {}

        for od in root.findall("./ObjectData/Object"):
            obj_name = od.get("name") or ""
            obj_type = obj_types.get(obj_name, "")
            if obj_type == "Spreadsheet::Sheet":
                for cell in od.findall("./Properties/Property[@name='cells']/Cells/Cell"):
                    alias = (cell.get("alias") or "").strip()
                    if alias and alias not in sheet_targets:
                        _, existing_unit, _ = _parse_cell_value_and_unit(cell.get("content") or "")
                        if not existing_unit:
                            disp = (cell.get("displayUnit") or "").strip()
                            if disp:
                                try:
                                    existing_unit = format_unit_short(parse_unit(disp))
                                except Exception:
                                    existing_unit = ""
                        sheet_targets[alias] = (cell, existing_unit)
            elif obj_type == "App::VarSet":
                for prop in od.findall("./Properties/Property"):
                    pname = (prop.get("name") or "").strip()
                    ptype = (prop.get("type") or "").strip()
                    if pname and pname not in _VARSET_SYSTEM_PROPS and ptype in FREECAD_PROPERTY_UNITS:
                        varset_targets[pname] = (prop, ptype)
            elif obj_type == "Sketcher::SketchObject":
                for con in od.findall("./Properties/Property[@name='Constraints']/ConstraintList/Constrain"):
                    cname = (con.get("Name") or "").strip()
                    if not cname:
                        continue
                    try:
                        ctype = int(con.get("Type") or "-1")
                    except ValueError:
                        continue
                    if ctype in FREECAD_SKETCH_CONSTRAINT_TYPES:
                        storage_u, display_u = FREECAD_SKETCH_CONSTRAINT_TYPES[ctype]
                        is_driving = (con.get("IsDriving") or "1") != "0"
                        sketch_targets[cname] = (con, storage_u, display_u, is_driving)
            elif obj_type in FREECAD_PARTDESIGN_PROPS:
                allowed = FREECAD_PARTDESIGN_PROPS[obj_type]
                for prop in od.findall("./Properties/Property"):
                    pname = (prop.get("name") or "").strip()
                    if pname in allowed:
                        partdesign_targets[f"{obj_name}.{pname}"] = (prop, allowed[pname])

        updated: list[str] = []
        skipped: list[str] = []
        missing: list[str] = []
        warnings: list[str] = []
        converted_params: list[CadParameter] = []

        for param in params:
            matched_any = False

            if param.name in sheet_targets:
                cell, existing_unit = sheet_targets[param.name]
                target_unit = merged_units.get(param.name, "").strip() or existing_unit
                conv = convert_parameter_for_cad(
                    param,
                    target_unit=target_unit,
                    default_length_unit=self.default_length_unit,
                    default_angle_unit=self.default_angle_unit,
                )
                cell.set("content", conv.to_openmath_rhs())
                if conv.unit:
                    cell.set("displayUnit", conv.unit)
                converted_params.append(conv)
                matched_any = True

            if param.name in varset_targets:
                prop_el, ptype = varset_targets[param.name]
                storage_unit = FREECAD_PROPERTY_UNITS.get(ptype, "")
                target_unit = storage_unit or merged_units.get(param.name, "").strip()
                conv = convert_parameter_for_cad(
                    param,
                    target_unit=target_unit,
                    default_length_unit=self.default_length_unit,
                    default_angle_unit=self.default_angle_unit,
                )
                if "Integer" in ptype:
                    int_el = prop_el.find("Integer")
                    if int_el is None:
                        int_el = etree.SubElement(prop_el, "Integer")
                    int_el.set("value", _format_number(conv.value, as_int=True))
                else:
                    float_el = prop_el.find("Float")
                    if float_el is None:
                        float_el = etree.SubElement(prop_el, "Float")
                    float_el.set("value", _format_number(conv.value))
                if not matched_any:
                    converted_params.append(conv)
                matched_any = True

            if param.name in sketch_targets:
                con_el, storage_u, display_u, is_driving = sketch_targets[param.name]
                if not is_driving:
                    skipped.append(param.name)
                    warnings.append(f"Sketch constraint '{param.name}' is reference/non-driving; skipped.")
                    continue
                conv_storage = convert_parameter_for_cad(
                    param,
                    target_unit=storage_u,
                    default_length_unit=self.default_length_unit,
                    default_angle_unit=self.default_angle_unit,
                )
                con_el.set("Value", _format_number(conv_storage.value))
                if not matched_any:
                    conv_display = convert_parameter_for_cad(param, target_unit=display_u)
                    converted_params.append(conv_display)
                matched_any = True

            if param.name in partdesign_targets:
                prop_el, storage_u = partdesign_targets[param.name]
                conv = convert_parameter_for_cad(
                    param,
                    target_unit=storage_u,
                    default_length_unit=self.default_length_unit,
                    default_angle_unit=self.default_angle_unit,
                )
                float_el = prop_el.find("Float")
                if float_el is None:
                    float_el = etree.SubElement(prop_el, "Float")
                float_el.set("value", _format_number(conv.value))
                if not matched_any:
                    converted_params.append(conv)
                matched_any = True

            if matched_any:
                updated.append(param.name)
            else:
                missing.append(param.name)

        saved = False
        if save and updated:
            self._rewrite_fcstd_document_xml(doc_path, root)
            saved = True

        if rebuild and updated:
            warnings.append(
                "Updated .FCStd in headless archive mode; open in FreeCAD or run the generated .FCMacro "
                "with `freecadcmd` to recompute 3D BREP geometry."
            )

        return CadSyncReport(
            backend=self.backend_name,
            document=str(doc_path),
            direction="export",
            mode="archive",
            updated=updated,
            skipped=skipped,
            missing_in_target=missing,
            rebuilt=False,
            saved=saved,
            parameters=converted_params,
            warnings=warnings,
        )

    def _rewrite_fcstd_document_xml(self, doc_path: pathlib.Path, root: etree._Element) -> None:
        """Atomically rewrite Document.xml inside .FCStd while preserving all other archive entries."""
        xml_bytes = etree.tostring(root, xml_declaration=True, encoding="utf-8", pretty_print=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".openmath_fcstd_", suffix=".FCStd", dir=str(doc_path.parent))
        os.close(fd)
        tmp_path = pathlib.Path(tmp_name)
        try:
            with zipfile.ZipFile(doc_path, "r") as zin, zipfile.ZipFile(
                tmp_path, "w", compression=zipfile.ZIP_DEFLATED
            ) as zout:
                for info in zin.infolist():
                    if info.filename == "Document.xml":
                        zout.writestr(info, xml_bytes)
                    else:
                        zout.writestr(info, zin.read(info.filename))
            os.replace(tmp_path, doc_path)
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except Exception:
                    pass
            raise

    # --- Native FreeCAD Python API implementation ---

    def _read_native(
        self,
        doc_path: pathlib.Path,
        merged_units: Mapping[str, str],
    ) -> list[CadParameter]:
        fc = self._get_native_freecad()
        if fc is None:
            raise CadUnavailableError("FreeCAD Python module is not available")
        doc = fc.openDocument(str(doc_path))
        params: list[CadParameter] = []
        seen: set[str] = set()
        try:
            for obj in getattr(doc, "Objects", []):
                type_id = str(getattr(obj, "TypeId", ""))
                if type_id == "Spreadsheet::Sheet":
                    aliases = self._native_sheet_aliases(obj)
                    for alias, cell_addr in aliases.items():
                        raw_content = str(obj.getContents(cell_addr))
                        val, unit, is_formula = _parse_cell_value_and_unit(raw_content)
                        if val is None and hasattr(obj, "get"):
                            try:
                                evaluated = obj.get(alias)
                                val, unit = self._extract_native_quantity(evaluated)
                            except Exception:
                                continue
                        if val is None:
                            continue
                        if alias in merged_units and merged_units[alias].strip():
                            unit = format_unit_short(merged_units[alias])
                        if alias not in seen:
                            seen.add(alias)
                            params.append(
                                CadParameter(
                                    name=alias,
                                    value=float(val),
                                    unit=unit,
                                    expression=raw_content,
                                    external=True,
                                    read_only=is_formula,
                                )
                            )
                elif type_id == "App::VarSet":
                    for pname in getattr(obj, "PropertiesList", []):
                        if pname in _VARSET_SYSTEM_PROPS:
                            continue
                        ptype = ""
                        if hasattr(obj, "getTypeIdOfProperty"):
                            ptype = str(obj.getTypeIdOfProperty(pname))
                        if ptype and ptype not in FREECAD_PROPERTY_UNITS:
                            continue
                        raw_attr = getattr(obj, pname)
                        val, unit = self._extract_native_quantity(raw_attr)
                        if val is None:
                            continue
                        if not unit and ptype:
                            unit = FREECAD_PROPERTY_UNITS.get(ptype, "")
                        if pname in merged_units and merged_units[pname].strip():
                            unit = format_unit_short(merged_units[pname])
                        doc_str = ""
                        if hasattr(obj, "getDocumentationOfProperty"):
                            doc_str = str(obj.getDocumentationOfProperty(pname) or "")
                        if pname not in seen:
                            seen.add(pname)
                            params.append(
                                CadParameter(
                                    name=pname,
                                    value=float(val),
                                    unit=unit,
                                    comment=doc_str,
                                    external=True,
                                    read_only=False,
                                )
                            )
            return params
        finally:
            if self.close_after and hasattr(fc, "closeDocument"):
                try:
                    fc.closeDocument(doc.Name)
                except Exception:
                    pass

    def _write_native(
        self,
        doc_path: pathlib.Path,
        params: Sequence[CadParameter],
        *,
        merged_units: Mapping[str, str],
        rebuild: bool,
        save: bool,
    ) -> CadSyncReport:
        fc = self._get_native_freecad()
        if fc is None:
            raise CadUnavailableError("FreeCAD Python module is not available")
        doc = fc.openDocument(str(doc_path))
        updated: list[str] = []
        skipped: list[str] = []
        missing: list[str] = []
        warnings: list[str] = []
        converted_params: list[CadParameter] = []
        rebuilt = False
        saved = False

        try:
            sheets = [o for o in getattr(doc, "Objects", []) if getattr(o, "TypeId", "") == "Spreadsheet::Sheet"]
            varsets = [o for o in getattr(doc, "Objects", []) if getattr(o, "TypeId", "") == "App::VarSet"]

            for param in params:
                matched = False
                for sheet in sheets:
                    cell_addr = None
                    if hasattr(sheet, "getCellFromAlias"):
                        try:
                            cell_addr = sheet.getCellFromAlias(param.name)
                        except Exception:
                            cell_addr = None
                    if not cell_addr:
                        aliases = self._native_sheet_aliases(sheet)
                        cell_addr = aliases.get(param.name)
                    if not cell_addr:
                        continue
                    existing_unit = ""
                    if hasattr(sheet, "getContents"):
                        _, existing_unit, _ = _parse_cell_value_and_unit(str(sheet.getContents(cell_addr)))
                    target_unit = merged_units.get(param.name, "").strip() or existing_unit
                    conv = convert_parameter_for_cad(
                        param,
                        target_unit=target_unit,
                        default_length_unit=self.default_length_unit,
                        default_angle_unit=self.default_angle_unit,
                    )
                    sheet.set(cell_addr, conv.to_openmath_rhs())
                    converted_params.append(conv)
                    matched = True

                for vs in varsets:
                    if param.name not in getattr(vs, "PropertiesList", []):
                        continue
                    ptype = str(vs.getTypeIdOfProperty(param.name)) if hasattr(vs, "getTypeIdOfProperty") else ""
                    storage_unit = FREECAD_PROPERTY_UNITS.get(ptype, "")
                    target_unit = storage_unit or merged_units.get(param.name, "").strip()
                    conv = convert_parameter_for_cad(
                        param,
                        target_unit=target_unit,
                        default_length_unit=self.default_length_unit,
                        default_angle_unit=self.default_angle_unit,
                    )
                    val_to_set: Any = int(round(conv.value)) if "Integer" in ptype else float(conv.value)
                    setattr(vs, param.name, val_to_set)
                    if not matched:
                        converted_params.append(conv)
                    matched = True

                if matched:
                    updated.append(param.name)
                else:
                    missing.append(param.name)

            if rebuild and updated and hasattr(doc, "recompute"):
                doc.recompute()
                rebuilt = True
            if save and updated and hasattr(doc, "save"):
                doc.save()
                saved = True

            return CadSyncReport(
                backend=self.backend_name,
                document=str(doc_path),
                direction="export",
                mode="native",
                updated=updated,
                skipped=skipped,
                missing_in_target=missing,
                rebuilt=rebuilt,
                saved=saved,
                parameters=converted_params,
                warnings=warnings,
            )
        finally:
            if self.close_after and hasattr(fc, "closeDocument"):
                try:
                    fc.closeDocument(doc.Name)
                except Exception:
                    pass

    @staticmethod
    def _native_sheet_aliases(sheet: Any) -> dict[str, str]:
        """Extract {alias: cell_address} from a FreeCAD Spreadsheet::Sheet object."""
        if hasattr(sheet, "aliases") and isinstance(sheet.aliases, Mapping):
            return {str(k): str(v) for k, v in sheet.aliases.items()}
        aliases: dict[str, str] = {}
        used_cells: Sequence[str] = ()
        if hasattr(sheet, "getUsedCells"):
            used_cells = sheet.getUsedCells()
        for addr in used_cells:
            alias = sheet.getAlias(addr) if hasattr(sheet, "getAlias") else None
            if alias:
                aliases[str(alias)] = str(addr)
        return aliases

    @staticmethod
    def _extract_native_quantity(obj: Any) -> tuple[float | None, str]:
        """Extract (float_value, unit_str) from a FreeCAD Quantity or primitive."""
        if isinstance(obj, bool):
            return None, ""
        if isinstance(obj, (int, float)):
            return (float(obj), "") if math.isfinite(float(obj)) else (None, "")
        if hasattr(obj, "Value"):
            val = float(obj.Value)
            unit_str = ""
            if hasattr(obj, "getUserPreferred"):
                try:
                    user_str, factor, u_sym = obj.getUserPreferred()
                    if u_sym:
                        unit_str = format_unit_short(parse_unit(str(u_sym)))
                        if factor:
                            val = val / float(factor)
                except Exception:
                    pass
            elif hasattr(obj, "UserString"):
                parsed_val, parsed_u, _ = _parse_cell_value_and_unit(str(obj.UserString))
                if parsed_val is not None:
                    val = parsed_val
                    unit_str = parsed_u
            return val, unit_str
        return None, ""


def export_freecad_step_macro(
    kind: str,
    output_path: str | pathlib.Path,
    *,
    worksheet: Any | None = None,
    params: Mapping[str, float] | None = None,
    step_output_path: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    """Generate a headless FreeCAD `.FCMacro` script that builds a 3D B-Rep GOST part and exports STEP AP214.

    Supports ``shaft``, ``ibeam``, ``flange``, and ``plate`` with automatic Pint -> mm dimension
    extraction from an evaluated OpenMath ``Worksheet`` and explicit overrides.
    Run headless with: ``FreeCADCmd <output_path>``
    """
    from openmath.cad.stl_export import STL_PART_KINDS, resolve_stl_dimensions

    k = str(kind).strip().lower()
    if k not in STL_PART_KINDS:
        raise CadDocumentError(f"Unsupported STEP macro part kind '{kind}'. Available: {', '.join(STL_PART_KINDS)}")

    dims = resolve_stl_dimensions(k, worksheet=worksheet, params=params)
    macro_p = pathlib.Path(output_path).resolve()
    macro_p.parent.mkdir(parents=True, exist_ok=True)
    step_p = (
        pathlib.Path(step_output_path).resolve()
        if step_output_path is not None
        else macro_p.with_suffix(".step")
    )

    lines: list[str] = [
        "# -*- coding: utf-8 -*-",
        f'"""OpenMath -> FreeCAD headless B-Rep builder & ISO 10303 STEP AP214 exporter ({k})."""',
        "# Run headless: FreeCADCmd " + macro_p.name,
        "",
        "import math",
        "import FreeCAD",
        "import Part",
        "",
        f"STEP_OUTPUT = {str(step_p)!r}",
        f"PART_KIND = {k!r}",
        "DIMS = {",
    ]
    for dk, dv in sorted(dims.items()):
        lines.append(f"    {dk!r}: {float(dv)!r},")
    lines.extend(
        [
            "}",
            "",
            'doc = FreeCAD.newDocument("OpenMathStepPart")',
            "",
        ]
    )

    if k == "shaft":
        lines.extend(
            [
                "d_shaft = float(DIMS['d_shaft'])",
                "d_brg = float(DIMS['d_bearing'])",
                "L_tot = float(DIMS['L_total'])",
                "L_hub = float(DIMS['L_hub'])",
                "c_brg = Part.makeCylinder(d_brg / 2.0, L_tot, FreeCAD.Vector(0, 0, -L_tot / 2.0))",
                "c_hub = Part.makeCylinder(d_shaft / 2.0, L_hub, FreeCAD.Vector(0, 0, -L_hub / 2.0))",
                "shape = c_brg.fuse(c_hub).removeSplitter()",
            ]
        )
    elif k == "ibeam":
        lines.extend(
            [
                "hh = float(DIMS['h_beam']) / 2.0",
                "hb = float(DIMS['b_flange']) / 2.0",
                "hs = float(DIMS['s_web']) / 2.0",
                "tf = float(DIMS['t_flange'])",
                "L_span = float(DIMS['L_span'])",
                "pts = [",
                "    FreeCAD.Vector(-hb, -hh, 0), FreeCAD.Vector(hb, -hh, 0),",
                "    FreeCAD.Vector(hb, -hh + tf, 0), FreeCAD.Vector(hs, -hh + tf, 0),",
                "    FreeCAD.Vector(hs, hh - tf, 0), FreeCAD.Vector(hb, hh - tf, 0),",
                "    FreeCAD.Vector(hb, hh, 0), FreeCAD.Vector(-hb, hh, 0),",
                "    FreeCAD.Vector(-hb, hh - tf, 0), FreeCAD.Vector(-hs, hh - tf, 0),",
                "    FreeCAD.Vector(-hs, -hh + tf, 0), FreeCAD.Vector(-hb, -hh + tf, 0),",
                "    FreeCAD.Vector(-hb, -hh, 0),",
                "]",
                "wire = Part.makePolygon(pts)",
                "face = Part.Face(wire)",
                "shape = face.extrude(FreeCAD.Vector(0, 0, L_span))",
            ]
        )
    elif k == "flange":
        lines.extend(
            [
                "r_o = float(DIMS['D_outer']) / 2.0",
                "r_i = float(DIMS['d_bore']) / 2.0",
                "r_b = float(DIMS['D_bolt']) / 2.0",
                "r_h = float(DIMS['d_hole']) / 2.0",
                "t_f = float(DIMS['t_flange'])",
                "n_b = max(0, int(round(float(DIMS['n_bolts']))))",
                "shape = Part.makeCylinder(r_o, t_f)",
                "shape = shape.cut(Part.makeCylinder(r_i, t_f + 2.0, FreeCAD.Vector(0, 0, -1.0)))",
                "for idx in range(n_b):",
                "    ang = 2.0 * math.pi * idx / n_b",
                "    cx, cy = r_b * math.cos(ang), r_b * math.sin(ang)",
                "    hole = Part.makeCylinder(r_h, t_f + 2.0, FreeCAD.Vector(cx, cy, -1.0))",
                "    shape = shape.cut(hole)",
            ]
        )
    else:  # plate
        lines.extend(
            [
                "lp = float(DIMS['L_plate'])",
                "bp = float(DIMS['B_plate'])",
                "tp = float(DIMS['t_plate'])",
                "rh = float(DIMS['d_hole']) / 2.0",
                "px = float(DIMS['pitch_x']) / 2.0",
                "py = float(DIMS['pitch_y']) / 2.0",
                "shape = Part.makeBox(lp, bp, tp, FreeCAD.Vector(-lp / 2.0, -bp / 2.0, 0.0))",
                "if rh > 0.1:",
                "    for sx in (-1.0, 1.0):",
                "        for sy in (-1.0, 1.0):",
                "            hole = Part.makeCylinder(rh, tp + 2.0, FreeCAD.Vector(sx * px, sy * py, -1.0))",
                "            shape = shape.cut(hole)",
            ]
        )

    lines.extend(
        [
            "",
            'part_obj = doc.addObject("Part::Feature", f"OpenMath_{PART_KIND}")',
            "part_obj.Shape = shape",
            "doc.recompute()",
            "",
            "# Export to ISO 10303 STEP AP214",
            "try:",
            "    import Import",
            "    param = FreeCAD.ParamGet('User parameter:BaseApp/Preferences/Mod/Part/STEP')",
            "    param.SetString('Scheme', 'AP214IS')",
            "    Import.export([part_obj], STEP_OUTPUT)",
            "except Exception:",
            "    Part.export([part_obj], STEP_OUTPUT)",
            "",
            'print("Exported STEP AP214:", STEP_OUTPUT)',
            "",
        ]
    )

    macro_text = "\n".join(lines)
    macro_p.write_text(macro_text, encoding="utf-8", newline="\n")
    return {
        "kind": k,
        "schema": "STEP AP214",
        "dimensions_mm": dims,
        "macro_path": str(macro_p),
        "step_output_path": str(step_p),
        "bytes": len(macro_text.encode("utf-8")),
    }

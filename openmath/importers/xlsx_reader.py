"""Native pure-Python Excel (.xlsx) calculation sheet importer for OpenMath (`zipfile` + `lxml.etree`, 0 GPL).

Parses OOXML spreadsheets (`workbook.xml`, `sharedStrings.xml`, `sheet*.xml`):
- Extracts parameter rows (`Variable | Value or Excel Formula | [Unit]`) into OpenMath math regions
- Translates basic Excel formulas (`=B2*C2`, `=SUM(B2:B4)`, `=AVERAGE(...)`, `=SQRT(...)`, `=IF(...)`,
  `^`, `+ - * /`, `$B$2`) into live OpenMath expressions with Pint physical units
- Imports multi-column tabular data sheets as native OpenMath `table` regions
"""

from __future__ import annotations

import io
import pathlib
import re
import zipfile
from typing import Any

from lxml import etree

from openmath.models import PageSettings, Region, Worksheet

_SS_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_CELL_REF_RE = re.compile(r"^\$?([A-Za-z]+)\$?(\d+)$")
_RANGE_FN_RE = re.compile(
    r"\b(SUM|AVERAGE|AVG|MIN|MAX)\s*\(\s*\$?([A-Za-z]+)\$?(\d+)\s*:\s*\$?([A-Za-z]+)\$?(\d+)\s*\)",
    re.IGNORECASE,
)
_CELL_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])\$?([A-Za-z]{1,3})\$?(\d+)(?![A-Za-z0-9_(])")
_VALID_IDENT_RE = re.compile(r"^[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*$")
_HEADER_WORDS = {
    "variable", "var", "name", "parameter", "param", "symbol",
    "переменная", "параметр", "имя", "обозначение", "наименование",
}


def _col_to_index(col: str) -> int:
    idx = 0
    for ch in col.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _index_to_col(idx: int) -> str:
    col = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        col = chr(ord("A") + rem) + col
    return col


def _sanitize_ident(raw: str, fallback: str) -> str:
    s = raw.strip()
    if _VALID_IDENT_RE.match(s):
        return s
    cleaned = re.sub(r"[^A-Za-zА-Яа-яЁё0-9_]+", "_", s).strip("_")
    if not cleaned or cleaned[0].isdigit():
        return fallback
    return cleaned


_SAFE_XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)


def _parse_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = etree.fromstring(zf.read("xl/sharedStrings.xml"), parser=_SAFE_XML_PARSER)
    out: list[str] = []
    for si in root.findall(f"{{{_SS_NS}}}si"):
        parts = [t.text or "" for t in si.iter(f"{{{_SS_NS}}}t")]
        out.append("".join(parts))
    return out


def _list_sheets(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """Return ordered list of `(sheet_title, zip_member_path)` from workbook.xml + rels."""
    if "xl/workbook.xml" not in zf.namelist():
        raise ValueError("Invalid .xlsx archive: missing xl/workbook.xml.")

    rel_map: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in zf.namelist():
        rels_root = etree.fromstring(zf.read("xl/_rels/workbook.xml.rels"), parser=_SAFE_XML_PARSER)
        for rel in rels_root.findall(f"{{{_REL_NS}}}Relationship"):
            rid = rel.get("Id") or ""
            target = (rel.get("Target") or "").lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            rel_map[rid] = target

    wb_root = etree.fromstring(zf.read("xl/workbook.xml"), parser=_SAFE_XML_PARSER)
    sheets: list[tuple[str, str]] = []
    for idx, sh in enumerate(wb_root.findall(f".//{{{_SS_NS}}}sheet"), start=1):
        name = sh.get("name") or f"Sheet{idx}"
        rid = sh.get(f"{{{_R_NS}}}id") or ""
        target = rel_map.get(rid) or f"xl/worksheets/sheet{idx}.xml"
        if target in zf.namelist():
            sheets.append((name, target))
    return sheets


def _parse_sheet_grid(xml_bytes: bytes, shared_strings: list[str]) -> dict[int, dict[int, dict[str, Any]]]:
    """Parse a worksheet XML into `{row_1idx: {col_0idx: {ref, value, formula, is_num}}}`."""
    root = etree.fromstring(xml_bytes, parser=_SAFE_XML_PARSER)
    grid: dict[int, dict[int, dict[str, Any]]] = {}

    for row_el in root.findall(f".//{{{_SS_NS}}}sheetData/{{{_SS_NS}}}row"):
        r_attr = row_el.get("r")
        r_num = int(r_attr) if r_attr and r_attr.isdigit() else (max(grid.keys(), default=0) + 1)
        row_cells: dict[int, dict[str, Any]] = {}
        fallback_col = 0
        for c_el in row_el.findall(f"{{{_SS_NS}}}c"):
            ref = c_el.get("r") or ""
            m = _CELL_REF_RE.match(ref)
            if m:
                c_idx = _col_to_index(m.group(1))
                r_num = int(m.group(2))
            else:
                c_idx = fallback_col
                ref = f"{_index_to_col(c_idx)}{r_num}"
            fallback_col = c_idx + 1

            ctype = c_el.get("t") or ""
            f_el = c_el.find(f"{{{_SS_NS}}}f")
            v_el = c_el.find(f"{{{_SS_NS}}}v")
            formula = (f_el.text or "").strip() if f_el is not None and f_el.text else ""

            val: Any = None
            is_num = False
            if ctype == "s" and v_el is not None and v_el.text is not None:
                s_idx = int(v_el.text)
                val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
            elif ctype == "inlineStr":
                parts = [t.text or "" for t in c_el.iter(f"{{{_SS_NS}}}t")]
                val = "".join(parts)
            elif ctype == "b" and v_el is not None:
                val = v_el.text == "1"
            elif ctype == "str" and v_el is not None:
                val = v_el.text or ""
            elif v_el is not None and v_el.text is not None:
                raw_v = v_el.text.strip()
                try:
                    val = float(raw_v)
                    is_num = True
                except ValueError:
                    val = raw_v

            if val is not None or formula:
                row_cells[c_idx] = {"ref": ref.upper(), "value": val, "formula": formula, "is_num": is_num}
        if row_cells:
            grid[r_num] = row_cells
    return grid


def _translate_excel_formula(
    formula: str,
    cell_var_map: dict[str, str],
    cell_val_map: dict[str, float],
) -> str:
    """Translate a basic Excel formula (`=B2*C2`, `=SUM(B2:B4)`, `=SQRT(B3)`, `=IF(...)`) to OpenMath syntax."""
    expr = formula.strip()
    if expr.startswith("="):
        expr = expr[1:].strip()
    # European Excel argument separator ';' -> ','
    expr = expr.replace(";", ",")
    expr = expr.replace("<>", "!=")

    def _expand_range(m: re.Match[str]) -> str:
        fn = m.group(1).upper()
        c1, r1 = _col_to_index(m.group(2)), int(m.group(3))
        c2, r2 = _col_to_index(m.group(4)), int(m.group(5))
        refs: list[str] = []
        for rr in range(min(r1, r2), max(r1, r2) + 1):
            for cc in range(min(c1, c2), max(c1, c2) + 1):
                key = f"{_index_to_col(cc)}{rr}"
                if key in cell_var_map:
                    refs.append(cell_var_map[key])
                elif key in cell_val_map:
                    refs.append(f"{cell_val_map[key]:.12g}")
        if not refs:
            return "0"
        if fn == "SUM":
            return "(" + " + ".join(refs) + ")"
        if fn in ("AVERAGE", "AVG"):
            return "((" + " + ".join(refs) + f") / {len(refs)})"
        if fn == "MIN":
            return "min(" + ", ".join(refs) + ")"
        if fn == "MAX":
            return "max(" + ", ".join(refs) + ")"
        return "0"

    expr = _RANGE_FN_RE.sub(_expand_range, expr)

    # Replace individual cell refs (B2, $B$2) with variable names or numeric literals
    def _replace_cell(m: re.Match[str]) -> str:
        key = f"{m.group(1).upper()}{m.group(2)}"
        if key in cell_var_map:
            return cell_var_map[key]
        if key in cell_val_map:
            return f"{cell_val_map[key]:.12g}"
        return key

    expr = _CELL_TOKEN_RE.sub(_replace_cell, expr)

    # Excel function names -> OpenMath lowercase builtins
    expr = re.sub(r"\bPI\s*\(\s*\)", "pi", expr, flags=re.IGNORECASE)
    expr = re.sub(r"\bIF\s*\(", "if_cond(", expr, flags=re.IGNORECASE)
    for xl_fn, om_fn in (
        ("SQRT", "sqrt"),
        ("ABS", "abs"),
        ("LN", "ln"),
        ("LOG10", "log10"),
        ("LOG", "log10"),
        ("EXP", "exp"),
        ("SIN", "sin"),
        ("COS", "cos"),
        ("TAN", "tan"),
        ("ASIN", "asin"),
        ("ACOS", "acos"),
        ("ATAN", "atan"),
        ("ROUND", "round"),
        ("POWER", "pow"),
    ):
        expr = re.sub(rf"\b{xl_fn}\s*\(", f"{om_fn}(", expr, flags=re.IGNORECASE)

    # Excel single '=' inside if_cond(a=b, ...) -> '=='
    expr = re.sub(r"(?<![<>!=])=(?!=)", "==", expr)
    return expr


def _is_parametric_sheet(grid: dict[int, dict[int, dict[str, Any]]]) -> bool:
    """Heuristic: sheet is a calculation/parameter sheet if rows have <=4 cols with col 0 strings & col 1 numbers/formulas."""
    if not grid:
        return False
    param_like = 0
    formula_like = 0
    wide_rows = 0
    for r_num in sorted(grid.keys()):
        row = grid[r_num]
        if len(row) >= 5:
            wide_rows += 1
        c0 = row.get(0)
        c1 = row.get(1)
        if c0 and isinstance(c0["value"], str) and c1:
            if c1["formula"]:
                formula_like += 1
                param_like += 1
            elif c1["is_num"]:
                param_like += 1
    if formula_like > 0:
        return True
    return param_like >= 1 and wide_rows == 0


def parse_xlsx_bytes(data: bytes, *, title: str = "") -> Worksheet:
    """Parse an Excel `.xlsx` archive from bytes into an OpenMath ``Worksheet``."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid .xlsx file (not a valid ZIP archive).") from exc

    with zf:
        shared_strings = _parse_shared_strings(zf)
        sheets = _list_sheets(zf)
        if not sheets:
            raise ValueError("Excel workbook contains no worksheets.")

        regions: list[Region] = []
        page = 1
        y = 16.0
        counter = 0

        def _alloc(step_y: float, block_h: float = 12.0) -> tuple[int, float]:
            nonlocal page, y
            if y + block_h > 268.0:
                page += 1
                y = 16.0
            cur_p, cur_y = page, y
            y += step_y
            return cur_p, cur_y

        inferred_title = title or sheets[0][0]

        for sh_idx, (sh_name, sh_member) in enumerate(sheets, start=1):
            grid = _parse_sheet_grid(zf.read(sh_member), shared_strings)
            if not grid:
                continue

            # Section heading per Excel tab
            counter += 1
            p, ry = _alloc(14.0)
            regions.append(
                Region(
                    id=f"xl_h{counter}",
                    kind="text",
                    page=p,
                    x=25.0,
                    y=ry,
                    width=165.0,
                    text=f"{sh_idx}. {sh_name}",
                    text_style="heading",
                )
            )

            if _is_parametric_sheet(grid):
                # Pass 1: build cell_ref -> variable name & numeric literal map
                cell_var_map: dict[str, str] = {}
                cell_val_map: dict[str, float] = {}
                row_meta: list[tuple[int, str, dict[str, Any], str]] = []

                for r_num in sorted(grid.keys()):
                    row = grid[r_num]
                    for cell in row.values():
                        if cell["is_num"] and isinstance(cell["value"], (int, float)):
                            cell_val_map[cell["ref"]] = float(cell["value"])

                    c0 = row.get(0)
                    c1 = row.get(1)
                    c2 = row.get(2)
                    label = str(c0["value"]).strip() if c0 and c0["value"] is not None else ""
                    if label.lower() in _HEADER_WORDS:
                        continue
                    if not label:
                        continue
                    if c1 is None:
                        # Pure section subheading row
                        row_meta.append((r_num, label, {}, "__TEXT__"))
                        continue

                    var_name = _sanitize_ident(label, f"v_r{r_num}")
                    unit_str = str(c2["value"]).strip() if (c2 and c2["value"] is not None and not c2["is_num"]) else ""
                    if unit_str in ("-", "—", "none"):
                        unit_str = ""
                    cell_var_map[c1["ref"]] = var_name
                    row_meta.append((r_num, var_name, c1, unit_str))

                # Pass 2: emit OpenMath regions
                for r_num, var_name, c1, unit_str in row_meta:
                    counter += 1
                    if unit_str == "__TEXT__":
                        p, ry = _alloc(14.0)
                        regions.append(
                            Region(
                                id=f"xl_t{counter}",
                                kind="text",
                                page=p,
                                x=25.0,
                                y=ry,
                                width=165.0,
                                text=var_name,
                                text_style="body",
                            )
                        )
                        continue

                    if c1.get("formula"):
                        om_expr = _translate_excel_formula(c1["formula"], cell_var_map, cell_val_map)
                        p, ry = _alloc(22.0)
                        regions.append(
                            Region(
                                id=f"xl_r{counter}",
                                kind="math",
                                page=p,
                                x=25.0,
                                y=ry,
                                width=165.0,
                                expression=f"{var_name} := {om_expr}",
                                operator="define_eval",
                                result_unit=unit_str,
                                alias=var_name,
                                alias_role="output",
                                show_substitution=False,
                            )
                        )
                    elif c1.get("is_num"):
                        val_f = float(c1["value"])
                        val_s = f"{int(val_f)}" if val_f.is_integer() else f"{val_f:.12g}"
                        expr_s = f"{var_name} := {val_s} {unit_str}".strip() if unit_str else f"{var_name} := {val_s}"
                        p, ry = _alloc(18.0)
                        regions.append(
                            Region(
                                id=f"xl_r{counter}",
                                kind="math",
                                page=p,
                                x=25.0,
                                y=ry,
                                width=165.0,
                                expression=expr_s,
                                operator="define",
                                alias=var_name,
                                alias_role="input",
                            )
                        )
            else:
                # Tabular data sheet -> native OpenMath table region
                sorted_rows = sorted(grid.keys())
                max_col = max((max(grid[r].keys()) for r in sorted_rows), default=0) + 1
                raw_matrix: list[list[Any]] = []
                for r_num in sorted_rows:
                    row_dict = grid[r_num]
                    raw_matrix.append(
                        [row_dict[c]["value"] if c in row_dict else "" for c in range(max_col)]
                    )
                headers = [str(x or f"Col {i + 1}") for i, x in enumerate(raw_matrix[0])]
                data_rows = raw_matrix[1:] if len(raw_matrix) > 1 else []
                est_h = max(24.0, 12.0 + 7.5 * len(data_rows))
                counter += 1
                p, ry = _alloc(est_h + 8.0, block_h=min(est_h, 120.0))
                regions.append(
                    Region(
                        id=f"xl_tbl{counter}",
                        kind="table",
                        page=p,
                        x=25.0,
                        y=ry,
                        width=165.0,
                        height=est_h,
                        table_name=sh_name,
                        headers=headers,
                        rows=data_rows,
                    )
                )

    return Worksheet(
        title=inferred_title or "Imported Excel Workbook",
        description="Imported from Excel (.xlsx)",
        page_settings=PageSettings(paper_size="A4", orientation="portrait", precision=4),
        regions=regions,
    )


def read_xlsx(path: str | pathlib.Path) -> Worksheet:
    """Read an Excel `.xlsx` file from disk into an OpenMath ``Worksheet``."""
    p = pathlib.Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Excel workbook not found: {p}")
    return parse_xlsx_bytes(p.read_bytes(), title=p.stem)

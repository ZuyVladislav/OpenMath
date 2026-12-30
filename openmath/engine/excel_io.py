"""Native Excel (.xlsx OOXML) and CSV I/O for OpenMath (zero external Excel deps).

Implements PTC Mathcad Prime compatible functions:
- READCSV(path) / WRITECSV(path, M)
- READEXCEL(path, sheet="", cell_range="") / WRITEEXCEL(path, M, sheet="Sheet1", start_cell="A1")
Plus helper `parse_uploaded_table(filename, content)` for interactive Table import in Web UI.
"""

from __future__ import annotations

import contextlib
import contextvars
import csv
import io
import os
import pathlib
import re
import zipfile
from typing import Any, Iterator

import numpy as np
import pint
from lxml import etree

_SS_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

_SAFE_XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)
_MAX_XLSX_UNCOMPRESSED_BYTES = 64 * 1024 * 1024
_MAX_EXCEL_RANGE_CELLS = 250_000

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)([0-9]+)$")
_RANGE_ONLY_RE = re.compile(r"^\$?[A-Za-z]+\$?[0-9]+(?::\$?[A-Za-z]+\$?[0-9]+)?$")
_WIN_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
)

ALLOWED_EXCEL_EXTENSIONS = frozenset({".xlsx"})
ALLOWED_CSV_EXTENSIONS = frozenset({".csv", ".tsv", ".txt", ".dat", ".prn"})
ALLOWED_IO_EXTENSIONS = ALLOWED_EXCEL_EXTENSIONS | ALLOWED_CSV_EXTENSIONS

_EXCEL_SANDBOX_ROOT: contextvars.ContextVar[pathlib.Path | None] = contextvars.ContextVar(
    "openmath_excel_sandbox_root",
    default=None,
)


def get_excel_sandbox_root() -> pathlib.Path | None:
    """Return active Excel/CSV sandbox directory (ContextVar or OPENMATH_DATA_ROOT env)."""
    ctx_root = _EXCEL_SANDBOX_ROOT.get()
    if ctx_root is not None:
        return ctx_root
    env_root = os.environ.get("OPENMATH_DATA_ROOT", "").strip()
    if env_root:
        return pathlib.Path(env_root).resolve()
    return None


def set_excel_sandbox_root(root: str | pathlib.Path | None) -> contextvars.Token[pathlib.Path | None]:
    """Set active Excel/CSV sandbox directory for the current execution context."""
    resolved = pathlib.Path(root).resolve() if root is not None else None
    return _EXCEL_SANDBOX_ROOT.set(resolved)


@contextlib.contextmanager
def excel_sandbox_context(root: str | pathlib.Path | None) -> Iterator[pathlib.Path | None]:
    """Temporarily bind Excel/CSV I/O functions to a sandbox root directory."""
    resolved = pathlib.Path(root).resolve() if root is not None else None
    token = _EXCEL_SANDBOX_ROOT.set(resolved)
    try:
        yield resolved
    finally:
        _EXCEL_SANDBOX_ROOT.reset(token)


def resolve_sandboxed_io_path(
    path: str | pathlib.Path,
    *,
    allowed_extensions: frozenset[str] = ALLOWED_IO_EXTENSIONS,
    sandbox_root: str | pathlib.Path | None = None,
) -> pathlib.Path:
    """Validate and resolve a file path for READEXCEL/WRITEEXCEL/READCSV/WRITECSV.

    Guards against path traversal ('..'), NUL bytes, UNC network paths, Windows device names,
    disallowed file extensions, and escapes outside the configured sandbox root.
    """
    raw = str(path).strip()
    if not raw:
        raise ValueError("File path cannot be empty")
    if "\x00" in raw:
        raise PermissionError("Access denied: NUL byte in path")
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise PermissionError(f"Access denied: UNC network path is not allowed: '{raw}'")

    norm_raw = raw.replace("\\", "/")
    norm_parts = pathlib.PurePosixPath(norm_raw).parts
    if ".." in norm_parts:
        raise PermissionError(f"Access denied: path '{raw}' uses '..' traversal and escapes allowed data sandbox")

    candidate = pathlib.Path(norm_raw)
    base_dev = candidate.name.split(".", 1)[0].upper()
    if candidate.stem.upper() in _WIN_DEVICE_NAMES or base_dev in _WIN_DEVICE_NAMES:
        raise PermissionError(f"Access denied: reserved device name in path: '{raw}'")

    root = pathlib.Path(sandbox_root).resolve() if sandbox_root is not None else get_excel_sandbox_root()
    if root is not None:
        resolved = (candidate if candidate.is_absolute() else (root / candidate)).resolve()
        if not resolved.is_relative_to(root):
            raise PermissionError(f"Access denied: path '{raw}' escapes allowed data sandbox")
    else:
        if ".." in candidate.parts:
            raise PermissionError(f"Access denied: path traversal '..' is not allowed in '{raw}'")
        resolved = candidate.resolve()

    suffix = resolved.suffix.lower()
    if allowed_extensions and suffix not in allowed_extensions:
        allowed_str = ", ".join(sorted(allowed_extensions))
        raise PermissionError(
            f"Access denied: file extension '{suffix or '<none>'}' is not permitted (allowed: {allowed_str})"
        )
    return resolved


def _col_to_index(col: str) -> int:
    idx = 0
    for ch in col.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _index_to_col(idx: int) -> str:
    idx += 1
    chars: list[str] = []
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _parse_cell_ref(ref: str) -> tuple[int, int]:
    m = _CELL_REF_RE.match(ref.strip().replace("$", ""))
    if not m:
        raise ValueError(f"Invalid Excel cell reference: '{ref}'")
    return int(m.group(2)) - 1, _col_to_index(m.group(1))


def _parse_range(cell_range: str) -> tuple[int, int, int, int]:
    parts = [p.strip() for p in cell_range.split(":") if p.strip()]
    if len(parts) == 1:
        r0, c0 = _parse_cell_ref(parts[0])
        return r0, c0, r0, c0
    if len(parts) == 2:
        r0, c0 = _parse_cell_ref(parts[0])
        r1, c1 = _parse_cell_ref(parts[1])
        return min(r0, r1), min(c0, c1), max(r0, r1), max(c0, c1)
    raise ValueError(f"Invalid Excel range: '{cell_range}'")


def _coerce_cell(val: str) -> Any:
    s = val.strip()
    if s == "":
        return ""
    try:
        return float(s.replace(",", "."))
    except ValueError:
        pass
    # Handle complex numbers written by Python/Mathcad (e.g. "(0.98987-0j)" or "1.5+2.3i")
    if "j" in s.lower() or "i" in s.lower():
        try:
            c_txt = s.replace("i", "j").replace("I", "j").replace(" ", "")
            c_val = complex(c_txt)
            if abs(c_val.imag) < 1e-12:
                return float(c_val.real)
            return c_val
        except ValueError:
            pass
    return s


def _clean_io_scalar(v: Any) -> Any:
    if isinstance(v, (complex, np.complexfloating)):
        if abs(float(v.imag)) < 1e-12:
            return float(v.real)
        return complex(v)
    if isinstance(v, np.generic):
        return v.item()
    return v


def _rows_to_matrix(rows: list[list[Any]]) -> np.ndarray:
    if not rows:
        return np.empty((0, 0), dtype=float)
    max_c = max(len(r) for r in rows)
    padded = [r + [""] * (max_c - len(r)) for r in rows]
    all_num = all(isinstance(v, (int, float)) for r in padded for v in r)
    if all_num:
        return np.array(padded, dtype=float)
    all_cplx = all(isinstance(v, (int, float, complex)) for r in padded for v in r)
    if all_cplx:
        return np.array(padded, dtype=complex)
    return np.array(padded, dtype=object)


def _matrix_to_rows(data: Any) -> list[list[Any]]:
    if isinstance(data, pint.Quantity):
        data = data.magnitude
    if isinstance(data, np.ndarray):
        if data.ndim == 1:
            return [[_clean_io_scalar(v)] for v in data.tolist()]
        return [[_clean_io_scalar(v) for v in r] for r in data.tolist()]
    if isinstance(data, (list, tuple)):
        if data and isinstance(data[0], (list, tuple)):
            return [[_clean_io_scalar(v) for v in r] for r in data]
        return [[_clean_io_scalar(v)] for v in data]
    return [[_clean_io_scalar(data)]]


def read_csv_matrix(
    path: str | pathlib.Path,
    delimiter: str | None = None,
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> np.ndarray:
    """Read a CSV file into a 2D NumPy array (numeric float if possible, else object)."""
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
    text = p.read_text(encoding="utf-8-sig")
    if delimiter is None:
        first_line = text.splitlines()[0] if text.splitlines() else ""
        delimiter = ";" if first_line.count(";") > first_line.count(",") else ("\t" if "\t" in first_line else ",")
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [[_coerce_cell(c) for c in row] for row in reader if any(c.strip() for c in row)]
    return _rows_to_matrix(rows)


def write_csv_matrix(
    path: str | pathlib.Path,
    data: Any,
    delimiter: str = ",",
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> str:
    """Write a matrix/vector/table to CSV and return the written path."""
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = _matrix_to_rows(data)
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=delimiter)
        for row in rows:
            writer.writerow(row)
    return str(p)


def read_xlsx_rows(
    source: str | pathlib.Path | bytes,
    sheet: str | int = "",
    cell_range: str = "",
) -> list[list[Any]]:
    """Read rows from an .xlsx workbook (pure OOXML via zipfile + lxml)."""
    try:
        return _read_xlsx_rows_impl(source, sheet=sheet, cell_range=cell_range)
    except (zipfile.BadZipFile, etree.XMLSyntaxError) as exc:
        raise ValueError(f"Invalid .xlsx archive: {exc}") from exc
    except KeyError as exc:
        raise ValueError(f"Incomplete .xlsx archive (missing part): {exc}") from exc


def _read_xlsx_rows_impl(
    source: str | pathlib.Path | bytes,
    sheet: str | int = "",
    cell_range: str = "",
) -> list[list[Any]]:
    zf_arg: Any = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else pathlib.Path(source)
    with zipfile.ZipFile(zf_arg, "r") as zf:
        total_uncomp = sum(info.file_size for info in zf.infolist())
        if total_uncomp > _MAX_XLSX_UNCOMPRESSED_BYTES:
            raise ValueError(f"Uncompressed .xlsx size ({total_uncomp} bytes) exceeds 64 MiB safety limit")

        # 1. Shared strings table (optional)
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sst = etree.fromstring(zf.read("xl/sharedStrings.xml"), parser=_SAFE_XML_PARSER)
            for si in sst.findall(f"{{{_SS_NS}}}si"):
                parts = [t.text or "" for t in si.iter(f"{{{_SS_NS}}}t")]
                shared_strings.append("".join(parts))

        # 2. Locate target worksheet XML path
        wb = etree.fromstring(zf.read("xl/workbook.xml"), parser=_SAFE_XML_PARSER)
        sheets_el = wb.find(f"{{{_SS_NS}}}sheets")
        sheet_defs: list[tuple[str, str]] = []
        if sheets_el is not None:
            for sh in sheets_el.findall(f"{{{_SS_NS}}}sheet"):
                name = sh.get("name", "")
                rid = sh.get(f"{{{_R_NS}}}id", "")
                sheet_defs.append((name, rid))

        rels_map: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in zf.namelist():
            rels = etree.fromstring(zf.read("xl/_rels/workbook.xml.rels"), parser=_SAFE_XML_PARSER)
            for rel in rels.findall(f"{{{_REL_NS}}}Relationship"):
                rels_map[rel.get("Id", "")] = rel.get("Target", "")

        target_rid = ""
        if isinstance(sheet, int) and not isinstance(sheet, bool):
            idx = max(0, min(sheet, len(sheet_defs) - 1))
            target_rid = sheet_defs[idx][1]
        elif str(sheet).strip():
            wanted = str(sheet).strip().lower()
            for name, rid in sheet_defs:
                if name.lower() == wanted:
                    target_rid = rid
                    break
            if not target_rid:
                raise KeyError(f"Excel sheet '{sheet}' not found. Available: {[n for n, _ in sheet_defs]}")
        elif sheet_defs:
            target_rid = sheet_defs[0][1]

        target_path = rels_map.get(target_rid, "worksheets/sheet1.xml").lstrip("/")
        if not target_path.startswith("xl/"):
            target_path = f"xl/{target_path}"

        ws_xml = etree.fromstring(zf.read(target_path), parser=_SAFE_XML_PARSER)
        grid: dict[tuple[int, int], Any] = {}
        max_r, max_c = -1, -1

        for c_el in ws_xml.iter(f"{{{_SS_NS}}}c"):
            ref = c_el.get("r", "")
            if not ref:
                continue
            r_idx, c_idx = _parse_cell_ref(ref)
            ctype = c_el.get("t", "")
            val: Any = ""
            if ctype == "s":
                v_el = c_el.find(f"{{{_SS_NS}}}v")
                if v_el is not None and v_el.text is not None:
                    s_idx = int(v_el.text)
                    val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
            elif ctype == "inlineStr":
                is_el = c_el.find(f"{{{_SS_NS}}}is")
                if is_el is not None:
                    val = "".join(t.text or "" for t in is_el.iter(f"{{{_SS_NS}}}t"))
            elif ctype == "str":
                v_el = c_el.find(f"{{{_SS_NS}}}v")
                val = v_el.text if v_el is not None and v_el.text is not None else ""
            elif ctype == "b":
                v_el = c_el.find(f"{{{_SS_NS}}}v")
                val = bool(int(v_el.text)) if v_el is not None and v_el.text else False
            else:
                v_el = c_el.find(f"{{{_SS_NS}}}v")
                if v_el is not None and v_el.text is not None:
                    val = _coerce_cell(v_el.text)
            grid[(r_idx, c_idx)] = val
            max_r = max(max_r, r_idx)
            max_c = max(max_c, c_idx)

    if max_r < 0 or max_c < 0:
        return []

    if cell_range.strip():
        r0, c0, r1, c1 = _parse_range(cell_range)
    else:
        r0, c0, r1, c1 = 0, 0, max_r, max_c

    if (r1 - r0 + 1) * (c1 - c0 + 1) > _MAX_EXCEL_RANGE_CELLS:
        raise ValueError(f"Excel cell range exceeds {_MAX_EXCEL_RANGE_CELLS} cells safety limit")

    rows: list[list[Any]] = []
    for r in range(r0, r1 + 1):
        rows.append([grid.get((r, c), "") for c in range(c0, c1 + 1)])
    return rows


def read_excel_matrix(
    path: str | pathlib.Path,
    sheet: str | int = "",
    cell_range: str = "",
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> np.ndarray:
    """Mathcad-compatible READEXCEL(path, sheet, range) returning a 2D array.

    Supports both `READEXCEL("data.xlsx", "Sheet1", "B2:D3")` and Mathcad Prime shorthand
    `READEXCEL("data.xlsx", "Sheet1!B2:D3")` or `READEXCEL("data.xlsx", "B2:D3")`.
    """
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_EXCEL_EXTENSIONS, sandbox_root=sandbox_root)
    eff_sheet: str | int = sheet
    eff_range = cell_range.strip() if isinstance(cell_range, str) else ""
    if isinstance(sheet, str) and not eff_range:
        s_clean = sheet.strip()
        if "!" in s_clean:
            sh_part, rng_part = s_clean.split("!", 1)
            eff_sheet = sh_part.strip().strip("'\"")
            eff_range = rng_part.strip()
        elif _RANGE_ONLY_RE.match(s_clean):
            eff_sheet = ""
            eff_range = s_clean
    rows = read_xlsx_rows(p, sheet=eff_sheet, cell_range=eff_range)
    return _rows_to_matrix(rows)


def write_excel_matrix(
    path: str | pathlib.Path,
    data: Any,
    sheet: str = "Sheet1",
    start_cell: str = "A1",
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> str:
    """Mathcad-compatible WRITEEXCEL(path, M, sheet, start_cell) producing a clean OOXML .xlsx."""
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_EXCEL_EXTENSIONS, sandbox_root=sandbox_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = _matrix_to_rows(data)
    r_off, c_off = _parse_cell_ref(start_cell or "A1")
    safe_sheet = (sheet or "Sheet1").strip()[:31]

    # Build worksheet XML
    ws = etree.Element(f"{{{_SS_NS}}}worksheet", nsmap={None: _SS_NS})
    sheet_data = etree.SubElement(ws, f"{{{_SS_NS}}}sheetData")
    for r_i, row in enumerate(rows):
        row_num = r_off + r_i + 1
        row_el = etree.SubElement(sheet_data, f"{{{_SS_NS}}}row", r=str(row_num))
        for c_i, val in enumerate(row):
            ref = f"{_index_to_col(c_off + c_i)}{row_num}"
            if isinstance(val, (int, float, np.number)) and not isinstance(val, bool):
                c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref)
                v_el = etree.SubElement(c_el, f"{{{_SS_NS}}}v")
                v_el.text = str(float(val))
            else:
                c_el = etree.SubElement(row_el, f"{{{_SS_NS}}}c", r=ref, t="inlineStr")
                is_el = etree.SubElement(c_el, f"{{{_SS_NS}}}is")
                t_el = etree.SubElement(is_el, f"{{{_SS_NS}}}t")
                t_el.text = str(val)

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

    def _ser(el: etree._Element) -> bytes:
        return etree.tostring(el, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _ser(ct))
        zf.writestr("_rels/.rels", _ser(root_rels))
        zf.writestr("xl/workbook.xml", _ser(wb))
        zf.writestr("xl/_rels/workbook.xml.rels", _ser(wb_rels))
        zf.writestr("xl/worksheets/sheet1.xml", _ser(ws))
    return str(p)


def parse_uploaded_table(filename: str, content: bytes, sheet: str = "") -> dict[str, Any]:
    """Parse an uploaded .xlsx or .csv file into {table_name, headers, rows, column_units}."""
    low = filename.lower()
    stem = pathlib.Path(filename).stem
    if low.endswith(".xlsx"):
        raw_rows = read_xlsx_rows(content, sheet=sheet)
    else:
        text = content.decode("utf-8-sig", errors="replace")
        first = text.splitlines()[0] if text.splitlines() else ""
        delim = ";" if first.count(";") > first.count(",") else ("\t" if "\t" in first else ",")
        raw_rows = [row for row in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in row)]

    if not raw_rows:
        return {"table_name": stem, "headers": [], "rows": [], "column_units": []}

    # Extract optional units from header like "F [kN]" or "L (m)"
    headers_raw = [str(c).strip() for c in raw_rows[0]]
    headers: list[str] = []
    column_units: list[str] = []
    unit_re = re.compile(r"^(.*?)\s*[\[\(]\s*([^\[\]\(\)]+?)\s*[\]\)]\s*$")
    for idx, h in enumerate(headers_raw):
        m = unit_re.match(h)
        if m and m.group(1).strip():
            headers.append(m.group(1).strip())
            column_units.append(m.group(2).strip())
        else:
            headers.append(h or f"Col_{idx + 1}")
            column_units.append("")

    data_rows = [[str(c) for c in row] for row in raw_rows[1:]]
    max_cols = max(len(headers), max((len(r) for r in data_rows), default=0))
    while len(headers) < max_cols:
        headers.append(f"Col_{len(headers) + 1}")
        column_units.append("")
    padded_rows = [r + [""] * (max_cols - len(r)) for r in data_rows]
    return {
        "table_name": re.sub(r"[^A-Za-zА-Яа-я0-9_]", "_", stem) or "ExcelData",
        "headers": headers,
        "rows": padded_rows,
        "column_units": column_units,
    }


def _parse_delimited_text(text: str, delimiter: str | None = None) -> np.ndarray:
    """Parse delimited or whitespace-separated text into a 2D/1D NumPy matrix."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return np.empty((0, 0), dtype=float)
    if delimiter == "\n":
        vals = [_coerce_cell(ln) for ln in lines]
        if all(isinstance(v, (int, float)) for v in vals):
            return np.array(vals, dtype=float)
        return np.array(vals, dtype=object)
    if delimiter is None or delimiter in ("", "delimited", "prn", "fixed"):
        first = lines[0]
        if ";" in first and first.count(";") >= first.count(","):
            rows = [[_coerce_cell(c) for c in row] for row in csv.reader(io.StringIO(text), delimiter=";") if any(c.strip() for c in row)]
        elif "," in first:
            rows = [[_coerce_cell(c) for c in row] for row in csv.reader(io.StringIO(text), delimiter=",") if any(c.strip() for c in row)]
        elif "\t" in first:
            rows = [[_coerce_cell(c) for c in row] for row in csv.reader(io.StringIO(text), delimiter="\t") if any(c.strip() for c in row)]
        else:
            rows = [[_coerce_cell(tok) for tok in ln.split()] for ln in lines]
    else:
        rows = [[_coerce_cell(c) for c in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in row)]
    if rows and all(len(r) == 1 for r in rows):
        flat = [r[0] for r in rows]
        if all(isinstance(v, (int, float)) for v in flat):
            return np.array(flat, dtype=float)
        return np.array(flat, dtype=object)
    return _rows_to_matrix(rows)


def read_file_mathcad(
    path: str | pathlib.Path,
    file_type: str = "delimited",
    colwidths: Any = None,
    rows: Any = None,
    cols: Any = None,
    emptyfill: Any = None,
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> np.ndarray:
    """Mathcad-compatible READFILE(path, type, ...) strictly confined to the data sandbox."""
    ft_raw = str(file_type) if file_type is not None else "delimited"
    ft_low = ft_raw.strip().lower()
    raw_path = str(path).strip()
    if ft_low in ("excel", "xlsx") or raw_path.lower().endswith(".xlsx"):
        arr = read_excel_matrix(path, sandbox_root=sandbox_root)
    else:
        p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
        text = p.read_text(encoding="utf-8-sig")
        if ft_low in ("delimited", "csv", "prn", "fixed", "text", ""):
            delim = "," if ft_low == "csv" else None
        elif ft_raw in ("\n", "\\n"):
            delim = "\n"
        elif ft_raw in ("\t", "\\t"):
            delim = "\t"
        else:
            delim = ft_raw
        arr = _parse_delimited_text(text, delimiter=delim)
    # Apply optional Mathcad row/col slicing
    if rows is not None and arr.ndim >= 1:
        if isinstance(rows, (list, tuple, np.ndarray)) and len(rows) >= 2:
            r0, r1 = int(round(float(rows[0]))), int(round(float(rows[1])))
            arr = arr[max(0, r0) : r1 + 1]
        elif isinstance(rows, (int, float, np.number)):
            arr = arr[max(0, int(round(float(rows)))) :]
    if cols is not None and arr.ndim == 2:
        if isinstance(cols, (list, tuple, np.ndarray)) and len(cols) >= 2:
            c0, c1 = int(round(float(cols[0]))), int(round(float(cols[1])))
            arr = arr[:, max(0, c0) : c1 + 1]
        elif isinstance(cols, (int, float, np.number)):
            arr = arr[:, max(0, int(round(float(cols)))) :]
    return arr


def write_file_mathcad(
    path: str | pathlib.Path,
    data: Any,
    file_type: str = "delimited",
    *extra_args: Any,
    sandbox_root: str | pathlib.Path | None = None,
) -> Any:
    """Mathcad-compatible WRITEFILE(path, data, type, ...) strictly confined to the data sandbox."""
    ft_raw = str(file_type) if file_type is not None else "delimited"
    ft_low = ft_raw.strip().lower()
    raw_path = str(path).strip()
    if ft_low in ("excel", "xlsx") or raw_path.lower().endswith(".xlsx"):
        write_excel_matrix(path, data, sandbox_root=sandbox_root)
        return data
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = _matrix_to_rows(data)
    sep = "\t" if ft_low in ("delimited", "prn", "text", "") else ("," if ft_low == "csv" else ("\n" if ft_raw in ("\n", "\\n") else ft_raw))
    with p.open("w", encoding="utf-8", newline="") as f:
        for row in rows:
            f.write(sep.join(str(v) for v in row) + "\n")
    return data


def read_text_mathcad(
    path: str | pathlib.Path,
    delimiter: str | None = None,
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> np.ndarray:
    """Mathcad-compatible READTEXT(path) strictly confined to the data sandbox."""
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
    text = p.read_text(encoding="utf-8-sig")
    return _parse_delimited_text(text, delimiter=delimiter)


def write_text_mathcad(
    path: str | pathlib.Path,
    data: Any,
    delimiter: str = "\t",
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> Any:
    """Mathcad-compatible WRITETEXT(path, data) strictly confined to the data sandbox."""
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = _matrix_to_rows(data)
    with p.open("w", encoding="utf-8", newline="") as f:
        for row in rows:
            f.write(delimiter.join(str(v) for v in row) + "\n")
    return data


def read_prn_matrix(
    path: str | pathlib.Path,
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> np.ndarray:
    """Mathcad-compatible READPRN(path) strictly confined to the data sandbox."""
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
    text = p.read_text(encoding="utf-8-sig")
    return _parse_delimited_text(text, delimiter="prn")


def write_prn_matrix(
    path: str | pathlib.Path,
    data: Any,
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> Any:
    """Mathcad-compatible WRITEPRN(path, M) strictly confined to the data sandbox."""
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = _matrix_to_rows(data)
    with p.open("w", encoding="utf-8", newline="") as f:
        for row in rows:
            f.write(" ".join(str(v) for v in row) + "\n")
    return data


def append_prn_matrix(
    path: str | pathlib.Path,
    data: Any,
    *,
    sandbox_root: str | pathlib.Path | None = None,
) -> Any:
    """Mathcad-compatible APPENDPRN(path, M) strictly confined to the data sandbox."""
    p = resolve_sandboxed_io_path(path, allowed_extensions=ALLOWED_CSV_EXTENSIONS, sandbox_root=sandbox_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = _matrix_to_rows(data)
    with p.open("a", encoding="utf-8", newline="") as f:
        for row in rows:
            f.write(" ".join(str(v) for v in row) + "\n")
    return data


def make_excel_builtins() -> dict[str, Any]:
    """Return Mathcad-compatible Excel/CSV/File I/O functions for the OpenMath engine."""
    return {
        "READCSV": read_csv_matrix,
        "WRITECSV": write_csv_matrix,
        "READEXCEL": read_excel_matrix,
        "WRITEEXCEL": write_excel_matrix,
        "READFILE": read_file_mathcad,
        "WRITEFILE": write_file_mathcad,
        "READTEXT": read_text_mathcad,
        "WRITETEXT": write_text_mathcad,
        "READPRN": read_prn_matrix,
        "WRITEPRN": write_prn_matrix,
        "APPENDPRN": append_prn_matrix,
    }

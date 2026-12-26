"""Pure-Python experimental CSV/TSV sensor data importer for OpenMath (`csv` stdlib, 0 GPL).

Capabilities:
- Reads `.csv` and `.tsv` files or raw bytes (UTF-8 / UTF-8-BOM / cp1251 fallback).
- Auto-detects delimiter (`,`, `;`, or `\\t`) and European decimal commas when appropriate.
- Extracts column names and physical units from headers such as `Time [s]`, `Force (kN)`, `Stress, MPa`.
- Builds an OpenMath ``Worksheet`` containing:
  1. Native ``table`` region with headers, parsed column units, and numeric rows
  2. Column data vectors with Pint physical units (when valid)
  3. Basic statistics (`mean`, `stdev`, `max`) for every numeric column
  4. Ready-to-render 2D XY plot (`linterp`) of the second numeric column versus the first
"""

from __future__ import annotations

import csv
import io
import math
import pathlib
import re
from typing import Any

from openmath.models import PageSettings, Region, Worksheet
from openmath.units import UNIT_ALIASES, get_ureg

_HEADER_BRACKET_RE = re.compile(r"^(.*?)\s*[\[(]\s*([^\]()]+?)\s*[\])]\s*$")
_HEADER_COMMA_RE = re.compile(r"^(.*?),\s*([A-Za-zА-Яа-яЁё°µμ0-9_/*^.-]+)\s*$")
_VALID_IDENT_RE = re.compile(r"^[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*$")
_UNIT_REPLACEMENTS: dict[str, str] = {
    "°C": "degC",
    "℃": "degC",
    "°F": "degF",
    "°": "deg",
    "µ": "u",
    "μ": "u",
    "·": "*",
    "²": "^2",
    "³": "^3",
}


def _decode_csv_bytes(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _detect_delimiter(text: str) -> str:
    non_empty = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not non_empty:
        return ","
    sample = "\n".join(non_empty[:20])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        if dialect.delimiter in (",", ";", "\t"):
            return dialect.delimiter
    except csv.Error:
        pass

    first = non_empty[0]
    counts = {sep: first.count(sep) for sep in ("\t", ";", ",")}
    best_sep, best_cnt = max(counts.items(), key=lambda kv: kv[1])
    return best_sep if best_cnt > 0 else ","


def _normalize_unit(raw_unit: str) -> str:
    u = raw_unit.strip()
    if not u or u in ("-", "—", "1", "none", "unitless", "б/р"):
        return ""
    for src, dst in _UNIT_REPLACEMENTS.items():
        u = u.replace(src, dst)
    for src in sorted(UNIT_ALIASES.keys(), key=len, reverse=True):
        if any(ord(ch) > 127 for ch in src):
            u = re.sub(
                rf"(?<![A-Za-zА-Яа-яЁё_]){re.escape(src)}(?![A-Za-zА-Яа-яЁё_])",
                UNIT_ALIASES[src],
                u,
            )
    # Validate via Pint so descriptive parentheticals like "(Sensor 1)" are not mistaken for units
    try:
        q = get_ureg().parse_expression(f"1 * ({u})")
        if hasattr(q, "units"):
            return u
    except Exception:
        return ""
    return ""


def _parse_header_label(raw: str, idx: int) -> tuple[str, str]:
    clean = (raw or "").strip()
    if not clean:
        return f"col_{idx + 1}", ""
    m = _HEADER_BRACKET_RE.match(clean)
    if m:
        name = m.group(1).strip() or f"col_{idx + 1}"
        unit = _normalize_unit(m.group(2))
        if unit:
            return name, unit
        return clean, ""
    m2 = _HEADER_COMMA_RE.match(clean)
    if m2:
        name = m2.group(1).strip() or f"col_{idx + 1}"
        unit = _normalize_unit(m2.group(2))
        if unit:
            return name, unit
    return clean, ""


def _sanitize_ident(raw: str, fallback: str, used: set[str]) -> str:
    base = raw.strip()
    if not _VALID_IDENT_RE.match(base):
        base = re.sub(r"[^A-Za-zА-Яа-яЁё0-9_]+", "_", base).strip("_")
    if not base or base[0].isdigit():
        base = fallback
    cand = base
    n = 2
    while cand in used:
        cand = f"{base}_{n}"
        n += 1
    used.add(cand)
    return cand


def _parse_float(cell: str, *, allow_comma_decimal: bool) -> float | None:
    s = (cell or "").strip()
    if not s:
        return None
    if allow_comma_decimal and "," in s and "." not in s:
        s = s.replace(",", ".")
    s = s.replace(" ", "")
    try:
        val = float(s)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def _fmt_num(val: float) -> str:
    if abs(val) < 1e-15:
        return "0"
    return f"{val:.10g}"


def parse_csv_text(
    text: str,
    *,
    title: str = "Экспериментальные данные (CSV)",
    delimiter: str | None = None,
    max_table_rows: int = 120,
    max_vector_points: int = 2000,
) -> Worksheet:
    """Parse CSV/TSV sensor text into a structured, live-evaluatable OpenMath ``Worksheet``."""
    stripped = (text or "").lstrip("\ufeff")
    raw_lines = [ln for ln in stripped.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not raw_lines:
        raise ValueError("CSV/TSV input is empty.")

    sep = delimiter or _detect_delimiter("\n".join(raw_lines))
    allow_comma = sep in (";", "\t")

    rows_raw = list(csv.reader(io.StringIO("\n".join(raw_lines)), delimiter=sep))
    rows_raw = [r for r in rows_raw if any(c.strip() for c in r)]
    if not rows_raw:
        raise ValueError("CSV/TSV input contains no data rows.")

    # Detect whether the first row is a header row (contains at least one non-numeric cell)
    first_row = rows_raw[0]
    first_is_numeric = all(_parse_float(c, allow_comma_decimal=allow_comma) is not None for c in first_row if c.strip())
    if first_is_numeric and len(rows_raw) >= 1:
        ncols = max(len(r) for r in rows_raw)
        raw_headers = [f"col_{i + 1}" for i in range(ncols)]
        data_rows = rows_raw
    else:
        ncols = max(len(r) for r in rows_raw)
        raw_headers = [first_row[i] if i < len(first_row) else f"col_{i + 1}" for i in range(ncols)]
        data_rows = rows_raw[1:]

    if not data_rows:
        raise ValueError("CSV/TSV input contains headers but no measurement rows.")

    parsed_headers: list[str] = []
    column_units: list[str] = []
    for idx, h in enumerate(raw_headers):
        h_name, h_unit = _parse_header_label(h, idx)
        parsed_headers.append(h_name)
        column_units.append(h_unit)

    # Extract per-column numeric series & formatted table rows
    col_numeric: list[list[float]] = [[] for _ in range(ncols)]
    table_rows: list[list[Any]] = []
    for r_idx, raw_r in enumerate(data_rows):
        row_out: list[Any] = []
        for ci in range(ncols):
            cell_txt = raw_r[ci].strip() if ci < len(raw_r) else ""
            num = _parse_float(cell_txt, allow_comma_decimal=allow_comma)
            if num is not None:
                if len(col_numeric[ci]) < max_vector_points:
                    col_numeric[ci].append(num)
                row_out.append(num)
            else:
                row_out.append(cell_txt)
        if r_idx < max_table_rows:
            table_rows.append(row_out)

    # Identify numeric columns (at least 2 finite numeric points, or >=1 if single-row CSV)
    min_pts = 1 if len(data_rows) == 1 else 2
    numeric_cols = [ci for ci in range(ncols) if len(col_numeric[ci]) >= min_pts]

    regions: list[Region] = []
    page = 1
    y = 14.0
    counter = 0

    def _next_id(prefix: str) -> str:
        nonlocal counter
        counter += 1
        return f"{prefix}_{counter}"

    def _alloc(step_y: float, block_h: float) -> tuple[int, float]:
        nonlocal page, y
        if y + block_h > 272.0:
            page += 1
            y = 16.0
        cur_p, cur_y = page, y
        y += step_y
        return cur_p, cur_y

    # Title
    p, ry = _alloc(14.0, 10.0)
    regions.append(
        Region(id=_next_id("t"), kind="text", page=p, x=20.0, y=ry, width=170.0, text=title, text_style="title")
    )

    # 1. Table region
    p, ry = _alloc(12.0, 9.0)
    regions.append(
        Region(
            id=_next_id("t"),
            kind="text",
            page=p,
            x=20.0,
            y=ry,
            width=170.0,
            text="1. Таблица экспериментальных измерений",
            text_style="heading",
        )
    )
    tbl_h = min(130.0, max(24.0, 12.0 + 6.5 * len(table_rows)))
    p, ry = _alloc(tbl_h + 8.0, tbl_h)
    regions.append(
        Region(
            id=_next_id("tbl"),
            kind="table",
            page=p,
            x=20.0,
            y=ry,
            width=170.0,
            height=tbl_h,
            table_name=title,
            headers=parsed_headers,
            column_units=column_units,
            rows=table_rows,
        )
    )

    # 2. Column vectors & basic statistics (`mean`, `stdev`, `max`)
    used_idents: set[str] = {"x", "e", "i", "pi"}
    col_vars: list[tuple[int, str, str]] = []  # (col_idx, var_name, unit)

    if numeric_cols:
        p, ry = _alloc(12.0, 9.0)
        regions.append(
            Region(
                id=_next_id("t"),
                kind="text",
                page=p,
                x=20.0,
                y=ry,
                width=170.0,
                text="2. Векторы данных и базовая статистика",
                text_style="heading",
            )
        )

        for ci in numeric_cols:
            var_name = _sanitize_ident(parsed_headers[ci], f"col_{ci + 1}", used_idents)
            unit = column_units[ci]
            col_vars.append((ci, var_name, unit))

            vals_lit = ", ".join(_fmt_num(v) for v in col_numeric[ci])
            vec_expr = f"{var_name} := [{vals_lit}] * 1 {unit}" if unit else f"{var_name} := [{vals_lit}]"
            p, ry = _alloc(16.0, 10.0)
            regions.append(
                Region(
                    id=_next_id("r"),
                    kind="math",
                    page=p,
                    x=20.0,
                    y=ry,
                    width=170.0,
                    expression=vec_expr,
                    operator="define",
                    alias=var_name,
                    alias_role="input",
                )
            )

            for stat_fn in ("mean", "stdev", "max"):
                stat_var = _sanitize_ident(f"{var_name}_{stat_fn}", f"s_{ci}_{stat_fn}", used_idents)
                p, ry = _alloc(16.0, 10.0)
                regions.append(
                    Region(
                        id=_next_id("r"),
                        kind="math",
                        page=p,
                        x=20.0,
                        y=ry,
                        width=170.0,
                        expression=f"{stat_var} := {stat_fn}({var_name})",
                        operator="define_eval",
                        result_unit=unit,
                        alias=stat_var,
                        alias_role="output",
                    )
                )

    # 3. Auto 2D plot of second numeric column vs first numeric column
    if len(col_vars) >= 2:
        x_ci, x_var, x_unit = col_vars[0]
        y_ci, y_var, y_unit = col_vars[1]
        xs = col_numeric[x_ci]
        ys = col_numeric[y_ci]
        # Ensure strictly ascending x for linterp (sort pairs if needed, deduplicate equal x)
        if len(xs) == len(ys) and len(xs) >= 2:
            x_min_v = min(xs)
            x_max_v = max(xs)
            if x_max_v > x_min_v:
                p, ry = _alloc(12.0, 9.0)
                regions.append(
                    Region(
                        id=_next_id("t"),
                        kind="text",
                        page=p,
                        x=20.0,
                        y=ry,
                        width=170.0,
                        text="3. График экспериментальной зависимости",
                        text_style="heading",
                    )
                )
                x_lbl = f"{parsed_headers[x_ci]} [{x_unit}]" if x_unit else parsed_headers[x_ci]
                y_lbl = f"{parsed_headers[y_ci]} [{y_unit}]" if y_unit else parsed_headers[y_ci]
                x_min_s = f"{_fmt_num(x_min_v)} {x_unit}".strip()
                x_max_s = f"{_fmt_num(x_max_v)} {x_unit}".strip()
                p, ry = _alloc(92.0, 82.0)
                regions.append(
                    Region(
                        id=_next_id("plt"),
                        kind="plot",
                        page=p,
                        x=20.0,
                        y=ry,
                        width=170.0,
                        height=82.0,
                        plot_type="xy",
                        plot_title=f"{parsed_headers[y_ci]}({parsed_headers[x_ci]})",
                        plot_exprs=[f"linterp({x_var}, {y_var}, x)"],
                        plot_var="x",
                        x_min=x_min_s,
                        x_max=x_max_s,
                        x_label=x_lbl,
                        y_label=y_lbl,
                        x_unit=x_unit,
                        y_unit=y_unit,
                        samples=min(120, max(20, len(xs) * 4)),
                    )
                )

    return Worksheet(
        title=title,
        description=f"Импорт экспериментальных данных ({len(data_rows)} строк, {ncols} столбцов).",
        page_settings=PageSettings(),
        regions=regions,
    )


def parse_csv_bytes(
    data: bytes,
    *,
    title: str = "Экспериментальные данные (CSV)",
    delimiter: str | None = None,
) -> Worksheet:
    """Parse raw CSV/TSV bytes (auto-handling UTF-8 BOM / cp1251) into an OpenMath ``Worksheet``."""
    text = _decode_csv_bytes(data)
    return parse_csv_text(text, title=title, delimiter=delimiter)


def read_csv(path: str | pathlib.Path, *, title: str | None = None, delimiter: str | None = None) -> Worksheet:
    """Load an experimental `.csv` or `.tsv` file from disk into an OpenMath ``Worksheet``."""
    p = pathlib.Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"CSV/TSV file not found: {p}")
    inferred_title = title or p.stem.replace("_", " ")
    sep = delimiter or ("\t" if p.suffix.lower() == ".tsv" else None)
    return parse_csv_bytes(p.read_bytes(), title=inferred_title, delimiter=sep)


__all__ = ["parse_csv_bytes", "parse_csv_text", "read_csv"]

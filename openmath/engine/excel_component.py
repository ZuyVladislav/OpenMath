"""Embedded ExcelComponent formula recalculator and Excel/Word clipboard I/O.

Uses the native Rust/PyO3 `openmath_excel` (`ironcalc_base`, Apache-2.0) multi-sheet formula
engine as the primary backend (`backend="rust_ironcalc"`) with a transparent pure-Python
fallback (`backend="python"`), zero GPL/AGPL dependencies, and zero COM/Excel runtime.

Supports:
- Multi-sheet workbook recalculation (`Sheet1!A1:C10`, `'Лист 2'!B4`), hundreds of standard
  Excel functions plus Russian localized function names (`СУММ`, `СРЗНАЧ`, `МИН`, `МАКС`,
  `ЕСЛИ`, `ВПР`, `ГПР`, `ИНДЕКС`, `ПОИСКПОЗ`, `СУММЕСЛИ`, `СЧЁТЕСЛИ`, `ЕСЛИОШИБКА`,
  `ОКРУГЛ`, `КОРЕНЬ`, `СТЕПЕНЬ`, etc.), `DefinedName`, structured `Table` references,
  dynamic array spills, `R1C1` conversion, and `NumberFormat/Locale`.
- Safety limits against formula bombs, cyclic references, and oversized ranges.
- Reactive recalculation of embedded `.xlsx` bytes (`ExcelComponent` from `.mcdx`) when
  worksheet input variables change, returning updated output values and updated `.xlsx` bytes.
- Bidirectional clipboard parsing/formatting for Excel (TSV) and Microsoft Word (HTML `<table>`)
  while preserving column units (e.g. `F [kN]`, `σ (MPa)`, or a dedicated `[unit]` row).
"""

from __future__ import annotations

import base64
import csv
from decimal import Decimal, ROUND_HALF_UP
import html as _html
import io
import json
import math
import os
import posixpath
import re
import statistics
import zipfile
from typing import Any

import numpy as np
import pint
from lxml import etree

try:
    import openmath_excel as _rust_excel  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - optional native wheel fallback
    _rust_excel = None

from openmath.engine.excel_io import (
    _MAX_EXCEL_RANGE_CELLS,
    _MAX_XLSX_UNCOMPRESSED_BYTES,
    _R_NS,
    _REL_NS,
    _SAFE_XML_PARSER,
    _SS_NS,
    _col_to_index,
    _index_to_col,
    _parse_cell_ref,
    _parse_range,
)

class ExcelError(Exception):
    """Typed Excel error value (`#N/A`, `#DIV/0!`, `#REF!`, etc.) distinct from plain strings like `"#N/A"`."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code

    def __str__(self) -> str:
        return self.code

    def __repr__(self) -> str:
        return f"ExcelError({self.code!r})"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, ExcelError):
            return self.code == other.code
        return False


class _ExcelCircularRefError(Exception):
    """Un-catchable structural circular reference error (`#CIRC!`); NEVER swallowed by IFERROR/IFNA."""


class _ExcelLimitError(Exception):
    """Un-catchable safety resource limit error; NEVER swallowed by IFERROR/IFNA."""


_EXCEL_ERROR_CODES = frozenset(
    {
        "#DIV/0!",
        "#N/A",
        "#NAME?",
        "#NULL!",
        "#NUM!",
        "#REF!",
        "#VALUE!",
        "#CIRC!",
        "#SPILL!",
        "#CALC!",
        "#ERROR!",
        "#N/IMPL!",
    }
)


def is_rust_excel_available() -> bool:
    """Return True when the native Rust `openmath_excel` (`ironcalc_base`) module is loaded."""
    return _rust_excel is not None


def get_excel_backend_info() -> dict[str, Any]:
    """Return metadata about the active ExcelComponent calculation backend."""
    env_override = os.environ.get("OPENMATH_EXCEL_BACKEND", "auto").strip().lower()
    if _rust_excel is not None and env_override != "python":
        try:
            info = json.loads(_rust_excel.engine_info())
        except Exception:
            info = {"name": "openmath_excel", "engine": "ironcalc_base"}
        return {"backend": "rust_ironcalc", "available": True, "info": info}
    return {
        "backend": "python",
        "available": _rust_excel is not None,
        "info": {"name": "openmath_python_fallback", "engine": "python_recursive_descent"},
    }


def _should_use_rust_backend(backend: str = "auto") -> bool:
    req = (backend or "auto").strip().lower()
    if req in ("python", "python_fallback", "fallback"):
        return False
    if req in ("rust", "rust_ironcalc", "ironcalc"):
        if _rust_excel is None:
            raise RuntimeError("Native Rust openmath_excel backend requested but not installed")
        return True
    if req != "auto":
        raise ValueError(f"Unknown Excel backend {backend!r} (expected 'auto', 'rust_ironcalc', or 'python').")
    env_override = os.environ.get("OPENMATH_EXCEL_BACKEND", "auto").strip().lower()
    if env_override in ("python", "python_fallback", "fallback"):
        return False
    return _rust_excel is not None


def _extract_excel_error_code(exc: BaseException) -> str:
    """Map a Python fallback formula exception to its canonical Excel `#ERR!` token."""
    msg = str(exc).upper()
    for code in ("#DIV/0!", "#N/A", "#REF!", "#NAME?", "#VALUE!", "#NUM!", "#NULL!", "#SPILL!", "#CIRC!", "#CALC!"):
        if code in msg:
            return code
    if "CIRCULAR" in msg:
        return "#CIRC!"
    if "DIVISION BY ZERO" in msg:
        return "#DIV/0!"
    return "#VALUE!"


def _to_tagged_value(val: Any) -> dict[str, Any]:
    if val is None or val == "":
        return {"type": "blank"}
    if isinstance(val, bool):
        return {"type": "boolean", "value": val}
    if isinstance(val, pint.Quantity):
        val = val.magnitude
    if isinstance(val, (int, float, np.number)):
        fval = float(val)
        if not math.isfinite(fval):
            return {"type": "error", "value": "#NUM!"}
        return {"type": "number", "value": fval}
    s = str(val)
    if s in _EXCEL_ERROR_CODES:
        return {"type": "error", "value": s}
    return {"type": "text", "value": s}


def _from_tagged_value(tagged: dict[str, Any]) -> tuple[Any, str | None]:
    kind = tagged.get("type", "blank")
    if kind == "blank":
        return "", None
    if kind == "number":
        return float(tagged.get("value", 0.0)), None
    if kind == "boolean":
        return bool(tagged.get("value", False)), None
    if kind == "text":
        return str(tagged.get("value", "")), None
    if kind == "error":
        err = str(tagged.get("value", "#VALUE!"))
        return ExcelError(err), err
    return "", None


def convert_r1c1_to_a1(formula: str, row: int, col: int) -> str:
    """Convert an Excel R1C1 formula to A1 notation relative to 1-indexed `(row, col)`."""
    if _rust_excel is None:
        raise RuntimeError("R1C1 conversion requires the native openmath_excel module")
    return str(_rust_excel.r1c1_to_a1(formula, int(row), int(col)))


_DEFAULT_EXCEL_LIMITS: dict[str, int] = {
    "max_sheets": 256,
    "max_cells": 250_000,
    "max_formula_len": 8_192,
    "max_formula_tokens": 768,
    "max_formula_depth": 64,
    "max_range_cells": 250_000,
    "max_eval_depth": 96,
}


def _resolve_excel_limits(limits: dict[str, int] | None) -> dict[str, int]:
    out = dict(_DEFAULT_EXCEL_LIMITS)
    if limits:
        for k, v in limits.items():
            if k in out and v is not None:
                out[k] = max(0, int(v))
    return out


def _round_half_away_from_zero(val: float, dec_places: int) -> Decimal:
    """Excel-compatible round-half-away-from-zero (e.g. `2.5` with `"0"` -> `3`, `-2.5` -> `-3`)."""
    d = Decimal(repr(val))
    quant = Decimal("1") if dec_places <= 0 else Decimal("1." + "0" * dec_places)
    return d.quantize(quant, rounding=ROUND_HALF_UP)


def _format_excel_value_python(
    value: Any,
    format_code: str,
    *,
    locale: str = "en-US",
    date_1904: bool = False,
) -> dict[str, Any]:
    """Pure-Python Excel NumberFormat fallback matching core Rust ssfmt semantics."""
    _ = locale
    if value is None or value == "":
        return {"text": "", "color": None}
    if isinstance(value, ExcelError):
        return {"text": value.code, "color": None}
    if isinstance(value, bool):
        return {"text": "TRUE" if value else "FALSE", "color": None}
    if isinstance(value, str):
        return {"text": value, "color": None}
    try:
        num = float(value)
    except (TypeError, ValueError):
        return {"text": str(value), "color": None}

    fmt = (format_code or "").strip()
    if not fmt or fmt.lower() == "general":
        if num.is_integer():
            return {"text": str(int(num)), "color": None}
        return {"text": f"{num:.15g}", "color": None}

    # Split positive;negative;zero;text format sections outside quotes
    sections: list[str] = []
    cur_sec: list[str] = []
    in_q = False
    for ch_s in fmt:
        if ch_s == '"':
            in_q = not in_q
            cur_sec.append(ch_s)
        elif ch_s == ";" and not in_q:
            sections.append("".join(cur_sec))
            cur_sec = []
        else:
            cur_sec.append(ch_s)
    sections.append("".join(cur_sec))

    color: str | None = None
    if num < 0 and len(sections) >= 2:
        sec = sections[1].strip()
        abs_num = abs(num)
        explicit_neg_section = True
    elif num == 0 and len(sections) >= 3:
        sec = sections[2].strip()
        abs_num = 0.0
        explicit_neg_section = True
    else:
        sec = sections[0].strip()
        abs_num = abs(num) if (num < 0 and len(sections) >= 2) else num
        explicit_neg_section = False

    color_map = {
        "red": "#FF0000",
        "blue": "#0000FF",
        "green": "#008000",
        "yellow": "#FFFF00",
        "cyan": "#00FFFF",
        "magenta": "#FF00FF",
        "black": "#000000",
        "white": "#FFFFFF",
    }
    m_col = re.search(r"\[(Red|Blue|Green|Yellow|Cyan|Magenta|Black|White)\]", sec, re.IGNORECASE)
    if m_col:
        color = color_map.get(m_col.group(1).lower())
        sec = sec[: m_col.start()] + sec[m_col.end() :]

    # Extract quoted literal segments (" kN", "$", etc.) with placeholder tokens so they are never stripped
    lit_tokens: list[str] = []

    def _mask_lit(m_l: re.Match[str]) -> str:
        idx_l = len(lit_tokens)
        lit_tokens.append(m_l.group(1))
        return f"\x01LIT{idx_l}\x02"

    sec_masked = re.sub(r'"([^"]*)"', _mask_lit, sec)

    def _unmask_lits(s_out: str) -> str:
        for idx_l, lit_v in enumerate(lit_tokens):
            s_out = s_out.replace(f"\x01LIT{idx_l}\x02", lit_v)
        return s_out

    # Separate leading/trailing literal prefixes/suffixes around the numeric/date core
    m_affix = re.match(
        r"^((?:\x01LIT\d+\x02|\s|\$|€|£|₽|\()*)(.*?)((?:\x01LIT\d+\x02|\s|%|\$|€|£|₽|\))*)$",
        sec_masked,
    )
    prefix_raw = m_affix.group(1) if m_affix else ""
    core_sec = m_affix.group(2) if m_affix else sec_masked
    suffix_raw = m_affix.group(3) if m_affix else ""
    low_core = sec_masked.lower()

    # Date and/or Time formats (yyyy-mm-dd, dd.mm.yyyy, hh:mm:ss, h:mm)
    has_date = any(tok in low_core for tok in ("yyyy", "yy")) and ("m" in low_core or "d" in low_core)
    has_time = (":" in low_core) and ("h" in low_core or "s" in low_core)
    if has_date or has_time:
        import datetime as _dt

        txt = sec_masked
        if has_date:
            serial = int(math.floor(num))
            if date_1904:
                dt_val = _dt.date(1904, 1, 1) + _dt.timedelta(days=serial)
                y_s, m_s, d_s = f"{dt_val.year:04d}", f"{dt_val.month:02d}", f"{dt_val.day:02d}"
            elif serial == 60:
                y_s, m_s, d_s = "1900", "02", "29"
            else:
                adj = serial - 1 if serial > 60 else serial
                dt_val = _dt.date(1899, 12, 31) + _dt.timedelta(days=adj)
                y_s, m_s, d_s = f"{dt_val.year:04d}", f"{dt_val.month:02d}", f"{dt_val.day:02d}"
            txt = re.sub(r"yyyy", y_s, txt, flags=re.IGNORECASE)
            txt = re.sub(r"yy", y_s[-2:], txt, flags=re.IGNORECASE)
            txt = re.sub(r"dd", d_s, txt, flags=re.IGNORECASE)
            if not has_time:
                txt = re.sub(r"mm", m_s, txt, flags=re.IGNORECASE)
            else:
                colon_pos = txt.find(":")
                txt = re.sub(r"mm", m_s, txt[:colon_pos], flags=re.IGNORECASE) + txt[colon_pos:]
        if has_time:
            frac_day = num - math.floor(num)
            total_sec = int(Decimal(repr(frac_day * 86400.0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) % 86400
            hh = total_sec // 3600
            mm = (total_sec % 3600) // 60
            ss = total_sec % 60
            txt = re.sub(r"hh", f"{hh:02d}", txt, flags=re.IGNORECASE)
            txt = re.sub(r"\bh\b", f"{hh}", txt, flags=re.IGNORECASE)
            txt = re.sub(r"mm", f"{mm:02d}", txt, flags=re.IGNORECASE)
            txt = re.sub(r"ss", f"{ss:02d}", txt, flags=re.IGNORECASE)
        return {"text": _unmask_lits(txt), "color": color}

    # Scientific notation format (e.g. `0.00E+00`, `0.0E+0`, `0.00E-00`)
    val_fmt = abs_num if explicit_neg_section else num
    m_sci = re.match(r"^([0#?]+)(?:\.([0#?]+))?([eE])([+-])(0+)$", core_sec)
    if m_sci:
        dec_places = len(m_sci.group(2) or "")
        e_char = m_sci.group(3)
        e_sign_mode = m_sci.group(4)
        e_digits = len(m_sci.group(5))
        if val_fmt == 0.0:
            mant_d = _round_half_away_from_zero(0.0, dec_places)
            exp_i = 0
        else:
            d_val = Decimal(repr(val_fmt))
            sign_prefix = "-" if d_val < 0 else ""
            d_abs = abs(d_val)
            exp_i = d_abs.adjusted()
            mant_scaled = d_abs.scaleb(-exp_i)
            quant = Decimal("1") if dec_places <= 0 else Decimal("1." + "0" * dec_places)
            mant_r = mant_scaled.quantize(quant, rounding=ROUND_HALF_UP)
            if mant_r >= Decimal("10"):
                mant_r = (mant_r / Decimal("10")).quantize(quant, rounding=ROUND_HALF_UP)
                exp_i += 1
            mant_d = -mant_r if sign_prefix else mant_r
        exp_sign = "-" if exp_i < 0 else ("+" if e_sign_mode == "+" else "")
        exp_str = f"{abs(exp_i):0{e_digits}d}"
        num_str = f"{mant_d:.{dec_places}f}{e_char}{exp_sign}{exp_str}"
        return {"text": _unmask_lits(f"{prefix_raw}{num_str}{suffix_raw}"), "color": color}

    # Numeric & percentage formats (with half-away-from-zero rounding and preserved quoted literals)
    is_pct = "%" in sec_masked
    if is_pct:
        val_fmt *= 100.0
    use_thousands = "," in core_sec.split(".", 1)[0]
    dec_places = 0
    if "." in core_sec:
        frac_part = core_sec.split(".", 1)[1]
        m_dec = re.match(r"([0#?]+)", frac_part)
        if m_dec:
            dec_places = len(m_dec.group(1))
    d_rounded = _round_half_away_from_zero(val_fmt, dec_places)
    num_str = f"{d_rounded:,.{dec_places}f}" if use_thousands else f"{d_rounded:.{dec_places}f}"
    if is_pct and "%" not in suffix_raw:
        suffix_raw = "%" + suffix_raw
    return {"text": _unmask_lits(f"{prefix_raw}{num_str}{suffix_raw}"), "color": color}


def format_excel_value(
    value: Any,
    format_code: str,
    *,
    locale: str = "en-US",
    date_1904: bool = False,
) -> dict[str, Any]:
    """Format a scalar Excel value using Excel number format patterns and locale."""
    if _rust_excel is not None:
        raw = _rust_excel.format_value(
            json.dumps(_to_tagged_value(value)),
            format_code,
            locale=locale,
            date_1904=date_1904,
        )
        return json.loads(raw)
    return _format_excel_value_python(value, format_code, locale=locale, date_1904=date_1904)


def _evaluate_with_rust_ironcalc(
    sheet_names: list[str],
    sheets: dict[str, dict[tuple[int, int], Any]],
    formulas: dict[str, dict[tuple[int, int], str]],
    *,
    array_ranges: dict[str, dict[tuple[int, int], str]] | None = None,
    defined_names: list[dict[str, Any]] | None = None,
    tables: dict[str, list[dict[str, Any]]] | None = None,
    settings: dict[str, Any] | None = None,
    limits: dict[str, int] | None = None,
) -> tuple[set[tuple[str, int, int]], list[dict[str, Any]], list[str], int]:
    """Run multi-sheet formula evaluation via Rust `openmath_excel` (`ironcalc_base`)."""
    assert _rust_excel is not None
    payload_sheets: list[dict[str, Any]] = []
    for sh_name in sheet_names:
        val_map = sheets.get(sh_name, {})
        f_map = formulas.get(sh_name, {})
        a_map = (array_ranges or {}).get(sh_name, {})
        all_coords = sorted(set(val_map.keys()) | set(f_map.keys()))
        cells_payload: list[dict[str, Any]] = []
        for r, c in all_coords:
            f_txt = f_map.get((r, c))
            v_raw = val_map.get((r, c), "")
            if f_txt is None and (v_raw is None or v_raw == ""):
                continue
            cell_obj: dict[str, Any] = {
                "address": f"{_index_to_col(c)}{r + 1}",
                "value": _to_tagged_value(v_raw),
            }
            if f_txt is not None:
                cell_obj["formula"] = f_txt
            if (r, c) in a_map:
                cell_obj["array"] = a_map[(r, c)]
            cells_payload.append(cell_obj)
        payload_sheets.append(
            {
                "name": sh_name,
                "cells": cells_payload,
                "tables": list((tables or {}).get(sh_name, [])),
            }
        )

    payload: dict[str, Any] = {
        "sheets": payload_sheets,
        "defined_names": list(defined_names or []),
        "settings": dict(settings or {}),
        "limits": dict(limits or {}),
    }

    errors: list[str] = []
    updated_cells: set[tuple[str, int, int]] = set()
    spills_out: list[dict[str, Any]] = []
    circular_cells = 0

    try:
        resp_raw = _rust_excel.evaluate_workbook_json(json.dumps(payload))
        resp = json.loads(resp_raw)
    except Exception as exc:
        errors.append(str(exc))
        for sh_name, f_map in formulas.items():
            t_grid = sheets.setdefault(sh_name, {})
            for r_idx, c_idx in f_map:
                t_grid[(r_idx, c_idx)] = ExcelError("#VALUE!")
                updated_cells.add((sh_name, r_idx, c_idx))
        return updated_cells, spills_out, errors, circular_cells

    circular_cells = int(resp.get("circular_cells", 0))
    for sh_idx, cell_map in enumerate(resp.get("cells", [])):
        if sh_idx >= len(sheet_names):
            continue
        sh_name = sheet_names[sh_idx]
        target_grid = sheets.setdefault(sh_name, {})
        for addr_str, tagged in cell_map.items():
            r_idx, c_idx = _parse_cell_ref(addr_str)
            val, err_code = _from_tagged_value(tagged)
            target_grid[(r_idx, c_idx)] = val
            updated_cells.add((sh_name, r_idx, c_idx))
            if err_code is not None:
                errors.append(f"{sh_name}!{addr_str}: {err_code}")

    for sk in resp.get("skipped", []):
        sh_idx = int(sk.get("sheet", 0))
        sh_name = sheet_names[sh_idx] if 0 <= sh_idx < len(sheet_names) else f"Sheet{sh_idx + 1}"
        addr_s = str(sk.get("address", ""))
        reason_s = str(sk.get("reason", "skipped"))
        err_msg = f"{sh_name}!{addr_s}: {reason_s}"
        if err_msg not in errors:
            errors.append(err_msg)
        if addr_s and sh_name in sheets:
            try:
                r_sk, c_sk = _parse_cell_ref(addr_s)
                cur_v = sheets[sh_name].get((r_sk, c_sk))
                if not isinstance(cur_v, ExcelError):
                    err_code = reason_s if reason_s in _EXCEL_ERROR_CODES else "#VALUE!"
                    sheets[sh_name][(r_sk, c_sk)] = ExcelError(err_code)
                    updated_cells.add((sh_name, r_sk, c_sk))
            except ValueError:
                pass

    for sp in resp.get("spills", []):
        sh_idx = int(sp.get("sheet", 0))
        sh_name = sheet_names[sh_idx] if 0 <= sh_idx < len(sheet_names) else f"Sheet{sh_idx + 1}"
        spills_out.append(
            {
                "sheet": sh_name,
                "anchor": str(sp.get("anchor", "")),
                "range": str(sp.get("range", "")),
            }
        )

    return updated_cells, spills_out, errors, circular_cells

_CELL_3D_TOKEN_RE = re.compile(
    r"(?:'([^':]+):([^']+)'|([A-Za-zА-Яа-яЁё0-9_]+):([A-Za-zА-Яа-яЁё0-9_]+))!\$?([A-Za-z]+)\$?([0-9]+)"
    r"(?::\$?([A-Za-z]+)\$?([0-9]+))?"
)
_CELL_TOKEN_RE = re.compile(
    r"(?:(?:'([^']+)'|([A-Za-zА-Яа-яЁё0-9_]+))!)?\$?([A-Za-z]+)\$?([0-9]+)"
    r"(?::\$?([A-Za-z]+)\$?([0-9]+))?"
)
_EXCEL_ERR_LITERAL_RE = re.compile(r"#(?:DIV/0!|N/A|VALUE!|REF!|NAME\?|NUM!|NULL!|SPILL!|CIRC!|CALC!)", re.IGNORECASE)
_UNIT_HEADER_RE = re.compile(r"^(.*?)\s*[\[\(]\s*([^\[\]\(\)]+?)\s*[\]\)]\s*$")
_UNIT_ONLY_RE = re.compile(r"^\s*[\[\(]?\s*([A-Za-zА-Яа-яµμΩ°%/·\^*0-9\-]+)\s*[\]\)]?\s*$")
_COMMON_UNIT_HINT_RE = re.compile(
    r"^(?:mm|cm|m|km|in|ft|m2|m3|mm2|mm3|cm2|cm3|cm4|mm4|m4|N|kN|MN|kgf|Pa|kPa|MPa|GPa|bar|"
    r"kg|g|t|s|ms|min|h|Hz|kHz|MHz|deg|rad|K|C|degC|W|kW|MW|J|kJ|MJ|N\*m|Nm|kN\*m|kNm|"
    r"kN/m|N/mm|kg/m3|m/s|m/s2|m3/s|L/s|L/min|мм|см|м|км|Н|кН|МН|Па|кПа|МПа|ГПа|бар|"
    r"кг|г|т|с|мин|ч|Гц|град|рад|Вт|кВт|МВт|Дж|кДж|Н\*м|Нм|кН\*м|кНм|кН/м|Н/мм|мм2|см2|м2|"
    r"мм3|см3|м3|см4|мм4|м4|м/с|м/с2|°C|%|—|-)$",
    re.IGNORECASE,
)


def _to_number(val: Any) -> float:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float, np.number)):
        return float(val)
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    s = str(val).strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if s == "":
        return 0.0
    return float(s)


def _flatten_args(args: list[Any]) -> list[float]:
    out: list[float] = []
    for a in args:
        if isinstance(a, list):
            for item in a:
                if isinstance(item, list):
                    for sub in item:
                        if sub != "" and sub is not None:
                            try:
                                out.append(_to_number(sub))
                            except (ValueError, TypeError):
                                pass
                elif item != "" and item is not None:
                    try:
                        out.append(_to_number(item))
                    except (ValueError, TypeError):
                        pass
        elif a != "" and a is not None:
            try:
                out.append(_to_number(a))
            except (ValueError, TypeError):
                pass
    return out


class _FormulaError(ValueError):
    pass


_EXCEL_MAX_ROW = 1_048_576
_EXCEL_MAX_COL = 16_384


def _extract_rust_cell_or_raise(
    sheets: dict[str, dict[tuple[int, int], Any]],
    sh_name: str,
    r: int,
    c: int,
) -> Any:
    if not (0 <= r < _EXCEL_MAX_ROW and 0 <= c < _EXCEL_MAX_COL):
        raise _FormulaError(f"#REF!: cell {sh_name}!{_index_to_col(c)}{r + 1} outside worksheet bounds")
    val = sheets[sh_name].get((r, c), 0.0)
    if isinstance(val, ExcelError):
        raise _FormulaError(f"Excel error {val.code} at {sh_name}!{_index_to_col(c)}{r + 1}")
    return val


def _normalize_semicolon_decimal_formula(src: str) -> str:
    """Convert Russian `;` separator + `0,126` decimal comma to `,` and `0.126` outside quotes/brackets."""
    out: list[str] = []
    semis: list[int] = []
    commas: list[int] = []
    i = 0
    n = len(src)
    brackets = 0
    braces = 0
    while i < n:
        ch = src[i]
        if ch in ('"', "'"):
            q = ch
            out.append(ch)
            i += 1
            while i < n:
                c2 = src[i]
                out.append(c2)
                i += 1
                if c2 == q:
                    if i < n and src[i] == q:
                        out.append(src[i])
                        i += 1
                    else:
                        break
            continue
        if ch == "[":
            brackets += 1
        elif ch == "]":
            brackets = max(0, brackets - 1)
        elif ch == "{":
            braces += 1
        elif ch == "}":
            braces = max(0, braces - 1)
        elif brackets == 0 and braces == 0:
            if ch == ";":
                semis.append(len(out))
            elif ch == "," and i > 0 and i + 1 < n and src[i - 1].isdigit() and src[i + 1].isdigit():
                commas.append(len(out))
        out.append(ch)
        i += 1
    if semis:
        for idx in semis:
            out[idx] = ","
        for idx in commas:
            out[idx] = "."
    return "".join(out)


class _ExcelFormulaEvaluator:
    """Safe recursive-descent evaluator for Excel formulas over a multi-sheet workbook."""

    def __init__(
        self,
        sheets: dict[str, dict[tuple[int, int], Any]],
        formulas: dict[str, dict[tuple[int, int], str]],
        default_sheet: str,
        *,
        defined_names: list[dict[str, Any]] | None = None,
        tables: dict[str, list[dict[str, Any]]] | None = None,
        sheet_names: list[str] | None = None,
        limits: dict[str, int] | None = None,
    ) -> None:
        self.sheets = sheets
        self.formulas = formulas
        self.sheet_lookup = {k.lower(): k for k in sheets}
        self.default_sheet = default_sheet
        self._sheet_names = list(sheet_names or sheets.keys())
        self.limits = _resolve_excel_limits(limits)
        self._visiting: set[tuple[str, int, int]] = set()
        self._visit_stack: list[tuple[str, int, int]] = []
        self.circular_cell_keys: set[tuple[str, int, int]] = set()
        self.spills_out: list[dict[str, Any]] = []
        self.updated_cells: set[tuple[str, int, int]] = set()
        self._visiting_names: set[tuple[str | None, str]] = set()
        self._cache: dict[tuple[str, int, int], Any] = {}
        self._error_cells: dict[tuple[str, int, int], str] = {}
        self._spill_owners: dict[tuple[str, int, int], tuple[str, int, int]] = {}
        self._spill_anchors: set[tuple[str, int, int]] = set()
        self._new_spills_in_pass = 0
        self._current_row: int | None = None
        self._eval_depth = 0
        self._defined_names: dict[tuple[str | None, str], str] = {}
        for dn in defined_names or []:
            nm = str(dn.get("name") or "").strip()
            expr = str(dn.get("expression") or "").strip()
            if not nm or not expr:
                continue
            scope = dn.get("scope")
            sh_key: str | None = None
            if isinstance(scope, int) and 0 <= scope < len(self._sheet_names):
                sh_key = self._sheet_names[scope].lower()
            elif isinstance(scope, str) and scope.strip():
                sh_key = scope.strip().lower()
            self._defined_names[(sh_key, nm.upper().replace("Ё", "Е"))] = expr

        self._tables: dict[str, dict[str, Any]] = {}
        for sh_name, tbl_list in (tables or {}).items():
            for tbl in tbl_list or []:
                t_name = str(tbl.get("name") or "").strip()
                t_rng = str(tbl.get("range") or "").strip()
                t_cols = [str(c).strip() for c in (tbl.get("columns") or [])]
                if not t_name or not t_rng or not t_cols:
                    continue
                try:
                    r0, c0, r1, c1 = _parse_range(t_rng)
                except ValueError:
                    continue
                self._tables[t_name.lower()] = {
                    "sheet": sh_name,
                    "r0": r0,
                    "c0": c0,
                    "r1": r1,
                    "c1": c1,
                    "cols": {cn.lower(): c0 + idx for idx, cn in enumerate(t_cols)},
                    "header_rows": int(tbl.get("header_rows", 1)),
                    "totals_rows": int(tbl.get("totals_rows", 0)),
                }

    def _expand_structured_tables(self, src: str, current_sheet: str, current_row: int | None) -> str:
        if "[" not in src or not self._tables:
            return src

        def _fmt_sheet_prefix(sh: str) -> str:
            if sh.lower() == current_sheet.lower():
                return ""
            if re.match(r"^[A-Za-zА-Яа-яЁё0-9_]+$", sh):
                return f"{sh}!"
            escaped = sh.replace("'", "''")
            return f"'{escaped}'!"

        def _resolve_tbl_col(t_info: dict[str, Any], raw_spec: str) -> str:
            spec = raw_spec.strip()
            this_row = False
            if spec.startswith("@"):
                this_row = True
                spec = spec[1:].strip()
                if spec.startswith("[") and spec.endswith("]"):
                    spec = spec[1:-1].strip()
            elif spec.lower().startswith("[#this row],"):
                this_row = True
                spec = spec.split(",", 1)[1].strip()
                if spec.startswith("[") and spec.endswith("]"):
                    spec = spec[1:-1].strip()
            c_idx = t_info["cols"].get(spec.lower())
            if c_idx is None:
                raise _FormulaError(f"Unknown table column '{spec}'")
            first_data = t_info["r0"] + t_info["header_rows"]
            last_data = t_info["r1"] - t_info["totals_rows"]
            if first_data > last_data:
                raise _FormulaError("Structured table has no data rows")
            pref = _fmt_sheet_prefix(t_info["sheet"])
            col_let = _index_to_col(c_idx)
            if this_row:
                if current_row is None or not (first_data <= current_row <= last_data):
                    raise _FormulaError("#VALUE!: [@column] outside table data rows")
                return f"{pref}{col_let}{current_row + 1}"
            return f"{pref}${col_let}${first_data + 1}:${col_let}${last_data + 1}"

        # Expand explicit `TableName[...]` outside quotes
        out: list[str] = []
        i = 0
        n = len(src)
        while i < n:
            ch = src[i]
            if ch in ('"', "'"):
                q = ch
                out.append(ch)
                i += 1
                while i < n:
                    c2 = src[i]
                    out.append(c2)
                    i += 1
                    if c2 == q:
                        if i < n and src[i] == q:
                            out.append(src[i])
                            i += 1
                        else:
                            break
                continue
            m_tbl = re.match(r"([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_\.]*)\[", src[i:])
            if m_tbl and m_tbl.group(1).lower() in self._tables:
                t_info = self._tables[m_tbl.group(1).lower()]
                j = i + m_tbl.end()
                depth = 1
                while j < n and depth > 0:
                    if src[j] == "[":
                        depth += 1
                    elif src[j] == "]":
                        depth -= 1
                    j += 1
                if depth == 0:
                    inner = src[i + m_tbl.end() : j - 1]
                    out.append(_resolve_tbl_col(t_info, inner))
                    i = j
                    continue
            if ch == "[" and i + 1 < n and src[i + 1] == "@" and current_row is not None:
                # Implicit table `[@Col]` for the table enclosing `(current_sheet, current_row)`
                enclosing = next(
                    (
                        ti
                        for ti in self._tables.values()
                        if ti["sheet"].lower() == current_sheet.lower()
                        and ti["r0"] <= current_row <= ti["r1"]
                    ),
                    None,
                )
                if enclosing is not None:
                    j = i + 1
                    depth = 1
                    while j < n and depth > 0:
                        if src[j] == "[":
                            depth += 1
                        elif src[j] == "]":
                            depth -= 1
                        j += 1
                    if depth == 0:
                        inner = src[i + 1 : j - 1]
                        out.append(_resolve_tbl_col(enclosing, inner))
                        i = j
                        continue
            out.append(ch)
            i += 1
        return "".join(out)

    def validate_workbook_limits(self) -> None:
        """Enforce the exact same workbook/cell/formula limits as the native Rust engine (UTF-8 bytes)."""
        if len(self._sheet_names) > self.limits["max_sheets"]:
            raise _ExcelLimitError(
                f"workbook sheet limit exceeded ({len(self._sheet_names)} > {self.limits['max_sheets']})"
            )
        total_cells = 0
        for sh_name in self._sheet_names:
            val_map = self.sheets.get(sh_name, {})
            f_map = self.formulas.get(sh_name, {})
            coords = set(f_map.keys())
            for coord, v in val_map.items():
                if v is not None and v != "":
                    coords.add(coord)
            total_cells += len(coords)
            if total_cells > self.limits["max_cells"]:
                raise _ExcelLimitError(
                    f"workbook cell limit exceeded ({total_cells} > {self.limits['max_cells']})"
                )
            for (r, c), f_txt in f_map.items():
                body = f_txt.strip()
                if body.startswith("="):
                    body = body[1:]
                body_bytes = len(body.encode("utf-8"))
                if body_bytes > self.limits["max_formula_len"]:
                    raise _ExcelLimitError(
                        f"formula length limit exceeded at {sh_name}!{_index_to_col(c)}{r + 1} "
                        f"({body_bytes} > {self.limits['max_formula_len']})"
                    )

    def _resolve_sheet(self, name: str | None) -> str:
        if not name:
            return self.default_sheet
        key = self.sheet_lookup.get(name.strip().lower())
        if key is None:
            raise _FormulaError(f"#REF!: Unknown sheet '{name}'")
        return key

    def get_3d_range(self, start_sh: str, end_sh: str, r0: int, c0: int, r1: int, c1: int) -> list[list[Any]]:
        s1 = self._resolve_sheet(start_sh)
        s2 = self._resolve_sheet(end_sh)
        i1 = self._sheet_names.index(s1)
        i2 = self._sheet_names.index(s2)
        lo_i, hi_i = min(i1, i2), max(i1, i2)
        ra, rb = min(r0, r1), max(r0, r1)
        ca, cb = min(c0, c1), max(c0, c1)
        n_sheets = hi_i - lo_i + 1
        max_rc = self.limits["max_range_cells"]
        if n_sheets * (rb - ra + 1) * (cb - ca + 1) > max_rc:
            raise _ExcelLimitError(f"Excel 3D range exceeds {max_rc} cells safety limit")
        rows_all: list[list[Any]] = []
        for idx_sh in range(lo_i, hi_i + 1):
            sh = self._sheet_names[idx_sh]
            rows_all.extend(self.get_range(sh, ra, ca, rb, cb))
        return rows_all

    def get_cell(self, sheet: str, r: int, c: int) -> Any:
        if not (0 <= r < _EXCEL_MAX_ROW and 0 <= c < _EXCEL_MAX_COL):
            raise _FormulaError(f"#REF!: Cell {sheet}!{_index_to_col(c)}{r + 1} outside worksheet bounds")
        key = (sheet, r, c)
        if key in self._error_cells:
            err_code = self._error_cells[key]
            if err_code == "#CIRC!":
                raise _ExcelCircularRefError(f"#CIRC!: Circular reference at {sheet}!{_index_to_col(c)}{r + 1}")
            raise _FormulaError(f"Excel error {err_code} at {sheet}!{_index_to_col(c)}{r + 1}")
        if key in self._cache:
            return self._cache[key]
        if key in self._visiting:
            if key in self._visit_stack:
                idx_cyc = self._visit_stack.index(key)
                self.circular_cell_keys.update(self._visit_stack[idx_cyc:])
            else:
                self.circular_cell_keys.add(key)
            raise _ExcelCircularRefError(f"#CIRC!: Circular reference at {sheet}!{_index_to_col(c)}{r + 1}")
        formula = self.formulas.get(sheet, {}).get((r, c))
        if formula is not None:
            if self._eval_depth >= self.limits["max_eval_depth"]:
                raise _ExcelLimitError(f"evaluation depth limit exceeded ({self.limits['max_eval_depth']})")
            self._visiting.add(key)
            self._visit_stack.append(key)
            self._eval_depth += 1
            try:
                val = self.eval_formula(formula, sheet, current_row=r)
            finally:
                self._eval_depth -= 1
                self._visit_stack.pop()
                self._visiting.discard(key)
            # Dynamic array spill (e.g. `=SEQUENCE(2, 2)`)
            if isinstance(val, list) and val and isinstance(val[0], list):
                n_r = len(val)
                n_c = max(len(row) for row in val)
                if r + n_r > _EXCEL_MAX_ROW or c + n_c > _EXCEL_MAX_COL:
                    raise _FormulaError("#SPILL!: Dynamic array exceeds worksheet bounds")
                if n_r * n_c > self.limits["max_range_cells"]:
                    raise _ExcelLimitError(f"Dynamic array spill exceeds {self.limits['max_range_cells']} cells safety limit")
                sh_grid = self.sheets.setdefault(sheet, {})
                sh_forms = self.formulas.get(sheet, {})
                for dr in range(n_r):
                    for dc in range(len(val[dr])):
                        if dr == 0 and dc == 0:
                            continue
                        t_key = (sheet, r + dr, c + dc)
                        if self._spill_owners.get(t_key) == key:
                            continue
                        existing_v = sh_grid.get((r + dr, c + dc), "")
                        if (r + dr, c + dc) in sh_forms or (existing_v not in ("", None)):
                            sh_grid[(r, c)] = ExcelError("#SPILL!")
                            self._error_cells[key] = "#SPILL!"
                            raise _FormulaError(f"#SPILL!: Spill range blocked at {sheet}!{_index_to_col(c + dc)}{r + dr + 1}")
                is_first_spill = key not in self._spill_anchors
                self._spill_anchors.add(key)
                changed_any_spill = False
                for dr in range(n_r):
                    for dc, cell_v in enumerate(val[dr]):
                        t_key = (sheet, r + dr, c + dc)
                        prev_v = sh_grid.get((r + dr, c + dc), None)
                        sh_grid[(r + dr, c + dc)] = cell_v
                        self._cache[t_key] = cell_v
                        self._spill_owners[t_key] = key
                        self.updated_cells.add(t_key)
                        if prev_v != cell_v:
                            changed_any_spill = True
                if is_first_spill or changed_any_spill:
                    self._new_spills_in_pass += 1
                if is_first_spill:
                    anchor_s = f"{_index_to_col(c)}{r + 1}"
                    end_s = f"{_index_to_col(c + n_c - 1)}{r + n_r}"
                    self.spills_out.append({"sheet": sheet, "anchor": anchor_s, "range": f"{anchor_s}:{end_s}"})
                return val[0][0]
            self._cache[key] = val
            self.sheets.setdefault(sheet, {})[(r, c)] = val
            self.updated_cells.add(key)
            return val
        raw_v = self.sheets.get(sheet, {}).get((r, c), 0.0)
        if isinstance(raw_v, ExcelError):
            if raw_v.code == "#CIRC!":
                raise _ExcelCircularRefError(f"#CIRC!: Circular reference at {sheet}!{_index_to_col(c)}{r + 1}")
            raise _FormulaError(f"Excel error {raw_v.code} at {sheet}!{_index_to_col(c)}{r + 1}")
        return raw_v

    def get_range(self, sheet: str, r0: int, c0: int, r1: int, c1: int) -> list[list[Any]]:
        ra, rb = min(r0, r1), max(r0, r1)
        ca, cb = min(c0, c1), max(c0, c1)
        if ra < 0 or rb >= _EXCEL_MAX_ROW or ca < 0 or cb >= _EXCEL_MAX_COL:
            raise _FormulaError("#REF!: Excel range outside worksheet bounds")
        max_rc = self.limits["max_range_cells"]
        if (rb - ra + 1) * (cb - ca + 1) > max_rc:
            raise _ExcelLimitError(f"Excel range exceeds {max_rc} cells safety limit")
        return [[self.get_cell(sheet, r, c) for c in range(ca, cb + 1)] for r in range(ra, rb + 1)]

    def eval_formula(self, formula: str, current_sheet: str, current_row: int | None = None) -> Any:
        src = formula.strip()
        if src.startswith("="):
            src = src[1:].strip()
        if not src:
            return 0.0
        src_bytes = len(src.encode("utf-8"))
        if src_bytes > self.limits["max_formula_len"]:
            raise _ExcelLimitError(
                f"formula length limit exceeded ({src_bytes} > {self.limits['max_formula_len']})"
            )
        src = _normalize_semicolon_decimal_formula(src)
        src = self._expand_structured_tables(src, current_sheet, current_row)
        saved_tokens = getattr(self, "_tokens", None)
        saved_pos = getattr(self, "_pos", 0)
        saved_sheet = getattr(self, "_sheet", current_sheet)
        saved_row = self._current_row
        try:
            tokens = self._tokenize(src)
            if len(tokens) > self.limits["max_formula_tokens"]:
                raise _ExcelLimitError(
                    f"formula token limit exceeded ({len(tokens)} > {self.limits['max_formula_tokens']})"
                )
            depth = 0
            max_depth = 0
            for tk_kind, tk_val in tokens:
                if tk_kind == "OP" and tk_val == "(":
                    depth += 1
                    if depth > max_depth:
                        max_depth = depth
                elif tk_kind == "OP" and tk_val == ")":
                    depth = max(0, depth - 1)
            if max_depth > self.limits["max_formula_depth"]:
                raise _ExcelLimitError(
                    f"formula nesting depth limit exceeded ({max_depth} > {self.limits['max_formula_depth']})"
                )
            self._tokens = tokens
            self._pos = 0
            self._sheet = current_sheet
            self._current_row = current_row
            val = self._parse_comparison()
            if self._pos < len(self._tokens):
                raise _FormulaError(f"Unexpected token '{self._tokens[self._pos][1]}' in '{formula}'")
            return val
        finally:
            if saved_tokens is not None:
                self._tokens = saved_tokens
                self._pos = saved_pos
                self._sheet = saved_sheet
            self._current_row = saved_row

    def _tokenize(self, src: str) -> list[tuple[str, str]]:
        tokens: list[tuple[str, str]] = []
        i = 0
        n = len(src)
        while i < n:
            ch = src[i]
            if ch.isspace():
                i += 1
                continue
            if ch == '"':
                j = i + 1
                buf = []
                while j < n:
                    if src[j] == '"' and j + 1 < n and src[j + 1] == '"':
                        buf.append('"')
                        j += 2
                    elif src[j] == '"':
                        break
                    else:
                        buf.append(src[j])
                        j += 1
                tokens.append(("STR", "".join(buf)))
                i = j + 1
                continue
            # Excel error literals (#REF!, #DIV/0!, #N/A, #VALUE!, #NAME?, #NUM!, #NULL!, #SPILL!)
            if ch == "#":
                m_err = _EXCEL_ERR_LITERAL_RE.match(src, i)
                if m_err:
                    tokens.append(("ERR", m_err.group(0).upper()))
                    i = m_err.end()
                    continue
            # Comparison two-char operators
            if src[i : i + 2] in ("<=", ">=", "<>"):
                tokens.append(("OP", src[i : i + 2]))
                i += 2
                continue
            if ch in "+-*/^(),;=<>":
                tokens.append(("OP", ch))
                i += 1
                continue
            # 3D sheet range reference: `Jan:Mar!A1` or `'Jan:Mar'!A1:B2`
            m_3d = _CELL_3D_TOKEN_RE.match(src, i)
            if m_3d:
                tokens.append(("REF3D", m_3d.group(0)))
                i = m_3d.end()
                continue
            # Quoted sheet ref `'Sheet 1'!A1:B2`
            if ch == "'":
                m = _CELL_TOKEN_RE.match(src, i)
                if m:
                    tokens.append(("REF", m.group(0)))
                    i = m.end()
                    continue
            # Number
            if ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
                m = re.match(r"\d+(?:\.\d*)?(?:[eE][+-]?\d+)?", src[i:])
                if m:
                    tokens.append(("NUM", m.group(0)))
                    i += m.end()
                    continue
            # Identifier / sheet ref / cell ref
            m_ref = _CELL_TOKEN_RE.match(src, i)
            if m_ref:
                # Avoid treating function name like LOG10( as a cell ref
                after = src[m_ref.end() : m_ref.end() + 1]
                if after != "(" or m_ref.group(1) or m_ref.group(2) or m_ref.group(5):
                    tokens.append(("REF", m_ref.group(0)))
                    i = m_ref.end()
                    continue
            m_id = re.match(r"[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_\.]*", src[i:])
            if m_id:
                tokens.append(("ID", m_id.group(0)))
                i += m_id.end()
                continue
            raise _FormulaError(f"Unsupported character '{ch}' in Excel formula '{src}'")
        return tokens

    def _peek(self) -> tuple[str, str] | None:
        return self._tokens[self._pos] if self._pos < len(self._tokens) else None

    def _eat(self, kind: str | None = None, val: str | None = None) -> tuple[str, str]:
        tok = self._peek()
        if tok is None:
            raise _FormulaError("Unexpected end of Excel formula")
        if kind and tok[0] != kind:
            raise _FormulaError(f"Expected {kind}, got {tok}")
        if val and tok[1] != val:
            raise _FormulaError(f"Expected '{val}', got '{tok[1]}'")
        self._pos += 1
        return tok

    def _parse_comparison(self) -> Any:
        left = self._parse_add()
        while (tok := self._peek()) is not None and tok[0] == "OP" and tok[1] in ("=", "<>", "<", ">", "<=", ">="):
            op = self._eat()[1]
            right = self._parse_add()
            lv = _to_number(left) if not isinstance(left, str) else left
            rv = _to_number(right) if not isinstance(right, str) else right
            if isinstance(lv, str) or isinstance(rv, str):
                ls, rs = str(lv).lower(), str(rv).lower()
                left = (ls == rs) if op == "=" else (ls != rs) if op == "<>" else (ls < rs) if op == "<" else (ls > rs) if op == ">" else (ls <= rs) if op == "<=" else (ls >= rs)
            else:
                left = (lv == rv) if op == "=" else (lv != rv) if op == "<>" else (lv < rv) if op == "<" else (lv > rv) if op == ">" else (lv <= rv) if op == "<=" else (lv >= rv)
        return left

    def _parse_add(self) -> Any:
        left = self._parse_mul()
        while (tok := self._peek()) is not None and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = self._eat()[1]
            right = self._parse_mul()
            left = _to_number(left) + _to_number(right) if op == "+" else _to_number(left) - _to_number(right)
        return left

    def _parse_mul(self) -> Any:
        left = self._parse_power()
        while (tok := self._peek()) is not None and tok[0] == "OP" and tok[1] in ("*", "/"):
            op = self._eat()[1]
            right = self._parse_power()
            rv = _to_number(right)
            if op == "/":
                if rv == 0.0:
                    raise _FormulaError("#DIV/0!: Division by zero in Excel formula")
                left = _to_number(left) / rv
            else:
                left = _to_number(left) * rv
        return left

    def _parse_power(self) -> Any:
        # Excel operator precedence: unary +/- binds tighter than `^` (`=-2^2` == 4),
        # and `^` is left-associative (`=2^3^2` == `(2^3)^2` == 64).
        base = self._parse_unary()
        while (tok := self._peek()) is not None and tok[0] == "OP" and tok[1] == "^":
            self._eat()
            exp = self._parse_unary()
            base = _to_number(base) ** _to_number(exp)
        return base

    def _parse_unary(self) -> Any:
        tok = self._peek()
        if tok is not None and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = self._eat()[1]
            val = _to_number(self._parse_unary())
            return -val if op == "-" else val
        return self._parse_primary()

    def _skip_arg_tokens(self) -> None:
        """Advance token cursor over an unevaluated argument until top-level `,`, `;`, or `)`."""
        depth = 0
        while (t_sk := self._peek()) is not None:
            if t_sk[0] == "OP" and t_sk[1] == "(":
                depth += 1
            elif t_sk[0] == "OP" and t_sk[1] == ")":
                if depth == 0:
                    break
                depth -= 1
            elif t_sk[0] == "OP" and t_sk[1] in (",", ";") and depth == 0:
                break
            self._eat()

    def _consume_remaining_call_tokens(self) -> None:
        """Advance past any remaining arguments of the current `FUNC(...)` call and eat its closing `)`.

        Ensures token stream stays balanced when an exception escapes out of a nested call
        (e.g. `=IFNA(IFERROR(1/0, #N/A), 7)` or `=IFERROR(IF(TRUE, 1/0, 2), 9)`).
        """
        depth = 0
        while (t_sk := self._peek()) is not None:
            if t_sk[0] == "OP" and t_sk[1] == "(":
                depth += 1
                self._eat()
            elif t_sk[0] == "OP" and t_sk[1] == ")":
                self._eat()
                if depth == 0:
                    return
                depth -= 1
            else:
                self._eat()

    def _parse_primary(self) -> Any:
        tok = self._peek()
        if tok is None:
            raise _FormulaError("Unexpected end of expression")
        if tok[0] == "NUM":
            self._eat()
            return float(tok[1])
        if tok[0] == "STR":
            self._eat()
            return tok[1]
        if tok[0] == "ERR":
            err_code = self._eat()[1]
            raise _FormulaError(err_code)
        if tok[0] == "OP" and tok[1] == "(":
            self._eat("OP", "(")
            val = self._parse_comparison()
            self._eat("OP", ")")
            return val
        if tok[0] == "REF3D":
            raw = self._eat()[1]
            m3 = _CELL_3D_TOKEN_RE.match(raw)
            assert m3 is not None
            sh_a = m3.group(1) or m3.group(3)
            sh_b = m3.group(2) or m3.group(4)
            r0, c0 = int(m3.group(6)) - 1, _col_to_index(m3.group(5))
            r1 = int(m3.group(8)) - 1 if m3.group(8) else r0
            c1 = _col_to_index(m3.group(7)) if m3.group(7) else c0
            return self.get_3d_range(sh_a, sh_b, r0, c0, r1, c1)
        if tok[0] == "REF":
            raw = self._eat()[1]
            m = _CELL_TOKEN_RE.match(raw)
            assert m is not None
            sh = self._resolve_sheet(m.group(1) or m.group(2)) if (m.group(1) or m.group(2)) else self._sheet
            r0, c0 = int(m.group(4)) - 1, _col_to_index(m.group(3))
            if m.group(5) and m.group(6):
                r1, c1 = int(m.group(6)) - 1, _col_to_index(m.group(5))
                return self.get_range(sh, r0, c0, r1, c1)
            return self.get_cell(sh, r0, c0)
        if tok[0] == "ID":
            raw_id = self._eat()[1]
            name = raw_id.upper().replace("Ё", "Е")
            if (nxt := self._peek()) is not None and nxt[0] == "OP" and nxt[1] == "(":
                self._eat("OP", "(")
                if name in ("TRUE", "ИСТИНА"):
                    self._eat("OP", ")")
                    return True
                if name in ("FALSE", "ЛОЖЬ"):
                    self._eat("OP", ")")
                    return False
                if name in ("NA", "НД"):
                    self._eat("OP", ")")
                    raise _FormulaError("#N/A")
                if name in ("IF", "ЕСЛИ"):
                    # Lazy (short-circuit) Excel IF: only evaluate the selected branch!
                    try:
                        cond_val = bool(self._parse_comparison())
                        sep1 = self._peek()
                        if sep1 is not None and sep1[0] == "OP" and sep1[1] in (",", ";"):
                            self._eat()
                            if cond_val:
                                res_if = self._parse_comparison()
                                sep2 = self._peek()
                                if sep2 is not None and sep2[0] == "OP" and sep2[1] in (",", ";"):
                                    self._eat()
                                    self._skip_arg_tokens()
                                self._eat("OP", ")")
                                return res_if
                            self._skip_arg_tokens()
                            sep2 = self._peek()
                            if sep2 is not None and sep2[0] == "OP" and sep2[1] in (",", ";"):
                                self._eat()
                                res_else = self._parse_comparison()
                                self._eat("OP", ")")
                                return res_else
                            self._eat("OP", ")")
                            return False
                        self._eat("OP", ")")
                        return cond_val
                    except Exception:
                        self._consume_remaining_call_tokens()
                        raise
                if name in ("IFERROR", "ЕСЛИОШИБКА"):
                    # Lazy Excel IFERROR: catches ONLY formula evaluation errors (never structural #CIRC! or safety limits,
                    # and never plain string literals like `"#N/A"`!).
                    first_val: Any = None
                    first_err = False
                    try:
                        first_val = self._parse_comparison()
                        if isinstance(first_val, ExcelError):
                            if first_val.code == "#CIRC!":
                                raise _ExcelCircularRefError("#CIRC!: Circular reference cannot be caught by IFERROR")
                            first_err = True
                    except (_ExcelCircularRefError, _ExcelLimitError):
                        self._consume_remaining_call_tokens()
                        raise
                    except Exception:
                        first_err = True
                        self._skip_arg_tokens()
                    try:
                        sep = self._peek()
                        if sep is not None and sep[0] == "OP" and sep[1] in (",", ";"):
                            self._eat()
                            if first_err:
                                fallback_val = self._parse_comparison()
                                self._eat("OP", ")")
                                return fallback_val
                            self._skip_arg_tokens()
                            self._eat("OP", ")")
                            return first_val
                        self._eat("OP", ")")
                        return "" if first_err else first_val
                    except Exception:
                        self._consume_remaining_call_tokens()
                        raise
                if name in ("IFNA", "ЕСЛИНД"):
                    # Strict lazy Excel IFNA: catches ONLY typed `#N/A` errors (NEVER plain string `"#N/A"`,
                    # NEVER `#DIV/0!`/`#REF!`/`#CIRC!`/limit errors!).
                    first_val = None
                    is_na_err = False
                    try:
                        first_val = self._parse_comparison()
                        if isinstance(first_val, ExcelError) and first_val.code == "#N/A":
                            is_na_err = True
                    except (_ExcelCircularRefError, _ExcelLimitError):
                        self._consume_remaining_call_tokens()
                        raise
                    except _FormulaError as exc_na:
                        if "#N/A" in str(exc_na).upper():
                            is_na_err = True
                            self._skip_arg_tokens()
                        else:
                            self._consume_remaining_call_tokens()
                            raise
                    except Exception:
                        self._consume_remaining_call_tokens()
                        raise
                    try:
                        sep = self._peek()
                        if sep is not None and sep[0] == "OP" and sep[1] in (",", ";"):
                            self._eat()
                            if is_na_err:
                                fallback_val = self._parse_comparison()
                                self._eat("OP", ")")
                                return fallback_val
                            self._skip_arg_tokens()
                            self._eat("OP", ")")
                            return first_val
                        self._eat("OP", ")")
                        return "" if is_na_err else first_val
                    except Exception:
                        self._consume_remaining_call_tokens()
                        raise
                args: list[Any] = []
                try:
                    if not ((cur := self._peek()) is not None and cur[0] == "OP" and cur[1] == ")"):
                        while True:
                            args.append(self._parse_comparison())
                            sep = self._peek()
                            if sep is not None and sep[0] == "OP" and sep[1] in (",", ";"):
                                self._eat()
                                continue
                            break
                    self._eat("OP", ")")
                except Exception:
                    self._consume_remaining_call_tokens()
                    raise
                return self._call_func(name, args)
            if name in ("TRUE", "ИСТИНА"):
                return True
            if name in ("FALSE", "ЛОЖЬ"):
                return False
            sh_low = self._sheet.lower()
            dn_key = (sh_low, name) if (sh_low, name) in self._defined_names else (None, name)
            if dn_key in self._defined_names:
                if dn_key in self._visiting_names:
                    raise _FormulaError(f"#CIRC!: Circular DefinedName '{raw_id}'")
                self._visiting_names.add(dn_key)
                try:
                    return self.eval_formula(self._defined_names[dn_key], self._sheet, current_row=self._current_row)
                finally:
                    self._visiting_names.discard(dn_key)
            raise _FormulaError(f"#NAME?: Unknown Excel identifier '{raw_id}'")
        raise _FormulaError(f"Unexpected token {tok}")

    def _call_func(self, name: str, args: list[Any]) -> Any:
        if name in ("PI", "ПИ"):
            return math.pi
        if name in ("IF", "ЕСЛИ"):
            cond = bool(args[0]) if args else False
            if cond:
                return args[1] if len(args) > 1 else True
            return args[2] if len(args) > 2 else False
        if name in ("AND", "И"):
            return all(bool(a) for a in args)
        if name in ("OR", "ИЛИ"):
            return any(bool(a) for a in args)
        if name in ("NOT", "НЕ"):
            return not bool(args[0]) if args else True
        if name in ("COUNTA", "СЧЁТЗ", "СЧЕТЗ"):
            cnt = 0
            for a in args:
                if isinstance(a, list):
                    for row in a:
                        if isinstance(row, list):
                            cnt += sum(1 for cell in row if cell not in ("", None))
                        elif row not in ("", None):
                            cnt += 1
                elif a not in ("", None):
                    cnt += 1
            return float(cnt)
        if name in ("VLOOKUP", "ВПР"):
            if len(args) < 3 or not isinstance(args[1], list):
                raise _FormulaError("VLOOKUP requires (lookup_value, table_array, col_index, [range_lookup])")
            key = args[0]
            table = args[1]
            col_idx = int(_to_number(args[2])) - 1
            approx = bool(args[3]) if len(args) >= 4 else True
            if col_idx < 0:
                raise _FormulaError("VLOOKUP col_index must be >= 1")
            if not approx:
                for row in table:
                    if not isinstance(row, list) or not row:
                        continue
                    cell0 = row[0]
                    if _excel_values_equal(cell0, key):
                        if col_idx >= len(row):
                            raise _FormulaError("VLOOKUP col_index out of range")
                        return row[col_idx]
                raise _FormulaError(f"#N/A: VLOOKUP value '{key}' not found")
            # Approximate match: largest value <= key (assuming sorted ascending column 0)
            best_row: list[Any] | None = None
            key_num = _try_excel_num(key)
            for row in table:
                if not isinstance(row, list) or not row:
                    continue
                c0 = row[0]
                if key_num is not None:
                    c0_num = _try_excel_num(c0)
                    if c0_num is not None and c0_num <= key_num + 1e-12:
                        best_row = row
                    elif c0_num is not None and c0_num > key_num + 1e-12:
                        break
                elif str(c0).lower() <= str(key).lower():
                    best_row = row
            if best_row is None or col_idx >= len(best_row):
                raise _FormulaError(f"#N/A: VLOOKUP value '{key}' not found")
            return best_row[col_idx]
        if name in ("HLOOKUP", "ГПР"):
            if len(args) < 3 or not isinstance(args[1], list) or not args[1]:
                raise _FormulaError("HLOOKUP requires (lookup_value, table_array, row_index, [range_lookup])")
            key = args[0]
            table = args[1]
            row_idx = int(_to_number(args[2])) - 1
            approx = bool(args[3]) if len(args) >= 4 else True
            top_row = table[0] if isinstance(table[0], list) else [table[0]]
            if row_idx < 0 or row_idx >= len(table):
                raise _FormulaError("HLOOKUP row_index out of range")
            matched_col = -1
            if not approx:
                for ci, val_c in enumerate(top_row):
                    if _excel_values_equal(val_c, key):
                        matched_col = ci
                        break
            else:
                key_num = _try_excel_num(key)
                for ci, val_c in enumerate(top_row):
                    if key_num is not None:
                        c_num = _try_excel_num(val_c)
                        if c_num is not None and c_num <= key_num + 1e-12:
                            matched_col = ci
                        elif c_num is not None and c_num > key_num + 1e-12:
                            break
                    elif str(val_c).lower() <= str(key).lower():
                        matched_col = ci
            if matched_col < 0 or matched_col >= len(table[row_idx]):
                raise _FormulaError(f"#N/A: HLOOKUP value '{key}' not found")
            return table[row_idx][matched_col]
        if name in ("INDEX", "ИНДЕКС"):
            if len(args) < 2 or not isinstance(args[0], list):
                raise _FormulaError("INDEX requires (array, row_num, [col_num])")
            arr = args[0]
            r_num = int(_to_number(args[1]))
            c_num = int(_to_number(args[2])) if len(args) >= 3 else 0
            if not arr:
                raise _FormulaError("INDEX array is empty")
            is_2d = isinstance(arr[0], list)
            if is_2d:
                if r_num == 0 and c_num > 0:
                    return [[row[c_num - 1]] for row in arr if c_num - 1 < len(row)]
                if c_num == 0 and r_num > 0:
                    # Single-row or single-column 1D range convenience
                    if len(arr) == 1 and r_num <= len(arr[0]):
                        return arr[0][r_num - 1]
                    if len(arr[0]) == 1 and r_num <= len(arr):
                        return arr[r_num - 1][0]
                    if 1 <= r_num <= len(arr):
                        return [arr[r_num - 1]]
                    raise _FormulaError("INDEX row_num out of range")
                if 1 <= r_num <= len(arr) and 1 <= c_num <= len(arr[r_num - 1]):
                    return arr[r_num - 1][c_num - 1]
                raise _FormulaError("INDEX coordinates out of range")
            if 1 <= r_num <= len(arr):
                return arr[r_num - 1]
            raise _FormulaError("INDEX index out of range")
        if name in ("MATCH", "ПОИСКПОЗ"):
            if len(args) < 2 or not isinstance(args[1], list):
                raise _FormulaError("MATCH requires (lookup_value, lookup_array, [match_type])")
            key = args[0]
            raw_arr = args[1]
            match_type = int(_to_number(args[2])) if len(args) >= 3 else 1
            flat_vals: list[Any] = []
            for item in raw_arr:
                if isinstance(item, list):
                    flat_vals.extend(item)
                else:
                    flat_vals.append(item)
            if match_type == 0:
                for idx_m, v_m in enumerate(flat_vals, 1):
                    if _excel_values_equal(v_m, key):
                        return float(idx_m)
                raise _FormulaError(f"#N/A: MATCH exact value '{key}' not found")
            key_num = _try_excel_num(key)
            if match_type > 0:
                best_idx = -1
                for idx_m, v_m in enumerate(flat_vals, 1):
                    if key_num is not None:
                        vn = _try_excel_num(v_m)
                        if vn is not None and vn <= key_num + 1e-12:
                            best_idx = idx_m
                        elif vn is not None and vn > key_num + 1e-12:
                            break
                    elif str(v_m).lower() <= str(key).lower():
                        best_idx = idx_m
                if best_idx > 0:
                    return float(best_idx)
                raise _FormulaError(f"#N/A: MATCH value '{key}' not found")
            # match_type < 0: smallest value >= key (descending array)
            best_idx = -1
            for idx_m, v_m in enumerate(flat_vals, 1):
                if key_num is not None:
                    vn = _try_excel_num(v_m)
                    if vn is not None and vn >= key_num - 1e-12:
                        best_idx = idx_m
                    elif vn is not None and vn < key_num - 1e-12:
                        break
                elif str(v_m).lower() >= str(key).lower():
                    best_idx = idx_m
            if best_idx > 0:
                return float(best_idx)
            raise _FormulaError(f"#N/A: MATCH value '{key}' not found")
        if name in ("SUMIF", "СУММЕСЛИ", "COUNTIF", "СЧЁТЕСЛИ", "СЧЕТЕСЛИ", "AVERAGEIF", "СРЗНАЧЕСЛИ"):
            if len(args) < 2 or not isinstance(args[0], list):
                raise _FormulaError(f"{name} requires (range, criteria, [sum_range])")
            rng_flat = _flatten_raw(args[0])
            crit = args[1]
            sum_flat = _flatten_raw(args[2]) if len(args) >= 3 and isinstance(args[2], list) else rng_flat
            total = 0.0
            cnt_m = 0
            cnt_num = 0
            for i_c, val_c in enumerate(rng_flat):
                if _match_excel_criteria(val_c, crit):
                    cnt_m += 1
                    if i_c < len(sum_flat):
                        sn = _try_excel_num(sum_flat[i_c])
                        if sn is not None:
                            total += sn
                            cnt_num += 1
            if name in ("COUNTIF", "СЧЁТЕСЛИ", "СЧЕТЕСЛИ"):
                return float(cnt_m)
            if name in ("AVERAGEIF", "СРЗНАЧЕСЛИ"):
                if cnt_num == 0:
                    raise _FormulaError("#DIV/0!: AVERAGEIF matched zero numeric cells")
                return float(total / cnt_num)
            return float(total)
        if name in ("SUMIFS", "СУММЕСЛИМН", "COUNTIFS", "СЧЕТЕСЛИМН"):
            is_sumifs = name in ("SUMIFS", "СУММЕСЛИМН")
            if is_sumifs:
                if len(args) < 3 or (len(args) - 1) % 2 != 0:
                    raise _FormulaError("SUMIFS requires (sum_range, criteria_range1, criteria1, ...)")
                sum_flat = _flatten_raw(args[0])
                pairs = [( _flatten_raw(args[i]), args[i + 1] ) for i in range(1, len(args), 2)]
            else:
                if len(args) < 2 or len(args) % 2 != 0:
                    raise _FormulaError("COUNTIFS requires (criteria_range1, criteria1, ...)")
                sum_flat = []
                pairs = [( _flatten_raw(args[i]), args[i + 1] ) for i in range(0, len(args), 2)]
            n_cells = len(pairs[0][0])
            if any(len(r_p) != n_cells for r_p, _ in pairs) or (is_sumifs and len(sum_flat) != n_cells):
                raise _FormulaError("#VALUE!: mismatched criteria range sizes")
            total = 0.0
            cnt_m = 0
            for idx_c in range(n_cells):
                if all(_match_excel_criteria(r_p[idx_c], cr_p) for r_p, cr_p in pairs):
                    cnt_m += 1
                    if is_sumifs:
                        sn = _try_excel_num(sum_flat[idx_c])
                        if sn is not None:
                            total += sn
            return float(total) if is_sumifs else float(cnt_m)

        nums = _flatten_args(args)
        if name in ("SUM", "СУММ"):
            return float(sum(nums))
        if name in ("AVERAGE", "СРЗНАЧ"):
            return float(sum(nums) / len(nums)) if nums else 0.0
        if name in ("MIN", "МИН"):
            return float(min(nums)) if nums else 0.0
        if name in ("MAX", "МАКС"):
            return float(max(nums)) if nums else 0.0
        if name in ("COUNT", "СЧЁТ", "СЧЕТ"):
            return float(len(nums))
        if name in ("PRODUCT", "ПРОИЗВЕД"):
            return float(math.prod(nums)) if nums else 0.0
        if name in ("MEDIAN", "МЕДИАНА"):
            return float(statistics.median(nums)) if nums else 0.0
        if name in ("STDEV", "STDEV.S", "СТАНДОТКЛОН.В"):
            return float(statistics.stdev(nums)) if len(nums) >= 2 else 0.0
        if name in ("STDEVP", "STDEV.P", "СТАНДОТКЛОН.Г"):
            return float(statistics.pstdev(nums)) if nums else 0.0
        if name in ("SQRT", "КОРЕНЬ"):
            return math.sqrt(_to_number(args[0]))
        if name in ("ABS", "АБС"):
            return abs(_to_number(args[0]))
        if name in ("SIGN", "ЗНАК"):
            xv = _to_number(args[0])
            return 1.0 if xv > 0 else (-1.0 if xv < 0 else 0.0)
        if name in ("VALUE", "ЗНАЧЕН"):
            if not args:
                raise _FormulaError("#VALUE!")
            vn = _try_excel_num(args[0])
            if vn is None:
                raise _FormulaError(f"#VALUE!: Cannot convert '{args[0]}' to number")
            return vn
        if name == "EXP":
            return math.exp(_to_number(args[0]))
        if name == "LN":
            return math.log(_to_number(args[0]))
        if name in ("LOG10", "ЛОГ10"):
            return math.log10(_to_number(args[0]))
        if name in ("LOG", "ЛОГ"):
            x = _to_number(args[0])
            base = _to_number(args[1]) if len(args) > 1 else 10.0
            return math.log(x, base)
        if name == "SIN":
            return math.sin(_to_number(args[0]))
        if name == "COS":
            return math.cos(_to_number(args[0]))
        if name == "TAN":
            return math.tan(_to_number(args[0]))
        if name == "ASIN":
            return math.asin(_to_number(args[0]))
        if name == "ACOS":
            return math.acos(_to_number(args[0]))
        if name == "ATAN":
            return math.atan(_to_number(args[0]))
        if name in ("POWER", "СТЕПЕНЬ"):
            return _to_number(args[0]) ** _to_number(args[1])
        if name in ("MOD", "ОСТАТ"):
            divisor = _to_number(args[1])
            if divisor == 0.0:
                raise _FormulaError("#DIV/0!: MOD by zero")
            return _to_number(args[0]) % divisor
        if name in ("ROUND", "ОКРУГЛ", "ROUNDUP", "ОКРУГЛВВЕРХ", "ROUNDDOWN", "ОКРУГЛВНИЗ"):
            from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP, ROUND_UP

            x_val = _to_number(args[0])
            digits = int(_to_number(args[1])) if len(args) > 1 else 0
            d_val = Decimal(repr(float(x_val)))
            q_step = Decimal(f"1e{-digits}")
            rmode = (
                ROUND_UP
                if name in ("ROUNDUP", "ОКРУГЛВВЕРХ")
                else ROUND_DOWN
                if name in ("ROUNDDOWN", "ОКРУГЛВНИЗ")
                else ROUND_HALF_UP
            )
            return float(d_val.quantize(q_step, rounding=rmode))
        if name in ("TRUNC", "ОТБР"):
            from decimal import Decimal, ROUND_DOWN

            x_val = _to_number(args[0])
            digits = int(_to_number(args[1])) if len(args) > 1 else 0
            d_val = Decimal(repr(float(x_val)))
            return float(d_val.quantize(Decimal(f"1e{-digits}"), rounding=ROUND_DOWN))
        if name in ("INT", "ЦЕЛОЕ"):
            return float(math.floor(_to_number(args[0])))
        if name in ("FLOOR", "ОКРВНИЗ"):
            x = _to_number(args[0])
            sig = _to_number(args[1]) if len(args) > 1 else 1.0
            return float(math.floor(x / sig) * sig) if sig != 0 else 0.0
        if name in ("CEILING", "ОКРВВЕРХ"):
            x = _to_number(args[0])
            sig = _to_number(args[1]) if len(args) > 1 else 1.0
            return float(math.ceil(x / sig) * sig) if sig != 0 else 0.0
        if name in ("SEQUENCE", "ПОСЛЕДОВ"):
            if not args:
                raise _FormulaError("#VALUE!: SEQUENCE requires at least (rows)")
            rows_n = int(_to_number(args[0]))
            cols_n = int(_to_number(args[1])) if len(args) >= 2 else 1
            start_v = _to_number(args[2]) if len(args) >= 3 else 1.0
            step_v = _to_number(args[3]) if len(args) >= 4 else 1.0
            if rows_n <= 0 or cols_n <= 0:
                raise _FormulaError("#CALC!: SEQUENCE dimensions must be >= 1")
            if rows_n * cols_n > self.limits["max_range_cells"]:
                raise _FormulaError(f"SEQUENCE size exceeds {self.limits['max_range_cells']} cells limit")
            return [
                [start_v + (ri * cols_n + ci) * step_v for ci in range(cols_n)]
                for ri in range(rows_n)
            ]
        raise _FormulaError(f"#NAME?: Unsupported Excel function '{name}'")


def _load_workbook_full(xlsx_bytes: bytes) -> dict[str, Any]:
    """Load sheets, values, formulas, arrays, shared formulas, DefinedNames, and Tables from `.xlsx`."""
    sheet_paths: list[tuple[str, str]] = []
    sheets: dict[str, dict[tuple[int, int], Any]] = {}
    formulas: dict[str, dict[tuple[int, int], str]] = {}
    array_ranges: dict[str, dict[tuple[int, int], str]] = {}
    defined_names: list[dict[str, Any]] = []
    tables: dict[str, list[dict[str, Any]]] = {}
    date_1904 = False

    with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
        names_set = set(zf.namelist())
        total_uncomp = sum(info.file_size for info in zf.infolist())
        if total_uncomp > _MAX_XLSX_UNCOMPRESSED_BYTES:
            raise ValueError(f"Uncompressed ExcelComponent size ({total_uncomp} bytes) exceeds 64 MiB safety limit")

        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names_set:
            sst = etree.fromstring(zf.read("xl/sharedStrings.xml"), parser=_SAFE_XML_PARSER)
            for si in sst.findall(f"{{{_SS_NS}}}si"):
                shared_strings.append("".join(t.text or "" for t in si.iter(f"{{{_SS_NS}}}t")))

        wb = etree.fromstring(zf.read("xl/workbook.xml"), parser=_SAFE_XML_PARSER)
        wb_pr = wb.find(f"{{{_SS_NS}}}workbookPr")
        if wb_pr is not None and wb_pr.get("date1904", "").lower() in ("1", "true"):
            date_1904 = True

        rels_map: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names_set:
            rels = etree.fromstring(zf.read("xl/_rels/workbook.xml.rels"), parser=_SAFE_XML_PARSER)
            for rel in rels.findall(f"{{{_REL_NS}}}Relationship"):
                rels_map[rel.get("Id", "")] = rel.get("Target", "")

        sheets_el = wb.find(f"{{{_SS_NS}}}sheets")
        if sheets_el is not None:
            for sh in sheets_el.findall(f"{{{_SS_NS}}}sheet"):
                name = sh.get("name", "Sheet1")
                rid = sh.get(f"{{{_R_NS}}}id", "")
                tgt = rels_map.get(rid, "worksheets/sheet1.xml").lstrip("/")
                if not tgt.startswith("xl/"):
                    tgt = f"xl/{tgt}"
                tgt = posixpath.normpath(tgt)
                sheet_paths.append((name, tgt))

        dnames_el = wb.find(f"{{{_SS_NS}}}definedNames")
        if dnames_el is not None:
            for dn in dnames_el.findall(f"{{{_SS_NS}}}definedName"):
                d_name = (dn.get("name") or "").strip()
                d_expr = (dn.text or "").strip()
                if not d_name or not d_expr:
                    continue
                scope_raw = dn.get("localSheetId")
                scope_idx: int | None = None
                if scope_raw is not None and scope_raw.strip().isdigit():
                    scope_idx = int(scope_raw.strip())
                defined_names.append({"name": d_name, "scope": scope_idx, "expression": d_expr})

        for name, tgt in sheet_paths:
            grid: dict[tuple[int, int], Any] = {}
            f_map: dict[tuple[int, int], str] = {}
            a_map: dict[tuple[int, int], str] = {}
            sh_tables: list[dict[str, Any]] = []
            shared_masters: dict[str, tuple[str, str]] = {}

            if tgt in names_set:
                ws_xml = etree.fromstring(zf.read(tgt), parser=_SAFE_XML_PARSER)
                for c_el in ws_xml.iter(f"{{{_SS_NS}}}c"):
                    ref = c_el.get("r", "")
                    if not ref:
                        continue
                    r_idx, c_idx = _parse_cell_ref(ref)
                    f_el = c_el.find(f"{{{_SS_NS}}}f")
                    if f_el is not None:
                        ftype = (f_el.get("t") or "").strip().lower()
                        ftext = (f_el.text or "").strip()
                        if ftype == "shared":
                            si = (f_el.get("si") or "").strip()
                            if ftext:
                                f_map[(r_idx, c_idx)] = ftext
                                if si:
                                    shared_masters[si] = (ref, ftext)
                            elif si and si in shared_masters and _rust_excel is not None:
                                m_ref, m_formula = shared_masters[si]
                                try:
                                    f_map[(r_idx, c_idx)] = str(_rust_excel.copy_formula_a1(m_formula, m_ref, ref))
                                except Exception:
                                    f_map[(r_idx, c_idx)] = m_formula
                        elif ftext:
                            f_map[(r_idx, c_idx)] = ftext
                            if ftype == "array":
                                fref = (f_el.get("ref") or "").strip()
                                if fref:
                                    a_map[(r_idx, c_idx)] = fref
                    ctype = c_el.get("t", "")
                    v_el = c_el.find(f"{{{_SS_NS}}}v")
                    if ctype == "s" and v_el is not None and v_el.text is not None:
                        s_idx = int(v_el.text)
                        grid[(r_idx, c_idx)] = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                    elif ctype == "inlineStr":
                        is_el = c_el.find(f"{{{_SS_NS}}}is")
                        if is_el is not None:
                            grid[(r_idx, c_idx)] = "".join(t.text or "" for t in is_el.iter(f"{{{_SS_NS}}}t"))
                    elif ctype in ("str", "e") and v_el is not None and v_el.text is not None:
                        grid[(r_idx, c_idx)] = v_el.text
                    elif ctype == "b" and v_el is not None and v_el.text is not None:
                        grid[(r_idx, c_idx)] = bool(int(v_el.text))
                    elif v_el is not None and v_el.text is not None:
                        try:
                            grid[(r_idx, c_idx)] = float(v_el.text.replace(",", "."))
                        except ValueError:
                            grid[(r_idx, c_idx)] = v_el.text

                # Load structured tables referenced by worksheet tableParts
                tparts = ws_xml.find(f"{{{_SS_NS}}}tableParts")
                if tparts is not None:
                    ws_dir = posixpath.dirname(tgt)
                    ws_base = posixpath.basename(tgt)
                    ws_rels_path = posixpath.join(ws_dir, "_rels", f"{ws_base}.rels")
                    ws_rels_map: dict[str, str] = {}
                    if ws_rels_path in names_set:
                        ws_rels = etree.fromstring(zf.read(ws_rels_path), parser=_SAFE_XML_PARSER)
                        for rel in ws_rels.findall(f"{{{_REL_NS}}}Relationship"):
                            ws_rels_map[rel.get("Id", "")] = rel.get("Target", "")
                    for tp in tparts.findall(f"{{{_SS_NS}}}tablePart"):
                        trid = tp.get(f"{{{_R_NS}}}id", "")
                        ttgt = ws_rels_map.get(trid, "")
                        if not ttgt:
                            continue
                        tpath = posixpath.normpath(posixpath.join(ws_dir, ttgt.lstrip("/")))
                        if not tpath.startswith("xl/") and ttgt.startswith("/xl/"):
                            tpath = ttgt.lstrip("/")
                        if tpath in names_set:
                            t_xml = etree.fromstring(zf.read(tpath), parser=_SAFE_XML_PARSER)
                            t_name = (t_xml.get("name") or t_xml.get("displayName") or "").strip()
                            t_ref = (t_xml.get("ref") or "").strip()
                            h_rows = int(t_xml.get("headerRowCount") or "1")
                            tot_rows = int(t_xml.get("totalsRowCount") or "0")
                            cols_el = t_xml.find(f"{{{_SS_NS}}}tableColumns")
                            cols = [
                                (tc.get("name") or "").strip()
                                for tc in (cols_el.findall(f"{{{_SS_NS}}}tableColumn") if cols_el is not None else [])
                            ]
                            if t_name and t_ref and cols:
                                sh_tables.append(
                                    {
                                        "name": t_name,
                                        "range": t_ref,
                                        "columns": cols,
                                        "header_rows": h_rows,
                                        "totals_rows": tot_rows,
                                    }
                                )

            sheets[name] = grid
            formulas[name] = f_map
            array_ranges[name] = a_map
            tables[name] = sh_tables

    return {
        "sheet_paths": sheet_paths,
        "sheets": sheets,
        "formulas": formulas,
        "array_ranges": array_ranges,
        "defined_names": defined_names,
        "tables": tables,
        "date_1904": date_1904,
    }


def _load_workbook_state(
    xlsx_bytes: bytes,
) -> tuple[list[tuple[str, str]], dict[str, dict[tuple[int, int], Any]], dict[str, dict[tuple[int, int], str]]]:
    loaded = _load_workbook_full(xlsx_bytes)
    return loaded["sheet_paths"], loaded["sheets"], loaded["formulas"]


def _write_back_workbook_values(
    xlsx_bytes: bytes,
    sheet_paths: list[tuple[str, str]],
    sheets: dict[str, dict[tuple[int, int], Any]],
    updated_cells: set[tuple[str, int, int]],
) -> bytes:
    """Update cached `<v>` values inside the embedded `.xlsx` archive preserving original XML/styles."""
    path_to_sheet = {tgt: name for name, tgt in sheet_paths}
    out_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zin, zipfile.ZipFile(
        out_buf, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for info in zin.infolist():
            raw = zin.read(info.filename)
            sh_name = path_to_sheet.get(info.filename)
            if sh_name is not None:
                targets = {(r, c) for (sn, r, c) in updated_cells if sn == sh_name}
                if targets:
                    root = etree.fromstring(raw, parser=_SAFE_XML_PARSER)
                    sd = root.find(f"{{{_SS_NS}}}sheetData")
                    if sd is None:
                        sd = etree.SubElement(root, f"{{{_SS_NS}}}sheetData")
                    row_map: dict[int, etree._Element] = {}
                    cell_map: dict[tuple[int, int], etree._Element] = {}
                    for r_el in sd.findall(f"{{{_SS_NS}}}row"):
                        r_num = int(r_el.get("r", "0")) - 1
                        row_map[r_num] = r_el
                        for c_el in r_el.findall(f"{{{_SS_NS}}}c"):
                            ref = c_el.get("r", "")
                            if ref:
                                rr, cc = _parse_cell_ref(ref)
                                cell_map[(rr, cc)] = c_el
                    for rr, cc in sorted(targets):
                        val = sheets.get(sh_name, {}).get((rr, cc))
                        c_el = cell_map.get((rr, cc))
                        if c_el is None:
                            r_el = row_map.get(rr)
                            if r_el is None:
                                r_el = etree.SubElement(sd, f"{{{_SS_NS}}}row", r=str(rr + 1))
                                row_map[rr] = r_el
                            c_el = etree.SubElement(r_el, f"{{{_SS_NS}}}c", r=f"{_index_to_col(cc)}{rr + 1}")
                            cell_map[(rr, cc)] = c_el
                        v_el = c_el.find(f"{{{_SS_NS}}}v")
                        if v_el is None:
                            v_el = etree.SubElement(c_el, f"{{{_SS_NS}}}v")
                        if isinstance(val, bool):
                            c_el.set("t", "b")
                            v_el.text = "1" if val else "0"
                        elif isinstance(val, (int, float, np.number)):
                            if "t" in c_el.attrib:
                                del c_el.attrib["t"]
                            v_el.text = repr(float(val))
                        elif isinstance(val, str) and val in _EXCEL_ERROR_CODES:
                            c_el.set("t", "e")
                            v_el.text = val
                        else:
                            c_el.set("t", "str")
                            v_el.text = str(val if val is not None else "")
                    raw = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            zout.writestr(info, raw)
    return out_buf.getvalue()


def _split_sheet_and_ref(spec: str, default_sheet: str, sheet_names: list[str]) -> tuple[str, str]:
    s = (spec or "").strip()
    if "!" in s:
        sh, rng = s.split("!", 1)
        sh_clean = sh.strip().strip("'\"")
        for nm in sheet_names:
            if nm.lower() == sh_clean.lower():
                return nm, rng.strip()
        return sh_clean, rng.strip()
    return default_sheet, s


def recalculate_embedded_xlsx(
    xlsx_bytes: bytes,
    inputs: dict[str, Any] | None = None,
    outputs: list[dict[str, str]] | None = None,
    *,
    backend: str = "auto",
    limits: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Inject inputs into an embedded `.xlsx`, evaluate formulas, and extract outputs.

    Uses native Rust `openmath_excel` (`ironcalc_base`, `backend="rust_ironcalc"`) when
    available, falling back transparently to the pure-Python evaluator (`backend="python"`).
    """
    loaded = _load_workbook_full(xlsx_bytes)
    sheet_paths = loaded["sheet_paths"]
    sheets = loaded["sheets"]
    formulas = loaded["formulas"]
    array_ranges = loaded["array_ranges"]
    defined_names = loaded["defined_names"]
    tables = loaded["tables"]
    date_1904 = bool(loaded["date_1904"])

    use_rust = _should_use_rust_backend(backend)
    active_backend = "rust_ironcalc" if use_rust else "python"

    if not sheet_paths:
        return {
            "outputs": {},
            "preview_rows": [],
            "xlsx_b64": base64.b64encode(xlsx_bytes).decode("ascii"),
            "errors": [],
            "spills": [],
            "circular_cells": 0,
            "backend": active_backend,
        }

    sheet_names = [nm for nm, _ in sheet_paths]
    default_sheet = sheet_names[0]
    updated_cells: set[tuple[str, int, int]] = set()
    errors: list[str] = []
    spills_out: list[dict[str, Any]] = []
    circular_cells = 0

    # 1. Write inputs into workbook cells (clearing formulas only on overridden input cells)
    for raw_spec, val in (inputs or {}).items():
        sh_name, rng_spec = _split_sheet_and_ref(raw_spec, default_sheet, sheet_names)
        if sh_name not in sheets:
            continue
        try:
            r0, c0, _, _ = _parse_range(rng_spec)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if isinstance(val, pint.Quantity):
            val = val.magnitude
        if isinstance(val, np.ndarray):
            arr = val
            if arr.ndim == 1:
                arr = arr.reshape(-1, 1)
            for dr in range(arr.shape[0]):
                for dc in range(arr.shape[1]):
                    cell_val = arr[dr, dc]
                    sheets[sh_name][(r0 + dr, c0 + dc)] = (
                        float(cell_val) if isinstance(cell_val, (int, float, np.number)) else str(cell_val)
                    )
                    formulas.get(sh_name, {}).pop((r0 + dr, c0 + dc), None)
                    array_ranges.get(sh_name, {}).pop((r0 + dr, c0 + dc), None)
                    updated_cells.add((sh_name, r0 + dr, c0 + dc))
        else:
            sheets[sh_name][(r0, c0)] = (
                float(val) if isinstance(val, (int, float, np.number)) and not isinstance(val, bool) else val
            )
            formulas.get(sh_name, {}).pop((r0, c0), None)
            array_ranges.get(sh_name, {}).pop((r0, c0), None)
            updated_cells.add((sh_name, r0, c0))

    # 2. Evaluate all formulas via native Rust ironcalc_base or pure-Python fallback
    evaluator: _ExcelFormulaEvaluator | None = None
    if use_rust:
        rust_updated, spills_out, rust_errors, circular_cells = _evaluate_with_rust_ironcalc(
            sheet_names,
            sheets,
            formulas,
            array_ranges=array_ranges,
            defined_names=defined_names,
            tables=tables,
            settings={"date_1904": date_1904},
            limits=limits,
        )
        updated_cells.update(rust_updated)
        errors.extend(rust_errors)
    else:
        evaluator = _ExcelFormulaEvaluator(
            sheets,
            formulas,
            default_sheet,
            defined_names=defined_names,
            tables=tables,
            sheet_names=sheet_names,
            limits=limits,
        )
        try:
            evaluator.validate_workbook_limits()
        except Exception as exc:
            errors.append(str(exc))
            evaluator = None
        if evaluator is not None:
            for sh_name, f_map in formulas.items():
                for (r, c) in list(f_map.keys()):
                    try:
                        evaluator.get_cell(sh_name, r, c)
                        updated_cells.add((sh_name, r, c))
                    except Exception as exc:
                        err_code = _extract_excel_error_code(exc)
                        sheets.setdefault(sh_name, {})[(r, c)] = err_code
                        updated_cells.add((sh_name, r, c))
                        errors.append(f"{sh_name}!{_index_to_col(c)}{r + 1}: {exc}")
            updated_cells.update(evaluator.updated_cells)
            spills_out.extend(evaluator.spills_out)
            circular_cells = len(evaluator.circular_cell_keys)

    # 3. Extract declared output bindings
    out_values: dict[str, Any] = {}
    for spec in (outputs or []):
        out_name = (spec.get("name") or "").strip()
        cell_spec = (spec.get("cell_range") or "").strip()
        sh_override = (spec.get("sheet") or "").strip()
        if not out_name or not cell_spec:
            continue
        sh_name, rng_spec = _split_sheet_and_ref(
            f"{sh_override}!{cell_spec}" if sh_override and "!" not in cell_spec else cell_spec,
            default_sheet,
            sheet_names,
        )
        try:
            r0, c0, r1, c1 = _parse_range(rng_spec)
            if evaluator is not None:
                if r0 == r1 and c0 == c1:
                    out_values[out_name] = evaluator.get_cell(sh_name, r0, c0)
                else:
                    mat = evaluator.get_range(sh_name, r0, c0, r1, c1)
                    if all(isinstance(v, (int, float, np.number)) and not isinstance(v, bool) for row in mat for v in row):
                        out_values[out_name] = np.array(mat, dtype=float)
                    else:
                        out_values[out_name] = np.array(mat, dtype=object)
            else:
                if sh_name not in sheets:
                    raise _FormulaError(f"#REF!: Unknown sheet '{sh_name}'")
                ra, rb = min(r0, r1), max(r0, r1)
                ca, cb = min(c0, c1), max(c0, c1)
                if (rb - ra + 1) * (cb - ca + 1) > _MAX_EXCEL_RANGE_CELLS:
                    raise _FormulaError(f"Excel range exceeds {_MAX_EXCEL_RANGE_CELLS} cells safety limit")
                if ra == rb and ca == cb:
                    out_values[out_name] = _extract_rust_cell_or_raise(sheets, sh_name, ra, ca)
                else:
                    mat = [
                        [_extract_rust_cell_or_raise(sheets, sh_name, r, c) for c in range(ca, cb + 1)]
                        for r in range(ra, rb + 1)
                    ]
                    if all(isinstance(v, (int, float, np.number)) and not isinstance(v, bool) for row in mat for v in row):
                        out_values[out_name] = np.array(mat, dtype=float)
                    else:
                        out_values[out_name] = np.array(mat, dtype=object)
        except Exception as exc:
            errors.append(f"{out_name} <- {cell_spec}: {exc}")

    # 4. Build preview rows from first sheet
    preview_rows: list[list[Any]] = []
    first_grid = sheets.get(default_sheet, {})
    if first_grid:
        max_r = max(r for r, _ in first_grid)
        max_c = max(c for _, c in first_grid)
        for r in range(max_r + 1):
            preview_rows.append([first_grid.get((r, c), "") for c in range(max_c + 1)])

    new_bytes = _write_back_workbook_values(xlsx_bytes, sheet_paths, sheets, updated_cells)
    return {
        "outputs": out_values,
        "preview_rows": preview_rows,
        "xlsx_b64": base64.b64encode(new_bytes).decode("ascii"),
        "errors": errors,
        "spills": spills_out,
        "circular_cells": circular_cells,
        "backend": active_backend,
    }


def _extract_html_table_rows(html_text: str) -> list[list[str]]:
    """Extract cell text matrix from Word/Excel HTML `<table>` clipboard payload."""
    if not html_text or "<table" not in html_text.lower():
        return []
    m = re.search(r"<table\b[^>]*>.*?</table>", html_text, flags=re.IGNORECASE | re.DOTALL)
    fragment = m.group(0) if m else html_text
    try:
        root = etree.HTML(fragment)
    except Exception:
        return []
    if root is None:
        return []
    rows: list[list[str]] = []
    for tr in root.xpath(".//tr"):
        cells = tr.xpath("./th | ./td")
        if not cells:
            continue
        row: list[str] = []
        for cell in cells:
            txt = "".join(cell.itertext()).replace("\xa0", " ")
            txt = re.sub(r"\s+", " ", txt).strip()
            colspan = 1
            try:
                colspan = max(1, int(cell.get("colspan") or "1"))
            except ValueError:
                colspan = 1
            row.append(txt)
            for _ in range(colspan - 1):
                row.append("")
        rows.append(row)
    return rows


def _looks_like_unit_row(row: list[str]) -> bool:
    non_empty = [c.strip() for c in row if c.strip()]
    if not non_empty:
        return False
    bracketed = sum(1 for c in non_empty if (c.startswith("[") and c.endswith("]")) or (c.startswith("(") and c.endswith(")")))
    hinted = sum(1 for c in non_empty if _COMMON_UNIT_HINT_RE.match(c.strip("[]() ")))
    return bracketed == len(non_empty) or (hinted >= max(1, len(non_empty) - 0) and not any(re.match(r"^-?\d+(?:[.,]\d+)?$", c) for c in non_empty))


def _looks_like_header_row(row: list[str]) -> bool:
    non_empty = [c.strip() for c in row if c.strip()]
    if not non_empty:
        return False
    has_unit_hdr = any(_UNIT_HEADER_RE.match(c) for c in non_empty)
    num_count = sum(1 for c in non_empty if re.match(r"^-?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?$", c.replace("\u00a0", "").replace(" ", "")))
    return has_unit_hdr or num_count == 0


def parse_clipboard_table(text: str = "", html_text: str = "") -> dict[str, Any]:
    """Parse pasted Excel TSV, CSV (`;`/`,`), or Word HTML `<table>` preserving column units."""
    raw_rows = _extract_html_table_rows(html_text)
    if not raw_rows and text.strip():
        lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip() != ""]
        if lines:
            sample = "\n".join(lines[:5])
            if "\t" in sample:
                delim = "\t"
            elif sample.count(";") >= sample.count(",") and ";" in sample:
                delim = ";"
            elif "," in sample:
                delim = ","
            else:
                delim = "\t"
            raw_rows = [[c.strip().replace("\u00a0", " ") for c in row] for row in csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)]

    if not raw_rows:
        return {"headers": [], "column_units": [], "rows": [], "source": "empty"}

    max_cols = max(len(r) for r in raw_rows)
    padded = [r + [""] * (max_cols - len(r)) for r in raw_rows]

    headers: list[str] = []
    column_units: list[str] = []
    body_start = 0

    if len(padded) >= 2 and _looks_like_header_row(padded[0]):
        body_start = 1
        for i, h in enumerate(padded[0]):
            m = _UNIT_HEADER_RE.match(h.strip())
            if m and m.group(1).strip():
                headers.append(m.group(1).strip())
                column_units.append(m.group(2).strip())
            else:
                headers.append(h.strip() or f"Col_{i + 1}")
                column_units.append("")
        if len(padded) >= 3 and _looks_like_unit_row(padded[1]):
            for i, u in enumerate(padded[1]):
                cleaned = u.strip().strip("[]()")
                if cleaned and not column_units[i]:
                    column_units[i] = cleaned
            body_start = 2
    else:
        headers = [f"Col_{i + 1}" for i in range(max_cols)]
        column_units = [""] * max_cols

    rows = padded[body_start:]
    return {
        "headers": headers,
        "column_units": column_units,
        "rows": rows,
        "source": "html_table" if _extract_html_table_rows(html_text) else "tsv_csv",
    }


def format_table_clipboard(
    headers: list[str],
    rows: list[list[Any]],
    column_units: list[str] | None = None,
    *,
    include_units_in_header: bool = True,
) -> dict[str, str]:
    """Generate both Excel TSV (`text/plain`) and classic black-and-white Word HTML `<table>`."""
    cols = max(len(headers), max((len(r) for r in rows), default=0), 1)
    units = list(column_units or []) + [""] * max(0, cols - len(column_units or []))
    hdrs = [headers[i] if i < len(headers) else f"Col_{i + 1}" for i in range(cols)]
    display_hdrs = [
        f"{hdrs[i]} [{units[i]}]" if (include_units_in_header and units[i]) else hdrs[i]
        for i in range(cols)
    ]

    tsv_lines = ["\t".join(display_hdrs)]
    for r in rows:
        cells = [str(r[i]) if i < len(r) else "" for i in range(cols)]
        tsv_lines.append("\t".join(cells))
    tsv = "\n".join(tsv_lines)

    th_html = "".join(
        f'<th style="border:1px solid #000;padding:4px 8px;font-weight:bold;text-align:center;">{_html.escape(h)}</th>'
        for h in display_hdrs
    )
    tr_html = []
    for r in rows:
        tds = "".join(
            f'<td style="border:1px solid #000;padding:3px 8px;text-align:right;">{_html.escape(str(r[i]) if i < len(r) else "")}</td>'
            for i in range(cols)
        )
        tr_html.append(f"<tr>{tds}</tr>")
    html_table = (
        '<table style="border-collapse:collapse;font-family:Times New Roman,serif;font-size:12pt;color:#000;background:#fff;">'
        f"<thead><tr>{th_html}</tr></thead>"
        f"<tbody>{''.join(tr_html)}</tbody>"
        "</table>"
    )
    return {"tsv": tsv, "html": html_table}


def _try_excel_num(val: Any) -> float | None:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float, np.number)):
        f = float(val)
        return f if math.isfinite(f) else None
    try:
        s = str(val).strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
        if not s:
            return None
        f = float(s)
        return f if math.isfinite(f) else None
    except (ValueError, TypeError):
        return None


def _excel_values_equal(a: Any, b: Any) -> bool:
    na = _try_excel_num(a)
    nb = _try_excel_num(b)
    if na is not None and nb is not None:
        return math.isclose(na, nb, rel_tol=1e-9, abs_tol=1e-12)
    return str(a).strip().lower() == str(b).strip().lower()


def _flatten_raw(arr: Any) -> list[Any]:
    out: list[Any] = []
    if isinstance(arr, list):
        for item in arr:
            if isinstance(item, list):
                out.extend(item)
            else:
                out.append(item)
    else:
        out.append(arr)
    return out


def _match_excel_criteria(val: Any, crit: Any) -> bool:
    if isinstance(crit, str):
        cs = crit.strip()
        for op in ("<>", "<=", ">=", "<", ">", "="):
            if cs.startswith(op):
                rhs = cs[len(op) :].strip()
                vn = _try_excel_num(val)
                rn = _try_excel_num(rhs)
                if vn is not None and rn is not None:
                    if op == "<>":
                        return not math.isclose(vn, rn, rel_tol=1e-9, abs_tol=1e-12)
                    if op == "<=":
                        return vn <= rn + 1e-12
                    if op == ">=":
                        return vn >= rn - 1e-12
                    if op == "<":
                        return vn < rn - 1e-12
                    if op == ">":
                        return vn > rn + 1e-12
                    return math.isclose(vn, rn, rel_tol=1e-9, abs_tol=1e-12)
                eq = str(val).strip().lower() == rhs.lower()
                return (not eq) if op == "<>" else eq
    return _excel_values_equal(val, crit)


def evaluate_workbook_excel(
    sheets_rows: dict[str, list[list[Any]]],
    *,
    defined_names: list[dict[str, Any]] | None = None,
    tables: dict[str, list[dict[str, Any]]] | None = None,
    inputs: dict[str, Any] | None = None,
    outputs: list[dict[str, str]] | None = None,
    settings: dict[str, Any] | None = None,
    limits: dict[str, int] | None = None,
    backend: str = "auto",
) -> dict[str, Any]:
    """Evaluate a multi-sheet in-memory workbook using `rust_ironcalc` or Python fallback."""
    use_rust = _should_use_rust_backend(backend)
    active_backend = "rust_ironcalc" if use_rust else "python"
    sheet_names = list(sheets_rows.keys()) or ["Sheet1"]
    default_sheet = sheet_names[0]

    sheets: dict[str, dict[tuple[int, int], Any]] = {}
    formulas: dict[str, dict[tuple[int, int], str]] = {}
    dims: dict[str, list[int]] = {}

    for sh_name in sheet_names:
        raw_rows = sheets_rows.get(sh_name, [])
        grid: dict[tuple[int, int], Any] = {}
        f_map: dict[tuple[int, int], str] = {}
        n_rows = len(raw_rows)
        n_cols = max((len(r) for r in raw_rows), default=0)
        for ri, row in enumerate(raw_rows):
            for ci, raw_cell in enumerate(row):
                if isinstance(raw_cell, str) and raw_cell.strip().startswith("="):
                    f_map[(ri, ci)] = raw_cell.strip()[1:].strip()
                    grid[(ri, ci)] = ""
                elif isinstance(raw_cell, bool):
                    grid[(ri, ci)] = raw_cell
                else:
                    num_v = _try_excel_num(raw_cell)
                    if num_v is not None:
                        grid[(ri, ci)] = num_v
                    else:
                        grid[(ri, ci)] = raw_cell if raw_cell is not None else ""
        sheets[sh_name] = grid
        formulas[sh_name] = f_map
        dims[sh_name] = [n_rows, n_cols]

    errors: list[str] = []
    spills_out: list[dict[str, Any]] = []
    circular_cells = 0

    for raw_spec, val in (inputs or {}).items():
        sh_name, rng_spec = _split_sheet_and_ref(raw_spec, default_sheet, sheet_names)
        if sh_name not in sheets:
            errors.append(f"Unknown sheet '{sh_name}'")
            continue
        try:
            r0, c0, _, _ = _parse_range(rng_spec)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if isinstance(val, pint.Quantity):
            val = val.magnitude
        if isinstance(val, np.ndarray):
            arr = val if val.ndim == 2 else val.reshape(-1, 1)
            for dr in range(arr.shape[0]):
                for dc in range(arr.shape[1]):
                    cv = arr[dr, dc]
                    sheets[sh_name][(r0 + dr, c0 + dc)] = (
                        float(cv) if isinstance(cv, (int, float, np.number)) else str(cv)
                    )
                    formulas[sh_name].pop((r0 + dr, c0 + dc), None)
                    dims[sh_name][0] = max(dims[sh_name][0], r0 + dr + 1)
                    dims[sh_name][1] = max(dims[sh_name][1], c0 + dc + 1)
        else:
            sheets[sh_name][(r0, c0)] = (
                float(val) if isinstance(val, (int, float, np.number)) and not isinstance(val, bool) else val
            )
            formulas[sh_name].pop((r0, c0), None)
            dims[sh_name][0] = max(dims[sh_name][0], r0 + 1)
            dims[sh_name][1] = max(dims[sh_name][1], c0 + 1)

    evaluator: _ExcelFormulaEvaluator | None = None
    if use_rust:
        updated, spills_out, rust_errors, circular_cells = _evaluate_with_rust_ironcalc(
            sheet_names,
            sheets,
            formulas,
            defined_names=defined_names,
            tables=tables,
            settings=settings,
            limits=limits,
        )
        errors.extend(rust_errors)
        for sh_name, r_idx, c_idx in updated:
            if sh_name in dims:
                dims[sh_name][0] = max(dims[sh_name][0], r_idx + 1)
                dims[sh_name][1] = max(dims[sh_name][1], c_idx + 1)
    else:
        evaluator = _ExcelFormulaEvaluator(
            sheets,
            formulas,
            default_sheet,
            defined_names=defined_names,
            tables=tables,
            sheet_names=sheet_names,
            limits=limits,
        )
        try:
            evaluator.validate_workbook_limits()
        except Exception as exc:
            errors.append(str(exc))
            evaluator = None
        if evaluator is not None:
            # Multi-pass fixed-point evaluation for dynamic array spills (e.g. `A1=B2`, `B1=SEQUENCE(2,2)`):
            # whenever new spill cells materialize, invalidate non-spill formula caches and re-evaluate dependents!
            pass_errors: list[str] = []
            for _spill_pass in range(8):
                evaluator._new_spills_in_pass = 0
                pass_errors = []
                for sh_name, f_map in formulas.items():
                    for (r, c) in list(f_map.keys()):
                        key = (sh_name, r, c)
                        if key in evaluator._cache:
                            continue
                        try:
                            evaluator.get_cell(sh_name, r, c)
                        except Exception as exc:
                            err_code = _extract_excel_error_code(exc)
                            sheets.setdefault(sh_name, {})[(r, c)] = ExcelError(err_code)
                            evaluator._error_cells[key] = err_code
                            evaluator.updated_cells.add(key)
                            pass_errors.append(f"{sh_name}!{_index_to_col(c)}{r + 1}: {exc}")
                if evaluator._new_spills_in_pass == 0:
                    break
                spill_keys = set(evaluator._spill_owners.keys())
                evaluator._cache = {k: v for k, v in evaluator._cache.items() if k in spill_keys}
                evaluator._error_cells = {k: v for k, v in evaluator._error_cells.items() if k in spill_keys}
            errors.extend(pass_errors)
            for sh_name, r_idx, c_idx in evaluator.updated_cells:
                if sh_name in dims:
                    dims[sh_name][0] = max(dims[sh_name][0], r_idx + 1)
                    dims[sh_name][1] = max(dims[sh_name][1], c_idx + 1)
            spills_out.extend(evaluator.spills_out)
            circular_cells = len(evaluator.circular_cell_keys)

    resolved_limits = _resolve_excel_limits(limits)
    out_values: dict[str, Any] = {}
    for spec in (outputs or []):
        out_name = (spec.get("name") or "").strip()
        cell_spec = (spec.get("cell_range") or spec.get("cell") or "").strip()
        sh_override = (spec.get("sheet") or "").strip()
        if not out_name or not cell_spec:
            continue
        sh_name, rng_spec = _split_sheet_and_ref(
            f"{sh_override}!{cell_spec}" if sh_override and "!" not in cell_spec else cell_spec,
            default_sheet,
            sheet_names,
        )
        try:
            r0, c0, r1, c1 = _parse_range(rng_spec)
            if evaluator is not None:
                if r0 == r1 and c0 == c1:
                    out_values[out_name] = evaluator.get_cell(sh_name, r0, c0)
                else:
                    mat = evaluator.get_range(sh_name, r0, c0, r1, c1)
                    try:
                        num_mat = np.array([[_to_number(v) for v in row] for row in mat], dtype=float)
                        out_values[out_name] = (
                            num_mat.ravel() if (num_mat.shape[0] == 1 or num_mat.shape[1] == 1) else num_mat
                        )
                    except (ValueError, TypeError):
                        out_values[out_name] = mat
            else:
                if sh_name not in sheets:
                    raise _FormulaError(f"#REF!: Unknown sheet '{sh_name}'")
                ra, rb = min(r0, r1), max(r0, r1)
                ca, cb = min(c0, c1), max(c0, c1)
                max_out_rc = resolved_limits["max_range_cells"]
                if (rb - ra + 1) * (cb - ca + 1) > max_out_rc:
                    raise _ExcelLimitError(f"Excel range exceeds {max_out_rc} cells safety limit")
                if ra == rb and ca == cb:
                    out_values[out_name] = _extract_rust_cell_or_raise(sheets, sh_name, ra, ca)
                else:
                    mat = [
                        [_extract_rust_cell_or_raise(sheets, sh_name, r, c) for c in range(ca, cb + 1)]
                        for r in range(ra, rb + 1)
                    ]
                    try:
                        num_mat = np.array([[_to_number(v) for v in row] for row in mat], dtype=float)
                        out_values[out_name] = (
                            num_mat.ravel() if (num_mat.shape[0] == 1 or num_mat.shape[1] == 1) else num_mat
                        )
                    except (ValueError, TypeError):
                        out_values[out_name] = mat
        except Exception as exc:
            errors.append(f"output {out_name}: {exc}")

    computed_sheets: dict[str, list[list[Any]]] = {}
    for sh_name in sheet_names:
        nr, nc = dims[sh_name]
        rows_out: list[list[Any]] = []
        for ri in range(nr):
            row_out: list[Any] = []
            for ci in range(nc):
                val = sheets[sh_name].get((ri, ci), "")
                if isinstance(val, ExcelError):
                    row_out.append(val.code)
                elif isinstance(val, float) and val.is_integer() and abs(val) < 1e15:
                    row_out.append(int(val))
                else:
                    row_out.append(val)
            rows_out.append(row_out)
        computed_sheets[sh_name] = rows_out

    return {
        "sheets": computed_sheets,
        "outputs": out_values,
        "spills": spills_out,
        "errors": errors,
        "circular_cells": circular_cells,
        "backend": active_backend,
    }


def evaluate_grid_excel_component(
    rows: list[list[Any]],
    inputs: dict[str, Any] | None = None,
    outputs: list[dict[str, str]] | None = None,
    sheet_name: str = "Sheet1",
    *,
    backend: str = "auto",
    defined_names: list[dict[str, Any]] | None = None,
    tables: list[dict[str, Any]] | None = None,
    settings: dict[str, Any] | None = None,
    limits: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Evaluate a live editable 2D ExcelComponent grid with formulas (`=...`), inputs, and outputs.

    Preserves the caller's original `rows` formulas intact while returning `computed_rows`,
    resolved `outputs` (scalars or numpy arrays), `spills`, `backend`, and any formula `errors`.
    """
    res = evaluate_workbook_excel(
        {sheet_name: rows},
        defined_names=defined_names,
        tables={sheet_name: list(tables)} if tables else None,
        inputs=inputs,
        outputs=outputs,
        settings=settings,
        limits=limits,
        backend=backend,
    )
    return {
        "computed_rows": res["sheets"][sheet_name],
        "outputs": res["outputs"],
        "errors": res["errors"],
        "spills": res["spills"],
        "circular_cells": res["circular_cells"],
        "backend": res["backend"],
    }


def workbook_to_xlsx_bytes(
    sheets_rows: dict[str, list[list[Any]]],
    *,
    defined_names: list[dict[str, Any]] | None = None,
    tables: dict[str, list[dict[str, Any]]] | None = None,
) -> bytes:
    """Serialize a multi-sheet workbook (with formulas, DefinedNames, and Tables) to `.xlsx` bytes."""
    sheet_names = list(sheets_rows.keys()) or ["Sheet1"]
    eval_res = evaluate_workbook_excel(sheets_rows, defined_names=defined_names, tables=tables)
    computed_sheets = eval_res["sheets"]

    buf = io.BytesIO()
    ct_overrides = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    ]
    wb_sheets_xml: list[str] = []
    wb_rels_xml: list[str] = []
    table_counter = 0

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for sh_idx, sh_name in enumerate(sheet_names, start=1):
            raw_rows = sheets_rows.get(sh_name, [])
            comp_rows = computed_sheets.get(sh_name, [])
            ws_root = etree.Element(f"{{{_SS_NS}}}worksheet", nsmap={None: _SS_NS, "r": _R_NS})
            sd = etree.SubElement(ws_root, f"{{{_SS_NS}}}sheetData")

            for ri, raw_row in enumerate(raw_rows):
                excel_r = ri + 1
                r_el = etree.SubElement(sd, f"{{{_SS_NS}}}row", r=str(excel_r))
                comp_row = comp_rows[ri] if ri < len(comp_rows) else []
                for ci, raw_cell in enumerate(raw_row):
                    ref = f"{_index_to_col(ci)}{excel_r}"
                    c_el = etree.SubElement(r_el, f"{{{_SS_NS}}}c", r=ref)
                    if isinstance(raw_cell, str) and raw_cell.strip().startswith("="):
                        f_el = etree.SubElement(c_el, f"{{{_SS_NS}}}f")
                        f_el.text = raw_cell.strip()[1:].strip()
                        cval = comp_row[ci] if ci < len(comp_row) else ""
                        v_el = etree.SubElement(c_el, f"{{{_SS_NS}}}v")
                        if isinstance(cval, bool):
                            c_el.set("t", "b")
                            v_el.text = "1" if cval else "0"
                        elif isinstance(cval, (int, float, np.number)):
                            v_el.text = repr(float(cval))
                        elif isinstance(cval, str) and cval in _EXCEL_ERROR_CODES:
                            c_el.set("t", "e")
                            v_el.text = cval
                        else:
                            c_el.set("t", "str")
                            v_el.text = str(cval)
                    else:
                        num_v = _try_excel_num(raw_cell)
                        if isinstance(raw_cell, bool):
                            c_el.set("t", "b")
                            etree.SubElement(c_el, f"{{{_SS_NS}}}v").text = "1" if raw_cell else "0"
                        elif num_v is not None:
                            etree.SubElement(c_el, f"{{{_SS_NS}}}v").text = repr(num_v)
                        else:
                            c_el.set("t", "inlineStr")
                            is_el = etree.SubElement(c_el, f"{{{_SS_NS}}}is")
                            etree.SubElement(is_el, f"{{{_SS_NS}}}t").text = str(raw_cell if raw_cell is not None else "")

            sh_tables = list((tables or {}).get(sh_name, []))
            if sh_tables:
                tparts = etree.SubElement(ws_root, f"{{{_SS_NS}}}tableParts", count=str(len(sh_tables)))
                ws_rels_items: list[str] = []
                for t_local_idx, tbl in enumerate(sh_tables, start=1):
                    table_counter += 1
                    trid = f"rIdT{t_local_idx}"
                    tp = etree.SubElement(tparts, f"{{{_SS_NS}}}tablePart")
                    tp.set(f"{{{_R_NS}}}id", trid)
                    ws_rels_items.append(
                        f'<Relationship Id="{trid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/table" Target="../tables/table{table_counter}.xml"/>'
                    )
                    ct_overrides.append(
                        f'<Override PartName="/xl/tables/table{table_counter}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.table+xml"/>'
                    )
                    t_root = etree.Element(
                        f"{{{_SS_NS}}}table",
                        nsmap={None: _SS_NS},
                        id=str(table_counter),
                        name=str(tbl["name"]),
                        displayName=str(tbl["name"]),
                        ref=str(tbl["range"]),
                        headerRowCount=str(tbl.get("header_rows", 1)),
                        totalsRowCount=str(tbl.get("totals_rows", 0)),
                    )
                    cols = list(tbl.get("columns", []))
                    tcols = etree.SubElement(t_root, f"{{{_SS_NS}}}tableColumns", count=str(len(cols)))
                    for col_i, col_name in enumerate(cols, start=1):
                        etree.SubElement(tcols, f"{{{_SS_NS}}}tableColumn", id=str(col_i), name=str(col_name))
                    zf.writestr(
                        f"xl/tables/table{table_counter}.xml",
                        etree.tostring(t_root, xml_declaration=True, encoding="UTF-8", standalone=True),
                    )
                ws_rels_xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    f'<Relationships xmlns="{_REL_NS}">{"".join(ws_rels_items)}</Relationships>'
                ).encode("utf-8")
                zf.writestr(f"xl/worksheets/_rels/sheet{sh_idx}.xml.rels", ws_rels_xml)

            zf.writestr(
                f"xl/worksheets/sheet{sh_idx}.xml",
                etree.tostring(ws_root, xml_declaration=True, encoding="UTF-8", standalone=True),
            )
            ct_overrides.append(
                f'<Override PartName="/xl/worksheets/sheet{sh_idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
            safe_sheet = _html.escape(sh_name, quote=True)
            wb_sheets_xml.append(f'<sheet name="{safe_sheet}" sheetId="{sh_idx}" r:id="rId{sh_idx}"/>')
            wb_rels_xml.append(
                f'<Relationship Id="rId{sh_idx}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{sh_idx}.xml"/>'
            )

        dnames_xml = ""
        if defined_names:
            dn_items: list[str] = []
            for dn in defined_names:
                dn_name = _html.escape(str(dn["name"]), quote=True)
                dn_expr = _html.escape(str(dn["expression"]), quote=False)
                scope_attr = f' localSheetId="{int(dn["scope"])}"' if dn.get("scope") is not None else ""
                dn_items.append(f'<definedName name="{dn_name}"{scope_attr}>{dn_expr}</definedName>')
            dnames_xml = f"<definedNames>{''.join(dn_items)}</definedNames>"

        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'{"".join(ct_overrides)}'
            "</Types>"
        ).encode("utf-8")
        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_REL_NS}">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ).encode("utf-8")
        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}">'
            f'<sheets>{"".join(wb_sheets_xml)}</sheets>{dnames_xml}'
            "</workbook>"
        ).encode("utf-8")
        wb_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_REL_NS}">{"".join(wb_rels_xml)}</Relationships>'
        ).encode("utf-8")

        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)

    return buf.getvalue()


def grid_to_xlsx_bytes(
    rows: list[list[Any]],
    *,
    headers: list[str] | None = None,
    sheet_name: str = "Sheet1",
    include_headers_row: bool = False,
) -> bytes:
    """Serialize a live ExcelComponent grid (preserving `=...` formulas + cached values) to `.xlsx` bytes."""
    eval_res = evaluate_grid_excel_component(rows, sheet_name=sheet_name)
    computed = eval_res["computed_rows"]

    ws_root = etree.Element(f"{{{_SS_NS}}}worksheet", nsmap={None: _SS_NS})
    sd = etree.SubElement(ws_root, f"{{{_SS_NS}}}sheetData")

    row_offset = 0
    if include_headers_row and headers:
        r_el = etree.SubElement(sd, f"{{{_SS_NS}}}row", r="1")
        for ci, h in enumerate(headers):
            c_el = etree.SubElement(r_el, f"{{{_SS_NS}}}c", r=f"{_index_to_col(ci)}1", t="inlineStr")
            is_el = etree.SubElement(c_el, f"{{{_SS_NS}}}is")
            t_el = etree.SubElement(is_el, f"{{{_SS_NS}}}t")
            t_el.text = str(h)
        row_offset = 1

    for ri, raw_row in enumerate(rows):
        excel_r = ri + 1 + row_offset
        r_el = etree.SubElement(sd, f"{{{_SS_NS}}}row", r=str(excel_r))
        comp_row = computed[ri] if ri < len(computed) else []
        for ci, raw_cell in enumerate(raw_row):
            ref = f"{_index_to_col(ci)}{excel_r}"
            c_el = etree.SubElement(r_el, f"{{{_SS_NS}}}c", r=ref)
            if isinstance(raw_cell, str) and raw_cell.strip().startswith("="):
                f_el = etree.SubElement(c_el, f"{{{_SS_NS}}}f")
                f_el.text = raw_cell.strip()[1:].strip()
                cval = comp_row[ci] if ci < len(comp_row) else ""
                v_el = etree.SubElement(c_el, f"{{{_SS_NS}}}v")
                if isinstance(cval, bool):
                    c_el.set("t", "b")
                    v_el.text = "1" if cval else "0"
                elif isinstance(cval, (int, float, np.number)):
                    v_el.text = repr(float(cval))
                elif isinstance(cval, str) and cval in _EXCEL_ERROR_CODES:
                    c_el.set("t", "e")
                    v_el.text = cval
                else:
                    c_el.set("t", "str")
                    v_el.text = str(cval)
            else:
                num_v = _try_excel_num(raw_cell)
                if isinstance(raw_cell, bool):
                    c_el.set("t", "b")
                    etree.SubElement(c_el, f"{{{_SS_NS}}}v").text = "1" if raw_cell else "0"
                elif num_v is not None:
                    etree.SubElement(c_el, f"{{{_SS_NS}}}v").text = repr(num_v)
                else:
                    c_el.set("t", "inlineStr")
                    is_el = etree.SubElement(c_el, f"{{{_SS_NS}}}is")
                    etree.SubElement(is_el, f"{{{_SS_NS}}}t").text = str(raw_cell if raw_cell is not None else "")

    sheet_xml = etree.tostring(ws_root, xml_declaration=True, encoding="UTF-8", standalone=True)
    safe_sheet = _html.escape(sheet_name or "Sheet1", quote=True)
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    ).encode("utf-8")
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    ).encode("utf-8")
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}">'
        f'<sheets><sheet name="{safe_sheet}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    ).encode("utf-8")
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def xlsx_bytes_to_grid(xlsx_bytes: bytes, sheet_name: str | None = None) -> dict[str, Any]:
    """Read an `.xlsx` workbook into an editable 2D ExcelComponent grid preserving `=...` formulas."""
    sheet_paths, sheets, formulas = _load_workbook_state(xlsx_bytes)
    if not sheet_paths:
        return {"sheet_name": "Sheet1", "rows": [[""]], "headers": ["A"], "formula_count": 0}

    target_name = sheet_paths[0][0]
    if sheet_name:
        for nm, _ in sheet_paths:
            if nm.lower() == sheet_name.strip().lower():
                target_name = nm
                break

    val_map = sheets.get(target_name, {})
    f_map = formulas.get(target_name, {})
    all_keys = set(val_map.keys()) | set(f_map.keys())
    if not all_keys:
        return {"sheet_name": target_name, "rows": [[""]], "headers": ["A"], "formula_count": 0}

    max_r = max(r for r, _ in all_keys) + 1
    max_c = max(c for _, c in all_keys) + 1
    rows: list[list[str]] = []
    f_count = 0
    for r in range(max_r):
        row: list[str] = []
        for c in range(max_c):
            if (r, c) in f_map:
                row.append("=" + f_map[(r, c)])
                f_count += 1
            else:
                v = val_map.get((r, c), "")
                if isinstance(v, float) and v.is_integer():
                    row.append(str(int(v)))
                else:
                    row.append("" if v is None else str(v))
        rows.append(row)

    headers = [_index_to_col(c) for c in range(max_c)]
    return {
        "sheet_name": target_name,
        "sheet_names": [nm for nm, _ in sheet_paths],
        "rows": rows,
        "headers": headers,
        "formula_count": f_count,
    }

"""Embedded ExcelComponent formula recalculator and Excel/Word clipboard I/O.

Pure Python + `lxml.etree` (Apache-2.0, zero GPL/AGPL dependencies, zero COM/Excel runtime required).
Supports:
- Safe recursive-descent Excel formula evaluation (arithmetic, comparisons, cell/range refs,
  cross-sheet refs, and common engineering functions: SUM, AVERAGE, MIN, MAX, COUNT, PRODUCT,
  MEDIAN, STDEV, STDEVP, SQRT, ABS, EXP, LN, LOG, LOG10, SIN, COS, TAN, ASIN, ACOS, ATAN,
  POWER, ROUND, INT, FLOOR, CEILING, MOD, PI, IF, AND, OR, NOT).
- Reactive recalculation of embedded `.xlsx` bytes (`ExcelComponent` from `.mcdx`) when
  worksheet input variables change, returning updated output values and updated `.xlsx` bytes.
- Bidirectional clipboard parsing/formatting for Excel (TSV) and Microsoft Word (HTML `<table>`)
  while preserving column units (e.g. `F [kN]`, `σ (MPa)`, or a dedicated `[unit]` row).
"""

from __future__ import annotations

import base64
import csv
import html as _html
import io
import math
import re
import statistics
import zipfile
from typing import Any

import numpy as np
import pint
from lxml import etree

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

_CELL_TOKEN_RE = re.compile(
    r"(?:(?:'([^']+)'|([A-Za-zА-Яа-я0-9_]+))!)?\$?([A-Za-z]+)\$?([0-9]+)"
    r"(?::\$?([A-Za-z]+)\$?([0-9]+))?"
)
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


class _ExcelFormulaEvaluator:
    """Safe recursive-descent evaluator for Excel formulas over a multi-sheet workbook."""

    def __init__(
        self,
        sheets: dict[str, dict[tuple[int, int], Any]],
        formulas: dict[str, dict[tuple[int, int], str]],
        default_sheet: str,
    ) -> None:
        self.sheets = sheets
        self.formulas = formulas
        self.sheet_lookup = {k.lower(): k for k in sheets}
        self.default_sheet = default_sheet
        self._visiting: set[tuple[str, int, int]] = set()
        self._cache: dict[tuple[str, int, int], Any] = {}

    def _resolve_sheet(self, name: str | None) -> str:
        if not name:
            return self.default_sheet
        key = self.sheet_lookup.get(name.strip().lower())
        if key is None:
            raise _FormulaError(f"Unknown sheet '{name}'")
        return key

    def get_cell(self, sheet: str, r: int, c: int) -> Any:
        key = (sheet, r, c)
        if key in self._cache:
            return self._cache[key]
        if key in self._visiting:
            raise _FormulaError(f"Circular reference at {sheet}!{_index_to_col(c)}{r + 1}")
        formula = self.formulas.get(sheet, {}).get((r, c))
        if formula is not None:
            self._visiting.add(key)
            try:
                val = self.eval_formula(formula, sheet)
            finally:
                self._visiting.discard(key)
            self._cache[key] = val
            self.sheets.setdefault(sheet, {})[(r, c)] = val
            return val
        return self.sheets.get(sheet, {}).get((r, c), 0.0)

    def get_range(self, sheet: str, r0: int, c0: int, r1: int, c1: int) -> list[list[Any]]:
        ra, rb = min(r0, r1), max(r0, r1)
        ca, cb = min(c0, c1), max(c0, c1)
        if (rb - ra + 1) * (cb - ca + 1) > _MAX_EXCEL_RANGE_CELLS:
            raise _FormulaError(f"Excel range exceeds {_MAX_EXCEL_RANGE_CELLS} cells safety limit")
        return [[self.get_cell(sheet, r, c) for c in range(ca, cb + 1)] for r in range(ra, rb + 1)]

    def eval_formula(self, formula: str, current_sheet: str) -> Any:
        src = formula.strip()
        if src.startswith("="):
            src = src[1:].strip()
        if not src:
            return 0.0
        tokens = self._tokenize(src)
        self._tokens = tokens
        self._pos = 0
        self._sheet = current_sheet
        val = self._parse_comparison()
        if self._pos < len(self._tokens):
            raise _FormulaError(f"Unexpected token '{self._tokens[self._pos][1]}' in '{formula}'")
        return val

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
            # Comparison two-char operators
            if src[i : i + 2] in ("<=", ">=", "<>"):
                tokens.append(("OP", src[i : i + 2]))
                i += 2
                continue
            if ch in "+-*/^(),;=<>":
                tokens.append(("OP", ch))
                i += 1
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
            m_id = re.match(r"[A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_\.]*", src[i:])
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
                    raise _FormulaError("Division by zero in Excel formula")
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
        if tok[0] == "OP" and tok[1] == "(":
            self._eat("OP", "(")
            val = self._parse_comparison()
            self._eat("OP", ")")
            return val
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
            name = self._eat()[1].upper()
            if name == "TRUE":
                return True
            if name == "FALSE":
                return False
            if (nxt := self._peek()) is not None and nxt[0] == "OP" and nxt[1] == "(":
                self._eat("OP", "(")
                if name in ("IF", "ЕСЛИ"):
                    # Lazy (short-circuit) Excel IF: only evaluate the selected branch!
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
                if name in ("IFERROR", "ЕСЛИОШИБКА"):
                    first_val: Any = None
                    first_err = False
                    try:
                        first_val = self._parse_comparison()
                    except Exception:
                        first_err = True
                        self._skip_arg_tokens()
                    fallback_val: Any = ""
                    sep = self._peek()
                    if sep is not None and sep[0] == "OP" and sep[1] in (",", ";"):
                        self._eat()
                        fallback_val = self._parse_comparison()
                    self._eat("OP", ")")
                    return fallback_val if first_err else first_val
                args: list[Any] = []
                if not ((cur := self._peek()) is not None and cur[0] == "OP" and cur[1] == ")"):
                    while True:
                        args.append(self._parse_comparison())
                        sep = self._peek()
                        if sep is not None and sep[0] == "OP" and sep[1] in (",", ";"):
                            self._eat()
                            continue
                        break
                self._eat("OP", ")")
                return self._call_func(name, args)
            raise _FormulaError(f"Unknown Excel identifier '{name}'")
        raise _FormulaError(f"Unexpected token {tok}")

    def _call_func(self, name: str, args: list[Any]) -> Any:
        if name == "PI":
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
                raise _FormulaError(f"VLOOKUP value '{key}' not found")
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
                raise _FormulaError(f"VLOOKUP value '{key}' not found")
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
                raise _FormulaError(f"HLOOKUP value '{key}' not found")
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
                raise _FormulaError(f"MATCH exact value '{key}' not found")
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
                raise _FormulaError(f"MATCH value '{key}' not found")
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
            raise _FormulaError(f"MATCH value '{key}' not found")
        if name in ("SUMIF", "СУММЕСЛИ", "COUNTIF", "СЧЁТЕСЛИ", "СЧЕТЕСЛИ"):
            if len(args) < 2 or not isinstance(args[0], list):
                raise _FormulaError(f"{name} requires (range, criteria, [sum_range])")
            rng_flat = _flatten_raw(args[0])
            crit = args[1]
            sum_flat = _flatten_raw(args[2]) if len(args) >= 3 and isinstance(args[2], list) else rng_flat
            total = 0.0
            cnt_m = 0
            for i_c, val_c in enumerate(rng_flat):
                if _match_excel_criteria(val_c, crit):
                    cnt_m += 1
                    if i_c < len(sum_flat):
                        sn = _try_excel_num(sum_flat[i_c])
                        if sn is not None:
                            total += sn
            return float(cnt_m) if name in ("COUNTIF", "СЧЁТЕСЛИ", "СЧЕТЕСЛИ") else float(total)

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
        if name in ("STDEV", "STDEV.S"):
            return float(statistics.stdev(nums)) if len(nums) >= 2 else 0.0
        if name in ("STDEVP", "STDEV.P"):
            return float(statistics.pstdev(nums)) if nums else 0.0
        if name in ("SQRT", "КОРЕНЬ"):
            return math.sqrt(_to_number(args[0]))
        if name == "ABS":
            return abs(_to_number(args[0]))
        if name == "EXP":
            return math.exp(_to_number(args[0]))
        if name == "LN":
            return math.log(_to_number(args[0]))
        if name == "LOG10":
            return math.log10(_to_number(args[0]))
        if name == "LOG":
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
        if name == "POWER":
            return _to_number(args[0]) ** _to_number(args[1])
        if name == "MOD":
            return _to_number(args[0]) % _to_number(args[1])
        if name in ("ROUND", "ОКРУГЛ"):
            from decimal import Decimal, ROUND_HALF_UP

            x_val = _to_number(args[0])
            digits = int(_to_number(args[1])) if len(args) > 1 else 0
            d_val = Decimal(repr(float(x_val)))
            # Use explicit exponent `1e{-digits}` so negative digits (e.g. ROUND(125, -1) -> 130)
            # quantize to the 10^1 / 10^2 place instead of `Decimal(10)**1` (exponent 0).
            q_step = Decimal(f"1e{-digits}")
            return float(d_val.quantize(q_step, rounding=ROUND_HALF_UP))
        if name == "INT":
            return float(math.floor(_to_number(args[0])))
        if name == "FLOOR":
            x = _to_number(args[0])
            sig = _to_number(args[1]) if len(args) > 1 else 1.0
            return float(math.floor(x / sig) * sig) if sig != 0 else 0.0
        if name == "CEILING":
            x = _to_number(args[0])
            sig = _to_number(args[1]) if len(args) > 1 else 1.0
            return float(math.ceil(x / sig) * sig) if sig != 0 else 0.0
        raise _FormulaError(f"Unsupported Excel function '{name}'")


def _load_workbook_state(
    xlsx_bytes: bytes,
) -> tuple[list[tuple[str, str]], dict[str, dict[tuple[int, int], Any]], dict[str, dict[tuple[int, int], str]]]:
    sheet_paths: list[tuple[str, str]] = []
    sheets: dict[str, dict[tuple[int, int], Any]] = {}
    formulas: dict[str, dict[tuple[int, int], str]] = {}

    with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
        total_uncomp = sum(info.file_size for info in zf.infolist())
        if total_uncomp > _MAX_XLSX_UNCOMPRESSED_BYTES:
            raise ValueError(f"Uncompressed ExcelComponent size ({total_uncomp} bytes) exceeds 64 MiB safety limit")

        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sst = etree.fromstring(zf.read("xl/sharedStrings.xml"), parser=_SAFE_XML_PARSER)
            for si in sst.findall(f"{{{_SS_NS}}}si"):
                shared_strings.append("".join(t.text or "" for t in si.iter(f"{{{_SS_NS}}}t")))

        wb = etree.fromstring(zf.read("xl/workbook.xml"), parser=_SAFE_XML_PARSER)
        rels_map: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in zf.namelist():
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
                sheet_paths.append((name, tgt))

        for name, tgt in sheet_paths:
            grid: dict[tuple[int, int], Any] = {}
            f_map: dict[tuple[int, int], str] = {}
            if tgt in zf.namelist():
                ws_xml = etree.fromstring(zf.read(tgt), parser=_SAFE_XML_PARSER)
                for c_el in ws_xml.iter(f"{{{_SS_NS}}}c"):
                    ref = c_el.get("r", "")
                    if not ref:
                        continue
                    r_idx, c_idx = _parse_cell_ref(ref)
                    f_el = c_el.find(f"{{{_SS_NS}}}f")
                    if f_el is not None and f_el.text and f_el.text.strip():
                        f_map[(r_idx, c_idx)] = f_el.text.strip()
                    ctype = c_el.get("t", "")
                    v_el = c_el.find(f"{{{_SS_NS}}}v")
                    if ctype == "s" and v_el is not None and v_el.text is not None:
                        s_idx = int(v_el.text)
                        grid[(r_idx, c_idx)] = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                    elif ctype == "inlineStr":
                        is_el = c_el.find(f"{{{_SS_NS}}}is")
                        if is_el is not None:
                            grid[(r_idx, c_idx)] = "".join(t.text or "" for t in is_el.iter(f"{{{_SS_NS}}}t"))
                    elif ctype == "str" and v_el is not None and v_el.text is not None:
                        grid[(r_idx, c_idx)] = v_el.text
                    elif ctype == "b" and v_el is not None and v_el.text is not None:
                        grid[(r_idx, c_idx)] = bool(int(v_el.text))
                    elif v_el is not None and v_el.text is not None:
                        try:
                            grid[(r_idx, c_idx)] = float(v_el.text.replace(",", "."))
                        except ValueError:
                            grid[(r_idx, c_idx)] = v_el.text
            sheets[name] = grid
            formulas[name] = f_map

    return sheet_paths, sheets, formulas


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
) -> dict[str, Any]:
    """Inject inputs into an embedded `.xlsx`, evaluate formulas, and extract outputs.

    Args:
        xlsx_bytes: Raw `.xlsx` bytes from `<ws:excel>` / `Region.excel_xlsx_b64`.
        inputs: Mapping `"A1"` or `"Sheet1!A1"` -> numeric/scalar/2D array value.
        outputs: List of `{"name": "sigma", "cell_range": "B1:B3", "sheet": ""}`.

    Returns:
        Dict with keys: `outputs` (dict name -> scalar or ndarray), `preview_rows` (2D list),
        `xlsx_b64` (updated base64 `.xlsx`), and `errors` (list[str]).
    """
    sheet_paths, sheets, formulas = _load_workbook_state(xlsx_bytes)
    if not sheet_paths:
        return {"outputs": {}, "preview_rows": [], "xlsx_b64": base64.b64encode(xlsx_bytes).decode("ascii"), "errors": []}

    sheet_names = [nm for nm, _ in sheet_paths]
    default_sheet = sheet_names[0]
    updated_cells: set[tuple[str, int, int]] = set()
    errors: list[str] = []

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
                    sheets[sh_name][(r0 + dr, c0 + dc)] = float(cell_val) if isinstance(cell_val, (int, float, np.number)) else str(cell_val)
                    formulas.get(sh_name, {}).pop((r0 + dr, c0 + dc), None)
                    updated_cells.add((sh_name, r0 + dr, c0 + dc))
        else:
            sheets[sh_name][(r0, c0)] = float(val) if isinstance(val, (int, float, np.number)) and not isinstance(val, bool) else val
            formulas.get(sh_name, {}).pop((r0, c0), None)
            updated_cells.add((sh_name, r0, c0))

    # 2. Evaluate all formulas lazily with cycle protection
    evaluator = _ExcelFormulaEvaluator(sheets, formulas, default_sheet)
    for sh_name, f_map in formulas.items():
        for (r, c) in list(f_map.keys()):
            try:
                evaluator.get_cell(sh_name, r, c)
                updated_cells.add((sh_name, r, c))
            except Exception as exc:
                errors.append(f"{sh_name}!{_index_to_col(c)}{r + 1}: {exc}")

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
            if r0 == r1 and c0 == c1:
                out_values[out_name] = evaluator.get_cell(sh_name, r0, c0)
            else:
                mat = evaluator.get_range(sh_name, r0, c0, r1, c1)
                if all(isinstance(v, (int, float, np.number)) for row in mat for v in row):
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


def evaluate_grid_excel_component(
    rows: list[list[Any]],
    inputs: dict[str, Any] | None = None,
    outputs: list[dict[str, str]] | None = None,
    sheet_name: str = "Sheet1",
) -> dict[str, Any]:
    """Evaluate a live editable 2D ExcelComponent grid with formulas (`=...`), inputs, and outputs.

    Preserves the caller's original `rows` formulas intact while returning `computed_rows`,
    resolved `outputs` (scalars or numpy arrays), and any formula `errors`.
    """
    sheets: dict[str, dict[tuple[int, int], Any]] = {sheet_name: {}}
    formulas: dict[str, dict[tuple[int, int], str]] = {sheet_name: {}}

    n_rows = len(rows)
    n_cols = max((len(r) for r in rows), default=0)

    for ri, row in enumerate(rows):
        for ci, raw_cell in enumerate(row):
            if isinstance(raw_cell, str) and raw_cell.strip().startswith("="):
                formulas[sheet_name][(ri, ci)] = raw_cell.strip()[1:].strip()
                sheets[sheet_name][(ri, ci)] = ""
            else:
                num_v = _try_excel_num(raw_cell)
                if num_v is not None and not isinstance(raw_cell, bool):
                    sheets[sheet_name][(ri, ci)] = num_v
                else:
                    sheets[sheet_name][(ri, ci)] = raw_cell if raw_cell is not None else ""

    errors: list[str] = []

    # 1. Inject worksheet input variables into grid cells
    for raw_spec, val in (inputs or {}).items():
        _sh, rng_spec = _split_sheet_and_ref(raw_spec, sheet_name, [sheet_name])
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
                    sheets[sheet_name][(r0 + dr, c0 + dc)] = float(cv) if isinstance(cv, (int, float, np.number)) else str(cv)
                    formulas[sheet_name].pop((r0 + dr, c0 + dc), None)
                    n_rows = max(n_rows, r0 + dr + 1)
                    n_cols = max(n_cols, c0 + dc + 1)
        else:
            sheets[sheet_name][(r0, c0)] = float(val) if isinstance(val, (int, float, np.number)) and not isinstance(val, bool) else val
            formulas[sheet_name].pop((r0, c0), None)
            n_rows = max(n_rows, r0 + 1)
            n_cols = max(n_cols, c0 + 1)

    # 2. Evaluate all formulas lazily with cycle protection
    evaluator = _ExcelFormulaEvaluator(sheets, formulas, sheet_name)
    for (r, c) in list(formulas[sheet_name].keys()):
        try:
            evaluator.get_cell(sheet_name, r, c)
        except Exception as exc:
            errors.append(f"{_index_to_col(c)}{r + 1}: {exc}")

    # 3. Extract outputs
    out_values: dict[str, Any] = {}
    for spec in (outputs or []):
        out_name = (spec.get("name") or "").strip()
        cell_spec = (spec.get("cell_range") or spec.get("cell") or "").strip()
        if not out_name or not cell_spec:
            continue
        _sh, rng_spec = _split_sheet_and_ref(cell_spec, sheet_name, [sheet_name])
        try:
            r0, c0, r1, c1 = _parse_range(rng_spec)
            if r0 == r1 and c0 == c1:
                out_values[out_name] = evaluator.get_cell(sheet_name, r0, c0)
            else:
                mat = evaluator.get_range(sheet_name, r0, c0, r1, c1)
                try:
                    num_mat = np.array([[_to_number(v) for v in row] for row in mat], dtype=float)
                    out_values[out_name] = num_mat.ravel() if (num_mat.shape[0] == 1 or num_mat.shape[1] == 1) else num_mat
                except (ValueError, TypeError):
                    out_values[out_name] = mat
        except Exception as exc:
            errors.append(f"output {out_name}: {exc}")
            continue

    # 4. Build computed 2D preview grid
    computed_rows: list[list[Any]] = []
    for ri in range(n_rows):
        row_out: list[Any] = []
        for ci in range(n_cols):
            val = sheets[sheet_name].get((ri, ci), "")
            if isinstance(val, float) and val.is_integer():
                row_out.append(int(val))
            elif isinstance(val, float):
                row_out.append(round(val, 10))
            else:
                row_out.append(val)
        computed_rows.append(row_out)

    return {
        "computed_rows": computed_rows,
        "outputs": out_values,
        "errors": errors,
    }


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
        "rows": rows,
        "headers": headers,
        "formula_count": f_count,
    }

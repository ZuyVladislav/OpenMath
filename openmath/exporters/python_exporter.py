"""Standalone executable Python script (.py) exporter for OpenMath calculation sheets.

Generates clean, readable, runnable Python code using Pint physical units (`openmath.units`
with fallback to plain `pint.UnitRegistry`), `math`, and `numpy`, reproducing all worksheet
calculations and printing a structured summary of results.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

from openmath.models import Region, Worksheet
from openmath.units import UNIT_ALIASES

_LHS_DEF_RE = re.compile(r"^\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s*:=\s*(.+)$")
_UNIT_TOKENS = sorted(
    set(UNIT_ALIASES.keys())
    | {
        "mm", "cm", "dm", "m", "km", "um", "nm", "inch", "ft",
        "mg", "g", "kg", "tonne", "metric_ton",
        "ms", "s", "min", "hour", "day",
        "N", "kN", "MN", "GN", "kgf", "tf",
        "Pa", "kPa", "MPa", "GPa", "bar", "atm", "psi", "ksi",
        "J", "kJ", "MJ", "kWh", "W", "kW", "MW",
        "Hz", "kHz", "MHz", "rpm", "rad", "deg",
        "L", "mL", "K", "degC", "degF",
        "V", "kV", "A", "mA", "ohm", "kohm", "H", "mH", "uH", "F", "uF", "nF", "pF",
    },
    key=len,
    reverse=True,
)
_UNIT_ALT = "|".join(re.escape(u) for u in _UNIT_TOKENS)
# Matches a numeric literal followed by a unit expression (e.g., `26 kN/m`, `1200 mm`, `250 cm^3`, `12e-6 / K`)
_NUM_UNIT_EXPR_RE = re.compile(
    rf"(?<![A-Za-zА-Яа-яЁё0-9_.])"
    rf"(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    rf"[ \t]+((?:{_UNIT_ALT})(?:(?:\^|\*\*)[+-]?\d+)?(?:\s*[*/]\s*(?:{_UNIT_ALT})(?:(?:\^|\*\*)[+-]?\d+)?)*)"
    rf"(?![A-Za-zА-Яа-яЁё0-9_])"
)


def _norm_unit_for_pint(u_str: str) -> str:
    s = u_str.strip().replace("^", "**").replace("·", "*")
    for src in sorted(UNIT_ALIASES.keys(), key=len, reverse=True):
        if any(ord(ch) > 127 for ch in src):
            s = re.sub(
                rf"(?<![A-Za-zА-Яа-яЁё_]){re.escape(src)}(?![A-Za-zА-Яа-яЁё_])",
                UNIT_ALIASES[src],
                s,
            )
    return s


def _openmath_rhs_to_python(rhs: str) -> str:
    """Translate an OpenMath expression RHS into clean executable Python syntax."""
    s = (rhs or "").strip().rstrip("=").strip()
    if not s:
        return "None"

    # Replace numeric quantities with Q(val, 'unit') calls BEFORE replacing `^` -> `**`
    def _repl_qty(m: re.Match[str]) -> str:
        num = m.group(1)
        u_raw = m.group(2)
        u_norm = _norm_unit_for_pint(u_raw)
        return f"Q({num}, {u_norm!r})"

    s = _NUM_UNIT_EXPR_RE.sub(_repl_qty, s)
    s = s.replace("^", "**")
    s = s.replace("≤", "<=").replace("≥", ">=").replace("≠", "!=")
    s = s.replace("π", "pi")
    return s


def worksheet_to_python(worksheet: Worksheet) -> str:
    """Export an OpenMath ``Worksheet`` into a standalone, runnable Python 3.11+ script."""
    title = worksheet.title or "OpenMath Calculation"
    author = worksheet.author or ""

    lines: list[str] = [
        "#!/usr/bin/env python3",
        "# -*- coding: utf-8 -*-",
        f'"""OpenMath calculation script: {title}."""',
        "",
        "from __future__ import annotations",
        "",
        "import math",
        "from math import acos, asin, atan, ceil, cos, exp, floor, log10, pi, sin, sqrt, tan",
        "from typing import Any",
        "",
        "import numpy as np",
        "import pint",
        "",
        "try:",
        "    from openmath.units import get_ureg",
        "    ureg = get_ureg()",
        "except Exception:",
        "    ureg = pint.UnitRegistry()",
        "",
        "try:",
        "    from openmath.engine.gost_catalog import make_gost_builtins",
        "    globals().update(make_gost_builtins())",
        "except Exception:",
        "    pass",
        "",
        "",
        "def Q(value: float, unit: str) -> pint.Quantity:",
        '    """Construct a Pint physical quantity."""',
        "    return ureg.Quantity(value, unit)",
        "",
        "",
        "def ln(x: Any) -> Any:",
        "    return math.log(x.magnitude if isinstance(x, pint.Quantity) else x)",
        "",
        "",
        "def if_cond(cond: Any, true_val: Any, false_val: Any) -> Any:",
        "    return true_val if bool(cond) else false_val",
        "",
        "",
        "def _to_unit(val: Any, unit: str) -> Any:",
        "    if unit and isinstance(val, pint.Quantity):",
        "        return val.to(unit)",
        "    return val",
        "",
        "",
        "def _fmt(val: Any) -> str:",
        "    if isinstance(val, pint.Quantity):",
        '        return f"{float(val.magnitude):.6g} {val.units:~}"',
        "    if isinstance(val, float):",
        '        return f"{val:.6g}"',
        "    return str(val)",
        "",
        "",
        "def run_calculation() -> dict[str, Any]:",
        f'    """Execute calculation: {title}."""',
        "    results: dict[str, Any] = {}",
    ]
    if author:
        lines.append(f"    # Author: {author}")

    ordered = worksheet.sorted_regions()
    eval_idx = 0

    for r in ordered:
        if r.kind == "text":
            txt = " ".join((r.text or "").split()).strip()
            if txt:
                lines.append("")
                if r.text_style in ("title", "heading"):
                    lines.append(f"    # === {txt} ===")
                else:
                    lines.append(f"    # {txt}")
            continue

        if r.kind == "area":
            lines.append("")
            lines.append(f"    # --- Area: {r.area_title or 'Section'} ---")
            continue

        if r.kind == "math":
            expr = (r.expression or "").strip()
            if not expr:
                continue
            m = _LHS_DEF_RE.match(expr)
            target_u = _norm_unit_for_pint(r.result_unit) if r.result_unit else ""

            if m:
                var_name = m.group(1)
                rhs_py = _openmath_rhs_to_python(m.group(2))
                if target_u:
                    lines.append(f"    {var_name} = _to_unit({rhs_py}, {target_u!r})")
                else:
                    lines.append(f"    {var_name} = {rhs_py}")
                if r.operator == "define_eval" or r.alias_role == "output":
                    lines.append(f"    results[{var_name!r}] = {var_name}")
            else:
                eval_idx += 1
                rhs_py = _openmath_rhs_to_python(expr)
                key = r.alias or f"eval_{eval_idx}"
                if target_u:
                    lines.append(f"    results[{key!r}] = _to_unit({rhs_py}, {target_u!r})")
                else:
                    lines.append(f"    results[{key!r}] = {rhs_py}")

    lines.extend(
        [
            "    return results",
            "",
            "",
            'if __name__ == "__main__":',
            "    out = run_calculation()",
            f"    print({title!r})",
            '    print("-" * 60)',
            "    for k, v in out.items():",
            '        print(f"{k} = {_fmt(v)}")',
            "",
        ]
    )
    return "\n".join(lines)


def export_python(worksheet: Worksheet, out_path: str | pathlib.Path) -> pathlib.Path:
    """Export an OpenMath ``Worksheet`` to a runnable `.py` script file."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(worksheet_to_python(worksheet), encoding="utf-8", newline="\n")
    return dst

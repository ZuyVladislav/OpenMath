"""MATLAB / GNU Octave (.m) engineering script importer for OpenMath (pure Python, zero eval, 0 GPL).

Converts basic engineering `.m` scripts into OpenMath ``Worksheet`` models:
- Section comments (`%% ...`) -> heading regions; regular `% ...` comments -> body text regions
- Numeric assignments (`L = 5; % [m]`) -> `define` input math regions with Pint units
- Formula assignments (`M = q .* L.^2 ./ 8; % [kN*m]`) -> `define_eval` output math regions
- Matrices (`[1 2; 3 4]`), ranges (`0:0.5:10`), elementwise operators (`.*`, `./`, `.^`), math functions
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

from openmath.models import PageSettings, Region, Worksheet
from openmath.units import get_ureg

_ASSIGN_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+?)\s*;?\s*$")
_BRACKET_UNIT_RE = re.compile(r"%\s*(?:->\s*)?\[\s*([A-Za-zА-Яа-яЁё°µμ0-9_/*^.-]+)\s*\]")
_BARE_UNIT_RE = re.compile(r"%\s*(?:->\s*)?([A-Za-zА-Яа-яЁё°µμ0-9_/*^.-]+)\s*$")
_PURE_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_SKIP_STMT_RE = re.compile(
    r"^\s*(?:clear(?:\s+all|\s+vars)?|clc|close(?:\s+all)?|format\b|fprintf\s*\(|disp\s*\(|figure\b|plot\s*\(|grid\b|hold\b|xlabel\s*\(|ylabel\s*\(|title\s*\(|legend\s*\()",
    re.IGNORECASE,
)
_RANGE3_RE = re.compile(
    r"(?<![A-Za-z0-9_.\]])([+-]?\d+(?:\.\d+)?)\s*:\s*([+-]?\d+(?:\.\d+)?)\s*:\s*([+-]?\d+(?:\.\d+)?)(?![A-Za-z0-9_.])"
)
_RANGE2_RE = re.compile(
    r"(?<![A-Za-z0-9_.\]:])([+-]?\d+(?:\.\d+)?)\s*:\s*([+-]?\d+(?:\.\d+)?)(?![A-Za-z0-9_.:])"
)


def _extract_unit_hint(comment_part: str) -> str:
    if not comment_part:
        return ""
    bm = _BRACKET_UNIT_RE.search(comment_part)
    if bm:
        cand = bm.group(1).strip()
        if cand and cand != "-" and len(cand) <= 20:
            return cand
    um = _BARE_UNIT_RE.search(comment_part)
    if um:
        cand = um.group(1).strip()
        if cand and len(cand) <= 14 and not cand.endswith("."):
            try:
                get_ureg().parse_units(cand.replace("^", "**"))
                return cand
            except Exception:
                return ""
    return ""


def _split_code_and_comment(line: str) -> tuple[str, str]:
    """Split a MATLAB line into `(code_part, comment_part)` respecting single-quoted strings."""
    in_str = False
    for idx, ch in enumerate(line):
        if ch == "'":
            in_str = not in_str
        elif ch == "%" and not in_str:
            return line[:idx].strip(), line[idx:].strip()
    return line.strip(), ""


def _convert_matlab_matrix_literals(expr: str) -> str:
    """Convert MATLAB matrix/vector literals `[1 2; 3 4]` -> `[[1, 2], [3, 4]]` and `[1 2 3]` -> `[1, 2, 3]`."""
    out: list[str] = []
    i = 0
    n = len(expr)
    while i < n:
        if expr[i] == "[":
            depth = 1
            j = i + 1
            while j < n and depth > 0:
                if expr[j] == "[":
                    depth += 1
                elif expr[j] == "]":
                    depth -= 1
                j += 1
            inner = expr[i + 1 : j - 1].strip()
            if ";" in inner:
                rows = [r.strip() for r in inner.split(";") if r.strip()]
                conv_rows: list[str] = []
                for row in rows:
                    if "," in row:
                        items = [x.strip() for x in row.split(",") if x.strip()]
                    else:
                        items = [x.strip() for x in row.split() if x.strip()]
                    conv_rows.append("[" + ", ".join(items) + "]")
                out.append("[" + ", ".join(conv_rows) + "]")
            else:
                if "," in inner:
                    items = [x.strip() for x in inner.split(",") if x.strip()]
                else:
                    items = [x.strip() for x in inner.split() if x.strip()]
                out.append("[" + ", ".join(items) + "]")
            i = j
        else:
            out.append(expr[i])
            i += 1
    return "".join(out)


def _matlab_expr_to_openmath(expr: str) -> str:
    """Translate MATLAB arithmetic/matrix/range syntax to OpenMath expression syntax (no eval)."""
    s = expr.strip().rstrip(";").strip()
    # Elementwise operators -> standard OpenMath operators
    s = s.replace(".^", "^").replace(".*", "*").replace("./", "/")
    # Ranges a:step:b -> mrange(a, b, step), a:b -> mrange(a, b, 1)
    s = _RANGE3_RE.sub(r"mrange(\1, \3, \2)", s)
    s = _RANGE2_RE.sub(r"mrange(\1, \2, 1)", s)
    # Matrix/vector literals
    if "[" in s and "]" in s:
        s = _convert_matlab_matrix_literals(s)
    # MATLAB natural log `log(x)` -> `ln(x)` (keep `log10(x)` intact)
    s = re.sub(r"\blog\s*\(", "ln(", s)
    return s


def parse_matlab_script(source: str, *, title: str = "") -> Worksheet:
    """Parse a MATLAB / GNU Octave `.m` script into an OpenMath ``Worksheet``."""
    lines = source.splitlines()
    regions: list[Region] = []
    inferred_title = title
    page = 1
    y = 16.0
    counter = 0

    def _alloc(step_y: float) -> tuple[int, float]:
        nonlocal page, y
        if y + 12.0 > 268.0:
            page += 1
            y = 16.0
        cur_p, cur_y = page, y
        y += step_y
        return cur_p, cur_y

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue

        # Pure comment line
        if stripped.startswith("%"):
            is_section = stripped.startswith("%%")
            text = stripped.lstrip("%").strip()
            if not text:
                continue
            if not inferred_title and (is_section or counter == 0):
                inferred_title = text
            counter += 1
            p, ry = _alloc(14.0)
            regions.append(
                Region(
                    id=f"m_t{counter}",
                    kind="text",
                    page=p,
                    x=25.0,
                    y=ry,
                    width=165.0,
                    text=text,
                    text_style="heading" if is_section else "body",
                )
            )
            continue

        code_part, comment_part = _split_code_and_comment(raw_line)
        if not code_part or _SKIP_STMT_RE.match(code_part):
            continue

        unit_hint = _extract_unit_hint(comment_part)

        am = _ASSIGN_RE.match(code_part)
        if am:
            var_name = am.group(1)
            rhs_raw = am.group(2).strip()
            om_rhs = _matlab_expr_to_openmath(rhs_raw)
            counter += 1

            if _PURE_NUM_RE.match(rhs_raw):
                expr_str = f"{var_name} := {om_rhs} {unit_hint}".strip() if unit_hint else f"{var_name} := {om_rhs}"
                p, ry = _alloc(18.0)
                regions.append(
                    Region(
                        id=f"m_r{counter}",
                        kind="math",
                        page=p,
                        x=25.0,
                        y=ry,
                        width=165.0,
                        expression=expr_str,
                        operator="define",
                        alias=var_name,
                        alias_role="input",
                    )
                )
            else:
                p, ry = _alloc(22.0)
                regions.append(
                    Region(
                        id=f"m_r{counter}",
                        kind="math",
                        page=p,
                        x=25.0,
                        y=ry,
                        width=165.0,
                        expression=f"{var_name} := {om_rhs}",
                        operator="define_eval",
                        result_unit=unit_hint,
                        alias=var_name,
                        alias_role="output",
                        show_substitution=False,
                    )
                )
            continue

        # Standalone expression
        counter += 1
        p, ry = _alloc(20.0)
        om_expr = _matlab_expr_to_openmath(code_part)
        regions.append(
            Region(
                id=f"m_e{counter}",
                kind="math",
                page=p,
                x=25.0,
                y=ry,
                width=165.0,
                expression=f"{om_expr} =",
                operator="eval",
                result_unit=unit_hint,
                show_substitution=False,
            )
        )

    return Worksheet(
        title=inferred_title or "Imported MATLAB Script",
        description="Imported from MATLAB / GNU Octave (.m)",
        page_settings=PageSettings(paper_size="A4", orientation="portrait", precision=4),
        regions=regions,
    )


def read_matlab(path: str | pathlib.Path) -> Worksheet:
    """Read a MATLAB / GNU Octave `.m` file from disk into an OpenMath ``Worksheet``."""
    p = pathlib.Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"MATLAB script not found: {p}")
    return parse_matlab_script(p.read_text(encoding="utf-8"), title=p.stem)

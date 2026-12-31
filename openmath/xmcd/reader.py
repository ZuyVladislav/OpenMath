"""PTC Mathcad 12/13/14/15 (.xmcd XML) reader and inspector.

Parses standalone Mathcad XML worksheets (`worksheet30`, `math30`, `units10`,
`provenance10`) into native OpenMath ``Worksheet`` models without requiring
PTC Mathcad to be installed.

Supported constructs:
- Metadata (`title`, `author`) and calculation settings (`ORIGIN`, unit system,
  precision, page size/orientation)
- Regions in points (`pt -> mm`), recursive traversal inside collapsible `<area>`
- Text regions (`<text><p>...</p></text>`) with heading/body/note classification
- Definitions (`<ml:define>`), global definitions (`<ml:globalDefine>`),
  evaluations (`<ml:eval>`), symbolic evaluations (`<ml:symEval>`)
- Subscripted identifiers (`subscript="..."` attribute and nested `<Subscript>`),
  `UNIT` / `CONSTANT` labels, Greek & Cyrillic identifiers
- Physical units from `<u:unitMonomial>` / `<u:unitReference>` for both display
  `unitOverride` and embedded `<ml:result>` cached values
- Matrices & vectors (`<ml:matrix>`), ranges (`<ml:range>`), vectorization,
  integrals, derivatives, summations, products
- Native programs (`<ml:program>`: `localDefine`, `if`/`else`/`otherwise`, `for`,
  `while`, `return`, `break`, `continue`, `onError`)
- Legacy flat solve blocks (`Given` ... constraints ... `Find`/`Minimize`/`Maximize`/`Minerr`)
- Embedded cached `<ml:result>` values (scalar real, complex, string, matrix, unitedValue)
- 2D plot regions (`<plot>` / `<xyPlot>`)
"""

from __future__ import annotations

import math
import pathlib
import re
from typing import Any

from lxml import etree

from openmath.engine.latex_parser import expr_to_latex
from openmath.mcdx.namespaces import localname
from openmath.mcdx.reader import (
    _CONSTANT_LABEL_MAP,
    _UNIT_WRAP_EXPLICIT,
    _normalize_unit_label,
    _sanitize_var_name,
)
from openmath.models import EvalResult, PageSettings, Region, Worksheet

# Mathcad 14/15 stores region coordinates in typographic points (72 pt = 25.4 mm).
_PT_TO_MM = 25.4 / 72.0
_A4_HEIGHT_PT = 297.0 / _PT_TO_MM
_LETTER_HEIGHT_PT = 279.4 / _PT_TO_MM

# Map Mathcad units10 XML unit names (singular English) to Pint/OpenMath tokens.
_XMCD_UNIT_NAME_MAP: dict[str, str] = {
    "meter": "m",
    "centimeter": "cm",
    "millimeter": "mm",
    "micrometer": "um",
    "nanometer": "nm",
    "kilometer": "km",
    "inch": "inch",
    "foot": "ft",
    "yard": "yd",
    "mile": "mi",
    "second": "s",
    "millisecond": "ms",
    "microsecond": "us",
    "minute": "min",
    "hour": "hr",
    "day": "day",
    "kilogram": "kg",
    "gram": "g",
    "milligram": "mg",
    "tonne": "t",
    "metric_ton": "t",
    "pound": "lb",
    "ounce": "oz",
    "slug": "slug",
    "newton": "N",
    "kilonewton": "kN",
    "meganewton": "MN",
    "dyne": "dyn",
    "pound_force": "lbf",
    "lbf": "lbf",
    "kip": "kip",
    "kilogram_force": "kgf",
    "ton_force": "tf",
    "tonnef": "tf",
    "tonf": "tf",
    "pounds_per_sq_inch": "psi",
    "pounds_per_cubic_inch": "lb/inch**3",
    "pounds_per_cubic_foot": "lb/ft**3",
    "kilograms_per_cubic_meter": "kg/m**3",
    "meters_per_second": "m/s",
    "meters_per_second_squared": "m/s**2",
    "feet_per_second": "ft/s",
    "newtons_per_meter": "N/m",
    "kilonewtons_per_meter": "kN/m",
    "ton_force_per_meter": "tf/m",
    "angstrom": "angstrom",
    "electron_volt": "eV",
    "pascal": "Pa",
    "kilopascal": "kPa",
    "megapascal": "MPa",
    "gigapascal": "GPa",
    "bar": "bar",
    "atmosphere": "atm",
    "psi": "psi",
    "ksi": "ksi",
    "torr": "torr",
    "joule": "J",
    "kilojoule": "kJ",
    "megajoule": "MJ",
    "calorie": "cal",
    "kilocalorie": "kcal",
    "btu": "Btu",
    "BTU": "Btu",
    "watt": "W",
    "kilowatt": "kW",
    "megawatt": "MW",
    "horsepower": "hp",
    "ampere": "A",
    "milliampere": "mA",
    "volt": "V",
    "kilovolt": "kV",
    "millivolt": "mV",
    "ohm": "ohm",
    "kiloohm": "kohm",
    "megaohm": "Mohm",
    "coulomb": "C",
    "farad": "F",
    "microfarad": "uF",
    "nanofarad": "nF",
    "picofarad": "pF",
    "henry": "H",
    "millihenry": "mH",
    "tesla": "T",
    "weber": "Wb",
    "siemens": "S",
    "hertz": "Hz",
    "kilohertz": "kHz",
    "megahertz": "MHz",
    "gigahertz": "GHz",
    "rpm": "rpm",
    "radian": "rad",
    "degree": "deg",
    "steradian": "sr",
    "kelvin": "K",
    "celsius": "degC",
    "fahrenheit": "degF",
    "rankine": "degR",
    "liter": "L",
    "litre": "L",
    "milliliter": "mL",
    "gallon": "gal",
    "mole": "mol",
    "kilomole": "kmol",
    "candela": "cd",
    "lumen": "lm",
    "lux": "lx",
    "percent": "percent",
    "unitless": "",
}

_SOLVE_CALL_RE = re.compile(
    r"\b(find|minimize|maximize|minerr|odesolve|pdesolve)\s*\(",
    re.IGNORECASE,
)


def _format_power(num: int, den: int) -> str:
    if den == 1:
        return "" if num == 1 else f"**{num}"
    if num % den == 0:
        q = num // den
        return "" if q == 1 else f"**{q}"
    return f"**({num}/{den})"


def _parse_unit_monomial(el: etree._Element | None) -> str:
    """Convert a `<u:unitMonomial>` (or nested `<u:unitOverride>`) to a Pint unit string."""
    if el is None:
        return ""
    num_parts: list[str] = []
    den_parts: list[str] = []
    for ref in el.xpath(".//*[local-name()='unitReference']"):
        raw_u = (ref.get("unit") or "").strip()
        if not raw_u:
            continue
        u_tok = _XMCD_UNIT_NAME_MAP.get(raw_u, _normalize_unit_label(raw_u))
        if not u_tok:
            continue
        try:
            p_num = int(ref.get("power-numerator") or "1")
        except ValueError:
            p_num = 1
        try:
            p_den = int(ref.get("power-denominator") or "1")
        except ValueError:
            p_den = 1
        if p_num == 0:
            continue
        if p_num < 0:
            den_parts.append(f"{u_tok}{_format_power(-p_num, p_den)}")
        else:
            num_parts.append(f"{u_tok}{_format_power(p_num, p_den)}")
    if not num_parts and not den_parts:
        return ""
    num_s = "*".join(num_parts) if num_parts else "1"
    if not den_parts:
        return num_s
    if len(den_parts) == 1:
        return f"{num_s}/{den_parts[0]}"
    return f"{num_s}/({'*'.join(den_parts)})"


_PROV_META_TAGS = frozenset({"originRef", "contentHash", "parentRef", "originComment", "comment", "hash"})


def _unwrap_provenance(el: etree._Element) -> etree._Element | None:
    """Return the live math child inside `<ml:provenance>` / `<p:provenance>`."""
    non_meta = [ch for ch in el if localname(ch.tag) not in _PROV_META_TAGS]
    if not non_meta:
        return None
    node = non_meta[-1]
    while localname(node.tag) == "provenance":
        inner = [ch for ch in node if localname(ch.tag) not in _PROV_META_TAGS]
        if not inner:
            return None
        node = inner[-1]
    return node


_GREEK_VARIANT_MAP = str.maketrans({
    "ϕ": "φ",
    "ϵ": "ε",
    "ϑ": "θ",
    "ϖ": "π",
    "ϱ": "ρ",
    "ς": "σ",
    "ϰ": "κ",
    "µ": "μ",
})

_OP_SYMBOL_MAP: dict[str, str] = {
    "|": "_bar_",
    "+": "_plus_",
    "-": "_minus_",
    "*": "_star_",
    "/": "_slash_",
    "^": "_hat_",
    "!": "_bang_",
    "@": "_at_",
    "#": "_hash_",
    "$": "_dollar_",
    "&": "_amp_",
    "~": "_tilde_",
    "=": "_eq_",
    "<": "_lt_",
    ">": "_gt_",
    ":": "_col_",
}


def _sanitize_xmcd_id(name: str) -> str:
    """Normalize Greek glyph variants and non-identifier operator tokens into valid Python identifiers."""
    out = _sanitize_var_name(name.translate(_GREEK_VARIANT_MAP))
    if any(ch in out for ch in ("-", "–", "—")) and out not in ("-",):
        # Preserve pure operator names for operator-map encoding below when starting with operator symbols
        if out[0].isalnum() or out[0] == "_":
            out = re.sub(r"[-–—]+", "_", out).strip("_") or out
    if "%" in out and out != "%":
        out = out.replace("%", "_pct")
    if out and out != "%" and not out.isidentifier():
        enc = "".join(_OP_SYMBOL_MAP.get(ch, ch if (ch.isalnum() or ch == "_") else f"_u{ord(ch):x}_") for ch in out)
        enc = re.sub(r"_+", "_", enc).strip("_")
        out = f"_om_op_{enc}" if enc else "_om_op"
    return out


def _extract_id_xmcd(el: etree._Element, colliding_subs: set[str] | None = None) -> str:
    """Extract identifier name from a Mathcad 15 `<ml:id>` element."""
    sub_attr = (el.get("subscript") or "").strip()
    parts: list[str] = []
    has_sub_child = False
    if el.text:
        parts.append(el.text)
    for child in el:
        tag = localname(child.tag).lower()
        txt = "".join(child.itertext()).strip()
        if txt:
            if "sub" in tag:
                has_sub_child = True
                parts.append(f"_{txt}")
            else:
                parts.append(txt)
        if child.tail:
            parts.append(child.tail)
    base = "".join(parts).strip()
    if sub_attr:
        full_name = f"{base}_{sub_attr}" if base else sub_attr
    else:
        full_name = base

    lbl = (el.get("labels") or "").upper()
    if lbl == "UNIT" and full_name:
        u_norm = _normalize_unit_label(full_name)
        if (
            u_norm in _UNIT_WRAP_EXPLICIT
            or u_norm == "g"
            or any(ch in u_norm for ch in ("/", "*", " ", "°", "-", "+"))
        ):
            return f'__om_unit__("{u_norm}")'
        return u_norm
    if lbl == "CONSTANT" and full_name in _CONSTANT_LABEL_MAP:
        return _CONSTANT_LABEL_MAP[full_name]
    if full_name == "∞":
        return "inf"
    if full_name == "°":
        return "deg"
    if full_name == "%":
        return "%"
    sanitized = _sanitize_xmcd_id(full_name)
    if (
        colliding_subs
        and (sub_attr or has_sub_child)
        and sanitized in colliding_subs
    ):
        if sub_attr:
            return _sanitize_xmcd_id(f"{base}__sub_{sub_attr}")
    return sanitized


def _extract_result_node(res_el: etree._Element | None) -> tuple[str, str] | None:
    """Extract `(display_value, unit)` from a Mathcad 15 `<ml:result>` element."""
    if res_el is None or not len(res_el):
        return None
    val_el = res_el[0]
    vtag = localname(val_el.tag)

    def _fmt_real(txt: str) -> str | None:
        s = (txt or "").strip()
        if not s:
            return None
        try:
            f = float(s)
            if math.isfinite(f):
                return repr(f) if ("e" in s.lower()) else s
        except ValueError:
            pass
        return s

    if vtag == "real":
        rv = _fmt_real(val_el.text or "")
        return (rv, "") if rv is not None else None

    if vtag == "str":
        return (val_el.text or "", "")

    if vtag == "complex":
        r_els = val_el.xpath("./*[local-name()='real']")
        i_els = val_el.xpath("./*[local-name()='imag']")
        rv = _fmt_real(r_els[0].text or "0") if r_els else "0"
        iv = _fmt_real(i_els[0].text or "0") if i_els else "0"
        return (f"{rv}+{iv}j" if not str(iv).startswith("-") else f"{rv}{iv}j", "")

    if vtag == "unitedValue":
        inner = list(val_el)
        if not inner:
            return None
        unit_s = ""
        val_s = ""
        for ch in inner:
            ct = localname(ch.tag)
            if ct == "unitMonomial":
                unit_s = _parse_unit_monomial(ch)
            elif ct == "real":
                val_s = _fmt_real(ch.text or "") or ""
            elif ct == "complex":
                c_res = _extract_result_node(val_el)
                if c_res:
                    val_s = c_res[0]
            elif ct == "matrix":
                m_res = _extract_matrix_result(ch)
                if m_res:
                    val_s = m_res
        if val_s:
            return (val_s, unit_s)
        return None

    if vtag == "matrix":
        m_s = _extract_matrix_result(val_el)
        if m_s is not None:
            return (m_s, "")
        return None

    return None


def _extract_matrix_result(mat_el: etree._Element) -> str | None:
    try:
        rows = int(mat_el.get("rows") or "1")
        cols = int(mat_el.get("cols") or "1")
    except ValueError:
        return None
    cells = [
        ch
        for ch in mat_el
        if localname(ch.tag) not in ("display", "rowName", "colName")
    ]
    vals: list[str] = []
    for ch in cells:
        ct = localname(ch.tag)
        if ct == "real":
            vals.append((ch.text or "0").strip())
        elif ct == "unitedValue":
            re_els = ch.xpath("./*[local-name()='real']")
            vals.append((re_els[0].text or "0").strip() if re_els else "0")
        elif ct == "complex":
            re_els = ch.xpath("./*[local-name()='real']")
            im_els = ch.xpath("./*[local-name()='imag']")
            rv = (re_els[0].text or "0").strip() if re_els else "0"
            iv = (im_els[0].text or "0").strip() if im_els else "0"
            vals.append(f"{rv}+{iv}j" if not iv.startswith("-") else f"{rv}{iv}j")
        elif ct == "str":
            vals.append(f'"{ch.text or ""}"')
        else:
            vals.append("0")
    if not vals:
        return None
    grid: list[list[str]] = [["0" for _ in range(cols)] for _ in range(rows)]
    idx = 0
    for c in range(cols):
        for r in range(rows):
            if idx < len(vals):
                grid[r][c] = vals[idx]
                idx += 1
    row_strs = ["[" + ", ".join(row) + "]" for row in grid]
    return "[" + ", ".join(row_strs) + "]"


def _extract_xmcd_unit_override(el: etree._Element) -> str:
    """Find `<ml:unitOverride>` inside `<ml:eval>` or `<math>` and return a Pint unit string."""
    uo_els = el.xpath("./*[local-name()='unitOverride']")
    if not uo_els:
        eval_els = el.xpath(".//*[local-name()='eval']")
        for ev in eval_els:
            uo_els = ev.xpath("./*[local-name()='unitOverride']")
            if uo_els:
                break
    if not uo_els:
        return ""
    uo = uo_els[0]
    if not len(uo) or localname(uo[0].tag) == "placeholder":
        return ""
    # In Mathcad 15 `<unitOverride>` can contain `<u:unitMonomial>` or `<ml:apply>`/`<ml:id>`.
    if uo.xpath(".//*[local-name()='unitReference']"):
        return _parse_unit_monomial(uo)
    txt = _parse_xmcd_ml_node(uo[0]).strip()
    m = re.match(r'^__om_unit__\("([^"]+)"\)$', txt)
    return m.group(1) if m else txt


def _extract_inline_branch_xmcd(node: etree._Element) -> str:
    tag = localname(node.tag)
    if tag in ("then", "else", "otherwise", "program"):
        ch = list(node)
        if not ch:
            return "0"
        return _extract_inline_branch_xmcd(ch[-1])
    if tag == "localDefine" and len(node) >= 2:
        return _parse_xmcd_ml_node(node[1]).strip() or "0"
    if tag == "return" and len(node) >= 1:
        return _parse_xmcd_ml_node(node[0]).strip() or "0"
    return _parse_xmcd_ml_node(node).strip() or "0"


def _parse_inline_if_xmcd(if_el: etree._Element) -> str:
    ch = list(if_el)
    if len(ch) < 2:
        return "0"
    branches: list[tuple[str, str]] = []
    else_expr = "0"
    tags_in = [localname(c.tag) for c in ch]
    if "test" in tags_in or "then" in tags_in:
        cur_cond = ""
        for c in ch:
            ct = localname(c.tag)
            if ct == "test":
                cur_cond = _parse_xmcd_ml_node(c[0]).strip() if len(c) else _parse_xmcd_ml_node(c).strip()
            elif ct == "then":
                branches.append((cur_cond or "True", _extract_inline_branch_xmcd(c)))
                cur_cond = ""
            elif ct.lower() in ("elseif", "alsoif"):
                ec, ev = "", "0"
                for sc in c:
                    sct = localname(sc.tag)
                    if sct == "test":
                        ec = _parse_xmcd_ml_node(sc[0]).strip() if len(sc) else ""
                    elif sct == "then":
                        ev = _extract_inline_branch_xmcd(sc)
                if not ec and len(c) >= 2:
                    ec = _parse_xmcd_ml_node(c[0]).strip()
                    ev = _extract_inline_branch_xmcd(c[1])
                branches.append((ec or "True", ev))
            elif ct in ("else", "otherwise"):
                else_expr = _extract_inline_branch_xmcd(c)
    else:
        cond = _parse_xmcd_ml_node(ch[0]).strip()
        then_expr = _extract_inline_branch_xmcd(ch[1])
        branches.append((cond or "True", then_expr))
        for extra in ch[2:]:
            et = localname(extra.tag).lower()
            if et in ("else", "otherwise"):
                else_expr = _extract_inline_branch_xmcd(extra)
            elif et in ("elseif", "alsoif") and len(extra) >= 2:
                branches.append((_parse_xmcd_ml_node(extra[0]).strip() or "True", _extract_inline_branch_xmcd(extra[1])))
    res = else_expr
    for cond_s, val_s in reversed(branches):
        res = f"({val_s} if ({cond_s}) else {res})"
    return res


def _parse_xmcd_ml_node(
    el: etree._Element | None,
    colliding_subs: set[str] | None = None,
) -> str:
    """Recursively translate a Mathcad 15 `<ml:*>` node into an OpenMath expression."""
    if el is None:
        return ""
    tag = localname(el.tag)

    # Unwrap provenance / metadata containers
    if tag in ("provenance", "originRef", "result", "symResult", "unitOverride", "command", "comment", "originComment", "parentRef", "contentHash", "hash"):
        if tag in ("result", "symResult", "unitOverride", "originRef", "comment", "originComment", "parentRef", "contentHash", "hash"):
            return ""
        inner = _unwrap_provenance(el)
        return _parse_xmcd_ml_node(inner, colliding_subs) if inner is not None else ""

    if tag == "real":
        raw_r = (el.text or "0").strip()
        if re.fullmatch(r"0+\d+", raw_r):
            return str(int(raw_r))
        return raw_r
    if tag == "imag":
        return f"{(el.text or '1').strip()}j"
    if tag == "str":
        txt = (el.text or "").replace('"', '\\"')
        return f'"{txt}"'
    if tag == "id":
        txt = _extract_id_xmcd(el, colliding_subs)
        return "0.01" if txt == "%" else txt
    if tag == "placeholder":
        return ""
    if tag == "parens":
        return f"({_parse_xmcd_ml_node(el[0], colliding_subs)})" if len(el) else "()"
    if tag == "keyword":
        return (el.text or "").strip()

    if tag == "mixed":
        whole_s, num_s, den_s = "0", "0", "1"
        for ch in el:
            ct = localname(ch.tag)
            if ct == "whole" and len(ch):
                whole_s = _parse_xmcd_ml_node(ch[0], colliding_subs).strip() or "0"
            elif ct == "numerator" and len(ch):
                num_s = _parse_xmcd_ml_node(ch[0], colliding_subs).strip() or "0"
            elif ct == "denominator" and len(ch):
                den_s = _parse_xmcd_ml_node(ch[0], colliding_subs).strip() or "1"
        return f"(({whole_s}) + ({num_s}) / ({den_s}))"

    if tag == "matrix":
        try:
            rows = int(el.get("rows", "1"))
            cols = int(el.get("cols", "1"))
        except ValueError:
            rows, cols = 1, 1
        cell_els = [ch for ch in el if localname(ch.tag) not in ("display", "rowName", "colName")]
        vals = [_parse_xmcd_ml_node(ch, colliding_subs) for ch in cell_els]
        grid: list[list[str]] = [["0" for _ in range(cols)] for _ in range(rows)]
        idx = 0
        for c in range(cols):
            for r in range(rows):
                if idx < len(vals):
                    grid[r][c] = vals[idx] or "0"
                    idx += 1
        row_strs = ["[" + ", ".join(row) + "]" for row in grid]
        return "matrix([" + ", ".join(row_strs) + "])"

    if tag == "localDefine":
        if len(el) >= 2:
            parent = el.getparent()
            ptag = localname(parent.tag) if parent is not None and isinstance(parent.tag, str) else ""
            if ptag not in ("program", "then", "else", "otherwise", "body", ""):
                return _parse_xmcd_ml_node(el[1], colliding_subs)
            return f"{_parse_xmcd_ml_node(el[0], colliding_subs)} ← {_parse_xmcd_ml_node(el[1], colliding_subs)}"
        return ""

    if tag in ("break", "continue"):
        return tag
    if tag == "if":
        return _parse_inline_if_xmcd(el)

    if tag == "program":
        local_map: dict[str, str] = {}
        last_expr = "0"
        if_branches: list[tuple[str, str]] = []
        otherwise_expr: str | None = None

        def _subst_locals(txt: str) -> str:
            res = txt
            for k_prev, v_prev in local_map.items():
                res = re.sub(rf"\b{re.escape(k_prev)}\b", f"({v_prev})", res)
            return res

        for st in el:
            st_tag = localname(st.tag)
            if st_tag == "localDefine" and len(st) >= 2:
                lk = _parse_xmcd_ml_node(st[0], colliding_subs).strip()
                lv = _subst_locals(_parse_xmcd_ml_node(st[1], colliding_subs).strip())
                if lk:
                    local_map[lk] = lv
                last_expr = lv
            elif st_tag == "return" and len(st) >= 1:
                last_expr = _subst_locals(_parse_xmcd_ml_node(st[0], colliding_subs).strip())
            elif st_tag == "if":
                last_expr = _subst_locals(_parse_inline_if_xmcd(st))
            elif st_tag in ("ifThen", "ifOtherwise") and len(st) >= 2:
                cond_s = _subst_locals(_parse_xmcd_ml_node(st[0], colliding_subs).strip())
                val_s = _subst_locals(_parse_xmcd_ml_node(st[1], colliding_subs).strip())
                if cond_s and val_s:
                    if_branches.append((cond_s, val_s))
                if len(st) >= 3:
                    ow_s = _subst_locals(_parse_xmcd_ml_node(st[2], colliding_subs).strip())
                    if ow_s:
                        otherwise_expr = ow_s
            elif st_tag in ("otherwise", "else") and len(st) >= 1:
                ow_s = _subst_locals(_parse_xmcd_ml_node(st[0], colliding_subs).strip())
                if ow_s:
                    otherwise_expr = ow_s
            else:
                ev = _parse_xmcd_ml_node(st, colliding_subs).strip()
                if ev:
                    last_expr = _subst_locals(ev)
        if if_branches:
            acc_if = otherwise_expr if otherwise_expr is not None else last_expr
            for cond_s, val_s in reversed(if_branches):
                acc_if = f"if_cond({cond_s}, {val_s}, {acc_if})"
            return f"({acc_if})"
        return last_expr

    if tag in ("define", "globalDefine"):
        if len(el) >= 2:
            lhs = _parse_xmcd_ml_node(el[0], colliding_subs)
            rhs_el = el[1]
            if localname(rhs_el.tag) == "id" and "UNIT" in (rhs_el.get("labels") or "").upper():
                raw_u = _normalize_unit_label("".join(rhs_el.itertext()).strip())
                if raw_u == lhs.strip():
                    return f'{lhs} := __om_unit__("{raw_u}")'
            if localname(rhs_el.tag) == "eval":
                # Skip trailing `<ml:result>` / `<ml:unitOverride>` children
                expr_kids = [ch for ch in rhs_el if localname(ch.tag) not in ("result", "unitOverride")]
                rhs_expr = _parse_xmcd_ml_node(expr_kids[0], colliding_subs) if expr_kids else ""
                return f"{lhs} := {rhs_expr}"
            if localname(rhs_el.tag) == "symEval":
                # In Mathcad 15 `L := A - λI → [matrix]`, use the LHS expression before `→`
                expr_kids = [ch for ch in rhs_el if localname(ch.tag) not in ("symResult", "result", "command", "keyword")]
                rhs_expr = _parse_xmcd_ml_node(expr_kids[0], colliding_subs) if expr_kids else ""
                return f"{lhs} := {rhs_expr}"
            return f"{lhs} := {_parse_xmcd_ml_node(rhs_el, colliding_subs)}"
        return ""

    if tag == "eval":
        expr_kids = [ch for ch in el if localname(ch.tag) not in ("result", "unitOverride")]
        return _parse_xmcd_ml_node(expr_kids[0], colliding_subs) if expr_kids else ""

    if tag == "symEval":
        expr_kids = [ch for ch in el if localname(ch.tag) not in ("symResult", "result")]
        if not expr_kids:
            return ""
        base = _parse_xmcd_ml_node(expr_kids[0], colliding_subs)
        cmds: list[str] = []
        for ch in expr_kids[1:]:
            ct = localname(ch.tag)
            if ct == "command":
                kw_txt = " ".join(_parse_xmcd_ml_node(sub, colliding_subs).strip() for sub in ch).strip()
                if kw_txt:
                    cmds.append(kw_txt)
            else:
                cs = _parse_xmcd_ml_node(ch, colliding_subs).strip()
                if cs:
                    cmds.append(cs)
        return f"{base} -> {' -> '.join(cmds)}" if cmds else f"{base} -> "

    if tag == "range":
        ch = list(el)
        if len(ch) == 2:
            first, last = ch[0], ch[1]
            if localname(first.tag) == "sequence" and len(first) >= 2:
                return f"mrange({_parse_xmcd_ml_node(first[0], colliding_subs)}, {_parse_xmcd_ml_node(last, colliding_subs)}, {_parse_xmcd_ml_node(first[1], colliding_subs)})"
            return f"mrange({_parse_xmcd_ml_node(first, colliding_subs)}, {_parse_xmcd_ml_node(last, colliding_subs)})"
        if len(ch) == 3:
            return f"mrange({_parse_xmcd_ml_node(ch[0], colliding_subs)}, {_parse_xmcd_ml_node(ch[2], colliding_subs)}, {_parse_xmcd_ml_node(ch[1], colliding_subs)})"
        return ""

    if tag == "vectorize":
        return f"vectorize({_parse_xmcd_ml_node(el[0], colliding_subs)})" if len(el) else ""

    if tag == "function":
        if not len(el):
            return ""
        fn_name = _parse_xmcd_ml_node(el[0], colliding_subs)
        args: list[str] = []
        for ch in list(el)[1:]:
            if localname(ch.tag) == "boundVars":
                args.extend(_parse_xmcd_ml_node(v, colliding_subs) for v in ch)
            else:
                args.append(_parse_xmcd_ml_node(ch, colliding_subs))
        return f"{fn_name}({', '.join(a for a in args if a)})"

    if tag == "apply":
        if not len(el):
            return ""
        op_el = el[0]
        op_tag = localname(op_el.tag)
        args = list(el)[1:]

        if op_tag == "scale" and len(args) == 2:
            val_s = _parse_xmcd_ml_node(args[0], colliding_subs).strip()
            unit_s = _parse_xmcd_ml_node(args[1], colliding_subs).strip()
            return f"{val_s} * {unit_s}" if unit_s else val_s
        if op_tag == "percent" and args:
            return f"(({_parse_xmcd_ml_node(args[0], colliding_subs)}) * 0.01)"
        if op_tag == "polar" and len(args) == 2:
            return f"polar({_parse_xmcd_ml_node(args[0], colliding_subs)}, {_parse_xmcd_ml_node(args[1], colliding_subs)})"
        if op_tag == "plus" and len(args) >= 2:
            return " + ".join(_parse_xmcd_ml_node(a, colliding_subs) for a in args)
        if op_tag == "minus" and len(args) == 2:
            return f"{_parse_xmcd_ml_node(args[0], colliding_subs)} - {_parse_xmcd_ml_node(args[1], colliding_subs)}"
        if op_tag == "neg" and len(args) == 1:
            return f"-({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "mult" and len(args) >= 2:
            return " * ".join(_parse_xmcd_ml_node(a, colliding_subs) for a in args)
        if op_tag == "div" and len(args) == 2:
            return f"({_parse_xmcd_ml_node(args[0], colliding_subs)}) / ({_parse_xmcd_ml_node(args[1], colliding_subs)})"
        if op_tag == "pow" and len(args) == 2:
            return f"({_parse_xmcd_ml_node(args[0], colliding_subs)})**({_parse_xmcd_ml_node(args[1], colliding_subs)})"
        if op_tag == "sqrt" and len(args) == 1:
            return f"sqrt({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "nthRoot" and len(args) == 2:
            deg_s = _parse_xmcd_ml_node(args[0], colliding_subs).strip()
            rad_s = _parse_xmcd_ml_node(args[1], colliding_subs).strip()
            return f"sqrt({rad_s})" if not deg_s else f"({rad_s})**(1/({deg_s}))"
        if op_tag == "absval" and len(args) == 1:
            return f"abs({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "transpose" and len(args) == 1:
            return f"transpose({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "determinant" and len(args) == 1:
            return f"det({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "crossProduct" and len(args) == 2:
            return f"cross({_parse_xmcd_ml_node(args[0], colliding_subs)}, {_parse_xmcd_ml_node(args[1], colliding_subs)})"
        if op_tag == "factorial" and len(args) == 1:
            return f"factorial({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "matcol" and len(args) == 2:
            return f"matcol({_parse_xmcd_ml_node(args[0], colliding_subs)}, {_parse_xmcd_ml_node(args[1], colliding_subs)})"
        if op_tag == "matrow" and len(args) == 2:
            return f"matrow({_parse_xmcd_ml_node(args[0], colliding_subs)}, {_parse_xmcd_ml_node(args[1], colliding_subs)})"
        if op_tag == "vectorize" and args:
            return f"vectorize({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "vectorSum" and args:
            return f"sum_vec({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "conjugate" and len(args) == 1:
            return f"conj({_parse_xmcd_ml_node(args[0], colliding_subs)})"
        if op_tag == "xor" and len(args) == 2:
            return f"xor({_parse_xmcd_ml_node(args[0], colliding_subs)}, {_parse_xmcd_ml_node(args[1], colliding_subs)})"
        if op_tag in ("and", "or") and len(args) >= 2:
            py_op = " and " if op_tag == "and" else " or "
            return "(" + py_op.join(_parse_xmcd_ml_node(a, colliding_subs) for a in args) + ")"
        if op_tag == "not" and len(args) == 1:
            return f"(not ({_parse_xmcd_ml_node(args[0], colliding_subs)}))"
        if op_tag in ("equal", "lessThan", "greaterThan", "lessOrEqual", "greaterOrEqual", "notEqual") and len(args) == 2:
            cmp_map = {
                "equal": "==",
                "lessThan": "<",
                "greaterThan": ">",
                "lessOrEqual": "<=",
                "greaterOrEqual": ">=",
                "notEqual": "!=",
            }
            return f"{_parse_xmcd_ml_node(args[0], colliding_subs)} {cmp_map[op_tag]} {_parse_xmcd_ml_node(args[1], colliding_subs)}"
        if op_tag == "indexer" and len(args) >= 2:
            arr_s = _parse_xmcd_ml_node(args[0], colliding_subs)
            idx_s = ", ".join(_parse_xmcd_ml_node(a, colliding_subs) for a in args[1:])
            return f"{arr_s}[{idx_s}]"
        if op_tag in ("summation", "product") and args:
            lam = args[0]
            var_s, body_s = "", ""
            if localname(lam.tag) == "lambda" and len(lam) >= 2:
                var_s = _parse_xmcd_ml_node(lam[0], colliding_subs).strip()
                body_s = _parse_xmcd_ml_node(lam[1], colliding_subs).strip()
            else:
                body_s = _parse_xmcd_ml_node(lam, colliding_subs).strip()
            lo_s, hi_s = "", ""
            for extra in args[1:]:
                et = localname(extra.tag)
                if et == "lowerBound" and len(extra):
                    lo_s = _parse_xmcd_ml_node(extra[0], colliding_subs).strip()
                elif et == "upperBound" and len(extra):
                    hi_s = _parse_xmcd_ml_node(extra[0], colliding_subs).strip()
                elif et == "bounds" and len(extra) >= 2:
                    lo_s = _parse_xmcd_ml_node(extra[0], colliding_subs).strip()
                    hi_s = _parse_xmcd_ml_node(extra[1], colliding_subs).strip()
            fn_kw = "summation" if op_tag == "summation" else "mproduct"
            if not var_s:
                return f"sum_vec({body_s})" if op_tag == "summation" else f"prod_vec({body_s})"
            if lo_s and hi_s:
                return f"{fn_kw}({body_s}, {var_s}, {lo_s}, {hi_s})"
            return f"{fn_kw}({body_s}, {var_s})"
        if op_tag == "derivative" and args:
            lam = args[0]
            var_s, body_s = "x", ""
            if localname(lam.tag) == "lambda" and len(lam) >= 2:
                var_s = _parse_xmcd_ml_node(lam[0], colliding_subs).strip() or "x"
                body_s = _parse_xmcd_ml_node(lam[1], colliding_subs).strip()
            else:
                body_s = _parse_xmcd_ml_node(lam, colliding_subs).strip()
            order_s = _parse_xmcd_ml_node(args[1], colliding_subs).strip() if len(args) >= 2 else "1"
            return f"diff({body_s}, {var_s}, {var_s}, {order_s or '1'})"
        if op_tag == "limit" and args:
            lam = args[0]
            var_s, body_s = "x", ""
            if localname(lam.tag) == "lambda" and len(lam) >= 2:
                var_s = _parse_xmcd_ml_node(lam[0], colliding_subs).strip() or "x"
                body_s = _parse_xmcd_ml_node(lam[1], colliding_subs).strip()
            else:
                body_s = _parse_xmcd_ml_node(lam, colliding_subs).strip()
            pt_s = _parse_xmcd_ml_node(args[1], colliding_subs).strip() if len(args) >= 2 else "0"
            return f"limit({body_s}, {var_s}, {pt_s})"
        if op_tag == "integral" and args:
            lam = args[0]
            var_s, body_s = "x", ""
            if localname(lam.tag) == "lambda" and len(lam) >= 2:
                var_s = _parse_xmcd_ml_node(lam[0], colliding_subs).strip() or "x"
                body_s = _parse_xmcd_ml_node(lam[1], colliding_subs).strip()
            else:
                body_s = _parse_xmcd_ml_node(lam, colliding_subs).strip()
            lo_s, hi_s = "", ""
            pos_bounds: list[str] = []
            for extra in args[1:]:
                et = localname(extra.tag)
                if et == "lowerBound" and len(extra):
                    lo_s = _parse_xmcd_ml_node(extra[0], colliding_subs).strip()
                elif et == "upperBound" and len(extra):
                    hi_s = _parse_xmcd_ml_node(extra[0], colliding_subs).strip()
                elif et == "bounds" and len(extra) >= 2:
                    lo_s = _parse_xmcd_ml_node(extra[0], colliding_subs).strip()
                    hi_s = _parse_xmcd_ml_node(extra[1], colliding_subs).strip()
                else:
                    pos_bounds.append(_parse_xmcd_ml_node(extra, colliding_subs).strip())
            if not lo_s and not hi_s and len(pos_bounds) >= 2:
                lo_s, hi_s = pos_bounds[0], pos_bounds[1]
            if lo_s and hi_s:
                return f"integrate({body_s}, {var_s}, {lo_s}, {hi_s})"
            return f"integrate({body_s}, {var_s})"
        if op_tag == "id":
            raw_op_txt = "".join(op_el.itertext()).strip()
            fixity = (el.get("fixity") or "").lower()
            arg_list: list[str] = []
            for a in args:
                if localname(a.tag) == "sequence":
                    arg_list.extend(_parse_xmcd_ml_node(sub, colliding_subs) for sub in a)
                else:
                    arg_list.append(_parse_xmcd_ml_node(a, colliding_subs))
            if raw_op_txt in ("°C", "℃") and len(arg_list) == 1:
                return f"((({arg_list[0]}) + 273.15) * K)"
            if raw_op_txt in ("°F", "℉") and len(arg_list) == 1:
                return f"((((({arg_list[0]}) - 32) * 5 / 9) + 273.15) * K)"
            if raw_op_txt in ("*", "+", "-", "/") and len(arg_list) == 2:
                return f"(({arg_list[0]}) {raw_op_txt} ({arg_list[1]}))"
            fn_name = _extract_id_xmcd(op_el, colliding_subs)
            return f"{fn_name}({', '.join(arg_list)})"
        if op_tag == "apply":
            arg_list = []
            for a in args:
                if localname(a.tag) == "sequence":
                    arg_list.extend(_parse_xmcd_ml_node(sub, colliding_subs) for sub in a)
                else:
                    arg_list.append(_parse_xmcd_ml_node(a, colliding_subs))
            # Mathcad 15 encodes `cos^2(x)` as `apply(apply(pow, cos, 2), x)` and `tan^-1(x)` as `atan(x)`
            if len(op_el) == 3 and localname(op_el[0].tag) == "pow":
                base_fn = _parse_xmcd_ml_node(op_el[1], colliding_subs).strip()
                exp_s = _parse_xmcd_ml_node(op_el[2], colliding_subs).strip()
                if base_fn and exp_s:
                    _inv_trig = {
                        "sin": "asin", "cos": "acos", "tan": "atan", "cot": "acot",
                        "sinh": "asinh", "cosh": "acosh", "tanh": "atanh",
                    }
                    if exp_s in ("-1", "-(1)", "(-1)") and base_fn in _inv_trig:
                        return f"{_inv_trig[base_fn]}({', '.join(arg_list)})"
                    return f"(({base_fn}({', '.join(arg_list)}))**({exp_s}))"
            fn_expr = _parse_xmcd_ml_node(op_el, colliding_subs)
            return f"({fn_expr})({', '.join(arg_list)})"
        rendered = ", ".join(_parse_xmcd_ml_node(a, colliding_subs) for a in args)
        return f"{op_tag}({rendered})"

    if tag == "sequence":
        return ", ".join(_parse_xmcd_ml_node(ch, colliding_subs) for ch in el)

    if tag in ("tryCatch", "tryOnError", "onError", "try") and len(el) >= 2:
        try_s = _parse_xmcd_ml_node(el[0], colliding_subs).strip()
        catch_s = _parse_xmcd_ml_node(el[1], colliding_subs).strip()
        if try_s and catch_s:
            return f"on_error(({try_s}), ({catch_s}))"
        return try_s or catch_s

    parts = [_parse_xmcd_ml_node(ch, colliding_subs) for ch in el]
    return " ".join(p for p in parts if p)


def _parse_xmcd_program(
    prog_el: etree._Element,
    colliding_subs: set[str] | None = None,
    indent: int = 0,
) -> list[str]:
    """Translate a Mathcad 15 `<ml:program>` node into OpenMath program lines."""
    lines: list[str] = []

    def _emit_body(body_el: etree._Element, body_indent: int) -> None:
        btag = localname(body_el.tag)
        if btag == "program":
            lines.extend(_parse_xmcd_program(body_el, colliding_subs, body_indent))
        elif btag in ("then", "else", "otherwise", "body"):
            for sub in body_el:
                _emit_body(sub, body_indent)
        elif btag in ("if", "ifThen", "ifOtherwise", "for", "while", "localDefine", "return", "tryCatch", "tryOnError", "onError", "try", "break", "continue"):
            lines.extend(_stmt(body_el, body_indent))
        else:
            s = _parse_xmcd_ml_node(body_el, colliding_subs).strip()
            if s:
                lines.append(f"{' ' * body_indent}{s}")

    def _stmt(stmt: etree._Element, cur_indent: int) -> list[str]:
        sub_lines: list[str] = []
        spad = " " * cur_indent
        tag = localname(stmt.tag)
        ch = list(stmt)
        if tag == "program":
            return _parse_xmcd_program(stmt, colliding_subs, cur_indent)
        if tag == "localDefine" and len(ch) >= 2:
            sub_lines.append(
                f"{spad}{_parse_xmcd_ml_node(ch[0], colliding_subs)} ← {_parse_xmcd_ml_node(ch[1], colliding_subs)}"
            )
        elif tag == "return" and ch:
            sub_lines.append(f"{spad}return {_parse_xmcd_ml_node(ch[0], colliding_subs)}")
        elif tag in ("break", "continue"):
            sub_lines.append(f"{spad}{tag}")
        elif tag in ("if", "ifThen", "ifOtherwise") and len(ch) >= 2:
            tags_in = [localname(c.tag) for c in ch]
            has_else = any(t.lower() in ("else", "otherwise") for t in tags_in)
            if "test" in tags_in or "then" in tags_in:
                for c in ch:
                    ct = localname(c.tag)
                    if ct == "test":
                        cond = _parse_xmcd_ml_node(c[0], colliding_subs).strip() if len(c) else ""
                        sub_lines.append(f"{spad}if {cond}")
                    elif ct == "then":
                        before = len(lines)
                        _emit_body(c, cur_indent + 4)
                        sub_lines.extend(lines[before:])
                        del lines[before:]
                    elif ct.lower() in ("elseif", "alsoif"):
                        kw = "elif" if (ct.lower() == "elseif" or has_else) else "if"
                        ec_s = ""
                        then_els: list[etree._Element] = []
                        for sc in c:
                            sct = localname(sc.tag)
                            if sct == "test":
                                ec_s = _parse_xmcd_ml_node(sc[0], colliding_subs).strip() if len(sc) else ""
                            elif sct == "then":
                                then_els.append(sc)
                        if not ec_s and len(c) >= 2:
                            ec_s = _parse_xmcd_ml_node(c[0], colliding_subs).strip()
                            then_els = [c[1]]
                        sub_lines.append(f"{spad}{kw} {ec_s}")
                        for te in then_els:
                            before = len(lines)
                            _emit_body(te, cur_indent + 4)
                            sub_lines.extend(lines[before:])
                            del lines[before:]
                    elif ct in ("else", "otherwise"):
                        sub_lines.append(f"{spad}else")
                        before = len(lines)
                        _emit_body(c, cur_indent + 4)
                        sub_lines.extend(lines[before:])
                        del lines[before:]
            else:
                sub_lines.append(f"{spad}if {_parse_xmcd_ml_node(ch[0], colliding_subs)}")
                before = len(lines)
                _emit_body(ch[1], cur_indent + 4)
                sub_lines.extend(lines[before:])
                del lines[before:]
                for extra in ch[2:]:
                    et = localname(extra.tag).lower()
                    if et in ("else", "otherwise"):
                        sub_lines.append(f"{spad}else")
                        before = len(lines)
                        _emit_body(extra, cur_indent + 4)
                        sub_lines.extend(lines[before:])
                        del lines[before:]
                    elif et in ("elseif", "alsoif") and len(extra) >= 2:
                        kw = "elif" if (et == "elseif" or has_else) else "if"
                        sub_lines.append(f"{spad}{kw} {_parse_xmcd_ml_node(extra[0], colliding_subs)}")
                        before = len(lines)
                        _emit_body(extra[1], cur_indent + 4)
                        sub_lines.extend(lines[before:])
                        del lines[before:]
        elif tag in ("otherwise", "else") and ch:
            sub_lines.append(f"{spad}else")
            before = len(lines)
            _emit_body(ch[0], cur_indent + 4)
            sub_lines.extend(lines[before:])
            del lines[before:]
        elif tag == "for" and len(ch) >= 3:
            sub_lines.append(
                f"{spad}for {_parse_xmcd_ml_node(ch[0], colliding_subs)} in {_parse_xmcd_ml_node(ch[1], colliding_subs)}"
            )
            before = len(lines)
            _emit_body(ch[2], cur_indent + 4)
            sub_lines.extend(lines[before:])
            del lines[before:]
        elif tag == "while" and len(ch) >= 2:
            sub_lines.append(f"{spad}while {_parse_xmcd_ml_node(ch[0], colliding_subs)}")
            before = len(lines)
            _emit_body(ch[1], cur_indent + 4)
            sub_lines.extend(lines[before:])
            del lines[before:]
        elif tag in ("tryCatch", "tryOnError", "onError", "try") and len(ch) >= 2:
            sub_lines.append(f"{spad}try")
            before = len(lines)
            _emit_body(ch[0], cur_indent + 4)
            sub_lines.extend(lines[before:])
            del lines[before:]
            sub_lines.append(f"{spad}on error")
            before = len(lines)
            _emit_body(ch[1], cur_indent + 4)
            sub_lines.extend(lines[before:])
            del lines[before:]
        else:
            s = _parse_xmcd_ml_node(stmt, colliding_subs).strip()
            if s:
                sub_lines.append(f"{spad}{s}")
        return sub_lines

    if localname(prog_el.tag) != "program":
        return _stmt(prog_el, indent)
    for st in prog_el:
        lines.extend(_stmt(st, indent))
    return lines


def _iter_xmcd_regions(
    container: etree._Element,
    y_offset: float = 0.0,
    y_scale: float = 1.0,
) -> list[tuple[etree._Element, float]]:
    """Flatten `<region>` elements including those nested inside `<area>` sections.

    In Mathcad 15 XML, expanded areas (`is-collapsed="false"`) store absolute `top`
    coordinates on child regions, whereas collapsed areas (`is-collapsed="true"`)
    store area-local coordinates relative to the collapsed bar. Compressing collapsed
    children into `[parent_top, parent_top + 1)` preserves their internal order strictly
    at the area's document position without colliding with regions below the area.
    """
    out: list[tuple[etree._Element, float]] = []

    def _descend_area(area_el: etree._Element, anchor_top: float) -> None:
        inner_regs = area_el.xpath("./*[local-name()='regions']")
        target = inner_regs[0] if inner_regs else area_el
        collapsed = (area_el.get("is-collapsed") or "").strip().lower() == "true"
        if collapsed:
            # Map local coordinates strictly into [anchor_top, anchor_top + 5) preserving row order
            out.extend(_iter_xmcd_regions(target, anchor_top, y_scale * 1e-3))
        else:
            # Expanded area: check if children use absolute or relative coordinates
            child_tops: list[float] = []
            for ch in target:
                if isinstance(ch.tag, str) and localname(ch.tag) == "region":
                    try:
                        child_tops.append(float(ch.get("top") or 0.0))
                    except ValueError:
                        pass
            if child_tops and min(child_tops) >= max(0.0, anchor_top - 60.0):
                out.extend(_iter_xmcd_regions(target, 0.0, y_scale))
            else:
                out.extend(_iter_xmcd_regions(target, anchor_top, y_scale * 1e-3))

    for child in container:
        if not isinstance(child.tag, str):
            continue
        ct = localname(child.tag)
        if ct in ("area", "confidentialArea"):
            _descend_area(child, y_offset)
            continue
        if ct != "region":
            continue
        try:
            top_pt = float(child.get("top") or 0.0)
        except ValueError:
            top_pt = 0.0
        eff_top = y_offset + top_pt * y_scale
        area_els = child.xpath("./*[local-name()='area' or local-name()='confidentialArea']")
        if area_els:
            _descend_area(area_els[0], eff_top)
            continue
        out.append((child, eff_top))
        # Extract Mathcad 15 math regions embedded inline inside text paragraphs (`<text><p><region><math>`)
        text_els = child.xpath("./*[local-name()='text']")
        if text_els:
            inline_regs = text_els[0].xpath(".//*[local-name()='region'][./*[local-name()='math']]")
            for k_in, ireg in enumerate(inline_regs):
                itop_raw = ireg.get("top")
                if itop_raw is not None:
                    try:
                        itop_pt = float(itop_raw)
                        if itop_pt >= top_pt - 5.0:
                            out.append((ireg, y_offset + itop_pt * y_scale))
                            continue
                    except ValueError:
                        pass
                out.append((ireg, eff_top + (k_in + 1) * 1e-4 * y_scale))
    def _sort_key(pair: tuple[etree._Element, float]) -> tuple[float, float]:
        el_s, eff_top = pair
        try:
            left_s = float(el_s.get("left") or 0.0)
        except ValueError:
            left_s = 0.0
        # For unscaled top-level regions, use Mathcad 15 `align-y` baseline to break ties on the same row.
        if y_scale == 1.0:
            ay_raw = el_s.get("align-y")
            if ay_raw:
                try:
                    ay = float(ay_raw)
                    return (round((eff_top - float(el_s.get("top") or 0.0) + ay) / 3.0) * 3.0, left_s)
                except ValueError:
                    pass
        return (eff_top, left_s)

    out.sort(key=_sort_key)
    return out


def _extract_text_region(text_el: etree._Element) -> tuple[str, str]:
    """Return `(plain_text, text_style)` from a Mathcad 15 `<text>` element."""
    p_els = text_el.xpath("./*[local-name()='p']")
    lines: list[str] = []
    style_name = "body"
    for p_el in p_els:
        st = (p_el.get("style") or "").lower()
        if "title" in st:
            style_name = "title"
        elif "heading" in st and style_name == "body":
            style_name = "heading"
        txt = "".join(p_el.itertext()).replace("\xa0", " ").strip()
        if txt:
            lines.append(txt)
    if not lines:
        raw = "".join(text_el.itertext()).replace("\xa0", " ").strip()
        return raw, style_name
    return "\n".join(lines), style_name


def _extract_target_list(expr_core: str) -> tuple[str, list[str]]:
    """Return `(mode, targets)` for a `Find/Minimize/Maximize/Minerr/Odesolve/Pdesolve(...)` call."""
    low = expr_core.lower()
    mode = "find"
    if "odesolve" in low:
        mode = "odesolve"
    elif "pdesolve" in low:
        mode = "pdesolve"
    elif "minimize" in low:
        mode = "minimize"
    elif "maximize" in low:
        mode = "maximize"
    elif "minerr" in low:
        mode = "minerr"
    m = re.search(
        r"(?:find|minimize|maximize|minerr|odesolve|pdesolve)\s*\((.+)\)\s*$",
        expr_core,
        re.IGNORECASE,
    )
    if not m:
        return mode, []
    raw_args = m.group(1).strip()
    t_list: list[str] = []
    depth = 0
    buf: list[str] = []
    for ch in raw_args:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            tok = "".join(buf).strip()
            if tok:
                t_list.append(tok)
            buf = []
        else:
            buf.append(ch)
    if buf:
        tok = "".join(buf).strip()
        if tok:
            t_list.append(tok)
    cleaned: list[str] = []
    for tok in t_list:
        um = re.match(r'^__om_unit__\("([^"]+)"\)$', tok)
        cleaned.append(um.group(1) if um else tok)
    return mode, cleaned


def _collapse_given_solve_blocks(regions: list[Region]) -> list[Region]:
    """Fold flat Mathcad 15 `Given ... constraints ... Find/Minimize/Maximize(...)` sequences."""
    out: list[Region] = []
    # Track most recent scalar/expression assignment before a solve block for initial guesses
    prior_defs: dict[str, str] = {}
    i = 0
    n = len(regions)
    while i < n:
        r = regions[i]
        expr_clean = (r.expression or "").strip()
        if r.kind == "math" and expr_clean.lower() == "given":
            # Scan forward until the terminating Find/Minimize/Maximize/Minerr region
            j = i + 1
            constraints: list[str] = []
            passthrough_defs: list[Region] = []
            solver_region: Region | None = None
            while j < n:
                cand = regions[j]
                if cand.kind in ("text", "plot"):
                    j += 1
                    continue
                if cand.kind != "math":
                    break
                ce = (cand.expression or "").strip()
                ce_core = ce.split("->", 1)[0].strip() if "->" in ce else ce
                if _SOLVE_CALL_RE.search(ce_core):
                    solver_region = cand
                    break
                if ":=" in ce_core and not any(op in ce_core.split(":=", 1)[1] for op in ("==", "<=", ">=", "<", ">")):
                    # Ordinary definition placed alongside Given (e.g. V1 := 50) — keep it in the sheet!
                    passthrough_defs.append(cand)
                    lhs_p, rhs_p = ce_core.split(":=", 1)
                    lhs_p = lhs_p.strip()
                    rhs_p = rhs_p.strip()
                    if re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", lhs_p) and rhs_p:
                        prior_defs[lhs_p] = rhs_p
                elif any(op in ce_core for op in ("==", "<=", ">=", "<", ">", "!=")):
                    constraints.append(ce_core.replace("==", "="))
                j += 1
            if solver_region is not None:
                out.extend(passthrough_defs)
                se = (solver_region.expression or "").strip()
                se_core = se.split("->", 1)[0].strip() if "->" in se else se
                mode, targets = _extract_target_list(se_core)
                solve_alias: str | None = None
                solve_op = "eval"
                func_name = ""
                func_params: list[str] = []
                if ":=" in se_core:
                    solve_op = "define"
                    lhs_s = se_core.split(":=", 1)[0].strip()
                    fm = re.match(r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\(([^)]+)\)$", lhs_s)
                    if fm:
                        func_name = fm.group(1)
                        func_params = [p.strip() for p in fm.group(2).split(",") if p.strip()]
                    elif re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", lhs_s):
                        solve_alias = lhs_s
                target_units: dict[str, str] = {}
                if solver_region.result_unit and len(targets) == 1:
                    target_units[targets[0]] = solver_region.result_unit
                guesses: dict[str, str] = {}
                if mode not in ("odesolve", "pdesolve"):
                    guess_cands = targets[1:] if (mode in ("minimize", "maximize") and len(targets) >= 2) else targets
                    for t_name in guess_cands:
                        if re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", t_name):
                            guesses[t_name] = prior_defs.get(t_name, "1")
                out.append(
                    Region(
                        id=solver_region.id,
                        kind="solve",
                        page=solver_region.page,
                        x=solver_region.x,
                        y=solver_region.y,
                        width=max(r.width, solver_region.width),
                        operator=solve_op,  # type: ignore[arg-type]
                        alias=solve_alias,
                        solve_mode=mode,  # type: ignore[arg-type]
                        solve_target=solve_alias or "",
                        solve_func_name=func_name,
                        solve_func_params=func_params,
                        guesses=guesses,
                        constraints=constraints,
                        targets=targets,
                        target_units=target_units,
                        result=solver_region.result,
                    )
                )
                i = j + 1
                continue
        if r.kind == "math" and r.operator in ("define", "define_eval", "global_define") and ":=" in expr_clean:
            lhs_p, rhs_p = expr_clean.split(":=", 1)
            lhs_p = lhs_p.strip()
            rhs_p = rhs_p.split("->", 1)[0].strip()
            if re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", lhs_p) and rhs_p:
                prior_defs[lhs_p] = rhs_p
        out.append(r)
        i += 1
    return out


def parse_xmcd_xml(data: bytes | str, *, title: str = "Mathcad 15 Sheet", source_file: str = "") -> Worksheet:
    """Parse Mathcad 12/13/14/15 `.xmcd` XML content into a `Worksheet`."""
    raw_bytes = data.encode("utf-8") if isinstance(data, str) else data
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        recover=True,
        huge_tree=False,
    )
    root = etree.fromstring(raw_bytes, parser=parser)
    if root is None or localname(root.tag).lower() != "worksheet":
        raise ValueError("Invalid Mathcad 15 .xmcd XML: missing <worksheet> root element")

    # Metadata
    doc_title = title
    author = ""
    ud = root.xpath("./*[local-name()='metadata']/*[local-name()='userData']")
    if ud:
        tl = ud[0].xpath("./*[local-name()='title']")
        if tl and tl[0].text and tl[0].text.strip():
            doc_title = tl[0].text.strip()
        au = ud[0].xpath("./*[local-name()='author']")
        if au and au[0].text and au[0].text.strip():
            author = au[0].text.strip()

    # Settings
    page_settings = PageSettings()
    unit_system = "si"
    page_height_pt = _A4_HEIGHT_PT
    calc = root.xpath("./*[local-name()='settings']/*[local-name()='calculation']")
    if calc:
        biv = calc[0].xpath("./*[local-name()='builtInVariables']")
        if biv and biv[0].get("array-origin"):
            try:
                page_settings.origin = int(biv[0].get("array-origin") or "0")
            except ValueError:
                pass
        cus = calc[0].xpath(".//*[local-name()='currentUnitSystem']")
        if cus and cus[0].get("name"):
            unit_system = (cus[0].get("name") or "si").strip().lower()

    pres = root.xpath("./*[local-name()='settings']/*[local-name()='presentation']")
    if pres:
        pm = pres[0].xpath(".//*[local-name()='pageModel']")
        if pm:
            orient = (pm[0].get("orientation") or "portrait").lower()
            page_settings.orientation = "landscape" if orient == "landscape" else "portrait"
            if pm[0].get("paper-code", "").lower() == "letter":
                page_settings.paper_size = "Letter"
                page_height_pt = _LETTER_HEIGHT_PT
        gen = pres[0].xpath(".//*[local-name()='general']")
        if gen and gen[0].get("precision"):
            try:
                page_settings.precision = int(gen[0].get("precision") or "4")
            except ValueError:
                pass

    # Collect user-defined variable / function parameter names so built-in Mathcad 15
    # constants without `labels="CONSTANT"` (e.g. `c`, `ε0`) are only mapped when undefined.
    user_defined_names: set[str] = set()
    for def_el in root.xpath(".//*[local-name()='define' or local-name()='globalDefine']"):
        if not len(def_el):
            continue
        lhs_el = def_el[0]
        lt = localname(lhs_el.tag)
        if lt == "id":
            nm = (lhs_el.text or "").strip()
            sa = (lhs_el.get("subscript") or "").strip()
            full = f"{nm}_{sa}" if sa else nm
            if full:
                user_defined_names.add(_sanitize_var_name(full))
        elif lt == "function" and len(lhs_el):
            fn_el = lhs_el[0]
            if localname(fn_el.tag) == "id":
                nm = (fn_el.text or "").strip()
                sa = (fn_el.get("subscript") or "").strip()
                full = f"{nm}_{sa}" if sa else nm
                if full:
                    user_defined_names.add(_sanitize_var_name(full))

    # Detect subscript collisions (`M0` vs `M subscript="0"`)
    plain_ids: set[str] = set()
    sub_ids: set[str] = set()
    for id_el in root.xpath(".//*[local-name()='id']"):
        if (id_el.get("labels") or "").upper() in ("UNIT", "CONSTANT"):
            continue
        base_txt = (id_el.text or "").strip()
        sub_attr = (id_el.get("subscript") or "").strip()
        if not base_txt:
            continue
        if sub_attr:
            sub_ids.add(_sanitize_var_name(f"{base_txt}_{sub_attr}"))
        else:
            plain_ids.add(_sanitize_var_name(base_txt))
    colliding_subs = plain_ids & sub_ids

    regions: list[Region] = []
    regs_containers = root.xpath("./*[local-name()='regions']")
    region_els = _iter_xmcd_regions(regs_containers[0]) if regs_containers else []

    for idx, (reg_el, top_pt) in enumerate(region_els):
        rid_attr = reg_el.get("region-id") or str(idx)
        try:
            left_pt = float(reg_el.get("left") or 0.0)
        except ValueError:
            left_pt = 0.0
        try:
            width_pt = float(reg_el.get("width") or 360.0)
        except ValueError:
            width_pt = 360.0

        # Use Mathcad 15 `align-y` baseline only for top-level (unscaled) regions;
        # collapsed area children already have compressed monotonic `top_pt`.
        eff_y_pt = top_pt
        ay_raw = reg_el.get("align-y")
        if ay_raw:
            try:
                raw_top_attr = float(reg_el.get("top") or 0.0)
                if abs(top_pt - raw_top_attr) < 1e-3:
                    eff_y_pt = float(ay_raw)
            except ValueError:
                pass
        # Clamp negative Mathcad 15 coordinates (which would wrap via modulo to page bottom)
        safe_top_pt = max(0.0, eff_y_pt)
        page_num = max(1, int(safe_top_pt // page_height_pt) + 1)
        y_mm = round((safe_top_pt % page_height_pt) * _PT_TO_MM, 5)
        x_mm = round(left_pt * _PT_TO_MM, 2)
        w_mm = round(max(30.0, min(width_pt * _PT_TO_MM, 185.0)), 2)

        # Text region
        text_els = reg_el.xpath("./*[local-name()='text']")
        if text_els:
            txt, t_style = _extract_text_region(text_els[0])
            if txt:
                if idx == 0 and len(txt) < 100 and t_style == "body":
                    t_style = "heading"
                regions.append(
                    Region(
                        id=f"x{rid_attr}",
                        kind="text",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=w_mm,
                        text=txt,
                        text_style=t_style,  # type: ignore[arg-type]
                    )
                )
            continue

        # Plot region
        plot_els = reg_el.xpath("./*[local-name()='plot']")
        if plot_els:
            p_el = plot_els[0]
            exprs: list[str] = []
            for trace_el in p_el.xpath(".//*[local-name()='yAxis']/*[local-name()='traces']/*[local-name()='trace']"):
                val_els = trace_el.xpath("./*[local-name()='value']/*")
                if val_els:
                    s = _parse_xmcd_ml_node(val_els[0], colliding_subs).strip()
                    if s:
                        exprs.append(s)
            if not exprs:
                for eq in p_el.xpath(".//*[local-name()='plotEquation']/*"):
                    s = _parse_xmcd_ml_node(eq, colliding_subs).strip()
                    if s:
                        exprs.append(s)
            regions.append(
                Region(
                    id=f"x{rid_attr}",
                    kind="plot",
                    page=page_num,
                    x=x_mm,
                    y=y_mm,
                    width=max(w_mm, 120.0),
                    plot_title="XY Plot",
                    plot_exprs=(exprs[:4] or ["x"]),
                    plot_var="x",
                )
            )
            continue

        # Math region
        math_els = reg_el.xpath("./*[local-name()='math']")
        if not math_els:
            continue
        m_el = math_els[0]
        m_children = [
            ch
            for ch in m_el
            if localname(ch.tag) not in ("result", "resultFormat", "provenance", "display")
        ]
        # Unwrap <p:provenance> / <ml:provenance> if the entire math element is wrapped
        if not m_children:
            prov = m_el.xpath("./*[local-name()='provenance']")
            if prov:
                unwrapped = _unwrap_provenance(prov[0])
                if unwrapped is not None:
                    m_children = [unwrapped]
        if not m_children:
            continue

        if (m_el.get("disable-calc") or "").strip().lower() in ("true", "1"):
            d_txt = _parse_xmcd_ml_node(m_children[0], colliding_subs).strip()
            if d_txt:
                regions.append(
                    Region(
                        id=f"x{rid_attr}",
                        kind="text",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=w_mm,
                        text=d_txt,
                        text_style="note",
                    )
                )
            continue

        root_expr_el = m_children[0]
        root_tag = localname(root_expr_el.tag)
        if root_tag == "provenance":
            unwrapped = _unwrap_provenance(root_expr_el)
            if unwrapped is None:
                continue
            root_expr_el = unwrapped
            root_tag = localname(root_expr_el.tag)

        # Embedded cached result (may live inside <ml:eval>/<ml:result> or directly under <math>)
        cached_res: EvalResult | None = None
        res_nodes = root_expr_el.xpath(".//*[local-name()='result']")
        if not res_nodes:
            res_nodes = m_el.xpath("./*[local-name()='result']")
        if res_nodes:
            parsed_r = _extract_result_node(res_nodes[0])
            if parsed_r is not None:
                cached_res = EvalResult(ok=True, display_value=parsed_r[0], unit=parsed_r[1])

        unit_override = _extract_xmcd_unit_override(m_el)

        # Native <ml:program> inside <ml:define>
        if root_tag == "define" and len(root_expr_el) >= 2:
            rhs_node = root_expr_el[1]
            rhs_tag = localname(rhs_node.tag)
            if rhs_tag == "eval":
                ev_kids = [ch for ch in rhs_node if localname(ch.tag) not in ("result", "unitOverride")]
                inner_rhs = ev_kids[0] if ev_kids else rhs_node
            else:
                inner_rhs = rhs_node
            inner_tag = localname(inner_rhs.tag)
            target_preview = _parse_xmcd_ml_node(root_expr_el[0], colliding_subs).strip()
            prog_node = None
            if inner_tag == "program":
                prog_node = inner_rhs
            elif (
                inner_tag in ("if", "for", "while")
                and "[" not in target_preview
                and inner_rhs.xpath(".//*[local-name()='program' or local-name()='localDefine']")
            ):
                prog_node = inner_rhs
            if prog_node is not None:
                prog_lines = _parse_xmcd_program(prog_node, colliding_subs)
                regions.append(
                    Region(
                        id=f"x{rid_attr}",
                        kind="program",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=w_mm,
                        program_lang="mathcad",
                        program_target=target_preview,
                        program_code="\n".join(prog_lines),
                        program_result_unit=unit_override,
                        result=cached_res,
                    )
                )
                continue

        expr_str = _parse_xmcd_ml_node(root_expr_el, colliding_subs).strip()
        if not expr_str:
            continue

        operator = "eval"
        if root_tag == "globalDefine":
            operator = "global_define"
        elif root_tag == "define":
            has_eval = bool(root_expr_el.xpath("./*[local-name()='eval']"))
            operator = "define_eval" if has_eval else "define"
        elif root_tag == "symEval":
            operator = "symbolic"
        elif root_tag == "eval":
            operator = "eval"

        regions.append(
            Region(
                id=f"x{rid_attr}",
                kind="math",
                show_substitution=False,
                page=page_num,
                x=x_mm,
                y=y_mm,
                width=w_mm,
                expression=expr_str,
                latex=expr_to_latex(expr_str),
                operator=operator,  # type: ignore[arg-type]
                result_unit=unit_override,
                result=cached_res,
            )
        )

    regions = _collapse_given_solve_blocks(regions)

    # Record Mathcad 15 <confidentialArea> metadata and represent locked/encrypted areas cleanly
    confidential_areas: list[dict[str, Any]] = []
    conf_nodes = root.xpath(".//*[local-name()='confidentialArea']")
    for c_idx, ca in enumerate(conf_nodes):
        ca_name = (ca.get("name") or ca.get("label") or f"Защищённая область {c_idx + 1}").strip()
        is_locked_attr = (ca.get("is-locked") or ca.get("locked") or "").strip().lower() in ("true", "1")
        has_open_regions = bool(ca.xpath(".//*[local-name()='region'][./*[local-name()='math']]"))
        is_encrypted = is_locked_attr or not has_open_regions
        confidential_areas.append(
            {
                "name": ca_name,
                "locked": is_encrypted,
                "has_open_regions": has_open_regions,
            }
        )
        if is_encrypted:
            parent_reg = ca.getparent()
            top_pt = 0.0
            left_pt = 20.0
            if parent_reg is not None and localname(parent_reg.tag) == "region":
                try:
                    top_pt = float(parent_reg.get("top") or 0.0)
                    left_pt = float(parent_reg.get("left") or 20.0)
                except ValueError:
                    pass
            top_mm = top_pt * _PT_TO_MM
            p_num = max(1, int(top_mm // 265.0) + 1)
            y_on_page = max(10.0, top_mm - (p_num - 1) * 265.0)
            regions.append(
                Region(
                    id=f"xconf_{c_idx}",
                    kind="area",
                    page=p_num,
                    x=max(10.0, left_pt * _PT_TO_MM),
                    y=round(y_on_page, 2),
                    width=165.0,
                    area_title=ca_name,
                    area_collapsed=True,
                    area_hide_on_export=True,
                    area_locked=True,
                )
            )

    # Remap bare Mathcad 15 physical constants (`c`, `ε0`, `g`) only if never user-defined in the sheet.
    # In Mathcad 15, bare `g` is standard gravity (9.80665 m/s^2), whereas gram is `gm` or labels="UNIT".
    const_fallback: dict[str, str] = {}
    if "c" not in user_defined_names:
        const_fallback["c"] = "c_0"
    if "ε0" not in user_defined_names:
        const_fallback["ε0"] = "eps_0"
    if "g" not in user_defined_names:
        const_fallback["g"] = "g_0"
    if "in_v" not in user_defined_names:
        const_fallback["in_v"] = "inch"
    if const_fallback:
        for reg in regions:
            if reg.kind == "math" and reg.expression:
                expr_new = reg.expression
                for src_c, dst_c in const_fallback.items():
                    expr_new = re.sub(rf'(?<![\w."]){re.escape(src_c)}(?![\w("])', dst_c, expr_new)
                if expr_new != reg.expression:
                    reg.expression = expr_new
                    reg.latex = expr_to_latex(expr_new)
            elif reg.kind == "program" and reg.program_code:
                code_new = reg.program_code
                for src_c, dst_c in const_fallback.items():
                    code_new = re.sub(rf'(?<![\w."]){re.escape(src_c)}(?![\w("])', dst_c, code_new)
                reg.program_code = code_new

    meta_dict: dict[str, Any] = {
        "source_format": "xmcd",
        "source_file": source_file,
        "unit_system": unit_system,
    }
    if confidential_areas:
        meta_dict["confidential_areas"] = confidential_areas

    return Worksheet(
        title=doc_title,
        author=author,
        page_settings=page_settings,
        regions=regions,
        metadata=meta_dict,
    )


def read_xmcd(path: str | pathlib.Path) -> Worksheet:
    """Read a Mathcad 12/13/14/15 `.xmcd` XML file into a `Worksheet`."""
    p = pathlib.Path(path).resolve()
    return parse_xmcd_xml(p.read_bytes(), title=p.stem, source_file=p.name)


def read_xmcd_with_cached_results(path: str | pathlib.Path) -> tuple[Worksheet, dict[str, tuple[str, str]]]:
    """Read an `.xmcd` file and return `(worksheet, {region_id: (cached_value, cached_unit)})`."""
    ws = read_xmcd(path)
    cached: dict[str, tuple[str, str]] = {}
    for r in ws.regions:
        if r.result is not None and r.result.display_value:
            cached[r.id] = (r.result.display_value, r.result.unit or "")
    return ws, cached


def inspect_xmcd(path: str | pathlib.Path) -> dict[str, Any]:
    """Inspect a Mathcad 15 `.xmcd` file and return structured metadata and region summary."""
    p = pathlib.Path(path).resolve()
    ws = read_xmcd(p)
    return {
        "file": p.name,
        "size_bytes": p.stat().st_size,
        "format": "xmcd",
        "title": ws.title,
        "author": ws.author,
        "origin": ws.page_settings.origin,
        "unit_system": ws.metadata.get("unit_system", "si"),
        "regions_count": len(ws.regions),
        "math_count": sum(1 for r in ws.regions if r.kind == "math"),
        "program_count": sum(1 for r in ws.regions if r.kind == "program"),
        "solve_count": sum(1 for r in ws.regions if r.kind == "solve"),
        "text_count": sum(1 for r in ws.regions if r.kind == "text"),
        "cached_results_count": sum(1 for r in ws.regions if r.result and r.result.display_value),
        "math_expressions": [r.expression for r in ws.regions if r.kind == "math"],
        "text_snippets": [r.text[:140] for r in ws.regions if r.kind == "text" and r.text],
    }

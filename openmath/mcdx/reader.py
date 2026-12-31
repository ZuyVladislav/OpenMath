"""PTC Mathcad Prime (.mcdx) OPC/XML reader and inspector.

Parses real PTC Mathcad Prime `.mcdx` archives (ZIP + `worksheet.xml`, `result.xml`,
`integration.xml`, `presentation.xml`, `XamlPackage` text regions) into live OpenMath
`Worksheet` models without requiring PTC Mathcad to be installed.
"""

from __future__ import annotations

import base64
import io
import json
import keyword
import pathlib
import re
import zipfile
from typing import Any

from lxml import etree

from openmath.engine.excel_io import read_xlsx_rows
from openmath.engine.latex_parser import expr_to_latex
from openmath.mcdx.namespaces import A4_HEIGHT_PX, PX_PER_MM, localname
from openmath.models import EvalResult, PageSettings, Region, Worksheet

_SAFE_XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)


def _parse_scriptable_control_rl(rl_b64: str) -> str:
    """Decode Mathcad Prime 10+ ScriptableControl `RL` base64 S-expression into an expression.

    Handles scalar `(number 3.14:0x...)` and column/rectangular matrix
    `(op_matrix:0x... (unboxed R) (unboxed C) (list (number ...) ...))` control values.
    """
    try:
        raw = base64.b64decode(rl_b64).decode("utf-8", errors="ignore").strip()
    except Exception:
        return ""
    if not raw:
        return ""

    # Matrix form: (op_matrix... (unboxed R) (unboxed C) (list (number v1...) ...))
    m_mat = re.search(r"\(op_matrix\b[^()]*\(unboxed\s+(\d+)\)\s*\(unboxed\s+(\d+)\)\s*\(list\s+(.*)\)\s*\)", raw, re.DOTALL)
    if m_mat:
        rows = int(m_mat.group(1))
        cols = int(m_mat.group(2))
        body = m_mat.group(3)
        nums = re.findall(r"\(number\s+([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", body)
        if nums and len(nums) == rows * cols:
            row_strs: list[str] = []
            for r_i in range(rows):
                cells = [nums[r_i * cols + c_i] for c_i in range(cols)]
                row_strs.append("[" + ", ".join(cells) + "]")
            return "matrix([" + ", ".join(row_strs) + "])"

    # Scalar form: (number v:0x...)
    m_num = re.search(r"\(number\s+([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", raw)
    if m_num:
        return m_num.group(1)

    return ""


_CONSTANT_LABEL_MAP = {
    "c": "c_0",
    "e": "e_const",
    "g": "g_0",
    "h": "h_planck",
    "ℏ": "hbar",
    "k": "k_B",
    "R": "R_gas",
    "NA": "N_A",
    "ec": "e_charge",
    "me": "m_e",
    "mp": "m_p",
    "ε0": "eps_0",
    "μ0": "mu_0",
    "G": "G_grav",
    "σ": "sigma_sb",
    "Φ0": "Phi_0",
    "γ": "euler_gamma",
    "R∞": "R_inf",
    "mu": "m_u",
    "α": "alpha_fs",
    "∞": "inf",
}


_UNIT_LABEL_NORMALIZE = {
    "in": "inch",
    "°C": "degC",
    "°F": "degF",
    "°": "deg",
    "/°F": "1/delta_degF",
    "/°C": "1/delta_degC",
    "Δ°C": "delta_degC",
    "Δ°F": "delta_degF",
    "R": "degR",
    "tonnef": "tf",
    "gm": "g",
    "BTU": "Btu",
}

_UNIT_WRAP_EXPLICIT = {
    "in", "inch", "degC", "degF", "deg", "degR", "delta_degC", "delta_degF",
    "1/delta_degF", "1/delta_degC", "tf", "g", "Btu", "pcf", "psf", "ksf",
    "plf", "klf", "kip", "ksi", "C", "A", "H", "T", "F", "S", "W", "J", "K",
    "L", "N", "V", "s", "m", "t", "R", "U", "b", "a", "λ",
}


def _sanitize_var_name(name: str) -> str:
    """Translate Mathcad identifier punctuation (., ', ;, ,) into valid Python identifier tokens."""
    if not name or name in ("%", "∞"):
        return name
    # Preserve indexed LHS expressions such as `x[i + 1]` or `M[m, n]` inside `<ml:id>`
    # by sanitizing only the base identifier while keeping index operators intact.
    if "[" in name and name.endswith("]"):
        b_idx = name.find("[")
        base_part = name[:b_idx].strip()
        idx_part = name[b_idx + 1 : -1].strip()
        if base_part and idx_part and "[" not in base_part:
            return f"{_sanitize_var_name(base_part)}[{idx_part}]"
    out = name
    out = out.replace("″", "_pp").replace("′", "_p").replace("'", "_p")
    out = out.replace("`", "_bt")
    out = out.replace(".", "_dot_")
    out = out.replace(";", "_sc_").replace(",", "_cm_")
    out = out.replace("°", "_deg_").replace("?", "_q_")
    out = out.replace("·", "_").replace("⋅", "_")
    out = out.replace("¥", "_inf")
    out = re.sub(r"\s+", "_", out)
    if out == "if":
        return "if_cond"
    if keyword.iskeyword(out) and out not in ("True", "False"):
        out = f"{out}_v"
    return out


def _normalize_unit_label(raw: str) -> str:
    s = _UNIT_LABEL_NORMALIZE.get(raw, raw)
    s = s.replace("·", "*").replace("⋅", "*").replace("×", "*")
    s = s.replace("µ", "u").replace("μ", "u").replace("Ω", "ohm")
    s = s.replace("³", "**3").replace("²", "**2").replace("⁴", "**4")
    s = s.replace("Δ°F", "delta_degF").replace("Δ°C", "delta_degC")
    s = re.sub(r"^\s*/\s*°F", "1/delta_degF", s)
    s = re.sub(r"^\s*/\s*°C", "1/delta_degC", s)
    s = re.sub(r"/\s*°F", "/delta_degF", s)
    s = re.sub(r"/\s*°C", "/delta_degC", s)
    if "/" in s or "*" in s:
        s = s.replace("°F", "delta_degF").replace("°C", "delta_degC").replace("°", "deg")
    else:
        s = s.replace("°F", "degF").replace("°C", "degC").replace("°", "deg")
    return s


_COLLIDING_SUB_IDS: set[str] = set()
_BOUND_FN_PARAMS: frozenset[str] = frozenset()


def _extract_id_raw_parts(el: etree._Element) -> tuple[str, str, bool]:
    """Return (concatenated_name, subscript_marked_name, has_subscript) for an <ml:id> element."""
    plain_parts: list[str] = []
    marked_parts: list[str] = []
    has_sub = False

    def _walk(node: etree._Element, in_sub: bool = False) -> None:
        nonlocal has_sub
        if node.text:
            plain_parts.append(node.text)
            marked_parts.append(f"__sub_{node.text}" if in_sub else node.text)
        for ch in node:
            ctag = localname(ch.tag).lower()
            child_is_sub = in_sub or ("sub" in ctag)
            if "sub" in ctag:
                has_sub = True
            _walk(ch, child_is_sub)
            if ch.tail:
                plain_parts.append(ch.tail)
                marked_parts.append(f"__sub_{ch.tail}" if in_sub else ch.tail)

    _walk(el, False)
    return "".join(plain_parts).strip(), "".join(marked_parts).strip(), has_sub


def _extract_id_text(el: etree._Element) -> str:
    """Extract identifier name from <ml:id>, preserving Mathcad subscript, UNIT, and CONSTANT label semantics."""
    plain_raw, marked_raw, has_sub = _extract_id_raw_parts(el)
    parts: list[str] = []
    if el.text:
        parts.append(el.text)
    for child in el:
        tag = localname(child.tag).lower()
        txt = "".join(child.itertext()).strip()
        if txt:
            if "sub" in tag:
                parts.append(f"_{txt}")
            else:
                parts.append(txt)
        if child.tail:
            parts.append(child.tail)
    name = "".join(parts).strip()
    lbl = (el.get("labels") or "").upper()
    if lbl == "UNIT" and name:
        u_norm = _normalize_unit_label(name)
        if (
            u_norm in _UNIT_WRAP_EXPLICIT
            or any(ch in u_norm for ch in ("/", "*", " ", "°", "-", "+"))
            or keyword.iskeyword(u_norm)
        ):
            return f'__om_unit__("{u_norm}")'
        return u_norm
    if lbl == "CONSTANT" and name in _CONSTANT_LABEL_MAP and name not in _BOUND_FN_PARAMS:
        return _CONSTANT_LABEL_MAP[name]
    if name == "∞":
        return "inf"
    if name == "%":
        return "%"
    sanitized = _sanitize_var_name(name)
    if has_sub and sanitized in _COLLIDING_SUB_IDS and marked_raw != plain_raw:
        return _sanitize_var_name(marked_raw)
    return sanitized


def _parse_ml_node(el: etree._Element | None) -> str:
    """Recursively translate a Mathcad Prime <ml:*> XML node into a canonical OpenMath expression."""
    if el is None:
        return ""
    tag = localname(el.tag)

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
        txt = _extract_id_text(el)
        if txt == "%":
            return "0.01"
        return txt
    if tag == "placeholder":
        return ""
    if tag == "parens":
        children = list(el)
        if not children:
            return "()"
        return f"({_parse_ml_node(children[0])})"
    if tag == "matrix":
        rows = int(el.get("rows", "1"))
        cols = int(el.get("cols", "1"))
        # Skip Mathcad display metadata nodes (<ml:display>, <ml:rowName>, <ml:colName>)
        cell_els = [ch for ch in el if localname(ch.tag) not in ("display", "rowName", "colName")]
        vals = [_parse_ml_node(ch) for ch in cell_els]
        # Mathcad Prime stores matrix entries in column-major order
        grid: list[list[str]] = [["" for _ in range(cols)] for _ in range(rows)]
        idx = 0
        for c in range(cols):
            for r in range(rows):
                if idx < len(vals):
                    grid[r][c] = vals[idx] or "0"
                    idx += 1
        if cols == 1:
            return "matrix([" + ", ".join(f"[{grid[r][0]}]" for r in range(rows)) + "])"
        row_strs = ["[" + ", ".join(row) + "]" for row in grid]
        return "matrix([" + ", ".join(row_strs) + "])"

    if tag == "ComboBoxControl":
        rows = int(el.get("rows", "1"))
        cols = int(el.get("cols", "1"))
        sel = int(el.get("SelectedRow", "0"))
        sel = max(0, min(sel, max(0, rows - 1)))
        scale_factors: list[str] = []
        values: list[str] = []
        for ch in el:
            ct = localname(ch.tag)
            if ct == "ComboBoxScaleFactors":
                for sf in ch:
                    if localname(sf.tag) == "placeholder":
                        scale_factors.append("")
                    else:
                        scale_factors.append(_parse_ml_node(sf).strip())
            elif ct == "ComboBoxValues":
                for val_el in ch:
                    values.append(_parse_ml_node(val_el).strip() or "0")
        row_exprs: list[str] = []
        for c in range(cols):
            idx_v = sel * cols + c
            v_expr = values[idx_v] if idx_v < len(values) else "0"
            sf_expr = scale_factors[c] if c < len(scale_factors) else ""
            if sf_expr:
                row_exprs.append(f"({v_expr}) * ({sf_expr})")
            else:
                row_exprs.append(v_expr)
        if cols == 1:
            return row_exprs[0] if row_exprs else "0"
        return "matrix([" + ", ".join(f"[{e}]" for e in row_exprs) + "])"

    if tag.endswith("ScriptableControl"):
        rl_b64 = el.get("RL", "")
        if rl_b64:
            parsed_rl = _parse_scriptable_control_rl(rl_b64)
            if parsed_rl:
                return parsed_rl
        # Controls without an RL attribute (e.g. TextBoxScriptableControl wrapping a live expression)
        # fall through to parse their child expression nodes.
        parts = [_parse_ml_node(ch) for ch in el]
        return " ".join(p for p in parts if p)

    if tag == "localDefine":
        children = list(el)
        if len(children) >= 2:
            parent = el.getparent()
            ptag = localname(parent.tag) if parent is not None and isinstance(parent.tag, str) else ""
            if ptag not in ("program", "then", "else", "otherwise", "body", ""):
                # Inline localDefine nested inside an expression (e.g. `max(b1 ← expr, 0.67)`)
                return _parse_ml_node(children[1])
            return f"{_parse_ml_node(children[0])} ← {_parse_ml_node(children[1])}"
        return ""

    if tag == "break":
        return "break"
    if tag == "continue":
        return "continue"

    if tag == "if":
        # Inline Mathcad <ml:if> outside a <ml:program> block -> Python ternary expression
        return _parse_inline_if(el)

    if tag == "program":
        # Inline <ml:program> nested inside a math expression (e.g. max(b1 ← expr, 0.67))
        stmts = list(el)
        if not stmts:
            return "0"
        local_map: dict[str, str] = {}
        last_expr = "0"
        for st in stmts:
            st_tag = localname(st.tag)
            if st_tag == "localDefine" and len(st) >= 2:
                lk = _parse_ml_node(st[0]).strip()
                lv = _parse_ml_node(st[1]).strip()
                for k_prev, v_prev in local_map.items():
                    lv = re.sub(rf"\b{re.escape(k_prev)}\b", f"({v_prev})", lv)
                if lk:
                    local_map[lk] = lv
                last_expr = lv
            elif st_tag == "return" and len(st) >= 1:
                rv = _parse_ml_node(st[0]).strip()
                for k_prev, v_prev in local_map.items():
                    rv = re.sub(rf"\b{re.escape(k_prev)}\b", f"({v_prev})", rv)
                last_expr = rv
            elif st_tag == "if":
                iv = _parse_inline_if(st)
                for k_prev, v_prev in local_map.items():
                    iv = re.sub(rf"\b{re.escape(k_prev)}\b", f"({v_prev})", iv)
                last_expr = iv
            else:
                ev = _parse_ml_node(st).strip()
                if ev:
                    for k_prev, v_prev in local_map.items():
                        ev = re.sub(rf"\b{re.escape(k_prev)}\b", f"({v_prev})", ev)
                    last_expr = ev
        return last_expr

    if tag == "define" or tag == "globalDefine":
        global _BOUND_FN_PARAMS
        children = list(el)
        if len(children) >= 2:
            lhs_el = children[0]
            rhs_el = children[1]
            # Preserve lexical scope for function formal parameters (e.g. `RQ(a, b, c)` must not map `c` -> `c_0`)
            prev_bound = _BOUND_FN_PARAMS
            if localname(lhs_el.tag) == "function":
                param_names: set[str] = set()
                for ch_f in list(lhs_el)[1:]:
                    if localname(ch_f.tag) == "boundVars":
                        for v_el in ch_f:
                            vn = "".join(v_el.itertext()).strip()
                            if vn:
                                param_names.add(vn)
                    else:
                        vn = "".join(ch_f.itertext()).strip()
                        if vn:
                            param_names.add(vn)
                _BOUND_FN_PARAMS = prev_bound | frozenset(param_names)
            try:
                lhs = _parse_ml_node(lhs_el)
                # Mathcad idiom `m := m` where RHS has labels="UNIT" resets variable back to physical unit
                if (
                    localname(rhs_el.tag) == "id"
                    and "UNIT" in (rhs_el.get("labels") or "").upper()
                ):
                    raw_u = _normalize_unit_label("".join(rhs_el.itertext()).strip())
                    if raw_u == lhs.strip():
                        return f'{lhs} := __om_unit__("{raw_u}")'
                if localname(rhs_el.tag) == "eval":
                    rhs_children = list(rhs_el)
                    rhs_expr = _parse_ml_node(rhs_children[0]) if rhs_children else ""
                    return f"{lhs} := {rhs_expr}"
                rhs = _parse_ml_node(rhs_el)
                return f"{lhs} := {rhs}"
            finally:
                _BOUND_FN_PARAMS = prev_bound
        return ""

    if tag == "range":
        children = list(el)
        if len(children) == 2:
            first, last = children[0], children[1]
            if localname(first.tag) == "sequence":
                seq_items = list(first)
                if len(seq_items) >= 2:
                    return f"mrange({_parse_ml_node(seq_items[0])}, {_parse_ml_node(last)}, {_parse_ml_node(seq_items[1])})"
            return f"mrange({_parse_ml_node(first)}, {_parse_ml_node(last)})"
        if len(children) == 3:
            return f"mrange({_parse_ml_node(children[0])}, {_parse_ml_node(children[2])}, {_parse_ml_node(children[1])})"
        return ""

    if tag == "vectorize":
        children = list(el)
        return f"vectorize({_parse_ml_node(children[0])})" if children else ""

    if tag == "eval":
        children = list(el)
        if children:
            return _parse_ml_node(children[0])
        return ""

    if tag == "symEval":
        children = list(el)
        if children:
            base = _parse_ml_node(children[0])
            cmds = [
                _parse_ml_node(ch).strip()
                for ch in children[1:]
                if localname(ch.tag) != "symResult"
            ]
            cmds = [c for c in cmds if c]
            if cmds:
                return f"{base} -> {' -> '.join(cmds)}"
            return f"{base} -> "
        return ""

    if tag == "function":
        # User function signature on LHS of define: <ml:function><ml:id>f</ml:id><ml:boundVars>...</ml:boundVars></ml:function>
        children = list(el)
        if not children:
            return ""
        fn_name = _parse_ml_node(children[0])
        args: list[str] = []
        for ch in children[1:]:
            if localname(ch.tag) == "boundVars":
                args.extend(_parse_ml_node(v) for v in ch)
            else:
                args.append(_parse_ml_node(ch))
        return f"{fn_name}({', '.join(a for a in args if a)})"

    if tag == "apply":
        children = list(el)
        if not children:
            return ""
        op_el = children[0]
        op_tag = localname(op_el.tag)
        args = children[1:]

        if op_tag == "scale" and len(args) == 2:
            val_s = _parse_ml_node(args[0]).strip()
            unit_s = _parse_ml_node(args[1]).strip()
            if not unit_s:
                return val_s
            return f"{val_s} * {unit_s}"
        if op_tag == "percent" and len(args) >= 1:
            return f"(({_parse_ml_node(args[0])}) * 0.01)"
        if op_tag == "polar" and len(args) == 2:
            return f"polar({_parse_ml_node(args[0])}, {_parse_ml_node(args[1])})"
        if op_tag == "plus" and len(args) >= 2:
            return " + ".join(_parse_ml_node(a) for a in args)
        if op_tag == "minus" and len(args) == 2:
            return f"{_parse_ml_node(args[0])} - {_parse_ml_node(args[1])}"
        if op_tag == "neg" and len(args) == 1:
            return f"-({_parse_ml_node(args[0])})"
        if op_tag == "mult" and len(args) >= 2:
            return " * ".join(_parse_ml_node(a) for a in args)
        if op_tag == "div" and len(args) == 2:
            return f"({_parse_ml_node(args[0])}) / ({_parse_ml_node(args[1])})"
        if op_tag == "pow" and len(args) == 2:
            return f"({_parse_ml_node(args[0])})**({_parse_ml_node(args[1])})"
        if op_tag == "sqrt" and len(args) == 1:
            return f"sqrt({_parse_ml_node(args[0])})"
        if op_tag == "nthRoot" and len(args) == 2:
            deg_s = _parse_ml_node(args[0]).strip()
            rad_s = _parse_ml_node(args[1]).strip()
            if not deg_s:
                return f"sqrt({rad_s})"
            return f"({rad_s})**(1/({deg_s}))"
        if op_tag == "absval" and len(args) == 1:
            return f"abs({_parse_ml_node(args[0])})"
        if op_tag == "transpose" and len(args) == 1:
            return f"transpose({_parse_ml_node(args[0])})"
        if op_tag == "determinant" and len(args) == 1:
            return f"det({_parse_ml_node(args[0])})"
        if op_tag == "crossProduct" and len(args) == 2:
            return f"cross({_parse_ml_node(args[0])}, {_parse_ml_node(args[1])})"
        if op_tag == "factorial" and len(args) == 1:
            return f"factorial({_parse_ml_node(args[0])})"
        if op_tag == "matcol" and len(args) == 2:
            return f"matcol({_parse_ml_node(args[0])}, {_parse_ml_node(args[1])})"
        if op_tag == "matrow" and len(args) == 2:
            return f"matrow({_parse_ml_node(args[0])}, {_parse_ml_node(args[1])})"
        if op_tag == "vectorize" and len(args) >= 1:
            return f"vectorize({_parse_ml_node(args[0])})"
        if op_tag == "xor" and len(args) == 2:
            return f"xor({_parse_ml_node(args[0])}, {_parse_ml_node(args[1])})"
        if op_tag in ("and", "or") and len(args) >= 2:
            py_op = {"and": " and ", "or": " or "}[op_tag]
            return "(" + py_op.join(_parse_ml_node(a) for a in args) + ")"
        if op_tag == "not" and len(args) == 1:
            return f"(not ({_parse_ml_node(args[0])}))"
        if op_tag in ("summation", "product") and len(args) >= 1:
            # Mathcad <ml:apply><ml:summation|product/><ml:lambda><ml:boundVars>v</ml:boundVars><body/></ml:lambda>[<upperBound>][<lowerBound>]</ml:apply>
            lam = args[0]
            var_s = ""
            body_s = ""
            lo_s, hi_s = "", ""
            if localname(lam.tag) == "lambda":
                lch = list(lam)
                if len(lch) >= 2:
                    bv = lch[0]
                    if localname(bv.tag) == "boundVars" and len(bv) == 1 and localname(bv[0].tag) == "define":
                        dch = list(bv[0])
                        if len(dch) >= 2:
                            var_s = _parse_ml_node(dch[0]).strip()
                            lo_s = _parse_ml_node(dch[1]).strip()
                    if not var_s:
                        var_s = _parse_ml_node(bv).strip()
                    body_s = _parse_ml_node(lch[1]).strip()
            else:
                body_s = _parse_ml_node(lam).strip()
            for extra in args[1:]:
                et = localname(extra.tag)
                if et == "lowerBound":
                    lo_s = _parse_ml_node(extra[0]).strip() if len(extra) else lo_s
                elif et == "upperBound":
                    hi_s = _parse_ml_node(extra[0]).strip() if len(extra) else hi_s
            fn_kw = "summation" if op_tag == "summation" else "mproduct"
            if not var_s:
                return f"sum_vec({body_s})" if op_tag == "summation" else f"prod_vec({body_s})"
            if lo_s and hi_s:
                return f"{fn_kw}({body_s}, {var_s}, {lo_s}, {hi_s})"
            return f"{fn_kw}({body_s}, {var_s})"
        if op_tag == "indexer" and len(args) >= 2:
            arr_s = _parse_ml_node(args[0])
            idx_s = ", ".join(_parse_ml_node(a) for a in args[1:])
            return f"{arr_s}[{idx_s}]"
        if op_tag in ("equal", "lessThan", "greaterThan", "lessOrEqual", "greaterOrEqual", "notEqual") and len(args) == 2:
            cmp_map = {
                "equal": "==",
                "lessThan": "<",
                "greaterThan": ">",
                "lessOrEqual": "<=",
                "greaterOrEqual": ">=",
                "notEqual": "!=",
            }
            return f"{_parse_ml_node(args[0])} {cmp_map[op_tag]} {_parse_ml_node(args[1])}"
        if op_tag == "id":
            fn_name = _extract_id_text(op_el)
            arg_list: list[str] = []
            for a in args:
                if localname(a.tag) == "sequence":
                    arg_list.extend(_parse_ml_node(sub) for sub in a)
                else:
                    arg_list.append(_parse_ml_node(a))
            return f"{fn_name}({', '.join(arg_list)})"
        if op_tag == "apply":
            fn_expr = _parse_ml_node(op_el)
            arg_list = []
            for a in args:
                if localname(a.tag) == "sequence":
                    arg_list.extend(_parse_ml_node(sub) for sub in a)
                else:
                    arg_list.append(_parse_ml_node(a))
            return f"({fn_expr})({', '.join(arg_list)})"
        if op_tag == "functionDerivative" and len(args) >= 1:
            fn_s = _parse_ml_node(args[0]).strip()
            order_s = _parse_ml_node(args[1]).strip() if len(args) >= 2 else "1"
            if not order_s:
                order_s = "1"
            return f"fderiv({fn_s}, {order_s})"
        if op_tag == "derivative" and len(args) >= 1:
            lam = args[0]
            var_s = "x"
            body_s = ""
            if localname(lam.tag) == "lambda":
                lch = list(lam)
                if len(lch) >= 2:
                    var_s = _parse_ml_node(lch[0]).strip()
                    body_s = _parse_ml_node(lch[1]).strip()
            else:
                body_s = _parse_ml_node(lam).strip()
            order_s = _parse_ml_node(args[1]).strip() if len(args) >= 2 else "1"
            if not order_s:
                order_s = "1"
            return f"diff({body_s}, {var_s}, {var_s}, {order_s})"
        if op_tag == "integral" and len(args) >= 1:
            lam = args[0]
            var_s = "x"
            body_s = ""
            if localname(lam.tag) == "lambda":
                lch = list(lam)
                if len(lch) >= 2:
                    var_s = _parse_ml_node(lch[0]).strip() or "x"
                    body_s = _parse_ml_node(lch[1]).strip()
            else:
                body_s = _parse_ml_node(lam).strip()
            lo_s, hi_s = "", ""
            pos_bounds: list[str] = []
            for extra in args[1:]:
                et = localname(extra.tag)
                if et == "lowerBound":
                    lo_s = _parse_ml_node(extra[0]).strip() if len(extra) else ""
                elif et == "upperBound":
                    hi_s = _parse_ml_node(extra[0]).strip() if len(extra) else ""
                else:
                    pos_bounds.append(_parse_ml_node(extra).strip())
            if not lo_s and not hi_s and len(pos_bounds) >= 2:
                lo_s, hi_s = pos_bounds[0], pos_bounds[1]
            if lo_s and hi_s:
                return f"integrate({body_s}, {var_s}, {lo_s}, {hi_s})"
            return f"integrate({body_s}, {var_s})"
        if op_tag in ("limit", "leftLimit", "rightLimit") and len(args) >= 2:
            lam = args[0]
            var_s, body_s = "x", ""
            if localname(lam.tag) == "lambda":
                lch = list(lam)
                if len(lch) >= 2:
                    var_s = _parse_ml_node(lch[0]).strip() or "x"
                    body_s = _parse_ml_node(lch[1]).strip()
            else:
                body_s = _parse_ml_node(lam).strip()
            target_s = _parse_ml_node(args[1]).strip()
            if op_tag == "leftLimit":
                return f"limit({body_s}, {var_s}, {target_s}, '-')"
            if op_tag == "rightLimit":
                return f"limit({body_s}, {var_s}, {target_s}, '+')"
            return f"limit({body_s}, {var_s}, {target_s})"
        # Generic fallback
        rendered = ", ".join(_parse_ml_node(a) for a in args)
        return f"{op_tag}({rendered})"

    if tag == "sequence":
        return ", ".join(_parse_ml_node(ch) for ch in el)

    if tag in ("tryCatch", "tryOnError", "onError", "try") and len(el) >= 2:
        try_s = _parse_ml_node(el[0]).strip()
        catch_s = _parse_ml_node(el[1]).strip()
        if try_s and catch_s:
            return f"on_error(({try_s}), ({catch_s}))"
        return try_s or catch_s

    if tag == "unitOverride":
        children = list(el)
        if not children or localname(children[0].tag) == "placeholder":
            return ""
        return _parse_ml_node(children[0])

    # Fallback: parse children
    parts = [_parse_ml_node(ch) for ch in el]
    return " ".join(p for p in parts if p)


def _extract_inline_branch_expr(node: etree._Element) -> str:
    """Extract the value expression from a <then>/<else>/<otherwise> branch for ternary translation."""
    tag = localname(node.tag)
    if tag in ("then", "else", "otherwise", "program"):
        ch = list(node)
        if not ch:
            return "0"
        return _extract_inline_branch_expr(ch[-1])
    if tag == "localDefine" and len(node) >= 2:
        return _parse_ml_node(node[1]).strip() or "0"
    if tag == "return" and len(node) >= 1:
        return _parse_ml_node(node[0]).strip() or "0"
    return _parse_ml_node(node).strip() or "0"


def _parse_inline_if(if_el: etree._Element) -> str:
    """Translate an inline Mathcad <ml:if> into a Python ternary expression."""
    ch = list(if_el)
    if not ch:
        return "0"
    tags = [localname(c.tag) for c in ch]
    if "test" in tags or "then" in tags:
        cond = ""
        then_expr = "0"
        else_expr = "0"
        elifs: list[tuple[str, str]] = []
        for c in ch:
            ct = localname(c.tag)
            if ct == "test":
                cond = _parse_ml_node(c[0]).strip() if len(c) else _parse_ml_node(c).strip()
            elif ct == "then":
                then_expr = _extract_inline_branch_expr(c)
            elif ct.lower() in ("elseif", "alsoif"):
                ec, et = "", "0"
                for sub in c:
                    st = localname(sub.tag).lower()
                    if st == "test":
                        ec = _parse_ml_node(sub[0]).strip() if len(sub) else _parse_ml_node(sub).strip()
                    elif st == "then":
                        et = _extract_inline_branch_expr(sub)
                if not ec and len(c) >= 2:
                    ec = _parse_ml_node(c[0]).strip()
                    et = _extract_inline_branch_expr(c[1])
                if ec:
                    elifs.append((ec, et))
            elif ct.lower() in ("else", "otherwise"):
                else_expr = _extract_inline_branch_expr(c)
        res = else_expr
        for ec, et in reversed(elifs):
            res = f"if_cond({ec}, {et}, {res})"
        return f"if_cond({cond or 'False'}, {then_expr}, {res})"
    if len(ch) >= 2:
        cond = _parse_ml_node(ch[0]).strip()
        then_expr = _extract_inline_branch_expr(ch[1])
        else_expr = _extract_inline_branch_expr(ch[2]) if len(ch) >= 3 else "0"
        return f"if_cond({cond}, {then_expr}, {else_expr})"
    return _parse_ml_node(ch[0]).strip()


def _extract_unit_override(math_el: etree._Element) -> str:
    """Extract display unit from <ml:unitOverride> inside a <math> region."""
    for uo in math_el.xpath(".//*[local-name()='unitOverride']"):
        u = _parse_ml_node(uo).strip()
        if u:
            u = re.sub(r'__om_unit__\("([^"]+)"\)', r"\1", u)
            return u
    return ""


def _read_xaml_package(zf: zipfile.ZipFile, target_path: str) -> str:
    """Extract plain text from a Mathcad Prime nested .XamlPackage zip archive."""
    norm = target_path.lstrip("/")
    if norm not in zf.namelist():
        return ""
    raw = zf.read(norm)
    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as nzf:
            for name in nzf.namelist():
                if name.lower().endswith(".xaml"):
                    doc = etree.fromstring(nzf.read(name), parser=_SAFE_XML_PARSER)
                    paras: list[str] = []
                    for p in doc.xpath(".//*[local-name()='Paragraph']"):
                        txt = "".join(p.itertext()).strip()
                        if txt:
                            paras.append(txt)
                    if paras:
                        return "\n".join(paras)
                    return "".join(doc.itertext()).strip()
    except Exception:
        return ""
    return ""


def _parse_rels(zf: zipfile.ZipFile, rels_path: str) -> dict[str, str]:
    if rels_path not in zf.namelist():
        return {}
    root = etree.fromstring(zf.read(rels_path), parser=_SAFE_XML_PARSER)
    mapping: dict[str, str] = {}
    for rel in root.xpath(".//*[local-name()='Relationship']"):
        rid = rel.get("Id")
        tgt = rel.get("Target")
        if rid and tgt:
            mapping[rid] = tgt
    return mapping


def _parse_integration(zf: zipfile.ZipFile) -> dict[str, tuple[str, str]]:
    """Parse mathcad/integration.xml -> {region_id: (alias, 'input'|'output')}."""
    if "mathcad/integration.xml" not in zf.namelist():
        return {}
    root = etree.fromstring(zf.read("mathcad/integration.xml"), parser=_SAFE_XML_PARSER)
    aliases: dict[str, tuple[str, str]] = {}
    for reg in root.xpath(".//*[local-name()='region']"):
        rid = reg.get("region-id")
        role_raw = (reg.get("ioTagType") or "").lower()
        role = "input" if "input" in role_raw else ("output" if "output" in role_raw else "")
        alias_els = reg.xpath(".//*[local-name()='alias']")
        if rid is not None and role and alias_els and alias_els[0].text:
            aliases[rid] = (alias_els[0].text.strip(), role)
    return aliases


def _parse_cached_results(zf: zipfile.ZipFile) -> dict[str, tuple[str, str]]:
    """Parse mathcad/result.xml -> {result_id: (value_str, unit_str)}."""
    if "mathcad/result.xml" not in zf.namelist():
        return {}
    root = etree.fromstring(zf.read("mathcad/result.xml"), parser=_SAFE_XML_PARSER)
    out: dict[str, tuple[str, str]] = {}
    for rd in root.iter("{*}resultData"):
        rid = rd.get("result-id")
        if rid is None:
            continue
        # Only the first <real> value is needed; iterating avoids materializing
        # hundreds of thousands of matrix elements in large cached result.xml files.
        first_real = next(rd.iter("{*}real"), None)
        val_s = first_real.text.strip() if first_real is not None and first_real.text else ""
        if not val_s:
            continue
        unit_parts = []
        for u in rd.iter("{*}unitReference"):
            uname = u.get("unit") or ""
            pnum = u.get("power-numerator") or "1"
            pden = u.get("power-denominator") or "1"
            if uname:
                if pnum == "1" and pden == "1":
                    unit_parts.append(uname)
                elif pden == "1":
                    unit_parts.append(f"{uname}^{pnum}")
                else:
                    unit_parts.append(f"{uname}^({pnum}/{pden})")
        out[rid] = (val_s, "*".join(unit_parts))
    return out


def _iter_regions(
    container: etree._Element,
    y_offset: float = 0.0,
    parent_left: float = 0.0,
) -> list[tuple[etree._Element, float, float]]:
    """Flatten top-level <region> elements, descending into collapsible <Area> containers."""
    found: list[tuple[etree._Element, float, float]] = []
    for reg in container.xpath("./*[local-name()='region']"):
        reg_top = float(reg.get("top") or 0.0) + y_offset
        raw_left = reg.get("left")
        reg_left = float(raw_left) if raw_left is not None else parent_left
        area_els = reg.xpath("./*[local-name()='Area']")
        if area_els:
            a_el = area_els[0]
            area_regions = a_el.xpath("./*[local-name()='regions']")
            sub = _iter_regions(area_regions[0], y_offset=0.0, parent_left=reg_left) if area_regions else []
            if sub:
                # Keep collapsed/expanded Area children in strict internal order
                # strictly before any top-level region below the Area bar.
                area_h = float(reg.get("actualHeight") or reg.get("height") or 24.0)
                span = max(1.0, min(area_h * 0.8, 18.0))
                min_t = min(t for _, t, _ in sub)
                max_t = max(t for _, t, _ in sub)
                denom = max(1.0, max_t - min_t)
                for s_el, s_top, s_left in sub:
                    norm_top = reg_top + 0.05 + span * ((s_top - min_t) / denom)
                    found.append((s_el, norm_top, s_left))
            elif a_el.get("name") is not None or a_el.get("IsCollapsed") is not None or a_el.get("is-collapsed") is not None:
                # Preserve standalone/section Area headers on round-trip
                found.append((reg, reg_top, reg_left))
        else:
            found.append((reg, reg_top, reg_left))
            # Extract math sub-regions embedded inside text FlowDocument blocks (<text>/<regions>)
            text_sub_regs = reg.xpath("./*[local-name()='text']/*[local-name()='regions']")
            for ts_idx, ts_cont in enumerate(text_sub_regs):
                sub_t = _iter_regions(ts_cont, y_offset=0.0, parent_left=reg_left)
                for s_i, (s_el, s_top, s_left) in enumerate(sub_t):
                    if s_el.get("left") is None:
                        try:
                            caret_pos = float(s_el.get("text-caret-position") or 0.0)
                        except ValueError:
                            caret_pos = 0.0
                        eff_s_left = reg_left + min(caret_pos * 1.5, 240.0) + 0.25 * (s_i + 1)
                    else:
                        eff_s_left = s_left
                    found.append((s_el, reg_top + 0.01 * (ts_idx * 100 + s_i + 1) + 0.0001 * s_top, eff_s_left))
    return found


def _parse_program_node(prog_el: etree._Element, indent: int = 0) -> list[str]:
    """Translate a Mathcad Prime <ml:program> element into OpenMath Mathcad program lines."""
    lines: list[str] = []
    pad = " " * indent

    def _emit_body(body_el: etree._Element, body_indent: int) -> None:
        btag = localname(body_el.tag)
        if btag == "program":
            lines.extend(_parse_program_node(body_el, body_indent))
        elif btag in ("then", "else", "otherwise", "body"):
            for sub in body_el:
                _emit_body(sub, body_indent)
        elif btag in ("if", "for", "while", "localDefine", "return", "tryCatch", "tryOnError", "onError", "try", "break", "continue"):
            lines.extend(_parse_program_node_stmt(body_el, body_indent))
        else:
            s = _parse_ml_node(body_el).strip()
            if s:
                lines.append(f"{' ' * body_indent}{s}")

    def _parse_program_node_stmt(stmt: etree._Element, cur_indent: int) -> list[str]:
        sub_lines: list[str] = []
        spad = " " * cur_indent
        tag = localname(stmt.tag)
        ch = list(stmt)
        if tag == "program":
            return _parse_program_node(stmt, cur_indent)
        if tag == "localDefine" and len(ch) >= 2:
            sub_lines.append(f"{spad}{_parse_ml_node(ch[0])} ← {_parse_ml_node(ch[1])}")
        elif tag == "matrix" and ch and all(localname(c.tag) == "localDefine" and len(c) >= 2 for c in ch):
            # Mathcad Prime allows parallel local assignments placed inside a 1xN/Nx1 matrix row
            pairs = [(_parse_ml_node(c[0]).strip(), _parse_ml_node(c[1]).strip()) for c in ch]
            lhs_names = {lhs for lhs, _ in pairs}
            needs_tmp = any(
                any(re.search(rf"\b{re.escape(nm)}\b", rhs) for nm in lhs_names)
                for _, rhs in pairs
            )
            if needs_tmp and len(pairs) > 1:
                for idx_p, (_, rhs) in enumerate(pairs):
                    sub_lines.append(f"{spad}__om_par_{idx_p}__ ← {rhs}")
                for idx_p, (lhs, _) in enumerate(pairs):
                    sub_lines.append(f"{spad}{lhs} ← __om_par_{idx_p}__")
            else:
                for lhs, rhs in pairs:
                    sub_lines.append(f"{spad}{lhs} ← {rhs}")
        elif tag == "return" and ch:
            sub_lines.append(f"{spad}return {_parse_ml_node(ch[0])}")
        elif tag == "break":
            sub_lines.append(f"{spad}break")
        elif tag == "continue":
            sub_lines.append(f"{spad}continue")
        elif tag == "if" and len(ch) >= 2:
            tags_in = [localname(c.tag) for c in ch]
            tags_in_low = [t.lower() for t in tags_in]
            has_trailing_else = ("else" in tags_in_low) or ("otherwise" in tags_in_low)
            if "test" in tags_in or "then" in tags_in:
                for c in ch:
                    ct = localname(c.tag)
                    if ct == "test":
                        cond = _parse_ml_node(c[0]).strip() if len(c) else _parse_ml_node(c).strip()
                        sub_lines.append(f"{spad}if {cond}")
                    elif ct == "then":
                        before = len(lines)
                        _emit_body(c, cur_indent + 4)
                        sub_lines.extend(lines[before:])
                        del lines[before:]
                    elif ct.lower() in ("elseif", "alsoif"):
                        # When an <ml:if> chain ends with <ml:else>/<ml:otherwise>, <ml:alsoif>
                        # acts as part of the same guarded chain so the final else only triggers
                        # if none of the preceding branches matched.
                        kw = "elif" if (ct.lower() == "elseif" or has_trailing_else) else "if"
                        ec_s = ""
                        then_els = []
                        for sc in c:
                            sct = localname(sc.tag)
                            if sct == "test":
                                ec_s = _parse_ml_node(sc[0]).strip() if len(sc) else _parse_ml_node(sc).strip()
                            elif sct == "then":
                                then_els.append(sc)
                        if not ec_s and len(c) >= 2:
                            ec_s = _parse_ml_node(c[0]).strip()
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
                cond = _parse_ml_node(ch[0])
                sub_lines.append(f"{spad}if {cond}")
                before = len(lines)
                _emit_body(ch[1], cur_indent + 4)
                sub_lines.extend(lines[before:])
                del lines[before:]
                for extra in ch[2:]:
                    etag = localname(extra.tag)
                    if etag.lower() in ("else", "otherwise"):
                        sub_lines.append(f"{spad}else")
                        before = len(lines)
                        _emit_body(extra, cur_indent + 4)
                        sub_lines.extend(lines[before:])
                        del lines[before:]
                    elif etag.lower() in ("elseif", "alsoif") and len(extra) >= 2:
                        kw = "elif" if (etag.lower() == "elseif" or has_trailing_else) else "if"
                        sub_lines.append(f"{spad}{kw} {_parse_ml_node(extra[0])}")
                        before = len(lines)
                        _emit_body(extra[1], cur_indent + 4)
                        sub_lines.extend(lines[before:])
                        del lines[before:]
        elif tag == "for" and len(ch) >= 3:
            var_s = _parse_ml_node(ch[0])
            iter_s = _parse_ml_node(ch[1])
            sub_lines.append(f"{spad}for {var_s} in {iter_s}")
            before = len(lines)
            _emit_body(ch[2], cur_indent + 4)
            sub_lines.extend(lines[before:])
            del lines[before:]
        elif tag == "while" and len(ch) >= 2:
            sub_lines.append(f"{spad}while {_parse_ml_node(ch[0])}")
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
            s = _parse_ml_node(stmt).strip()
            if s:
                sub_lines.append(f"{spad}{s}")
        return sub_lines

    if localname(prog_el.tag) != "program":
        return _parse_program_node_stmt(prog_el, indent)
    for stmt in prog_el:
        lines.extend(_parse_program_node_stmt(stmt, indent))
    return lines


def _parse_solveblock(sb_el: etree._Element, reg_id: str, page_num: int, x_mm: float, y_mm: float, w_mm: float) -> Region:
    """Translate a Mathcad Prime <ws:solveblock> into a native OpenMath Solve Block Region."""
    import re as _re

    guesses: dict[str, str] = {}
    constraints: list[str] = []
    targets: list[str] = []
    target_units: dict[str, str] = {}
    solve_alias: str | None = None
    solve_op: str = "eval"
    mode = "find"
    func_name = ""
    func_params: list[str] = []

    for sub in sb_el.xpath(".//*[local-name()='region']"):
        cat = (sub.get("solve-block-category") or "").lower()
        math_els = sub.xpath("./*[local-name()='math']")
        if not math_els or not len(math_els[0]):
            continue
        expr = _parse_ml_node(math_els[0][0]).strip()
        if not expr:
            continue
        # Strip trailing symbolic evaluation result (`-> ...`) when classifying and extracting solver calls
        expr_core = expr.split("->", 1)[0].strip() if "->" in expr else expr
        if not cat:
            low_core = expr_core.lower()
            if _re.search(r"\b(?:find|minimize|maximize|minerr|odesolve|pdesolve)\s*\(", low_core):
                cat = "solver"
            elif ":=" in expr_core:
                cat = "guess"
            elif any(op in expr_core for op in ("==", "<=", ">=", "=", "<", ">")):
                cat = "constraint"
        if "guess" in cat:
            if ":=" in expr_core:
                k, v = expr_core.split(":=", 1)
                guesses[k.strip()] = v.strip()
        elif "constraint" in cat:
            constraints.append(expr_core.replace("==", "="))
        elif "solver" in cat:
            low = expr_core.lower()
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
            uo = _extract_unit_override(math_els[0])
            if ":=" in expr_core:
                solve_op = "define"
                lhs_s = expr_core.split(":=", 1)[0].strip()
                fm = _re.match(r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\(([^)]+)\)$", lhs_s)
                if fm:
                    func_name = fm.group(1)
                    func_params = [p.strip() for p in fm.group(2).split(",") if p.strip()]
                elif _re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", lhs_s):
                    solve_alias = lhs_s
            # Extract target variable names inside Find/Minimize/Maximize/Minerr/Odesolve/Pdesolve(...)
            m = _re.search(
                r"(?:find|minimize|maximize|minerr|odesolve|pdesolve)\s*\((.+)\)\s*$",
                expr_core,
                _re.IGNORECASE,
            )
            if m:
                raw_args = m.group(1).strip()
                # Split by top-level commas respecting nested parens
                t_list: list[str] = []
                depth_p = 0
                buf_p: list[str] = []
                for ch in raw_args:
                    if ch == "(":
                        depth_p += 1
                    elif ch == ")":
                        depth_p -= 1
                    if ch == "," and depth_p == 0:
                        tok = "".join(buf_p).strip()
                        if tok:
                            t_list.append(tok)
                        buf_p = []
                    else:
                        buf_p.append(ch)
                if buf_p:
                    tok = "".join(buf_p).strip()
                    if tok:
                        t_list.append(tok)
                cleaned_t: list[str] = []
                for tok in t_list:
                    um = _re.match(r'^__om_unit__\("([^"]+)"\)$', tok)
                    cleaned_t.append(um.group(1) if um else tok)
                targets.extend(cleaned_t)
                if uo and len(cleaned_t) == 1:
                    target_units[cleaned_t[0]] = uo

    if not targets:
        targets = list(guesses.keys())
    if mode not in ("odesolve", "pdesolve"):
        guess_candidates = targets[1:] if (mode in ("minimize", "maximize") and len(targets) >= 2) else targets
        for t_name in guess_candidates:
            if t_name not in guesses and _re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", t_name):
                guesses[t_name] = "1"

    return Region(
        id=f"r{reg_id}",
        kind="solve",
        page=page_num,
        x=x_mm,
        y=y_mm,
        width=w_mm,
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
    )


def _extract_cached_include_regions(
    zf: zipfile.ZipFile,
    part_path: str,
    *,
    parent_id: str,
    page_num: int,
    x_mm: float,
    y_mm: float,
    w_mm: float,
    visited: set[str],
) -> list[Region]:
    """Extract definitions from an embedded Mathcad Prime `<cachedWorksheet>` include part."""
    out: list[Region] = []
    try:
        inc_root = etree.fromstring(zf.read(part_path), parser=_SAFE_XML_PARSER)
    except Exception:
        return out
    regs_containers = inc_root.xpath("./*[local-name()='regions']")
    if not regs_containers:
        return out
    seq = 0
    for reg_el, _top_px, _left_px in _iter_regions(regs_containers[0]):
        sub_spec = reg_el.xpath("./*[local-name()='spec-table']")
        if sub_spec:
            for m_col in sub_spec[0].xpath("./*[local-name()='math']"):
                mc = list(m_col)
                if not mc:
                    continue
                if (m_col.get("disable-calc") or "").strip().lower() in ("true", "1"):
                    continue
                expr_col = _parse_ml_node(mc[0]).strip()
                if not expr_col:
                    continue
                out.append(
                    Region(
                        id=f"r{parent_id}_inc{seq}",
                        kind="math",
                        show_substitution=False,
                        page=page_num,
                        x=round(x_mm + 0.001 * seq, 4),
                        y=round(y_mm + 0.0001 * seq, 5),
                        width=w_mm,
                        expression=expr_col,
                        latex=expr_to_latex(expr_col),
                        operator="define",
                        result_unit=_extract_unit_override(m_col),
                    )
                )
                seq += 1
            continue
        sub_math = reg_el.xpath("./*[local-name()='math']")
        if sub_math:
            m_el = sub_math[0]
            if (m_el.get("disable-calc") or "").strip().lower() in ("true", "1"):
                continue
            mc = list(m_el)
            if not mc:
                continue
            rtag = localname(mc[0].tag)
            if rtag not in ("define", "globalDefine"):
                continue
            expr_m = _parse_ml_node(mc[0]).strip()
            if not expr_m:
                continue
            out.append(
                Region(
                    id=f"r{parent_id}_inc{seq}",
                    kind="math",
                    page=page_num,
                    x=round(x_mm + 0.001 * seq, 4),
                    y=round(y_mm + 0.0001 * seq, 5),
                    width=w_mm,
                    expression=expr_m,
                    latex=expr_to_latex(expr_m),
                    operator="define",
                    result_unit=_extract_unit_override(m_el),
                )
            )
            seq += 1
    return out


def _read_header_footer_text(zf: zipfile.ZipFile, part_name: str, rels_name: str) -> str:
    if part_name not in zf.namelist():
        return ""
    rels = _parse_rels(zf, rels_name)
    root = etree.fromstring(zf.read(part_name), parser=_SAFE_XML_PARSER)
    parts: list[str] = []
    for t_el in root.xpath(".//*[local-name()='text']"):
        if t_el.xpath("ancestor::*[local-name()='fieldText' and .//*[local-name()='pageNumber']]"):
            continue
        ref = t_el.get("item-idref")
        txt = _read_xaml_package(zf, rels[ref]) if (ref and ref in rels) else "".join(t_el.itertext()).strip()
        if txt:
            parts.append(txt)
    return " | ".join(parts)


def read_mcdx(path: str | pathlib.Path) -> Worksheet:
    """Import a PTC Mathcad Prime `.mcdx` file into an OpenMath `Worksheet`."""
    global _COLLIDING_SUB_IDS
    prev_colliding = _COLLIDING_SUB_IDS
    _COLLIDING_SUB_IDS = set()
    try:
        return _read_mcdx_impl(path)
    except (zipfile.BadZipFile, etree.XMLSyntaxError) as exc:
        raise ValueError(f"Invalid .mcdx archive: {exc}") from exc
    except KeyError as exc:
        raise ValueError(f"Incomplete .mcdx archive (missing part): {exc}") from exc
    finally:
        _COLLIDING_SUB_IDS = prev_colliding


def _read_mcdx_impl(path: str | pathlib.Path) -> Worksheet:
    p = pathlib.Path(path).resolve()
    with zipfile.ZipFile(p, "r") as zf:
        rels = _parse_rels(zf, "mathcad/_rels/worksheet.xml.rels")
        aliases = _parse_integration(zf)
        cached_results = _parse_cached_results(zf)

        # Page settings from presentation.xml
        page_settings = PageSettings()
        if "mathcad/settings/presentation.xml" in zf.namelist():
            pres = etree.fromstring(zf.read("mathcad/settings/presentation.xml"), parser=_SAFE_XML_PARSER)
            pm = pres.xpath(".//*[local-name()='pageModel']")
            if pm:
                paper = pm[0].get("paper-code", "A4")
                page_settings.paper_size = "Letter" if paper.lower() == "letter" else "A4"
                orient = pm[0].get("orientation", "Portrait").lower()
                page_settings.orientation = "landscape" if orient == "landscape" else "portrait"
            gen = pres.xpath(".//*[local-name()='general']")
            if gen and gen[0].get("precision"):
                try:
                    page_settings.precision = int(gen[0].get("precision", "4"))
                except ValueError:
                    pass

        unit_system = "si"
        if "mathcad/settings/calculation.xml" in zf.namelist():
            calc = etree.fromstring(zf.read("mathcad/settings/calculation.xml"), parser=_SAFE_XML_PARSER)
            biv = calc.xpath(".//*[local-name()='builtInVariables']")
            if biv and biv[0].get("array-origin"):
                try:
                    page_settings.origin = int(biv[0].get("array-origin", "0"))
                except ValueError:
                    pass
            cus = calc.xpath(".//*[local-name()='currentUnitSystem']")
            if cus and cus[0].get("name"):
                unit_system = cus[0].get("name", "si").strip().lower()

        page_settings.header_text = _read_header_footer_text(zf, "mathcad/header.xml", "mathcad/_rels/header.xml.rels")
        page_settings.footer_text = _read_header_footer_text(zf, "mathcad/footer.xml", "mathcad/_rels/footer.xml.rels")

        # Metadata from docProps/core.xml
        author = ""
        title = p.stem
        if "docProps/core.xml" in zf.namelist():
            core = etree.fromstring(zf.read("docProps/core.xml"), parser=_SAFE_XML_PARSER)
            cr = core.xpath(".//*[local-name()='creator']")
            if cr and cr[0].text:
                author = cr[0].text.strip()
            tl = core.xpath(".//*[local-name()='title']")
            if tl and tl[0].text:
                title = tl[0].text.strip()

        regions: list[Region] = []
        ws_root = etree.fromstring(zf.read("mathcad/worksheet.xml"), parser=_SAFE_XML_PARSER)
        # Detect Mathcad identifier collisions where both plain `M0` and subscripted `M<Subscript>0`
        # appear in the same worksheet (distinct variables in Mathcad Prime).
        plain_ids: set[str] = set()
        sub_ids: set[str] = set()
        for id_el in ws_root.xpath(".//*[local-name()='id']"):
            lbl_u = (id_el.get("labels") or "").upper()
            if lbl_u in ("UNIT", "CONSTANT"):
                continue
            p_raw, m_raw, h_sub = _extract_id_raw_parts(id_el)
            if not p_raw:
                continue
            s_name = _sanitize_var_name(p_raw)
            if h_sub and m_raw != p_raw:
                sub_ids.add(s_name)
            else:
                plain_ids.add(s_name)
        global _COLLIDING_SUB_IDS
        _COLLIDING_SUB_IDS = plain_ids & sub_ids
        regs_containers = ws_root.xpath("./*[local-name()='regions']")
        region_els = _iter_regions(regs_containers[0]) if regs_containers else []
        used_rids: set[str] = set()

        def _pick_rid(preferred: str | None, fallback: str) -> str:
            cand = (preferred or "").strip()
            if cand and cand not in used_rids:
                used_rids.add(cand)
                return cand
            if fallback not in used_rids:
                used_rids.add(fallback)
                return fallback
            suffix = 2
            while f"{fallback}_{suffix}" in used_rids:
                suffix += 1
            chosen = f"{fallback}_{suffix}"
            used_rids.add(chosen)
            return chosen

        for idx, (reg_el, top_px, left_px) in enumerate(region_els):
            rid_attr = reg_el.get("region-id") or str(idx)
            stable_rid = ""
            for c_node in reg_el:
                if isinstance(c_node, etree._Comment):
                    ct = (c_node.text or "").strip()
                    if ct.startswith("openmath-region:"):
                        try:
                            rm = json.loads(ct.split("openmath-region:", 1)[1].strip())
                            if isinstance(rm, dict) and rm.get("id"):
                                stable_rid = str(rm["id"]).strip()
                        except Exception:
                            pass
                        break
            resolved_rid = _pick_rid(stable_rid, f"r{rid_attr}")
            width_px = float(reg_el.get("actualWidth") or reg_el.get("width") or 400.0)

            page_num = max(1, int(top_px // A4_HEIGHT_PX) + 1)
            y_mm = round((top_px % A4_HEIGHT_PX) / PX_PER_MM, 4)
            x_mm = round(left_px / PX_PER_MM, 2)
            w_mm = round(max(30.0, min(width_px / PX_PER_MM, 185.0)), 2)

            alias_name, alias_role = aliases.get(rid_attr, (None, None))

            # Text region (or lossless OpenMath table / ExcelComponent encoded via XML comment)
            text_els = reg_el.xpath("./*[local-name()='text']")
            if text_els:
                t_el = text_els[0]
                restored_table: Region | None = None
                for c_node in t_el:
                    if isinstance(c_node, etree._Comment):
                        ct = (c_node.text or "").strip()
                        if ct.startswith("openmath-table:"):
                            import json as _json

                            try:
                                tm = _json.loads(ct.split("openmath-table:", 1)[1].strip())
                                if isinstance(tm, dict):
                                    restored_table = Region(
                                        id=resolved_rid,
                                        kind="table",
                                        page=page_num,
                                        x=x_mm,
                                        y=y_mm,
                                        width=max(w_mm, 120.0),
                                        table_name=str(tm.get("table_name") or ""),
                                        headers=[str(h) for h in (tm.get("headers") or [])],
                                        column_units=[str(u) for u in (tm.get("column_units") or [])],
                                        rows=[list(r) for r in (tm.get("rows") or [])],
                                        excel_inputs=list(tm.get("excel_inputs") or []),
                                        excel_outputs=list(tm.get("excel_outputs") or []),
                                        excel_xlsx_b64=str(tm.get("excel_xlsx_b64") or ""),
                                    )
                            except Exception:
                                restored_table = None
                        elif ct.startswith("openmath-program:"):
                            import json as _json

                            try:
                                pm = _json.loads(ct.split("openmath-program:", 1)[1].strip())
                                if isinstance(pm, dict):
                                    p_lang_raw = str(pm.get("program_lang") or "python")
                                    p_lang = p_lang_raw if p_lang_raw in ("python", "mathcad") else "python"
                                    restored_table = Region(
                                        id=resolved_rid,
                                        kind="program",
                                        page=page_num,
                                        x=x_mm,
                                        y=y_mm,
                                        width=max(w_mm, 110.0),
                                        program_lang=p_lang,  # type: ignore[arg-type]
                                        program_target=str(pm.get("program_target") or ""),
                                        program_code=str(pm.get("program_code") or ""),
                                        program_result_unit=str(pm.get("program_result_unit") or ""),
                                    )
                            except Exception:
                                restored_table = None
                        elif ct.startswith("openmath-control:"):
                            import json as _json

                            try:
                                cm = _json.loads(ct.split("openmath-control:", 1)[1].strip())
                                if isinstance(cm, dict):
                                    c_type_raw = str(cm.get("control_type") or "slider")
                                    c_type = c_type_raw if c_type_raw in ("slider", "checkbox", "combobox", "button", "textbox") else "slider"
                                    restored_table = Region(
                                        id=resolved_rid,
                                        kind="control",
                                        page=page_num,
                                        x=x_mm,
                                        y=y_mm,
                                        width=max(w_mm, 110.0),
                                        control_type=c_type,  # type: ignore[arg-type]
                                        control_var=str(cm.get("control_var") or "x_ctrl"),
                                        control_label=str(cm.get("control_label") or ""),
                                        control_value=cm.get("control_value", 0),
                                        control_unit=str(cm.get("control_unit") or ""),
                                        control_min=float(cm.get("control_min", 0.0)),
                                        control_max=float(cm.get("control_max", 100.0)),
                                        control_step=float(cm.get("control_step", 1.0)),
                                        control_options=[str(o) for o in (cm.get("control_options") or [])],
                                        control_script=str(cm.get("control_script") or ""),
                                    )
                            except Exception:
                                restored_table = None
                if restored_table is not None:
                    regions.append(restored_table)
                    continue
                ref = t_el.get("item-idref")
                txt = ""
                if ref and ref in rels:
                    txt = _read_xaml_package(zf, rels[ref])
                if not txt:
                    txt = "".join(t_el.itertext()).strip()
                regions.append(
                    Region(
                        id=resolved_rid,
                        kind="text",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=w_mm,
                        text=txt,
                        text_style="heading" if idx == 0 and len(txt) < 100 else "body",
                    )
                )
                continue

            # Embedded Picture region (<ws:picture>)
            pic_els = reg_el.xpath("./*[local-name()='picture']")
            if pic_els:
                p_el = pic_els[0]
                ref = p_el.get("item-idref")
                img_uri = ""
                caption = "Embedded Image"
                img_text = ""
                img_style = "note"
                for node in p_el:
                    if isinstance(node, etree._Comment):
                        ct = (node.text or "").strip()
                        if ct.startswith("openmath-image:"):
                            import json as _json

                            try:
                                im = _json.loads(ct.split("openmath-image:", 1)[1].strip())
                                if isinstance(im, dict):
                                    if im.get("image_caption"):
                                        caption = str(im["image_caption"])
                                    if im.get("text"):
                                        img_text = str(im["text"])
                                    ts_raw = str(im.get("text_style") or "note")
                                    if ts_raw in ("body", "heading", "subheading", "note"):
                                        img_style = ts_raw
                            except Exception:
                                pass
                if ref and ref in rels:
                    tgt = rels[ref].lstrip("/")
                    if tgt not in zf.namelist() and f"mathcad/{tgt}" in zf.namelist():
                        tgt = f"mathcad/{tgt}"
                    if tgt in zf.namelist():
                        raw_img = zf.read(tgt)
                        ext = pathlib.Path(tgt).suffix.lower().lstrip(".") or "png"
                        if ext in ("jpg", "jpeg"):
                            mime = "image/jpeg"
                        elif ext == "svg":
                            mime = "image/svg+xml"
                        else:
                            mime = f"image/{ext}"
                        img_uri = f"data:{mime};base64,{base64.b64encode(raw_img).decode('ascii')}"
                        if caption == "Embedded Image":
                            caption = pathlib.Path(tgt).name
                regions.append(
                    Region(
                        id=resolved_rid,
                        kind="text",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=w_mm,
                        text=img_text or f"[Image: {caption}]",
                        text_style=img_style,  # type: ignore[arg-type]
                        image_data_uri=img_uri,
                        image_caption=caption,
                    )
                )
                continue

            # Embedded Excel Component (<ws:excel> / <excel:excelComponent>)
            excel_els = reg_el.xpath("./*[local-name()='excel' or local-name()='excelComponent']")
            if excel_els:
                ex_el = excel_els[0]
                ref = ex_el.get("item-idref")
                if not ref:
                    et_refs = ex_el.xpath(".//*[local-name()='excelTable']/@item-idref")
                    ref = et_refs[0] if et_refs else None
                xlsx_bytes: bytes | None = None
                rows_xl: list[list[Any]] = []
                if ref and ref in rels:
                    tgt = rels[ref].lstrip("/")
                    if tgt not in zf.namelist() and f"mathcad/{tgt}" in zf.namelist():
                        tgt = f"mathcad/{tgt}"
                    if tgt in zf.namelist():
                        xlsx_bytes = zf.read(tgt)
                        try:
                            rows_xl = read_xlsx_rows(xlsx_bytes)
                        except Exception:
                            rows_xl = []

                # Extract embedded ExcelComponent input/output bindings + optional live recalculation payload
                emitted_outputs = 0
                excel_inputs: list[dict[str, str]] = []
                excel_outputs: list[dict[str, str]] = []
                if xlsx_bytes is not None:
                    import base64 as _b64

                    for sub_i, m_sub in enumerate(ex_el.xpath(".//*[local-name()='math']")):
                        m_ch = list(m_sub)
                        if not m_ch or localname(m_ch[0].tag) not in ("define", "globalDefine"):
                            continue
                        expr_sub = _parse_ml_node(m_ch[0]).strip()
                        if ":=" not in expr_sub:
                            continue
                        lhs_sub, rhs_sub = [p.strip() for p in expr_sub.split(":=", 1)]
                        # Collect input assignments into excel["..."]
                        m_in = re.match(r'^excel\["([^"]+)"\]$', lhs_sub, flags=re.IGNORECASE)
                        if m_in:
                            spec = m_in.group(1).strip()
                            sh_in, cell_in = (spec.split("!", 1) if "!" in spec else ("", spec))
                            excel_inputs.append(
                                {
                                    "sheet": sh_in.strip().strip("'\""),
                                    "cell": cell_in.strip(),
                                    "expr": rhs_sub,
                                    "unit": _extract_unit_override(m_sub) or "",
                                }
                            )
                            continue
                        if "excel[" not in rhs_sub.lower():
                            continue
                        m_out = re.match(r'^excel\["([^"]+)"\]$', rhs_sub, flags=re.IGNORECASE)
                        if m_out:
                            spec_o = m_out.group(1).strip()
                            sh_o, rng_o = (spec_o.split("!", 1) if "!" in spec_o else ("", spec_o))
                            excel_outputs.append(
                                {
                                    "name": lhs_sub,
                                    "sheet": sh_o.strip().strip("'\""),
                                    "cell_range": rng_o.strip(),
                                    "unit": _extract_unit_override(m_sub) or "",
                                }
                            )

                        def _sub_excel_ref(match: re.Match[str]) -> str:
                            raw_spec = match.group(1).strip()
                            sh_name: str = ""
                            c_rng = raw_spec
                            if "!" in raw_spec:
                                sh_name, c_rng = raw_spec.split("!", 1)
                                sh_name = sh_name.strip().strip("'\"")
                            try:
                                cell_rows = read_xlsx_rows(xlsx_bytes, sheet=sh_name, cell_range=c_rng)
                            except Exception:
                                return "0"
                            if not cell_rows:
                                return "0"
                            # Single cell -> scalar literal
                            if len(cell_rows) == 1 and len(cell_rows[0]) == 1:
                                v = cell_rows[0][0]
                                if isinstance(v, (int, float)):
                                    return repr(float(v))
                                if v == "":
                                    return "0"
                                return json.dumps(str(v))
                            row_lits = []
                            for r_vals in cell_rows:
                                row_lits.append(
                                    "["
                                    + ", ".join(
                                        repr(float(v)) if isinstance(v, (int, float)) else ("0" if v == "" else json.dumps(str(v)))
                                        for v in r_vals
                                    )
                                    + "]"
                                )
                            return "matrix([" + ", ".join(row_lits) + "])"

                        resolved_rhs = re.sub(
                            r'excel\["([^"]+)"\]',
                            _sub_excel_ref,
                            rhs_sub,
                            flags=re.IGNORECASE,
                        )
                        if resolved_rhs != rhs_sub and not excel_inputs:
                            full_expr = f"{lhs_sub} := {resolved_rhs}"
                            res_ref_sub = m_sub.get("resultRef")
                            cached_sub = None
                            if res_ref_sub and res_ref_sub in cached_results:
                                vs, us = cached_results[res_ref_sub]
                                cached_sub = EvalResult(ok=True, display_value=vs, unit=us)
                            regions.append(
                                Region(
                                    id=f"r{rid_attr}_ex{sub_i}",
                                    kind="math",
                        show_substitution=False,
                                    page=page_num,
                                    x=x_mm,
                                    y=round(y_mm + 0.01 * sub_i, 3),
                                    width=w_mm,
                                    expression=full_expr,
                                    latex=expr_to_latex(full_expr),
                                    operator="define",
                                    result_unit=_extract_unit_override(m_sub),
                                    result=cached_sub,
                                )
                            )
                            emitted_outputs += 1

                    # Verify whether our pure-Python Excel evaluator can execute every formula cleanly.
                    # If not (e.g. legacy volatile/unsupported Excel functions), fall back to cached `<v>` outputs.
                    can_recalc_live = False
                    if excel_inputs and excel_outputs:
                        try:
                            from openmath.engine.excel_component import recalculate_embedded_xlsx as _xl_probe

                            _probe = _xl_probe(xlsx_bytes, inputs=None, outputs=excel_outputs)
                            can_recalc_live = not _probe["errors"]
                        except Exception:
                            can_recalc_live = False

                    if can_recalc_live:
                        hdrs = [str(c) for c in rows_xl[0]] if rows_xl else ["Col1"]
                        body_rows = [[str(c) for c in r] for r in rows_xl[1:]] if len(rows_xl) > 1 else []
                        regions.append(
                            Region(
                                id=resolved_rid,
                                kind="table",
                                page=page_num,
                                x=x_mm,
                                y=y_mm,
                                width=max(w_mm, 120.0),
                                table_name=ex_el.get("name") or f"Excel_{rid_attr}",
                                headers=hdrs,
                                rows=body_rows,
                                excel_xlsx_b64=_b64.b64encode(xlsx_bytes).decode("ascii"),
                                excel_inputs=excel_inputs,
                                excel_outputs=excel_outputs,
                            )
                        )
                        emitted_outputs += 1
                    else:
                        for sub_i, m_sub in enumerate(ex_el.xpath(".//*[local-name()='math']")):
                            m_ch = list(m_sub)
                            if not m_ch or localname(m_ch[0].tag) not in ("define", "globalDefine"):
                                continue
                            expr_sub = _parse_ml_node(m_ch[0]).strip()
                            if ":=" not in expr_sub:
                                continue
                            lhs_sub, rhs_sub = [p.strip() for p in expr_sub.split(":=", 1)]
                            if lhs_sub.lower().startswith("excel[") or "excel[" not in rhs_sub.lower():
                                continue

                            def _sub_excel_ref_fb(match: re.Match[str]) -> str:
                                raw_spec = match.group(1).strip()
                                sh_name: str = ""
                                c_rng = raw_spec
                                if "!" in raw_spec:
                                    sh_name, c_rng = raw_spec.split("!", 1)
                                    sh_name = sh_name.strip().strip("'\"")
                                try:
                                    cell_rows = read_xlsx_rows(xlsx_bytes, sheet=sh_name, cell_range=c_rng)
                                except Exception:
                                    return "0"
                                if not cell_rows:
                                    return "0"
                                if len(cell_rows) == 1 and len(cell_rows[0]) == 1:
                                    v = cell_rows[0][0]
                                    if isinstance(v, (int, float)):
                                        return repr(float(v))
                                    return "0" if v == "" else json.dumps(str(v))
                                row_lits = [
                                    "["
                                    + ", ".join(
                                        repr(float(v)) if isinstance(v, (int, float)) else ("0" if v == "" else json.dumps(str(v)))
                                        for v in r_vals
                                    )
                                    + "]"
                                    for r_vals in cell_rows
                                ]
                                return "matrix([" + ", ".join(row_lits) + "])"

                            resolved_fb = re.sub(
                                r'excel\["([^"]+)"\]',
                                _sub_excel_ref_fb,
                                rhs_sub,
                                flags=re.IGNORECASE,
                            )
                            if resolved_fb != rhs_sub:
                                full_expr = f"{lhs_sub} := {resolved_fb}"
                                res_ref_sub = m_sub.get("resultRef")
                                cached_sub = None
                                if res_ref_sub and res_ref_sub in cached_results:
                                    vs, us = cached_results[res_ref_sub]
                                    cached_sub = EvalResult(ok=True, display_value=vs, unit=us)
                                regions.append(
                                    Region(
                                        id=f"r{rid_attr}_ex{sub_i}",
                                        kind="math",
                        show_substitution=False,
                                        page=page_num,
                                        x=x_mm,
                                        y=round(y_mm + 0.01 * sub_i, 3),
                                        width=w_mm,
                                        expression=full_expr,
                                        latex=expr_to_latex(full_expr),
                                        operator="define",
                                        result_unit=_extract_unit_override(m_sub),
                                        result=cached_sub,
                                    )
                                )
                                emitted_outputs += 1

                if emitted_outputs == 0:
                    import base64 as _b64

                    hdrs = [str(c) for c in rows_xl[0]] if rows_xl else ["Col1"]
                    body_rows = [[str(c) for c in r] for r in rows_xl[1:]] if len(rows_xl) > 1 else []
                    regions.append(
                        Region(
                            id=resolved_rid,
                            kind="table",
                            page=page_num,
                            x=x_mm,
                            y=y_mm,
                            width=max(w_mm, 120.0),
                            table_name=ex_el.get("name") or f"Excel_{rid_attr}",
                            headers=hdrs,
                            rows=body_rows,
                            excel_xlsx_b64=_b64.b64encode(xlsx_bytes).decode("ascii") if xlsx_bytes is not None else "",
                            excel_inputs=excel_inputs,
                            excel_outputs=excel_outputs,
                        )
                    )
                continue

            # Embedded cached Include Worksheet (<ws:reference item-idref="..."/> -> mathcad/include/*.xml)
            ref_els = reg_el.xpath("./*[local-name()='reference' or local-name()='include']")
            if ref_els:
                ref_id = ref_els[0].get("item-idref") or ""
                if ref_id and ref_id in rels:
                    inc_part = rels[ref_id].lstrip("/")
                    if inc_part not in zf.namelist() and f"mathcad/{inc_part}" in zf.namelist():
                        inc_part = f"mathcad/{inc_part}"
                    if inc_part in zf.namelist():
                        inc_regions = _extract_cached_include_regions(
                            zf,
                            inc_part,
                            parent_id=rid_attr,
                            page_num=page_num,
                            x_mm=x_mm,
                            y_mm=y_mm,
                            w_mm=w_mm,
                            visited={inc_part},
                        )
                        regions.extend(inc_regions)
                continue

            # Native Mathcad Prime Table (<ws:spec-table>) -> column <math><ml:define> definitions
            spec_tbl_els = reg_el.xpath("./*[local-name()='spec-table']")
            if spec_tbl_els:
                for col_i, m_col in enumerate(spec_tbl_els[0].xpath("./*[local-name()='math']")):
                    mc = list(m_col)
                    if not mc:
                        continue
                    expr_col = _parse_ml_node(mc[0]).strip()
                    if not expr_col:
                        continue
                    res_ref_c = m_col.get("resultRef")
                    cached_c = None
                    if res_ref_c and res_ref_c in cached_results:
                        vs, us = cached_results[res_ref_c]
                        cached_c = EvalResult(ok=True, display_value=vs, unit=us)
                    regions.append(
                        Region(
                            id=f"r{rid_attr}_st{col_i}",
                            kind="math",
                        show_substitution=False,
                            page=page_num,
                            x=round(x_mm + 0.01 * col_i, 3),
                            y=y_mm,
                            width=w_mm,
                            expression=expr_col,
                            latex=expr_to_latex(expr_col),
                            operator="define",
                            result_unit=_extract_unit_override(m_col),
                            result=cached_c,
                        )
                    )
                continue

            # Native Table region (<ws:table>)
            tbl_els = reg_el.xpath("./*[local-name()='table']")
            if tbl_els:
                t_el = tbl_els[0]
                t_name = t_el.get("name") or f"Table_{rid_attr}"
                t_hdrs: list[str] = []
                t_units: list[str] = []
                t_rows: list[list[Any]] = []
                for col_el in t_el.xpath(".//*[local-name()='column']"):
                    t_hdrs.append(col_el.get("name") or f"C{len(t_hdrs)+1}")
                    t_units.append(col_el.get("unit") or "")
                for row_el in t_el.xpath(".//*[local-name()='row']"):
                    cells = ["".join(c.itertext()).strip() for c in row_el.xpath("./*[local-name()='cell']")]
                    if cells:
                        t_rows.append(cells)
                if not t_hdrs and t_rows:
                    t_hdrs = [f"C{i+1}" for i in range(len(t_rows[0]))]
                regions.append(
                    Region(
                        id=resolved_rid,
                        kind="table",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=max(w_mm, 120.0),
                        table_name=t_name,
                        headers=t_hdrs,
                        column_units=t_units,
                        rows=t_rows,
                    )
                )
                continue

            # Solve block region (<ws:solveblock>)
            sb_els = reg_el.xpath("./*[local-name()='solveblock']")
            if sb_els:
                sb_reg = _parse_solveblock(sb_els[0], rid_attr, page_num, x_mm, y_mm, w_mm)
                sb_reg.id = resolved_rid
                regions.append(sb_reg)
                continue

            # Collapsible Area section (<ws:Area>)
            area_els = reg_el.xpath("./*[local-name()='Area']")
            if area_els:
                import json as _json

                a_el = area_els[0]
                a_h_px = float(a_el.get("height") or reg_el.get("height") or 264.0)
                a_title = a_el.get("name") or "Area"
                a_hide = (a_el.get("hide-on-export") or "").strip().lower() in ("true", "1")
                a_locked = (a_el.get("is-locked") or a_el.get("IsLocked") or "").strip().lower() in ("true", "1")
                a_payload = ""
                a_salt = ""
                a_iters = 200_000
                a_pcount = 0
                a_orig_id = ""
                for c_node in a_el:
                    if isinstance(c_node, etree._Comment):
                        ct = (c_node.text or "").strip()
                        if ct.startswith("openmath-area:"):
                            try:
                                meta = _json.loads(ct.split("openmath-area:", 1)[1].strip())
                                if isinstance(meta, dict):
                                    if meta.get("id"):
                                        a_orig_id = str(meta["id"]).strip()
                                    if meta.get("title"):
                                        a_title = str(meta["title"])
                                    if "hide_on_export" in meta:
                                        a_hide = bool(meta["hide_on_export"])
                                    if "locked" in meta:
                                        a_locked = bool(meta["locked"])
                                    if meta.get("encrypted_payload"):
                                        a_payload = str(meta["encrypted_payload"])
                                    if meta.get("kdf_salt"):
                                        a_salt = str(meta["kdf_salt"])
                                    if meta.get("kdf_iterations"):
                                        a_iters = int(meta["kdf_iterations"])
                                    if meta.get("protected_count") is not None:
                                        a_pcount = int(meta["protected_count"])
                            except Exception:
                                pass
                a_coll_raw = a_el.get("IsCollapsed") if a_el.get("IsCollapsed") is not None else a_el.get("is-collapsed")
                existing_rids = {r.id for r in regions}
                if a_orig_id and a_orig_id != resolved_rid and a_orig_id not in existing_rids:
                    used_rids.discard(resolved_rid)
                    resolved_area_id = _pick_rid(a_orig_id, resolved_rid)
                else:
                    resolved_area_id = resolved_rid
                regions.append(
                    Region(
                        id=resolved_area_id,
                        kind="area",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=max(w_mm, 140.0),
                        area_title=a_title,
                        area_collapsed=(a_coll_raw or "").strip().lower() in ("true", "1"),
                        area_hide_on_export=a_hide,
                        area_height_mm=round(max(20.0, a_h_px / PX_PER_MM), 2),
                        area_locked=a_locked,
                        area_encrypted_payload=a_payload,
                        area_kdf_salt=a_salt,
                        area_kdf_iterations=a_iters,
                        area_protected_count=a_pcount,
                    )
                )
                continue

            # 2D/3D Plot region (<ws:plot>)
            plot_els = reg_el.xpath("./*[local-name()='plot']")
            if plot_els:
                import json as _json

                p_el = plot_els[0]
                p_meta: dict[str, Any] = {}
                for c_node in p_el:
                    if isinstance(c_node, etree._Comment):
                        ct = (c_node.text or "").strip()
                        if ct.startswith("openmath-plot:"):
                            try:
                                parsed_pm = _json.loads(ct.split("openmath-plot:", 1)[1].strip())
                                if isinstance(parsed_pm, dict):
                                    p_meta = parsed_pm
                            except Exception:
                                pass
                title_els = p_el.xpath(".//*[local-name()='plotTitle']//text()")
                ptitle = str(p_meta.get("plot_title") or "".join(title_els).strip() or "XY Plot")
                if p_meta.get("plot_exprs"):
                    p_exprs = [str(e) for e in p_meta["plot_exprs"] if str(e).strip()] or ["x"]
                else:
                    y_eq_els = p_el.xpath(".//*[local-name()='yAxis']//*[local-name()='plotEquation']/*[local-name()='math']/*")
                    eq_els = y_eq_els or p_el.xpath(".//*[local-name()='plotEquation']/*")
                    p_exprs = [_parse_ml_node(e) for e in eq_els if _parse_ml_node(e)] or ["x"]
                p_type_raw = str(p_meta.get("plot_type") or p_el.get("plot-type") or "xy").strip().lower()
                p_type = (
                    p_type_raw
                    if p_type_raw in ("xy", "contour", "surface3d", "quiver", "polar", "histogram", "boxplot", "truss2d", "tornado", "mesh2d", "truss3d")
                    else "xy"
                )
                p_sec_exprs = [str(e) for e in (p_meta.get("plot_secondary_exprs") or []) if str(e).strip()]
                p_markers = [str(e) for e in (p_meta.get("plot_markers") or []) if str(e).strip()]
                p_styles = [dict(st) for st in (p_meta.get("plot_series_styles") or []) if isinstance(st, dict)]
                if not p_styles:
                    _mcad_dash_map = {"solid": "solid", "dash": "dashed", "dot": "dotted", "dashdot": "dashdot"}
                    for ts_node in p_el.xpath(".//*[local-name()='traces']/*[local-name()='trace']/*[local-name()='traceStyle']"):
                        st_rec: dict[str, Any] = {}
                        c_attr = (ts_node.get("color") or "").strip()
                        if re.match(r"^#[0-9A-Fa-f]{8}$", c_attr):
                            st_rec["color"] = f"#{c_attr[3:].upper()}"
                        elif re.match(r"^#[0-9A-Fa-f]{6}$", c_attr):
                            st_rec["color"] = c_attr.upper()
                        ls_attr = (ts_node.get("line-style") or "").strip().lower()
                        if ls_attr in _mcad_dash_map:
                            st_rec["dash"] = _mcad_dash_map[ls_attr]
                        lw_attr = (ts_node.get("line-weight") or "").strip()
                        if lw_attr.isdigit():
                            st_rec["width"] = float(max(1, min(5, int(lw_attr))))
                        sym_attr = (ts_node.get("symbol") or "").strip().lower()
                        _mcad_sym_map = {
                            "circle": "circle",
                            "rectangle": "square",
                            "filledrectangle": "square",
                            "square": "square",
                            "filledtriangle": "triangle",
                            "triangle": "triangle",
                        }
                        if sym_attr in _mcad_sym_map:
                            st_rec["marker"] = _mcad_sym_map[sym_attr]
                        if st_rec:
                            p_styles.append(st_rec)
                regions.append(
                    Region(
                        id=resolved_rid,
                        kind="plot",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=max(w_mm, 120.0),
                        plot_type=p_type,
                        plot_title=ptitle,
                        plot_exprs=p_exprs[:8],
                        plot_secondary_exprs=p_sec_exprs[:4],
                        plot_markers=p_markers[:8],
                        plot_series_styles=p_styles[:12],
                        plot_var=(str(p_meta.get("plot_var") or p_el.get("plot-var") or "x")).strip() or "x",
                        plot_var_y=(str(p_meta.get("plot_var_y") or p_el.get("plot-var-y") or "y")).strip() or "y",
                        x_min=(str(p_meta.get("x_min") if "x_min" in p_meta else (p_el.get("x-min") or "0"))).strip(),
                        x_max=(str(p_meta.get("x_max") if "x_max" in p_meta else (p_el.get("x-max") or "10"))).strip(),
                        y_min=(str(p_meta.get("y_min") if "y_min" in p_meta else (p_el.get("y-min") or "-3"))).strip(),
                        y_max=(str(p_meta.get("y_max") if "y_max" in p_meta else (p_el.get("y-max") or "3"))).strip(),
                        x_label=(str(p_meta["x_label"]) if "x_label" in p_meta and p_meta["x_label"] else "x"),
                        y_label=(str(p_meta["y_label"]) if "y_label" in p_meta and p_meta["y_label"] else "y"),
                        y2_label=str(p_meta.get("y2_label") or ""),
                        z_label=(str(p_meta["z_label"]) if "z_label" in p_meta and p_meta["z_label"] else "z"),
                        x_unit=(str(p_meta.get("x_unit") if "x_unit" in p_meta else (p_el.get("x-unit") or ""))).strip(),
                        y_unit=(str(p_meta.get("y_unit") if "y_unit" in p_meta else (p_el.get("y-unit") or ""))).strip(),
                        y2_unit=str(p_meta.get("y2_unit") or "").strip(),
                        z_unit=(str(p_meta.get("z_unit") if "z_unit" in p_meta else (p_el.get("z-unit") or ""))).strip(),
                        samples=int(p_meta["samples"]) if "samples" in p_meta and p_meta["samples"] is not None else 120,
                        azimuth=float(p_meta["azimuth"]) if "azimuth" in p_meta and p_meta["azimuth"] is not None else 40.0,
                        elevation=float(p_meta["elevation"]) if "elevation" in p_meta and p_meta["elevation"] is not None else 28.0,
                        annotate_extrema=bool(p_meta.get("annotate_extrema", False)),
                        project_contours=bool(p_meta.get("project_contours", False)),
                        log_x=bool(p_meta["log_x"]) if "log_x" in p_meta else ((p_el.get("log-x") or "").strip().lower() in ("true", "1")),
                        log_y=bool(p_meta["log_y"]) if "log_y" in p_meta else ((p_el.get("log-y") or "").strip().lower() in ("true", "1")),
                    )
                )
                continue

            # Math region
            math_els = reg_el.xpath("./*[local-name()='math']")
            if math_els:
                m_el = math_els[0]
                # Lossless OpenMath Control serialized as native <math><ml:define> + <!-- openmath-control: ... -->
                restored_ctrl_math: Region | None = None
                for c_node in m_el:
                    if isinstance(c_node, etree._Comment):
                        ct = (c_node.text or "").strip()
                        if ct.startswith("openmath-control:"):
                            import json as _json

                            try:
                                cm = _json.loads(ct.split("openmath-control:", 1)[1].strip())
                                if isinstance(cm, dict):
                                    c_type_raw = str(cm.get("control_type") or "slider")
                                    c_type = c_type_raw if c_type_raw in ("slider", "checkbox", "combobox", "button", "textbox") else "slider"
                                    restored_ctrl_math = Region(
                                        id=resolved_rid,
                                        kind="control",
                                        page=page_num,
                                        x=x_mm,
                                        y=y_mm,
                                        width=max(w_mm, 110.0),
                                        control_type=c_type,  # type: ignore[arg-type]
                                        control_var=str(cm.get("control_var") or "x_ctrl"),
                                        control_label=str(cm.get("control_label") or ""),
                                        control_value=cm.get("control_value", 0),
                                        control_unit=str(cm.get("control_unit") or ""),
                                        control_min=float(cm.get("control_min", 0.0)),
                                        control_max=float(cm.get("control_max", 100.0)),
                                        control_step=float(cm.get("control_step", 1.0)),
                                        control_options=[str(o) for o in (cm.get("control_options") or [])],
                                        control_script=str(cm.get("control_script") or ""),
                                    )
                            except Exception:
                                restored_ctrl_math = None
                if restored_ctrl_math is not None:
                    regions.append(restored_ctrl_math)
                    continue
                m_children = [ch for ch in m_el if isinstance(ch.tag, str)]
                if not m_children:
                    continue
                # Respect Mathcad Prime `disable-calc="true"` (documentation/reference formulas must not overwrite live variables)
                if (m_el.get("disable-calc") or "").strip().lower() in ("true", "1"):
                    try:
                        d_txt = _parse_ml_node(m_children[0]).strip()
                    except Exception:
                        d_txt = ""
                    if d_txt:
                        regions.append(
                            Region(
                                id=resolved_rid,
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
                res_ref = m_el.get("resultRef")
                root_expr_el = m_children[0]
                root_tag = localname(root_expr_el.tag)

                # Detect native <ml:program> inside <ml:define>
                if root_tag == "define" and len(root_expr_el) >= 2:
                    rhs_node = root_expr_el[1]
                    rhs_tag = localname(rhs_node.tag)
                    inner_rhs = rhs_node[0] if (rhs_tag == "eval" and len(rhs_node)) else rhs_node
                    inner_tag = localname(inner_rhs.tag)
                    target_preview = _parse_ml_node(root_expr_el[0]).strip()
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
                        target_name = target_preview
                        prog_lines = _parse_program_node(prog_node)
                        regions.append(
                            Region(
                                id=resolved_rid,
                                kind="program",
                                page=page_num,
                                x=x_mm,
                                y=y_mm,
                                width=w_mm,
                                program_lang="mathcad",
                                program_target=target_name,
                                program_code="\n".join(prog_lines),
                                program_result_unit=_extract_unit_override(m_el),
                            )
                        )
                        continue

                expr_str = _parse_ml_node(root_expr_el).strip()
                unit_override = _extract_unit_override(m_el)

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

                cached = None
                if res_ref and res_ref in cached_results:
                    val_s, u_s = cached_results[res_ref]
                    cached = EvalResult(ok=True, display_value=val_s, unit=u_s)

                # Non-evaluating inline math mentions inside text FlowDocument blocks (e.g. "Solve for k"
                # with bare <ml:id>k</ml:id>, no define/eval/symEval and no cached result) are descriptive
                # prose symbols in PTC Mathcad Prime rather than active evaluation regions.
                if (
                    reg_el.get("text-caret-position") is not None
                    and root_tag not in ("define", "globalDefine", "eval", "symEval")
                    and cached is None
                ):
                    continue

                regions.append(
                    Region(
                        id=resolved_rid,
                        kind="math",
                        show_substitution=False,
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=w_mm,
                        expression=expr_str,
                        latex=expr_to_latex(expr_str),
                        operator=operator,
                        result_unit=unit_override,
                        alias=alias_name,
                        alias_role=alias_role,  # type: ignore[arg-type]
                        result=cached,
                    )
                )
                continue

    # Remap bare contextual `g` (not explicitly wrapped in `__om_unit__("g")`, not user-defined)
    # to standard gravity `g_0` (9.80665 m/s^2), matching PTC Mathcad Prime semantics.
    mcdx_user_defined: set[str] = set()
    for reg in regions:
        if reg.kind == "math" and reg.expression and ":=" in reg.expression:
            lhs_part = reg.expression.split(":=", 1)[0].strip()
            if lhs_part.startswith("matrix(") and lhs_part.endswith(")"):
                for cell_nm in re.findall(r"[^\W\d_]\w*", lhs_part):
                    if cell_nm != "matrix":
                        mcdx_user_defined.add(cell_nm)
                continue
            fn_m = re.match(r"^([^\W\d_]\w*)\s*\(([^)]*)\)$", lhs_part)
            if fn_m:
                mcdx_user_defined.add(fn_m.group(1))
                for arg_nm in fn_m.group(2).split(","):
                    arg_c = arg_nm.strip()
                    if arg_c:
                        mcdx_user_defined.add(arg_c)
            else:
                base_nm = lhs_part.split("[", 1)[0].strip().lstrip("(").rstrip(")")
                if base_nm:
                    mcdx_user_defined.add(base_nm)
        elif reg.kind == "program":
            if reg.program_target:
                pt = reg.program_target.strip()
                if pt.startswith("matrix(") and pt.endswith(")"):
                    for cell_nm in re.findall(r"[^\W\d_]\w*", pt):
                        if cell_nm != "matrix":
                            mcdx_user_defined.add(cell_nm)
                else:
                    fn_m = re.match(r"^([^\W\d_]\w*)\s*\(([^)]*)\)$", pt)
                    if fn_m:
                        mcdx_user_defined.add(fn_m.group(1))
                        for arg_nm in fn_m.group(2).split(","):
                            arg_c = arg_nm.strip()
                            if arg_c:
                                mcdx_user_defined.add(arg_c)
                    else:
                        mcdx_user_defined.add(pt.split("[", 1)[0].strip())
        elif reg.kind == "solve":
            mcdx_user_defined.update(reg.guesses.keys())
            mcdx_user_defined.update(reg.targets)
            if reg.solve_target:
                mcdx_user_defined.add(reg.solve_target)
            if reg.solve_func_name and reg.solve_func_name != "matrix" and not reg.solve_func_name.startswith("matrix("):
                mcdx_user_defined.add(reg.solve_func_name)
            for sfp in reg.solve_func_params:
                for cell_nm in re.findall(r"[^\W\d_]\w*", sfp):
                    if cell_nm != "matrix":
                        mcdx_user_defined.add(cell_nm)
    if "g" not in mcdx_user_defined:
        _str_or_g_re = re.compile(r"""("[^"\\]*(?:\\.[^"\\]*)*"|'[^'\\]*(?:\\.[^'\\]*)*')|(?<![\w."])g(?![\w("])""")
        _prog_local_g_re = re.compile(
            r"(?:^|\n)\s*(?:g(?:\s*\[[^\]]+\])?(?:\s*\([^)]*\))?\s*(?:←|:=)|for\s+g\s+(?:in|∈)\b|matrix\s*\([^)]*\bg\b[^)]*\)\s*(?:←|:=))"
        )

        def _replace_bare_g(src: str) -> str:
            if "g" not in src:
                return src
            return _str_or_g_re.sub(lambda m: m.group(1) if m.group(1) is not None else "g_0", src)

        for reg in regions:
            if reg.kind == "math" and reg.expression:
                new_e = _replace_bare_g(reg.expression)
                if new_e != reg.expression:
                    reg.expression = new_e
                    reg.latex = expr_to_latex(new_e)
            elif reg.kind == "program" and reg.program_code:
                if not _prog_local_g_re.search(reg.program_code):
                    reg.program_code = _replace_bare_g(reg.program_code)

    return Worksheet(
        title=title,
        author=author,
        page_settings=page_settings,
        regions=regions,
        metadata={"source_format": "mcdx", "source_file": p.name, "unit_system": unit_system},
    )


def inspect_mcdx(path: str | pathlib.Path) -> dict[str, Any]:
    """Inspect an .mcdx archive and return structured metadata, regions, and automation aliases."""
    p = pathlib.Path(path).resolve()
    ws = read_mcdx(p)
    with zipfile.ZipFile(p, "r") as zf:
        entries = zf.namelist()
    return {
        "file": p.name,
        "size_bytes": p.stat().st_size,
        "zip_entries_count": len(entries),
        "zip_entries": entries,
        "title": ws.title,
        "author": ws.author,
        "regions_count": len(ws.regions),
        "inputs_aliases": [r.alias for r in ws.regions if r.alias and r.alias_role == "input"],
        "outputs_aliases": [r.alias for r in ws.regions if r.alias and r.alias_role == "output"],
        "math_expressions": [r.expression for r in ws.regions if r.kind == "math"],
        "text_snippets": [r.text[:140] for r in ws.regions if r.kind == "text" and r.text],
    }

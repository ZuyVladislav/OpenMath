"""PTC Mathcad Prime (.mcdx) OPC/XML reader and inspector.

Parses real PTC Mathcad Prime `.mcdx` archives (ZIP + `worksheet.xml`, `result.xml`,
`integration.xml`, `presentation.xml`, `XamlPackage` text regions) into live OpenMath
`Worksheet` models without requiring PTC Mathcad to be installed.
"""

from __future__ import annotations

import base64
import io
import pathlib
import zipfile
from typing import Any

from lxml import etree

from openmath.engine.excel_io import read_xlsx_rows
from openmath.engine.latex_parser import expr_to_latex
from openmath.mcdx.namespaces import A4_HEIGHT_PX, PX_PER_MM, localname
from openmath.models import EvalResult, PageSettings, Region, Worksheet


_CONSTANT_LABEL_MAP = {
    "c": "c_0",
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
    "∞": "inf",
}


def _extract_id_text(el: etree._Element) -> str:
    """Extract identifier name from <ml:id>, preserving Mathcad subscript and CONSTANT label semantics."""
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
    if (el.get("labels") or "").upper() == "CONSTANT" and name in _CONSTANT_LABEL_MAP:
        return _CONSTANT_LABEL_MAP[name]
    if name == "∞":
        return "inf"
    return name


def _parse_ml_node(el: etree._Element | None) -> str:
    """Recursively translate a Mathcad Prime <ml:*> XML node into a canonical OpenMath expression."""
    if el is None:
        return ""
    tag = localname(el.tag)

    if tag == "real":
        return (el.text or "0").strip()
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

    if tag == "localDefine":
        children = list(el)
        if len(children) >= 2:
            return f"{_parse_ml_node(children[0])} ← {_parse_ml_node(children[1])}"
        return ""

    if tag == "break":
        return "break"
    if tag == "continue":
        return "continue"

    if tag == "define" or tag == "globalDefine":
        children = list(el)
        if len(children) >= 2:
            lhs = _parse_ml_node(children[0])
            rhs_el = children[1]
            # Mathcad idiom `m := m` where RHS has labels="UNIT" resets variable back to physical unit
            if (
                localname(rhs_el.tag) == "id"
                and "UNIT" in (rhs_el.get("labels") or "").upper()
                and _extract_id_text(rhs_el) == lhs.strip()
            ):
                return f'{lhs} := __om_unit__("{lhs.strip()}")'
            if localname(rhs_el.tag) == "eval":
                rhs_children = list(rhs_el)
                rhs_expr = _parse_ml_node(rhs_children[0]) if rhs_children else ""
                return f"{lhs} := {rhs_expr}"
            rhs = _parse_ml_node(rhs_el)
            return f"{lhs} := {rhs}"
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
        if len(children) >= 2:
            return f"{_parse_ml_node(children[0])} -> {_parse_ml_node(children[1])}"
        if children:
            return f"{_parse_ml_node(children[0])} -> simplify"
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
            val_s = _parse_ml_node(args[0])
            unit_s = _parse_ml_node(args[1])
            return f"{val_s} * {unit_s}"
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
        if op_tag == "summation" and len(args) >= 1:
            # Mathcad <ml:apply><ml:summation/><ml:lambda><ml:boundVars>v</ml:boundVars><body/></ml:lambda>[<upperBound>][<lowerBound>]</ml:apply>
            lam = args[0]
            var_s = ""
            body_s = ""
            if localname(lam.tag) == "lambda":
                lch = list(lam)
                if len(lch) >= 2:
                    var_s = _parse_ml_node(lch[0]).strip()
                    body_s = _parse_ml_node(lch[1]).strip()
            else:
                body_s = _parse_ml_node(lam).strip()
            lo_s, hi_s = "", ""
            for extra in args[1:]:
                et = localname(extra.tag)
                if et == "lowerBound":
                    lo_s = _parse_ml_node(extra[0]).strip() if len(extra) else ""
                elif et == "upperBound":
                    hi_s = _parse_ml_node(extra[0]).strip() if len(extra) else ""
            if not var_s:
                return f"sum_vec({body_s})"
            if lo_s and hi_s:
                return f"summation({body_s}, {var_s}, {lo_s}, {hi_s})"
            return f"summation({body_s}, {var_s})"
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
        if op_tag == "integral":
            # Definite integral
            if len(args) >= 3:
                return f"integrate({_parse_ml_node(args[0])}, x, {_parse_ml_node(args[1])}, {_parse_ml_node(args[2])})"
        # Generic fallback
        rendered = ", ".join(_parse_ml_node(a) for a in args)
        return f"{op_tag}({rendered})"

    if tag == "sequence":
        return ", ".join(_parse_ml_node(ch) for ch in el)

    if tag == "unitOverride":
        children = list(el)
        if not children or localname(children[0].tag) == "placeholder":
            return ""
        return _parse_ml_node(children[0])

    # Fallback: parse children
    parts = [_parse_ml_node(ch) for ch in el]
    return " ".join(p for p in parts if p)


def _extract_unit_override(math_el: etree._Element) -> str:
    """Extract display unit from <ml:unitOverride> inside a <math> region."""
    for uo in math_el.xpath(".//*[local-name()='unitOverride']"):
        u = _parse_ml_node(uo).strip()
        if u:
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
                    doc = etree.fromstring(nzf.read(name))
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
    root = etree.fromstring(zf.read(rels_path))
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
    root = etree.fromstring(zf.read("mathcad/integration.xml"))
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
    root = etree.fromstring(zf.read("mathcad/result.xml"))
    out: dict[str, tuple[str, str]] = {}
    for rd in root.xpath(".//*[local-name()='resultData']"):
        rid = rd.get("result-id")
        if rid is None:
            continue
        reals = rd.xpath(".//*[local-name()='real']")
        units = rd.xpath(".//*[local-name()='unitReference']")
        val_s = reals[0].text.strip() if reals and reals[0].text else ""
        unit_parts = []
        for u in units:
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
        if val_s:
            out[rid] = (val_s, "*".join(unit_parts))
    return out


def _iter_regions(container: etree._Element, y_offset: float = 0.0) -> list[tuple[etree._Element, float]]:
    """Flatten top-level <region> elements, descending into collapsible <Area> containers with accumulated top offset."""
    found: list[tuple[etree._Element, float]] = []
    for reg in container.xpath("./*[local-name()='region']"):
        reg_top = float(reg.get("top") or 0.0) + y_offset
        area_regions = reg.xpath("./*[local-name()='Area']/*[local-name()='regions']")
        if area_regions:
            found.extend(_iter_regions(area_regions[0], y_offset=reg_top))
        else:
            found.append((reg, reg_top))
    return found


def _parse_program_node(prog_el: etree._Element, indent: int = 0) -> list[str]:
    """Translate a Mathcad Prime <ml:program> element into OpenMath Mathcad program lines."""
    lines: list[str] = []
    pad = " " * indent
    for stmt in prog_el:
        tag = localname(stmt.tag)
        ch = list(stmt)
        if tag == "localDefine" and len(ch) >= 2:
            lines.append(f"{pad}{_parse_ml_node(ch[0])} ← {_parse_ml_node(ch[1])}")
        elif tag == "return" and ch:
            lines.append(f"{pad}return {_parse_ml_node(ch[0])}")
        elif tag == "if" and len(ch) >= 2:
            cond = _parse_ml_node(ch[0])
            lines.append(f"{pad}if {cond}")
            if localname(ch[1].tag) == "program":
                lines.extend(_parse_program_node(ch[1], indent + 4))
            else:
                lines.append(f"{pad}    {_parse_ml_node(ch[1])}")
            for extra in ch[2:]:
                etag = localname(extra.tag)
                if etag == "else":
                    lines.append(f"{pad}else")
                    ech = list(extra)
                    if ech and localname(ech[0].tag) == "program":
                        lines.extend(_parse_program_node(ech[0], indent + 4))
                    elif ech:
                        lines.append(f"{pad}    {_parse_ml_node(ech[0])}")
        elif tag == "for" and len(ch) >= 3:
            var_s = _parse_ml_node(ch[0])
            iter_s = _parse_ml_node(ch[1])
            lines.append(f"{pad}for {var_s} in {iter_s}")
            if localname(ch[2].tag) == "program":
                lines.extend(_parse_program_node(ch[2], indent + 4))
            else:
                lines.append(f"{pad}    {_parse_ml_node(ch[2])}")
        elif tag == "while" and len(ch) >= 2:
            lines.append(f"{pad}while {_parse_ml_node(ch[0])}")
            if localname(ch[1].tag) == "program":
                lines.extend(_parse_program_node(ch[1], indent + 4))
            else:
                lines.append(f"{pad}    {_parse_ml_node(ch[1])}")
        else:
            s = _parse_ml_node(stmt).strip()
            if s:
                lines.append(f"{pad}{s}")
    return lines


def _parse_solveblock(sb_el: etree._Element, reg_id: str, page_num: int, x_mm: float, y_mm: float, w_mm: float) -> Region:
    """Translate a Mathcad Prime <ws:solveblock> into a native OpenMath Solve Block Region."""
    guesses: dict[str, str] = {}
    constraints: list[str] = []
    targets: list[str] = []
    target_units: dict[str, str] = {}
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
        if "guess" in cat:
            if ":=" in expr:
                k, v = expr.split(":=", 1)
                guesses[k.strip()] = v.strip()
        elif "constraint" in cat:
            constraints.append(expr.replace("==", "="))
        elif "solver" in cat:
            low = expr.lower()
            if "minimize" in low:
                mode = "minimize"
            elif "maximize" in low:
                mode = "maximize"
            uo = _extract_unit_override(math_els[0])
            import re as _re
            if ":=" in expr:
                lhs_s = expr.split(":=", 1)[0].strip()
                fm = _re.match(r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\(([^)]+)\)$", lhs_s)
                if fm:
                    func_name = fm.group(1)
                    func_params = [p.strip() for p in fm.group(2).split(",") if p.strip()]
            # Extract target variable names inside Find(x, y)
            m = _re.search(r"(?:find|minimize|maximize)\s*\(([^)]+)\)", expr, _re.IGNORECASE)
            if m:
                t_list = [t.strip() for t in m.group(1).split(",") if t.strip()]
                targets.extend(t_list)
                if uo and len(t_list) == 1:
                    target_units[t_list[0]] = uo

    if not targets:
        targets = list(guesses.keys())

    return Region(
        id=f"r{reg_id}",
        kind="solve",
        page=page_num,
        x=x_mm,
        y=y_mm,
        width=w_mm,
        solve_mode=mode,  # type: ignore[arg-type]
        solve_func_name=func_name,
        solve_func_params=func_params,
        guesses=guesses,
        constraints=constraints,
        targets=targets,
        target_units=target_units,
    )


def _read_header_footer_text(zf: zipfile.ZipFile, part_name: str, rels_name: str) -> str:
    if part_name not in zf.namelist():
        return ""
    rels = _parse_rels(zf, rels_name)
    root = etree.fromstring(zf.read(part_name))
    parts: list[str] = []
    for t_el in root.xpath(".//*[local-name()='text']"):
        ref = t_el.get("item-idref")
        txt = _read_xaml_package(zf, rels[ref]) if (ref and ref in rels) else "".join(t_el.itertext()).strip()
        if txt:
            parts.append(txt)
    return " | ".join(parts)


def read_mcdx(path: str | pathlib.Path) -> Worksheet:
    """Import a PTC Mathcad Prime `.mcdx` file into an OpenMath `Worksheet`."""
    p = pathlib.Path(path).resolve()
    with zipfile.ZipFile(p, "r") as zf:
        rels = _parse_rels(zf, "mathcad/_rels/worksheet.xml.rels")
        aliases = _parse_integration(zf)
        cached_results = _parse_cached_results(zf)

        # Page settings from presentation.xml
        page_settings = PageSettings()
        if "mathcad/settings/presentation.xml" in zf.namelist():
            pres = etree.fromstring(zf.read("mathcad/settings/presentation.xml"))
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

        if "mathcad/settings/calculation.xml" in zf.namelist():
            calc = etree.fromstring(zf.read("mathcad/settings/calculation.xml"))
            biv = calc.xpath(".//*[local-name()='builtInVariables']")
            if biv and biv[0].get("array-origin"):
                try:
                    page_settings.origin = int(biv[0].get("array-origin", "0"))
                except ValueError:
                    pass

        page_settings.header_text = _read_header_footer_text(zf, "mathcad/header.xml", "mathcad/_rels/header.xml.rels")
        page_settings.footer_text = _read_header_footer_text(zf, "mathcad/footer.xml", "mathcad/_rels/footer.xml.rels")

        # Metadata from docProps/core.xml
        author = ""
        title = p.stem
        if "docProps/core.xml" in zf.namelist():
            core = etree.fromstring(zf.read("docProps/core.xml"))
            cr = core.xpath(".//*[local-name()='creator']")
            if cr and cr[0].text:
                author = cr[0].text.strip()
            tl = core.xpath(".//*[local-name()='title']")
            if tl and tl[0].text:
                title = tl[0].text.strip()

        regions: list[Region] = []
        ws_root = etree.fromstring(zf.read("mathcad/worksheet.xml"))
        regs_containers = ws_root.xpath("./*[local-name()='regions']")
        region_els = _iter_regions(regs_containers[0]) if regs_containers else []

        for idx, (reg_el, top_px) in enumerate(region_els):
            rid_attr = reg_el.get("region-id") or str(idx)
            left_px = float(reg_el.get("left") or 0.0)
            width_px = float(reg_el.get("actualWidth") or reg_el.get("width") or 400.0)

            page_num = max(1, int(top_px // A4_HEIGHT_PX) + 1)
            y_mm = round((top_px % A4_HEIGHT_PX) / PX_PER_MM, 2)
            x_mm = round(left_px / PX_PER_MM, 2)
            w_mm = round(max(30.0, min(width_px / PX_PER_MM, 185.0)), 2)

            alias_name, alias_role = aliases.get(rid_attr, (None, None))

            # Text region
            text_els = reg_el.xpath("./*[local-name()='text']")
            if text_els:
                t_el = text_els[0]
                ref = t_el.get("item-idref")
                txt = ""
                if ref and ref in rels:
                    txt = _read_xaml_package(zf, rels[ref])
                if not txt:
                    txt = "".join(t_el.itertext()).strip()
                regions.append(
                    Region(
                        id=f"r{rid_attr}",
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
                if ref and ref in rels:
                    tgt = rels[ref].lstrip("/")
                    if tgt not in zf.namelist() and f"mathcad/{tgt}" in zf.namelist():
                        tgt = f"mathcad/{tgt}"
                    if tgt in zf.namelist():
                        raw_img = zf.read(tgt)
                        ext = pathlib.Path(tgt).suffix.lower().lstrip(".") or "png"
                        mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
                        img_uri = f"data:{mime};base64,{base64.b64encode(raw_img).decode('ascii')}"
                        caption = pathlib.Path(tgt).name
                regions.append(
                    Region(
                        id=f"r{rid_attr}",
                        kind="text",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=w_mm,
                        text=f"[Image: {caption}]",
                        text_style="note",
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
                rows_xl: list[list[Any]] = []
                if ref and ref in rels:
                    tgt = rels[ref].lstrip("/")
                    if tgt not in zf.namelist() and f"mathcad/{tgt}" in zf.namelist():
                        tgt = f"mathcad/{tgt}"
                    if tgt in zf.namelist():
                        try:
                            rows_xl = read_xlsx_rows(zf.read(tgt))
                        except Exception:
                            rows_xl = []
                hdrs = [str(c) for c in rows_xl[0]] if rows_xl else ["Col1"]
                body_rows = [[str(c) for c in r] for r in rows_xl[1:]] if len(rows_xl) > 1 else []
                regions.append(
                    Region(
                        id=f"r{rid_attr}",
                        kind="table",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=max(w_mm, 120.0),
                        table_name=ex_el.get("name") or f"Excel_{rid_attr}",
                        headers=hdrs,
                        rows=body_rows,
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
                        id=f"r{rid_attr}",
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
                regions.append(_parse_solveblock(sb_els[0], rid_attr, page_num, x_mm, y_mm, w_mm))
                continue

            # 2D Plot region (<ws:plot>)
            plot_els = reg_el.xpath("./*[local-name()='plot']")
            if plot_els:
                p_el = plot_els[0]
                title_els = p_el.xpath(".//*[local-name()='plotTitle']//text()")
                ptitle = "".join(title_els).strip() or "XY Plot"
                eq_els = p_el.xpath(".//*[local-name()='plotEquation']/*")
                p_exprs = [_parse_ml_node(e) for e in eq_els if _parse_ml_node(e)] or ["x"]
                regions.append(
                    Region(
                        id=f"r{rid_attr}",
                        kind="plot",
                        page=page_num,
                        x=x_mm,
                        y=y_mm,
                        width=max(w_mm, 120.0),
                        plot_title=ptitle,
                        plot_exprs=p_exprs[:4],
                        plot_var="x",
                    )
                )
                continue

            # Math region
            math_els = reg_el.xpath("./*[local-name()='math']")
            if math_els:
                m_el = math_els[0]
                res_ref = m_el.get("resultRef")
                m_children = list(m_el)
                if not m_children:
                    continue
                root_expr_el = m_children[0]
                root_tag = localname(root_expr_el.tag)

                # Detect native <ml:program> inside <ml:define>
                if root_tag == "define" and len(root_expr_el) >= 2:
                    rhs_node = root_expr_el[1]
                    prog_node = rhs_node if localname(rhs_node.tag) == "program" else (
                        rhs_node[0] if localname(rhs_node.tag) == "eval" and len(rhs_node) and localname(rhs_node[0].tag) == "program" else None
                    )
                    if prog_node is not None:
                        target_name = _parse_ml_node(root_expr_el[0]).strip()
                        prog_lines = _parse_program_node(prog_node)
                        regions.append(
                            Region(
                                id=f"r{rid_attr}",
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
                if root_tag in ("define", "globalDefine"):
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

                regions.append(
                    Region(
                        id=f"r{rid_attr}",
                        kind="math",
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

    return Worksheet(
        title=title,
        author=author,
        page_settings=page_settings,
        regions=regions,
        metadata={"source_format": "mcdx", "source_file": p.name},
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

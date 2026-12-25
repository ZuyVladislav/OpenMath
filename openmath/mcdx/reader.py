"""PTC Mathcad Prime (.mcdx) OPC/XML reader and inspector.

Parses real PTC Mathcad Prime `.mcdx` archives (ZIP + `worksheet.xml`, `result.xml`,
`integration.xml`, `presentation.xml`, `XamlPackage` text regions) into live OpenMath
`Worksheet` models without requiring PTC Mathcad to be installed.
"""

from __future__ import annotations

import io
import pathlib
import zipfile
from typing import Any

from lxml import etree

from openmath.engine.latex_parser import expr_to_latex
from openmath.mcdx.namespaces import A4_HEIGHT_PX, PX_PER_MM, localname
from openmath.models import EvalResult, PageSettings, Region, Worksheet


def _extract_id_text(el: etree._Element) -> str:
    """Extract identifier name from <ml:id>, preserving Mathcad subscript conventions."""
    # Mathcad Prime sometimes embeds subscript in child elements or plain text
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
    return "".join(parts).strip()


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
        return _extract_id_text(el)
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
        vals = [_parse_ml_node(ch) for ch in el]
        # Mathcad Prime stores matrix entries in column-major order
        grid: list[list[str]] = [["" for _ in range(cols)] for _ in range(rows)]
        idx = 0
        for c in range(cols):
            for r in range(rows):
                if idx < len(vals):
                    grid[r][c] = vals[idx]
                    idx += 1
        if cols == 1:
            return "matrix([" + ", ".join(f"[{grid[r][0]}]" for r in range(rows)) + "])"
        row_strs = ["[" + ", ".join(row) + "]" for row in grid]
        return "matrix([" + ", ".join(row_strs) + "])"

    if tag == "define":
        children = list(el)
        if len(children) >= 2:
            lhs = _parse_ml_node(children[0])
            rhs_el = children[1]
            if localname(rhs_el.tag) == "eval":
                rhs_children = list(rhs_el)
                rhs_expr = _parse_ml_node(rhs_children[0]) if rhs_children else ""
                return f"{lhs} := {rhs_expr}"
            rhs = _parse_ml_node(rhs_el)
            return f"{lhs} := {rhs}"
        return ""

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
            return f"({_parse_ml_node(args[1])})**(1/({_parse_ml_node(args[0])}))"
        if op_tag == "absval" and len(args) == 1:
            return f"abs({_parse_ml_node(args[0])})"
        if op_tag == "transpose" and len(args) == 1:
            return f"transpose({_parse_ml_node(args[0])})"
        if op_tag == "determinant" and len(args) == 1:
            return f"det({_parse_ml_node(args[0])})"
        if op_tag == "crossProduct" and len(args) == 2:
            return f"cross({_parse_ml_node(args[0])}, {_parse_ml_node(args[1])})"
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


def _iter_regions(container: etree._Element) -> list[etree._Element]:
    """Flatten top-level <region> elements, descending into collapsible <Area> containers."""
    found: list[etree._Element] = []
    for reg in container.xpath("./*[local-name()='region']"):
        area_regions = reg.xpath("./*[local-name()='Area']/*[local-name()='regions']")
        if area_regions:
            found.extend(_iter_regions(area_regions[0]))
        else:
            found.append(reg)
    return found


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

        for idx, reg_el in enumerate(region_els):
            rid_attr = reg_el.get("region-id") or str(idx)
            top_px = float(reg_el.get("top") or 0.0)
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
                expr_str = _parse_ml_node(root_expr_el).strip()
                unit_override = _extract_unit_override(m_el)

                operator = "eval"
                if root_tag == "define":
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

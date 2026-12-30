"""SMath Studio (.sm XML) importer for OpenMath (pure lxml.etree, zero external/GPL deps).

Parses standard SMath Studio XML worksheets (`<regions><region><math><input><e ...>` in Reverse
Polish Notation) into native OpenMath ``Worksheet`` models:
- Definitions (`:`), evaluations (`=`), arithmetic (`+`, `-`, `*`, `/`, `^`), unary minus
- Physical units (`style="unit"` or leading `'mm`, `'m`, `'kN`, `'MPa`, `'N`, `'s`, `'kg`, `'deg`, etc.)
- Unit display overrides from `<contract>`
- Built-in & user functions (`sqrt`, `sin`, `cos`, `abs`, `ln`, `log`, `if`, etc.)
- Matrices & vectors (`mat`), indexing (`el`), explicit parentheses (`bracket`)
- Text regions (`<text>`) with automatic heading/body classification
"""

from __future__ import annotations

import pathlib
from dataclasses import dataclass
from typing import Any

from lxml import etree

from openmath.models import PageSettings, Region, Worksheet

_UNIT_REPLACEMENTS: dict[str, str] = {
    "°": "deg",
    "Ω": "ohm",
    "μm": "um",
    "µm": "um",
    "μF": "uF",
    "µF": "uF",
    "м": "m",
    "мм": "mm",
    "см": "cm",
    "Н": "N",
    "кН": "kN",
    "Па": "Pa",
    "кПа": "kPa",
    "МПа": "MPa",
    "ГПа": "GPa",
    "кг": "kg",
    "с": "s",
    "Вт": "W",
    "кВт": "kW",
    "град": "deg",
}

_FUNC_MAP: dict[str, str] = {
    "sqrt": "sqrt",
    "sin": "sin",
    "cos": "cos",
    "tan": "tan",
    "tg": "tan",
    "asin": "asin",
    "acos": "acos",
    "atan": "atan",
    "abs": "abs",
    "ln": "ln",
    "log10": "log10",
    "exp": "exp",
    "round": "round",
    "ceil": "ceil",
    "floor": "floor",
    "min": "min",
    "max": "max",
    "det": "det",
    "transpose": "transpose",
    "if": "if_cond",
}

_OP_PRECEDENCE: dict[str, int] = {
    ":": 5,
    "=": 5,
    "==": 10,
    "!=": 10,
    "<=": 10,
    ">=": 10,
    "<": 10,
    ">": 10,
    "+": 20,
    "-": 20,
    "*": 40,
    "/": 40,
    "^": 60,
}

_CMP_NORMALIZE: dict[str, str] = {
    "≡": "==",
    "≠": "!=",
    "≤": "<=",
    "≥": ">=",
}


@dataclass(slots=True)
class _StackNode:
    text: str
    prec: int = 100
    is_unit: bool = False
    is_number: bool = False


def _local_tag(el: etree._Element) -> str:
    tag = str(el.tag)
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _norm_unit_token(raw: str) -> str:
    s = (raw or "").strip()
    if s.startswith("'"):
        s = s[1:].strip()
    return _UNIT_REPLACEMENTS.get(s, s)


def _wrap(node: _StackNode, parent_prec: int, *, right_non_assoc: bool = False) -> str:
    if node.prec < parent_prec or (right_non_assoc and node.prec == parent_prec):
        return f"({node.text})"
    return node.text


def _rpn_elements_to_expr(elements: list[etree._Element]) -> tuple[str, str]:
    """Convert SMath RPN `<e>` elements into `(openmath_expr, detected_operator)`.

    Returns ``(expr_str, op_kind)`` where ``op_kind`` is ``'define'``, ``'eval'``, or ``'expr'``.
    """
    stack: list[_StackNode] = []
    detected_op = "expr"

    for el in elements:
        if _local_tag(el) != "e":
            continue
        etype = (el.get("type") or "").strip().lower()
        style = (el.get("style") or "").strip().lower()
        raw_txt = (el.text or "").strip()

        if etype == "operand":
            if style == "unit" or raw_txt.startswith("'"):
                u_tok = _norm_unit_token(raw_txt)
                stack.append(_StackNode(text=u_tok, prec=100, is_unit=True))
            else:
                if raw_txt == "π":
                    raw_txt = "pi"
                is_num = False
                try:
                    float(raw_txt)
                    is_num = True
                except ValueError:
                    pass
                stack.append(_StackNode(text=raw_txt, prec=100, is_number=is_num))

        elif etype == "bracket":
            if stack:
                top = stack.pop()
                stack.append(_StackNode(text=f"({top.text})", prec=100, is_unit=top.is_unit))

        elif etype == "operator":
            argc = int(el.get("args") or "2")
            op = _CMP_NORMALIZE.get(raw_txt, raw_txt)

            if argc == 1:
                if not stack:
                    continue
                a = stack.pop()
                if op == "-":
                    stack.append(_StackNode(text=f"-{_wrap(a, 70)}", prec=70, is_number=a.is_number))
                elif op == "!":
                    stack.append(_StackNode(text=f"factorial({a.text})", prec=100))
                else:
                    stack.append(_StackNode(text=f"{op}{_wrap(a, 70)}", prec=70))
            elif argc == 2:
                if len(stack) < 2:
                    continue
                rhs = stack.pop()
                lhs = stack.pop()

                if op == ":":
                    detected_op = "define"
                    stack.append(_StackNode(text=f"{lhs.text} := {rhs.text}", prec=5))
                elif op == "=":
                    detected_op = "eval"
                    stack.append(_StackNode(text=f"{lhs.text} =", prec=5))
                elif op == "*" and rhs.is_unit and (lhs.is_number or lhs.prec >= 40):
                    # Combine value/unit cleanly: `6 * 'm` -> `6 m`, `'kN * 'm` -> `kN*m`
                    if lhs.is_unit:
                        stack.append(_StackNode(text=f"{lhs.text}*{rhs.text}", prec=45, is_unit=True))
                    elif lhs.is_number:
                        stack.append(_StackNode(text=f"{lhs.text} {rhs.text}", prec=45, is_unit=False))
                    else:
                        stack.append(_StackNode(text=f"{_wrap(lhs, 40)} * {rhs.text}", prec=40))
                elif op == "/" and lhs.is_unit and rhs.is_unit:
                    stack.append(_StackNode(text=f"{lhs.text}/{rhs.text}", prec=45, is_unit=True))
                elif op == "/" and rhs.is_unit and " " in lhs.text and lhs.prec == 45:
                    # Handle `20 * 'kN / 'm` -> `20 kN/m`
                    stack.append(_StackNode(text=f"{lhs.text}/{rhs.text}", prec=45, is_unit=False))
                elif op == "^" and lhs.is_unit:
                    stack.append(_StackNode(text=f"{lhs.text}^{_wrap(rhs, 60)}", prec=65, is_unit=True))
                else:
                    prec = _OP_PRECEDENCE.get(op, 30)
                    left_s = _wrap(lhs, prec)
                    right_s = _wrap(rhs, prec, right_non_assoc=(op in ("-", "/", "^")))
                    if op == "^":
                        stack.append(_StackNode(text=f"{left_s}^{right_s}", prec=prec))
                    else:
                        stack.append(_StackNode(text=f"{left_s} {op} {right_s}", prec=prec))

        elif etype == "function":
            argc = int(el.get("args") or "1")
            fn_raw = raw_txt.strip()
            fn_low = fn_raw.lower()
            popped = [stack.pop() for _ in range(min(argc, len(stack)))]
            popped.reverse()

            if fn_low == "mat" and len(popped) >= 2:
                try:
                    n_rows = int(float(popped[-2].text))
                    n_cols = int(float(popped[-1].text))
                except ValueError:
                    n_rows, n_cols = 1, max(1, len(popped) - 2)
                cells = [p.text for p in popped[:-2]]
                if n_rows == 1 or n_cols == 1:
                    mat_txt = "[" + ", ".join(cells) + "]"
                else:
                    rows_str = []
                    for r_i in range(n_rows):
                        row_slice = cells[r_i * n_cols : (r_i + 1) * n_cols]
                        rows_str.append("[" + ", ".join(row_slice) + "]")
                    mat_txt = "[" + ", ".join(rows_str) + "]"
                stack.append(_StackNode(text=mat_txt, prec=100))
            elif fn_low == "el" and len(popped) >= 2:
                base = popped[0].text
                idxs = ", ".join(p.text for p in popped[1:])
                stack.append(_StackNode(text=f"{base}[{idxs}]", prec=100))
            elif fn_low == "log" and len(popped) == 1:
                stack.append(_StackNode(text=f"log10({popped[0].text})", prec=100))
            elif fn_low == "log" and len(popped) == 2:
                stack.append(_StackNode(text=f"log({popped[0].text}, {popped[1].text})", prec=100))
            else:
                fn_name = _FUNC_MAP.get(fn_low, fn_raw)
                args_s = ", ".join(p.text for p in popped)
                stack.append(_StackNode(text=f"{fn_name}({args_s})", prec=100))

    if not stack:
        return "", detected_op
    return stack[-1].text.strip(), detected_op


def _extract_text_region(text_el: etree._Element) -> str:
    paragraphs: list[str] = []
    for p in text_el.iter():
        if _local_tag(p) == "p":
            txt = "".join(p.itertext()).strip()
            if txt:
                paragraphs.append(txt)
    if paragraphs:
        return "\n".join(paragraphs)
    return "".join(text_el.itertext()).strip()


_SAFE_SMATH_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)


def parse_smath_xml(xml_bytes: bytes | str, *, title: str = "") -> Worksheet:
    """Parse SMath Studio `.sm` XML bytes/string into an OpenMath ``Worksheet``."""
    raw = xml_bytes.encode("utf-8") if isinstance(xml_bytes, str) else xml_bytes
    try:
        root = etree.fromstring(raw, parser=_SAFE_SMATH_PARSER)
    except etree.XMLSyntaxError as exc:
        raise ValueError(f"Invalid SMath Studio XML: {exc}") from exc

    # Extract optional metadata title and PPI (XML <title> takes priority over fallback filename)
    ppi = 96.0
    xml_title = ""
    for el in root.iter():
        lt = _local_tag(el)
        if lt == "settings" and el.get("ppi"):
            try:
                ppi = float(el.get("ppi") or "96")
            except ValueError:
                pass
        elif lt == "title" and not xml_title:
            t_txt = (el.text or "").strip()
            if t_txt:
                xml_title = t_txt
    doc_title = xml_title or title

    px_to_mm = 25.4 / max(36.0, ppi)
    regions: list[Region] = []
    reg_counter = 0

    for reg_el in root.iter():
        if _local_tag(reg_el) != "region":
            continue

        left_px = float(reg_el.get("left") or "90")
        top_px = float(reg_el.get("top") or str(60 + reg_counter * 70))
        width_px = float(reg_el.get("width") or "500")

        x_mm = round(max(20.0, min(145.0, left_px * px_to_mm)), 1)
        raw_y_mm = max(16.0, top_px * px_to_mm)
        page = 1 + int((raw_y_mm - 16.0) // 250.0)
        y_mm = round(16.0 + ((raw_y_mm - 16.0) % 250.0), 1)
        w_mm = round(max(45.0, min(195.0 - x_mm, width_px * px_to_mm)), 1)

        # Look for direct child <math> or <text>
        math_el = next((ch for ch in reg_el if _local_tag(ch) == "math"), None)
        text_el = next((ch for ch in reg_el if _local_tag(ch) == "text"), None)

        if text_el is not None:
            txt = _extract_text_region(text_el)
            if not txt:
                continue
            reg_counter += 1
            is_heading = len(txt) < 90 and ("\n" not in txt) and (txt[0].isdigit() or txt.isupper())
            regions.append(
                Region(
                    id=f"sm_t{reg_counter}",
                    kind="text",
                    page=page,
                    x=x_mm,
                    y=y_mm,
                    width=max(w_mm, 140.0),
                    text=txt,
                    text_style="heading" if is_heading else "body",
                )
            )
            continue

        if math_el is not None:
            input_el = next((ch for ch in math_el if _local_tag(ch) == "input"), None)
            result_el = next((ch for ch in math_el if _local_tag(ch) == "result"), None)
            contract_el = next((ch for ch in math_el if _local_tag(ch) == "contract"), None)
            if input_el is None:
                continue

            expr_str, op_kind = _rpn_elements_to_expr(list(input_el))
            if not expr_str:
                continue

            result_unit = ""
            if contract_el is not None:
                u_expr, _ = _rpn_elements_to_expr(list(contract_el))
                result_unit = u_expr.strip()

            if op_kind == "define":
                operator = "define_eval" if result_el is not None else "define"
                lhs_name = expr_str.split(":=", 1)[0].strip()
                alias = lhs_name if lhs_name.isidentifier() else None
                alias_role = "output" if operator == "define_eval" else "input"
            elif op_kind == "eval" or result_el is not None:
                operator = "eval"
                if not expr_str.endswith("="):
                    expr_str = f"{expr_str} ="
                alias = None
                alias_role = None
            else:
                operator = "eval"
                expr_str = f"{expr_str} ="
                alias = None
                alias_role = None

            reg_counter += 1
            regions.append(
                Region(
                    id=f"sm_r{reg_counter}",
                    kind="math",
                    page=page,
                    x=x_mm,
                    y=y_mm,
                    width=max(w_mm, 85.0),
                    expression=expr_str,
                    operator=operator,  # type: ignore[arg-type]
                    result_unit=result_unit,
                    alias=alias,
                    alias_role=alias_role,  # type: ignore[arg-type]
                    show_substitution=False,
                )
            )

    return Worksheet(
        title=doc_title or "Imported SMath Studio Sheet",
        description="Imported from SMath Studio (.sm)",
        page_settings=PageSettings(paper_size="A4", orientation="portrait", precision=4),
        regions=regions,
    )


def read_smath(path: str | pathlib.Path) -> Worksheet:
    """Read an SMath Studio `.sm` file from disk into an OpenMath ``Worksheet``."""
    p = pathlib.Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"SMath Studio file not found: {p}")
    return parse_smath_xml(p.read_bytes(), title=p.stem)

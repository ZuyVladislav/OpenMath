"""LaTeX -> Presentation MathML -> Native Word OMML (<m:oMath>) converter built on lxml."""

from __future__ import annotations

import latex2mathml.converter
from lxml import etree

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_M = f"{{{M_NS}}}"
_W = f"{{{W_NS}}}"


def _lname(tag: str) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


def _make_m_run(text: str, italic: bool = True, bold: bool = False) -> etree._Element:
    """Create a native OMML run <m:r> with Cambria Math font properties."""
    r = etree.Element(f"{_M}r")
    mrpr = etree.SubElement(r, f"{_M}rPr")
    if not italic:
        sty = etree.SubElement(mrpr, f"{_M}sty")
        sty.set(f"{_M}val", "p" if not bold else "b")
    elif bold:
        sty = etree.SubElement(mrpr, f"{_M}sty")
        sty.set(f"{_M}val", "bi")

    # Standard Word run properties (strict ECMA-376 CT_RPr child order)
    wrpr = etree.SubElement(r, f"{_W}rPr")
    rfonts = etree.SubElement(wrpr, f"{_W}rFonts")
    rfonts.set(f"{_W}ascii", "Cambria Math")
    rfonts.set(f"{_W}hAnsi", "Cambria Math")
    rfonts.set(f"{_W}cs", "Cambria Math")
    if bold:
        etree.SubElement(wrpr, f"{_W}b")
    if italic:
        etree.SubElement(wrpr, f"{_W}i")
    sz = etree.SubElement(wrpr, f"{_W}sz")
    sz.set(f"{_W}val", "24")
    szcs = etree.SubElement(wrpr, f"{_W}szCs")
    szcs.set(f"{_W}val", "24")

    t = etree.SubElement(r, f"{_M}t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    return r


def _convert_mml_children(nodes: list[etree._Element], parent: etree._Element, force_normal: bool = False) -> None:
    for node in nodes:
        for omml_el in _convert_mml_node(node, force_normal=force_normal):
            parent.append(omml_el)


def _convert_mml_node(node: etree._Element, force_normal: bool = False) -> list[etree._Element]:
    """Recursively translate a Presentation MathML node to a list of OMML elements."""
    tag = _lname(node.tag)
    node_normal = force_normal or (node.get("mathvariant", "") == "normal")

    if tag in ("math", "mrow", "mstyle", "mpadded", "semantics"):
        out: list[etree._Element] = []
        for ch in node:
            if _lname(ch.tag) == "annotation":
                continue
            out.extend(_convert_mml_node(ch, force_normal=node_normal))
        return out

    if tag == "mi":
        txt = (node.text or "").strip()
        if not txt:
            return []
        is_normal = node_normal or len(txt) > 1
        return [_make_m_run(txt, italic=not is_normal)]

    if tag == "mn":
        txt = (node.text or "").strip()
        return [_make_m_run(txt, italic=False)] if txt else []

    if tag == "mo":
        txt = (node.text or "").strip()
        if not txt:
            return []
        if txt == "≔":
            txt = ":="
        # Add thin spacing around binary operators
        if txt in ("=", "+", "-", "−", "·", "×", "→", ":=", "≤", "≥", "≠", "<", ">"):
            return [_make_m_run(f" {txt} ", italic=False)]
        return [_make_m_run(txt, italic=False)]

    if tag == "mtext":
        txt = node.text or ""
        return [_make_m_run(txt, italic=False)] if txt else []

    if tag == "mspace":
        return [_make_m_run(" ", italic=False)]

    if tag == "mfrac":
        children = list(node)
        if len(children) == 2:
            f = etree.Element(f"{_M}f")
            num = etree.SubElement(f, f"{_M}num")
            _convert_mml_children([children[0]], num)
            den = etree.SubElement(f, f"{_M}den")
            _convert_mml_children([children[1]], den)
            return [f]

    if tag == "msqrt":
        rad = etree.Element(f"{_M}rad")
        rpr = etree.SubElement(rad, f"{_M}radPr")
        dh = etree.SubElement(rpr, f"{_M}degHide")
        dh.set(f"{_M}val", "1")
        etree.SubElement(rad, f"{_M}deg")
        e = etree.SubElement(rad, f"{_M}e")
        _convert_mml_children(list(node), e)
        return [rad]

    if tag == "mroot":
        children = list(node)
        if len(children) == 2:
            rad = etree.Element(f"{_M}rad")
            deg = etree.SubElement(rad, f"{_M}deg")
            _convert_mml_children([children[1]], deg)
            e = etree.SubElement(rad, f"{_M}e")
            _convert_mml_children([children[0]], e)
            return [rad]

    if tag == "msup":
        children = list(node)
        if len(children) == 2:
            el = etree.Element(f"{_M}sSup")
            e = etree.SubElement(el, f"{_M}e")
            _convert_mml_children([children[0]], e)
            sup = etree.SubElement(el, f"{_M}sup")
            _convert_mml_children([children[1]], sup)
            return [el]

    if tag == "msub":
        children = list(node)
        if len(children) == 2:
            el = etree.Element(f"{_M}sSub")
            e = etree.SubElement(el, f"{_M}e")
            _convert_mml_children([children[0]], e)
            sub = etree.SubElement(el, f"{_M}sub")
            _convert_mml_children([children[1]], sub)
            return [el]

    if tag in ("msubsup", "munderover"):
        children = list(node)
        if len(children) == 3:
            op_txt = (children[0].text or "").strip()
            if op_txt in ("∫", "∑", "∏"):
                nary = etree.Element(f"{_M}nary")
                npr = etree.SubElement(nary, f"{_M}naryPr")
                chr_el = etree.SubElement(npr, f"{_M}chr")
                chr_el.set(f"{_M}val", op_txt)
                sub = etree.SubElement(nary, f"{_M}sub")
                _convert_mml_children([children[1]], sub)
                sup = etree.SubElement(nary, f"{_M}sup")
                _convert_mml_children([children[2]], sup)
                etree.SubElement(nary, f"{_M}e")
                return [nary]
            el = etree.Element(f"{_M}sSubSup")
            e = etree.SubElement(el, f"{_M}e")
            _convert_mml_children([children[0]], e)
            sub = etree.SubElement(el, f"{_M}sub")
            _convert_mml_children([children[1]], sub)
            sup = etree.SubElement(el, f"{_M}sup")
            _convert_mml_children([children[2]], sup)
            return [el]

    if tag == "mfenced":
        d = etree.Element(f"{_M}d")
        dpr = etree.SubElement(d, f"{_M}dPr")
        beg = etree.SubElement(dpr, f"{_M}begChr")
        beg.set(f"{_M}val", node.get("open", "("))
        end = etree.SubElement(dpr, f"{_M}endChr")
        end.set(f"{_M}val", node.get("close", ")"))
        e = etree.SubElement(d, f"{_M}e")
        _convert_mml_children(list(node), e)
        return [d]

    if tag == "mtable":
        m = etree.Element(f"{_M}m")
        for row in node:
            if _lname(row.tag) == "mtr":
                mr = etree.SubElement(m, f"{_M}mr")
                for cell in row:
                    if _lname(cell.tag) == "mtd":
                        e = etree.SubElement(mr, f"{_M}e")
                        _convert_mml_children(list(cell), e)
        return [m]

    # Generic fallback: convert children or plain text
    out_fb: list[etree._Element] = []
    if len(node):
        for ch in node:
            out_fb.extend(_convert_mml_node(ch))
    elif node.text and node.text.strip():
        out_fb.append(_make_m_run(node.text.strip(), italic=False))
    return out_fb


def latex_to_omml(latex: str) -> etree._Element:
    """Convert a LaTeX math expression into a native Word OMML <m:oMath> element."""
    omath = etree.Element(f"{_M}oMath", nsmap={"m": M_NS, "w": W_NS})
    clean = (latex or "").strip()
    if not clean:
        return omath
    # Normalize custom operators for latex2mathml
    clean = clean.replace(":=", r"\coloneqq ")
    try:
        mml_str = latex2mathml.converter.convert(clean)
        mml_root = etree.fromstring(mml_str.encode("utf-8"))
        _convert_mml_children([mml_root], omath)
    except Exception:
        # Clean graceful fallback as plain Cambria Math run inside <m:oMath>
        omath.append(_make_m_run(latex.strip(), italic=False))
    return omath


def latex_to_omml_para(latex: str) -> etree._Element:
    """Wrap a native <m:oMath> inside <m:oMathPara> for display equations."""
    para = etree.Element(f"{_M}oMathPara", nsmap={"m": M_NS, "w": W_NS})
    para.append(latex_to_omml(latex))
    return para

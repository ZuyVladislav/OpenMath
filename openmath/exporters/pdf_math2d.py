"""Autonomous 2D vector mathematical typography renderer for ReportLab PDF.

Translates LaTeX -> Presentation MathML (`latex2mathml`) -> nested 2D layout boxes
(`mfrac`, `msqrt`, `mroot`, `msup`, `msub`, `msubsup`, `mfenced`, `mtable`, `munderover`)
drawn with crisp vector lines and TrueType Unicode fonts (Cyrillic + Greek + math symbols).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import latex2mathml.converter
from lxml import etree
from reportlab.lib import colors
from reportlab.pdfgen import canvas


def _lname(tag: str) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


@dataclass
class MathBox:
    """A measured 2D mathematical layout box anchored to its typographic baseline."""

    width: float
    ascent: float
    descent: float
    draw: Callable[[canvas.Canvas, float, float], None]

    @property
    def height(self) -> float:
        return self.ascent + self.descent


class PdfMathRenderer:
    """Measures and draws Presentation MathML trees as crisp 2D vector equations in PDF."""

    def __init__(
        self,
        font_regular: str,
        font_italic: str,
        font_bold: str,
        base_size: float = 10.5,
    ):
        self.font_regular = font_regular
        self.font_italic = font_italic
        self.font_bold = font_bold
        self.base_size = base_size

    def _text_box(self, c: canvas.Canvas, text: str, size: float, italic: bool = False, bold: bool = False) -> MathBox:
        font = self.font_bold if bold else (self.font_italic if italic else self.font_regular)
        w = c.stringWidth(text, font, size)
        ascent = size * 0.78
        descent = size * 0.24

        def _draw(cv: canvas.Canvas, x: float, y: float) -> None:
            cv.setFont(font, size)
            cv.setFillColor(colors.black)
            cv.drawString(x, y, text)

        return MathBox(width=w, ascent=ascent, descent=descent, draw=_draw)

    def _hbox(self, boxes: list[MathBox], gap: float = 0.0) -> MathBox:
        if not boxes:
            return MathBox(0.0, 0.0, 0.0, lambda _c, _x, _y: None)
        total_w = sum(b.width for b in boxes) + gap * max(0, len(boxes) - 1)
        ascent = max((b.ascent for b in boxes), default=0.0)
        descent = max((b.descent for b in boxes), default=0.0)

        def _draw(cv: canvas.Canvas, x: float, y: float) -> None:
            cur = x
            for idx, b in enumerate(boxes):
                b.draw(cv, cur, y)
                cur += b.width + (gap if idx < len(boxes) - 1 else 0.0)

        return MathBox(width=total_w, ascent=ascent, descent=descent, draw=_draw)

    def _layout_node(self, c: canvas.Canvas, node: etree._Element, size: float, force_normal: bool = False) -> MathBox:
        tag = _lname(node.tag)
        node_normal = force_normal or (node.get("mathvariant", "") == "normal")

        if tag in ("math", "mrow", "mstyle", "mpadded", "semantics"):
            kids = [ch for ch in node if _lname(ch.tag) != "annotation"]
            return self._layout_row(c, kids, size, force_normal=node_normal)

        if tag == "mi":
            txt = (node.text or "").strip()
            if not txt:
                return MathBox(0, 0, 0, lambda _c, _x, _y: None)
            is_normal = node_normal or len(txt) > 1
            return self._text_box(c, txt, size, italic=not is_normal)

        if tag == "mn":
            txt = (node.text or "").strip()
            return self._text_box(c, txt, size, italic=False)

        if tag == "mo":
            txt = (node.text or "").strip()
            if not txt:
                return MathBox(0, 0, 0, lambda _c, _x, _y: None)
            # Clean replacement for symbols that may lack glyphs in some fallback fonts
            repl = {"≔": ":=", "−": "-", "⋅": "·", "→": "→", "≤": "≤", "≥": "≥", "≠": "≠"}
            txt = repl.get(txt, txt)
            if txt in ("=", "+", "-", "·", "×", "→", ":=", "≤", "≥", "≠", "<", ">"):
                txt = f" {txt} "
            elif txt == ",":
                txt = ", "
            return self._text_box(c, txt, size, italic=False)

        if tag == "mtext":
            return self._text_box(c, node.text or "", size, italic=False)

        if tag == "mspace":
            return MathBox(size * 0.25, 0, 0, lambda _c, _x, _y: None)

        if tag == "mfrac":
            kids = list(node)
            if len(kids) == 2:
                sub_sz = max(6.5, size * 0.86)
                num_b = self._layout_node(c, kids[0], sub_sz)
                den_b = self._layout_node(c, kids[1], sub_sz)
                pad_x = size * 0.20
                rule_gap = size * 0.18
                axis_y = size * 0.28  # Math axis above baseline
                w = max(num_b.width, den_b.width) + 2 * pad_x
                ascent = axis_y + rule_gap + num_b.descent + num_b.ascent
                descent = max(0.0, rule_gap + den_b.ascent + den_b.descent - axis_y)

                def _draw_frac(cv: canvas.Canvas, x: float, y: float) -> None:
                    bar_y = y + axis_y
                    cv.setStrokeColor(colors.black)
                    cv.setLineWidth(max(0.45, size * 0.055))
                    cv.line(x + 1.0, bar_y, x + w - 1.0, bar_y)
                    nx = x + (w - num_b.width) / 2.0
                    ny = bar_y + rule_gap + num_b.descent
                    dx = x + (w - den_b.width) / 2.0
                    dy = bar_y - rule_gap - den_b.ascent
                    num_b.draw(cv, nx, ny)
                    den_b.draw(cv, dx, dy)

                return MathBox(width=w + 2.0, ascent=ascent, descent=descent, draw=_draw_frac)

        if tag in ("msqrt", "mroot"):
            kids = list(node)
            if tag == "mroot" and len(kids) == 2:
                body_b = self._layout_node(c, kids[0], size)
                deg_b = self._layout_node(c, kids[1], max(6.0, size * 0.62))
            else:
                body_b = self._layout_row(c, kids, size)
                deg_b = None

            hook_w = size * 0.62
            deg_extra = max(0.0, deg_b.width - hook_w * 0.45) if deg_b else 0.0
            pad_top = size * 0.22
            pad_r = size * 0.14
            total_w = deg_extra + hook_w + body_b.width + pad_r
            ascent = body_b.ascent + pad_top
            descent = body_b.descent

            def _draw_rad(cv: canvas.Canvas, x: float, y: float) -> None:
                rx = x + deg_extra
                top_y = y + ascent - 0.5
                bot_y = y - descent + 0.5
                mid_y = y + body_b.ascent * 0.35
                cv.setStrokeColor(colors.black)
                cv.setLineWidth(max(0.55, size * 0.06))
                p = cv.beginPath()
                p.moveTo(rx, mid_y)
                p.lineTo(rx + hook_w * 0.28, mid_y + size * 0.08)
                p.lineTo(rx + hook_w * 0.58, bot_y)
                p.lineTo(rx + hook_w, top_y)
                p.lineTo(rx + hook_w + body_b.width + pad_r * 0.6, top_y)
                cv.drawPath(p, stroke=1, fill=0)
                if deg_b:
                    deg_b.draw(cv, x, mid_y + size * 0.20)
                body_b.draw(cv, rx + hook_w + 1.0, y)

            return MathBox(width=total_w, ascent=ascent, descent=descent, draw=_draw_rad)

        if tag == "msup":
            kids = list(node)
            if len(kids) == 2:
                base_b = self._layout_node(c, kids[0], size)
                sup_b = self._layout_node(c, kids[1], max(6.0, size * 0.70))
                shift_y = max(size * 0.42, base_b.ascent - sup_b.descent * 0.5)
                w = base_b.width + sup_b.width + 0.6
                ascent = max(base_b.ascent, shift_y + sup_b.ascent)
                descent = base_b.descent

                def _draw_sup(cv: canvas.Canvas, x: float, y: float) -> None:
                    base_b.draw(cv, x, y)
                    sup_b.draw(cv, x + base_b.width + 0.4, y + shift_y)

                return MathBox(width=w, ascent=ascent, descent=descent, draw=_draw_sup)

        if tag == "msub":
            kids = list(node)
            if len(kids) == 2:
                base_b = self._layout_node(c, kids[0], size)
                sub_b = self._layout_node(c, kids[1], max(6.0, size * 0.70))
                shift_y = size * 0.26
                w = base_b.width + sub_b.width + 0.6
                ascent = base_b.ascent
                descent = max(base_b.descent, shift_y + sub_b.descent)

                def _draw_sub(cv: canvas.Canvas, x: float, y: float) -> None:
                    base_b.draw(cv, x, y)
                    sub_b.draw(cv, x + base_b.width + 0.4, y - shift_y)

                return MathBox(width=w, ascent=ascent, descent=descent, draw=_draw_sub)

        if tag in ("msubsup", "munderover"):
            kids = list(node)
            if len(kids) == 3:
                base_b = self._layout_node(c, kids[0], size * 1.15 if tag == "munderover" else size)
                sub_b = self._layout_node(c, kids[1], max(6.0, size * 0.68))
                sup_b = self._layout_node(c, kids[2], max(6.0, size * 0.68))
                sup_shift = max(size * 0.42, base_b.ascent - sup_b.descent * 0.4)
                sub_shift = size * 0.28
                w = base_b.width + max(sub_b.width, sup_b.width) + 1.0
                ascent = max(base_b.ascent, sup_shift + sup_b.ascent)
                descent = max(base_b.descent, sub_shift + sub_b.descent)

                def _draw_ss(cv: canvas.Canvas, x: float, y: float) -> None:
                    base_b.draw(cv, x, y)
                    sub_b.draw(cv, x + base_b.width + 0.6, y - sub_shift)
                    sup_b.draw(cv, x + base_b.width + 0.6, y + sup_shift)

                return MathBox(width=w, ascent=ascent, descent=descent, draw=_draw_ss)

        if tag == "mfenced":
            open_ch = node.get("open", "(")
            close_ch = node.get("close", ")")
            inner = self._layout_row(c, list(node), size)
            return self._wrap_fence(inner, open_ch, close_ch, size)

        if tag == "mtable":
            rows_boxes: list[list[MathBox]] = []
            for tr in node:
                if _lname(tr.tag) == "mtr":
                    r_b = [self._layout_row(c, list(td), max(7.0, size * 0.88)) for td in tr if _lname(td.tag) == "mtd"]
                    if r_b:
                        rows_boxes.append(r_b)
            if not rows_boxes:
                return MathBox(0, 0, 0, lambda _c, _x, _y: None)
            ncols = max(len(r) for r in rows_boxes)
            col_w = [max((r[ci].width for r in rows_boxes if ci < len(r)), default=0.0) for ci in range(ncols)]
            row_h = [max((b.height for b in r), default=size) for r in rows_boxes]
            col_gap = size * 0.7
            row_gap = size * 0.35
            tot_w = sum(col_w) + col_gap * max(0, ncols - 1)
            tot_h = sum(row_h) + row_gap * max(0, len(rows_boxes) - 1)
            axis_y = size * 0.28
            ascent = tot_h / 2.0 + axis_y
            descent = max(0.0, tot_h / 2.0 - axis_y)

            def _draw_tbl(cv: canvas.Canvas, x: float, y: float) -> None:
                top = y + ascent
                cy = top
                for ri, r in enumerate(rows_boxes):
                    rh = row_h[ri]
                    max_asc = max((b.ascent for b in r), default=size * 0.7)
                    baseline = cy - max_asc
                    cx = x
                    for ci, cell in enumerate(r):
                        cell.draw(cv, cx + (col_w[ci] - cell.width) / 2.0, baseline)
                        cx += col_w[ci] + col_gap
                    cy -= rh + row_gap

            return MathBox(width=tot_w, ascent=ascent, descent=descent, draw=_draw_tbl)

        if len(node):
            return self._layout_row(c, list(node), size)
        if node.text and node.text.strip():
            return self._text_box(c, node.text.strip(), size, italic=False)
        return MathBox(0, 0, 0, lambda _c, _x, _y: None)

    def _wrap_fence(self, inner: MathBox, open_ch: str, close_ch: str, size: float) -> MathBox:
        """Draw crisp vector-scaled brackets/parentheses matching inner box height."""
        pad = size * 0.32
        w = inner.width + 2 * pad
        ascent = inner.ascent + 1.0
        descent = inner.descent + 1.0

        def _draw_bracket(cv: canvas.Canvas, bx: float, y: float, ch: str, is_open: bool) -> None:
            top = y + ascent
            bot = y - descent
            cv.setStrokeColor(colors.black)
            cv.setLineWidth(max(0.55, size * 0.055))
            if ch in ("[", "]"):
                tick = pad * 0.65
                p = cv.beginPath()
                if is_open:
                    p.moveTo(bx + tick, top)
                    p.lineTo(bx + 1.0, top)
                    p.lineTo(bx + 1.0, bot)
                    p.lineTo(bx + tick, bot)
                else:
                    p.moveTo(bx + pad - tick, top)
                    p.lineTo(bx + pad - 1.0, top)
                    p.lineTo(bx + pad - 1.0, bot)
                    p.lineTo(bx + pad - tick, bot)
                cv.drawPath(p, stroke=1, fill=0)
            else:
                # Smooth bezier parenthesis scaled to exact box height
                p = cv.beginPath()
                if is_open:
                    x_out = bx + 0.8
                    x_in = bx + pad - 0.6
                else:
                    x_out = bx + pad - 0.8
                    x_in = bx + 0.6
                p.moveTo(x_in, top)
                p.curveTo(x_out, top - (top - bot) * 0.25, x_out, bot + (top - bot) * 0.25, x_in, bot)
                cv.drawPath(p, stroke=1, fill=0)

        def _draw(cv: canvas.Canvas, x: float, y: float) -> None:
            if open_ch:
                _draw_bracket(cv, x, y, open_ch, True)
            inner.draw(cv, x + pad, y)
            if close_ch:
                _draw_bracket(cv, x + pad + inner.width, y, close_ch, False)

        return MathBox(width=w, ascent=ascent, descent=descent, draw=_draw)

    def _layout_row(self, c: canvas.Canvas, children: list[etree._Element], size: float, force_normal: bool = False) -> MathBox:
        """Layout sibling MathML nodes, pairing explicit <mo>(</mo> ... <mo>)</mo> or [...] around tall boxes."""
        # Detect fenced pairs like <mo>(</mo> ... <mo>)</mo> or <mo>[</mo> <mtable/> <mo>]</mo>
        if (
            len(children) >= 3
            and _lname(children[0].tag) == "mo"
            and _lname(children[-1].tag) == "mo"
            and (children[0].text or "").strip() in ("(", "[")
            and (children[-1].text or "").strip() in (")", "]")
        ):
            inner = self._layout_row(c, children[1:-1], size, force_normal=force_normal)
            if inner.height > size * 1.45:
                return self._wrap_fence(
                    inner,
                    (children[0].text or "").strip(),
                    (children[-1].text or "").strip(),
                    size,
                )

        boxes = [self._layout_node(c, ch, size, force_normal=force_normal) for ch in children]
        return self._hbox(boxes, gap=0.4)

    def measure_latex(self, c: canvas.Canvas, latex: str, max_width: float | None = None) -> tuple[MathBox, float]:
        """Convert LaTeX to a measured 2D MathBox, auto-scaling font size if wider than max_width."""
        clean = (latex or "").strip().replace(":=", r"\coloneqq ")
        try:
            mml_str = latex2mathml.converter.convert(clean)
            root = etree.fromstring(mml_str.encode("utf-8"))
        except Exception:
            box = self._text_box(c, latex.strip(), self.base_size, italic=False)
            return box, 1.0

        box = self._layout_node(c, root, self.base_size)
        scale = 1.0
        if max_width and box.width > max_width and box.width > 0:
            scale = max(0.58, max_width / box.width)
        return box, scale

    def draw_latex(self, c: canvas.Canvas, latex: str, x: float, y_top: float, max_width: float) -> float:
        """Draw a 2D LaTeX equation anchored at y_top and return the consumed vertical height (pt)."""
        box, scale = self.measure_latex(c, latex, max_width=max_width)
        c.saveState()
        baseline_y = y_top - box.ascent * scale
        c.translate(x, baseline_y)
        if scale != 1.0:
            c.scale(scale, scale)
        box.draw(c, 0.0, 0.0)
        c.restoreState()
        return max(self.base_size * 1.35, box.height * scale + 4.0)

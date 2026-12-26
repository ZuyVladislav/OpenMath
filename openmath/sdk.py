"""Python Fluent SDK (`Sheet`) and Jupyter Notebook (.ipynb) integration for OpenMath.

Example:
    >>> from openmath import Sheet
    >>> s = (
    ...     Sheet("Beam check", gost_frame=True)
    ...     .heading("1. Inputs")
    ...     .define("L := 5 m")
    ...     .define("q := 20 kN/m")
    ...     .define_eval("M_max := q * L^2 / 8", unit="kN*m")
    ...     .evaluate()
    ... )
    >>> round(s["M_max"], 2)
    62.5
"""

from __future__ import annotations

import ast
import json
import pathlib
import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.html_exporter import export_html, worksheet_to_html
from openmath.exporters.ipynb_exporter import export_ipynb, worksheet_to_ipynb
from openmath.exporters.latex_exporter import export_latex, worksheet_to_latex
from openmath.exporters.markdown_exporter import export_markdown, worksheet_to_markdown
from openmath.exporters.matlab_exporter import export_matlab, worksheet_to_matlab
from openmath.exporters.pdf_exporter import export_pdf
from openmath.exporters.python_exporter import export_python, worksheet_to_python
from openmath.exporters.xlsx_exporter import export_xlsx
from openmath.importers.csv_reader import read_csv
from openmath.importers.matlab_reader import read_matlab
from openmath.importers.smath_reader import read_smath
from openmath.importers.xlsx_reader import read_xlsx
from openmath.linter import LintReport, lint_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.models import EvalResult, GostStamp, PageSettings, Region, Worksheet
from openmath.units import get_ureg

_ASSIGN_LHS_RE = re.compile(r"^\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s*(?::=|=)")
_COMMENT_UNIT_RE = re.compile(r"#\s*(?:->\s*)?\[?\s*([A-Za-zА-Яа-яЁё°µμ0-9_/*^.-]+)\s*\]?\s*$")
_MATH_MOD_RE = re.compile(r"\b(?:math|np|numpy|sp|scipy)\.")


def _extract_lhs_name(expr: str) -> str | None:
    m = _ASSIGN_LHS_RE.match(expr or "")
    return m.group(1) if m else None


def _normalize_define_expr(expr: str) -> str:
    s = (expr or "").strip()
    if ":=" in s:
        return s
    if "=" in s and not any(op in s for op in ("==", "!=", "<=", ">=")):
        lhs, rhs = s.split("=", 1)
        return f"{lhs.strip()} := {rhs.strip()}"
    return s


class Sheet:
    """Fluent Python builder, evaluator, exporter, and Jupyter viewer for OpenMath worksheets."""

    def __init__(
        self,
        title: str = "Новый расчет",
        *,
        author: str = "",
        description: str = "",
        gost_frame: bool = False,
        gost_stamp: Mapping[str, Any] | GostStamp | None = None,
        precision: int = 4,
        worksheet: Worksheet | None = None,
    ) -> None:
        if worksheet is not None:
            self._ws = worksheet.model_copy(deep=True)
            self._evaluated = any(r.result is not None for r in self._ws.regions)
        else:
            stamp = (
                gost_stamp
                if isinstance(gost_stamp, GostStamp)
                else GostStamp(**dict(gost_stamp))
                if isinstance(gost_stamp, Mapping)
                else GostStamp(title=title, author=author)
            )
            self._ws = Worksheet(
                title=title,
                author=author,
                description=description,
                page_settings=PageSettings(
                    gost_frame=gost_frame,
                    gost_stamp=stamp,
                    precision=precision,
                ),
            )
            self._evaluated = False

        self._counter = len(self._ws.regions)
        # Cursor for automatic non-overlapping A4 pagination
        if self._ws.regions:
            last_page = max(r.page for r in self._ws.regions)
            last_y = max(r.y for r in self._ws.regions if r.page == last_page)
            self._page = last_page
            self._y = last_y + 24.0
        else:
            self._page = 1
            self._y = 16.0

    @classmethod
    def from_worksheet(cls, worksheet: Worksheet) -> Sheet:
        """Wrap an existing ``Worksheet`` instance in a fluent ``Sheet``."""
        return cls(worksheet=worksheet)

    @classmethod
    def from_file(cls, path: str | pathlib.Path) -> Sheet:
        """Load a ``Sheet`` from ``.omath.json``, ``.mcdx``, SMath ``.sm``, MATLAB ``.m``, Excel ``.xlsx``, CSV/TSV, or Jupyter ``.ipynb``."""
        p = pathlib.Path(path).resolve()
        suf = p.suffix.lower()
        if suf == ".ipynb":
            return cls.from_worksheet(import_jupyter_notebook(p))
        if suf == ".sm":
            return cls.from_worksheet(read_smath(p))
        if suf == ".m":
            return cls.from_worksheet(read_matlab(p))
        if suf == ".xlsx":
            return cls.from_worksheet(read_xlsx(p))
        if suf in (".csv", ".tsv"):
            return cls.from_worksheet(read_csv(p))
        if suf == ".mcdx":
            return cls.from_worksheet(read_mcdx(p))
        raw = json.loads(p.read_text(encoding="utf-8"))
        return cls.from_worksheet(Worksheet.model_validate(raw))

    @property
    def worksheet(self) -> Worksheet:
        """Return the underlying Pydantic ``Worksheet`` model."""
        return self._ws

    def _next_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}_{self._counter}"

    def _alloc_pos(
        self,
        *,
        step_y: float,
        block_h: float,
        x: float | None = None,
        y: float | None = None,
        page: int | None = None,
    ) -> tuple[int, float, float]:
        if page is not None and y is not None:
            return page, (25.0 if x is None else float(x)), float(y)

        p = self._page if page is None else page
        cur_y = self._y if y is None else float(y)
        max_bottom = 246.0 if (self._ws.page_settings.gost_frame and p == 1) else 274.0
        if cur_y + block_h > max_bottom:
            p += 1
            cur_y = 16.0

        self._page = p
        self._y = cur_y + step_y
        return p, (25.0 if x is None else float(x)), cur_y

    def heading(self, text: str, *, style: Literal["title", "heading", "body", "note"] = "heading") -> Sheet:
        """Append a section heading (or title/body/note text block)."""
        page, x, y = self._alloc_pos(step_y=14.0, block_h=10.0)
        self._ws.regions.append(
            Region(
                id=self._next_id("t"),
                kind="text",
                page=page,
                x=x,
                y=y,
                width=165.0,
                text=str(text),
                text_style=style,
            )
        )
        self._evaluated = False
        return self

    def text(self, text: str, *, style: Literal["title", "heading", "body", "note"] = "body") -> Sheet:
        """Append a body or note text region."""
        return self.heading(text, style=style)

    def define(
        self,
        expr_or_name: str,
        value: Any | None = None,
        *,
        unit: str = "",
        alias: str | None = None,
        role: Literal["input", "output"] | None = "input",
        x: float | None = None,
        y: float | None = None,
        width: float = 165.0,
        page: int | None = None,
    ) -> Sheet:
        """Add a math definition (`x := 10 mm`). Accepts either `'x := 10 mm'` or `('x', 10, unit='mm')`."""
        if value is not None:
            rhs = f"{value} {unit}".strip() if unit else str(value)
            expr = f"{expr_or_name.strip()} := {rhs}"
        else:
            expr = _normalize_define_expr(expr_or_name)
        inferred_alias = alias if alias is not None else _extract_lhs_name(expr)
        p, rx, ry = self._alloc_pos(step_y=18.0, block_h=10.0, x=x, y=y, page=page)
        self._ws.regions.append(
            Region(
                id=self._next_id("r"),
                kind="math",
                page=p,
                x=rx,
                y=ry,
                width=width,
                expression=expr,
                operator="define",
                alias=inferred_alias,
                alias_role=role if inferred_alias else None,
            )
        )
        self._evaluated = False
        return self

    def define_eval(
        self,
        expr_or_name: str,
        rhs: str | None = None,
        *,
        unit: str = "",
        alias: str | None = None,
        role: Literal["input", "output"] | None = "output",
        show_substitution: bool = False,
        x: float | None = None,
        y: float | None = None,
        width: float = 165.0,
        page: int | None = None,
    ) -> Sheet:
        """Add an evaluated math definition (`M := q * L^2 / 8 = ...`)."""
        expr = f"{expr_or_name.strip()} := {rhs.strip()}" if rhs is not None else _normalize_define_expr(expr_or_name)
        inferred_alias = alias if alias is not None else _extract_lhs_name(expr)
        step = 28.0 if show_substitution else 22.0
        p, rx, ry = self._alloc_pos(step_y=step, block_h=12.0, x=x, y=y, page=page)
        self._ws.regions.append(
            Region(
                id=self._next_id("r"),
                kind="math",
                page=p,
                x=rx,
                y=ry,
                width=width,
                expression=expr,
                operator="define_eval",
                result_unit=unit,
                alias=inferred_alias,
                alias_role=role if inferred_alias else None,
                show_substitution=show_substitution,
            )
        )
        self._evaluated = False
        return self

    def eval(
        self,
        expr: str,
        *,
        unit: str = "",
        x: float | None = None,
        y: float | None = None,
        width: float = 165.0,
        page: int | None = None,
    ) -> Sheet:
        """Add a pure evaluation expression (`sigma =`)."""
        clean = expr.strip()
        if not clean.endswith("="):
            clean = f"{clean} ="
        p, rx, ry = self._alloc_pos(step_y=20.0, block_h=10.0, x=x, y=y, page=page)
        self._ws.regions.append(
            Region(
                id=self._next_id("e"),
                kind="math",
                page=p,
                x=rx,
                y=ry,
                width=width,
                expression=clean,
                operator="eval",
                result_unit=unit,
                show_substitution=False,
            )
        )
        self._evaluated = False
        return self

    def table(
        self,
        name: str,
        headers: Sequence[str],
        rows: Sequence[Sequence[Any]],
        *,
        column_units: Sequence[str] | None = None,
        x: float | None = None,
        y: float | None = None,
        width: float = 165.0,
        page: int | None = None,
    ) -> Sheet:
        """Add a structured engineering table region."""
        est_h = max(24.0, 12.0 + 7.5 * len(rows))
        p, rx, ry = self._alloc_pos(step_y=est_h + 8.0, block_h=est_h, x=x, y=y, page=page)
        self._ws.regions.append(
            Region(
                id=self._next_id("tbl"),
                kind="table",
                page=p,
                x=rx,
                y=ry,
                width=width,
                height=est_h,
                table_name=name,
                headers=[str(h) for h in headers],
                rows=[list(r) for r in rows],
                column_units=[str(u) for u in (column_units or [])],
            )
        )
        self._evaluated = False
        return self

    def plot(
        self,
        exprs: str | Sequence[str],
        *,
        var: str = "x",
        x_min: str | float = "0",
        x_max: str | float = "10",
        title: str = "",
        plot_type: Literal["xy", "contour", "surface3d", "quiver", "polar", "histogram"] = "xy",
        x_label: str = "x",
        y_label: str = "y",
        x_unit: str = "",
        y_unit: str = "",
        samples: int = 120,
        log_x: bool = False,
        log_y: bool = False,
        height: float = 82.0,
        width: float = 165.0,
        x: float | None = None,
        y: float | None = None,
        page: int | None = None,
    ) -> Sheet:
        """Add an XY, Polar, Histogram, Contour, Surface3D, or Quiver plot region."""
        expr_list = [exprs] if isinstance(exprs, str) else [str(e) for e in exprs]
        p, rx, ry = self._alloc_pos(step_y=height + 10.0, block_h=height, x=x, y=y, page=page)
        self._ws.regions.append(
            Region(
                id=self._next_id("plt"),
                kind="plot",
                page=p,
                x=rx,
                y=ry,
                width=width,
                height=height,
                plot_type=plot_type,
                plot_title=title,
                plot_exprs=expr_list,
                plot_var=var,
                x_min=str(x_min),
                x_max=str(x_max),
                x_label=x_label,
                y_label=y_label,
                x_unit=x_unit,
                y_unit=y_unit,
                samples=samples,
                log_x=log_x,
                log_y=log_y,
            )
        )
        self._evaluated = False
        return self

    def area(
        self,
        title: str,
        *,
        collapsed: bool = False,
        height: float = 60.0,
        x: float | None = None,
        y: float | None = None,
        width: float = 165.0,
        page: int | None = None,
    ) -> Sheet:
        """Add a collapsible Mathcad-style Area region."""
        p, rx, ry = self._alloc_pos(step_y=18.0, block_h=12.0, x=x, y=y, page=page)
        self._ws.regions.append(
            Region(
                id=self._next_id("area"),
                kind="area",
                page=p,
                x=rx,
                y=ry,
                width=width,
                area_title=title,
                area_collapsed=collapsed,
                area_height_mm=height,
            )
        )
        self._evaluated = False
        return self

    def evaluate(self) -> Sheet:
        """Evaluate all worksheet regions in place and return ``self``."""
        self._ws = evaluate_worksheet(self._ws)
        self._evaluated = True
        return self

    def _ensure_evaluated(self) -> None:
        if not self._evaluated:
            self.evaluate()

    def _find_region(self, key: str) -> Region:
        self._ensure_evaluated()
        for r in reversed(self._ws.regions):
            if r.alias == key:
                return r
        for r in reversed(self._ws.regions):
            if r.kind == "math" and _extract_lhs_name(r.expression) == key:
                return r
        for r in self._ws.regions:
            if r.id == key:
                return r
        raise KeyError(f"Variable or region '{key}' not found in worksheet '{self._ws.title}'.")

    def result(self, key: str) -> EvalResult:
        """Return the full ``EvalResult`` object for variable alias or region id ``key``."""
        reg = self._find_region(key)
        if reg.result is None:
            raise KeyError(f"Region '{key}' has no evaluation result.")
        return reg.result

    def quantity(self, key: str) -> Any:
        """Return a Pint ``Quantity`` if the result has physical units, otherwise the raw value."""
        res = self.result(key)
        if not res.ok:
            raise ValueError(f"Evaluation error in '{key}': {res.error}")
        if res.unit and isinstance(res.value, (int, float)):
            unit_norm = res.unit.replace("·", "*").replace("²", "^2").replace("³", "^3")
            return get_ureg().Quantity(float(res.value), unit_norm)
        return res.value

    def __getitem__(self, key: str) -> Any:
        """Return the computed numeric/structured value of variable ``key`` (auto-evaluates if needed)."""
        res = self.result(key)
        if not res.ok:
            raise ValueError(f"Evaluation error in '{key}': {res.error}")
        return res.value

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        try:
            self._find_region(key)
            return True
        except KeyError:
            return False

    def keys(self) -> list[str]:
        """Return all named variable aliases defined in the worksheet."""
        out: list[str] = []
        for r in self._ws.regions:
            name = r.alias or (_extract_lhs_name(r.expression) if r.kind == "math" else None)
            if name and name not in out:
                out.append(name)
        return out

    def values_dict(self) -> dict[str, Any]:
        """Return a `{name: value}` dictionary for all evaluated variables."""
        self._ensure_evaluated()
        return {k: self[k] for k in self.keys()}

    def lint(self, *, strict: bool = False) -> LintReport:
        """Run the engineering linter on the worksheet and return a ``LintReport``."""
        self._ensure_evaluated()
        return lint_worksheet(self._ws, strict=strict)

    def to_json(self, path: str | pathlib.Path | None = None) -> str | pathlib.Path:
        """Serialize worksheet to `.omath.json` string or write to ``path``."""
        self._ensure_evaluated()
        text = self._ws.to_json(indent=2)
        if path is None:
            return text
        dst = pathlib.Path(path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8", newline="\n")
        return dst

    def to_pdf(self, path: str | pathlib.Path, *, signed: bool = False) -> pathlib.Path:
        """Export evaluated worksheet to monochrome vector A4/GOST PDF (with optional SHA-256 stamp)."""
        self._ensure_evaluated()
        return export_pdf(self._ws, path, signed=signed)

    def to_docx(self, path: str | pathlib.Path) -> pathlib.Path:
        """Export evaluated worksheet to Word `.docx` with native OMML formulas."""
        self._ensure_evaluated()
        return export_docx(self._ws, path)

    def to_xlsx(self, path: str | pathlib.Path) -> pathlib.Path:
        """Export evaluated worksheet to 3-sheet business Excel `.xlsx` workbook."""
        self._ensure_evaluated()
        return export_xlsx(self._ws, path, auto_evaluate=False)

    def to_mcdx(self, path: str | pathlib.Path) -> pathlib.Path:
        """Export worksheet to Mathcad Prime `.mcdx` archive."""
        self._ensure_evaluated()
        return write_mcdx(self._ws, path)

    def to_html(self, path: str | pathlib.Path | None = None, *, signed: bool = False) -> str | pathlib.Path:
        """Export evaluated worksheet to standalone offline HTML string or file (with optional SHA-256 stamp)."""
        self._ensure_evaluated()
        if path is None:
            return worksheet_to_html(self._ws, auto_evaluate=False, signed=signed)
        return export_html(self._ws, path, auto_evaluate=False, signed=signed)

    def to_latex(
        self,
        path: str | pathlib.Path | None = None,
        *,
        template: str = "article",
    ) -> str | pathlib.Path:
        """Export evaluated worksheet to LaTeX `.tex` string or file (`article`, `gost`, or `ieee`)."""
        self._ensure_evaluated()
        if path is None:
            tex_src, _figs = worksheet_to_latex(self._ws, template=template, auto_evaluate=False)
            return tex_src
        return export_latex(self._ws, path, template=template, auto_evaluate=False)

    def to_markdown(self, path: str | pathlib.Path | None = None) -> str | pathlib.Path:
        """Export evaluated worksheet to Markdown `.md` string or file."""
        self._ensure_evaluated()
        if path is None:
            return worksheet_to_markdown(self._ws, auto_evaluate=False)
        return export_markdown(self._ws, path, auto_evaluate=False)

    def to_python(self, path: str | pathlib.Path | None = None) -> str | pathlib.Path:
        """Export worksheet to a runnable standalone Python `.py` script string or file."""
        if path is None:
            return worksheet_to_python(self._ws)
        return export_python(self._ws, path)

    def to_matlab(self, path: str | pathlib.Path | None = None) -> str | pathlib.Path:
        """Export worksheet to a MATLAB / GNU Octave `.m` script string or file."""
        self._ensure_evaluated()
        if path is None:
            return worksheet_to_matlab(self._ws, auto_evaluate=False)
        return export_matlab(self._ws, path, auto_evaluate=False)

    def to_ipynb(self, path: str | pathlib.Path | None = None) -> str | pathlib.Path:
        """Export evaluated worksheet to a Jupyter Notebook `.ipynb` (nbformat 4.5) JSON string or file."""
        self._ensure_evaluated()
        if path is None:
            return worksheet_to_ipynb(self._ws, auto_evaluate=False)
        return export_ipynb(self._ws, path, auto_evaluate=False)

    def _repr_html_(self) -> str:
        """Rich HTML representation for native rendering inside Jupyter Notebook / JupyterLab."""
        self._ensure_evaluated()
        full_html = worksheet_to_html(self._ws, auto_evaluate=False)
        # Extract <style> and <main> body fragment so it embeds cleanly inside a Jupyter output cell
        style_m = re.search(r"<style>(.*?)</style>", full_html, flags=re.DOTALL)
        body_m = re.search(r"<body>(.*?)</body>", full_html, flags=re.DOTALL)
        if style_m and body_m:
            scoped_css = style_m.group(1).replace("html, body", ".openmath-jupyter-cell")
            return (
                '<div class="openmath-jupyter-cell">'
                f"<style>{scoped_css}</style>"
                f"{body_m.group(1)}"
                "</div>"
            )
        return full_html


_Q_CALL_RE = re.compile(
    r"""Q\(\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*,\s*['"]([^'"]+)['"]\s*\)"""
)
_TO_UNIT_CALL_RE = re.compile(r"""^_to_unit\(\s*(.+?)\s*,\s*['"]([^'"]+)['"]\s*\)$""")


def _py_expr_to_openmath(expr_src: str) -> str:
    """Convert Python arithmetic syntax (`**`, `Q(val, 'unit')`, `math.sqrt`, `np.pi`) to OpenMath notation."""
    out = expr_src.strip()
    m_to = _TO_UNIT_CALL_RE.match(out)
    if m_to:
        out = m_to.group(1).strip()
    out = _Q_CALL_RE.sub(lambda m: f"{m.group(1)} {m.group(2).replace('**', '^')}", out)
    out = _MATH_MOD_RE.sub("", out)
    out = out.replace("**", "^")
    return out


def _extract_to_unit_hint(expr_src: str) -> str:
    m_to = _TO_UNIT_CALL_RE.match((expr_src or "").strip())
    return m_to.group(2).replace("**", "^").strip() if m_to else ""


def _is_pure_literal_or_unary_number(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        return _is_pure_literal_or_unary_number(node.operand)
    return False


def import_jupyter_notebook(
    ipynb_path: str | pathlib.Path,
    *,
    title: str | None = None,
    gost_frame: bool = False,
) -> Worksheet:
    """Convert a Jupyter Notebook (`.ipynb`) into a structured OpenMath ``Worksheet``.

    Extracts:
    - Markdown headings (`#`, `##`, `###`) and body paragraphs into `text` regions
    - Python numeric assignments (`L = 5.0 # [m]`) into `define` input math regions
    - Python formula assignments (`M = q * L**2 / 8 # [kN*m]`) into `define_eval` output math regions
    - Trailing expressions into `eval` regions
    """
    p = pathlib.Path(ipynb_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Jupyter notebook not found: {p}")

    nb = json.loads(p.read_text(encoding="utf-8"))
    cells = nb.get("cells") or []
    nb_om_meta = (nb.get("metadata") or {}).get("openmath") or {}

    inferred_title = title or nb_om_meta.get("title") or p.stem.replace("_", " ")
    inferred_author = str(nb_om_meta.get("author") or "")
    inferred_desc = ""
    for cell in cells:
        om_cell_meta = (cell.get("metadata") or {}).get("openmath") or {}
        if om_cell_meta.get("role") == "header":
            inferred_title = title or om_cell_meta.get("title") or inferred_title
            inferred_author = str(om_cell_meta.get("author") or inferred_author)
            inferred_desc = str(om_cell_meta.get("description") or "")
            break
        if cell.get("cell_type") == "markdown":
            src = "".join(cell.get("source") or [])
            for line in src.splitlines():
                stripped = line.strip()
                if stripped.startswith("# "):
                    inferred_title = stripped[2:].strip() or inferred_title
                    break
            break

    sheet = Sheet(
        title=inferred_title,
        author=inferred_author,
        description=inferred_desc,
        gost_frame=gost_frame,
    )
    seen_title = False

    for cell in cells:
        ctype = cell.get("cell_type")
        source_raw = cell.get("source") or []
        source_text = "".join(source_raw) if isinstance(source_raw, list) else str(source_raw)
        om_meta = (cell.get("metadata") or {}).get("openmath") or {}
        om_role = str(om_meta.get("role") or "")

        # Skip OpenMath scaffolding/summary cells on round-trip
        if om_role in ("header", "setup", "summary", "plot", "program", "solve"):
            continue

        if om_role == "text" and om_meta.get("text"):
            t_style = om_meta.get("text_style") or "body"
            if t_style in ("title", "heading", "body", "note"):
                sheet.heading(str(om_meta["text"]), style=t_style)
                continue

        if om_role == "area" and om_meta.get("area_title"):
            sheet.area(str(om_meta["area_title"]))
            continue

        if om_role == "table" and isinstance(om_meta.get("headers"), list):
            sheet.table(
                str(om_meta.get("table_name") or ""),
                om_meta.get("headers") or [],
                om_meta.get("rows") or [],
                column_units=om_meta.get("column_units") or [],
            )
            continue

        if om_role == "math" and isinstance(om_meta.get("regions"), list):
            for rmeta in om_meta["regions"]:
                expr = str(rmeta.get("expression") or "").strip()
                if not expr:
                    continue
                op = str(rmeta.get("operator") or "define")
                ru = str(rmeta.get("result_unit") or "")
                al = rmeta.get("alias")
                al_role = rmeta.get("alias_role")
                show_sub = bool(rmeta.get("show_substitution", False))
                if op == "define":
                    sheet.define(expr, alias=al, role=al_role)
                elif op == "define_eval":
                    sheet.define_eval(expr, unit=ru, alias=al, role=al_role, show_substitution=show_sub)
                else:
                    sheet.eval(expr, unit=ru)
            continue

        if ctype == "markdown":
            for raw_line in source_text.splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith("# "):
                    txt = line[2:].strip()
                    if not seen_title:
                        seen_title = True
                        sheet.heading(txt, style="title")
                    else:
                        sheet.heading(txt, style="heading")
                elif line.startswith("##"):
                    sheet.heading(line.lstrip("#").strip(), style="heading")
                else:
                    sheet.text(line, style="body")

        elif ctype == "code":
            lines = source_text.splitlines()
            try:
                tree = ast.parse(source_text)
            except SyntaxError:
                # Fallback: keep non-empty non-comment lines as note text if cell uses shell magics
                cleaned = [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith(("%", "!"))]
                if cleaned:
                    sheet.text("\n".join(cleaned), style="note")
                continue

            for stmt in tree.body:
                if isinstance(stmt, (ast.Import, ast.ImportFrom, ast.Try)):
                    continue
                if isinstance(stmt, ast.FunctionDef):
                    if (
                        stmt.name not in ("Q", "ln", "if_cond", "_to_unit", "_fmt")
                        and len(stmt.body) == 1
                        and isinstance(stmt.body[0], ast.Return)
                        and stmt.body[0].value is not None
                    ):
                        args_str = ", ".join(a.arg for a in stmt.args.args)
                        ret_src = ast.get_source_segment(source_text, stmt.body[0].value) or ast.unparse(stmt.body[0].value)
                        sheet.define(f"{stmt.name}({args_str}) := {_py_expr_to_openmath(ret_src)}", alias=None, role=None)
                    continue
                lineno = getattr(stmt, "lineno", 1)
                raw_line = lines[lineno - 1] if 1 <= lineno <= len(lines) else ""
                unit_match = _COMMENT_UNIT_RE.search(raw_line)
                hint_unit = unit_match.group(1) if unit_match else ""

                if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                    var_name = stmt.targets[0].id
                    if var_name in ("ureg", "results"):
                        continue
                    rhs_src = ast.get_source_segment(source_text, stmt.value) or ast.unparse(stmt.value)
                    if not hint_unit:
                        hint_unit = _extract_to_unit_hint(rhs_src)
                    om_rhs = _py_expr_to_openmath(rhs_src)

                    if _is_pure_literal_or_unary_number(stmt.value):
                        expr = f"{var_name} := {om_rhs} {hint_unit}".strip() if hint_unit else f"{var_name} := {om_rhs}"
                        sheet.define(expr, alias=var_name, role="input")
                    elif _Q_CALL_RE.fullmatch(rhs_src.strip()):
                        sheet.define(f"{var_name} := {om_rhs}", alias=var_name, role="input")
                    else:
                        sheet.define_eval(
                            f"{var_name} := {om_rhs}",
                            unit=hint_unit,
                            alias=var_name,
                            role="output",
                            show_substitution=False,
                        )
                elif isinstance(stmt, ast.Expr):
                    # Skip print(...) calls and bare docstrings
                    if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                        continue
                    if (
                        isinstance(stmt.value, ast.Call)
                        and isinstance(stmt.value.func, ast.Name)
                        and stmt.value.func.id in ("print", "display")
                    ):
                        continue
                    expr_src = ast.get_source_segment(source_text, stmt.value) or ast.unparse(stmt.value)
                    if not hint_unit:
                        hint_unit = _extract_to_unit_hint(expr_src)
                    sheet.eval(_py_expr_to_openmath(expr_src), unit=hint_unit)

    return sheet.worksheet

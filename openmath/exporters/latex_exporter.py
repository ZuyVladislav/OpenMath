"""LaTeX (.tex) publication exporter for OpenMath worksheets (VAK / IEEE / Overleaf ready).

Zero external or GPL dependencies. Emits clean `amsmath` + `booktabs` LaTeX with
Cyrillic support, numerical substitutions, upright physical units (`\\mathrm{...}`),
and exported vector SVG figures.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.latex_parser import expr_to_latex
from openmath.models import Region, Worksheet
from openmath.units import unit_to_latex

_TEX_ESCAPE_MAP = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_TEX_ESCAPE_RE = re.compile(r"[\\&%$#_{}~^]")


def escape_latex(text: str) -> str:
    """Escape plain prose text safely for LaTeX."""
    return _TEX_ESCAPE_RE.sub(lambda m: _TEX_ESCAPE_MAP[m.group(0)], str(text or ""))


def _format_math_equation_latex(region: Region) -> str:
    """Build full LaTeX equation string (LHS := RHS [= substitution] [= result unit])."""
    base = ""
    if region.result and region.result.latex:
        base = region.result.latex.strip()
    elif region.latex:
        base = region.latex.strip()
    elif region.expression:
        base = expr_to_latex(region.expression).strip()
    if not base:
        return ""

    res = region.result
    if res is None:
        return base
    if not res.ok:
        err = escape_latex(res.error or "Evaluation error")
        return rf"{base} \quad \text{{[Error: {err}]}}"

    if region.operator == "symbolic" and res.symbolic_latex:
        return rf"{base} \rightarrow {res.symbolic_latex}"

    if region.operator in ("eval", "define_eval"):
        parts = [base]
        sub = (res.substitution_latex or "").strip()
        if region.show_substitution and sub and sub != base and sub != res.display_value:
            parts.append(sub)
        disp = (res.display_value or "").strip()
        u_tex = unit_to_latex(res.unit) if res.unit else ""
        if disp:
            val_part = rf"{disp}\,\mathrm{{{res.unit}}}" if (res.unit and not u_tex) else (rf"{disp}\,{u_tex}" if u_tex else disp)
            if not parts[-1].endswith(val_part):
                parts.append(val_part)
        return " = ".join(parts)

    return base


def _render_table_latex(region: Region) -> str:
    headers = region.headers or []
    rows = region.rows or []
    ncols = max(len(headers), max((len(r) for r in rows), default=0))
    if ncols == 0:
        return ""
    col_spec = "l" + "r" * max(0, ncols - 1)
    lines = [
        r"\begin{table}[htbp]",
        r"\centering",
    ]
    if region.table_name:
        lines.append(rf"\caption{{{escape_latex(region.table_name)}}}")
    lines.append(rf"\begin{{tabular}}{{{col_spec}}}")
    lines.append(r"\toprule")
    if headers:
        hdr_cells: list[str] = []
        for idx in range(ncols):
            h = headers[idx] if idx < len(headers) else ""
            u = region.column_units[idx] if idx < len(region.column_units) else ""
            label = f"{h} [{u}]" if u else h
            hdr_cells.append(rf"\textbf{{{escape_latex(label)}}}")
        lines.append(" & ".join(hdr_cells) + r" \\")
        lines.append(r"\midrule")
    for row in rows:
        cells = [escape_latex(str(row[idx] if idx < len(row) else "")) for idx in range(ncols)]
        lines.append(" & ".join(cells) + r" \\")
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}"])
    return "\n".join(lines)


def worksheet_to_latex(
    worksheet: Worksheet,
    *,
    document_class: str = "article",
    figure_rel_dir: str = "figures",
    auto_evaluate: bool = True,
) -> tuple[str, list[tuple[str, str]]]:
    """Convert an OpenMath Worksheet to LaTeX source and a list of `(rel_svg_path, svg_content)`."""
    ws = evaluate_worksheet(worksheet) if auto_evaluate else worksheet
    figures: list[tuple[str, str]] = []
    fig_counter = 0

    lines: list[str] = [
        rf"\documentclass[12pt,a4paper]{{{document_class}}}",
        r"\usepackage[utf8]{inputenc}",
        r"\usepackage[T2A]{fontenc}",
        r"\usepackage[russian,english]{babel}",
        r"\usepackage{amsmath,amssymb}",
        r"\usepackage{booktabs}",
        r"\usepackage{graphicx}",
        r"\usepackage[a4paper,left=20mm,right=15mm,top=20mm,bottom=20mm]{geometry}",
        "",
        rf"\title{{{escape_latex(ws.title or 'Engineering Calculation Report')}}}",
    ]
    if ws.author:
        lines.append(rf"\author{{{escape_latex(ws.author)}}}")
    else:
        lines.append(r"\author{}")
    lines.extend([r"\date{\today}", "", r"\begin{document}", r"\maketitle", ""])

    if ws.description:
        lines.append(escape_latex(ws.description))
        lines.append("")

    for region in ws.sorted_regions():
        if region.kind == "text":
            txt = (region.text or "").strip()
            if not txt:
                continue
            if region.text_style == "title":
                lines.append(rf"\section*{{{escape_latex(txt)}}}")
            elif region.text_style == "heading":
                lines.append(rf"\section{{{escape_latex(txt)}}}")
            elif region.text_style == "note":
                lines.append(rf"\noindent\textit{{{escape_latex(txt)}}}")
            else:
                lines.append(escape_latex(txt))
            lines.append("")

        elif region.kind == "math":
            eq = _format_math_equation_latex(region)
            if eq:
                lines.extend([r"\begin{equation}", f"  {eq}", r"\end{equation}", ""])

        elif region.kind == "table":
            tbl = _render_table_latex(region)
            if tbl:
                lines.append(tbl)
                lines.append("")

        elif region.kind == "solve":
            lines.append(rf"\paragraph{{Solve Block ({escape_latex(region.solve_mode.upper())})}}")
            eq_lines: list[str] = []
            for k, v in region.guesses.items():
                eq_lines.append(rf"  {expr_to_latex(k)} &\approx {expr_to_latex(v)}")
            for c in region.constraints:
                eq_lines.append(rf"  &{expr_to_latex(c)}")
            if region.result and region.result.ok and region.result.solved_variables:
                for k, info in region.result.solved_variables.items():
                    u_tex = unit_to_latex(str(info.get("unit") or ""))
                    disp = str(info.get("display") or info.get("value") or "")
                    val_s = rf"{disp}\,{u_tex}" if u_tex else disp
                    eq_lines.append(rf"  {expr_to_latex(k)} &= {val_s}")
            if eq_lines:
                lines.append(r"\begin{align*}")
                lines.append(" \\\\\n".join(eq_lines))
                lines.append(r"\end{align*}")
            lines.append("")

        elif region.kind == "program":
            tgt = region.program_target or "program"
            lines.append(rf"\paragraph{{Алгоритм \texttt{{{escape_latex(tgt)}}}}}")
            lines.append(r"\begin{verbatim}")
            lines.append(region.program_code or "")
            lines.append(r"\end{verbatim}")
            if region.result and region.result.ok and region.result.display_value:
                u_tex = unit_to_latex(region.result.unit) if region.result.unit else ""
                val_s = rf"{region.result.display_value}\,{u_tex}" if u_tex else region.result.display_value
                lines.extend([r"\begin{equation}", rf"  {expr_to_latex(tgt)} = {val_s}", r"\end{equation}"])
            lines.append("")

        elif region.kind == "plot":
            fig_counter += 1
            caption = escape_latex(region.plot_title or f"График {fig_counter}")
            svg_data = region.result.plot_svg if (region.result and region.result.plot_svg) else ""
            if svg_data:
                rel_path = f"{figure_rel_dir}/fig_{fig_counter}.svg"
                figures.append((rel_path, svg_data))
                lines.extend(
                    [
                        r"\begin{figure}[htbp]",
                        r"\centering",
                        rf"% Vector SVG exported to {rel_path} (convert to PDF/EPS or use svg package)",
                        rf"\includegraphics[width=0.88\linewidth]{{{rel_path}}}",
                        rf"\caption{{{caption}}}",
                        rf"\label{{fig:{region.id}}}",
                        r"\end{figure}",
                        "",
                    ]
                )
            else:
                lines.append(rf"\noindent\textit{{[График: {caption}]}}")
                lines.append("")

        elif region.kind == "area":
            lines.append(rf"\subsection*{{{escape_latex(region.area_title or 'Область')}}}")
            lines.append("")

    lines.append(r"\end{document}")
    lines.append("")
    return "\n".join(lines), figures


def export_latex(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    export_figures: bool = True,
    auto_evaluate: bool = True,
) -> pathlib.Path:
    """Export an OpenMath Worksheet to a `.tex` file and optional adjacent SVG figures."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    fig_dir_name = f"{dst.stem}_figures"

    tex_source, figures = worksheet_to_latex(
        worksheet,
        figure_rel_dir=fig_dir_name,
        auto_evaluate=auto_evaluate,
    )
    dst.write_text(tex_source, encoding="utf-8", newline="\n")

    if export_figures and figures:
        for rel_path, svg_content in figures:
            fig_file = dst.parent / rel_path
            fig_file.parent.mkdir(parents=True, exist_ok=True)
            fig_file.write_text(svg_content, encoding="utf-8", newline="\n")

    return dst

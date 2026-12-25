"""Markdown (.md) publication exporter for OpenMath worksheets (GitHub / Obsidian / Notion ready).

Emits KaTeX/MathJax display equations (`$$...$$`), GFM tables, fenced program blocks,
and embedded or adjacent vector SVG plots with zero external dependencies.
"""

from __future__ import annotations

import base64
import pathlib
from typing import Literal

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.latex_parser import expr_to_latex
from openmath.exporters.latex_exporter import _format_math_equation_latex
from openmath.models import Region, Worksheet
from openmath.units import unit_to_latex


def _escape_gfm_cell(text: str) -> str:
    return str(text or "").replace("|", r"\|").replace("\r", " ").replace("\n", "<br>")


def _render_table_markdown(region: Region) -> str:
    headers = region.headers or []
    rows = region.rows or []
    ncols = max(len(headers), max((len(r) for r in rows), default=0))
    if ncols == 0:
        return ""
    lines: list[str] = []
    if region.table_name:
        lines.append(f"**{region.table_name}**")
        lines.append("")
    hdr_cells: list[str] = []
    for idx in range(ncols):
        h = headers[idx] if idx < len(headers) else f"Col {idx + 1}"
        u = region.column_units[idx] if idx < len(region.column_units) else ""
        hdr_cells.append(_escape_gfm_cell(f"{h} [{u}]" if u else h))
    lines.append("| " + " | ".join(hdr_cells) + " |")
    lines.append("| " + " | ".join(["---"] * ncols) + " |")
    for row in rows:
        cells = [_escape_gfm_cell(str(row[idx] if idx < len(row) else "")) for idx in range(ncols)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def worksheet_to_markdown(
    worksheet: Worksheet,
    *,
    embed_svg_mode: Literal["data_uri", "file", "inline"] = "data_uri",
    figure_rel_dir: str = "figures",
    auto_evaluate: bool = True,
) -> tuple[str, list[tuple[str, str]]]:
    """Convert an OpenMath Worksheet to GitHub/Obsidian Markdown and optional SVG figure payloads."""
    ws = evaluate_worksheet(worksheet) if auto_evaluate else worksheet
    figures: list[tuple[str, str]] = []
    fig_counter = 0

    lines: list[str] = [f"# {ws.title or 'OpenMath Calculation'}", ""]
    meta_parts: list[str] = []
    if ws.author:
        meta_parts.append(f"**Автор:** {ws.author}")
    if ws.page_settings.gost_stamp.document_code:
        meta_parts.append(f"**Обозначение:** `{ws.page_settings.gost_stamp.document_code}`")
    if meta_parts:
        lines.append(" | ".join(meta_parts))
        lines.append("")
    if ws.description:
        lines.append(ws.description)
        lines.append("")

    for region in ws.sorted_regions():
        if region.kind == "text":
            txt = (region.text or "").strip()
            if not txt:
                continue
            if region.text_style == "title":
                lines.append(f"# {txt}")
            elif region.text_style == "heading":
                lines.append(f"## {txt}")
            elif region.text_style == "note":
                lines.append(f"> {txt}")
            else:
                lines.append(txt)
            lines.append("")

        elif region.kind == "math":
            eq = _format_math_equation_latex(region)
            if eq:
                lines.extend(["$$", eq, "$$", ""])

        elif region.kind == "table":
            tbl = _render_table_markdown(region)
            if tbl:
                lines.append(tbl)
                lines.append("")

        elif region.kind == "solve":
            lines.append(f"### Solve Block (`{region.solve_mode.upper()}`)")
            lines.append("")
            if region.constraints:
                lines.append("$$")
                lines.append(r"\begin{cases}")
                lines.append(" \\\\\n".join(expr_to_latex(c) for c in region.constraints))
                lines.append(r"\end{cases}")
                lines.append("$$")
                lines.append("")
            if region.result and region.result.ok and region.result.solved_variables:
                lines.append("| Переменная | Значение | Единица |")
                lines.append("| --- | --- | --- |")
                for k, info in region.result.solved_variables.items():
                    lines.append(
                        f"| `{k}` | `{info.get('display') or info.get('value')}` | `{info.get('unit') or ''}` |"
                    )
                lines.append("")

        elif region.kind == "program":
            lang = "python" if region.program_lang == "python" else "mathcad"
            tgt = region.program_target or "result"
            lines.append(f"```{lang}")
            lines.append(region.program_code or "")
            lines.append("```")
            lines.append("")
            if region.result and region.result.ok and region.result.display_value:
                u_tex = unit_to_latex(region.result.unit) if region.result.unit else ""
                val_s = rf"{region.result.display_value}\,{u_tex}" if u_tex else region.result.display_value
                lines.extend(["$$", rf"{expr_to_latex(tgt)} = {val_s}", "$$", ""])

        elif region.kind == "plot":
            fig_counter += 1
            caption = region.plot_title or f"График {fig_counter}"
            svg_data = region.result.plot_svg if (region.result and region.result.plot_svg) else ""
            if svg_data:
                if embed_svg_mode == "file":
                    rel_path = f"{figure_rel_dir}/fig_{fig_counter}.svg"
                    figures.append((rel_path, svg_data))
                    lines.append(f"![{caption}]({rel_path})")
                elif embed_svg_mode == "inline":
                    lines.append(svg_data)
                else:
                    b64 = base64.b64encode(svg_data.encode("utf-8")).decode("ascii")
                    lines.append(f"![{caption}](data:image/svg+xml;base64,{b64})")
                lines.append("")
                lines.append(f"*{caption}*")
                lines.append("")
            else:
                lines.append(f"*[График: {caption}]*")
                lines.append("")

        elif region.kind == "area":
            lines.append(f"### {region.area_title or 'Область'}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n", figures


def export_markdown(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    embed_svg_mode: Literal["data_uri", "file", "inline"] = "data_uri",
    auto_evaluate: bool = True,
) -> pathlib.Path:
    """Export an OpenMath Worksheet to a `.md` file (and adjacent SVGs when `embed_svg_mode='file'`)."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    fig_dir_name = f"{dst.stem}_figures"

    md_text, figures = worksheet_to_markdown(
        worksheet,
        embed_svg_mode=embed_svg_mode,
        figure_rel_dir=fig_dir_name,
        auto_evaluate=auto_evaluate,
    )
    dst.write_text(md_text, encoding="utf-8", newline="\n")

    if embed_svg_mode == "file" and figures:
        for rel_path, svg_content in figures:
            fig_file = dst.parent / rel_path
            fig_file.parent.mkdir(parents=True, exist_ok=True)
            fig_file.write_text(svg_content, encoding="utf-8", newline="\n")

    return dst

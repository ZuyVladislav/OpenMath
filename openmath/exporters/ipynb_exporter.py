"""Standalone Jupyter Notebook (.ipynb, nbformat 4.5) exporter for OpenMath worksheets.

Generates clean, valid nbformat 4.5 JSON notebooks with:
- Markdown header and section/text cells
- Setup code cell configuring `openmath.units` (Pint) and GOST builtins
- Executable Python code cells for math/program/solve blocks with Pint quantities and LaTeX comments
- Final Markdown summary cell with computed results and normative Design Checks table
- Round-trip metadata (`metadata.openmath`) so `import_jupyter_notebook` reconstructs worksheets cleanly

Pure Python JSON (zero external or GPL dependencies).
"""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

from openmath.engine.latex_parser import expr_to_latex
from openmath.exporters.python_exporter import (
    _LHS_DEF_RE,
    _norm_unit_for_pint,
    _openmath_rhs_to_python,
)
from openmath.models import Region, Worksheet

_NBFORMAT = 4
_NBFORMAT_MINOR = 5
_FUNC_DEF_RE = re.compile(
    r"^\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s*\(([^)]*)\)\s*:=\s*(.+)$"
)

_CHECK_KIND_LABELS: dict[str, str] = {
    "inequality": "Неравенство",
    "verdict": "Условие",
    "utilization": "Коэф. использования",
    "safety_factor": "Коэф. запаса",
}


def _to_source_lines(text: str) -> list[str]:
    """Format cell text as a standard nbformat list of lines preserving trailing newlines."""
    if not text:
        return []
    raw_lines = text.splitlines()
    if not raw_lines:
        return []
    return [f"{line}\n" for line in raw_lines[:-1]] + [raw_lines[-1]]


def _sanitize_cell_id(prefix: str, index: int) -> str:
    clean = re.sub(r"[^A-Za-z0-9_-]", "-", prefix).strip("-") or "cell"
    return f"om-{clean[:40]}-{index:03d}"


def _make_markdown_cell(
    cell_id: str,
    text: str,
    *,
    om_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if om_meta:
        meta["openmath"] = om_meta
    return {
        "id": cell_id,
        "cell_type": "markdown",
        "metadata": meta,
        "source": _to_source_lines(text),
    }


def _make_code_cell(
    cell_id: str,
    code: str,
    *,
    execution_count: int | None = None,
    stdout_lines: list[str] | None = None,
    om_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if om_meta:
        meta["openmath"] = om_meta
    outputs: list[dict[str, Any]] = []
    if stdout_lines:
        outputs.append(
            {
                "output_type": "stream",
                "name": "stdout",
                "text": _to_source_lines("\n".join(stdout_lines)),
            }
        )
    return {
        "id": cell_id,
        "cell_type": "code",
        "execution_count": execution_count,
        "metadata": meta,
        "outputs": outputs,
        "source": _to_source_lines(code),
    }


def _build_setup_code() -> str:
    return "\n".join(
        [
            "# OpenMath environment setup (Pint physical units + engineering builtins)",
            "import math",
            "from math import acos, asin, atan, ceil, cos, exp, floor, log10, pi, sin, sqrt, tan",
            "import numpy as np",
            "import pint",
            "",
            "try:",
            "    from openmath.units import get_ureg",
            "    ureg = get_ureg()",
            "except Exception:",
            "    ureg = pint.UnitRegistry()",
            "",
            "try:",
            "    from openmath.engine.gost_catalog import make_gost_builtins",
            "    globals().update(make_gost_builtins())",
            "except Exception:",
            "    pass",
            "",
            "def Q(value, unit):",
            "    return ureg.Quantity(value, unit)",
            "",
            "def ln(x):",
            "    return math.log(x.magnitude if isinstance(x, pint.Quantity) else x)",
            "",
            "def if_cond(cond, true_val, false_val):",
            "    return true_val if bool(cond) else false_val",
            "",
            "def _to_unit(val, unit):",
            "    if unit and isinstance(val, pint.Quantity):",
            "        return val.to(unit)",
            "    return val",
            "",
            "def _fmt(val):",
            "    if isinstance(val, pint.Quantity):",
            '        return f"{float(val.magnitude):.6g} {val.units:~}"',
            "    if isinstance(val, float):",
            '        return f"{val:.6g}"',
            "    return str(val)",
            "",
            "results = {}",
        ]
    )


def _format_math_region_code(r: Region, eval_idx: int) -> tuple[list[str], list[str], dict[str, Any]]:
    """Build executable Python lines, preview stdout lines, and round-trip metadata for a math region."""
    expr = (r.expression or "").strip()
    latex_str = (r.latex or expr_to_latex(expr) or "").strip()
    code_lines: list[str] = []
    stdout_lines: list[str] = []

    if latex_str:
        code_lines.append(f"# LaTeX: $${latex_str}$$")
    elif expr:
        code_lines.append(f"# OpenMath: {expr}")

    m_fn = _FUNC_DEF_RE.match(expr)
    m = _LHS_DEF_RE.match(expr)
    target_u = _norm_unit_for_pint(r.result_unit) if r.result_unit else ""
    unit_comment = f"  # [{r.result_unit}]" if r.result_unit else ""

    if m_fn:
        fn_name = m_fn.group(1)
        fn_args = m_fn.group(2).strip()
        rhs_py = _openmath_rhs_to_python(m_fn.group(3))
        code_lines.append(f"def {fn_name}({fn_args}):")
        if target_u:
            code_lines.append(f"    return _to_unit({rhs_py}, {target_u!r}){unit_comment}")
        else:
            code_lines.append(f"    return {rhs_py}{unit_comment}")
    elif m:
        var_name = m.group(1)
        rhs_py = _openmath_rhs_to_python(m.group(2))
        if target_u:
            code_lines.append(f"{var_name} = _to_unit({rhs_py}, {target_u!r}){unit_comment}")
        else:
            code_lines.append(f"{var_name} = {rhs_py}{unit_comment}")
        if r.operator == "define_eval" or r.alias_role == "output":
            code_lines.append(f"results[{var_name!r}] = {var_name}")
            code_lines.append(f'print("{var_name} =", _fmt({var_name}))')
    else:
        rhs_py = _openmath_rhs_to_python(expr)
        key = r.alias or f"eval_{eval_idx}"
        if target_u:
            code_lines.append(f"results[{key!r}] = _to_unit({rhs_py}, {target_u!r}){unit_comment}")
        else:
            code_lines.append(f"results[{key!r}] = {rhs_py}{unit_comment}")
        code_lines.append(f'print("{key} =", _fmt(results[{key!r}]))')

    if r.result is not None and r.result.ok and r.result.display_value:
        lhs_label = m.group(1) if m else (r.alias or f"eval_{eval_idx}")
        if r.operator != "define" or r.alias_role == "output":
            val_txt = f"{r.result.display_value} {r.result.unit}".strip()
            stdout_lines.append(f"{lhs_label} = {val_txt}")

    region_meta: dict[str, Any] = {
        "id": r.id,
        "kind": "math",
        "expression": expr,
        "operator": r.operator,
        "result_unit": r.result_unit,
        "alias": r.alias,
        "alias_role": r.alias_role,
        "show_substitution": r.show_substitution,
    }
    return code_lines, stdout_lines, region_meta


def _build_summary_markdown(ws: Worksheet) -> str:
    """Build final Markdown summary cell with evaluated outputs and Design Checks."""
    # Lazy import to avoid circular import chains (batch -> exporters -> checks -> batch)
    from openmath.checks import extract_design_checks

    lines: list[str] = ["## Сводка результатов расчёта", ""]

    result_rows: list[tuple[str, str, str]] = []
    for r in ws.sorted_regions():
        if r.kind != "math" or r.result is None or not r.result.ok:
            continue
        if r.operator == "define" and r.alias_role != "output":
            continue
        m = _LHS_DEF_RE.match((r.expression or "").strip())
        name = r.alias or (m.group(1) if m else r.id)
        val_disp = r.result.display_value or str(r.result.value)
        unit_disp = r.result.unit or r.result_unit or ""
        result_rows.append((name, val_disp, unit_disp))

    if result_rows:
        lines.append("| Параметр | Значение | Единица |")
        lines.append("| --- | --- | --- |")
        for name, val_disp, unit_disp in result_rows:
            safe_val = str(val_disp).replace("|", "\\|")
            safe_unit = str(unit_disp).replace("|", "\\|")
            lines.append(f"| `{name}` | {safe_val} | {safe_unit} |")
        lines.append("")
    else:
        lines.append("_Вычисленные выходные параметры отсутствуют._")
        lines.append("")

    checks_rep = extract_design_checks(ws, auto_evaluate=False)
    if checks_rep.total_checks > 0:
        lines.append("## Ведомость проверок расчёта (Design Checks)")
        lines.append("")
        lines.append("| Проверка | Тип | Значение | Коэф. исп. / Запас | Статус |")
        lines.append("| --- | --- | --- | --- | --- |")
        for chk in checks_rep.checks:
            kind_lbl = _CHECK_KIND_LABELS.get(chk.kind, chk.kind)
            val_txt = chk.display_value or str(chk.value)
            if chk.unit:
                val_txt = f"{val_txt} {chk.unit}"
            metric_parts: list[str] = []
            if chk.utilization_pct is not None:
                metric_parts.append(f"{chk.utilization_pct:.1f}%")
            if chk.margin is not None:
                metric_parts.append(f"запас {chk.margin:+.3g}")
            metric_txt = " / ".join(metric_parts) if metric_parts else "—"
            status_txt = "PASS" if chk.status == "PASS" else "FAIL"
            safe_chk_val = val_txt.replace("|", "\\|")
            lines.append(
                f"| `{chk.label}` | {kind_lbl} | {safe_chk_val} | {metric_txt} | **{status_txt}** |"
            )
        lines.append("")
        overall = "PASS" if checks_rep.ok else "FAIL"
        extra = (
            f", максимальный коэффициент использования: **{checks_rep.max_utilization_pct:.1f}%**"
            if checks_rep.max_utilization_pct is not None
            else ""
        )
        lines.append(
            f"**Итог проверок:** {overall} ({checks_rep.passed}/{checks_rep.total_checks} выполнено{extra})."
        )

    return "\n".join(lines).strip()


def worksheet_to_ipynb_dict(
    worksheet: Worksheet,
    *,
    auto_evaluate: bool = True,
) -> dict[str, Any]:
    """Convert an OpenMath ``Worksheet`` into a Jupyter Notebook (`nbformat 4.5`) dictionary."""
    if auto_evaluate:
        from openmath.engine.evaluator import evaluate_worksheet

        ws = evaluate_worksheet(worksheet)
    else:
        ws = worksheet

    title = (ws.title or "OpenMath Calculation").strip()
    author = (ws.author or "").strip()

    cells: list[dict[str, Any]] = []
    cell_idx = 0
    exec_idx = 0

    def _next_id(prefix: str) -> str:
        nonlocal cell_idx
        cell_idx += 1
        return _sanitize_cell_id(prefix, cell_idx)

    # 1. Title Markdown cell
    hdr_lines = [f"# {title}"]
    if ws.description:
        hdr_lines.extend(["", ws.description.strip()])
    if author:
        hdr_lines.extend(["", f"**Автор:** {author}"])
    cells.append(
        _make_markdown_cell(
            _next_id("header"),
            "\n".join(hdr_lines),
            om_meta={"role": "header", "title": title, "author": author, "description": ws.description or ""},
        )
    )

    # 2. Setup Code cell (Pint + OpenMath helpers)
    exec_idx += 1
    cells.append(
        _make_code_cell(
            _next_id("setup"),
            _build_setup_code(),
            execution_count=exec_idx,
            om_meta={"role": "setup"},
        )
    )

    # 3. Walk regions in reading order, batching consecutive math regions into cohesive code cells
    math_code_buf: list[str] = []
    math_stdout_buf: list[str] = []
    math_meta_buf: list[dict[str, Any]] = []
    eval_counter = 0

    def _flush_math_cell() -> None:
        nonlocal exec_idx
        if not math_code_buf:
            return
        exec_idx += 1
        cells.append(
            _make_code_cell(
                _next_id("math"),
                "\n".join(math_code_buf),
                execution_count=exec_idx,
                stdout_lines=math_stdout_buf or None,
                om_meta={"role": "math", "regions": list(math_meta_buf)},
            )
        )
        math_code_buf.clear()
        math_stdout_buf.clear()
        math_meta_buf.clear()

    for r in ws.sorted_regions():
        if r.kind == "math":
            expr = (r.expression or "").strip()
            if not expr:
                continue
            eval_counter += 1
            c_lines, out_lines, r_meta = _format_math_region_code(r, eval_counter)
            if math_code_buf:
                math_code_buf.append("")
            math_code_buf.extend(c_lines)
            math_stdout_buf.extend(out_lines)
            math_meta_buf.append(r_meta)
            continue

        _flush_math_cell()

        if r.kind == "text":
            txt = (r.text or "").strip()
            if not txt:
                continue
            if r.text_style == "title":
                md = f"## {txt}"
            elif r.text_style == "heading":
                md = f"## {txt}"
            elif r.text_style == "note":
                md = f"> {txt}"
            else:
                md = txt
            cells.append(
                _make_markdown_cell(
                    _next_id("text"),
                    md,
                    om_meta={"role": "text", "region_id": r.id, "text_style": r.text_style, "text": txt},
                )
            )

        elif r.kind == "area":
            area_title = (r.area_title or "Область расчёта").strip()
            cells.append(
                _make_markdown_cell(
                    _next_id("area"),
                    f"## {area_title}",
                    om_meta={"role": "area", "region_id": r.id, "area_title": area_title},
                )
            )

        elif r.kind == "table":
            t_lines: list[str] = []
            if r.table_name:
                t_lines.append(f"### Таблица: {r.table_name}")
                t_lines.append("")
            hdrs = [
                f"{h} [{r.column_units[i]}]" if (i < len(r.column_units) and r.column_units[i]) else str(h)
                for i, h in enumerate(r.headers)
            ]
            if hdrs:
                t_lines.append("| " + " | ".join(h.replace("|", "\\|") for h in hdrs) + " |")
                t_lines.append("| " + " | ".join("---" for _ in hdrs) + " |")
                for row in r.rows:
                    cells_txt = [str(row[i]).replace("|", "\\|") if i < len(row) else "" for i in range(len(hdrs))]
                    t_lines.append("| " + " | ".join(cells_txt) + " |")
            cells.append(
                _make_markdown_cell(
                    _next_id("table"),
                    "\n".join(t_lines) or f"### Таблица: {r.table_name or r.id}",
                    om_meta={
                        "role": "table",
                        "region_id": r.id,
                        "table_name": r.table_name,
                        "headers": list(r.headers),
                        "rows": [list(row) for row in r.rows],
                        "column_units": list(r.column_units),
                    },
                )
            )

        elif r.kind == "program":
            exec_idx += 1
            p_lines = [f"# OpenMath Program Block: {r.program_target or r.id}"]
            for ln in (r.program_code or "").splitlines():
                p_lines.append(f"# {ln}")
            p_out: list[str] = []
            if r.result is not None and r.result.ok:
                val_txt = f"{r.result.display_value} {r.result.unit}".strip()
                p_out.append(f"{r.program_target or r.id} = {val_txt}")
            cells.append(
                _make_code_cell(
                    _next_id("program"),
                    "\n".join(p_lines),
                    execution_count=exec_idx,
                    stdout_lines=p_out or None,
                    om_meta={"role": "program", "region_id": r.id, "program_target": r.program_target},
                )
            )

        elif r.kind == "solve":
            exec_idx += 1
            s_lines = [f"# OpenMath Solve Block ({r.solve_mode})"]
            for c in r.constraints:
                s_lines.append(f"# Constraint: {c}")
            s_out: list[str] = []
            if r.result is not None and r.result.ok and r.result.display_value:
                s_out.append(f"solve => {r.result.display_value}")
            cells.append(
                _make_code_cell(
                    _next_id("solve"),
                    "\n".join(s_lines),
                    execution_count=exec_idx,
                    stdout_lines=s_out or None,
                    om_meta={"role": "solve", "region_id": r.id, "solve_mode": r.solve_mode},
                )
            )

        elif r.kind == "plot":
            p_title = r.plot_title or "График"
            exprs_txt = ", ".join(f"`{e}`" for e in (r.plot_exprs or []))
            md = f"### График: {p_title}\n\nВыражения: {exprs_txt or '—'} (переменная `{r.plot_var}`, диапазон `[{r.x_min}, {r.x_max}]`)."
            cells.append(
                _make_markdown_cell(
                    _next_id("plot"),
                    md,
                    om_meta={"role": "plot", "region_id": r.id, "plot_title": p_title},
                )
            )

    _flush_math_cell()

    # 4. Final Summary & Design Checks Markdown cell
    cells.append(
        _make_markdown_cell(
            _next_id("summary"),
            _build_summary_markdown(ws),
            om_meta={"role": "summary"},
        )
    )

    return {
        "nbformat": _NBFORMAT,
        "nbformat_minor": _NBFORMAT_MINOR,
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {
                "name": "python",
                "version": "3.11",
                "mimetype": "text/x-python",
                "file_extension": ".py",
                "codemirror_mode": {"name": "ipython", "version": 3},
                "pygments_lexer": "ipython3",
            },
            "openmath": {
                "format_version": "1.0",
                "title": title,
                "author": author,
            },
        },
        "cells": cells,
    }


def worksheet_to_ipynb(
    worksheet: Worksheet,
    *,
    auto_evaluate: bool = True,
) -> str:
    """Serialize an OpenMath ``Worksheet`` to a pretty-printed Jupyter `.ipynb` JSON string."""
    nb = worksheet_to_ipynb_dict(worksheet, auto_evaluate=auto_evaluate)
    return json.dumps(nb, ensure_ascii=False, indent=2) + "\n"


def export_ipynb(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    auto_evaluate: bool = True,
) -> pathlib.Path:
    """Export an OpenMath ``Worksheet`` to a Jupyter Notebook `.ipynb` file."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(worksheet_to_ipynb(worksheet, auto_evaluate=auto_evaluate), encoding="utf-8", newline="\n")
    return dst

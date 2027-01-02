"""Unified Service API layer sitting directly on top of the OpenMath Core Engine.

Provides stable, JSON-serializable contracts shared by the CLI, REST API, and MCP server
(`openmath-mcp`), avoiding any logic duplication across transports.
"""

from __future__ import annotations

import pathlib
from typing import Any

from openmath.batch import apply_inputs, batch_variants, extract_outputs, load_template
from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import GostStamp, PageSettings, Region, Worksheet


def _resolve_worksheet(source: Worksheet | dict[str, Any] | str | pathlib.Path) -> Worksheet:
    if isinstance(source, Worksheet):
        return source
    if isinstance(source, dict):
        return Worksheet.model_validate(source)
    return load_template(source)


def _summarize_worksheet(ws: Worksheet) -> dict[str, Any]:
    errors = [
        {"region_id": r.id, "expression": r.expression, "error": r.result.error}
        for r in ws.sorted_regions()
        if r.result and not r.result.ok
    ]
    return {
        "ok": len(errors) == 0,
        "title": ws.title,
        "author": ws.author,
        "regions_count": len(ws.regions),
        "inputs_aliases": [r.alias for r in ws.regions if r.alias and r.alias_role == "input"],
        "outputs_aliases": [r.alias for r in ws.regions if r.alias and r.alias_role == "output"],
        "outputs": extract_outputs(ws),
        "errors": errors,
        "worksheet": ws.model_dump(mode="json"),
    }


def open_sheet_service(path: str | pathlib.Path, evaluate: bool = True) -> dict[str, Any]:
    """Open an `.mcdx` or `.omath.json` worksheet, optionally recalculate, and return structured summary."""
    p = pathlib.Path(path).resolve()
    ws = read_mcdx(p) if p.suffix.lower() == ".mcdx" else Worksheet.from_json(p.read_text(encoding="utf-8"))
    if evaluate:
        ws = evaluate_worksheet(ws)
    res = _summarize_worksheet(ws)
    res["source_file"] = p.name
    return res


def create_sheet_service(
    title: str,
    regions: list[dict[str, Any]],
    *,
    author: str = "",
    description: str = "",
    gost_frame: bool = False,
    gost_code: str = "",
    precision: int = 4,
    save_path: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    """Create a new OpenMath worksheet from region definitions, evaluate it, and optionally save to disk."""
    parsed_regions: list[Region] = []
    cur_y = 18.0
    for idx, item in enumerate(regions, 1):
        data = dict(item)
        data.setdefault("id", f"r{idx}")
        data.setdefault("kind", "math")
        data.setdefault("page", 1)
        data.setdefault("x", 20.0)
        if "y" not in data:
            data["y"] = cur_y
            cur_y += 16.0 if data["kind"] in ("math", "text") else 48.0
        else:
            cur_y = max(cur_y, float(data["y"]) + 16.0)
        parsed_regions.append(Region.model_validate(data))

    ps = PageSettings(
        gost_frame=gost_frame,
        gost_stamp=GostStamp(document_code=gost_code, title=title, author=author),
        precision=precision,
    )
    ws = Worksheet(
        title=title,
        author=author,
        description=description,
        page_settings=ps,
        regions=parsed_regions,
    )
    ws_eval = evaluate_worksheet(ws)

    saved_file: str | None = None
    if save_path:
        dst = pathlib.Path(save_path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.suffix.lower() == ".mcdx":
            write_mcdx(ws_eval, dst)
        else:
            dst.write_text(ws_eval.to_json(indent=2), encoding="utf-8")
        saved_file = str(dst)

    out = _summarize_worksheet(ws_eval)
    if saved_file:
        out["saved_path"] = saved_file
    return out


def evaluate_sheet_service(
    source: Worksheet | dict[str, Any] | str | pathlib.Path,
    *,
    inputs: dict[str, Any] | None = None,
    outputs: list[str] | None = None,
) -> dict[str, Any]:
    """Evaluate a worksheet with optional input overrides and dimensional verification."""
    ws = _resolve_worksheet(source)
    if inputs:
        ws = apply_inputs(ws, inputs)
    ws_eval = evaluate_worksheet(ws)
    summary = _summarize_worksheet(ws_eval)
    if outputs:
        summary["outputs"] = extract_outputs(ws_eval, outputs)
    return summary


def solve_service(
    guesses: dict[str, str],
    constraints: list[str],
    *,
    mode: str = "find",
    objective: str = "",
    variables: dict[str, Any] | None = None,
    targets: list[str] | None = None,
    target_units: dict[str, str] | None = None,
    precision: int = 4,
) -> dict[str, Any]:
    """Execute a unit-aware Solve Block (`find`, `minimize`, `maximize`) directly via the core engine."""
    regions: list[Region] = []
    y = 15.0
    if variables:
        for idx, (k, v) in enumerate(variables.items(), 1):
            if isinstance(v, dict) and "value" in v:
                rhs = f"{v['value']} {v.get('units', '')}".strip()
            else:
                rhs = str(v)
            regions.append(Region(id=f"v{idx}", kind="math", y=y, expression=f"{k} := {rhs}", operator="define"))
            y += 12.0

    valid_modes = {"find", "minimize", "maximize", "minerr", "odesolve", "pdesolve"}
    mode_norm = str(mode or "find").strip().lower()
    if mode_norm not in valid_modes:
        raise ValueError(f"Unsupported solve mode '{mode}'. Expected one of: {', '.join(sorted(valid_modes))}.")

    solve_reg = Region(
        id="solve_main",
        kind="solve",
        y=y + 5.0,
        solve_mode=mode_norm,  # type: ignore[arg-type]
        guesses={str(k): str(v) for k, v in guesses.items()},
        constraints=list(constraints),
        objective=objective,
        targets=list(targets) if targets else list(guesses.keys()),
        target_units=dict(target_units or {}),
    )
    regions.append(solve_reg)

    ws = Worksheet(title="Solve Block", page_settings=PageSettings(precision=precision), regions=regions)
    ws_eval = evaluate_worksheet(ws)
    res_reg = next(r for r in ws_eval.regions if r.id == "solve_main")
    if not res_reg.result or not res_reg.result.ok:
        return {
            "ok": False,
            "error": res_reg.result.error if res_reg.result else "Solve block failed",
            "solved_variables": {},
        }
    return {
        "ok": True,
        "mode": solve_reg.solve_mode,
        "display": res_reg.result.display_value,
        "latex": res_reg.result.latex,
        "solved_variables": res_reg.result.solved_variables or {},
    }


def export_sheet_service(
    source: Worksheet | dict[str, Any] | str | pathlib.Path,
    export_format: str,
    out_path: str | pathlib.Path,
    *,
    gost_frame: bool | None = None,
    validate_mcdx: bool = True,
) -> dict[str, Any]:
    """Evaluate and export a worksheet to `.mcdx`, `.pdf`, `.docx` (OMML), or `.omath.json`."""
    ws = _resolve_worksheet(source)
    if gost_frame is not None:
        ws.page_settings.gost_frame = gost_frame
    ws_eval = evaluate_worksheet(ws)

    fmt = export_format.lower().lstrip(".")
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    validation: dict[str, Any] | None = None
    if fmt == "mcdx":
        write_mcdx(ws_eval, dst)
        if validate_mcdx:
            validation = validate_mcdx_archive(dst)
    elif fmt == "pdf":
        from openmath.exporters.pdf_exporter import export_pdf

        export_pdf(ws_eval, dst)
    elif fmt == "docx":
        from openmath.exporters.docx_exporter import export_docx

        export_docx(ws_eval, dst)
    elif fmt in ("tex", "latex"):
        from openmath.exporters.latex_exporter import export_latex

        export_latex(ws_eval, dst)
    elif fmt in ("md", "markdown"):
        from openmath.exporters.markdown_exporter import export_markdown

        export_markdown(ws_eval, dst)
    elif fmt == "xlsx":
        from openmath.exporters.xlsx_exporter import export_xlsx

        export_xlsx(ws_eval, dst, auto_evaluate=False)
    elif fmt in ("html", "htm"):
        from openmath.exporters.html_exporter import export_html

        export_html(ws_eval, dst)
    elif fmt in ("omath", "json", "omath.json"):
        dst.write_text(ws_eval.to_json(indent=2), encoding="utf-8")
    else:
        raise ValueError(f"Unsupported export format: '{export_format}'")

    result: dict[str, Any] = {
        "ok": True,
        "format": fmt,
        "path": str(dst),
        "size_bytes": dst.stat().st_size,
        "outputs": extract_outputs(ws_eval),
    }
    if validation is not None:
        result["mcdx_validation"] = validation
    return result


def batch_variants_service(
    template: Worksheet | dict[str, Any] | str | pathlib.Path,
    variants: list[dict[str, Any]],
    out_dir: str | pathlib.Path,
    *,
    outputs: list[str] | None = None,
    formats: list[str] | tuple[str, ...] = ("omath", "mcdx", "pdf", "docx"),
) -> dict[str, Any]:
    """Run batch_variants over 1..100+ variants and return structured deliverables summary."""
    ws_tpl = _resolve_worksheet(template)
    out_root = pathlib.Path(out_dir).resolve()
    summary = batch_variants(
        template=ws_tpl,
        variants=variants,
        out_dir=out_root,
        outputs=outputs,
        formats=tuple(formats),
    )
    return {
        "ok": True,
        "variants_count": len(summary),
        "out_dir": str(out_root),
        "summary_csv": str(out_root / "summary.csv"),
        "summary_json": str(out_root / "summary.json"),
        "variants": summary,
    }


def symbolic_eval_service(
    expression: str,
    *,
    modifiers: list[str] | str | None = None,
    variables: dict[str, Any] | None = None,
    precision: int = 6,
) -> dict[str, Any]:
    """Evaluate a symbolic CAS expression with optional modifier chain and variable context (including units/matrices)."""
    import os as _os
    import numpy as _np
    from openmath.engine.evaluator import (
        _ISOLATED_SYMBOLIC_HOOK,
        _eval_symbolic_full,
        _make_base_env,
        evaluate_worksheet,
    )

    if _os.environ.get("OPENMATH_IN_ISOLATED_WORKER") != "1":
        sym_hook = _ISOLATED_SYMBOLIC_HOOK.get()
        if sym_hook is not None:
            return sym_hook(
                {
                    "expression": expression,
                    "modifiers": modifiers,
                    "variables": variables,
                    "precision": int(precision),
                }
            )

    expr_clean = str(expression or "").strip()
    if not expr_clean:
        raise ValueError("Expression must not be empty.")
    if modifiers:
        mod_chain = ", ".join(str(m).strip() for m in modifiers if str(m).strip()) if isinstance(modifiers, list) else str(modifiers).strip()
        if mod_chain:
            if "->" in expr_clean:
                expr_clean = f"{expr_clean}, {mod_chain}"
            else:
                expr_clean = f"{expr_clean} -> {mod_chain}"

    env = _make_base_env()
    if variables:
        import re as _re

        _var_ident_re = _re.compile(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$")
        regions_v = []
        for i, (k, v) in enumerate(variables.items(), 1):
            k_clean = str(k).strip()
            if not _var_ident_re.match(k_clean) or k_clean.startswith("_"):
                raise ValueError(f"Invalid variable name '{k}' in symbolic context.")
            if isinstance(v, str):
                if "\n" in v or "\r" in v or ":=" in v:
                    raise ValueError(f"Invalid variable value expression for '{k_clean}'.")
                expr_v = f"{k_clean} := {v}"
            elif isinstance(v, list):
                expr_v = f"{k_clean} := matrix({v})"
            else:
                expr_v = f"{k_clean} := {v}"
            regions_v.append(
                Region(id=f"v{i}", kind="math", operator="define", expression=expr_v, page=1, x=20, y=20 + i * 12)
            )
        ws_v = evaluate_worksheet(Worksheet(title="symbolic_ctx", regions=regions_v))
        # Also evaluate directly into env so symbolic matrices/units are available
        from openmath.engine.evaluator import _eval_ast_expr, preprocess_expression

        defined_v: set[str] = set()
        for r_v in ws_v.regions:
            lhs_v, rhs_v = r_v.expression.split(":=", 1)
            vname = lhs_v.strip()
            try:
                env[vname] = _eval_ast_expr(preprocess_expression(rhs_v.strip(), defined_v), env, defined_v)
                defined_v.add(vname)
            except Exception:
                pass

    disp_str, latex_str, num_val, _raw_sym = _eval_symbolic_full(expr_clean, env)
    num_json: Any = None
    if isinstance(num_val, _np.ndarray):
        num_json = num_val.tolist()
    elif isinstance(num_val, complex):
        num_json = {"re": float(num_val.real), "im": float(num_val.imag)}
    elif num_val is not None:
        num_json = num_val

    return {
        "ok": True,
        "expression": expr_clean,
        "result_text": disp_str,
        "result_latex": latex_str,
        "numeric_value": num_json,
        "precision": int(precision),
    }

"""Batch variant generator (`batch_variants`) for OpenMath and Mathcad Prime (.mcdx) templates.

Takes a calculation template (`.omath.json` or `.mcdx`) and a list of input variants,
recalculates every variant with full physical unit checking, and exports clean deliverables
(`.omath.json`, `.mcdx`, `.pdf`, `.docx`) plus `summary.csv` (UTF-8-SIG, `;`) and `summary.json`.
"""

from __future__ import annotations

import concurrent.futures
import copy
import csv
import io
import json
import pathlib
import re
import zipfile
from typing import Any

from openmath.engine.evaluator import evaluate_worksheet
from openmath.excel_io import load_variants_file, write_summary_xlsx
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_merged_pdf, export_pdf
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.models import Worksheet


def _safe_human_filename(label: str, ext: str, max_utf8_bytes: int = 60) -> str:
    """Create a clean human-readable filename without underscores and within 64 UTF-8 bytes."""
    clean = re.sub(r'[\\/:*?"<>|_]+', " ", str(label)).strip()
    clean = re.sub(r"\s+", " ", clean) or "Variant"
    ext_norm = ext if ext.startswith(".") else f".{ext}"
    budget = max(8, max_utf8_bytes - len(ext_norm.encode("utf-8")))
    out = ""
    for ch in clean:
        if len((out + ch).encode("utf-8")) > budget:
            break
        out += ch
    return f"{out.strip() or 'Variant'}{ext_norm}"


def _format_input_rhs(val: Any) -> str:
    """Format a variant input value (scalar, {value, units}, string, matrix) as OpenMath RHS."""
    if isinstance(val, dict) and "value" in val:
        u = str(val.get("units") or "").strip()
        return f"{val['value']} {u}".strip()
    if isinstance(val, list):
        return f"matrix({json.dumps(val)})"
    if isinstance(val, (int, float)):
        return repr(val)
    return str(val).strip()


def apply_inputs(worksheet: Worksheet, inputs: dict[str, Any]) -> Worksheet:
    """Apply a dictionary of input overrides (by automation alias OR left-hand variable name)."""
    ws = copy.deepcopy(worksheet)
    for region in ws.regions:
        if region.kind != "math":
            continue
        matched_key = None
        if region.alias and region.alias in inputs:
            matched_key = region.alias
        elif ":=" in region.expression:
            lhs = region.expression.split(":=", 1)[0].strip()
            if lhs in inputs:
                matched_key = lhs

        if matched_key is not None:
            rhs_new = _format_input_rhs(inputs[matched_key])
            if ":=" in region.expression:
                lhs = region.expression.split(":=", 1)[0].strip()
                region.expression = f"{lhs} := {rhs_new}"
            else:
                region.expression = f"{matched_key} := {rhs_new}"
            region.latex = ""  # Re-derive clean LaTeX on evaluation/export
    return ws


def extract_outputs(worksheet: Worksheet, outputs: list[str] | None = None) -> dict[str, Any]:
    """Collect evaluated output values by automation alias or variable name."""
    results: dict[str, Any] = {}
    wanted = set(outputs) if outputs else None

    for region in worksheet.sorted_regions():
        if not region.result:
            continue
        if region.kind == "math":
            keys: list[str] = []
            if region.alias:
                keys.append(region.alias)
            if ":=" in region.expression:
                lhs = region.expression.split(":=", 1)[0].strip()
                if "(" not in lhs:
                    keys.append(lhs)
            elif region.expression.strip():
                clean_lhs = region.expression.rstrip("= ").strip()
                if clean_lhs.isidentifier():
                    keys.append(clean_lhs)

            for key in keys:
                if wanted is None:
                    if region.alias_role == "output" or region.operator in ("eval", "define_eval"):
                        results[key] = {
                            "value": region.result.value,
                            "display": region.result.display_value,
                            "unit": region.result.unit,
                            "ok": region.result.ok,
                            "error": region.result.error,
                        }
                elif key in wanted:
                    results[key] = {
                        "value": region.result.value,
                        "display": region.result.display_value,
                        "unit": region.result.unit,
                        "ok": region.result.ok,
                        "error": region.result.error,
                    }

        elif region.kind == "solve" and region.result.solved_variables:
            for k, info in region.result.solved_variables.items():
                if wanted is None or k in wanted:
                    results[k] = {
                        "value": info["value"],
                        "display": info["display"],
                        "unit": info["unit"],
                        "ok": region.result.ok,
                        "error": region.result.error,
                    }

        elif region.kind == "program" and region.program_target:
            k = region.program_target
            if wanted is None or k in wanted:
                results[k] = {
                    "value": region.result.value,
                    "display": region.result.display_value,
                    "unit": region.result.unit,
                    "ok": region.result.ok,
                    "error": region.result.error,
                }

    return results


def load_template(template_path: str | pathlib.Path) -> Worksheet:
    """Load a template worksheet from `.omath.json` or `.mcdx`."""
    p = pathlib.Path(template_path).resolve()
    if p.suffix.lower() == ".mcdx":
        return read_mcdx(p)
    return Worksheet.from_json(p.read_text(encoding="utf-8"))


def batch_variants(
    template: Worksheet | str | pathlib.Path,
    variants: list[dict[str, Any]] | str | pathlib.Path,
    out_dir: str | pathlib.Path,
    outputs: list[str] | None = None,
    formats: tuple[str, ...] = ("omath", "mcdx", "pdf", "docx"),
    *,
    write_xlsx_summary: bool = True,
    variants_sheet: str | int = "",
    workers: int = 1,
    merge_pdf: bool = False,
) -> list[dict[str, Any]]:
    """Run batch recalculation across N variants and write deliverables + summary.csv/json/xlsx.

    Supports deterministic multi-threaded execution (`workers > 1`) and assembling
    a combined multi-variant vector PDF album (`merge_pdf=True`, saved as `Batch Album.pdf`).
    """
    ws_tpl = template if isinstance(template, Worksheet) else load_template(template)
    variant_list = (
        load_variants_file(variants, sheet=variants_sheet)
        if isinstance(variants, (str, pathlib.Path))
        else list(variants)
    )
    out_root = pathlib.Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    fmt_set = {f.lower().lstrip(".") for f in formats}
    eff_workers = max(1, int(workers))

    def _run_one(idx_item: tuple[int, dict[str, Any]]) -> tuple[int, dict[str, Any], Worksheet]:
        idx, item = idx_item
        label = str(item.get("name") or f"Вариант {idx}")
        inputs = dict(item.get("inputs") or {})
        ws_var = apply_inputs(ws_tpl, inputs)
        ws_var.title = f"{ws_tpl.title} — {label}" if ws_tpl.title else label
        ws_eval = evaluate_worksheet(ws_var)

        files_written: dict[str, str] = {}
        if "omath" in fmt_set or "json" in fmt_set:
            p = out_root / _safe_human_filename(label, ".omath.json")
            p.write_text(ws_eval.to_json(indent=2), encoding="utf-8")
            files_written["omath"] = p.name
        if "mcdx" in fmt_set:
            p = out_root / _safe_human_filename(label, ".mcdx")
            write_mcdx(ws_eval, p)
            files_written["mcdx"] = p.name
        if "pdf" in fmt_set:
            p = out_root / _safe_human_filename(label, ".pdf")
            export_pdf(ws_eval, p)
            files_written["pdf"] = p.name
        if "docx" in fmt_set:
            p = out_root / _safe_human_filename(label, ".docx")
            export_docx(ws_eval, p)
            files_written["docx"] = p.name

        out_vals = extract_outputs(ws_eval, outputs)
        row_entry = {
            "variant": label,
            "inputs": inputs,
            "outputs": out_vals,
            "files": files_written,
        }
        return idx, row_entry, ws_eval

    indexed_items = list(enumerate(variant_list, 1))
    if eff_workers > 1 and len(indexed_items) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(eff_workers, len(indexed_items))) as pool:
            completed = list(pool.map(_run_one, indexed_items))
        completed.sort(key=lambda t: t[0])
    else:
        completed = [_run_one(pair) for pair in indexed_items]

    summary: list[dict[str, Any]] = [row for _, row, _ in completed]
    evaluated_sheets: list[Worksheet] = [ws_ev for _, _, ws_ev in completed]

    if merge_pdf and evaluated_sheets:
        album_path = out_root / "Batch Album.pdf"
        export_merged_pdf(
            evaluated_sheets,
            album_path,
            album_title=f"{ws_tpl.title or 'OpenMath Batch'} (Альбом вариантов)",
        )
        for row in summary:
            row["files"]["merged_pdf"] = album_path.name

    # Write summary.json
    (out_root / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Write summary.csv (UTF-8-SIG with ';' delimiter for Excel)
    if summary:
        all_out_keys: list[str] = []
        for row in summary:
            for k in row["outputs"].keys():
                if k not in all_out_keys:
                    all_out_keys.append(k)

        fieldnames = ["variant"]
        for k in all_out_keys:
            fieldnames.append(k)
            fieldnames.append(f"{k} [unit]")

        with (out_root / "summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=";")
            writer.writeheader()
            for row in summary:
                flat: dict[str, Any] = {"variant": row["variant"]}
                for k in all_out_keys:
                    info = row["outputs"].get(k)
                    if isinstance(info, dict):
                        flat[k] = info.get("display") or info.get("value", "")
                        flat[f"{k} [unit]"] = info.get("unit", "")
                    else:
                        flat[k] = info or ""
                        flat[f"{k} [unit]"] = ""
                writer.writerow(flat)

        if write_xlsx_summary:
            write_summary_xlsx(out_root / "summary.xlsx", summary)

    return summary


def batch_variants_zip_bytes(
    template: Worksheet,
    variants: list[dict[str, Any]],
    outputs: list[str] | None = None,
    formats: tuple[str, ...] = ("omath", "mcdx", "pdf", "docx"),
) -> tuple[bytes, list[dict[str, Any]]]:
    """Run batch_variants into an in-memory ZIP archive (for REST API / Web UI download)."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="openmath_batch_") as tmp:
        summary = batch_variants(template, variants, tmp, outputs=outputs, formats=formats)
        buf = io.BytesIO()
        tmp_path = pathlib.Path(tmp)
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(tmp_path.iterdir()):
                if f.is_file():
                    zf.write(f, arcname=f.name)
        return buf.getvalue(), summary

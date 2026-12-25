"""Bidirectional Worksheet <-> CAD synchronization engine."""

from __future__ import annotations

import copy
import csv
import io
import json
import math
import pathlib
import shutil
import tempfile
import zipfile
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from openmath.batch import _safe_human_filename, apply_inputs, load_template
from openmath.cad.base import (
    CadBridge,
    CadBridgeError,
    CadParameter,
    CadSyncReport,
    convert_parameter_for_cad,
)
from openmath.cad.freecad_bridge import FreeCADBridge
from openmath.cad.json_bridge import JsonManifestBridge
from openmath.cad.kompas3d import Kompas3DBridge
from openmath.cad.openscad_bridge import OpenSCADBridge
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.units import format_unit_short


def detect_cad_bridge(
    path: str | pathlib.Path,
    *,
    backend: str | None = None,
    unit_map: Mapping[str, str] | None = None,
) -> CadBridge:
    """Instantiate the appropriate CadBridge by explicit backend name or file extension."""
    kind = (backend or "auto").strip().lower()
    ext = pathlib.Path(path).suffix.lower()

    if kind in ("kompas", "kompas3d", "kompas-3d"):
        return Kompas3DBridge(unit_map=unit_map)
    if kind in ("freecad", "fcstd"):
        return FreeCADBridge(unit_map=unit_map)
    if kind in ("openscad", "scad"):
        return OpenSCADBridge(unit_map=unit_map)
    if kind in ("json", "manifest"):
        return JsonManifestBridge(unit_map=unit_map)

    if kind != "auto":
        raise CadBridgeError(
            f"Unknown CAD backend '{backend}'. Expected auto|kompas3d|freecad|openscad|json."
        )

    if ext in (".m3d", ".a3d"):
        return Kompas3DBridge(unit_map=unit_map)
    if ext == ".fcstd":
        return FreeCADBridge(unit_map=unit_map)
    if ext == ".scad":
        return OpenSCADBridge(unit_map=unit_map)
    if ext == ".json":
        return JsonManifestBridge(unit_map=unit_map)

    raise CadBridgeError(
        f"Cannot auto-detect CAD backend for '{path}' (extension '{ext}'). "
        "Supported extensions: .m3d, .a3d, .FCStd, .scad, .json."
    )


def _region_var_name(region: Region) -> str:
    """Resolve primary variable/alias name of a math region."""
    if region.alias and region.alias.strip():
        return region.alias.strip()
    if ":=" in region.expression:
        lhs = region.expression.split(":=", 1)[0].strip()
        if "(" not in lhs:
            return lhs
    clean = region.expression.rstrip("= ").strip()
    if clean.isidentifier():
        return clean
    return ""


def _to_finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    return None


def extract_worksheet_cad_parameters(
    worksheet: Worksheet,
    *,
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "output",
    auto_evaluate: bool = True,
    include_programs: bool = True,
    include_solves: bool = True,
    unit_map: Mapping[str, str] | None = None,
    convert_to_cad_units: bool = False,
    default_length_unit: str = "mm",
    default_angle_unit: str = "deg",
) -> list[CadParameter]:
    """Extract numeric scalar parameters with physical units from an OpenMath Worksheet."""
    ws = worksheet
    if auto_evaluate and any(
        r.kind in ("math", "program", "solve") and r.result is None for r in ws.regions
    ):
        ws = evaluate_worksheet(ws)

    wanted = set(names) if names is not None else None
    u_map = dict(unit_map or {})
    collected: dict[str, CadParameter] = {}

    def _record(name: str, raw_val: Any, unit_str: str, comment: str = "", expr: str = "") -> None:
        num = _to_finite_float(raw_val)
        if num is None:
            return
        param = CadParameter(
            name=name,
            value=num,
            unit=format_unit_short(unit_str) if unit_str else "",
            comment=comment,
            expression=expr,
        )
        target_u = u_map.get(name, "").strip()
        if target_u or convert_to_cad_units:
            param = convert_parameter_for_cad(
                param,
                target_unit=target_u,
                default_length_unit=default_length_unit if convert_to_cad_units else "",
                default_angle_unit=default_angle_unit if convert_to_cad_units else "",
            )
        collected[name] = param

    for region in ws.sorted_regions():
        if not region.result or not region.result.ok:
            continue

        if region.kind == "math":
            candidate_names: list[str] = []
            if region.alias and region.alias.strip():
                candidate_names.append(region.alias.strip())
            if ":=" in region.expression:
                lhs = region.expression.split(":=", 1)[0].strip()
                if "(" not in lhs and lhs and lhs not in candidate_names:
                    candidate_names.append(lhs)
            elif region.expression.strip():
                clean_lhs = region.expression.rstrip("= ").strip()
                if clean_lhs.isidentifier() and clean_lhs not in candidate_names:
                    candidate_names.append(clean_lhs)

            if not candidate_names:
                continue

            if wanted is not None:
                matched = [n for n in candidate_names if n in wanted]
                for n in matched:
                    _record(n, region.result.value, region.result.unit, expr=region.expression)
            else:
                if role == "all" or region.alias_role == role:
                    primary = candidate_names[0]
                    _record(primary, region.result.value, region.result.unit, expr=region.expression)

        elif region.kind == "program" and include_programs and region.program_target:
            pname = region.program_target.strip()
            if wanted is not None:
                if pname in wanted:
                    _record(pname, region.result.value, region.result.unit)
            elif role in ("output", "all"):
                _record(pname, region.result.value, region.result.unit)

        elif region.kind == "solve" and include_solves and region.result.solved_variables:
            for sname, sinfo in region.result.solved_variables.items():
                if wanted is not None:
                    if sname in wanted:
                        _record(sname, sinfo.get("value"), str(sinfo.get("unit") or ""))
                elif role in ("output", "all"):
                    _record(sname, sinfo.get("value"), str(sinfo.get("unit") or ""))

    if wanted is not None:
        # Preserve caller order when explicit names are requested
        ordered = [collected[n] for n in names if n in collected]  # type: ignore[union-attr]
        return ordered
    return list(collected.values())


def export_worksheet_to_cad(
    worksheet: Worksheet,
    target_path: str | pathlib.Path,
    *,
    bridge: CadBridge | None = None,
    backend: str | None = None,
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "output",
    name_map: Mapping[str, str] | None = None,
    unit_map: Mapping[str, str] | None = None,
    rebuild: bool = True,
    save: bool = True,
    emit_macro: bool = False,
    macro_path: str | pathlib.Path | None = None,
) -> CadSyncReport:
    """Evaluate an OpenMath Worksheet and push its parameters into a CAD model or JSON manifest."""
    active_bridge = bridge or detect_cad_bridge(target_path, backend=backend)
    params = extract_worksheet_cad_parameters(
        worksheet,
        names=names,
        role=role,
        auto_evaluate=True,
    )

    if name_map:
        mapped: list[CadParameter] = []
        for p in params:
            new_name = name_map.get(p.name, p.name)
            mapped.append(p.model_copy(update={"name": new_name}))
        params = mapped

    # Map unit overrides through name_map if caller specified OpenMath names
    effective_unit_map: dict[str, str] = {}
    if unit_map:
        for k, v in unit_map.items():
            effective_unit_map[name_map.get(k, k) if name_map else k] = v

    if isinstance(active_bridge, FreeCADBridge):
        return active_bridge.write_variables(
            target_path,
            params,
            rebuild=rebuild,
            save=save,
            unit_map=effective_unit_map,
            emit_macro=emit_macro,
            macro_path=macro_path,
        )

    return active_bridge.write_variables(
        target_path,
        params,
        rebuild=rebuild,
        save=save,
        unit_map=effective_unit_map,
    )


def import_cad_to_worksheet(
    worksheet: Worksheet,
    source_path: str | pathlib.Path,
    *,
    bridge: CadBridge | None = None,
    backend: str | None = None,
    names: Sequence[str] | None = None,
    name_map: Mapping[str, str] | None = None,
    unit_map: Mapping[str, str] | None = None,
    only_inputs: bool = True,
    recalculate: bool = True,
) -> tuple[Worksheet, CadSyncReport]:
    """Import modified CAD parameters into an OpenMath Worksheet and recalculate it."""
    active_bridge = bridge or detect_cad_bridge(source_path, backend=backend)
    cad_params = active_bridge.read_variables(source_path, unit_map=unit_map)

    wanted = set(names) if names is not None else None
    cad_by_ws_name: dict[str, CadParameter] = {}
    for p in cad_params:
        ws_name = name_map.get(p.name, p.name) if name_map else p.name
        if wanted is not None and p.name not in wanted and ws_name not in wanted:
            continue
        cad_by_ws_name[ws_name] = p

    ws = copy.deepcopy(worksheet)
    updated: list[str] = []
    skipped: list[str] = []
    matched_keys: set[str] = set()

    for region in ws.regions:
        if region.kind != "math":
            continue
        keys: list[str] = []
        if region.alias and region.alias.strip():
            keys.append(region.alias.strip())
        if ":=" in region.expression:
            lhs = region.expression.split(":=", 1)[0].strip()
            if "(" not in lhs and lhs and lhs not in keys:
                keys.append(lhs)

        hit_key = next((k for k in keys if k in cad_by_ws_name), None)
        if hit_key is None:
            continue

        if only_inputs and region.alias_role != "input" and wanted is None:
            skipped.append(hit_key)
            continue

        param = cad_by_ws_name[hit_key]
        rhs = param.to_openmath_rhs()
        if ":=" in region.expression:
            lhs = region.expression.split(":=", 1)[0].strip()
            region.expression = f"{lhs} := {rhs}"
        else:
            region.expression = f"{hit_key} := {rhs}"
        region.latex = ""
        updated.append(hit_key)
        matched_keys.add(hit_key)

    missing = [k for k in cad_by_ws_name.keys() if k not in matched_keys and k not in skipped]

    if recalculate:
        ws = evaluate_worksheet(ws)

    report = CadSyncReport(
        backend=active_bridge.backend_name,
        document=str(pathlib.Path(source_path).resolve()),
        direction="import",
        mode=str(active_bridge.diagnostics().get("active_mode") or active_bridge.backend_name),
        updated=updated,
        skipped=skipped,
        missing_in_target=missing,
        rebuilt=recalculate,
        saved=False,
        parameters=list(cad_by_ws_name.values()),
    )
    return ws, report


def batch_cad_variants(
    template: Worksheet | str | pathlib.Path,
    cad_template: str | pathlib.Path,
    variants: list[dict[str, Any]],
    out_dir: str | pathlib.Path,
    *,
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "output",
    name_map: Mapping[str, str] | None = None,
    unit_map: Mapping[str, str] | None = None,
    emit_macro: bool = False,
    include_omath: bool = False,
) -> list[dict[str, Any]]:
    """Batch-generate N parametric CAD models (.FCStd / .json) from a Worksheet template and variants.

    For each variant:
    1. Applies input overrides to the calculation template and evaluates all regions with Pint units.
    2. Clones `cad_template` to a clean human-readable filename inside `out_dir`.
    3. Exports computed engineering outputs into the cloned CAD model (and optional `.FCMacro`).
    4. Writes `summary.json` and Excel-ready `summary.csv` (UTF-8-SIG, `;`).
    """
    ws_tpl = template if isinstance(template, Worksheet) else load_template(template)
    cad_src = pathlib.Path(cad_template).resolve()
    if not cad_src.is_file():
        raise CadBridgeError(f"CAD template file not found: {cad_src}")

    out_root = pathlib.Path(out_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    cad_ext = cad_src.suffix

    summary: list[dict[str, Any]] = []
    for idx, item in enumerate(variants, 1):
        label = str(item.get("name") or f"Вариант {idx}")
        inputs = dict(item.get("inputs") or {})
        ws_var = apply_inputs(ws_tpl, inputs)
        ws_var.title = f"{ws_tpl.title} - {label}" if ws_tpl.title else label
        ws_eval = evaluate_worksheet(ws_var)

        target_cad = out_root / _safe_human_filename(label, cad_ext)
        shutil.copy2(cad_src, target_cad)

        report = export_worksheet_to_cad(
            ws_eval,
            target_cad,
            names=names,
            role=role,
            name_map=name_map,
            unit_map=unit_map,
            rebuild=True,
            save=True,
            emit_macro=emit_macro,
        )

        files_written: dict[str, str] = {"cad": target_cad.name}
        if report.macro_path:
            files_written["macro"] = pathlib.Path(report.macro_path).name
        if include_omath:
            omath_path = out_root / _safe_human_filename(label, ".omath.json")
            omath_path.write_text(ws_eval.to_json(indent=2), encoding="utf-8")
            files_written["omath"] = omath_path.name

        param_map = {
            p.name: {"value": p.value, "unit": p.unit}
            for p in report.parameters
        }
        summary.append(
            {
                "variant": label,
                "inputs": inputs,
                "updated": report.updated,
                "missing": report.missing_in_target,
                "parameters": param_map,
                "files": files_written,
            }
        )

    (out_root / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if summary:
        param_keys: list[str] = []
        for row in summary:
            for k in row["parameters"].keys():
                if k not in param_keys:
                    param_keys.append(k)

        fieldnames = ["variant", "cad_file"]
        for k in param_keys:
            fieldnames.append(k)
            fieldnames.append(f"{k} [unit]")

        with (out_root / "summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=";")
            writer.writeheader()
            for row in summary:
                flat: dict[str, Any] = {
                    "variant": row["variant"],
                    "cad_file": row["files"].get("cad", ""),
                }
                for k in param_keys:
                    pinfo = row["parameters"].get(k) or {}
                    flat[k] = pinfo.get("value", "")
                    flat[f"{k} [unit]"] = pinfo.get("unit", "")
                writer.writerow(flat)

    return summary


def batch_cad_variants_zip_bytes(
    template: Worksheet,
    cad_template_bytes: bytes,
    cad_filename: str,
    variants: list[dict[str, Any]],
    *,
    names: Sequence[str] | None = None,
    role: Literal["output", "input", "all"] = "output",
    name_map: Mapping[str, str] | None = None,
    unit_map: Mapping[str, str] | None = None,
    emit_macro: bool = False,
    include_omath: bool = False,
) -> tuple[bytes, list[dict[str, Any]]]:
    """Run batch_cad_variants into an in-memory ZIP archive for REST API download."""
    with tempfile.TemporaryDirectory(prefix="openmath_cad_batch_") as tmp:
        tmp_root = pathlib.Path(tmp)
        ext = pathlib.Path(cad_filename or "model.FCStd").suffix or ".FCStd"
        tpl_path = tmp_root / f"template{ext}"
        tpl_path.write_bytes(cad_template_bytes)
        out_dir = tmp_root / "out"
        summary = batch_cad_variants(
            template=template,
            cad_template=tpl_path,
            variants=variants,
            out_dir=out_dir,
            names=names,
            role=role,
            name_map=name_map,
            unit_map=unit_map,
            emit_macro=emit_macro,
            include_omath=include_omath,
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(out_dir.iterdir()):
                if item.is_file():
                    zf.write(item, arcname=item.name)
        return buf.getvalue(), summary

"""Bidirectional Worksheet <-> CAD synchronization engine."""

from __future__ import annotations

import copy
import math
import pathlib
from collections.abc import Mapping, Sequence
from typing import Any, Literal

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
    if kind in ("json", "manifest"):
        return JsonManifestBridge(unit_map=unit_map)

    if kind != "auto":
        raise CadBridgeError(f"Unknown CAD backend '{backend}'. Expected auto|kompas3d|freecad|json.")

    if ext in (".m3d", ".a3d"):
        return Kompas3DBridge(unit_map=unit_map)
    if ext == ".fcstd":
        return FreeCADBridge(unit_map=unit_map)
    if ext == ".json":
        return JsonManifestBridge(unit_map=unit_map)

    raise CadBridgeError(
        f"Cannot auto-detect CAD backend for '{path}' (extension '{ext}'). "
        "Supported extensions: .m3d, .a3d, .FCStd, .json."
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

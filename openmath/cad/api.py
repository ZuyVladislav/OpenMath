"""FastAPI REST router for bidirectional OpenMath <-> CAD synchronization (`/api/cad/*`)."""

from __future__ import annotations

import base64
import json
import pathlib
import tempfile
from typing import Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from openmath.cad.base import CadBridgeError, CadUnavailableError
from openmath.cad.commercial_tables import export_commercial_cad_table
from openmath.cad.doctor import run_cad_doctor
from openmath.cad.dxf_profile import build_gost_profile_dxf
from openmath.cad.freecad_bridge import export_freecad_step_macro
from openmath.cad.kompas_table import (
    export_kompas_variables_table,
    import_kompas_variables_table,
)
from openmath.cad.openscad_bridge import generate_openscad_from_worksheet
from openmath.cad.stl_export import build_gost_part_stl
from openmath.cad.sync import (
    batch_cad_variants_zip_bytes,
    detect_cad_bridge,
    export_worksheet_to_cad,
    import_cad_to_worksheet,
)
from openmath.cad.templates import generate_cad_template, list_cad_templates
from openmath.models import Worksheet

router = APIRouter(prefix="/api/cad", tags=["cad"])


class CadExportRequest(BaseModel):
    worksheet: Worksheet
    format: Literal["json", "fcstd", "auto"] = "auto"
    fcstd_base64: str | None = None
    filename: str = "model.FCStd"
    target_path: str | None = None
    backend: Literal["auto", "kompas3d", "freecad", "json"] = "auto"
    names: list[str] | None = None
    role: Literal["output", "input", "all"] = "output"
    name_map: dict[str, str] | None = None
    unit_map: dict[str, str] | None = None
    rebuild: bool = True
    save: bool = True
    emit_macro: bool = False


class CadImportRequest(BaseModel):
    worksheet: Worksheet
    fcstd_base64: str | None = None
    manifest: dict[str, Any] | None = None
    source_path: str | None = None
    filename: str = "model.FCStd"
    backend: Literal["auto", "kompas3d", "freecad", "json"] = "auto"
    names: list[str] | None = None
    name_map: dict[str, str] | None = None
    unit_map: dict[str, str] | None = None
    only_inputs: bool = True
    recalculate: bool = True


class CadBatchRequest(BaseModel):
    worksheet: Worksheet
    fcstd_base64: str
    filename: str = "model.FCStd"
    variants: list[dict[str, Any]] = Field(default_factory=list)
    names: list[str] | None = None
    role: Literal["output", "input", "all"] = "output"
    name_map: dict[str, str] | None = None
    unit_map: dict[str, str] | None = None
    emit_macro: bool = False
    include_omath: bool = False


class CadTemplateRequest(BaseModel):
    container: Literal["both", "spreadsheet", "varset", "partdesign"] = "both"
    overrides: dict[str, Any] | None = None
    emit_macro: bool = False
    response_format: Literal["fcstd", "json"] = "fcstd"


class CadDxfRequest(BaseModel):
    kind: Literal["ibeam", "channel", "angle", "flange", "pipe", "box", "flange_drawing", "beam_elevation"]
    profile: str | int | float | None = None
    params: dict[str, float] | None = None
    include_axes: bool = True
    include_label: bool = True
    include_gost_frame: bool = False
    gost_frame_meta: dict[str, str] | None = None
    response_format: Literal["dxf", "json"] = "dxf"


class CadOpenScadRequest(BaseModel):
    worksheet: Worksheet
    template: Literal["generic", "shaft", "flange", "ibeam", "plate"] = "generic"
    names: list[str] | None = None
    role: Literal["output", "input", "all"] = "all"
    unit_map: dict[str, str] | None = None
    response_format: Literal["scad", "json"] = "scad"


class CadStlRequest(BaseModel):
    kind: Literal["shaft", "ibeam", "flange", "plate", "spur_gear", "pressure_vessel"]
    worksheet: Worksheet | None = None
    params: dict[str, float] | None = None
    binary: bool = False
    segments: int = 32
    response_format: Literal["stl", "json"] = "stl"


class CadTableRequest(BaseModel):
    worksheet: Worksheet
    format: Literal["solidworks", "inventor", "tflex"]
    file_format: Literal["txt", "xlsx", "xml", "auto"] = "auto"
    names: list[str] | None = None
    role: Literal["output", "input", "all"] = "all"
    unit_map: dict[str, str] | None = None
    variants: list[dict[str, Any]] | None = None
    response_format: Literal["file", "json"] = "file"


def _raise_http_for_cad_error(exc: Exception) -> None:
    if isinstance(exc, CadUnavailableError):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if isinstance(exc, CadBridgeError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=400, detail=f"CAD operation failed: {exc}") from exc


@router.post("/inspect")
async def api_cad_inspect(
    file: UploadFile = File(...),
    backend: str = Form("auto"),
    unit_map_json: str = Form(""),
) -> dict[str, Any]:
    """Inspect parametric variables inside an uploaded `.FCStd` archive or CAD JSON manifest."""
    data = await file.read()
    suffix = pathlib.Path(file.filename or "model.FCStd").suffix or ".FCStd"
    unit_map: dict[str, str] | None = None
    if unit_map_json.strip():
        try:
            parsed = json.loads(unit_map_json)
            if isinstance(parsed, dict):
                unit_map = {str(k): str(v) for k, v in parsed.items()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid unit_map_json: {exc}") from exc

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tf:
        tf.write(data)
        tmp_path = pathlib.Path(tf.name)
    try:
        bridge = detect_cad_bridge(tmp_path, backend=backend)
        params = bridge.read_variables(tmp_path, unit_map=unit_map)
        return {
            "backend": bridge.backend_name,
            "diagnostics": bridge.diagnostics(),
            "parameters": [p.model_dump() for p in params],
        }
    except Exception as exc:
        _raise_http_for_cad_error(exc)
    finally:
        tmp_path.unlink(missing_ok=True)


@router.post("/export")
def api_cad_export(req: CadExportRequest) -> dict[str, Any]:
    """Export computed OpenMath worksheet parameters to FreeCAD (.FCStd), KOMPAS-3D, or JSON manifest."""
    try:
        if req.fcstd_base64:
            raw = base64.b64decode(req.fcstd_base64)
            with tempfile.TemporaryDirectory(prefix="openmath_cad_api_") as tmp:
                tmp_dir = pathlib.Path(tmp)
                safe_name = pathlib.Path(req.filename or "model.FCStd").name
                if not safe_name.lower().endswith(".fcstd"):
                    safe_name = f"{safe_name}.FCStd"
                cad_file = tmp_dir / safe_name
                cad_file.write_bytes(raw)
                report = export_worksheet_to_cad(
                    req.worksheet,
                    cad_file,
                    backend="freecad",
                    names=req.names,
                    role=req.role,
                    name_map=req.name_map,
                    unit_map=req.unit_map,
                    rebuild=req.rebuild,
                    save=req.save,
                    emit_macro=req.emit_macro,
                )
                payload: dict[str, Any] = {
                    "report": report.model_dump(),
                    "fcstd_base64": base64.b64encode(cad_file.read_bytes()).decode("ascii"),
                }
                if report.macro_path and pathlib.Path(report.macro_path).is_file():
                    payload["macro_text"] = pathlib.Path(report.macro_path).read_text(encoding="utf-8")
                return payload

        if req.target_path:
            report = export_worksheet_to_cad(
                req.worksheet,
                req.target_path,
                backend=req.backend,
                names=req.names,
                role=req.role,
                name_map=req.name_map,
                unit_map=req.unit_map,
                rebuild=req.rebuild,
                save=req.save,
                emit_macro=req.emit_macro,
            )
            return {"report": report.model_dump()}

        # Default: export as universal JSON CAD parameter manifest
        with tempfile.TemporaryDirectory(prefix="openmath_cad_json_") as tmp:
            manifest_path = pathlib.Path(tmp) / "params.cad.json"
            report = export_worksheet_to_cad(
                req.worksheet,
                manifest_path,
                backend="json",
                names=req.names,
                role=req.role,
                name_map=req.name_map,
                unit_map=req.unit_map,
                rebuild=False,
                save=True,
            )
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            return {"report": report.model_dump(), "manifest": manifest}
    except HTTPException:
        raise
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.post("/import")
def api_cad_import(req: CadImportRequest) -> dict[str, Any]:
    """Import modified CAD parameters into an OpenMath worksheet and recalculate it."""
    try:
        if req.fcstd_base64:
            raw = base64.b64decode(req.fcstd_base64)
            with tempfile.TemporaryDirectory(prefix="openmath_cad_imp_") as tmp:
                cad_file = pathlib.Path(tmp) / (pathlib.Path(req.filename or "model.FCStd").name)
                if not cad_file.suffix:
                    cad_file = cad_file.with_suffix(".FCStd")
                cad_file.write_bytes(raw)
                ws_eval, report = import_cad_to_worksheet(
                    req.worksheet,
                    cad_file,
                    backend="freecad",
                    names=req.names,
                    name_map=req.name_map,
                    unit_map=req.unit_map,
                    only_inputs=req.only_inputs,
                    recalculate=req.recalculate,
                )
                return {"worksheet": ws_eval.model_dump(), "report": report.model_dump()}

        if req.manifest is not None:
            with tempfile.TemporaryDirectory(prefix="openmath_cad_imp_") as tmp:
                m_path = pathlib.Path(tmp) / "params.cad.json"
                m_path.write_text(json.dumps(req.manifest, ensure_ascii=False), encoding="utf-8")
                ws_eval, report = import_cad_to_worksheet(
                    req.worksheet,
                    m_path,
                    backend="json",
                    names=req.names,
                    name_map=req.name_map,
                    unit_map=req.unit_map,
                    only_inputs=req.only_inputs,
                    recalculate=req.recalculate,
                )
                return {"worksheet": ws_eval.model_dump(), "report": report.model_dump()}

        if req.source_path:
            ws_eval, report = import_cad_to_worksheet(
                req.worksheet,
                req.source_path,
                backend=req.backend,
                names=req.names,
                name_map=req.name_map,
                unit_map=req.unit_map,
                only_inputs=req.only_inputs,
                recalculate=req.recalculate,
            )
            return {"worksheet": ws_eval.model_dump(), "report": report.model_dump()}

        raise HTTPException(
            status_code=400,
            detail="Provide one of 'fcstd_base64', 'manifest', or 'source_path'.",
        )
    except HTTPException:
        raise
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.post("/batch")
def api_cad_batch(req: CadBatchRequest) -> Response:
    """Batch-generate a ZIP archive of updated parametric .FCStd models + summary.csv/json."""
    if not req.variants:
        raise HTTPException(status_code=400, detail="Variants list must not be empty")
    try:
        tpl_bytes = base64.b64decode(req.fcstd_base64)
        zip_bytes, _summary = batch_cad_variants_zip_bytes(
            template=req.worksheet,
            cad_template_bytes=tpl_bytes,
            cad_filename=req.filename,
            variants=req.variants,
            names=req.names,
            role=req.role,
            name_map=req.name_map,
            unit_map=req.unit_map,
            emit_macro=req.emit_macro,
            include_omath=req.include_omath,
        )
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="OpenMath CAD Batch.zip"'},
        )
    except HTTPException:
        raise
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.get("/doctor")
def api_cad_doctor() -> dict[str, Any]:
    """Return CAD environment diagnostics (Pint, lxml, FreeCAD, FreeCADCmd, pywin32, KOMPAS-3D)."""
    return run_cad_doctor()


@router.get("/templates")
def api_cad_list_templates() -> dict[str, Any]:
    """Return catalog of built-in GOST parametric 3D CAD templates."""
    return {"templates": list_cad_templates()}


@router.post("/templates/{kind}")
def api_cad_generate_template(
    kind: str,
    req: CadTemplateRequest | None = None,
) -> Any:
    """Generate a parametric GOST `.FCStd` template (`shaft`, `ibeam`, `flange`, `plate`)."""
    opts = req or CadTemplateRequest()
    try:
        with tempfile.TemporaryDirectory(prefix="openmath_cad_tpl_") as tmp:
            out_path = pathlib.Path(tmp) / f"{kind}.FCStd"
            info = generate_cad_template(
                kind,
                out_path,
                container=opts.container,
                overrides=opts.overrides,
                emit_macro=opts.emit_macro,
            )
            fcstd_bytes = out_path.read_bytes()
            if opts.response_format == "json":
                payload: dict[str, Any] = {
                    **info,
                    "fcstd_base64": base64.b64encode(fcstd_bytes).decode("ascii"),
                }
                if info.get("macro_path") and pathlib.Path(info["macro_path"]).is_file():
                    payload["macro_text"] = pathlib.Path(info["macro_path"]).read_text(encoding="utf-8")
                return payload
            return Response(
                content=fcstd_bytes,
                media_type="application/octet-stream",
                headers={"Content-Disposition": f'attachment; filename="OpenMath {kind}.FCStd"'},
            )
    except HTTPException:
        raise
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.post("/dxf")
def api_cad_dxf(req: CadDxfRequest) -> Any:
    """Export a 2D DXF R12 (AC1009) cross-section for a GOST structural/mechanical profile."""
    try:
        dxf_text, meta = build_gost_profile_dxf(
            req.kind,
            profile=req.profile,
            params=req.params,
            include_axes=req.include_axes,
            include_label=req.include_label,
            include_gost_frame=req.include_gost_frame,
            gost_frame_meta=req.gost_frame_meta,
        )
        if req.response_format == "json":
            return {**meta, "dxf_text": dxf_text}
        return Response(
            content=dxf_text.encode("utf-8"),
            media_type="application/dxf",
            headers={"Content-Disposition": f'attachment; filename="OpenMath {req.kind}.dxf"'},
        )
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.post("/openscad")
def api_cad_openscad(req: CadOpenScadRequest) -> Any:
    """Generate a parametric OpenSCAD (.scad) 3D script from an OpenMath worksheet."""
    try:
        info = generate_openscad_from_worksheet(
            req.worksheet,
            output_path=None,
            template=req.template,
            names=req.names,
            role=req.role,
            unit_map=req.unit_map,
        )
        if req.response_format == "json":
            return info
        return Response(
            content=info["scad_text"].encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="OpenMath {req.template}.scad"'},
        )
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.post("/stl")
def api_cad_stl(req: CadStlRequest) -> Any:
    """Export a watertight 3D STL mesh (ASCII or Binary) for a parametric GOST part."""
    try:
        stl_bytes, meta = build_gost_part_stl(
            req.kind,
            worksheet=req.worksheet,
            params=req.params,
            binary=req.binary,
            segments=req.segments,
        )
        if req.response_format == "json":
            return {
                **meta,
                "stl_base64": base64.b64encode(stl_bytes).decode("ascii"),
            }
        return Response(
            content=stl_bytes,
            media_type="model/stl" if req.binary else "text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="OpenMath {req.kind}.stl"'},
        )
    except Exception as exc:
        _raise_http_for_cad_error(exc)


class CadStepMacroRequest(BaseModel):
    kind: Literal["shaft", "ibeam", "flange", "plate"] = "shaft"
    worksheet: Worksheet | None = None
    params: dict[str, float] = Field(default_factory=dict)
    response_format: Literal["file", "json"] = "file"


class CadKompasTableExportRequest(BaseModel):
    worksheet: Worksheet
    file_format: Literal["csv", "xlsx"] = "csv"
    names: list[str] | None = None
    role: Literal["output", "input", "all"] = "all"
    unit_map: dict[str, str] | None = None
    unit_lang: Literal["ru", "en"] = "ru"
    convert_to_cad_units: bool = True
    decimal_comma: bool = False
    response_format: Literal["file", "json"] = "file"


@router.post("/kompas/table/export")
def api_cad_kompas_table_export(req: CadKompasTableExportRequest) -> Any:
    """Export worksheet parameters as a KOMPAS-3D external variables table (.csv or .xlsx)."""
    try:
        raw, meta = export_kompas_variables_table(
            req.worksheet,
            file_format=req.file_format,
            names=req.names,
            role=req.role,
            unit_map=req.unit_map,
            unit_lang=req.unit_lang,
            convert_to_cad_units=req.convert_to_cad_units,
            decimal_comma=req.decimal_comma,
        )
        if req.response_format == "json":
            payload: dict[str, Any] = {
                **meta,
                "content_base64": base64.b64encode(raw).decode("ascii"),
            }
            if req.file_format == "csv":
                payload["content_text"] = raw.decode("utf-8-sig")
            return payload
        ext = req.file_format
        return Response(
            content=raw,
            media_type=meta["media_type"],
            headers={"Content-Disposition": f'attachment; filename="OpenMath KOMPAS.{ext}"'},
        )
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.post("/kompas/table/import")
async def api_cad_kompas_table_import(
    file: UploadFile = File(...),
    worksheet_json: str = Form(...),
    only_inputs: bool = Form(False),
    add_missing: bool = Form(False),
    recalculate: bool = Form(True),
) -> dict[str, Any]:
    """Import a KOMPAS-3D external variables table (.csv or .xlsx) into a worksheet and recalculate."""
    try:
        raw_bytes = await file.read()
        ws = Worksheet.model_validate_json(worksheet_json)
        fname = (file.filename or "").lower()
        fmt: Literal["auto", "csv", "xlsx"] = (
            "xlsx" if fname.endswith(".xlsx") else ("csv" if fname.endswith(".csv") else "auto")
        )
        ws_updated, report = import_kompas_variables_table(
            ws,
            raw_bytes,
            file_format=fmt,
            only_inputs=bool(only_inputs),
            add_missing=bool(add_missing),
            recalculate=bool(recalculate),
        )
        return {
            "report": report,
            "worksheet": ws_updated.model_dump(mode="json"),
        }
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.post("/table")
def api_cad_table(req: CadTableRequest) -> Any:
    """Export parametric CAD table for SolidWorks (.txt/.xlsx), Autodesk Inventor (.xml), or T-FLEX CAD (.txt)."""
    try:
        raw, meta = export_commercial_cad_table(
            req.worksheet,
            cad_format=req.format,
            file_format=req.file_format,
            names=req.names,
            role=req.role,
            unit_map=req.unit_map,
            variants=req.variants,
        )
        if req.response_format == "json":
            payload: dict[str, Any] = {
                **meta,
                "content_base64": base64.b64encode(raw).decode("ascii"),
            }
            if meta["file_format"] in ("txt", "xml"):
                payload["content_text"] = raw.decode("utf-8")
            return payload
        ext = meta["file_format"]
        return Response(
            content=raw,
            media_type=meta["media_type"],
            headers={"Content-Disposition": f'attachment; filename="OpenMath {req.format}.{ext}"'},
        )
    except Exception as exc:
        _raise_http_for_cad_error(exc)


@router.post("/export/step-macro")
def api_cad_export_step_macro(req: CadStepMacroRequest) -> Any:
    """Generate a headless FreeCAD .FCMacro script that builds a 3D B-Rep GOST part and exports STEP AP214."""
    try:
        with tempfile.TemporaryDirectory(prefix="openmath_step_macro_") as tmp:
            out_macro = pathlib.Path(tmp) / f"OpenMath_{req.kind}_STEP.FCMacro"
            info = export_freecad_step_macro(
                req.kind,
                out_macro,
                worksheet=req.worksheet,
                params=req.params or None,
            )
            macro_text = out_macro.read_text(encoding="utf-8")
            if req.response_format == "json":
                return {
                    "kind": info["kind"],
                    "dimensions_mm": info["dimensions_mm"],
                    "macro_text": macro_text,
                }
            return Response(
                content=macro_text.encode("utf-8"),
                media_type="text/x-python; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="OpenMath {req.kind} STEP.FCMacro"'},
            )
    except Exception as exc:
        _raise_http_for_cad_error(exc)

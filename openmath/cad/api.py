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
from openmath.cad.sync import (
    batch_cad_variants_zip_bytes,
    detect_cad_bridge,
    export_worksheet_to_cad,
    import_cad_to_worksheet,
)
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

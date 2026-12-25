"""Universal JSON parameter manifest bridge (`openmath-cad-params/1.0`)."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Mapping, Sequence
from typing import Any

from openmath.cad.base import (
    CadBridge,
    CadDocumentError,
    CadParameter,
    CadSyncReport,
    convert_parameter_for_cad,
    normalize_cad_parameters,
)
from openmath.units import format_unit_short

CAD_MANIFEST_SCHEMA = "openmath-cad-params/1.0"


class JsonManifestBridge(CadBridge):
    """CAD-agnostic JSON parameter exchange bridge for PLM, scripts, and custom CAD plugins."""

    backend_name = "json"
    supported_extensions = (".json",)

    def __init__(
        self,
        *,
        default_length_unit: str = "",
        default_angle_unit: str = "",
        unit_map: Mapping[str, str] | None = None,
    ) -> None:
        self.default_length_unit = default_length_unit
        self.default_angle_unit = default_angle_unit
        self.unit_map: dict[str, str] = dict(unit_map or {})

    def is_available(self) -> bool:
        return True

    def read_variables(
        self,
        doc_path: str | pathlib.Path,
        *,
        unit_map: Mapping[str, str] | None = None,
    ) -> list[CadParameter]:
        p = pathlib.Path(doc_path).resolve()
        if not p.is_file():
            raise CadDocumentError(f"CAD JSON manifest not found: {p}")
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            raise CadDocumentError(f"Failed to parse CAD JSON manifest '{p}': {exc}") from exc

        merged_units = {**self.unit_map, **dict(unit_map or {})}
        raw_params: Any = payload.get("parameters") if isinstance(payload, dict) else payload
        if raw_params is None:
            raise CadDocumentError(f"CAD JSON manifest '{p}' has no 'parameters' field")
        params = normalize_cad_parameters(raw_params)
        out: list[CadParameter] = []
        for param in params:
            u = merged_units.get(param.name, "").strip()
            if u:
                if param.unit:
                    param = param.to_unit(u)
                else:
                    param = param.model_copy(update={"unit": format_unit_short(u)})
            out.append(param)
        return out

    def write_variables(
        self,
        doc_path: str | pathlib.Path,
        params: Sequence[CadParameter] | Mapping[str, Any],
        *,
        rebuild: bool = True,
        save: bool = True,
        unit_map: Mapping[str, str] | None = None,
    ) -> CadSyncReport:
        p = pathlib.Path(doc_path).resolve()
        merged_units = {**self.unit_map, **dict(unit_map or {})}
        normalized = normalize_cad_parameters(params)

        converted: list[CadParameter] = []
        for param in normalized:
            target_u = merged_units.get(param.name, "").strip()
            conv = convert_parameter_for_cad(
                param,
                target_unit=target_u,
                default_length_unit=self.default_length_unit,
                default_angle_unit=self.default_angle_unit,
            )
            converted.append(conv)

        saved = False
        if save:
            p.parent.mkdir(parents=True, exist_ok=True)
            manifest = {
                "schema": CAD_MANIFEST_SCHEMA,
                "parameters": [c.model_dump() for c in converted],
            }
            p.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            saved = True

        return CadSyncReport(
            backend=self.backend_name,
            document=str(p),
            direction="export",
            mode="json-manifest",
            updated=[c.name for c in converted],
            rebuilt=False,
            saved=saved,
            parameters=converted,
        )

"""Open Core Local Bridge API & Plugin SDK (`openmath.bridge_sdk`).

Provides a clean, vendor-neutral, versioned REST/JSON contract for external CAD/CAE
connectors (FreeCAD, OpenSCAD, custom parametric bridges, desktop add-ins) with zero
proprietary Windows COM dependencies and Apache-2.0 licensing.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Literal

from pydantic import BaseModel, Field

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Worksheet

BRIDGE_PROTOCOL_VERSION = "1.0.0"

_LOCK = threading.RLock()


class BridgeParameter(BaseModel):
    """Typed engineering parameter exchanged across the Local Bridge API."""

    name: str
    value: float | int | str | list[Any]
    unit: str = ""
    direction: Literal["input", "output", "inout"] = "inout"
    comment: str = ""


class BridgeConnectorInfo(BaseModel):
    """Metadata descriptor for a registered external CAD/CAE bridge connector."""

    id: str
    name: str
    kind: Literal["cad", "cae", "plm", "spreadsheet", "custom"] = "cad"
    protocol_version: str = BRIDGE_PROTOCOL_VERSION
    capabilities: list[str] = Field(default_factory=list)
    endpoint: str = ""
    description: str = ""


class BridgeSyncRequest(BaseModel):
    """Request payload for `POST /api/bridge/sync`."""

    protocol_version: str = BRIDGE_PROTOCOL_VERSION
    client_name: str = "external-connector"
    parameters: list[BridgeParameter] = Field(default_factory=list)
    worksheet: Worksheet | None = None


class BridgeSyncResponse(BaseModel):
    """Response payload for `POST /api/bridge/sync`."""

    protocol_version: str = BRIDGE_PROTOCOL_VERSION
    ok: bool = True
    client_name: str = "external-connector"
    parameters: list[BridgeParameter] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    elapsed_ms: float = 0.0


_DEFAULT_CONNECTORS: dict[str, BridgeConnectorInfo] = {
    "json-manifest": BridgeConnectorInfo(
        id="json-manifest",
        name="Universal JSON/CSV/XLSX Manifest Bridge",
        kind="cad",
        capabilities=["pull_inputs", "push_outputs", "units", "batch"],
        endpoint="/api/bridge/sync",
        description="Vendor-neutral parameter exchange with physical units for any CAD/CAE tool.",
    ),
    "freecad-open": BridgeConnectorInfo(
        id="freecad-open",
        name="FreeCAD Open Parametric Bridge",
        kind="cad",
        capabilities=["pull_inputs", "push_outputs", "step_macro", "fcstd"],
        endpoint="/api/cad/export",
        description="Open-source FreeCAD spreadsheet and STEP AP214 macro connector.",
    ),
    "openscad-open": BridgeConnectorInfo(
        id="openscad-open",
        name="OpenSCAD Script Connector",
        kind="cad",
        capabilities=["push_outputs", "scad_export"],
        endpoint="/api/cad/openscad",
        description="Parametric OpenSCAD (.scad) script generator driven by OpenMath variables.",
    ),
}

_CONNECTORS: dict[str, BridgeConnectorInfo] = dict(_DEFAULT_CONNECTORS)


def register_bridge_connector(info: BridgeConnectorInfo) -> dict[str, Any]:
    """Register or update a bridge connector descriptor in the runtime registry."""
    cid = info.id.strip()
    if not cid:
        raise ValueError("Bridge connector id cannot be empty.")
    with _LOCK:
        _CONNECTORS[cid] = info
        return info.model_dump()


def unregister_bridge_connector(connector_id: str) -> bool:
    """Remove a custom bridge connector by id."""
    with _LOCK:
        return _CONNECTORS.pop(connector_id.strip(), None) is not None


def list_bridge_connectors() -> list[BridgeConnectorInfo]:
    """Return all registered bridge connectors sorted by id."""
    with _LOCK:
        return [_CONNECTORS[k] for k in sorted(_CONNECTORS)]


def reset_bridge_connectors() -> None:
    """Reset the connector registry to its default Open Core set (useful for tests)."""
    with _LOCK:
        _CONNECTORS.clear()
        _CONNECTORS.update(_DEFAULT_CONNECTORS)


def extract_bridge_parameters(ws: Worksheet) -> list[BridgeParameter]:
    """Extract typed engineering parameters (aliases or defined math variables) from a worksheet."""
    params: list[BridgeParameter] = []
    seen: set[str] = set()
    for reg in ws.regions:
        if reg.kind != "math":
            continue
        name = (reg.alias or "").strip()
        if not name and reg.expression and ":=" in reg.expression:
            lhs = reg.expression.split(":=", 1)[0].strip()
            if lhs and "(" not in lhs and "[" not in lhs:
                name = lhs
        if not name or name in seen:
            continue
        seen.add(name)
        direction: Literal["input", "output", "inout"] = (
            reg.alias_role if reg.alias_role in ("input", "output") else "inout"
        )
        val: float | int | str | list[Any] = ""
        unit = reg.result_unit or ""
        if reg.result and reg.result.ok:
            raw_v = reg.result.value
            if isinstance(raw_v, (int, float, str, list)):
                val = raw_v
            elif reg.result.display_value:
                val = reg.result.display_value
            if not unit and reg.result.unit:
                unit = reg.result.unit
        params.append(
            BridgeParameter(
                name=name,
                value=val,
                unit=unit,
                direction=direction,
                comment=reg.comment or "",
            )
        )
    return params


def run_bridge_sync(req: BridgeSyncRequest) -> BridgeSyncResponse:
    """Apply incoming input parameters to a worksheet, recalculate, and return updated outputs."""
    t0 = time.perf_counter()
    errors: list[str] = []

    if req.worksheet is None:
        return BridgeSyncResponse(
            protocol_version=BRIDGE_PROTOCOL_VERSION,
            ok=True,
            client_name=req.client_name,
            parameters=list(req.parameters),
            errors=[],
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    ws = req.worksheet.model_copy(deep=True)
    overrides = {
        p.name.strip(): p for p in req.parameters if p.direction in ("input", "inout") and p.name.strip()
    }

    for reg in ws.regions:
        if reg.kind != "math":
            continue
        target_name = (reg.alias or "").strip()
        if not target_name and reg.expression and ":=" in reg.expression:
            target_name = reg.expression.split(":=", 1)[0].strip()
        if target_name in overrides:
            ov = overrides[target_name]
            unit_part = f" * {ov.unit.strip()}" if ov.unit.strip() else ""
            if isinstance(ov.value, (int, float)):
                reg.expression = f"{target_name} := {ov.value}{unit_part}"
            else:
                reg.expression = f"{target_name} := {ov.value}"
            reg.latex = ""

    ev = evaluate_worksheet(ws)
    for reg in ev.regions:
        if reg.kind == "math" and reg.result is not None and not reg.result.ok and reg.result.error:
            errors.append(f"{reg.id}: {reg.result.error}")

    out_params = extract_bridge_parameters(ev)
    return BridgeSyncResponse(
        protocol_version=BRIDGE_PROTOCOL_VERSION,
        ok=len(errors) == 0,
        client_name=req.client_name,
        parameters=out_params,
        errors=errors,
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
    )


class LocalBridgeClient:
    """Zero-dependency Python SDK client for connecting external CAD/CAE tools to OpenMath."""

    def __init__(self, base_url: str = "http://127.0.0.1:8000", timeout_sec: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec

    def _request_json(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Bridge HTTP {exc.code} on {path}: {body}") from exc

    def info(self) -> dict[str, Any]:
        return self._request_json("GET", "/api/bridge/info")

    def list_plugins(self) -> dict[str, Any]:
        return self._request_json("GET", "/api/plugins")

    def sync(
        self,
        *,
        parameters: list[BridgeParameter | dict[str, Any]],
        worksheet: Worksheet | dict[str, Any] | None = None,
        client_name: str = "python-bridge-sdk",
    ) -> BridgeSyncResponse:
        norm_params = [
            p.model_dump() if isinstance(p, BridgeParameter) else p for p in parameters
        ]
        ws_dump = worksheet.model_dump() if isinstance(worksheet, Worksheet) else worksheet
        raw = self._request_json(
            "POST",
            "/api/bridge/sync",
            {
                "protocol_version": BRIDGE_PROTOCOL_VERSION,
                "client_name": client_name,
                "parameters": norm_params,
                "worksheet": ws_dump,
            },
        )
        return BridgeSyncResponse.model_validate(raw)

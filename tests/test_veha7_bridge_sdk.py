"""Веха 7: тесты открытого Plugin SDK и Local Bridge API (Open Core)."""

from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from openmath.bridge_sdk import (
    BRIDGE_PROTOCOL_VERSION,
    BridgeConnectorInfo,
    BridgeParameter,
    BridgeSyncRequest,
    list_bridge_connectors,
    register_bridge_connector,
    reset_bridge_connectors,
    run_bridge_sync,
)
from openmath.models import Region, Worksheet
from openmath.plugins import clear_plugins, register_plugin_function
from openmath.server import create_app


def test_bridge_sdk_is_open_core_without_proprietary_com_imports() -> None:
    src = (pathlib.Path(__file__).resolve().parent.parent / "openmath" / "bridge_sdk.py").read_text(encoding="utf-8")
    for forbidden in ("win32com", "comtypes", "pythoncom", "KOMPAS.Application"):
        assert forbidden not in src, f"Proprietary dependency '{forbidden}' leaked into OSS bridge_sdk.py"


def test_bridge_connector_registry_and_sync_with_units() -> None:
    reset_bridge_connectors()
    defaults = [c.id for c in list_bridge_connectors()]
    assert "json-manifest" in defaults and "freecad-open" in defaults

    register_bridge_connector(
        BridgeConnectorInfo(id="custom-cad", name="Custom CAD", capabilities=["push_outputs"])
    )
    assert any(c.id == "custom-cad" for c in list_bridge_connectors())
    reset_bridge_connectors()

    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="L := 4 * m", operator="define", alias="L", alias_role="input"),
            Region(id="r2", kind="math", page=1, x=10, y=20, expression="q := 10 * kN/m", operator="define", alias="q", alias_role="input"),
            Region(id="r3", kind="math", page=1, x=10, y=30, expression="M := q * L^2 / 8", operator="define_eval", result_unit="kN*m", alias="M", alias_role="output"),
        ]
    )
    resp = run_bridge_sync(
        BridgeSyncRequest(
            client_name="pytest-cad",
            parameters=[BridgeParameter(name="L", value=8.0, unit="m", direction="input")],
            worksheet=ws,
        )
    )
    assert resp.ok, resp.errors
    assert resp.protocol_version == BRIDGE_PROTOCOL_VERSION
    by_name = {p.name: p for p in resp.parameters}
    assert float(by_name["M"].value) == pytest.approx(80.0, rel=1e-4)  # 10 * 8^2 / 8 = 80 kN*m


def test_bridge_and_plugins_rest_endpoints() -> None:
    clear_plugins()
    register_plugin_function("double_val", lambda x: 2 * x, description="Doubles input", category="Test")
    client = TestClient(create_app())

    r_info = client.get("/api/bridge/info")
    assert r_info.status_code == 200
    info = r_info.json()
    assert info["protocol_version"] == BRIDGE_PROTOCOL_VERSION
    assert info["open_core"] is True
    assert info["plugins_count"] == 1

    r_plug = client.get("/api/plugins")
    assert r_plug.status_code == 200
    assert any(p["name"] == "double_val" for p in r_plug.json()["plugins"])

    r_sync = client.post(
        "/api/bridge/sync",
        json={
            "client_name": "rest-test",
            "parameters": [{"name": "a", "value": 5, "unit": "m", "direction": "input"}],
            "worksheet": {
                "regions": [
                    {"id": "1", "kind": "math", "expression": "a := 2 * m", "operator": "define", "alias": "a", "alias_role": "input"},
                    {"id": "2", "kind": "math", "expression": "b := a * 3", "operator": "define_eval", "result_unit": "m", "alias": "b", "alias_role": "output"},
                ]
            },
        },
    )
    assert r_sync.status_code == 200
    body = r_sync.json()
    assert body["ok"] is True
    by_name = {p["name"]: p for p in body["parameters"]}
    assert float(by_name["b"]["value"]) == pytest.approx(15.0, rel=1e-4)
    clear_plugins()

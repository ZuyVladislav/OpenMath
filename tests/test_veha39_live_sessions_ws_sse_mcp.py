"""End-to-end tests for Milestone 39 PR #3:
- Stateful Live Session API (REST CRUD, undo/redo, live evaluation)
- Real-time WebSocket bidirectional sync (/api/sessions/{id}/ws)
- Real-time Server-Sent Events stream (/api/sessions/{id}/events)
- MCP live session tools (session_create/list/get/upsert_region/delete_region/evaluate/delete)
  broadcasting live updates directly to connected WebSocket Studio tabs.
"""

from __future__ import annotations

import json
import math
import threading
import time

from fastapi.testclient import TestClient

from openmath.mcp_server import TOOLS_SPEC, handle_jsonrpc_message
from openmath.models import Region, Worksheet
from openmath.server import app
from openmath.sessions import DEFAULT_SESSION_MANAGER


def _cleanup_session(sid: str) -> None:
    DEFAULT_SESSION_MANAGER.delete_session(sid)


def test_live_session_rest_crud_patch_and_undo_redo() -> None:
    client = TestClient(app)
    sid = "test_rest_beam_1"
    _cleanup_session(sid)
    try:
        # Create session
        r_create = client.post(
            "/api/sessions",
            json={
                "session_id": sid,
                "title": "Beam Live Session",
                "worksheet": Worksheet(
                    title="Beam Live Session",
                    regions=[
                        Region(id="r1", kind="math", x=15, y=15, expression="F := 10 * kN", operator="define"),
                        Region(id="r2", kind="math", x=15, y=30, expression="L := 4 * m", operator="define"),
                        Region(id="r3", kind="math", x=15, y=45, expression="M := F * L / 4", operator="define_eval", result_unit="kN*m"),
                    ],
                ).model_dump(mode="json"),
            },
        )
        assert r_create.status_code == 200
        snap = r_create.json()
        assert snap["session_id"] == sid
        assert snap["version"] == 1
        r3 = next(r for r in snap["worksheet"]["regions"] if r["id"] == "r3")
        assert math.isclose(float(r3["result"]["value"]), 10.0, rel_tol=1e-6)

        # List & get
        r_list = client.get("/api/sessions")
        assert r_list.status_code == 200
        assert any(s["session_id"] == sid for s in r_list.json())

        r_get = client.get(f"/api/sessions/{sid}")
        assert r_get.status_code == 200
        assert r_get.json()["version"] == 1

        # Upsert new region (area + formula)
        r_up = client.post(
            f"/api/sessions/{sid}/regions",
            json={
                "region": Region(
                    id="r4",
                    kind="math",
                    x=15,
                    y=60,
                    expression="W := 100 * cm^3",
                    operator="define",
                ).model_dump(mode="json"),
            },
        )
        assert r_up.status_code == 200
        assert r_up.json()["version"] == 2
        assert len(r_up.json()["worksheet"]["regions"]) == 4

        # Patch F from 10 kN -> 20 kN -> M should jump to 20 kN*m
        r_patch = client.patch(
            f"/api/sessions/{sid}/regions/r1",
            json={"patch": {"expression": "F := 20 * kN"}},
        )
        assert r_patch.status_code == 200
        r3_p = next(r for r in r_patch.json()["worksheet"]["regions"] if r["id"] == "r3")
        assert math.isclose(float(r3_p["result"]["value"]), 20.0, rel_tol=1e-6)

        # Undo restores F := 10 kN -> M = 10 kN*m
        r_undo = client.post(f"/api/sessions/{sid}/undo")
        assert r_undo.status_code == 200
        r3_u = next(r for r in r_undo.json()["worksheet"]["regions"] if r["id"] == "r3")
        assert math.isclose(float(r3_u["result"]["value"]), 10.0, rel_tol=1e-6)

        # Redo restores F := 20 kN -> M = 20 kN*m
        r_redo = client.post(f"/api/sessions/{sid}/redo")
        assert r_redo.status_code == 200
        r3_r = next(r for r in r_redo.json()["worksheet"]["regions"] if r["id"] == "r3")
        assert math.isclose(float(r3_r["result"]["value"]), 20.0, rel_tol=1e-6)

        # Delete region
        r_del_reg = client.delete(f"/api/sessions/{sid}/regions/r4")
        assert r_del_reg.status_code == 200
        assert len(r_del_reg.json()["worksheet"]["regions"]) == 3

        # Delete session
        r_del = client.delete(f"/api/sessions/{sid}")
        assert r_del.status_code == 200
        assert client.get(f"/api/sessions/{sid}").status_code == 404
    finally:
        _cleanup_session(sid)


def test_live_session_websocket_sync_from_rest_and_mcp() -> None:
    client = TestClient(app)
    sid = "test_ws_live_1"
    _cleanup_session(sid)
    try:
        r_create = client.post("/api/sessions", json={"session_id": sid, "title": "WS Live Sheet"})
        assert r_create.status_code == 200

        with client.websocket_connect(f"/api/sessions/{sid}/ws") as ws:
            # Initial snapshot immediately pushed on connect
            init_msg = ws.receive_json()
            assert init_msg["type"] == "snapshot"
            assert init_msg["session_id"] == sid
            assert init_msg["version"] == 1

            # Ping/pong health check
            ws.send_json({"action": "ping"})
            pong = ws.receive_json()
            assert pong["type"] == "pong"

            # Mutate session via MCP tool on a background thread -> WebSocket must receive live push!
            def _mcp_mutate() -> None:
                time.sleep(0.05)
                resp = handle_jsonrpc_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 101,
                        "method": "tools/call",
                        "params": {
                            "name": "session_upsert_region",
                            "arguments": {
                                "session_id": sid,
                                "region": {
                                    "id": "m_live",
                                    "kind": "math",
                                    "x": 20,
                                    "y": 20,
                                    "expression": "sigma := 240 * MPa / 1.5",
                                    "operator": "define_eval",
                                    "result_unit": "MPa",
                                },
                            },
                        },
                    }
                )
                assert resp is not None and not resp["result"]["isError"]

            t = threading.Thread(target=_mcp_mutate, daemon=True)
            t.start()
            ev_msg = ws.receive_json()
            t.join(timeout=5.0)

            assert ev_msg["type"] == "region_upserted"
            assert ev_msg["source"] == "mcp"
            assert ev_msg["region_id"] == "m_live"
            reg = next(r for r in ev_msg["worksheet"]["regions"] if r["id"] == "m_live")
            assert math.isclose(float(reg["result"]["value"]), 160.0, rel_tol=1e-6)
    finally:
        _cleanup_session(sid)


def test_live_session_sse_stream_snapshot() -> None:
    client = TestClient(app)
    sid = "test_sse_live_1"
    _cleanup_session(sid)
    try:
        client.post(
            "/api/sessions",
            json={
                "session_id": sid,
                "title": "SSE Sheet",
                "worksheet": Worksheet(
                    title="SSE Sheet",
                    regions=[Region(id="s1", kind="math", x=10, y=10, expression="a := 2 + 3", operator="define_eval")],
                ).model_dump(mode="json"),
            },
        )
        r_sse = client.get(f"/api/sessions/{sid}/events?once=true")
        assert r_sse.status_code == 200
        assert "text/event-stream" in r_sse.headers["content-type"]
        body = r_sse.text
        assert "event: snapshot" in body
        data_line = next(ln for ln in body.splitlines() if ln.startswith("data: "))
        parsed = json.loads(data_line[6:])
        assert parsed["session_id"] == sid
        assert float(parsed["worksheet"]["regions"][0]["result"]["value"]) == 5.0
    finally:
        _cleanup_session(sid)


def test_mcp_live_session_tools_full_lifecycle() -> None:
    tool_names = {t["name"] for t in TOOLS_SPEC}
    for expected in (
        "session_create",
        "session_list",
        "session_get",
        "session_upsert_region",
        "session_delete_region",
        "session_evaluate",
        "session_delete",
    ):
        assert expected in tool_names

    sid = "test_mcp_lifecycle_1"
    _cleanup_session(sid)
    try:
        def _call(tool: str, arguments: dict) -> dict:
            resp = handle_jsonrpc_message(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": tool, "arguments": arguments},
                }
            )
            assert resp is not None
            assert not resp["result"]["isError"], resp
            return resp["result"]["structuredContent"]

        c = _call("session_create", {"session_id": sid, "title": "MCP Driven Sheet"})
        assert c["session"]["session_id"] == sid

        _call(
            "session_upsert_region",
            {
                "session_id": sid,
                "region": {"id": "p1", "kind": "math", "x": 15, "y": 15, "expression": "k := 3", "operator": "define"},
            },
        )
        _call(
            "session_upsert_region",
            {
                "session_id": sid,
                "region": {"id": "p2", "kind": "math", "x": 15, "y": 30, "expression": "res := k * 14", "operator": "define_eval"},
            },
        )

        g = _call("session_get", {"session_id": sid})
        p2 = next(r for r in g["session"]["worksheet"]["regions"] if r["id"] == "p2")
        assert math.isclose(float(p2["result"]["value"]), 42.0, rel_tol=1e-9)

        ev = _call("session_evaluate", {"session_id": sid, "inputs": {"k": 5}})
        p2_ev = next(r for r in ev["session"]["worksheet"]["regions"] if r["id"] == "p2")
        assert math.isclose(float(p2_ev["result"]["value"]), 70.0, rel_tol=1e-9)

        lst = _call("session_list", {})
        assert any(s["session_id"] == sid for s in lst["sessions"])

        dl_r = _call("session_delete_region", {"session_id": sid, "region_id": "p2"})
        assert len(dl_r["session"]["worksheet"]["regions"]) == 1

        dl = _call("session_delete", {"session_id": sid})
        assert dl["deleted"] is True
    finally:
        _cleanup_session(sid)

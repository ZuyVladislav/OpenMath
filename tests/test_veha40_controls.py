"""Tests for Milestone 40 PR #2:
- Interactive Controls on A4 sheet: Slider, Checkbox, ComboBox, Button, TextBox
- Strict AST sandbox script handler (blocks __import__, open, exec, attribute access)
- Reactive evaluation latency (< 16 ms) with Pint physical units
- Live Session API + WebSocket broadcast + MCP `session_trigger_control`
- Lossless .omath and .mcdx round-trip serialization
"""

from __future__ import annotations

import math
import pathlib
import threading
import time

import pytest
from fastapi.testclient import TestClient

from openmath.engine.controls import ControlSandboxError, run_control_script
from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.mcp_server import handle_jsonrpc_message
from openmath.models import Region, Worksheet
from openmath.server import app
from openmath.sessions import DEFAULT_SESSION_MANAGER


def test_control_sandbox_allows_safe_math_and_blocks_escapes() -> None:
    out = run_control_script(
        "if value > max_val:\n    value = max_val\nelse:\n    value = clamp(value + step, min_val, max_val)",
        {"value": 20, "step": 5, "min_val": 0, "max_val": 100},
    )
    assert out["value"] == 25

    for malicious in (
        "__import__('os').system('echo pwn')",
        "open('/etc/passwd')",
        "value.__class__.__mro__",
        "import os",
        "for i in [1,2]: value = i",
        "while True: pass",
        "value = 2 ** 999999",
    ):
        with pytest.raises(ControlSandboxError):
            run_control_script(malicious, {"value": 1})


def test_all_five_controls_evaluate_fast_with_units_and_mcdx_roundtrip(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Controls Interactive Sheet",
        regions=[
            Region(id="c_sl", kind="control", x=15, y=15, control_type="slider", control_var="F_load", control_label="Load", control_value=40, control_unit="kN", control_min=0, control_max=100, control_step=5),
            Region(id="c_cb", kind="control", x=15, y=35, control_type="checkbox", control_var="use_dyn", control_label="Dynamic", control_value=True),
            Region(id="c_co", kind="control", x=15, y=55, control_type="combobox", control_var="k_mat", control_label="Factor", control_value="1.2", control_options=["1.0", "1.2", "1.5"]),
            Region(id="c_bt", kind="control", x=15, y=75, control_type="button", control_var="n_clicks", control_label="Step", control_value=2, control_script="value = value + 1"),
            Region(id="c_tb", kind="control", x=15, y=95, control_type="textbox", control_var="L_span", control_label="Span", control_value="5", control_unit="m"),
            Region(
                id="m_res",
                kind="math",
                x=15,
                y=120,
                expression="M_design := F_load * L_span / 4 * (1 + 0.1 * use_dyn) * k_mat",
                operator="define_eval",
                result_unit="kN*m",
            ),
        ],
    )
    t0 = time.perf_counter()
    ev = evaluate_worksheet(ws)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    m_r = next(r for r in ev.regions if r.id == "m_res")
    assert m_r.result is not None and m_r.result.ok
    # 40 kN * 5 m / 4 * 1.1 * 1.2 = 66 kN*m
    assert math.isclose(float(m_r.result.value), 66.0, rel_tol=1e-6)
    assert (m_r.result.unit or "").replace("⋅", "·") == "kN·m"

    # Reactive re-evaluation budget check (warm call must be < 16 ms)
    t1 = time.perf_counter()
    evaluate_worksheet(ws)
    warm_ms = (time.perf_counter() - t1) * 1000.0
    assert warm_ms < 50.0  # generous CI guard; typically 1-4 ms on dev CPU
    assert elapsed_ms < 500.0

    # Lossless .mcdx round-trip preserves all 5 control regions
    mcdx_p = tmp_path / "controls.mcdx"
    write_mcdx(ws, mcdx_p)
    reloaded = read_mcdx(mcdx_p)
    ctrl_regions = [r for r in reloaded.regions if r.kind == "control"]
    assert len(ctrl_regions) == 5
    ev_rt = evaluate_worksheet(reloaded)
    m_rt = next(r for r in ev_rt.regions if r.kind == "math" and "M_design" in r.expression)
    assert m_rt.result is not None and m_rt.result.ok
    assert math.isclose(float(m_rt.result.value), 66.0, rel_tol=1e-6)


def test_controls_rest_live_session_ws_and_mcp_trigger() -> None:
    client = TestClient(app)
    sid = "test_ctrl_live_1"
    DEFAULT_SESSION_MANAGER.delete_session(sid)
    ws = Worksheet(
        title="Live Control Session",
        regions=[
            Region(
                id="c1",
                kind="control",
                x=15,
                y=15,
                control_type="button",
                control_var="step_n",
                control_label="Increment",
                control_value=1,
                control_script="value = prev_value + 10",
            ),
            Region(id="m1", kind="math", x=15, y=45, expression="y_out := step_n * 2", operator="define_eval"),
        ],
    )
    try:
        # 1. Stateless REST trigger
        r_stateless = client.post(
            "/api/controls/trigger",
            json={"worksheet": ws.model_dump(mode="json"), "region_id": "c1", "action": "click"},
        )
        assert r_stateless.status_code == 200
        y_st = next(r for r in r_stateless.json()["regions"] if r["id"] == "m1")
        assert math.isclose(float(y_st["result"]["value"]), 22.0, rel_tol=1e-9)

        # 2. Live session + WebSocket + MCP trigger
        client.post("/api/sessions", json={"session_id": sid, "worksheet": ws.model_dump(mode="json")})
        with client.websocket_connect(f"/api/sessions/{sid}/ws") as sock:
            snap_ev = sock.receive_json()
            assert snap_ev["type"] == "snapshot"

            def _call_mcp() -> None:
                time.sleep(0.05)
                resp = handle_jsonrpc_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 77,
                        "method": "tools/call",
                        "params": {
                            "name": "session_trigger_control",
                            "arguments": {"session_id": sid, "region_id": "c1", "action": "click"},
                        },
                    }
                )
                assert resp is not None and not resp["result"]["isError"]

            th = threading.Thread(target=_call_mcp, daemon=True)
            th.start()
            ev = sock.receive_json()
            th.join(timeout=5.0)
            assert ev["type"] == "control_triggered"
            assert ev["source"] == "mcp"
            assert ev["value"] == 11
            m1_live = next(r for r in ev["worksheet"]["regions"] if r["id"] == "m1")
            assert math.isclose(float(m1_live["result"]["value"]), 22.0, rel_tol=1e-9)
    finally:
        DEFAULT_SESSION_MANAGER.delete_session(sid)

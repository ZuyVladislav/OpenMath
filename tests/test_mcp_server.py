"""Integration tests for the built-in Model Context Protocol (MCP) server (`openmath-mcp`).

Verifies both official transports:
- `stdio` (newline-delimited JSON-RPC 2.0 over a real child process)
- `Streamable HTTP` (`POST /mcp` on both standalone MCP app and main FastAPI server)
and exercises all 6 tools: `math_open_mcdx`, `math_create_sheet`, `math_evaluate`,
`math_solve`, `math_export`, and `math_batch_variants`.
"""

from __future__ import annotations

import json
import math
import pathlib
import subprocess
import sys

from fastapi.testclient import TestClient

from openmath.mcp_server import create_http_mcp_app
from openmath.server import create_app

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
EXAMPLES = ROOT / "examples"


def test_mcp_stdio_end_to_end(tmp_path: pathlib.Path):
    """Run real `python -m openmath.mcp_server --transport stdio` and exercise MCP protocol."""
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1.0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "math_open_mcdx",
                "arguments": {"path": str(FIXTURES / "io.mcdx"), "evaluate": True},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "math_solve",
                "arguments": {
                    "mode": "find",
                    "variables": {"M": "20 kN*m", "b": "80 mm", "sigma_adm": "160 MPa"},
                    "guesses": {"h": "100 mm"},
                    "constraints": ["6 * M / (b * h^2) = sigma_adm"],
                    "target_units": {"h": "mm"},
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "math_create_sheet",
                "arguments": {
                    "title": "MCP Created Sheet",
                    "regions": [
                        {"kind": "math", "expression": "F := 25 kN", "operator": "define", "alias": "F", "alias_role": "input"},
                        {"kind": "math", "expression": "A := 500 mm^2", "operator": "define", "alias": "A", "alias_role": "input"},
                        {"kind": "math", "expression": "sigma := F / A", "operator": "define_eval", "result_unit": "MPa", "alias": "sigma", "alias_role": "output"},
                    ],
                    "save_path": str(tmp_path / "Created Sheet.mcdx"),
                },
            },
        },
    ]

    stdin_data = "\n".join(json.dumps(r) for r in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "openmath.mcp_server", "--transport", "stdio"],
        input=stdin_data,
        text=True,
        capture_output=True,
        timeout=60,
        check=True,
    )

    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
    by_id = {m["id"]: m for m in lines}

    assert by_id[1]["result"]["serverInfo"]["name"] == "openmath-mcp"
    tool_names = {t["name"] for t in by_id[2]["result"]["tools"]}
    assert tool_names == {
        "math_open_mcdx",
        "math_create_sheet",
        "math_evaluate",
        "math_solve",
        "math_export",
        "math_batch_variants",
        "cad_sync_variables",
        "lint_worksheet",
        "diff_worksheets",
        "design_checks",
        "sign_and_verify",
        "search_standards",
        "optimize_worksheet",
        "export_bom",
        "system_doctor",
        "audit_worksheet",
        "verify_benchmarks",
        "run_sheet_tests",
        "session_create",
        "session_list",
        "session_get",
        "session_upsert_region",
        "session_delete_region",
        "session_evaluate",
        "session_delete",
        "session_trigger_control",
        "efi_registry",
        "math_symbolic",
    }

    # math_open_mcdx on real io.mcdx
    io_res = by_id[3]["result"]["structuredContent"]
    assert io_res["ok"] is True
    assert math.isclose(io_res["outputs"]["out_0"]["value"], 1.25, rel_tol=1e-4)

    # math_solve with physical units
    solve_res = by_id[4]["result"]["structuredContent"]
    assert solve_res["ok"] is True
    assert math.isclose(solve_res["solved_variables"]["h"]["value"], 96.8246, rel_tol=1e-3)

    # math_create_sheet saved valid .mcdx & calculated 50 MPa
    cr_res = by_id[5]["result"]["structuredContent"]
    assert cr_res["ok"] is True
    assert math.isclose(cr_res["outputs"]["sigma"]["value"], 50.0, rel_tol=1e-5)
    assert (tmp_path / "Created Sheet.mcdx").exists()


def test_mcp_streamable_http_all_tools(tmp_path: pathlib.Path):
    """Verify Streamable HTTP transport (`POST /mcp`) on both standalone MCP app and main server."""
    for app in (create_http_mcp_app(), create_app()):
        client = TestClient(app)

        r_init = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert r_init.status_code == 200
        assert r_init.json()["result"]["protocolVersion"] == "2025-03-26"

        # Notification returns 202 Accepted
        r_notif = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert r_notif.status_code == 202

    client = TestClient(create_app())

    # math_evaluate with overrides
    r_eval = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "math_evaluate",
                "arguments": {
                    "path": str(EXAMPLES / "beam_bending_sopromat.omath.json"),
                    "inputs": {"q": {"value": 20, "units": "kN/m"}, "L": {"value": 4, "units": "m"}},
                    "outputs": ["M_max", "sigma"],
                },
            },
        },
    )
    assert r_eval.status_code == 200
    ev = r_eval.json()["result"]["structuredContent"]
    assert ev["ok"] is True
    assert math.isclose(ev["outputs"]["M_max"]["value"], 40.0, rel_tol=1e-4)

    # math_export to DOCX (OMML), PDF, and MCDX
    for fmt, fname in (("docx", "Report.docx"), ("pdf", "Report.pdf"), ("mcdx", "Sheet.mcdx")):
        dst = tmp_path / fname
        r_exp = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 20,
                "method": "tools/call",
                "params": {
                    "name": "math_export",
                    "arguments": {
                        "path": str(EXAMPLES / "beam_bending_sopromat.omath.json"),
                        "format": fmt,
                        "out_path": str(dst),
                        "gost_frame": True,
                    },
                },
            },
        )
        assert r_exp.status_code == 200
        ex = r_exp.json()["result"]["structuredContent"]
        assert ex["ok"] is True
        assert dst.exists() and dst.stat().st_size > 1000
        if fmt == "mcdx":
            assert ex["mcdx_validation"]["valid"] is True

    # math_batch_variants
    batch_dir = tmp_path / "batch_out"
    r_batch = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 30,
            "method": "tools/call",
            "params": {
                "name": "math_batch_variants",
                "arguments": {
                    "template_path": str(EXAMPLES / "beam_bending_sopromat.omath.json"),
                    "variants": [
                        {"name": "Вариант 1", "inputs": {"q": {"value": 10, "units": "kN/m"}}},
                        {"name": "Вариант 2", "inputs": {"q": {"value": 16, "units": "kN/m"}}},
                    ],
                    "out_dir": str(batch_dir),
                    "outputs": ["M_max", "sigma"],
                    "formats": ["mcdx", "pdf", "docx"],
                },
            },
        },
    )
    assert r_batch.status_code == 200
    bres = r_batch.json()["result"]["structuredContent"]
    assert bres["ok"] is True
    assert bres["variants_count"] == 2
    assert (batch_dir / "summary.csv").exists()

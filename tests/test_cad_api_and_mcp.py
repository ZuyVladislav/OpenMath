"""Tests for CAD REST API (`/api/cad/*`), MCP tool `cad_sync_variables`, batch_cad_variants, and FreeCAD Sketcher/PartDesign."""

from __future__ import annotations

import base64
import csv
import io
import json
import math
import pathlib
import zipfile

from fastapi.testclient import TestClient

from openmath.batch import load_template
from openmath.cad import (
    CadParameter,
    FreeCADBridge,
    batch_cad_variants,
    create_fcstd_template,
)
from openmath.mcp_server import handle_jsonrpc_message
from openmath.server import create_app

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SHAFT_EXAMPLE = REPO_ROOT / "examples" / "shaft_machine_design.omath.json"


def test_freecad_sketcher_and_partdesign_roundtrip(tmp_path: pathlib.Path) -> None:
    fcstd = tmp_path / "flange_partdesign.FCStd"
    create_fcstd_template(
        fcstd,
        [
            CadParameter(name="d_bore", value=40.0, unit="mm"),
            CadParameter(name="bevel_ang", value=30.0, unit="deg"),
            CadParameter(name="Pad.Length", value=60.0, unit="mm"),
            CadParameter(name="Fillet.Radius", value=4.0, unit="mm"),
        ],
        container="partdesign",
    )

    bridge = FreeCADBridge(mode="archive")
    initial = {p.name: p for p in bridge.read_variables(fcstd)}
    assert math.isclose(initial["d_bore"].value, 40.0, rel_tol=1e-9)
    assert initial["d_bore"].unit == "mm"
    assert math.isclose(initial["bevel_ang"].value, 30.0, rel_tol=1e-6)
    assert initial["bevel_ang"].unit == "deg"
    assert math.isclose(initial["Pad.Length"].value, 60.0, rel_tol=1e-9)
    assert math.isclose(initial["Fillet.Radius"].value, 4.0, rel_tol=1e-9)

    report = bridge.write_variables(
        fcstd,
        [
            CadParameter(name="d_bore", value=0.055, unit="m"),  # -> 55 mm
            CadParameter(name="bevel_ang", value=45.0, unit="deg"),  # stored in rad in XML
            CadParameter(name="Pad.Length", value=0.085, unit="m"),  # -> 85 mm
            CadParameter(name="Fillet.Radius", value=6.0, unit="mm"),
        ],
        save=True,
        rebuild=True,
    )
    assert report.saved is True
    assert report.updated == ["d_bore", "bevel_ang", "Pad.Length", "Fillet.Radius"]

    # Verify XML stores Sketcher angle in radians (~0.785398 rad)
    with zipfile.ZipFile(fcstd, "r") as zf:
        xml_txt = zf.read("Document.xml").decode("utf-8")
        assert "0.785398" in xml_txt

    reloaded = {p.name: p for p in bridge.read_variables(fcstd)}
    assert math.isclose(reloaded["d_bore"].value, 55.0, rel_tol=1e-9)
    assert math.isclose(reloaded["bevel_ang"].value, 45.0, rel_tol=1e-6)
    assert math.isclose(reloaded["Pad.Length"].value, 85.0, rel_tol=1e-9)
    assert math.isclose(reloaded["Fillet.Radius"].value, 6.0, rel_tol=1e-9)


def test_batch_cad_variants_generates_fcstd_macros_and_csv(tmp_path: pathlib.Path) -> None:
    tpl_fcstd = tmp_path / "shaft_tpl.FCStd"
    create_fcstd_template(
        tpl_fcstd,
        [
            CadParameter(name="d_shaft", value=30.0, unit="mm", comment="Стандартный диаметр"),
            CadParameter(name="d_calc", value=28.0, unit="mm", comment="Расчетный диаметр"),
        ],
        container="spreadsheet",
    )

    variants = [
        {"name": "Вал 10 кВт", "inputs": {"P": {"value": 10, "units": "kW"}}},
        {"name": "Вал 18 кВт", "inputs": {"P": {"value": 18, "units": "kW"}}},
        {"name": "Вал 36 кВт", "inputs": {"P": {"value": 36, "units": "kW"}}},
    ]

    out_dir = tmp_path / "cad_batch"
    summary = batch_cad_variants(
        template=SHAFT_EXAMPLE,
        cad_template=tpl_fcstd,
        variants=variants,
        out_dir=out_dir,
        names=["d_calc", "d_std"],
        name_map={"d_std": "d_shaft"},
        emit_macro=True,
    )

    assert len(summary) == 3
    assert (out_dir / "summary.json").is_file()
    assert (out_dir / "summary.csv").is_file()

    # Verify monotonically increasing shaft diameters across power variants
    bridge = FreeCADBridge(mode="archive")
    diameters = []
    for row in summary:
        cad_file = out_dir / row["files"]["cad"]
        macro_file = out_dir / row["files"]["macro"]
        assert cad_file.is_file()
        assert macro_file.is_file()
        assert "_" not in cad_file.name
        assert len(cad_file.name.encode("utf-8")) <= 64
        params = {p.name: p for p in bridge.read_variables(cad_file)}
        diameters.append(params["d_shaft"].value)

    assert diameters[0] <= diameters[1] <= diameters[2]
    assert diameters[2] > diameters[0]

    # Verify UTF-8-SIG semicolon CSV
    with (out_dir / "summary.csv").open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    assert len(rows) == 3
    assert "d_shaft" in rows[0]


def test_rest_api_cad_inspect_export_import_and_batch(tmp_path: pathlib.Path) -> None:
    app = create_app()
    client = TestClient(app)
    ws = load_template(SHAFT_EXAMPLE)

    fcstd = tmp_path / "api_shaft.FCStd"
    create_fcstd_template(
        fcstd,
        [
            CadParameter(name="d_shaft", value=30.0, unit="mm"),
            CadParameter(name="P", value=28.0, unit="kW"),
        ],
        container="spreadsheet",
    )
    fcstd_bytes = fcstd.read_bytes()
    fcstd_b64 = base64.b64encode(fcstd_bytes).decode("ascii")

    # 1. POST /api/cad/inspect
    r_ins = client.post(
        "/api/cad/inspect",
        files={"file": ("api_shaft.FCStd", fcstd_bytes, "application/octet-stream")},
    )
    assert r_ins.status_code == 200
    ins_data = r_ins.json()
    assert ins_data["backend"] == "freecad"
    assert {p["name"] for p in ins_data["parameters"]} == {"d_shaft", "P"}

    # 2. POST /api/cad/export (FCStd base64 round-trip + .FCMacro)
    r_exp = client.post(
        "/api/cad/export",
        json={
            "worksheet": ws.model_dump(),
            "fcstd_base64": fcstd_b64,
            "filename": "api_shaft.FCStd",
            "names": ["d_std"],
            "name_map": {"d_std": "d_shaft"},
            "emit_macro": True,
        },
    )
    assert r_exp.status_code == 200
    exp_data = r_exp.json()
    assert exp_data["report"]["updated"] == ["d_shaft"]
    assert "doc.recompute()" in exp_data["macro_text"]
    updated_bytes = base64.b64decode(exp_data["fcstd_base64"])

    # Verify exported .FCStd via /api/cad/inspect
    r_ins2 = client.post(
        "/api/cad/inspect",
        files={"file": ("updated.FCStd", updated_bytes, "application/octet-stream")},
    )
    assert r_ins2.status_code == 200
    p2 = {p["name"]: p for p in r_ins2.json()["parameters"]}
    assert math.isclose(p2["d_shaft"]["value"], 38.0, rel_tol=1e-6)

    # 3. POST /api/cad/export (JSON manifest)
    r_exp_json = client.post("/api/cad/export", json={"worksheet": ws.model_dump()})
    assert r_exp_json.status_code == 200
    assert r_exp_json.json()["manifest"]["schema"] == "openmath-cad-params/1.0"

    # 4. POST /api/cad/import (import P=28 kW from .FCStd -> recalculated d_std > 38 mm)
    r_imp = client.post(
        "/api/cad/import",
        json={
            "worksheet": ws.model_dump(),
            "fcstd_base64": fcstd_b64,
            "names": ["P"],
            "recalculate": True,
        },
    )
    assert r_imp.status_code == 200
    imp_data = r_imp.json()
    assert imp_data["report"]["updated"] == ["P"]
    d_std_r = next(r for r in imp_data["worksheet"]["regions"] if r.get("program_target") == "d_std")
    assert float(d_std_r["result"]["value"]) > 38.0

    # 5. POST /api/cad/batch (ZIP of updated .FCStd models + summary.csv)
    r_batch = client.post(
        "/api/cad/batch",
        json={
            "worksheet": ws.model_dump(),
            "fcstd_base64": fcstd_b64,
            "filename": "shaft.FCStd",
            "variants": [
                {"name": "Вариант 1", "inputs": {"P": {"value": 12, "units": "kW"}}},
                {"name": "Вариант 2", "inputs": {"P": {"value": 30, "units": "kW"}}},
            ],
            "names": ["d_std"],
            "name_map": {"d_std": "d_shaft"},
        },
    )
    assert r_batch.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_batch.content), "r") as zf:
        znames = set(zf.namelist())
        assert "summary.csv" in znames
        assert "summary.json" in znames
        assert len([n for n in znames if n.endswith(".FCStd")]) == 2


def test_mcp_cad_sync_variables_tool(tmp_path: pathlib.Path) -> None:
    # Verify tool registration in tools/list
    list_resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert list_resp is not None
    tool_names = [t["name"] for t in list_resp["result"]["tools"]]
    assert "cad_sync_variables" in tool_names

    fcstd = tmp_path / "mcp_shaft.FCStd"
    create_fcstd_template(
        fcstd,
        [
            CadParameter(name="d_shaft", value=25.0, unit="mm"),
            CadParameter(name="P", value=32.0, unit="kW"),
        ],
        container="spreadsheet",
    )

    # 1. inspect
    r1 = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "cad_sync_variables",
                "arguments": {"action": "inspect", "cad_path": str(fcstd)},
            },
        }
    )
    assert r1 is not None and not r1["result"]["isError"]
    sc1 = r1["result"]["structuredContent"]
    assert sc1["ok"] is True
    assert {p["name"] for p in sc1["parameters"]} == {"d_shaft", "P"}

    # 2. export
    r2 = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "cad_sync_variables",
                "arguments": {
                    "action": "export",
                    "cad_path": str(fcstd),
                    "sheet_path": str(SHAFT_EXAMPLE),
                    "names": ["d_std"],
                    "name_map": {"d_std": "d_shaft"},
                    "emit_macro": True,
                },
            },
        }
    )
    assert r2 is not None and not r2["result"]["isError"]
    assert r2["result"]["structuredContent"]["report"]["updated"] == ["d_shaft"]

    # 3. import
    out_sheet = tmp_path / "mcp_recalc.omath.json"
    r3 = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "cad_sync_variables",
                "arguments": {
                    "action": "import",
                    "cad_path": str(fcstd),
                    "sheet_path": str(SHAFT_EXAMPLE),
                    "names": ["P"],
                    "out_sheet_path": str(out_sheet),
                },
            },
        }
    )
    assert r3 is not None and not r3["result"]["isError"]
    sc3 = r3["result"]["structuredContent"]
    assert sc3["report"]["updated"] == ["P"]
    assert sc3["outputs"]["d_std"]["value"] > 38.0
    assert out_sheet.is_file()

    # 4. batch via Streamable HTTP /mcp endpoint
    client = TestClient(create_app())
    batch_out = tmp_path / "mcp_batch"
    r4 = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "cad_sync_variables",
                "arguments": {
                    "action": "batch",
                    "cad_path": str(fcstd),
                    "sheet_path": str(SHAFT_EXAMPLE),
                    "out_dir": str(batch_out),
                    "names": ["d_std"],
                    "name_map": {"d_std": "d_shaft"},
                    "variants": [
                        {"name": "Вариант А", "inputs": {"P": {"value": 15, "units": "kW"}}},
                        {"name": "Вариант Б", "inputs": {"P": {"value": 40, "units": "kW"}}},
                    ],
                },
            },
        },
    )
    assert r4.status_code == 200
    sc4 = r4.json()["result"]["structuredContent"]
    assert sc4["ok"] is True
    assert sc4["count"] == 2
    assert (batch_out / "summary.csv").is_file()

"""Full REST API (`/api/*`, `/api/cad/*`) and MCP (`/mcp`) contract tests ensuring 0 HTTP 500 errors."""

from __future__ import annotations

import base64
import json
import pathlib
import zipfile

from fastapi.testclient import TestClient

from openmath.server import app

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _client() -> TestClient:
    return TestClient(app)


def _sample_ws() -> dict:
    return json.loads((ROOT / "examples" / "gost_bolt_flange_joint.omath.json").read_text(encoding="utf-8"))


class TestCoreRestApiContract:
    def test_health_examples_and_evaluate(self) -> None:
        c = _client()
        r_health = c.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json().get("status") == "ok"

        r_ex = c.get("/api/examples")
        assert r_ex.status_code == 200
        examples = r_ex.json()
        assert len(examples) >= 10

        # Load and evaluate every shipped official example via REST without any 500 error
        for item in examples:
            ex_id = item["id"]
            r_one = c.get(f"/api/examples/{ex_id}")
            assert r_one.status_code == 200, f"GET /api/examples/{ex_id} failed: {r_one.status_code}"
            data = r_one.json()
            assert data.get("title")
            assert isinstance(data.get("regions"), list)

        r_eval = c.post("/api/evaluate", json=_sample_ws())
        assert r_eval.status_code == 200
        assert len(r_eval.json()["regions"]) > 5

    def test_all_exporters_and_roundtrip_importers(self) -> None:
        c = _client()
        ws = _sample_ws()

        r_mcdx = c.post("/api/export/mcdx", json=ws)
        assert r_mcdx.status_code == 200 and r_mcdx.content[:2] == b"PK"

        r_pdf = c.post("/api/export/pdf", json=ws)
        assert r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF")

        r_docx = c.post("/api/export/docx", json=ws)
        assert r_docx.status_code == 200 and r_docx.content[:2] == b"PK"

        r_xlsx = c.post("/api/export/xlsx", json=ws)
        assert r_xlsx.status_code == 200 and r_xlsx.content[:2] == b"PK"

        r_tex = c.post("/api/export/latex", json=ws)
        assert r_tex.status_code == 200 and "\\documentclass" in r_tex.text

        r_md = c.post("/api/export/markdown", json=ws)
        assert r_md.status_code == 200 and len(r_md.text) > 100

        r_html = c.post("/api/export/html", json=ws)
        assert r_html.status_code == 200 and "<math" in r_html.text

        # Round-trip /api/import/mcdx and /api/inspect/mcdx using exported .mcdx bytes
        r_imp = c.post(
            "/api/import/mcdx",
            files={"file": ("flange.mcdx", r_mcdx.content, "application/octet-stream")},
        )
        assert r_imp.status_code == 200
        assert len(r_imp.json()["regions"]) > 5

        r_ins = c.post(
            "/api/inspect/mcdx",
            files={"file": ("flange.mcdx", r_mcdx.content, "application/octet-stream")},
        )
        assert r_ins.status_code == 200
        assert r_ins.json().get("zip_entries_count", 0) > 0

        # /api/import/table CSV upload
        r_tbl = c.post(
            "/api/import/table",
            files={"file": ("loads.csv", b"Name,Force [kN]\nCase1,25\nCase2,40\n", "text/csv")},
        )
        assert r_tbl.status_code == 200
        assert len(r_tbl.json().get("rows", [])) == 2

    def test_lint_diff_sign_verify_and_batch(self) -> None:
        c = _client()
        ws = _sample_ws()

        r_lint = c.post("/api/lint", json=ws)
        assert r_lint.status_code == 200
        assert r_lint.json()["error_count"] == 0

        # Modify PN input for diff
        ws_mod = json.loads(json.dumps(ws))
        for reg in ws_mod["regions"]:
            if reg.get("alias") == "PN":
                reg["expression"] = "PN := 2.5 МПа"

        r_diff = c.post("/api/diff", json={"old_worksheet": ws, "new_worksheet": ws_mod})
        assert r_diff.status_code == 200
        assert r_diff.json()["changed_count"] >= 1

        # Sign & verify (embedded signoff stamp + tamper detection)
        r_sign = c.post("/api/sign", json={"worksheet": ws, "author": "Инженер", "role": "Нормоконтроль"})
        assert r_sign.status_code == 200
        signed_ws = r_sign.json()["worksheet"]
        assert r_sign.json()["signoff"]["author"] == "Инженер"

        r_ver_ok = c.post("/api/verify", json={"worksheet": signed_ws})
        assert r_ver_ok.status_code == 200
        assert r_ver_ok.json()["ok"] is True

        tampered_ws = json.loads(json.dumps(signed_ws))
        for reg in tampered_ws["regions"]:
            if reg.get("alias") == "PN":
                reg["expression"] = "PN := 2.5 МПа"
        r_ver_bad = c.post("/api/verify", json={"worksheet": tampered_ws})
        assert r_ver_bad.status_code == 200
        assert r_ver_bad.json()["ok"] is False

        # Batch preview & zip
        batch_req = {
            "worksheet": ws,
            "variants": [
                {"name": "PN16", "inputs": {"PN": {"value": 1.6, "units": "MPa"}}},
                {"name": "PN25", "inputs": {"PN": {"value": 2.5, "units": "MPa"}}},
            ],
            "outputs": ["D_outer"],
            "formats": ["omath"],
        }
        r_bp = c.post("/api/batch/preview", json=batch_req)
        assert r_bp.status_code == 200
        assert len(r_bp.json()) == 2

        r_bz = c.post("/api/batch/zip", json=batch_req)
        assert r_bz.status_code == 200 and r_bz.content[:2] == b"PK"


class TestCadAndMcpContract:
    def test_all_cad_endpoints(self) -> None:
        c = _client()
        ws = _sample_ws()

        assert c.get("/api/cad/doctor").status_code == 200
        r_tpls = c.get("/api/cad/templates")
        assert r_tpls.status_code == 200
        assert len(r_tpls.json()["templates"]) >= 4

        # Generate flange .FCStd template, inspect, export, import
        r_fc = c.post("/api/cad/templates/flange", json={"response_format": "fcstd"})
        assert r_fc.status_code == 200 and r_fc.content[:2] == b"PK"

        r_ins = c.post(
            "/api/cad/inspect",
            files={"file": ("flange.FCStd", r_fc.content, "application/octet-stream")},
        )
        assert r_ins.status_code == 200
        assert len(r_ins.json()["parameters"]) > 0

        fc_b64 = base64.b64encode(r_fc.content).decode("ascii")
        r_exp = c.post("/api/cad/export", json={"worksheet": ws, "fcstd_base64": fc_b64, "role": "all"})
        assert r_exp.status_code == 200
        assert "fcstd_base64" in r_exp.json()

        r_imp = c.post("/api/cad/import", json={"worksheet": ws, "fcstd_base64": fc_b64})
        assert r_imp.status_code == 200
        assert "worksheet" in r_imp.json()

        # DXF, OpenSCAD, 3D STL, Commercial tables
        r_dxf = c.post("/api/cad/dxf", json={"kind": "ibeam", "profile": "20"})
        assert r_dxf.status_code == 200 and "SECTION" in r_dxf.text

        r_scad = c.post("/api/cad/openscad", json={"worksheet": ws, "template": "flange"})
        assert r_scad.status_code == 200 and "openmath_flange" in r_scad.text

        r_stl = c.post("/api/cad/stl", json={"kind": "flange", "worksheet": ws, "binary": True})
        assert r_stl.status_code == 200 and len(r_stl.content) > 84

        for fmt in ("solidworks", "inventor", "tflex"):
            r_tbl = c.post("/api/cad/table", json={"worksheet": ws, "format": fmt})
            assert r_tbl.status_code == 200 and len(r_tbl.content) > 20

    def test_mcp_http_jsonrpc_contract(self, tmp_path: pathlib.Path) -> None:
        c = _client()
        r_init = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert r_init.status_code == 200
        assert r_init.json()["result"]["protocolVersion"]

        r_list = c.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert r_list.status_code == 200
        tool_names = {t["name"] for t in r_list.json()["result"]["tools"]}
        assert {"math_evaluate", "math_export", "lint_worksheet", "diff_worksheets", "cad_sync_variables"} <= tool_names

        out_xlsx = tmp_path / "mcp_contract.xlsx"
        r_call = c.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "math_export",
                    "arguments": {
                        "path": str(ROOT / "examples" / "gost_bolt_flange_joint.omath.json"),
                        "format": "xlsx",
                        "out_path": str(out_xlsx),
                    },
                },
            },
        )
        assert r_call.status_code == 200
        assert not r_call.json()["result"].get("isError", False)
        assert zipfile.is_zipfile(out_xlsx)

"""End-to-end industrial engineering pipeline tests:
GOST/SP examples -> strict lint -> Excel .xlsx batch + ZIP -> CAD .FCStd template -> reverse CAD import -> recalculation -> REST & MCP APIs.
"""

from __future__ import annotations

import io
import math
import pathlib
import zipfile

from fastapi.testclient import TestClient

from openmath.batch import batch_variants, batch_variants_zip_bytes, load_template
from openmath.cad import (
    FreeCADBridge,
    export_worksheet_to_cad,
    generate_cad_template,
    import_cad_to_worksheet,
)
from openmath.cli import main as cli_main
from openmath.engine.excel_io import write_excel_matrix
from openmath.linter import lint_worksheet
from openmath.mcp_server import handle_jsonrpc_message
from openmath.server import create_app

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
RC_BEAM_EXAMPLE = REPO_ROOT / "examples" / "sp63_rc_beam_flexure.omath.json"
FLANGE_EXAMPLE = REPO_ROOT / "examples" / "gost_bolt_flange_joint.omath.json"


def test_gost_examples_pass_strict_lint_and_physical_checks() -> None:
    # 1. SP 63.13330 RC beam flexure example
    rep_rc = lint_worksheet(RC_BEAM_EXAMPLE, strict=True)
    assert rep_rc.ok is True, f"SP 63 example lint issues: {[i.model_dump() for i in rep_rc.issues]}"
    assert rep_rc.error_count == 0
    assert rep_rc.warning_count == 0

    ws_rc = load_template(RC_BEAM_EXAMPLE)
    from openmath.engine.evaluator import evaluate_worksheet

    ws_rc_eval = evaluate_worksheet(ws_rc)
    by_alias = {r.alias: r.result for r in ws_rc_eval.regions if r.alias and r.result}
    assert math.isclose(float(by_alias["M_max"].value), 126.0, rel_tol=1e-4)
    assert float(by_alias["xi"].value) < float(by_alias["xi_R"].value)
    assert float(by_alias["k_xi"].value) > 2.0
    assert 6.5 < float(by_alias["As_req"].value) < 8.0  # ~7.11 cm^2

    plot_r = next(r for r in ws_rc_eval.regions if r.id == "plot_M")
    assert plot_r.result is not None and plot_r.result.ok and plot_r.result.plot_svg

    # 2. GOST 33259 / SP 16 flange bolt joint example
    rep_fl = lint_worksheet(FLANGE_EXAMPLE, strict=True)
    assert rep_fl.ok is True, f"Flange example lint issues: {[i.model_dump() for i in rep_fl.issues]}"
    assert rep_fl.error_count == 0
    assert rep_fl.warning_count == 0

    ws_fl_eval = evaluate_worksheet(load_template(FLANGE_EXAMPLE))
    fl_alias = {r.alias: r.result for r in ws_fl_eval.regions if r.alias and r.result}
    assert math.isclose(float(fl_alias["D_outer"].value), 220.0, rel_tol=1e-6)
    assert math.isclose(float(fl_alias["d_hole"].value), 18.0, rel_tol=1e-6)
    assert math.isclose(float(fl_alias["t_flange"].value), 20.0, rel_tol=1e-6)
    assert float(fl_alias["k_safety"].value) > 5.0


def test_full_industrial_e2e_pipeline_lint_xlsx_batch_and_cad_roundtrip(tmp_path: pathlib.Path) -> None:
    # Step 1: Strict CLI lint on flange calculation sheet
    assert cli_main(["lint", str(FLANGE_EXAMPLE), "--strict"]) == 0

    # Step 2: Run batch_variants from an Excel .xlsx variant table
    xlsx_variants = tmp_path / "flange_pressures.xlsx"
    write_excel_matrix(
        xlsx_variants,
        [
            ["Вариант", "DN [mm]", "PN [MPa]", "n_bolts"],
            ["DN100 PN16", 100, 1.6, 8],
            ["DN125 PN25", 125, 2.5, 8],
            ["DN150 PN40", 150, 4.0, 12],
        ],
    )
    batch_dir = tmp_path / "flange_batch"
    summary = batch_variants(
        template=FLANGE_EXAMPLE,
        variants=xlsx_variants,
        out_dir=batch_dir,
        outputs=["t_flange", "F_b", "sigma_b", "k_safety"],
        formats=("omath",),
    )
    assert len(summary) == 3
    assert (batch_dir / "summary.xlsx").is_file()
    assert (batch_dir / "summary.csv").is_file()
    # Safety factor decreases as pressure increases from 1.6 to 2.5 MPa with 8 bolts
    assert summary[1]["outputs"]["k_safety"]["value"] < summary[0]["outputs"]["k_safety"]["value"]

    # Also confirm batch_variants_zip_bytes includes summary.xlsx inside ZIP
    zip_bytes, _ = batch_variants_zip_bytes(
        template=load_template(FLANGE_EXAMPLE),
        variants=[{"name": "V1", "inputs": {"PN": {"value": 2.0, "units": "MPa"}}}],
        outputs=["k_safety"],
        formats=("omath",),
    )
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        znames = set(zf.namelist())
        assert "summary.xlsx" in znames
        assert "summary.csv" in znames
        assert "summary.json" in znames

    # Step 3: Generate GOST 3D CAD flange .FCStd template and export computed outputs
    ws_fl = load_template(FLANGE_EXAMPLE)
    fcstd = tmp_path / "flange_gost.FCStd"
    generate_cad_template("flange", fcstd, container="both")

    exp_rep = export_worksheet_to_cad(
        ws_fl,
        fcstd,
        names=["D_outer", "d_hole", "t_flange"],
        save=True,
        emit_macro=True,
    )
    assert exp_rep.updated == ["D_outer", "d_hole", "t_flange"]
    assert exp_rep.macro_path and pathlib.Path(exp_rep.macro_path).is_file()

    # Step 4: Engineer raises pressure PN to 3.2 MPa in CAD (.FCStd) -> re-import into OpenMath & recalculate
    fc_bridge = FreeCADBridge(mode="archive")
    fc_bridge.write_variables(fcstd, {"PN": (3.2, "MPa")}, save=True, rebuild=False)

    ws_recalc, imp_rep = import_cad_to_worksheet(ws_fl, fcstd, names=["PN"], recalculate=True)
    assert imp_rep.updated == ["PN"]
    fb_orig = next(r for r in ws_fl.regions if r.alias == "F_b")
    fb_new = next(r for r in ws_recalc.regions if r.alias == "F_b")
    assert fb_new.result is not None and fb_new.result.ok
    # At 2x pressure (3.2 vs 1.6 MPa), bolt force doubles (~17.37 kN vs ~8.69 kN)
    assert math.isclose(float(fb_new.result.value), 17.374, rel_tol=2e-2)
    assert fb_orig.result is None  # original worksheet was not mutated


def test_rest_api_lint_cad_doctor_templates_and_mcp_lint() -> None:
    client = TestClient(create_app())
    ws = load_template(FLANGE_EXAMPLE)

    # POST /api/lint
    r_lint = client.post("/api/lint?strict=true", json=ws.model_dump())
    assert r_lint.status_code == 200
    lint_data = r_lint.json()
    assert lint_data["ok"] is True
    assert lint_data["error_count"] == 0
    assert lint_data["warning_count"] == 0

    # GET /api/cad/doctor
    r_doc = client.get("/api/cad/doctor")
    assert r_doc.status_code == 200
    assert r_doc.json()["status"] == "ready"

    # GET /api/cad/templates
    r_tpls = client.get("/api/cad/templates")
    assert r_tpls.status_code == 200
    kinds = {t["kind"] for t in r_tpls.json()["templates"]}
    assert kinds == {"shaft", "ibeam", "flange", "plate"}

    # POST /api/cad/templates/flange (binary .FCStd download)
    r_bin = client.post(
        "/api/cad/templates/flange",
        json={"container": "both", "overrides": {"DN": [150, "mm"]}},
    )
    assert r_bin.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_bin.content), "r") as zf:
        assert "Document.xml" in zf.namelist()
        assert "150 mm" in zf.read("Document.xml").decode("utf-8")

    # POST /api/cad/templates/ibeam (JSON + base64 + macro)
    r_json = client.post(
        "/api/cad/templates/ibeam",
        json={"response_format": "json", "emit_macro": True},
    )
    assert r_json.status_code == 200
    j_data = r_json.json()
    assert j_data["kind"] == "ibeam"
    assert "fcstd_base64" in j_data
    assert "doc.recompute()" in j_data["macro_text"]

    # MCP lint_worksheet tool
    mcp_resp = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 42,
            "method": "tools/call",
            "params": {
                "name": "lint_worksheet",
                "arguments": {"path": str(RC_BEAM_EXAMPLE), "strict": True},
            },
        }
    )
    assert mcp_resp is not None and not mcp_resp["result"]["isError"]
    sc = mcp_resp["result"]["structuredContent"]
    assert sc["ok"] is True
    assert sc["passed"] is True
    assert sc["report"]["error_count"] == 0
    assert sc["report"]["warning_count"] == 0

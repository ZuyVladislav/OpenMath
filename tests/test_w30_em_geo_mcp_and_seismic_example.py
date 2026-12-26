"""Tests for W30: EM/RF/Optics/Geodesy/3D-kinematics, 3 new MCP tools, CLI/API docs, and 21st seismic example."""

from __future__ import annotations

import pathlib

import numpy as np
import pytest

from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.mcp_server import dispatch_tool_call
from openmath.sdk import Sheet
from openmath.standards.em_geo import (
    em_antenna_friis,
    em_microstrip_z0,
    em_skin_depth,
    geo_wgs84_bearing,
    geo_wgs84_distance,
    optics_airy_resolution,
    quaternion_mul,
    rot_matrix_3d,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"


def test_em_rf_and_optics_functions():
    # Copper skin depth at 1 MHz ~ 0.0652 mm
    delta_1mhz = em_skin_depth(1e6)
    assert delta_1mhz.to("mm").magnitude == pytest.approx(0.0652, rel=0.02)

    # 50-ohm microstrip on FR4 (eps_r=4.4, h=1.6 mm, w=3.0 mm -> ~50 ohm)
    z0 = em_microstrip_z0(3.0, 1.6, 4.4)
    assert 47.0 < z0.to("ohm").magnitude < 53.0

    # Friis link budget at 2.4 GHz over 1 km: FSPL ~ 100.05 dB
    fspl = em_antenna_friis(20, 3, 3, 2.4e9, 1000, prop="FSPL_dB")
    pr = em_antenna_friis(20, 3, 3, 2.4e9, 1000, prop="Pr_dBm")
    assert fspl == pytest.approx(100.05, rel=0.01)
    assert pr == pytest.approx(20 + 3 + 3 - fspl, abs=1e-3)

    # Airy resolution for green light 550 nm on 100 mm aperture -> ~6.71e-6 rad
    theta = optics_airy_resolution(550e-9, 0.1)
    assert theta.to("rad").magnitude == pytest.approx(6.71e-6, rel=1e-3)

    # Engine invocation with Pint units
    s = (
        Sheet("EM Pint Test")
        .define_eval("d_skin := em_skin_depth(50 Hz, 5.96 * 10^7, 1)", unit="mm")
        .define_eval("z_line := em_microstrip_z0(3 mm, 1.6 mm, 4.4)", unit="ohm")
        .evaluate()
    )
    assert s["d_skin"] == pytest.approx(9.22, rel=0.02)
    assert 47.0 < s["z_line"] < 53.0


def test_geodesy_wgs84_and_3d_kinematics():
    # Moscow (55.7558, 37.6173) -> Saint Petersburg (59.9343, 30.3351): ~634.5 km, bearing ~321 deg
    dist = geo_wgs84_distance(55.7558, 37.6173, 59.9343, 30.3351)
    brng = geo_wgs84_bearing(55.7558, 37.6173, 59.9343, 30.3351)
    assert 630.0 < dist.to("km").magnitude < 640.0
    assert 315.0 < brng.to("deg").magnitude < 330.0
    assert geo_wgs84_distance(55.0, 37.0, 55.0, 37.0).to("km").magnitude == 0.0

    # 3D rotation matrix about Z by 90 deg rotates [1, 0, 0] -> [0, 1, 0]
    rz = rot_matrix_3d("z", 90)
    assert rz.shape == (3, 3)
    assert np.allclose(rz @ np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), atol=1e-9)
    assert np.allclose(rz.T @ rz, np.eye(3), atol=1e-9)

    # Quaternion Hamilton product: i * j = k
    q_i = [0, 1, 0, 0]
    q_j = [0, 0, 1, 0]
    assert quaternion_mul(q_i, q_j) == [0.0, 0.0, 0.0, 1.0]


def test_w30_new_mcp_tools_optimize_bom_and_doctor(tmp_path: pathlib.Path):
    # 1. system_doctor MCP tool
    doc_res = dispatch_tool_call("system_doctor", {})
    assert doc_res["ok"] is True
    assert doc_res["engine_selftest_ok"] is True
    assert doc_res["examples_count"] >= 21

    # 2. export_bom MCP tool
    bom_csv = tmp_path / "mcp_bom.csv"
    bom_res = dispatch_tool_call(
        "export_bom",
        {
            "path": str(EXAMPLES_DIR / "gearbox_reducer_gost21354.omath.json"),
            "out_path": str(bom_csv),
        },
    )
    assert bom_res["ok"] is True
    assert bom_csv.is_file()
    assert bom_res["report"]["total_items"] >= 2

    # 3. optimize_worksheet MCP tool
    s = (
        Sheet("MCP Opt")
        .define("x := 2")
        .define_eval("obj := (x - 5)^2 + 1")
        .define_eval("lim := x")
        .evaluate()
    )
    out_sheet = tmp_path / "opt_mcp.omath.json"
    opt_res = dispatch_tool_call(
        "optimize_worksheet",
        {
            "worksheet": s.worksheet.model_dump(),
            "objective": "obj",
            "sense": "minimize",
            "variables": [{"name": "x", "low": 0, "high": 10}],
            "constraints": ["lim <= 4"],
            "save_path": str(out_sheet),
        },
    )
    assert opt_res["ok"] is True
    assert opt_res["feasible"] is True
    assert opt_res["optimal_vars"]["x"] == pytest.approx(4.0, abs=0.05)
    assert out_sheet.is_file()


def test_example21_seismic_building_sp14_and_docs():
    all_examples = sorted(EXAMPLES_DIR.glob("*.omath.json"))
    assert len(all_examples) >= 21

    fpath = EXAMPLES_DIR / "seismic_building_sp14_analysis.omath.json"
    assert fpath.is_file()
    ws = evaluate_worksheet(Sheet.from_file(fpath).worksheet)

    for r in ws.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, (
                f"Region {r.id} ({r.expression}) failed: {r.result.error if r.result else 'no result'}"
            )

    plots = [r for r in ws.regions if r.kind == "plot"]
    assert len(plots) == 1 and plots[0].result is not None and plots[0].result.plot_svg

    lint_rep = lint_worksheet(ws, source=fpath.name, strict=True)
    assert lint_rep.ok, f"Strict lint issues: {lint_rep.issues}"

    chk_rep = extract_design_checks(ws, auto_evaluate=False)
    assert chk_rep.total_checks >= 3
    assert chk_rep.ok, f"Design checks failed: {chk_rep.checks}"

    # Verify CLI & API reference doc covers W24-W30 commands and MCP tools
    doc_txt = (REPO_ROOT / "docs" / "CLI_AND_API_REFERENCE.md").read_text(encoding="utf-8")
    for token in ("openmath optimize", "openmath bom", "openmath doctor", "--merge-pdf", "system_doctor", "export_bom"):
        assert token in doc_txt

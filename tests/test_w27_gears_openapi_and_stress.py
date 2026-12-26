"""Tests for W27: GOST 21354 gears, GOST 1284 V-belts, AIR motors, gearbox example, OpenAPI sync, PEP 561, stress benchmark."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from openmath.sdk import Sheet
from openmath.server import app
from openmath.standards.gears_belts import (
    belt_v_drive,
    gear_bending_stress,
    gear_contact_stress,
    gear_spur_geometry,
    motor_air_pick,
)
from tools.stress_benchmark import run_all_benchmarks


def test_gost21354_spur_gear_geometry_and_stresses():
    assert gear_spur_geometry(3, 22, 88, "a_w").to("mm").magnitude == pytest.approx(165.0)
    assert gear_spur_geometry(3, 22, 88, "d1").to("mm").magnitude == pytest.approx(66.0)
    assert gear_spur_geometry(3, 22, 88, "d2").to("mm").magnitude == pytest.approx(264.0)
    assert gear_spur_geometry(3, 22, 88, "u") == pytest.approx(4.0)
    assert gear_spur_geometry(3, 22, 88, "eps_a") > 1.5

    sig_h = gear_contact_stress(36.5, 3, 22, 88, 55).to("MPa").magnitude
    sig_f = gear_bending_stress(36.5, 3, 22, 55).to("MPa").magnitude
    assert 200.0 < sig_h < 500.0
    assert 10.0 < sig_f < 150.0


def test_gost1284_vbelt_and_air_motor_catalog():
    v = belt_v_drive(5.5, 1440, 140, 280, 500, "B", "v").to("m/s").magnitude
    L = belt_v_drive(5.5, 1440, 140, 280, 500, "B", "L").to("mm").magnitude
    alpha1 = belt_v_drive(5.5, 1440, 140, 280, 500, "B", "alpha1").to("deg").magnitude
    z = belt_v_drive(5.5, 1440, 140, 280, 500, "B", "z_belts")
    fr = belt_v_drive(5.5, 1440, 140, 280, 500, "B", "F_r").to("N").magnitude

    assert v == pytest.approx(10.5558, rel=1e-3)
    assert 1650.0 < L < 1700.0
    assert 150.0 < alpha1 < 175.0
    assert isinstance(z, int) and z >= 2
    assert fr > 500.0

    # AIR motor selection
    assert motor_air_pick(5.0, 1500, "model") == "АИР112M4"
    assert motor_air_pick(5.0, 1500, "P_nom").to("kW").magnitude == pytest.approx(5.5)
    assert motor_air_pick(5.0, 1500, "n_nom").to("rpm").magnitude == pytest.approx(1440.0)
    assert 0.80 < motor_air_pick(5.0, 1500, "eta") < 0.92
    assert motor_air_pick(5.0, 1500, "T_nom").to("N*m").magnitude == pytest.approx(36.476, rel=1e-2)

    # Engine invocation with Russian aliases
    s = (
        Sheet("Drives RU")
        .define_eval("P_m := двигатель_аир(6.0 kW, 1500 rpm, 'P_nom')", unit="kW")
        .define_eval("z_r := ремень_клин(P_m, 1450 rpm, 140 mm, 280 mm, 500 mm, 'B', 'z_belts')")
        .evaluate()
    )
    assert s["P_m"] == pytest.approx(7.5)
    assert s["z_r"] >= 2


def test_gearbox_reducer_flagship_example_lint_checks_and_plot():
    fpath = REPO_ROOT / "examples" / "gearbox_reducer_gost21354.omath.json"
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


def test_pep561_py_typed_and_openapi_spec_in_sync():
    assert (REPO_ROOT / "openmath" / "py.typed").is_file()

    spec_path = REPO_ROOT / "docs" / "OPENAPI.json"
    assert spec_path.is_file(), "Missing docs/OPENAPI.json"
    committed = json.loads(spec_path.read_text(encoding="utf-8"))
    live = app.openapi()

    assert committed["openapi"] == live["openapi"]
    assert set(committed["paths"].keys()) == set(live["paths"].keys())
    assert committed == live


def test_stress_benchmark_quick_smoke_and_performance_doc():
    perf_doc = REPO_ROOT / "docs" / "PERFORMANCE.md"
    assert perf_doc.is_file(), "Missing docs/PERFORMANCE.md"
    doc_txt = perf_doc.read_text(encoding="utf-8")
    assert "500" in doc_txt and "1000" in doc_txt and "POST /api/evaluate" in doc_txt

    rep = run_all_benchmarks(quick=True)
    assert rep["chains"][0]["error_count"] == 0
    assert rep["chains"][0]["ok_count"] >= 100
    assert rep["exports"]["pdf_kb"] > 1.0
    assert rep["exports"]["docx_kb"] > 1.0
    assert rep["concurrent_api"]["errors"] == 0

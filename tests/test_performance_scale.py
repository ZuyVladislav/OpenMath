"""Performance scale regression tests and strict checks for the new engineering examples."""

from __future__ import annotations

import math
import pathlib
import sys

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from openmath.batch import load_template
from openmath.engine.evaluator import evaluate_worksheet
from openmath.linter import lint_worksheet
from tools.perf_benchmark import run_perf_benchmark

EXAMPLES_DIR = _REPO_ROOT / "examples"


def test_new_engineering_examples_strict_lint_and_physics() -> None:
    # 1. Hydraulics (Darcy-Weisbach & Altshul)
    hyd_path = EXAMPLES_DIR / "hydraulics_darcy_weisbach.omath.json"
    rep_h = lint_worksheet(hyd_path, strict=True)
    assert rep_h.ok is True, f"Hydraulics lint issues: {[i.model_dump() for i in rep_h.issues]}"
    ws_h = evaluate_worksheet(load_template(hyd_path))
    by_h = {r.alias: r.result for r in ws_h.regions if r.alias and r.result}
    assert 2.4 < float(by_h["v_flow"].value) < 2.7
    assert float(by_h["Re_num"].value) > 3.0e5
    assert 18.0 < float(by_h["h_f"].value) < 23.0
    assert 10.0 < float(by_h["N_pump"].value) < 13.0
    plot_h = next(r for r in ws_h.regions if r.id == "plot_hf")
    assert plot_h.result is not None and plot_h.result.ok and plot_h.result.plot_svg

    # 2. Thermal Heat Exchanger (LMTD)
    th_path = EXAMPLES_DIR / "thermal_heat_exchanger.omath.json"
    rep_t = lint_worksheet(th_path, strict=True)
    assert rep_t.ok is True, f"Thermal lint issues: {[i.model_dump() for i in rep_t.issues]}"
    ws_t = evaluate_worksheet(load_template(th_path))
    by_t = {r.alias: r.result for r in ws_t.regions if r.alias and r.result}
    assert math.isclose(float(by_t["Q_th"].value), 351.624, rel_tol=1e-3)
    assert math.isclose(float(by_t["LMTD"].value), 21.6404, rel_tol=1e-3)
    assert float(by_t["n_tubes"].value) >= 90
    assert float(by_t["F_fact"].value) >= float(by_t["F_design"].value)

    # 3. Spur Gear Drive (GOST 21354)
    gear_path = EXAMPLES_DIR / "gear_drive_gost21354.omath.json"
    rep_g = lint_worksheet(gear_path, strict=True)
    assert rep_g.ok is True, f"Gear drive lint issues: {[i.model_dump() for i in rep_g.issues]}"
    ws_g = evaluate_worksheet(load_template(gear_path))
    by_g = {r.alias: r.result for r in ws_g.regions if r.alias and r.result}
    assert math.isclose(float(by_g["d_1"].value), 72.0, rel_tol=1e-6)
    assert math.isclose(float(by_g["d_2"].value), 252.0, rel_tol=1e-6)
    assert math.isclose(float(by_g["a_w"].value), 162.0, rel_tol=1e-6)
    assert 300.0 < float(by_g["sigma_H"].value) < 420.0
    assert float(by_g["k_H"].value) > 1.3


def test_performance_scale_250_formulas_25_variants_and_exports() -> None:
    metrics = run_perf_benchmark(n_formulas=250, n_variants=25)
    assert metrics["formulas_ok"] == 250
    assert metrics["variants_generated"] == 25
    assert metrics["export_pdf_bytes"] > 2000
    assert metrics["export_docx_bytes"] > 2000
    assert metrics["export_mcdx_bytes"] > 1000

    # Generous CI-safe regression thresholds (actual runs are typically 10x faster)
    assert metrics["eval_sec"] < 15.0, f"250-formula Pint eval too slow: {metrics['eval_sec']}s"
    assert metrics["batch_sec"] < 15.0, f"25-variant batch too slow: {metrics['batch_sec']}s"
    assert metrics["export_pdf_sec"] < 10.0, f"PDF export too slow: {metrics['export_pdf_sec']}s"
    assert metrics["export_docx_sec"] < 10.0, f"DOCX export too slow: {metrics['export_docx_sec']}s"
    assert metrics["export_mcdx_sec"] < 10.0, f"MCDX export too slow: {metrics['export_mcdx_sec']}s"

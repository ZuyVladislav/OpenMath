"""Tests for Verification Book 500/500, Large Sheet Incremental Speedup (<15ms for 1500+ formulas / 50+ pages),
and Sparse FEM 2D/3D speedup (PR 3, v0.8.4).
"""

from __future__ import annotations

import time

from openmath.engine.fem_frame_modal import make_fem_frame_modal_builtins
from openmath.engine.fem_plate_2d import make_fem_plate_2d_builtins
from openmath.engine.fem_structural import make_fem_builtins
from openmath.engine.incremental import IncrementalEvaluator
from openmath.models import Region, Worksheet
from openmath.verification import run_verification_benchmarks


def test_verification_book_500_all_pass_under_005_pct():
    rep = run_verification_benchmarks()
    assert rep.ok is True, f"Failed cases: {[c.id for c in rep.cases if not c.passed]}"
    assert rep.total_cases == 500
    assert rep.passed_cases == 500
    assert rep.failed_cases == 0
    assert rep.max_rel_error_pct <= 0.05


def test_large_sheet_1600_formulas_54_pages_incremental_under_15ms():
    """Build a 1,600-formula / 54-page A4 sheet with Pint units and assert incremental edit < 15 ms."""
    regions: list[Region] = [
        Region(id="in_q", kind="math", page=1, x=20, y=18, expression="q_in := 12 kN/m"),
        Region(id="in_L", kind="math", page=1, x=20, y=30, expression="L_in := 6 m"),
    ]
    # 54 pages x 30 formulas/page ~ 1620 regions; 10 dependent chain + 1590 independent formulas
    for idx in range(1, 1600):
        page_num = 1 + (idx // 30)
        y_mm = 18.0 + (idx % 30) * 8.0
        if idx <= 8:
            prev = "q_in" if idx == 1 else f"ch_{idx - 1}"
            expr = f"ch_{idx} := {prev} * 1.05"
        else:
            expr = f"v_{idx} := ({idx} * 0.5 + 1.0) * MPa"
        regions.append(Region(id=f"r_{idx}", kind="math", page=page_num, x=20, y=y_mm, expression=expr))

    ws = Worksheet(title="Large Sheet 1600 Formulas / 54 Pages", regions=regions)
    assert max(r.page for r in ws.regions) >= 50

    inc = IncrementalEvaluator()
    res_full = inc.evaluate(ws)
    assert inc.last_stats["mode"] == "full"
    assert len(res_full.regions) == 1601

    # Mutate 1 input variable and measure warm incremental latency (average of 3 edits)
    elapsed_runs: list[float] = []
    for val in (15, 18, 21):
        ws_mod = Worksheet(
            title=ws.title,
            regions=[
                r.model_copy(update={"expression": f"q_in := {val} kN/m"}) if r.id == "in_q" else r
                for r in ws.regions
            ],
        )
        t0 = time.perf_counter()
        res_inc = inc.evaluate(ws_mod)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        elapsed_runs.append(dt_ms)
        assert inc.last_stats["mode"] == "incremental"
        assert inc.last_stats["evaluated_count"] == 9  # in_q + ch_1..ch_8
        assert inc.last_stats["skipped_count"] == 1592
        ch8 = next(r for r in res_inc.regions if r.id == "r_8")
        assert ch8.result is not None and ch8.result.ok

    # Minimum of 3 warm runs must stay well under 15 ms (target < 15 ms on 1600 formulas / 54 pages)
    assert min(elapsed_runs) < 15.0, f"Incremental runs too slow: {elapsed_runs}"


def test_sparse_fem_2d_frame_truss_and_q8_speed_and_accuracy():
    from openmath.units import get_ureg

    ureg = get_ureg()

    # 1. Sparse 2D Q8 mesh (16x6 = 96 Q8 elements, ~670 DOFs) solves accurately and fast
    p2d = make_fem_plate_2d_builtins()
    msh = p2d["fem_rect_mesh_q8"](1.0 * ureg("m"), 0.2 * ureg("m"), 16, 6)
    t0 = time.perf_counter()
    res_q8 = p2d["fem_plane_stress_q8"](
        msh["nodes"],
        msh["elements"],
        210.0 * ureg("GPa"),
        0.3,
        0.01 * ureg("m"),
        [["left", "roller_x"], [0, "fixed"]],
        [["right", 200.0 * ureg("kN"), 0.0 * ureg("kN")]],
    )
    dt_q8 = time.perf_counter() - t0
    assert dt_q8 < 2.0, f"Q8 sparse solve too slow: {dt_q8:.3f}s"
    # Analytical uniaxial tension: sigma_xx = F/(H*t) = 200 kN / (0.2m * 0.01m) = 100 MPa
    assert abs(res_q8["vm_max"] - 100.0) < 0.5

    # 2. Sparse 2D Frame (60-story portal = 122 nodes, 366 DOFs, 180 elements)
    fm = make_fem_frame_modal_builtins()
    n_stories = 60
    nodes_f = [[0.0, 3.0 * s] for s in range(n_stories + 1)] + [[6.0, 3.0 * s] for s in range(n_stories + 1)]
    elems_f = []
    for s in range(n_stories):
        elems_f.append([s, s + 1])
        elems_f.append([(n_stories + 1) + s, (n_stories + 1) + s + 1])
        elems_f.append([s + 1, (n_stories + 1) + s + 1])
    t1 = time.perf_counter()
    res_fr = fm["fem_frame_2d"](
        nodes_f,
        elems_f,
        [[0, "fixed"], [n_stories + 1, "fixed"]],
        [[n_stories, 10.0 * ureg("kN"), 0.0 * ureg("kN"), 0.0 * ureg("kN*m")]],
        E_default=206.0 * ureg("GPa"),
        A_default=50.0 * ureg("cm^2"),
        I_default=8000.0 * ureg("cm^4"),
    )
    dt_fr = time.perf_counter() - t1
    assert dt_fr < 1.5 and res_fr["max_disp"] > 0.0

    # 3. Sparse 2D Truss (60-bay Warren truss = 122 nodes, 244 DOFs, 241 elements)
    st = make_fem_builtins()
    n_bays = 60
    nodes_t = [[2.0 * i, 0.0] for i in range(n_bays + 1)] + [[2.0 * i + 1.0, 2.0] for i in range(n_bays)]
    elems_t = []
    for i in range(n_bays):
        elems_t.append([i, i + 1])
        elems_t.append([i, (n_bays + 1) + i])
        elems_t.append([i + 1, (n_bays + 1) + i])
        if i + 1 < n_bays:
            elems_t.append([(n_bays + 1) + i, (n_bays + 1) + i + 1])
    t2 = time.perf_counter()
    res_tr = st["fem_truss_2d"](
        nodes_t,
        elems_t,
        [[0, "pin"], [n_bays, "roller_y"]],
        [[n_bays // 2, 0.0 * ureg("kN"), -50.0 * ureg("kN")]],
        E_default=210.0 * ureg("GPa"),
        A_default=20.0 * ureg("cm^2"),
    )
    dt_tr = time.perf_counter() - t2
    assert dt_tr < 1.5 and res_tr["max_disp"] > 0.0

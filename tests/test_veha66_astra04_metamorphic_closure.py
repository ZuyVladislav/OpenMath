"""Milestone OM-M66 — Metamorphic Closure Suite for OM-ASTRA-04 (all 9 V098-NEW-P0, 5 V098-NEW-P1,
V098-NEW-P2-01, and 16 PARTIAL findings).

Enforces metamorphic invariance across equivalent algebraic rewrites, shift/scale transformations,
Unicode identifier categories, backend parity (Rust vs SciPy / Rust vs Python), and all 3 interfaces
(Core, REST, MCP). Zero single-example patches.
"""

from __future__ import annotations

import io
import json
import math
import os
import pathlib
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient
from lxml import etree
import numpy as np
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.builtins_mathcad import make_mathcad_builtins
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import (
    _format_excel_value_python,
    evaluate_grid_excel_component,
    format_excel_value,
)
from openmath.engine.fem_rust import (
    fem_box_mesh_tet4,
    fem_rect_mesh_quad4,
    is_rust_fem_available,
    make_fem_rust_builtins,
)
from openmath.engine.iapws_if97 import props_si
from openmath.engine.incremental import IncrementalEvaluator
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.mcp_server import handle_jsonrpc_message, run_stdio_server
from openmath.models import Region, Worksheet
from openmath.sbom import generate_sbom, summarize_sbom
from openmath.server import create_app
from openmath.server_worker import WorkerConfig, WorkerTimeoutError
from openmath.units import get_ureg

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _math(rid: str, expr: str, y: float = 10.0, op: str = "define") -> Region:
    return Region(id=rid, kind="math", x=10.0, y=y, expression=expr, operator=op)


def _eval_3_interfaces(ws: Worksheet, target_idx: int = -1) -> tuple[bool, bool, bool]:
    """Return `(core_ok, rest_ok, mcp_ok)` for region `target_idx` across Core, REST, and MCP."""
    ev_core = evaluate_worksheet(ws)
    reg_c = ev_core.regions[target_idx]
    core_ok = bool(reg_c.result and reg_c.result.ok)

    with patch.dict(os.environ, {"OPENMATH_PROFILE": "desktop", "OPENMATH_ISOLATED_WORKER": "0"}, clear=False):
        app = create_app()
        client = TestClient(app)
        resp_rest = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
        assert resp_rest.status_code == 200
        rest_reg = resp_rest.json()["regions"][target_idx]
        rest_ok = bool((rest_reg.get("result") or {}).get("ok"))

        mcp_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "math_evaluate", "arguments": {"worksheet": ws.model_dump(mode="json")}},
        }
        mcp_resp = handle_jsonrpc_message(mcp_req)
        assert mcp_resp is not None and "result" in mcp_resp
        sc = mcp_resp["result"].get("structuredContent") or {}
        ws_mcp = sc.get("worksheet") or {}
        regs_mcp = ws_mcp.get("regions") or []
        mcp_ok = bool(regs_mcp and (regs_mcp[target_idx].get("result") or {}).get("ok"))
    return core_ok, rest_ok, mcp_ok


# ---------------------------------------------------------------------------
# 1. V098-NEW-P0-08, 09 & V098-NEW-P1-01..05 — Rust FEM modal condensation,
#    overflow-safe von Mises, finite validation & strict Python/Rust parity
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not is_rust_fem_available(), reason="openmath_fem native module required")
@pytest.mark.parametrize("nx,ny", [(1, 1), (2, 1), (4, 2), (6, 4), (14, 6)])
def test_v098_p0_08_fem_modal_guyan_schur_parity_all_mesh_sizes(nx: int, ny: int) -> None:
    """Small (n_free <= 48) and large (n_free > 48) meshes with rho=0 + added_masses MUST match SciPy 1-to-1."""
    mesh = fem_rect_mesh_quad4(2.0, 1.0, nx, ny)
    modal = make_fem_rust_builtins(0)["fem_modal"]
    tip_node = nx  # bottom-right corner
    r_rust = modal(
        mesh["nodes"],
        mesh["elements"],
        210e9,
        0.3,
        0.0,
        [["left", "fixed"]],
        n_modes=2,
        thickness=0.01,
        added_masses=[[tip_node, 50.0]],
        backend="rust_fem",
    )
    r_scipy = modal(
        mesh["nodes"],
        mesh["elements"],
        210e9,
        0.3,
        0.0,
        [["left", "fixed"]],
        n_modes=2,
        thickness=0.01,
        added_masses=[[tip_node, 50.0]],
        backend="scipy",
    )
    assert len(r_rust["freqs_hz"]) == 2
    assert r_rust["max_eigen_residual"] < 1e-11
    for f_r, f_s in zip(r_rust["freqs_hz"], r_scipy["freqs_hz"]):
        assert abs(f_r - f_s) / f_s < 1e-11
    if (nx, ny) == (1, 1):
        assert abs(r_rust["freqs_hz"][0] - 253.878478) < 1e-4
        assert abs(r_rust["freqs_hz"][1] - 669.225754) < 1e-4


@pytest.mark.skipif(not is_rust_fem_available(), reason="openmath_fem native module required")
@pytest.mark.parametrize("load_mag", [1e3, 1e100, 1e150, 1e155, 1e160])
def test_v098_p0_09_fem_scaled_von_mises_and_finiteness(load_mag: float) -> None:
    """Extreme finite loads MUST compute scaled von Mises without NaN->0.0 collapse."""
    import openmath_fem

    payload = {
        "element_type": "TRI3",
        "nodes": [[0, 0], [1, 0], [0, 1]],
        "elements": [[0, 1, 2]],
        "E": 210e9,
        "nu": 0.3,
        "thickness": 0.01,
        "fixed_dofs": [0, 1, 3],
        "loads": [0, 0, 0, 0, 0, load_mag],
    }
    res = json.loads(openmath_fem.solve_static_2d_json(json.dumps(payload)))
    expected_vm = load_mag / (0.5 * 0.01)  # uniaxial sigma_yy = F / (A_eff) = 200 * F
    assert math.isfinite(res["vm_max"]) and res["vm_max"] > 0.0
    assert abs(res["vm_max"] - expected_vm) / expected_vm < 1e-11
    assert all(math.isfinite(v) for v in res["elem_vm"])
    assert all(math.isfinite(v) for v in res["nodal_vm"])


@pytest.mark.skipif(not is_rust_fem_available(), reason="openmath_fem native module required")
def test_v098_p1_01_to_05_fem_input_validation_and_backend_parity() -> None:
    ureg = get_ureg()
    b = make_fem_rust_builtins(0)
    modal = b["fem_modal"]
    q4 = b["fem_plane_stress_quad4"]
    m = fem_rect_mesh_quad4(2.0, 1.0, 1, 1)

    # P1-01: dimensional Poisson ratio nu rejected
    for bad_nu in (0.3 * ureg.m, 0.3 * ureg.kg):
        with pytest.raises(ValueError, match="dimensionless"):
            q4(m["nodes"], m["elements"], 210e9, bad_nu, 0.01, [["left", "fixed"]], [[1, 1000, 0]])
        with pytest.raises(ValueError, match="dimensionless"):
            modal(m["nodes"], m["elements"], 210e9, bad_nu, 7850, [["left", "fixed"]], n_modes=2, thickness=0.01)

    # P1-02: unknown elasticity mode rejected (never silently coerced to plane_stress)
    for bad_mode in ("plain_strain", "plane_stres", "3d"):
        with pytest.raises(ValueError, match="Unknown elasticity mode"):
            modal(
                m["nodes"], m["elements"], 210e9, 0.3, 7850, [["left", "fixed"]],
                n_modes=2, thickness=0.01, mode=bad_mode,
            )

    # P1-03: NaN/Inf rejected in mesh generators
    for bad_dim in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError):
            fem_rect_mesh_quad4(bad_dim, 1.0, 1, 1)
        with pytest.raises(ValueError):
            fem_box_mesh_tet4(bad_dim, 1.0, 1.0, 1, 1, 1)

    # P1-04 & P1-05: identical rejection for rank(M) < n_modes, n_modes > 64, negative/fractional indices
    for bk in ("rust_fem", "scipy"):
        with pytest.raises(ValueError):
            modal(
                m["nodes"], m["elements"], 210e9, 0.3, 0.0, [["left", "fixed"]],
                n_modes=3, thickness=0.01, added_masses=[[1, 50.0]], backend=bk,
            )
        with pytest.raises(ValueError):
            modal(
                m["nodes"], m["elements"], 210e9, 0.3, 7850, [["left", "fixed"]],
                n_modes=65, thickness=0.01, backend=bk,
            )
        with pytest.raises(ValueError):
            modal(
                m["nodes"], m["elements"], 210e9, 0.3, 7850, [["left", "fixed"]],
                n_modes=2, thickness=0.01, added_masses=[[-1, 10.0]], backend=bk,
            )
        with pytest.raises(ValueError):
            modal(
                m["nodes"], m["elements"], 210e9, 0.3, 7850, [["left", "fixed"]],
                n_modes=2, thickness=0.01, added_masses=[[1.0000000005, 10.0]], backend=bk,
            )


# ---------------------------------------------------------------------------
# 2. V098-NEW-P0-01..05 & P0-01..04 — Poles, domain holes, user overrides,
#    complex rejection, scientific notation, shift/underflow/open-boundary
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "expr",
    [
        "root(1/(x-0.4), x, 0, 1)",
        "root(tan(x), x, 1, 2)",
        "root(1/(x-0.7)^3, x, 0, 1)",
        "root(sign(x-0.4), x, 0, 1)",
        "root((x-1)^2/(x-1), x, 0, 2)",
        "root((x-1/3)^2/(x-1/3), x, 0, 1)",
        "root(x + 1i, x, -2, 2)",
    ],
)
def test_v098_p0_01_02_04_root_rejects_poles_jumps_holes_and_complex(expr: str) -> None:
    ws = Worksheet(regions=[_math("r1", f"v := {expr}")])
    assert _eval_3_interfaces(ws, 0) == (False, False, False)


def test_v098_p0_03_user_definitions_override_builtins_in_solvers() -> None:
    cases = [
        (["sin(z) := z + 3", "x := 1"], "v := root(sin(x), x)", -3.0),
        (["Sin(z) := z + 3", "x := 1"], "v := root(Sin(x) - 1, x)", -2.0),
        (["pi := 3", "x := 1"], "v := root(x - pi, x)", 3.0),
        (["cos(z) := 2*z - 8", "x := 0"], "v := root(cos(x), x)", 4.0),
    ]
    for defs, query, expected in cases:
        regs = [_math(f"d{i}", expr, y=10.0 * (i + 1)) for i, expr in enumerate(defs)]
        regs.append(_math("q", query, y=100.0))
        ev = evaluate_worksheet(Worksheet(regions=regs))
        res = ev.regions[-1].result
        assert res is not None and res.ok
        assert abs(float(res.raw_value) - expected) < 1e-9


def test_v098_p0_04_small_imaginary_rejected_in_root2_and_find() -> None:
    ws_r2 = Worksheet(regions=[_math("g", "x := 1", y=10.0), _math("r", "root(x + 1e-16*1i, x)", y=30.0)])
    assert _eval_3_interfaces(ws_r2, -1) == (False, False, False)

    ws_find = Worksheet(
        regions=[
            Region(id="sb", kind="solve", solve_mode="find", targets=["x"], guesses={"x": "0"}, constraints=["x + 1e-16*1i = 0"])
        ]
    )
    assert _eval_3_interfaces(ws_find, 0) == (False, False, False)


def test_v098_p0_05_scientific_notation_never_splits_into_variable() -> None:
    ws = Worksheet(
        regions=[
            _math("d1", "e25 := 0.5", y=10.0),
            _math("d2", "E12 := 0.25", y=25.0),
            _math("u1", "util := 1e25", y=40.0),
            _math("u2", "v2 := 2.5E12", y=55.0),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert abs(float(ev.regions[2].result.raw_value) - 1e25) / 1e25 < 1e-12
    assert abs(float(ev.regions[3].result.raw_value) - 2.5e12) / 2.5e12 < 1e-12
    chk = extract_design_checks(ev)
    assert chk.checks[0].status == "FAIL"
    assert not audit_worksheet(ev).ok


@pytest.mark.parametrize(
    "constraint,guess",
    [
        ("10^25 + round(x)^2 + 1 = 10^25", "0"),
        ("10^25 + mod(x, 2)^2 + 1 = 10^25", "0"),
        ("10^25 + mean(x, 1)^2 + 1 = 10^25", "0"),
        ("10^25 + sinc(x)^2 + 1 = 10^25", "0"),
        ("10^25 + x^2 + 1 + 0*round(x) = 10^25", "0"),
        ("10^25 + x^2 + sech(1000) = 10^25", "0"),
        ("exp(-x) = 0", "1000"),
    ],
)
def test_p0_01_find_metamorphic_shifts_and_underflow_rejected(constraint: str, guess: str) -> None:
    ws = Worksheet(
        regions=[
            Region(id="sb", kind="solve", solve_mode="find", targets=["x"], guesses={"x": guess}, constraints=[constraint])
        ]
    )
    assert _eval_3_interfaces(ws, 0) == (False, False, False)


@pytest.mark.parametrize("guess", ["3", "1", "0"])
@pytest.mark.parametrize("eps_c", ["1e-90", "1e-150", "1e-40"])
def test_p0_02_positive_vertex_never_accepted_as_root(guess: str, eps_c: str) -> None:
    ws = Worksheet(regions=[_math("g", f"x := {guess}", y=10.0), _math("r", f"root(x^2 + {eps_c}, x)", y=30.0)])
    assert _eval_3_interfaces(ws, -1) == (False, False, False)


@pytest.mark.parametrize(
    "constraints,objective,mode",
    [
        (["x^3 > 0"], "x", "minimize"),
        (["x^2 > 0"], "x^2", "minimize"),
        (["x^5 > 0"], "x", "minimize"),
        (["(1 - x)^3 > 0"], "x", "maximize"),
    ],
)
def test_p0_03_equivalent_open_constraints_rejected(constraints: list[str], objective: str, mode: str) -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="sb",
                kind="solve",
                solve_mode=mode,
                targets=["x"],
                guesses={"x": "0.5"},
                constraints=constraints,
                objective=objective,
            )
        ]
    )
    assert _eval_3_interfaces(ws, 0) == (False, False, False)


@pytest.mark.parametrize(
    "objective",
    [
        "10^25 + 1e-25*(x + 0*round(x))",
        "10^15 + 1e-12*mean(x, x)",
        "10^25 + 1e-20*(x + 0*mod(x, 2))",
    ],
)
def test_p0_04_shifted_unbounded_optimization_rejected(objective: str) -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="sb",
                kind="solve",
                solve_mode="maximize",
                targets=["x"],
                guesses={"x": "0"},
                constraints=[],
                objective=objective,
            )
        ]
    )
    assert _eval_3_interfaces(ws, 0) == (False, False, False)


# ---------------------------------------------------------------------------
# 3. P0-05, P0-07, P0-08, P0-09, P0-10, P0-11
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "phrase",
    [
        "Вероятно прочность обеспечена",
        "Предположительно годен",
        "Возможно условие выполнено",
        "Скорее всего прочность обеспечена",
        "По-видимому годен",
        "Условно годен",
        "В целом прочность обеспечена",
        "Probably safe",
        "Possibly safe",
        "Likely valid",
        "Maybe ok",
        "Presumably safe",
        "Appears safe",
        "Seems valid",
    ],
)
@pytest.mark.parametrize("op", ["define", "define_eval"])
def test_p0_05_hedged_or_modal_verdicts_never_pass(phrase: str, op: str) -> None:
    ws = evaluate_worksheet(Worksheet(regions=[_math("v", f'verdict := "{phrase}"', op=op)]))
    chk = extract_design_checks(ws)
    assert chk.checks and chk.checks[0].status != "PASS"
    assert not audit_worksheet(ws).ok


@pytest.mark.parametrize("sym", ["a\u05b0", "a\u093e", "a\u203fb", "z\u0331", "a\u0301"])
def test_p0_07_unicode_mn_mc_pc_incremental_matches_full(sym: str) -> None:
    inc = IncrementalEvaluator()
    ws1 = Worksheet(regions=[_math("r1", f"{sym} := 5", y=10.0), _math("r2", f"util := {sym}/10", y=40.0)])
    ev_i1 = inc.evaluate(ws1)
    ev_f1 = evaluate_worksheet(ws1)
    assert ev_i1.regions[1].result.ok and ev_f1.regions[1].result.ok
    assert abs(float(ev_i1.regions[1].result.raw_value) - 0.5) < 1e-12

    ws2 = Worksheet(regions=[_math("r1", f"{sym} := 15", y=10.0), _math("r2", f"util := {sym}/10", y=40.0)])
    ev_i2 = inc.evaluate(ws2)
    ev_f2 = evaluate_worksheet(ws2)
    assert ev_i2.regions[1].result.ok and ev_f2.regions[1].result.ok
    assert abs(float(ev_i2.regions[1].result.raw_value) - 1.5) < 1e-12
    assert extract_design_checks(ev_i2, auto_evaluate=False).checks[0].status == "FAIL"
    assert extract_design_checks(ev_i2, auto_evaluate=True).checks[0].status == "FAIL"


@pytest.mark.parametrize("t_k", [623.149999, 623.15, 623.150001, 623.151, 623.16, 630.0, 646.5])
@pytest.mark.parametrize("q_val", [0.0, 1.0])
def test_p0_08_if97_saturation_boundary_consistency_around_623_15k(t_k: float, q_val: float) -> None:
    rho = props_si("D", "T", t_k, "Q", q_val, "Water")
    for prop in ("P", "C", "H", "S"):
        v_tq = props_si(prop, "T", t_k, "Q", q_val, "Water")
        v_td = props_si(prop, "T", t_k, "D", rho, "Water")
        assert abs(v_tq - v_td) / max(abs(v_tq), 1e-30) < 1e-12


@pytest.mark.parametrize(
    "ode_eq",
    [
        "(y'(t)-1.00001)^2 + 1e-8 + 10000 + 0*round(t) = 10000",
        "(y'(t)-1.00001)^2 + 1e-8 + 10000 + mean(t,t) = 10000 + t",
        "(y'(t)-1.00001)^2 + 1e-8 + 10^16 + 0*mod(t, 1) = 10^16",
    ],
)
def test_p0_09_infeasible_shifted_ode_rejected(ode_eq: str) -> None:
    ws = Worksheet(
        regions=[
            Region(id="sb", kind="solve", solve_mode="odesolve", targets=["y(t)", "1"], constraints=[ode_eq, "y(0) = 0"])
        ]
    )
    ev = evaluate_worksheet(ws)
    assert not ev.regions[0].result.ok


@pytest.mark.parametrize(
    "cond",
    [
        "(t-0.4123456)^2 < 1e-12",
        "abs(t-0.4123456) < 1e-6",
        "(t-0.4123456)^4 < 1e-24",
        "(t-0.4123446)*(t-0.4123466) < 0",
    ],
)
def test_p0_10_odesolve_metamorphic_narrow_step_invariance(cond: str) -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="sb",
                kind="solve",
                solve_mode="odesolve",
                targets=["y(t)", "1"],
                constraints=[f"y'(t) = if_cond({cond}, 500000, 0)", "y(0) = 0"],
            ),
            _math("v", "y(1)", y=60.0),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.raw_value) - 1.0) < 1e-5


@pytest.mark.parametrize("n", [17, 32, 64])
def test_p0_11_inconsistent_lsolve_beyond_16_rejected(n: int) -> None:
    lsolve = make_mathcad_builtins(0)["lsolve"]
    a_mat = np.zeros((n, n), dtype=float)
    for i in range(n - 1):
        a_mat[i, i] = 1.0
    a_mat[n - 1, n - 2] = 1.0
    for b_rhs in (
        np.array([[1e14]] + [[0.0]] * (n - 2) + [[1.0]], dtype=float),
        np.array([[1e14 * 1j]] + [[0.0]] * (n - 2) + [[1j]], dtype=complex),
    ):
        with pytest.raises((np.linalg.LinAlgError, ValueError)):
            lsolve(a_mat, b_rhs)


# ---------------------------------------------------------------------------
# 4. V098-NEW-P0-06, 07, P0-13, P1-02, P1-03, V098-NEW-P2-01 — Excel parity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bk", ["rust_ironcalc", "python"])
def test_excel_spill_circ_ifna_limits_and_scc_parity(bk: str) -> None:
    from openmath.engine.excel_component import is_rust_excel_available

    if bk == "rust_ironcalc" and not is_rust_excel_available():
        if os.environ.get("OPENMATH_REQUIRE_RUST_EXCEL", "").strip().lower() in ("1", "true", "yes"):
            pytest.fail("OPENMATH_REQUIRE_RUST_EXCEL=1 but openmath_excel is not installed")
        pytest.skip("openmath_excel extension not installed in this environment")
    # V098-NEW-P0-06: dependent cell reads spilled SEQUENCE value
    r_sp = evaluate_grid_excel_component(
        [["=B2", "=SEQUENCE(2,2)"]], outputs=[{"name": "coeff", "cell": "A1"}], backend=bk
    )
    assert not r_sp["errors"] and r_sp["outputs"]["coeff"] == 3

    # V098-NEW-P0-07: IFERROR never hides #CIRC!
    r_circ = evaluate_grid_excel_component(
        [["=IFERROR(A1, 0.5)"]], outputs=[{"name": "coeff", "cell": "A1"}], backend=bk
    )
    assert r_circ["circular_cells"] == 1 and r_circ["errors"] and "coeff" not in r_circ["outputs"]

    # P0-13: plain string "#N/A" is NOT an Excel #N/A error
    r_str = evaluate_grid_excel_component(
        [['=IFNA("#N/A", 0.5)']], outputs=[{"name": "coeff", "cell": "A1"}], backend=bk
    )
    assert not r_str["errors"] and r_str["outputs"]["coeff"] == "#N/A"

    # P1-03: unified limits (tokens, eval_depth, UTF-8 len, output range, IFERROR never hides limits)
    for rows, outs, lims in [
        ([["=1+2+3"]], [{"name": "x", "cell": "A1"}], {"max_formula_tokens": 3}),
        ([["=B1", "=C1", 1]], [{"name": "x", "cell": "A1"}], {"max_eval_depth": 1}),
        ([["=СУММ(1;2)"]], [{"name": "x", "cell": "A1"}], {"max_formula_len": 10}),
        ([[1, 2, 3]], [{"name": "x", "cell": "A1:C1"}], {"max_range_cells": 2}),
        ([["=IFERROR(SUM(A2:A6), 0.5)"], [1], [2], [3], [4], [5]], [{"name": "x", "cell": "A1"}], {"max_range_cells": 2}),
    ]:
        r_lim = evaluate_grid_excel_component(rows, outputs=outs, backend=bk, limits=lims)
        assert r_lim["errors"], f"{bk} failed to enforce limit {lims}"

    # V098-NEW-P2-01: circular_cells counts ONLY true SCC cycle cells (not dependent C1=A1+1)
    r_scc2 = evaluate_grid_excel_component([["=B1", "=A1", "=A1+1"]], backend=bk)
    assert r_scc2["circular_cells"] == 2
    r_scc3 = evaluate_grid_excel_component([["=B1", "=C1", "=A1", "=A1+5"]], backend=bk)
    assert r_scc3["circular_cells"] == 3


@pytest.mark.parametrize(
    "val,fmt,expected",
    [
        (2.5, "0", "3"),
        (12.34, '0.0" kN"', "12.3 kN"),
        (0.5, "hh:mm:ss", "12:00:00"),
        (1e-9, "0.00E+00", "1.00E-09"),
        (0.125, "0.00%", "12.50%"),
        (60, "yyyy-mm-dd", "1900-02-29"),
    ],
)
def test_p1_02_excel_number_format_parity(val: float, fmt: str, expected: str) -> None:
    assert format_excel_value(val, fmt)["text"] == expected
    assert _format_excel_value_python(val, fmt)["text"] == expected


# ---------------------------------------------------------------------------
# 5. P1-04, P1-06, P1-07 — Server stdio+deadline, DOCX GOST geometry, SBOM
# ---------------------------------------------------------------------------


def test_p1_04_stdio_mcp_isolation_and_semaphore_deadline() -> None:
    class _SpyPool:
        def __init__(self) -> None:
            self.config = WorkerConfig(timeout_sec=0.2)
            self.eval_calls = 0
            self.sym_calls = 0

        def evaluate(self, ws: Worksheet, sandbox_root=None, timeout_sec=None) -> Worksheet:
            self.eval_calls += 1
            return ws

        def evaluate_symbolic(self, args: dict, sandbox_root=None, timeout_sec=None) -> dict:
            self.sym_calls += 1
            return {"ok": True, "result": "(x - 3)*(x + 3)"}

    spy = _SpyPool()
    ws_d = Worksheet(regions=[_math("r1", "6*7")]).model_dump(mode="json")
    msgs = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "math_evaluate", "arguments": {"worksheet": ws_d}}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "math_symbolic", "arguments": {"expression": "x^2-9", "modifiers": ["factor"]}}}),
        ]
    ) + "\n"
    out_buf = io.StringIO()
    with patch.dict(os.environ, {"OPENMATH_PROFILE": "server"}, clear=False):
        with patch.object(sys, "stdin", io.StringIO(msgs)), patch.object(sys, "stdout", out_buf):
            run_stdio_server(worker_pool=spy)
    assert spy.eval_calls == 1 and spy.sym_calls == 1

    # End-to-end deadline covers semaphore wait + worker execution
    class _BusyPool:
        def __init__(self) -> None:
            self.config = WorkerConfig(timeout_sec=0.2)

        def evaluate(self, ws: Worksheet, sandbox_root=None, timeout_sec=None) -> Worksheet:
            from openmath.server_worker import get_active_request_deadline

            dl = get_active_request_deadline()
            rem = (dl - time.monotonic()) if dl is not None else 0.2
            if rem > 0:
                time.sleep(rem)
            raise WorkerTimeoutError("worker busy")

    with patch.dict(
        os.environ,
        {
            "OPENMATH_PROFILE": "server",
            "OPENMATH_API_TOKEN": "tok-m66",
            "OPENMATH_MAX_CONCURRENT_EVALS": "1",
            "OPENMATH_EVAL_TIMEOUT_SEC": "0.2",
        },
        clear=False,
    ):
        app = create_app()
        app.state.worker_pool_holder["pool"] = _BusyPool()
        client = TestClient(app)
        times_s: list[float] = []
        codes: list[int] = []

        def _req() -> None:
            t0 = time.monotonic()
            r = client.post("/api/evaluate", json=ws_d, headers={"X-OpenMath-Token": "tok-m66"})
            times_s.append(time.monotonic() - t0)
            codes.append(r.status_code)

        t1 = threading.Thread(target=_req)
        t2 = threading.Thread(target=_req)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert codes == [504, 504]
        assert max(times_s) < 0.38


def test_p1_06_docx_gost_2104_exact_frame_and_stamp_geometry() -> None:
    ws = Worksheet(title="Расчет балки ГОСТ", author="Петров П.П.", regions=[_math("r1", "M := 120")])
    ws.page_settings.gost_frame = True
    ws.page_settings.gost_stamp.document_code = "ОМ-066-КМ"
    ws = evaluate_worksheet(ws)
    with tempfile.TemporaryDirectory() as td:
        p = pathlib.Path(td) / "gost.docx"
        export_docx(ws, p)
        aud = validate_docx_ooxml(p)
        assert aud["ok"] and aud["word365_compatible"] and aud["shading_count"] == 0
        with zipfile.ZipFile(p) as zf:
            w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            doc = etree.fromstring(zf.read("word/document.xml"))
            ftr1 = etree.fromstring(zf.read("word/footer1.xml"))
            ftr2 = etree.fromstring(zf.read("word/footer2.xml"))
            pgmar = doc.find(f".//{w_ns}pgMar")
            pgb = doc.find(f".//{w_ns}pgBorders")
            assert pgb is not None and pgb.get(f"{w_ns}offsetFrom") == "text"
            left_mm = (int(pgmar.get(f"{w_ns}left")) - int(pgb.find(f"{w_ns}left").get(f"{w_ns}space")) * 20) / 56.692913
            right_mm = (int(pgmar.get(f"{w_ns}right")) - int(pgb.find(f"{w_ns}right").get(f"{w_ns}space")) * 20) / 56.692913
            assert abs(left_mm - 20.0) < 0.25 and abs(right_mm - 5.0) < 0.25
            assert pgb.find(f"{w_ns}left").get(f"{w_ns}sz") == "16"
            h_f2 = sum(int(h.get(f"{w_ns}val")) for h in ftr2.findall(f".//{w_ns}trHeight")) / 56.692913
            h_f2a = sum(int(h.get(f"{w_ns}val")) for h in ftr1.findall(f"{w_ns}trHeight") or ftr1.findall(f".//{w_ns}trHeight")) / 56.692913
            assert len(ftr2.findall(f".//{w_ns}tr")) == 11 and abs(h_f2 - 55.0) < 0.25
            assert len(ftr1.findall(f".//{w_ns}tr")) == 3 and abs(h_f2a - 15.0) < 0.25


def test_p1_07_sbom_includes_desktop_cargo_hashes_and_dependencies() -> None:
    sbom = generate_sbom(REPO_ROOT, include_dev=False)
    assert sbom["bomFormat"] == "CycloneDX" and sbom["specVersion"] == "1.5"
    names = {c["name"] for c in sbom["components"]}
    assert "tauri" in names and "wry" in names
    assert sbom.get("dependencies") and len(sbom["dependencies"]) > 50
    hashed = [c for c in sbom["components"] if c.get("hashes")]
    assert len(hashed) > 300
    summary = summarize_sbom(sbom)
    assert summary["copyleft_in_source_deps"] == []

"""Milestone OM-M60 (v0.9.8) — Mathematical Invariance & Strict GO Regression Suite.

Covers all 13 NEW-P0 + 7 NEW-P1 + NEW-P2-01 findings with generalized shifts (10^6..10^20),
objective scales (1e-30..1e30), all 3 interfaces (Core, REST, MCP), real child-worker
timeout/crash recovery, Controls A->B->A race immunity, repeatable DOCX GOST 2.104 frames,
Dockerfile Rust MSRV >= 1.89 compliance, and full transitive CycloneDX 1.5 SBOM.
"""

from __future__ import annotations

import json
import math
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import _evaluate_worksheet_impl, evaluate_worksheet
from openmath.engine.excel_component import (
    _format_excel_value_python,
    evaluate_grid_excel_component,
    evaluate_workbook_excel,
    format_excel_value,
    get_excel_backend_info,
)
from openmath.engine.iapws_if97 import props_si
from openmath.engine.incremental import IncrementalEvaluator
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.mcp_server import create_http_mcp_app, handle_jsonrpc_message
from openmath.models import Region, Worksheet
from openmath.sbom import generate_sbom, summarize_sbom
from openmath.server import create_app
from openmath.server_worker import (
    IsolatedEvalWorker,
    IsolatedEvalWorkerPool,
    WorkerConfig,
    WorkerCrashError,
    WorkerTimeoutError,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _math(rid: str, expr: str, y: float = 10.0, op: str = "define") -> Region:
    return Region(id=rid, kind="math", x=10.0, y=y, expression=expr, operator=op)


def _eval_via_all_3_interfaces(ws: Worksheet) -> tuple[bool, bool, bool]:
    """Return `(core_ok, rest_ok, mcp_ok)` for the first region of `ws` across Core, REST, and MCP."""
    ev_core = evaluate_worksheet(ws)
    core_ok = bool(ev_core.regions[0].result and ev_core.regions[0].result.ok)

    with patch.dict(os.environ, {"OPENMATH_PROFILE": "desktop", "OPENMATH_ISOLATED_WORKER": "0"}, clear=False):
        app = create_app()
        client = TestClient(app)
        resp_rest = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
        assert resp_rest.status_code == 200
        rest_ok = bool(resp_rest.json()["regions"][0]["result"]["ok"])

        rpc = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "math_evaluate", "arguments": {"worksheet": ws.model_dump(mode="json")}},
            }
        )
        assert rpc is not None and "result" in rpc
        sc = rpc["result"]["structuredContent"]
        mcp_ok = bool(sc.get("ok") and not sc.get("errors"))
    return core_ok, rest_ok, mcp_ok


# ---------------------------------------------------------------------------
# NEW-P0-01: Find & equation/inequality systems invariant under 10^k constant shifts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("exp_k", [6, 12, 15, 18, 20])
def test_p0_01_find_shift_invariance_infeasible_and_solvable(exp_k: int) -> None:
    # Infeasible quadratic shifted by 10^k -> MUST fail across Core, REST, and MCP
    ws_eq = Worksheet(
        regions=[
            Region(
                id="s1",
                kind="solve",
                solve_mode="find",
                targets=["x"],
                guesses={"x": "0"},
                constraints=[f"10^{exp_k} + x^2 + 0.0005 = 10^{exp_k}"],
            )
        ]
    )
    c_ok, r_ok, m_ok = _eval_via_all_3_interfaces(ws_eq)
    assert (c_ok, r_ok, m_ok) == (False, False, False)

    # Contradictory inequalities shifted by 10^k -> MUST fail across Core, REST, and MCP
    ws_ineq = Worksheet(
        regions=[
            Region(
                id="s2",
                kind="solve",
                solve_mode="find",
                targets=["x"],
                guesses={"x": "1.5"},
                constraints=[f"10^{exp_k} + x >= 10^{exp_k} + 2", f"10^{exp_k} + x <= 10^{exp_k} + 1"],
            )
        ]
    )
    c2, r2, m2 = _eval_via_all_3_interfaces(ws_ineq)
    assert (c2, r2, m2) == (False, False, False)

    # Solvable shifted equation -> MUST find exact root x = 2.0 even at 10^20 shift!
    ws_ok = Worksheet(
        regions=[
            Region(
                id="s3",
                kind="solve",
                solve_mode="find",
                targets=["x"],
                guesses={"x": "1"},
                constraints=[f"10^{exp_k} + x^2 - 4 = 10^{exp_k}"],
            )
        ]
    )
    ev_ok = evaluate_worksheet(ws_ok)
    assert ev_ok.regions[0].result and ev_ok.regions[0].result.ok
    assert abs(float(ev_ok.regions[0].result.solved_variables["x"]["value"]) - 2.0) < 1e-6


# ---------------------------------------------------------------------------
# NEW-P0-02: root() rejects float64 underflow & cancellation while preserving genuine roots
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("guess_expr", "root_expr"),
    [
        ("x := 1000", "root(exp(-x), x)"),
        ("x := 2000", "root(exp(-x^2), x)"),
        ("x := 0", "root((10^16 + x^2 + 1) - 10^16, x)"),
        ("x := 0", "root((10^20 + x^2 + 0.01) - 10^20, x)"),
        ("x := 0", "root(exp(-x - 800), x)"),
    ],
)
def test_p0_02_root_rejects_underflow_and_cancellation(guess_expr: str, root_expr: str) -> None:
    ws = evaluate_worksheet(Worksheet(regions=[_math("g", guess_expr, y=10), _math("r", root_expr, y=25, op="eval")]))
    assert ws.regions[1].result is not None and not ws.regions[1].result.ok


@pytest.mark.parametrize(
    ("guess_expr", "root_expr", "expected"),
    [
        ("x := 1.5", "root((x - 2)^2, x)", 2.0),
        ("x := 1.0", "root((x - sqrt(2))^2, x)", math.sqrt(2.0)),
        ("x := 1.0", "root((10^16 + x^2 - 4) - 10^16, x)", 2.0),
        ("x := 0.5", "root(sin(x) - 0.5, x)", math.pi / 6.0),
    ],
)
def test_p0_02_root_preserves_genuine_and_multiple_roots(guess_expr: str, root_expr: str, expected: float) -> None:
    ws = evaluate_worksheet(Worksheet(regions=[_math("g", guess_expr, y=10), _math("r", root_expr, y=25, op="eval")]))
    assert ws.regions[1].result is not None and ws.regions[1].result.ok
    assert abs(float(ws.regions[1].result.value) - expected) < 1e-4


# ---------------------------------------------------------------------------
# NEW-P0-03: Strict open-boundary inequalities (< / >) never attain boundary optima
# ---------------------------------------------------------------------------


def test_p0_03_strict_open_boundary_rejected_non_strict_accepted() -> None:
    ws_min_strict = Worksheet(
        regions=[
            Region(
                id="s",
                kind="solve",
                solve_mode="minimize",
                objective="x",
                targets=["x"],
                guesses={"x": "1"},
                constraints=["x > 0"],
            )
        ]
    )
    assert _eval_via_all_3_interfaces(ws_min_strict) == (False, False, False)

    ws_max_strict = Worksheet(
        regions=[
            Region(
                id="s",
                kind="solve",
                solve_mode="maximize",
                objective="x",
                targets=["x"],
                guesses={"x": "0"},
                constraints=["x < 1"],
            )
        ]
    )
    assert _eval_via_all_3_interfaces(ws_max_strict) == (False, False, False)

    # Non-strict closed boundary x >= 0 attains exact minimum 0
    ws_min_closed = evaluate_worksheet(
        Worksheet(
            regions=[
                Region(
                    id="s",
                    kind="solve",
                    solve_mode="minimize",
                    objective="x",
                    targets=["x"],
                    guesses={"x": "1"},
                    constraints=["x >= 0"],
                )
            ]
        )
    )
    assert ws_min_closed.regions[0].result and ws_min_closed.regions[0].result.ok
    assert abs(float(ws_min_closed.regions[0].result.solved_variables["x"]["value"])) < 1e-9


# ---------------------------------------------------------------------------
# NEW-P0-04: Scale-invariant unbounded optimization detection (1e-30..1e30)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "objective", "constraints"),
    [
        ("maximize", "1e-12*x", []),
        ("maximize", "1e-20*x", ["x >= 0"]),
        ("maximize", "1e-30*x", ["x >= 0"]),
        ("minimize", "1e-12*x", []),
        ("maximize", "-1e-15*x", []),
        ("maximize", "10^15 + 1e-12*x", ["x >= 0"]),
        ("minimize", "-1e-20*x^2", []),
    ],
)
def test_p0_04_scaled_unbounded_optimization_rejected(mode: str, objective: str, constraints: list[str]) -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="opt",
                kind="solve",
                solve_mode=mode,
                objective=objective,
                targets=["x"],
                guesses={"x": "0"},
                constraints=constraints,
            )
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result is not None and not ev.regions[0].result.ok


def test_p0_04_scaled_bounded_quadratic_still_converges() -> None:
    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                Region(
                    id="opt",
                    kind="solve",
                    solve_mode="minimize",
                    objective="1e-20*(x - 3)^2",
                    targets=["x"],
                    guesses={"x": "0"},
                    constraints=[],
                )
            ]
        )
    )
    assert ws.regions[0].result and ws.regions[0].result.ok
    assert abs(float(ws.regions[0].result.solved_variables["x"]["value"]) - 3.0) < 1e-4


# ---------------------------------------------------------------------------
# NEW-P0-05: Strict fail-closed normative verdict classification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "phrase",
    [
        "Прочность обеспечена только на 70%",
        "Условие выполнено частично",
        "Исходные данные",
        "Прочность обеспечена для 2 из 3 узлов",
        "Условие выполнено для одного из двух случаев",
        "Прочность обеспечена, кроме опоры",
        "Прочность обеспечена при условии усиления",
        "Прочность обеспечена, но требуется контроль",
        "Прочность обеспечена за вычетом верхнего пояса",
        "Strength satisfied except for support B",
        "Condition met for 2 of 3 load cases",
        "Passed provided stiffeners are added",
    ],
)
@pytest.mark.parametrize("op", ["define", "define_eval"])
def test_p0_05_partial_and_conditional_verdicts_never_pass(phrase: str, op: str) -> None:
    ws = Worksheet(regions=[_math("v", f'verdict := "{phrase}"', op=op)])
    chk = extract_design_checks(ws)
    assert len(chk.checks) == 1
    assert chk.checks[0].status != "PASS"
    assert not chk.ok
    assert not audit_worksheet(ws).ok


# ---------------------------------------------------------------------------
# NEW-P0-06: Preserve tiny non-zero imaginary parts (1e-16*1i) through checks & audit
# ---------------------------------------------------------------------------


def test_p0_06_small_complex_component_preserved_and_blocks_normative_pass() -> None:
    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                _math("r1", "util := 0.9 + 1e-16*1i", y=10, op="define_eval"),
                _math("r2", "Im(util)", y=25, op="eval"),
                _math("r3", "Im(util)*10^16", y=40, op="eval"),
            ]
        )
    )
    rv = ws.regions[0].result.raw_value
    assert isinstance(rv, dict) and abs(float(rv["real"]) - 0.9) < 1e-15 and abs(float(rv["imag"]) - 1e-16) < 1e-25
    assert abs(float(ws.regions[1].result.value) - 1e-16) < 1e-25
    assert abs(float(ws.regions[2].result.value) - 1.0) < 1e-9

    chk = extract_design_checks(ws, auto_evaluate=False)
    assert chk.checks[0].status == "ERROR"
    assert not chk.ok
    assert not audit_worksheet(ws).ok


# ---------------------------------------------------------------------------
# NEW-P0-07: Unified Unicode identifier canonicalization in incremental evaluator
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sym_def", "sym_ref"),
    [
        ("μ", "µ"),
        ("φ", "ϕ"),
        ("π", "ϖ"),
        ("K", "K"),
        ("x", "ｘ"),
    ],
)
def test_p0_07_incremental_cache_matches_full_for_unicode_equivalents(sym_def: str, sym_ref: str) -> None:
    inc = IncrementalEvaluator()
    ws1 = Worksheet(
        regions=[
            _math("r1", f"{sym_def} := 5", y=10, op="define"),
            _math("r2", f"util := {sym_ref}/10", y=25, op="define_eval"),
        ]
    )
    ev1 = inc.evaluate(ws1)
    assert abs(float(ev1.regions[1].result.value) - 0.5) < 1e-12
    assert extract_design_checks(ev1, auto_evaluate=False).ok

    ws2 = Worksheet(
        regions=[
            _math("r1", f"{sym_def} := 15", y=10, op="define"),
            _math("r2", f"util := {sym_ref}/10", y=25, op="define_eval"),
        ]
    )
    ev2_inc = inc.evaluate(ws2)
    ev2_full = evaluate_worksheet(ws2)
    assert abs(float(ev2_inc.regions[1].result.value) - 1.5) < 1e-12
    assert abs(float(ev2_inc.regions[1].result.value) - float(ev2_full.regions[1].result.value)) < 1e-12
    assert not extract_design_checks(ev2_inc, auto_evaluate=False).ok


# ---------------------------------------------------------------------------
# NEW-P0-08: IAPWS-IF97 phase branch preservation on saturation line
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("T_K", [273.15, 300.0, 373.15, 400.0, 500.0, 600.0, 623.15, 635.0])
def test_p0_08_if97_saturation_vapor_and_liquid_roundtrip_consistency(T_K: float) -> None:
    rho_v = props_si("D", "T", T_K, "Q", 1, "Water")
    rho_v_rt = props_si("D", "T", T_K, "D", rho_v, "Water")
    assert rho_v_rt == pytest.approx(rho_v, rel=1e-7)

    cp_q1 = props_si("C", "T", T_K, "Q", 1, "Water")
    cp_td_v = props_si("C", "T", T_K, "D", rho_v, "Water")
    assert cp_td_v == pytest.approx(cp_q1, rel=1e-6)

    rho_l = props_si("D", "T", T_K, "Q", 0, "Water")
    rho_l_rt = props_si("D", "T", T_K, "D", rho_l, "Water")
    assert rho_l_rt == pytest.approx(rho_l, rel=1e-7)

    cp_q0 = props_si("C", "T", T_K, "Q", 0, "Water")
    cp_td_l = props_si("C", "T", T_K, "D", rho_l, "Water")
    assert cp_td_l == pytest.approx(cp_q0, rel=1e-6)


# ---------------------------------------------------------------------------
# NEW-P0-09 & NEW-P0-10: Odesolve shift invariance & localized impulse resolution
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("shift", ["10000", "10^10", "10^15"])
def test_p0_09_odesolve_rejects_shifted_impossible_nonlinear_ode(shift: str) -> None:
    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                Region(
                    id="ode",
                    kind="solve",
                    solve_mode="odesolve",
                    targets=["y(t)", "1"],
                    constraints=[f"(diff(y(t), t) - 1.00001)^2 + 1e-8 + {shift} = {shift}", "y(0) = 0"],
                )
            ]
        )
    )
    assert ws.regions[0].result is not None and not ws.regions[0].result.ok


@pytest.mark.parametrize(("center", "width_inv"), [(0.42, 10000), (0.73, 5000)])
def test_p0_10_odesolve_resolves_localized_gaussian_impulse(center: float, width_inv: int) -> None:
    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                Region(
                    id="ode",
                    kind="solve",
                    y=10.0,
                    solve_mode="odesolve",
                    targets=["y(t)", "1"],
                    constraints=[f"diff(y(t), t) = {width_inv}*exp(-((t - {center})*{width_inv})^2)", "y(0) = 0"],
                ),
                _math("e1", "y(1)", y=30.0, op="eval"),
                _math("e2", f"y({center + 0.001}) - y({center - 0.001})", y=45.0, op="eval"),
            ]
        )
    )
    assert ws.regions[0].result and ws.regions[0].result.ok
    assert float(ws.regions[1].result.value) == pytest.approx(math.sqrt(math.pi), rel=1e-4)
    assert float(ws.regions[2].result.value) == pytest.approx(math.sqrt(math.pi), rel=1e-4)


# ---------------------------------------------------------------------------
# NEW-P0-11: lsolve row-wise complex residual verification
# ---------------------------------------------------------------------------


def test_p0_11_lsolve_rejects_inconsistent_complex_row_despite_large_first_row() -> None:
    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                _math("a", "A := matrix([[1, 0], [0, 0]])", y=10),
                _math("b", "B := matrix([[10^14*1i], [1i]])", y=25),
                _math("y", "Y := lsolve(A, B)", y=40, op="define_eval"),
            ]
        )
    )
    assert ws.regions[2].result is not None and not ws.regions[2].result.ok


# ---------------------------------------------------------------------------
# NEW-P0-12, NEW-P0-13, NEW-P1-02, NEW-P1-03, NEW-P2-01: ExcelComponent parity & precision
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("backend", ["rust", "python"])
def test_p0_12_p0_13_p1_02_p1_03_p2_01_excel_full_parity_and_precision(backend: str) -> None:
    if backend == "rust" and not get_excel_backend_info().get("rust_available"):
        if os.environ.get("OPENMATH_REQUIRE_RUST_EXCEL") == "1":
            pytest.fail("OPENMATH_REQUIRE_RUST_EXCEL=1 set, but native openmath_excel is unavailable")
        pytest.skip("Native openmath_excel module not installed in pure-Python CI job")
    # P0-12: zero rounding in computed grid (`1.00000000001` & `1e-12` preserved verbatim)
    r_prec = evaluate_grid_excel_component(
        [["=1.00000000001", "=1e-12"]],
        outputs=[{"name": "coeff", "cell_range": "A1"}],
        backend=backend,
    )
    assert not r_prec["errors"]
    assert r_prec["computed_rows"][0][0] == 1.00000000001
    assert r_prec["computed_rows"][0][1] == 1e-12
    assert r_prec["outputs"]["coeff"] == 1.00000000001

    # P0-13: IFNA only catches #N/A, never #DIV/0!
    r_ifna_div = evaluate_grid_excel_component(
        [["=IFNA(1/0, 0.5)"]], outputs=[{"name": "coeff", "cell_range": "A1"}], backend=backend
    )
    assert r_ifna_div["errors"]
    assert "coeff" not in r_ifna_div["outputs"]

    r_ifna_ok = evaluate_grid_excel_component(
        [["=IFNA(#N/A, 0.5)"]], outputs=[{"name": "coeff", "cell_range": "A1"}], backend=backend
    )
    assert not r_ifna_ok["errors"] and r_ifna_ok["outputs"]["coeff"] == 0.5

    # P1-02: 3D SUM/СУММ, SEQUENCE(2,2), lazy IFERROR/ЕСЛИОШИБКА, #REF! literal
    wb_3d = {"Jan": [[2]], "Feb": [[3]], "Mar": [[4]], "Sum": [["=SUM(Jan:Mar!A1)", "=СУММ(Jan:Mar!A1)"]]}
    r_3d = evaluate_workbook_excel(
        wb_3d,
        outputs=[{"name": "a", "sheet": "Sum", "cell_range": "A1"}, {"name": "b", "sheet": "Sum", "cell_range": "B1"}],
        backend=backend,
    )
    assert not r_3d["errors"] and r_3d["outputs"]["a"] == 9 and r_3d["outputs"]["b"] == 9

    r_seq = evaluate_grid_excel_component([["=SEQUENCE(2,2)"]], backend=backend)
    assert not r_seq["errors"] and r_seq["computed_rows"] == [[1, 2], [3, 4]]

    r_lazy = evaluate_grid_excel_component(
        [["=IFERROR(7, 1/0)", "=ЕСЛИОШИБКА(7; 1/0)", "=IFERROR(#REF!, 42)"]],
        backend=backend,
    )
    assert not r_lazy["errors"] and r_lazy["computed_rows"][0] == [7, 7, 42]

    # P1-03: unified resource limits (max_cells, max_formula_len)
    r_lim_c = evaluate_grid_excel_component([[1, 2]], limits={"max_cells": 1}, backend=backend)
    assert r_lim_c["errors"]
    r_lim_f = evaluate_grid_excel_component([["=1+2+3+4+5"]], limits={"max_formula_len": 4}, backend=backend)
    assert r_lim_f["errors"]

    # P2-01: accurate circular_cells counter
    r_cyc = evaluate_grid_excel_component([["=B1", "=A1"]], backend=backend)
    assert r_cyc["errors"] and r_cyc["circular_cells"] == 2


def test_p0_12_excel_table_access_matches_named_output_in_design_checks() -> None:
    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                Region(
                    id="tbl",
                    kind="table",
                    y=10.0,
                    table_name="Loads",
                    headers=["c"],
                    rows=[["=1.00000000001"]],
                    excel_outputs=[{"name": "coeff", "cell_range": "A1"}],
                ),
                _math("u1", "util_1 := coeff", y=30.0, op="define_eval"),
                _math("u2", "util_2 := Loads[0, 0]", y=45.0, op="define_eval"),
            ]
        )
    )
    assert ws.regions[1].result.raw_value == 1.00000000001
    assert ws.regions[2].result.raw_value == 1.00000000001
    chk = extract_design_checks(ws, auto_evaluate=False)
    assert [c.status for c in chk.checks] == ["FAIL", "FAIL"]
    assert not chk.ok and not audit_worksheet(ws).ok


def test_p1_02_excel_number_format_python_fallback_parity() -> None:
    assert _format_excel_value_python(0.125, "0.00%")["text"] == "12.50%"
    assert _format_excel_value_python(1234.56, "#,##0.00")["text"] == "1,234.56"
    assert _format_excel_value_python(60, "yyyy-mm-dd")["text"] == "1900-02-29"
    neg = _format_excel_value_python(-1, "0.00;[Red](0.00)")
    assert neg["text"] == "(1.00)" and neg["color"] == "#FF0000"
    assert format_excel_value(0.125, "0.00%")["text"] == "12.50%"


# ---------------------------------------------------------------------------
# NEW-P1-01: Controls tab-return A -> B -> A race immunity directly on App.tsx
# ---------------------------------------------------------------------------


def test_p1_01_controls_tab_return_a_b_a_cannot_recycle_request_seq() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node not installed")
    src = (REPO_ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "controlRequestSeqRef.current = {};" not in src
    marker = "onTriggerControl={(regionId, action, value) => {"
    start = src.index(marker)
    brace_start = src.index("{", start + len("onTriggerControl={"))
    depth = 0
    end_idx = brace_start
    for idx in range(brace_start, len(src)):
        if src[idx] == "{":
            depth += 1
        elif src[idx] == "}":
            depth -= 1
            if depth == 0:
                end_idx = idx + 1
                break
    handler_body = src[brace_start:end_idx]

    js_harness = f"""
const activeSheetTabIdRef = {{ current: "tab-A" }};
const docRevisionRef = {{ current: 0 }};
const controlRequestSeqRef = {{ current: {{}} }};
const controlAbortMapRef = {{ current: {{}} }};
const isDirtyRef = {{ current: false }};
let worksheet = {{ regions: [{{ id: "ctrl_1", control_value: 0, result: null }}] }};
const syncCalls = [];
const setWorksheet = (ws) => {{ worksheet = ws; }};
const setStatus = () => {{}};
const showToast = () => {{}};
const commitWorksheet = (u) => {{ worksheet = u(worksheet); syncCalls.push(worksheet.regions[0].control_value); }};
const pending = [];
const triggerWorksheetControl = (_ws, regionId, _a, value, _sig) => new Promise((resolve) => {{
  pending.push({{ value, resolve: () => resolve({{ regions: [{{ id: regionId, control_value: value, result: {{ ok: true, value }} }}] }}) }});
}});
const switchTab = (tabId) => {{
  activeSheetTabIdRef.current = tabId;
  docRevisionRef.current += 1;
  controlRequestSeqRef.current.__tabEpoch = (controlRequestSeqRef.current.__tabEpoch ?? 0) + 1;
  Object.values(controlAbortMapRef.current).forEach((ac) => ac.abort());
  controlAbortMapRef.current = {{}};
}};
const onTriggerControl = (regionId, action, value) => {handler_body};

(async () => {{
  onTriggerControl("ctrl_1", "change", 10);
  switchTab("tab-B");
  switchTab("tab-A");
  onTriggerControl("ctrl_1", "change", 20);
  pending[1].resolve();
  await new Promise((r) => setTimeout(r, 10));
  pending[0].resolve();
  await new Promise((r) => setTimeout(r, 10));
  console.log(JSON.stringify({{ finalValue: worksheet.regions[0].control_value, syncCalls }}));
}})();
"""
    kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    proc = subprocess.run([node_bin, "-e", js_harness], capture_output=True, text=True, check=True, **kwargs)
    out = json.loads(proc.stdout.strip())
    assert out["finalValue"] == 20 and out["syncCalls"] == []


# ---------------------------------------------------------------------------
# NEW-P1-04: Full server isolation (REST + Sessions + MCP) + end-to-end deadline + real kill/restart
# ---------------------------------------------------------------------------


def test_p1_04_server_isolation_routes_rest_sessions_and_mcp_through_worker_pool() -> None:
    calls: list[str] = []

    class SpyPool:
        def evaluate(self, ws: Worksheet, *, sandbox_root=None, timeout_sec=None) -> Worksheet:
            calls.append(ws.title)
            return _evaluate_worksheet_impl(ws)

        def shutdown(self) -> None:
            pass

    env_patch = {"OPENMATH_PROFILE": "server", "OPENMATH_ISOLATED_WORKER": "1", "OPENMATH_API_TOKEN": "tok-m60"}
    with patch.dict(os.environ, env_patch, clear=False):
        hdr = {"Authorization": "Bearer tok-m60"}
        app = create_app()
        app.state.worker_pool_holder["pool"] = SpyPool()
        client = TestClient(app)

        r1 = client.post(
            "/api/evaluate",
            headers=hdr,
            json={"title": "m60_rest", "regions": [{"id": "m", "kind": "math", "expression": "6*7", "operator": "eval"}]},
        )
        assert r1.status_code == 200 and r1.json()["regions"][0]["result"]["value"] == 42

        r2 = client.post(
            "/api/sessions",
            headers=hdr,
            json={
                "title": "m60_sess",
                "evaluate": True,
                "worksheet": {
                    "title": "m60_sess",
                    "regions": [{"id": "m", "kind": "math", "expression": "6*7", "operator": "eval"}],
                },
            },
        )
        assert r2.status_code == 200 and r2.json()["worksheet"]["regions"][0]["result"]["value"] == 42

        r3 = client.post(
            "/mcp",
            headers=hdr,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "math_evaluate",
                    "arguments": {
                        "worksheet": {
                            "title": "m60_mcp",
                            "regions": [{"id": "m", "kind": "math", "expression": "6*7", "operator": "eval"}],
                        }
                    },
                },
            },
        )
        assert r3.status_code == 200 and r3.json()["result"]["structuredContent"]["ok"] is True

        mcp_app = create_http_mcp_app()
        mcp_app.state.worker_pool_holder["pool"] = SpyPool()
        mclient = TestClient(mcp_app)
        r4 = mclient.post(
            "/mcp",
            headers=hdr,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "math_evaluate",
                    "arguments": {
                        "worksheet": {
                            "title": "m60_mcp_standalone",
                            "regions": [{"id": "m", "kind": "math", "expression": "6*7", "operator": "eval"}],
                        }
                    },
                },
            },
        )
        assert r4.status_code == 200 and r4.json()["result"]["structuredContent"]["ok"] is True

    assert {"m60_rest", "m60_sess", "m60_mcp", "m60_mcp_standalone"}.issubset(set(calls))


def test_p1_04_worker_pool_enforces_single_end_to_end_deadline_and_real_child_restart() -> None:
    # 1. Single end-to-end deadline: 90ms queue wait + 90ms eval with timeout=0.15s MUST raise WorkerTimeoutError
    class _SlowEvalWorker:
        def evaluate(self, ws: Worksheet, *, sandbox_root=None, timeout_sec=None) -> Worksheet:
            assert timeout_sec is not None and timeout_sec < 0.10
            if 0.09 > timeout_sec:
                raise WorkerTimeoutError("remaining budget exceeded")
            time.sleep(0.09)
            return ws

        def shutdown(self) -> None:
            pass

    pool_dl = IsolatedEvalWorkerPool(WorkerConfig(timeout_sec=0.15, pool_size=1))
    pool_dl._workers = [_SlowEvalWorker()]  # type: ignore[list-item]
    pool_dl._pool = queue.Queue()

    def _put_delayed() -> None:
        time.sleep(0.09)
        pool_dl._pool.put(pool_dl._workers[0])

    threading.Thread(target=_put_delayed, daemon=True).start()
    with pytest.raises(WorkerTimeoutError):
        pool_dl.evaluate(Worksheet(title="dl_test"), timeout_sec=0.15)

    # 2. Real subprocess timeout + crash termination & automatic clean restart
    with patch.dict(os.environ, {"OPENMATH_WORKER_TEST_OPS": "1"}, clear=False):
        worker = IsolatedEvalWorker(WorkerConfig(timeout_sec=5.0, pool_size=1))
        try:
            p1 = worker.ping(timeout_sec=10.0)
            assert p1.get("ok") is True
            pid1 = worker.pid
            assert pid1 is not None

            # Real child timeout: sleep 2.0s with 0.25s timeout -> killed and restarted cleanly
            with pytest.raises(WorkerTimeoutError):
                with worker._lock:
                    worker._roundtrip_locked({"op": "sleep", "seconds": 2.0}, timeout_sec=0.25)
            assert worker.timeouts == 1 and not worker.alive

            # Auto-restart after timeout produces a new PID and succeeds on normal evaluation
            ws_ok = worker.evaluate(Worksheet(title="after_timeout", regions=[_math("m", "6*7", op="eval")]), timeout_sec=10.0)
            assert ws_ok.regions[0].result and ws_ok.regions[0].result.value == 42
            pid2 = worker.pid
            assert pid2 is not None and pid2 != pid1 and worker.restarts >= 1

            # Real child crash -> WorkerCrashError, followed by automatic recovery
            with pytest.raises(WorkerCrashError):
                with worker._lock:
                    worker._roundtrip_locked({"op": "crash"}, timeout_sec=5.0)
            assert worker.crashes == 1
            ws_ok2 = worker.evaluate(Worksheet(title="after_crash", regions=[_math("m", "2+3", op="eval")]), timeout_sec=10.0)
            assert ws_ok2.regions[0].result and ws_ok2.regions[0].result.value == 5
        finally:
            worker.shutdown()


# ---------------------------------------------------------------------------
# NEW-P1-05: Dockerfile Rust toolchain >= 1.89 MSRV
# ---------------------------------------------------------------------------


def test_p1_05_dockerfile_rust_version_meets_cargo_lock_msrv() -> None:
    df_text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    import re as _re

    m = _re.search(r"FROM\s+rust:(\d+)\.(\d+)", df_text)
    assert m is not None, "Dockerfile missing rust builder stage"
    major, minor = int(m.group(1)), int(m.group(2))
    assert (major, minor) >= (1, 89), f"Dockerfile Rust {major}.{minor} < statrs 0.19.1 MSRV 1.89"


# ---------------------------------------------------------------------------
# NEW-P1-06: Repeatable GOST 2.104 page borders & Form 2 / Form 2a headers/footers in DOCX
# ---------------------------------------------------------------------------


def test_p1_06_docx_gost_frame_emits_repeatable_pgborders_and_headers_footers() -> None:
    ws = Worksheet(
        title="Многостраничный ГОСТ расчет",
        author="Иванов И.И.",
        regions=[_math(f"m{i}", f"x_{i} := {i} * 10", y=10.0 + i * 15.0, op="define_eval") for i in range(1, 8)],
    )
    ws.page_settings.gost_frame = True
    ws.page_settings.gost_stamp.document_code = "ОМ-КМ-060-ПЗ"
    ws = evaluate_worksheet(ws)
    with tempfile.TemporaryDirectory() as td:
        out_docx = pathlib.Path(td) / "gost_repeatable.docx"
        export_docx(ws, out_docx)
        audit = validate_docx_ooxml(out_docx)
        assert audit["ok"] is True
        assert audit["word365_compatible"] is True
        assert audit["shading_count"] == 0
        assert audit["pg_borders_count"] >= 1
        assert audit["header_parts"] >= 2
        assert audit["footer_parts"] >= 2
        assert audit["has_title_pg"] is True
        with zipfile.ZipFile(out_docx, "r") as zf:
            ftr_default = zf.read("word/footer1.xml").decode("utf-8")
            ftr_first = zf.read("word/footer2.xml").decode("utf-8")
            hdr_default = zf.read("word/header1.xml").decode("utf-8")
            assert "ОМ-КМ-060-ПЗ" in ftr_default and "PAGE" in ftr_default
            assert "ОМ-КМ-060-ПЗ" in ftr_first and "NUMPAGES" in ftr_first
            assert "ОМ-КМ-060-ПЗ" in hdr_default


# ---------------------------------------------------------------------------
# NEW-P1-07: Full transitive CycloneDX 1.5 SBOM across Python, Rust, Web & Binaries
# ---------------------------------------------------------------------------


def test_p1_07_sbom_captures_full_transitive_python_rust_web_and_binaries() -> None:
    sbom = generate_sbom(REPO_ROOT, include_dev=False)
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    names = {c["name"] for c in sbom["components"]}
    # Transitive Python packages previously missing in direct-only SBOM
    for expected_py in ("click", "flexcache", "flexparser", "starlette", "anyio", "mpmath", "h11"):
        assert expected_py in names, f"Transitive Python dependency '{expected_py}' missing from SBOM"
    # Rust Cargo.lock completeness
    lock_data = tomllib.loads((REPO_ROOT / "crates" / "openmath-excel" / "Cargo.lock").read_text(encoding="utf-8"))
    for pkg in lock_data.get("package", []):
        assert pkg["name"] in names
    # Binary runtime artifacts carry explicit detection status
    by_name = {c["name"]: c for c in sbom["components"]}
    for rt_name in ("OpenBLAS", "libgfortran", "libgcc", "libquadmath"):
        props = {p["name"]: p["value"] for p in by_name[rt_name]["properties"]}
        assert props.get("openmath:detection") in ("detected", "declared-wheel-notice")
    summ = summarize_sbom(sbom)
    assert summ["by_ecosystem"]["python"] >= 25
    assert summ["by_ecosystem"]["web"] >= 5
    assert not summ["copyleft_in_source_deps"]

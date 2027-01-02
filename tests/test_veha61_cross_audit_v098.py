"""Milestone 61 (v0.9.8) — Pre-Release Verification & Invariance Hardening Suite.

Regression tests covering generalized mathematical invariances, strict normative checks,
Excel fallback parity, full server worker isolation (including symbolic CAS endpoints),
native Rust FEM safety (`rho=0 + added_masses` subspace termination, strict QUAD4 convexity,
scale-invariant element degeneracy, strict integer node indices), and exact Cargo SPDX SBOM parity.
"""

from __future__ import annotations

import math
import os
import pathlib
import tempfile
import tomllib

from fastapi.testclient import TestClient
import numpy as np
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import evaluate_workbook_excel, is_rust_excel_available
from openmath.engine.fem_rust import (
    fem_rect_mesh_quad4,
    is_rust_fem_available,
    make_fem_rust_builtins,
    solve_tri3_core,
)
from openmath.engine.iapws_if97 import props_si
from openmath.engine.incremental import IncrementalEvaluator
from openmath.mcp_server import create_http_mcp_app, handle_jsonrpc_message
from openmath.models import PageSettings, Region, Worksheet
from openmath.sbom import generate_sbom
from openmath.server import create_app

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _eval_ws(regions: list[Region], origin: int = 0) -> Worksheet:
    return evaluate_worksheet(
        Worksheet(title="v098 Verification", page_settings=PageSettings(origin=origin), regions=regions)
    )


def _eval_exprs(*exprs: str) -> Worksheet:
    regs = [
        Region(
            id=f"r{i}",
            kind="math",
            expression=e,
            operator="define" if ":=" in e and not e.strip().endswith("=") else "eval",
            y=float(i * 25),
        )
        for i, e in enumerate(exprs, 1)
    ]
    return _eval_ws(regs)


@pytest.mark.parametrize(
    "pre_defs,eq_str",
    [
        ([], "10^25 + x^2 + 1e-6 = 10^25"),
        ([], "sin(1) + 10^14 + x^2 + 1e-6 = sin(1) + 10^14"),
        ([], "max(0, 10^16) + x^2 + 1 = 10^16"),
        ([], "sec(1) + 10^16 + x^2 + 1 = sec(1) + 10^16"),
        (["f(z) := z + 10^16"], "f(x^2) + 1 = f(0)"),
        (["v := matrix([[10^16]])"], "v[0, 0] + x^2 + 1 = 10^16"),
    ],
)
def test_find_rejects_shifted_infeasible_equations_across_all_interfaces(
    pre_defs: list[str],
    eq_str: str,
) -> None:
    regs = [
        Region(id=f"d{i}", kind="math", expression=d, operator="define", y=float(i * 20))
        for i, d in enumerate(pre_defs)
    ]
    regs.append(
        Region(
            id="sb",
            kind="solve",
            solve_mode="find",
            guesses={"x": "0"},
            constraints=[eq_str],
            targets=["x"],
            y=200.0,
        )
    )
    ws = Worksheet(title="Shifted Infeasible", regions=regs)

    # 1. Core
    ev_core = evaluate_worksheet(ws)
    assert ev_core.regions[-1].result is not None
    assert not ev_core.regions[-1].result.ok

    # 2. REST
    with tempfile.TemporaryDirectory() as tmpd:
        with TestClient(create_app(data_root=pathlib.Path(tmpd))) as client:
            r_rest = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
            assert r_rest.status_code == 200
            assert not r_rest.json()["regions"][-1]["result"]["ok"]

    # 3. MCP
    mcp_resp = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "math_evaluate", "arguments": {"worksheet": ws.model_dump(mode="json")}},
        }
    )
    assert mcp_resp is not None
    sc = mcp_resp["result"]["structuredContent"]
    assert not sc["ok"]


def test_find_preserves_valid_shifted_and_multiple_roots() -> None:
    for eq_str, expected in [
        ("10^25 + x^2 - 4 = 10^25", 2.0),
        ("(x - 3)^2 = 0", 3.0),
        ("(x - 3)^3 = 0", 3.0),
        ("10^15 + (x - 3)^2 = 10^15", 3.0),
    ]:
        ws = _eval_ws(
            [
                Region(
                    id="sb",
                    kind="solve",
                    solve_mode="find",
                    guesses={"x": "2.5"},
                    constraints=[eq_str],
                    targets=["x"],
                    y=20.0,
                )
            ]
        )
        res = ws.regions[0].result
        assert res is not None and res.ok, f"Failed valid equation {eq_str}: {res}"
        assert res.solved_variables is not None
        assert abs(float(res.solved_variables["x"]["value"]) - expected) < 1e-4


@pytest.mark.parametrize(
    "guess_expr,root_expr,expected_ok,expected_val",
    [
        ("x := 100", "root(exp(-x^2), x)", False, None),
        ("x := 1000", "root(exp(-x^2), x)", False, None),
        ("x := 10000", "root(exp(-x^2), x)", False, None),
        ("x := 100", "root(exp(-100*x^2), x)", False, None),
        ("x := 0", "root(1e-300*(x^2 + 1), x)", False, None),
        ("x := 0", "root(max(0, 10^16) + x^2 + 1 - 10^16, x)", False, None),
        ("x := 1", "root(1e-300*(x - 3), x)", True, 3.0),
        ("x := 2.6", "root((x - 3)^2, x)", True, 3.0),
        ("x := 2.6", "root((x - 3)^3, x)", True, 3.0),
    ],
)
def test_root_rejects_monotone_gaussian_tails_and_cancellation_plateaus(
    guess_expr: str,
    root_expr: str,
    expected_ok: bool,
    expected_val: float | None,
) -> None:
    ws = _eval_exprs(guess_expr, root_expr)
    res = ws.regions[-1].result
    assert res is not None
    assert res.ok is expected_ok
    if expected_ok and expected_val is not None:
        assert abs(float(res.value) - expected_val) < 1e-4


def test_find_all_roots_rejects_underflow_zero_grid() -> None:
    ws = _eval_exprs("f(x) := exp(-x)", "find_all_roots(f, 800, 1000)")
    res = ws.regions[-1].result
    assert res is not None and res.ok
    assert res.value == []


@pytest.mark.parametrize(
    "verdict_str",
    [
        "Прочность обеспечена в основном",
        "В основном прочность обеспечена",
        "Прочность в основном обеспечена",
        "Прочность обеспечена (в основном)",
        "Прочность обеспечена, но требуется проверка швов",
        "Условие выполнено при допущении",
        "Условие выполнено с допущением",
        "Pass with caveats",
        "Mostly safe",
        "Almost valid",
        "Barely ok",
        "Temporarily safe",
        "Без учета ветра прочность обеспечена",
        "Прочность обеспечена (без учета сейсмики)",
        "Нагрузка не превышает норму в основном",
        "Почти не превышает норму",
    ],
)
def test_design_checks_rejects_hedged_and_parenthetical_caveats(verdict_str: str) -> None:
    ws = Worksheet(
        regions=[Region(id="v", kind="math", expression=f'verdict := "{verdict_str}"', operator="define", y=10.0)]
    )
    rep = extract_design_checks(ws)
    assert not rep.ok
    assert all(c.status != "PASS" for c in rep.checks)
    aud = audit_worksheet(ws)
    assert not aud.ok


@pytest.mark.parametrize(
    "uni_expr",
    [
        "ｕｔｉｌ := 1.5",
        "K_safety := 0.5",
        "util\u0304 := 1.5",
    ],
)
def test_design_checks_catches_unicode_and_combining_normative_identifiers(uni_expr: str) -> None:
    ws = Worksheet(regions=[Region(id="u", kind="math", expression=uni_expr, operator="define", y=10.0)])
    rep = extract_design_checks(ws)
    assert rep.total_checks == 1
    assert not rep.ok
    assert rep.checks[0].status == "FAIL"


def test_incremental_evaluator_combining_diacritics_and_raw_value_parity() -> None:
    for sym_def, sym_ref in [("F\u0304", "F\u0304"), ("σ\u0302", "σ\u0302"), ("\u00e1", "a\u0301"), ("Ω", "Ω")]:
        inc = IncrementalEvaluator()
        w1 = Worksheet(
            regions=[
                Region(id="r1", kind="math", expression=f"{sym_def} := 5", operator="define", y=10.0),
                Region(id="r2", kind="math", expression=f"util := {sym_ref} / 10 + 1e-30*1i", operator="define_eval", y=40.0),
            ]
        )
        _ = inc.evaluate(w1)
        w2 = Worksheet(
            regions=[
                Region(id="r1", kind="math", expression=f"{sym_def} := 15", operator="define", y=10.0),
                Region(id="r2", kind="math", expression=f"util := {sym_ref} / 10 + 1e-30*1i", operator="define_eval", y=40.0),
            ]
        )
        ev_inc = inc.evaluate(w2)
        ev_full = evaluate_worksheet(w2)
        assert ev_inc.regions[1].result is not None and ev_full.regions[1].result is not None
        assert ev_inc.regions[1].result.ok and ev_full.regions[1].result.ok
        assert ev_inc.regions[1].result.value == ev_full.regions[1].result.value
        assert ev_inc.regions[1].result.raw_value == ev_full.regions[1].result.raw_value
        assert ev_inc.model_dump(mode="json")["regions"][1]["result"]["raw_value"] == {"real": 1.5, "imag": 1e-30}
        rep_inc = extract_design_checks(ev_inc, auto_evaluate=False)
        assert not rep_inc.ok and rep_inc.errors == 1


@pytest.mark.parametrize(
    "exprs",
    [
        ("A := matrix([[1, 0], [1, 0]])", "B := matrix([[10^16], [10^16 + 1]])", "lsolve(A, B)"),
        ("A := matrix([[1, 0], [1, 0]])", "B := matrix([[10^25], [10^25 + 1]])", "lsolve(A, B)"),
        ("A := matrix([[1, 0], [0, 1], [1, 1]])", "B := matrix([[1], [1], [3]])", "lsolve(A, B)"),
        ("A := matrix([[1, 0], [0, 0]])", "B := matrix([[10^20*1i], [1e-12]])", "lsolve(A, B)"),
    ],
)
def test_lsolve_rejects_inconsistent_singular_and_rectangular_systems_at_extreme_scales(
    exprs: tuple[str, ...],
) -> None:
    ws = _eval_exprs(*exprs)
    assert ws.regions[-1].result is not None
    assert not ws.regions[-1].result.ok


@pytest.mark.parametrize("t_k", [273.16, 300.0, 373.15, 500.0, 623.15, 635.0, 646.5])
def test_iapws_if97_td_saturation_continuity_without_dead_zone(t_k: float) -> None:
    rho_v = props_si("D", "T", t_k, "Q", 1, "Water")
    rho_l = props_si("D", "T", t_k, "Q", 0, "Water")
    p_sat_pa = props_si("P", "T", t_k, "Q", 0.5, "Water")

    assert abs(props_si("D", "T", t_k, "D", rho_v, "Water") - rho_v) <= 1e-9 * rho_v
    assert abs(props_si("D", "T", t_k, "D", rho_l, "Water") - rho_l) <= 1e-9 * rho_l

    # Former [1e-11, 1e-9] dead-zone probes just inside the two-phase dome
    for r_dome in (rho_v * (1.0 + 5e-10), rho_l * (1.0 - 5e-10)):
        p_d = props_si("P", "T", t_k, "D", r_dome, "Water")
        assert abs(p_d - p_sat_pa) <= 1e-7 * p_sat_pa
        with pytest.raises(ValueError):
            props_si("C", "T", t_k, "D", r_dome, "Water")


@pytest.mark.parametrize(
    "pre_defs,ode_eq,expected_y1",
    [
        ([], "y'(t) = 10000 / cosh((t - 0.17)*10000)^2", 2.0),
        ([], "y'(t) = 10000 * sech((t - 0.17)*10000)^2", 2.0),
        ([], "y'(t) = if_cond(abs(t - 0.17) < 0.0005, 2000, 0)", 2.0),
        (["p(t) := 10000*exp(-((t - 0.17)*10000)^2)"], "y'(t) = p(t)", math.sqrt(math.pi)),
    ],
)
def test_odesolve_captures_hyperbolic_step_and_user_function_pulses(
    pre_defs: list[str],
    ode_eq: str,
    expected_y1: float,
) -> None:
    regs = [
        Region(id=f"d{i}", kind="math", expression=d, operator="define", y=float(i * 20))
        for i, d in enumerate(pre_defs)
    ]
    regs.extend(
        [
            Region(
                id="ode",
                kind="solve",
                alias="y",
                solve_mode="odesolve",
                constraints=[ode_eq, "y(0) = 0"],
                targets=["y(t)", "1"],
                y=100.0,
            ),
            Region(id="ev", kind="math", expression="y(1)", operator="eval", y=160.0),
        ]
    )
    ws = _eval_ws(regs)
    res = ws.regions[-1].result
    assert res is not None and res.ok, f"ODE failed: {ws.regions[-2].result}"
    assert abs(float(res.value) - expected_y1) <= 0.02 * expected_y1


@pytest.mark.parametrize(
    "sheets,expected_val,expect_err,expect_circ",
    [
        ({"S": [["=IFNA(IFERROR(1/0, #N/A), 7)"]]}, 7, False, 0),
        ({"S": [["=ЕСЛИНД(ЕСЛИОШИБКА(1/0; #N/A); 7)"]]}, 7, False, 0),
        ({"S": [[10], [20], [30], ["=IFNA(MATCH(99, A1:A3, 0), 7)"]]}, 7, False, 0),
        ({"S": [["=IFERROR(IF(TRUE, 1/0, 2), 9)"]]}, 9, False, 0),
        ({"S": [["=IFNA(1/0, 0.5)"]]}, "#DIV/0!", True, 0),
        ({"S": [["=A1+1"]]}, "#CIRC!", True, 1),
    ],
)
def test_excel_rust_and_python_nested_error_and_match_parity(
    sheets: dict[str, list[list[object]]],
    expected_val: object,
    expect_err: bool,
    expect_circ: int,
) -> None:
    p_res = evaluate_workbook_excel(sheets, backend="python_fallback")
    assert p_res["backend"] != "rust_ironcalc"
    assert p_res["sheets"]["S"][-1][0] == expected_val
    assert bool(p_res["errors"]) is expect_err
    assert p_res["circular_cells"] == expect_circ

    require_rust = os.environ.get("OPENMATH_REQUIRE_RUST_EXCEL", "").strip() == "1"
    if require_rust or is_rust_excel_available():
        assert is_rust_excel_available()
        r_res = evaluate_workbook_excel(sheets, backend="rust_ironcalc")
        assert r_res["backend"] == "rust_ironcalc"
        assert r_res["sheets"] == p_res["sheets"]
        assert bool(r_res["errors"]) == bool(p_res["errors"])
        assert r_res["circular_cells"] == p_res["circular_cells"]


def test_symbolic_rest_and_mcp_route_through_isolated_worker_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    with tempfile.TemporaryDirectory() as tmpd:
        monkeypatch.setenv("OPENMATH_PROFILE", "server")
        monkeypatch.setenv("OPENMATH_API_TOKEN", "v098-server-secret")
        monkeypatch.setenv("OPENMATH_DATA_ROOT", tmpd)
        headers = {"Authorization": "Bearer v098-server-secret"}

        app = create_app(data_root=pathlib.Path(tmpd))
        with TestClient(app) as client:
            r1 = client.post("/api/symbolic", json={"expression": "x^2 - 9 -> factor"}, headers=headers)
            assert r1.status_code == 200
            pool = app.state.worker_pool_holder["pool"]
            assert pool is not None
            c1 = sum(w.completed for w in pool._workers)
            assert c1 >= 1

            r2 = client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "math_symbolic", "arguments": {"expression": "x^2 - 16 -> factor"}},
                },
                headers=headers,
            )
            assert r2.status_code == 200
            c2 = sum(w.completed for w in pool._workers)
            assert c2 > c1

        mcp_app = create_http_mcp_app()
        with TestClient(mcp_app) as mclient:
            rm = mclient.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "math_symbolic", "arguments": {"expression": "x^2 - 25 -> factor"}},
                },
                headers=headers,
            )
            assert rm.status_code == 200
            mpool = mcp_app.state.worker_pool_holder["pool"]
            assert mpool is not None
            assert sum(w.completed for w in mpool._workers) >= 1


def test_fem_rust_and_scipy_safety_nonconvex_indices_and_zero_rho_modal() -> None:
    fb = make_fem_rust_builtins(0)
    fem_quad4 = fb["fem_plane_stress_quad4"]
    fem_modal = fb["fem_modal"]

    require_rust = os.environ.get("OPENMATH_REQUIRE_RUST_FEM", "").strip() == "1"
    has_rust = is_rust_fem_available()
    if require_rust:
        assert has_rust
    backends = ("rust_fem", "scipy") if has_rust else ("scipy",)

    # 1. Non-convex boomerang QUAD4 (detJ > 0 at Gauss points, detJ < 0 at corner (1, 1))
    boom_nodes = [[0.0, 0.0], [2.0, 0.0], [0.85, 0.85], [0.0, 2.0]]
    for bk in backends:
        with pytest.raises(ValueError):
            fem_quad4(
                boom_nodes,
                [[0, 1, 2, 3]],
                210e9,
                0.3,
                0.01,
                [[0, "fixed"], [1, "roller_y"]],
                [[3, 1000.0, 0.0]],
                backend=bk,
            )
        with pytest.raises(ValueError):
            fem_modal(
                boom_nodes,
                [[0, 1, 2, 3]],
                210e9,
                0.3,
                7850.0,
                [[0, "fixed"], [1, "roller_y"]],
                n_modes=1,
                thickness=0.01,
                backend=bk,
            )

    # 2. Scale-invariant collinear TRI3 (base 1e6 m, height 1e-15 m -> area 5e-10 > 1e-18)
    col_nodes = np.array([[0.0, 0.0], [1e6, 0.0], [5e5, 1e-15]])
    for bk in backends:
        with pytest.raises(ValueError):
            solve_tri3_core(
                col_nodes,
                np.array([[0, 1, 2]], dtype=np.int32),
                210e9,
                0.3,
                0.01,
                "stress",
                [0, 1, 3],
                np.array([0.0, 0.0, 0.0, 0.0, 0.0, 1000.0]),
                backend=bk,
            )

    # 3. Fractional and huge node indices raise clean ValueError (never silently rounded or OverflowError)
    unit_quad = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
    for bad_elems in (np.array([[0.0, 1.4, 2.0, 3.0]]), np.array([[0.0, 1.0, 2.0, 1e30]]), [[0, 1, 2, 10**30]]):
        with pytest.raises(ValueError):
            fem_quad4(
                unit_quad,
                bad_elems,
                210e9,
                0.3,
                0.01,
                [[0, "fixed"], [1, "roller_y"]],
                [[2, 100.0, 0.0]],
            )

    # 4. Subspace modal analysis (n_free = 60 > 48) with rho = 0 and concentrated added_masses (no hang!)
    mesh = fem_rect_mesh_quad4(2.0, 1.0, 6, 4)
    res_scipy = fem_modal(
        mesh["nodes"],
        mesh["elements"],
        210e9,
        0.3,
        0.0,
        [["left", "fixed"]],
        n_modes=2,
        thickness=0.01,
        added_masses=[[6, 50.0], [13, 50.0]],
        backend="scipy",
    )
    assert len(res_scipy["freqs_hz"]) == 2
    assert all(f > 10.0 for f in res_scipy["freqs_hz"])
    if has_rust:
        res_rust = fem_modal(
            mesh["nodes"],
            mesh["elements"],
            210e9,
            0.3,
            0.0,
            [["left", "fixed"]],
            n_modes=2,
            thickness=0.01,
            added_masses=[[6, 50.0], [13, 50.0]],
            backend="rust_fem",
        )
        assert len(res_rust["freqs_hz"]) == 2
        assert np.allclose(res_rust["freqs_hz"], res_scipy["freqs_hz"], rtol=1e-4)


def test_sbom_covers_all_rust_crates_with_zero_copyleft() -> None:
    sbom = generate_sbom(REPO_ROOT)
    rust_map = {
        (c["name"], c["version"]): (
            c["licenses"][0].get("expression") or c["licenses"][0].get("license", {}).get("id") or ""
        )
        for c in sbom["components"]
        if any(p.get("value") == "rust" for p in c.get("properties", []))
    }
    for lock_rel in ("crates/openmath-excel/Cargo.lock", "crates/openmath-fem/Cargo.lock"):
        ldata = tomllib.loads((REPO_ROOT / lock_rel).read_text(encoding="utf-8"))
        for pkg in ldata.get("package", []):
            key = (pkg["name"], pkg["version"])
            assert key in rust_map, f"Missing {key} from SBOM"
            lic = rust_map[key].upper()
            assert not (any(bad in lic for bad in ("GPL", "AGPL")) and " OR " not in lic)
    for apache_first in ("autocfg", "equivalent", "indexmap", "pin-project-lite", "portable-atomic"):
        matching = [lic for (nm, _), lic in rust_map.items() if nm == apache_first]
        assert matching and all(lic == "Apache-2.0 OR MIT" for lic in matching)

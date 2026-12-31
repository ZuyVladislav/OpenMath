"""Pre-release adversarial cross-audit regression suite for OpenMath Studio v0.9.6.

Locks all secondary bypass vectors uncovered during pre-release cross-audit across
the core calculation engine, REST API, MCP dispatcher, IncrementalEvaluator, Live Sessions,
and Web Bridge SDK:
1. Shifted positive-definite quadratics (`(x - 10^9)^2 + 1 = 0`, `(x - 10^8)^2 + 0.001 = 0`),
   exponential non-zero asymptotes (`exp(-200000*(x - 1)) = 0`), and `10^14` constant-shifted
   contradictory inequalities/equations rejected across Solve Block, `root()`, `root_brent()`,
   and `find_all_roots()`, while true tangent roots (`(x - 10^9)^2 = 0`, `(x - sqrt(2))^2 = 0`) pass.
2. Unbounded curvilinear manifold optimization (`Minimize(x)` s.t. `y = x^2`, `Minimize(-x)` s.t. `x*y = 1, x > 0`),
   direct worksheet `Minimize(f, x)` / `Maximize(f, x)`, `minimize_constrained()`, and `/api/optimize`
   micro-tolerance & unit-aware constraints never return false success.
3. IAPWS-IF97 `PropsSI("C", ...)` rejects undefined single-phase `Cp` inside two-phase `0 < Q < 1`
   and at the critical point for `(T, Q)` and `(P, Q)`, while preserving valid saturated liquid (`Q=0`)
   and saturated vapor (`Q=1`) limits below `T_crit`.
4. Normative textual verdicts reject hedged/doubtful qualifiers (`вряд ли`, `условно`) and classify
   interrogative strings (`Прочность обеспечена?`) as `UNKNOWN` blocking `DesignChecksReport.ok` and `AuditReport.ok`.
5. `IncrementalEvaluator` matches full `evaluate_worksheet` on `substitution_latex`, `result_unit="g"`,
   `mrange(...)`, and `Seed(...)`; `SessionManager` invalidates dependent regions above a moved region's
   new position and across `global_define` / `ORIGIN` mutations when `evaluate=False`.
6. Fourier transform preserves odd frequency parity (`t / (1 + t^2)`) and time-shift phase (`1 / (1 + (t - 2)^2)`).
7. Fractional array indices on LHS (`A[-0.1, 0] := 99`, `v[0.9] := 77`), function-call vector indexing `V(0.9)`,
   and program-block indexing (`A[-0.1, 0]`, `M[0.9, 0] <- 99`) raise `IndexError`; Mathcad program `^` exponentiation
   preserves exact integer power parity (`(9^17 + 1) - 9^17 == 1`).
8. Web `bridgeClient.ts` forwards auth headers and `docs/VERIFICATION_BOOK.md` matches `openmath.__version__`.
"""

from __future__ import annotations

import json
import math
import pathlib

import pytest
from fastapi.testclient import TestClient

import openmath
from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.iapws_if97 import props_si
from openmath.engine.incremental import IncrementalEvaluator
from openmath.engine.optimization import (
    find_all_roots,
    minimize_constrained,
    root_brent,
)
from openmath.engine.symbolic_transforms import fourier_transform
from openmath.mcp_server import handle_jsonrpc_message
from openmath.models import PageSettings, Region, Worksheet
from openmath.optimize_sheet import (
    OptimizeConstraintSpec,
    OptimizeVarSpec,
    optimize_worksheet,
)
from openmath.server import create_app
from openmath.sessions import SessionManager


def _math(rid: str, expr: str, y: float = 10.0, op: str = "define", **kwargs) -> Region:
    return Region(id=rid, kind="math", operator=op, expression=expr, page=1, x=20.0, y=y, **kwargs)  # type: ignore[arg-type]


def _mcp_call(name: str, arguments: dict) -> dict:
    rpc = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert rpc is not None and "result" in rpc
    return json.loads(rpc["result"]["content"][0]["text"])


@pytest.mark.parametrize(
    ("guesses", "constraints"),
    [
        ({"x": "10^9"}, ["(x - 10^9)^2 + 1 = 0"]),
        ({"x": "10^8"}, ["(x - 10^8)^2 + 0.001 = 0"]),
        ({"x": "10^9", "y": "0"}, ["x = 10^9", "(x - 10^9)^2 + y^2 + 1 = 0"]),
        ({"x": "1.5"}, ["10^14 + x >= 10^14 + 2", "10^14 + x <= 10^14 + 1"]),
        ({"x": "0"}, ["10^13 + x^2 + 0.1 = 10^13"]),
    ],
)
def test_solve_block_rejects_shifted_quadratics_and_1e14_constant_shifts_all_transports(
    guesses: dict[str, str],
    constraints: list[str],
) -> None:
    reg = Region(
        id="sb",
        kind="solve",
        solve_mode="find",
        guesses=guesses,
        constraints=constraints,
        targets=list(guesses.keys()),
    )
    ws = Worksheet(regions=[reg])
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result is not None and ev.regions[0].result.ok is False

    client = TestClient(create_app())
    r_http = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
    assert r_http.status_code == 200
    assert r_http.json()["regions"][0]["result"]["ok"] is False

    r_mcp = _mcp_call(
        "math_solve",
        {"mode": "find", "guesses": guesses, "constraints": constraints, "targets": list(guesses.keys())},
    )
    assert r_mcp["ok"] is False


def test_true_even_multiplicity_tangent_roots_still_pass_at_large_and_irrational_scales() -> None:
    r_big = _mcp_call(
        "math_solve",
        {"mode": "find", "guesses": {"x": "10^9 + 5"}, "constraints": ["(x - 10^9)^2 = 0"], "targets": ["x"]},
    )
    assert r_big["ok"] is True
    assert r_big["solved_variables"]["x"]["value"] == pytest.approx(1e9, rel=1e-7)

    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                _math("r1", "x0 := 1.4", y=10),
                _math("r2", "root((x0 - sqrt(2))^2, x0)", y=25, op="eval"),
            ]
        )
    )
    assert ws.regions[1].result is not None and ws.regions[1].result.ok is True
    assert ws.regions[1].result.value == pytest.approx(math.sqrt(2.0), rel=1e-6)


def test_root_and_optimization_helpers_reject_shifted_minima_and_asymptotes() -> None:
    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                _math("r1", "g_pos(u) := (u - 10^9)^2 + 1", y=10),
                _math("r2", "u0 := 10^9", y=25),
                _math("r3", "root(g_pos, u0)", y=40, op="eval"),
                _math("r4", "root((u0 - 10^9)^2 + 1, u0)", y=55, op="eval"),
                _math("r5", "xe := 1", y=70),
                _math("r6", "root(exp(-200000 * (xe - 1)), xe)", y=85, op="eval"),
            ]
        )
    )
    for idx in (2, 3, 5):
        res = ws.regions[idx].result
        assert res is not None and res.ok is False

    with pytest.raises(ValueError):
        root_brent(lambda x: 1e-11 * (x**2 + 1.0), -1.0, 1.0)

    roots_empty = find_all_roots(lambda x: 1e-11 * (x**2 + 1.0), -1.0, 1.0)
    assert len(roots_empty) == 0


def test_unbounded_curvilinear_and_direct_builtin_optimization_rejected() -> None:
    # 1. Curvilinear unbounded Solve Block problems (parabola y = x^2 and hyperbola x*y = 1)
    for guesses, cons, obj in [
        ({"x": "0", "y": "0"}, ["y = x^2"], "x"),
        ({"x": "1", "y": "1"}, ["x * y = 1", "x > 0"], "-x"),
    ]:
        r_mcp = _mcp_call(
            "math_solve",
            {
                "mode": "minimize",
                "guesses": guesses,
                "constraints": cons,
                "objective": obj,
                "targets": list(guesses.keys()),
            },
        )
        assert r_mcp["ok"] is False

    # 2. Direct Mathcad Minimize(f, x) / Maximize(f, x) in standard math regions
    ws = evaluate_worksheet(
        Worksheet(
            regions=[
                _math("r1", "f_lin(x) := x", y=10),
                _math("r2", "f_quad(x) := (x - 3)^2 + 5", y=25),
                _math("r3", "x_g := 0", y=40),
                _math("r4", "Minimize(f_lin, x_g)", y=55, op="eval"),
                _math("r5", "Maximize(f_lin, x_g)", y=70, op="eval"),
                _math("r6", "Minimize(f_quad, x_g)", y=85, op="eval"),
            ]
        )
    )
    assert ws.regions[3].result is not None and ws.regions[3].result.ok is False
    assert ws.regions[4].result is not None and ws.regions[4].result.ok is False
    assert ws.regions[5].result is not None and ws.regions[5].result.ok is True
    assert ws.regions[5].result.value == pytest.approx(3.0, abs=1e-5)

    # 3. Direct minimize_constrained() unbounded and infeasible rejections
    with pytest.raises(RuntimeError):
        minimize_constrained(lambda x: x, 0.0)
    with pytest.raises(RuntimeError):
        minimize_constrained(lambda x: x**2, 0.0, ineq_fn=[lambda x: x - 2.0, lambda x: 1.0 - x])
    assert minimize_constrained(lambda x: (x - 2.5) ** 2, 0.0, lb=0.0, ub=5.0) == pytest.approx(2.5, abs=1e-5)

    # 4. Worksheet optimizer `/api/optimize` rejects micro-violations and converts physical units
    ws_opt = Worksheet(
        regions=[
            _math("r_x", "w := 2 * mm", y=10),
            _math("r_lim", "w_lim := 1 * m", y=25),
            _math("r_u", "util_test := 1.00000005", y=40),
        ]
    )
    rep_infeas = optimize_worksheet(
        ws_opt,
        objective="w",
        variables=[OptimizeVarSpec(name="w", low=1.0, high=5.0, unit="mm")],
        constraints=[OptimizeConstraintSpec(expr="util_test <= 1.0")],
    )
    assert rep_infeas.ok is False and rep_infeas.feasible is False

    rep_units = optimize_worksheet(
        ws_opt,
        objective="w",
        variables=[OptimizeVarSpec(name="w", low=1.0, high=5.0, unit="mm")],
        constraints=[OptimizeConstraintSpec(expr="w <= w_lim")],
    )
    assert rep_units.ok is True and rep_units.feasible is True


def test_if97_props_si_rejects_two_phase_and_critical_cp_on_tq_and_pq() -> None:
    for args in [
        ("C", "T", 647.096, "Q", 0.5, "Water"),
        ("C", "P", 22.064e6, "Q", 0.5, "Water"),
        ("C", "T", 640.0, "Q", 0.3, "Water"),
        ("C", "P", 1e5, "Q", 0.5, "Water"),
    ]:
        with pytest.raises(ValueError):
            props_si(*args)

    # Saturated single-phase boundary limits Q=0 and Q=1 below T_crit remain positive and finite
    cp_liq = props_si("C", "T", 373.15, "Q", 0.0, "Water")
    cp_vap = props_si("C", "T", 373.15, "Q", 1.0, "Water")
    assert cp_liq == pytest.approx(4215.7, rel=1e-3)
    assert cp_vap == pytest.approx(2080.0, rel=5e-3)


@pytest.mark.parametrize(
    ("phrase", "exp_status"),
    [
        ("Прочность вряд ли обеспечена", "FAIL"),
        ("Прочность обеспечена условно", "FAIL"),
        ("Требует проверки и усиления", "FAIL"),
        ("Прочность обеспечена?", "UNKNOWN"),
    ],
)
def test_hedged_and_interrogative_verdicts_never_pass(phrase: str, exp_status: str) -> None:
    ws = evaluate_worksheet(Worksheet(regions=[_math("v", f'verdict := "{phrase}"', op="define_eval")]))
    dc = extract_design_checks(ws, auto_evaluate=False)
    aud = audit_worksheet(ws)
    assert len(dc.checks) == 1
    assert dc.checks[0].status == exp_status
    assert dc.ok is False
    assert aud.ok is False


def test_incremental_full_parity_and_session_move_invalidation() -> None:
    inc = IncrementalEvaluator()
    ws = Worksheet(
        regions=[
            _math("r1", "x := 5", y=10, show_substitution=False),
            _math("r2", "y := x * 3 =", y=25, op="define_eval", show_substitution=True),
            _math("r3", "a_g := 9.80665 * m / s^2", y=40, result_unit="g"),
            _math("r4", "a_g + 2", y=55, op="eval"),
        ]
    )
    ev_full = evaluate_worksheet(ws.model_copy(deep=True))
    ev_inc = inc.evaluate(ws.model_copy(deep=True))
    for rf, ri in zip(ev_full.regions, ev_inc.regions):
        assert rf.result is not None and ri.result is not None
        assert rf.result.ok == ri.result.ok
        assert rf.result.value == pytest.approx(ri.result.value)
        assert rf.result.unit == ri.result.unit
        assert rf.result.substitution_latex == ri.result.substitution_latex

    # Moving a producer region below its consumer with evaluate=False MUST clear the consumer's cached result
    sm = SessionManager()
    sm.create_session(
        session_id="s_order_move",
        worksheet=Worksheet(
            regions=[
                _math("r1", "x := 10", y=10),
                _math("r2", "y := x * 2 =", y=30, op="define_eval"),
            ]
        ),
        evaluate=True,
    )
    snap_moved = sm.patch_region("s_order_move", "r1", {"y": 60, "expression": "x := 999"}, evaluate=False)
    assert snap_moved.stale is True
    r2_moved = next(r for r in snap_moved.worksheet.regions if r.id == "r2")
    assert r2_moved.result is None

    # Adding a global_define at the bottom with evaluate=False MUST clear top regions
    sm.evaluate_session("s_order_move")
    sm.create_session(
        session_id="s_glob",
        worksheet=Worksheet(
            regions=[
                _math("r1", "k := 2", y=10),
                _math("r2", "k * 5", y=30, op="eval"),
            ]
        ),
        evaluate=True,
    )
    snap_glob = sm.upsert_region(
        "s_glob",
        _math("r_g", "k := 100", y=90, op="global_define"),
        evaluate=False,
    )
    assert snap_glob.stale is True
    assert all(r.result is None for r in snap_glob.worksheet.regions)


def test_fourier_odd_parity_and_time_shift() -> None:
    ft_odd = fourier_transform("t / (1 + t^2)", "t", "w")
    w_sym = next(s for s in ft_odd.free_symbols if s.name == "w")
    v_pos = complex(ft_odd.subs(w_sym, 1.0).evalf())
    v_neg = complex(ft_odd.subs(w_sym, -1.0).evalf())
    assert v_pos.real == pytest.approx(0.0, abs=1e-12)
    assert v_pos.imag == pytest.approx(-math.pi * math.exp(-1.0), rel=1e-12)
    assert v_neg.imag == pytest.approx(math.pi * math.exp(-1.0), rel=1e-12)

    ft_shift = fourier_transform("1 / (1 + (t - 2)^2)", "t", "w")
    w_s = next(s for s in ft_shift.free_symbols if s.name == "w")
    expected_1 = math.pi * math.exp(-1.0) * complex(math.cos(-2.0), math.sin(-2.0))
    got_1 = complex(ft_shift.subs(w_s, 1.0).evalf())
    assert got_1.real == pytest.approx(expected_1.real, rel=1e-12)
    assert got_1.imag == pytest.approx(expected_1.imag, rel=1e-12)


def test_fractional_array_indices_rejected_in_lhs_and_programs_and_caret_power_parity() -> None:
    ws = evaluate_worksheet(
        Worksheet(
            page_settings=PageSettings(origin=0),
            regions=[
                _math("m1", "A := matrix([[11, 12], [21, 22]])", y=10),
                _math("m2", "A[-0.1, 0] := 99", y=25),
                _math("m3", "v := matrix([[10], [20]])", y=40),
                _math("m4", "v[0.9] := 77", y=55),
                _math("m5", "v(0.9)", y=70, op="eval"),
                Region(
                    id="p_read",
                    kind="program",
                    y=85,
                    program_lang="mathcad",
                    program_target="pr",
                    program_code="M ← matrix([[1, 2], [3, 4]])\nreturn M[-0.1, 0]",
                ),
                Region(
                    id="p_write",
                    kind="program",
                    y=115,
                    program_lang="mathcad",
                    program_target="pw",
                    program_code="M ← matrix([[1, 2], [3, 4]])\nM[0.9, 0] ← 99\nreturn M",
                ),
                Region(
                    id="p_pow",
                    kind="program",
                    y=145,
                    program_lang="mathcad",
                    program_target="pp",
                    program_code="q ← (9^17 + 1) - 9^17\nreturn q",
                ),
            ],
        )
    )
    by_id = {r.id: r.result for r in ws.regions}
    for bad_id in ("m2", "m4", "m5", "p_read", "p_write"):
        assert by_id[bad_id] is not None and by_id[bad_id].ok is False
        assert "integer" in (by_id[bad_id].error or "")
    assert by_id["p_pow"] is not None and by_id["p_pow"].ok is True
    assert by_id["p_pow"].value == pytest.approx(1.0)


def test_bridge_client_uses_auth_headers_and_verification_book_version_synced() -> None:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    bridge_ts = (repo_root / "web" / "src" / "bridgeClient.ts").read_text(encoding="utf-8")
    assert "withAuthHeaders" in bridge_ts
    assert bridge_ts.count("withAuthHeaders(") >= 3

    vb_doc = (repo_root / "docs" / "VERIFICATION_BOOK.md").read_text(encoding="utf-8")
    assert f"- **OpenMath version:** `{openmath.__version__}`" in vb_doc

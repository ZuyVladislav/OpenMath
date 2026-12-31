"""Strict GO regression suite for OpenMath Studio v0.9.6 (5 PARTIAL P0 + 5 NEW-P0).

Covers every mathematical invariance, stability, normative-audit, ODE, caching, live-session,
and complex-arithmetic counterexample across the engine, REST API, and MCP dispatcher:
- P0-01: Shift/scale/unit-invariant Solve Block verification (`+100000`, `+100`, `+1*m`,
  strict inequalities `x > 0; x < 0`, micro-intervals `2e-14..1e-14`, `0*m` vs `0*mm` guess
  unit invariance) and scale-invariant `root()` rejection of `1e-9*(x^2 + 1)`.
- NEW-P0-01: Unbounded optimization (`Minimize(x)`, `Maximize(x)`, `Maximize(x)` with `x>=0`,
  `Minimize(x)` with `x<=0`, saddle/concave `Minimize(-x^2)`) rejected in engine, REST, and MCP.
- P0-02: IAPWS-IF97 critical-point singularity (`647.096 K, 22.064 MPa` and `±5 Pa`),
  two-phase/spinodal `(T, D)` (`640 K, 300 kg/m^3`), and exact forward `(T, D) -> P` vs
  inverse `(T, P) -> D` consistency across Regions 1/2/3/5 (`650 K, 1/10 kg/m^3`).
- P0-04 / P0-05 / NEW-P0-02: Qualified/partial Russian verdicts, `UNKNOWN` blocking overall
  audit `ok=False`, strict float64 threshold (`0` overshoot tolerance), negative utilization
  message, and dimensional/complex/NaN normative coefficients recorded as `ERROR` checks.
- P0-07: Unsolvable nonlinear ODE `(y')^2 + 1e-8 = 0`, linearly dependent 2-ODE system
  (`x'+y'=1; 2*x'+2*y'=2`), and independent dense-trajectory residual verification.
- NEW-P0-03 / NEW-P0-04: Incremental cache parity (`alias_role`, deep copy isolation,
  `ORIGIN` invalidation) and Live Session `replace_worksheet(..., evaluate=False)` invalidation
  on `ORIGIN` change and client-tampered cached results.
- NEW-P0-05: Complex linear algebra (`A^-1*B`, `lsolve(A, B)`) preserving physically significant
  imaginary components (`5e13 + 0.5i`) identically in internal env, `raw_value`, REST, and MCP.
"""

from __future__ import annotations

import json
import math

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet
from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.iapws_if97 import p_sat, props_si, t_sat
from openmath.engine.incremental import IncrementalEvaluator
from openmath.mcp_server import handle_jsonrpc_message
from openmath.models import EvalResult, Region, Worksheet
from openmath.server import create_app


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
    payload = rpc["result"]["content"][0]["text"]
    return json.loads(payload)


# ---------------------------------------------------------------------------
# P0-01: Shift/scale/unit-invariant Solve Block & root()
# ---------------------------------------------------------------------------


class TestP001InvariantSolveAndRoot:
    @pytest.mark.parametrize(
        ("mode", "obj", "guesses", "constrs", "targets"),
        [
            # Strict inequalities
            ("find", "", {"x": "0"}, ["x > 0", "x < 0"], ["x"]),
            ("minimize", "x", {"x": "0"}, ["x > 0", "x < 0"], ["x"]),
            ("maximize", "x", {"x": "0"}, ["x > 0", "x < 0"], ["x"]),
            # Constant-shift bypasses
            ("find", "", {"x": "1.5"}, ["100000 + x >= 100002", "100000 + x <= 100001"], ["x"]),
            ("minimize", "x", {"x": "1.5"}, ["100000 + x >= 100002", "100000 + x <= 100001"], ["x"]),
            ("maximize", "x", {"x": "1.5"}, ["100000 + x >= 100002", "100000 + x <= 100001"], ["x"]),
            ("find", "", {"x": "0"}, ["x^2 + 0.001 + 100 = 100"], ["x"]),
            ("minimize", "x", {"x": "0"}, ["x^2 + 0.001 + 100 = 100"], ["x"]),
            ("maximize", "x", {"x": "0"}, ["x^2 + 0.001 + 100 = 100"], ["x"]),
            # Micro-interval contradictions
            ("find", "", {"x": "1.5e-14"}, ["x >= 2e-14", "x <= 1e-14"], ["x"]),
            ("minimize", "x", {"x": "1.5e-14"}, ["x >= 2e-14", "x <= 1e-14"], ["x"]),
            ("maximize", "x", {"x": "1.5e-14"}, ["x >= 2e-14", "x <= 1e-14"], ["x"]),
            # Dimensional constant-shift bypass
            ("find", "", {"w": "1.5 * um"}, ["w + 1 * m >= 1 * m + 2 * um", "w + 1 * m <= 1 * m + 1 * um"], ["w"]),
            ("minimize", "w", {"w": "1.5 * um"}, ["w + 1 * m >= 1 * m + 2 * um", "w + 1 * m <= 1 * m + 1 * um"], ["w"]),
            # Initial-guess unit invariance (`0*m` vs `0*mm`)
            ("find", "", {"x": "0 * mm"}, ["x^2 + (0.1 * mm)^2 = 0 * mm^2"], ["x"]),
            ("find", "", {"x": "0 * m"}, ["x^2 + (0.1 * mm)^2 = 0 * mm^2"], ["x"]),
            ("find", "", {"x": "1 * m"}, ["x^2 + (0.1 * mm)^2 = 0 * mm^2"], ["x"]),
        ],
    )
    def test_infeasible_counterexamples_rejected_in_engine_rest_mcp(
        self,
        mode: str,
        obj: str,
        guesses: dict[str, str],
        constrs: list[str],
        targets: list[str],
    ) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb",
                    kind="solve",
                    solve_mode=mode,  # type: ignore[arg-type]
                    objective=obj,
                    guesses=guesses,
                    constraints=constrs,
                    targets=targets,
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is False

        client = TestClient(create_app())
        r_rest = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
        assert r_rest.status_code == 200
        assert r_rest.json()["regions"][0]["result"]["ok"] is False

        mcp_res = _mcp_call(
            "math_solve",
            {
                "mode": mode,
                "objective": obj,
                "guesses": guesses,
                "constraints": constrs,
                "targets": targets,
            },
        )
        assert mcp_res["ok"] is False

    def test_feasible_shifted_and_strict_systems_still_pass(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_ok1",
                    kind="solve",
                    solve_mode="find",
                    guesses={"w": "1.2 * um"},
                    constraints=["w + 1 * m >= 1 * m + 1 * um", "w + 1 * m <= 1 * m + 2 * um"],
                    targets=["w"],
                ),
                Region(
                    id="sb_ok2",
                    kind="solve",
                    solve_mode="find",
                    guesses={"x": "1"},
                    constraints=["x^2 = 4", "x > 0"],
                    targets=["x"],
                ),
                Region(
                    id="sb_ok3",
                    kind="solve",
                    solve_mode="minimize",
                    objective="x",
                    guesses={"x": "5"},
                    constraints=["x >= 2", "x <= 10"],
                    targets=["x"],
                ),
            ]
        )
        ev = evaluate_worksheet(ws)
        for r in ev.regions:
            assert r.result is not None and r.result.ok is True, f"Failed on feasible {r.id}: {r.result}"
        assert ev.regions[1].result is not None
        assert ev.regions[1].result.solved_variables["x"]["value"] == pytest.approx(2.0, abs=1e-5)
        assert ev.regions[2].result is not None
        assert ev.regions[2].result.solved_variables["x"]["value"] == pytest.approx(2.0, abs=1e-5)

    def test_root_rejects_scaled_positive_definite_functions_all_forms(self) -> None:
        cases = [
            [("r0", "x := 0"), ("r1", "root(1e-9 * (x^2 + 1), x)")],
            [("r1", "root(1e-9 * (u^2 + 1), u, -1, 1)")],
            [("r0", "f(t) := 1e-9 * (t^2 + 1)"), ("r1", "root(f, 0)")],
            [("r0", "f(t) := 1e-9 * (t^2 + 1)"), ("r1", "root(f, -1, 1)")],
            [("r1", "root(1e-16 * (u^2 + 1), u, -1, 1)")],
        ]
        for exprs in cases:
            ws = Worksheet(regions=[_math(rid, ex, y=10.0 * (i + 1), op="eval" if rid == "r1" else "define") for i, (rid, ex) in enumerate(exprs)])
            ev = evaluate_worksheet(ws)
            assert ev.regions[-1].result is not None and ev.regions[-1].result.ok is False, (
                f"Expected root() rejection for {exprs}, got {ev.regions[-1].result}"
            )

        # Valid scaled roots (simple & tangent) must still succeed accurately
        s_ok = (
            Sheet("Valid Scaled Roots")
            .define("x := 0")
            .eval("root(1e-9 * (x - 0.5), x)")
            .eval("root(1e-9 * (u - 0.5), u, -1, 1)")
            .define("g(t) := 1e-9 * (t - 0.5)")
            .eval("root(g, 0)")
            .eval("root(g, -1, 1)")
            .evaluate()
        )
        for idx in (1, 2, 4, 5):
            res = s_ok.worksheet.regions[idx].result
            assert res is not None and res.ok is True
            assert res.value == pytest.approx(0.5, abs=1e-7)


# ---------------------------------------------------------------------------
# NEW-P0-01: Unbounded optimization must NEVER false-PASS
# ---------------------------------------------------------------------------


class TestNewP001UnboundedOptimization:
    @pytest.mark.parametrize(
        ("mode", "obj", "guesses", "constrs"),
        [
            ("maximize", "x", {"x": "1"}, []),
            ("minimize", "x", {"x": "1"}, []),
            ("maximize", "x", {"x": "1"}, ["x >= 0"]),
            ("minimize", "x", {"x": "-1"}, ["x <= 0"]),
            ("minimize", "-x^2", {"x": "0"}, []),
            ("maximize", "x + y", {"x": "1", "y": "1"}, ["x - y = 0"]),
        ],
    )
    def test_unbounded_optimization_rejected_in_engine_rest_mcp(
        self,
        mode: str,
        obj: str,
        guesses: dict[str, str],
        constrs: list[str],
    ) -> None:
        targets = list(guesses.keys())
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_unb",
                    kind="solve",
                    solve_mode=mode,  # type: ignore[arg-type]
                    objective=obj,
                    guesses=guesses,
                    constraints=constrs,
                    targets=targets,
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is False, (
            f"Unbounded {mode}({obj}) with {constrs} falsely passed: {ev.regions[0].result}"
        )

        client = TestClient(create_app())
        r_rest = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
        assert r_rest.status_code == 200
        assert r_rest.json()["regions"][0]["result"]["ok"] is False

        mcp_res = _mcp_call(
            "math_solve",
            {"mode": mode, "objective": obj, "guesses": guesses, "constraints": constrs, "targets": targets},
        )
        assert mcp_res["ok"] is False

    def test_bounded_unconstrained_and_constrained_optima_pass(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="opt1",
                    kind="solve",
                    solve_mode="minimize",
                    objective="(x - 3)^2 + 5",
                    guesses={"x": "0"},
                    constraints=[],
                    targets=["x"],
                ),
                Region(
                    id="opt2",
                    kind="solve",
                    solve_mode="maximize",
                    objective="-(x - 2)^2 + 10",
                    guesses={"x": "0"},
                    constraints=[],
                    targets=["x"],
                ),
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is True
        assert ev.regions[0].result.solved_variables["x"]["value"] == pytest.approx(3.0, abs=1e-5)
        assert ev.regions[1].result is not None and ev.regions[1].result.ok is True
        assert ev.regions[1].result.solved_variables["x"]["value"] == pytest.approx(2.0, abs=1e-5)


# ---------------------------------------------------------------------------
# P0-02: IAPWS-IF97 stability, critical point & (T, D) <-> (T, P) consistency
# ---------------------------------------------------------------------------


class TestP002IF97StabilityAndConsistency:
    def test_critical_point_and_neighborhood_never_return_negative_cp(self) -> None:
        # Exact critical point: Cp diverges -> must raise ValueError (never -7.698e14)
        with pytest.raises(ValueError):
            props_si("C", "T", 647.096, "P", 22.064e6, "Water")

        # Near-critical stable points (22063995 Pa, 22064005 Pa): must return positive distinct Cp (or raise)
        cp_lo = props_si("C", "T", 647.096, "P", 22063995.0, "Water")
        cp_hi = props_si("C", "T", 647.096, "P", 22064005.0, "Water")
        assert math.isfinite(cp_lo) and cp_lo > 0.0
        assert math.isfinite(cp_hi) and cp_hi > 0.0
        assert cp_lo != cp_hi

        # Verify critical-point rejection via REST and MCP
        ws = Worksheet(regions=[_math("r_cp", 'PropsSI("C", "T", 647.096*K, "P", 22.064*MPa, "Water")', op="eval")])
        client = TestClient(create_app())
        r_rest = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
        assert r_rest.status_code == 200
        assert r_rest.json()["regions"][0]["result"]["ok"] is False

        mcp_res = _mcp_call(
            "math_evaluate",
            {"worksheet": ws.model_dump(mode="json")},
        )
        assert mcp_res["ok"] is False
        assert mcp_res["worksheet"]["regions"][0]["result"]["ok"] is False

    def test_two_phase_td_never_evaluates_spinodal_negative_cp(self) -> None:
        # (640 K, 300 kg/m^3) is strictly inside Region 4 saturation dome (rho_g ~ 177.4 < 300 < rho_f ~ 481.6)
        with pytest.raises(ValueError):
            props_si("C", "T", 640.0, "D", 300.0, "Water")

        # Two-phase pressure must equal exact saturation pressure p_sat(640 K), not spinodal 20.255 MPa
        p_2ph = props_si("P", "T", 640.0, "D", 300.0, "Water")
        assert p_2ph == pytest.approx(p_sat(640.0) * 1e6, rel=1e-12)
        q_2ph = props_si("Q", "T", 640.0, "D", 300.0, "Water")
        assert 0.0 < q_2ph < 1.0

    @pytest.mark.parametrize(
        ("t_k", "rho"),
        [
            (650.0, 1.0),
            (650.0, 10.0),
            (650.0, 200.0),
            (650.0, 500.0),
            (400.0, 1.0),
            (400.0, 950.0),
            (1500.0, 1.0),
        ],
    )
    def test_forward_td_and_inverse_tp_density_consistency(self, t_k: float, rho: float) -> None:
        p_pa = props_si("P", "T", t_k, "D", rho, "Water")
        rho_back = props_si("D", "T", t_k, "P", p_pa, "Water")
        assert rho_back == pytest.approx(rho, rel=1e-7)
        cp_val = props_si("C", "T", t_k, "D", rho, "Water")
        assert math.isfinite(cp_val) and cp_val > 0.0

    def test_saturation_lower_bound_roundtrip_273_15K(self) -> None:
        ps = p_sat(273.15)
        ts = t_sat(ps)
        assert ts == pytest.approx(273.15, abs=1e-6)


# ---------------------------------------------------------------------------
# P0-04 / P0-05 / NEW-P0-02: Strict normative verdicts, float64 checks & invalid coefficients
# ---------------------------------------------------------------------------


class TestP004P005NewP002ChecksAndAudit:
    @pytest.mark.parametrize(
        ("phrase", "expected_status", "expected_ok"),
        [
            ("Прочность не обеспечена", "FAIL", False),
            ("Недопустимо", "FAIL", False),
            ("нарушено", "FAIL", False),
            ("неудовлетворительно", "FAIL", False),
            ("брак", "FAIL", False),
            ("Прочность обеспечена только на 70%", "FAIL", False),
            ("Условие выполнено частично", "FAIL", False),
            ("Прочность обеспечена, запас отсутствует", "FAIL", False),
            ("Прочность не была обеспечена", "FAIL", False),
            ("Исходные данные", "UNKNOWN", False),
            ("Нагрузка не превышает норму", "PASS", True),
        ],
    )
    def test_textual_verdict_classification_and_audit_ok(
        self, phrase: str, expected_status: str, expected_ok: bool
    ) -> None:
        ws = Worksheet(regions=[_math("v", f'verdict := "{phrase}"', op="define_eval")])
        chk = extract_design_checks(ws)
        assert len(chk.checks) == 1
        assert chk.checks[0].status == expected_status
        assert chk.ok is expected_ok

        aud = audit_worksheet(ws)
        assert aud.ok is expected_ok

    def test_zero_tolerance_float64_utilization_and_safety_factor(self) -> None:
        ws_fail = Worksheet(
            regions=[
                _math("u1", "util_1 := 1.0000004", y=10, op="define"),
                _math("u2", "util_2 := 1.0000000005", y=25, op="define"),
                _math("u3", "util_3 := 1.0000000000000002", y=40, op="define"),
                _math("u4", "util_neg := -0.01", y=55, op="define"),
                _math("k1", "k_safety_1 := 0.9999996", y=70, op="define"),
                _math("k2", "k_safety_2 := 0.9999999995", y=85, op="define"),
            ]
        )
        rep = extract_design_checks(ws_fail)
        assert rep.total_checks == 6
        assert rep.failed == 6
        assert rep.ok is False
        by_lbl = {c.label: c for c in rep.checks}
        assert all(c.status == "FAIL" for c in rep.checks)
        assert "> 100%" not in by_lbl["util_neg"].message
        assert "< 0%" in by_lbl["util_neg"].message

        ws_ok = Worksheet(
            regions=[
                _math("u_ok", "util := 1.0", y=10, op="define"),
                _math("k_ok", "k_safety := 1.0", y=25, op="define"),
            ]
        )
        rep_ok = extract_design_checks(ws_ok)
        assert rep_ok.total_checks == 2 and rep_ok.passed == 2 and rep_ok.ok is True

    @pytest.mark.parametrize(
        "expr",
        [
            "util := 1.3 * m",
            "util := 1.1 + 1i",
            "k_safety := 0.5 * m",
            "k_safety := 2.0 + 0.5i",
        ],
    )
    def test_invalid_normative_coefficients_never_silently_disappear(self, expr: str) -> None:
        ws = Worksheet(regions=[_math("r_bad", expr, op="define_eval")])
        chk = extract_design_checks(ws)
        assert chk.total_checks == 1
        assert chk.errors == 1
        assert chk.checks[0].status == "ERROR"
        assert chk.ok is False

        aud = audit_worksheet(ws)
        assert aud.ok is False

        mcp_res = _mcp_call("design_checks", {"worksheet": ws.model_dump(mode="json")})
        assert mcp_res["passed"] is False
        assert mcp_res["report"]["total_checks"] == 1
        assert mcp_res["report"]["errors"] == 1


# ---------------------------------------------------------------------------
# P0-07: Strict Odesolve (unsolvable nonlinear ODE & linearly dependent system)
# ---------------------------------------------------------------------------


class TestP007OdesolveStrictVerification:
    def test_unsolvable_nonlinear_ode_rejected(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="ode_nl",
                    kind="solve",
                    solve_mode="odesolve",
                    constraints=["(y'(t))^2 + 1e-8 = 0", "y(0) = 0"],
                    targets=["y(t)", "1"],
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is False

    def test_linearly_dependent_ode_system_rejected(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="ode_dep",
                    kind="solve",
                    solve_mode="odesolve",
                    constraints=[
                        "x'(t) + y'(t) = 1",
                        "2 * x'(t) + 2 * y'(t) = 2",
                        "x(0) = 0",
                        "y(0) = 0",
                    ],
                    targets=["x(t)", "y(t)", "1"],
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is False

    def test_valid_coupled_harmonic_ode_passes_independent_residual_check(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="ode_harm",
                    kind="solve",
                    solve_mode="odesolve",
                    constraints=["x'(t) = y(t)", "y'(t) = -x(t)", "x(0) = 1", "y(0) = 0"],
                    targets=["x(t)", "y(t)", "1"],
                ),
                _math("r_x", "x(1)", y=80, op="eval"),
                _math("r_y", "y(1)", y=100, op="eval"),
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is True
        assert ev.regions[1].result is not None and ev.regions[1].result.value == pytest.approx(math.cos(1.0), abs=1e-4)
        assert ev.regions[2].result is not None and ev.regions[2].result.value == pytest.approx(-math.sin(1.0), abs=1e-4)


# ---------------------------------------------------------------------------
# NEW-P0-03 / NEW-P0-04: Incremental cache & Live Session invalidation
# ---------------------------------------------------------------------------


class TestNewP003NewP004CacheAndSessionParity:
    def test_incremental_alias_role_change_and_mutation_isolation(self) -> None:
        inc = IncrementalEvaluator()
        ws = Worksheet(regions=[_math("u", "util := 1.5", op="define_eval", alias="util", alias_role="input")])
        ev1 = inc.evaluate(ws)
        assert extract_design_checks(ev1, auto_evaluate=False).ok is True

        # Mutate returned result in-place -> must NOT poison incremental cache
        assert ev1.regions[0].result is not None
        ev1.regions[0].result.value = 999.0
        ev1_again = inc.evaluate(ws)
        assert ev1_again.regions[0].result is not None
        assert ev1_again.regions[0].result.value == pytest.approx(1.5)

        # Flip alias_role input -> output: incremental and full MUST yield identical Design Checks & Audit
        ws.regions[0].alias_role = "output"
        ev_inc = inc.evaluate(ws)
        ev_full = evaluate_worksheet(ws)
        assert ev_inc.regions[0].alias_role == "output"
        chk_inc = extract_design_checks(ev_inc, auto_evaluate=False)
        chk_full = extract_design_checks(ev_full, auto_evaluate=False)
        assert chk_inc.ok is False and chk_full.ok is False
        assert chk_inc.failed == chk_full.failed == 1

    def test_incremental_origin_change_invalidates_cache(self) -> None:
        inc = IncrementalEvaluator()
        ws = Worksheet(
            regions=[
                _math("r_a", "A := matrix([[11, 12], [21, 22]])", y=10, op="define"),
                _math("r_b", "A[1, 1]", y=30, op="eval"),
            ]
        )
        ws.page_settings.origin = 0
        ev0 = inc.evaluate(ws)
        assert ev0.regions[1].result is not None and ev0.regions[1].result.value == pytest.approx(22.0)

        ws.page_settings.origin = 1
        ev1 = inc.evaluate(ws)
        assert ev1.regions[1].result is not None and ev1.regions[1].result.value == pytest.approx(11.0)

    def test_live_session_replace_invalidates_on_origin_change_and_tampered_result(self) -> None:
        client = TestClient(create_app())
        ws = Worksheet(
            regions=[
                _math("r_a", "A := matrix([[11, 12], [21, 22]])", y=10, op="define"),
                _math("r_b", "A[1, 1]", y=30, op="eval"),
            ]
        )
        ws.page_settings.origin = 0
        r_create = client.post("/api/sessions", json={"worksheet": ws.model_dump(mode="json"), "evaluate": True})
        assert r_create.status_code == 200
        snap = r_create.json()
        sid = snap["session_id"]
        assert snap["stale"] is False
        assert snap["worksheet"]["regions"][1]["result"]["value"] == pytest.approx(22.0)

        # Change ORIGIN 0 -> 1 with evaluate=False: MUST mark stale=True and clear cached 22
        ws_mod = Worksheet.model_validate(snap["worksheet"])
        ws_mod.page_settings.origin = 1
        r_rep = client.put(
            f"/api/sessions/{sid}/worksheet",
            json={"worksheet": ws_mod.model_dump(mode="json"), "evaluate": False},
        )
        assert r_rep.status_code == 200
        snap2 = r_rep.json()
        assert snap2["stale"] is True
        assert snap2["worksheet"]["regions"][1]["result"] is None

        # Evaluate at ORIGIN=1 -> 11
        r_ev = client.post(f"/api/sessions/{sid}/evaluate")
        assert r_ev.status_code == 200
        snap3 = r_ev.json()
        assert snap3["stale"] is False
        assert snap3["worksheet"]["regions"][1]["result"]["value"] == pytest.approx(11.0)

        # Tampered client-supplied result (123 for unchanged 2*2) MUST NOT persist with stale=False
        ws_t = Worksheet(regions=[_math("r_m", "2 * 2", y=10, op="eval")])
        r_c2 = client.post("/api/sessions", json={"worksheet": ws_t.model_dump(mode="json"), "evaluate": True})
        sid2 = r_c2.json()["session_id"]
        ws_tampered = Worksheet.model_validate(r_c2.json()["worksheet"])
        ws_tampered.regions[0].result = EvalResult(ok=True, value=123.0, display_value="123")
        r_rep2 = client.put(
            f"/api/sessions/{sid2}/worksheet",
            json={"worksheet": ws_tampered.model_dump(mode="json"), "evaluate": False},
        )
        assert r_rep2.status_code == 200
        snap_t = r_rep2.json()
        assert snap_t["stale"] is True
        assert snap_t["worksheet"]["regions"][0]["result"] is None


# ---------------------------------------------------------------------------
# NEW-P0-05: Complex linear algebra preserves physically significant imaginary part
# ---------------------------------------------------------------------------


class TestNewP005ComplexComponentPreservation:
    def test_large_real_small_imag_preserved_in_env_raw_value_rest_and_mcp(self) -> None:
        ws = Worksheet(
            regions=[
                _math("r_a", "A := matrix([[1, -1], [1, 1]])", y=10, op="define"),
                _math("r_b", "B := matrix([[10^14], [1i]])", y=25, op="define"),
                _math("r_x", "X := A^-1 * B", y=40, op="define_eval"),
                _math("r_y", "Y := lsolve(A, B)", y=55, op="define_eval"),
                _math("r_x_im", "Im(X[0, 0])", y=70, op="eval"),
                _math("r_y_im", "Im(Y[0, 0])", y=85, op="eval"),
                _math("r_res_x", "Im((A * X - B)[1, 0])", y=100, op="eval"),
                _math("r_res_y", "Im((A * Y - B)[1, 0])", y=115, op="eval"),
            ]
        )
        ev = evaluate_worksheet(ws)
        by_id = {r.id: r.result for r in ev.regions}

        # Internal values & residuals
        assert by_id["r_x_im"] is not None and by_id["r_x_im"].value == pytest.approx(0.5, abs=1e-12)
        assert by_id["r_y_im"] is not None and by_id["r_y_im"].value == pytest.approx(0.5, abs=1e-12)
        assert by_id["r_res_x"] is not None and abs(by_id["r_res_x"].value) < 1e-12
        assert by_id["r_res_y"] is not None and abs(by_id["r_res_y"].value) < 1e-12

        # Serialized value & raw_value must match internal 5e13 + 0.5i and -5e13 + 0.5i
        for rid in ("r_x", "r_y"):
            res = by_id[rid]
            assert res is not None and res.ok is True
            for val_attr in (res.value, res.raw_value):
                assert isinstance(val_attr, list) and len(val_attr) == 2
                c0 = val_attr[0][0]
                c1 = val_attr[1][0]
                assert isinstance(c0, dict) and isinstance(c1, dict)
                assert c0["real"] == pytest.approx(5e13, rel=1e-12)
                assert c0["imag"] == pytest.approx(0.5, abs=1e-12)
                assert c1["real"] == pytest.approx(-5e13, rel=1e-12)
                assert c1["imag"] == pytest.approx(0.5, abs=1e-12)

        # Verify identical serialization via REST /api/evaluate and MCP math_evaluate
        client = TestClient(create_app())
        r_rest = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
        assert r_rest.status_code == 200
        rest_regs = {r["id"]: r["result"] for r in r_rest.json()["regions"]}
        for rid in ("r_x", "r_y"):
            assert rest_regs[rid]["value"][0][0]["imag"] == pytest.approx(0.5, abs=1e-12)
            assert rest_regs[rid]["raw_value"][0][0]["imag"] == pytest.approx(0.5, abs=1e-12)

        mcp_res = _mcp_call("math_evaluate", {"worksheet": ws.model_dump(mode="json")})
        assert mcp_res["ok"] is True
        mcp_regs = {r["id"]: r["result"] for r in mcp_res["worksheet"]["regions"]}
        for rid in ("r_x", "r_y"):
            assert mcp_regs[rid]["value"][0][0]["imag"] == pytest.approx(0.5, abs=1e-12)
            assert mcp_regs[rid]["raw_value"][0][0]["imag"] == pytest.approx(0.5, abs=1e-12)

        # Verify scalar large-real + small-imag addition preserves imag
        s_add = Sheet("Complex Add").eval("10^14 + 1i").evaluate()
        r_add = s_add.worksheet.regions[0].result
        assert r_add is not None and isinstance(r_add.value, dict)
        assert r_add.value["real"] == pytest.approx(1e14)
        assert r_add.value["imag"] == pytest.approx(1.0)

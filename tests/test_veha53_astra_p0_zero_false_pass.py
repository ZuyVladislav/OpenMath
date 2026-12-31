"""Regression and negative verification suite for Milestone 53 PR #1 (Zero False PASS — P0-01 .. P0-07).

Covers all seven P0 defects with strict negative tests where rejection (`ok=False` or `FAIL`)
is the only acceptable engineering outcome:
- P0-01: Infeasible Solve Blocks (`Find`, `Minimize`, `Maximize`) must fail; only `Minerr` approximates.
- P0-02: Full IAPWS-IF97 Region 3 (Helmholtz) & Region 5 + strict domain bounds (never negative density).
- P0-03: Explicit Pint unit conversion in `PropsSI` and `if97_*` (`1*bar == 100000*Pa`).
- P0-04: Strict Design Checks (`PASS`/`FAIL`/`UNKNOWN`/`ERROR`) without substring false positives.
- P0-05: Unrounded float64 `raw_value` used for normative checks (`util := 1.0000004`, `k_safety := 0.9999996`).
- P0-06: Stable `Region.id` across `.mcdx` round-trip and transactional `Protect Area` unlock.
- P0-07: Coupled ODE systems, strict IC/equation checks, degenerate derivative rejection, and domain bounds in `Odesolve`.
- Independent Verification Book: `verification_extended_500.py` uses official IAPWS-IF97 tabular references.
"""

from __future__ import annotations

import ast
import math
import pathlib

import pytest

from openmath import Sheet
from openmath.area_crypto import AreaDecryptionError, lock_worksheet_area, unlock_worksheet_area
from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.iapws_if97 import _r3_props_trho, props_si, props_tp
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.mcp_server import dispatch_tool_call
from openmath.models import Region, Worksheet
from openmath.units import get_ureg

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# P0-01: Solve Block independent feasibility & residual verification
# ---------------------------------------------------------------------------
class TestP001SolveBlockZeroFalsePass:
    @pytest.mark.parametrize(
        ("mode", "objective"),
        [
            ("find", ""),
            ("minimize", "x"),
            ("maximize", "x"),
        ],
    )
    def test_infeasible_inequality_system_fails(self, mode: str, objective: str) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb1",
                    kind="solve",
                    solve_mode=mode,  # type: ignore[arg-type]
                    objective=objective,
                    guesses={"x": "0"},
                    constraints=["x >= 2", "x <= 1"],
                    targets=["x"],
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        res = ev.regions[0].result
        assert res is not None
        assert res.ok is False, f"{mode} must reject infeasible system `x >= 2; x <= 1`, got {res}"
        assert res.error

    def test_infeasible_system_fails_via_mcp_dispatch(self) -> None:
        out = dispatch_tool_call(
            "math_solve",
            {
                "mode": "find",
                "guesses": {"x": "0"},
                "constraints": ["x >= 2", "x <= 1"],
                "targets": ["x"],
            },
        )
        assert out["ok"] is False

    def test_small_residual_unsolvable_real_equation_fails(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_sq",
                    kind="solve",
                    solve_mode="find",
                    guesses={"x": "0"},
                    constraints=["x^2 + 0.001 = 0"],
                    targets=["x"],
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        res = ev.regions[0].result
        assert res is not None
        assert res.ok is False, f"Real Find must reject `x^2 + 0.001 = 0`, got {res}"

    def test_minerr_explicitly_allows_approximate_solution(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_me",
                    kind="solve",
                    solve_mode="minerr",
                    guesses={"x": "0"},
                    constraints=["x >= 2", "x <= 1"],
                    targets=["x"],
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        res = ev.regions[0].result
        assert res is not None
        assert res.ok is True
        assert res.solved_variables is not None
        val = float(res.solved_variables["x"]["value"])
        assert 1.0 <= val <= 2.0


# ---------------------------------------------------------------------------
# P0-02: IAPWS-IF97 Region 3 & Region 5 official tables + strict domain bounds
# ---------------------------------------------------------------------------
class TestP002IapwsRegion3AndBounds:
    @pytest.mark.parametrize(
        ("T_K", "p_MPa", "rho_ref", "h_ref", "s_ref", "cp_ref", "w_ref"),
        [
            (650.0, 25.5837018, 500.0, 1863.43019, 4.05427273, 13.8935717, 502.005554),
            (650.0, 22.2930643, 200.0, 2375.12401, 4.85438792, 44.6579342, 383.444594),
            (750.0, 78.3095639, 500.0, 2258.68845, 4.46971906, 6.34165359, 760.696041),
        ],
    )
    def test_region3_table33_exact_verification(
        self,
        T_K: float,
        p_MPa: float,
        rho_ref: float,
        h_ref: float,
        s_ref: float,
        cp_ref: float,
        w_ref: float,
    ) -> None:
        d = props_tp(T_K, p_MPa)
        assert d["rho"] > 0.0
        assert abs(d["rho"] - rho_ref) / rho_ref < 1e-6
        assert abs(d["h"] - h_ref) / h_ref < 1e-6
        assert abs(d["s"] - s_ref) / s_ref < 1e-6
        assert abs(d["cp"] - cp_ref) / cp_ref < 1e-6
        assert abs(d["w"] - w_ref) / w_ref < 1e-6

        # Direct Helmholtz forward check (T, rho) -> p
        fwd = _r3_props_trho(T_K, rho_ref)
        assert abs(fwd["p"] - p_MPa) / p_MPa < 1e-7

        # Sheet-level PropsSI verification
        s = Sheet("R3").define_eval(f'rho := PropsSI("D", "T", {T_K}, "P", {p_MPa * 1e6}, "Water")').evaluate()
        assert math.isclose(float(s["rho"]), rho_ref, rel_tol=1e-6)

    @pytest.mark.parametrize(
        ("T_K", "p_MPa", "v_ref", "h_ref", "s_ref", "cp_ref"),
        [
            (1500.0, 0.5, 1.38455090, 5219.76855, 9.65408875, 2.61609445),
            (1500.0, 30.0, 0.0230761299, 5167.23514, 7.72970133, 2.72724317),
            (2000.0, 30.0, 0.0311385219, 6571.22604, 8.53640523, 2.88569882),
        ],
    )
    def test_region5_table42_exact_verification(
        self, T_K: float, p_MPa: float, v_ref: float, h_ref: float, s_ref: float, cp_ref: float
    ) -> None:
        d = props_tp(T_K, p_MPa)
        assert d["rho"] > 0.0
        assert abs(d["v"] - v_ref) / v_ref < 1e-7
        assert abs(d["h"] - h_ref) / h_ref < 1e-7
        assert abs(d["s"] - s_ref) / s_ref < 1e-7
        assert abs(d["cp"] - cp_ref) / cp_ref < 1e-7

    @pytest.mark.parametrize(
        ("T_K", "p_MPa"),
        [
            (250.0, 1.0),      # below triple-point temperature 273.15 K
            (2500.0, 1.0),     # above Region 5 limit 2273.15 K
            (300.0, 0.0),      # zero pressure
            (300.0, -1.0),     # negative pressure
            (300.0, 150.0),    # above 100 MPa
            (1500.0, 60.0),    # above Region 5 limit 50 MPa
        ],
    )
    def test_out_of_domain_states_raise_error(self, T_K: float, p_MPa: float) -> None:
        with pytest.raises(ValueError):
            props_tp(T_K, p_MPa)


# ---------------------------------------------------------------------------
# P0-03: Explicit Pint unit conversion in PropsSI & if97_*
# ---------------------------------------------------------------------------
class TestP003PropsSIUnitConversion:
    def test_props_si_bar_equals_pa_for_water_density(self) -> None:
        u = get_ureg()
        d_bar = props_si("D", "T", 300 * u.K, "P", 1 * u.bar, "Water")
        d_pa = props_si("D", "T", 300 * u.K, "P", 100000 * u.Pa, "Water")
        assert math.isclose(d_bar, d_pa, rel_tol=1e-12)
        assert math.isclose(d_bar, 996.557482, rel_tol=1e-5)

    def test_props_si_worksheet_bar_vs_pa_and_celsius(self) -> None:
        s = (
            Sheet("PropsSI Units")
            .define_eval('rho_bar := PropsSI("D", "T", 300 * K, "P", 1 * bar, "Water")')
            .define_eval('rho_pa := PropsSI("D", "T", 300 * K, "P", 100000 * Pa, "Water")')
            .define_eval('rho_c := PropsSI("D", "T", 26.85 * degC, "P", 1 * bar, "Water")')
            .evaluate()
        )
        assert math.isclose(float(s["rho_bar"]), float(s["rho_pa"]), rel_tol=1e-9)
        assert math.isclose(float(s["rho_bar"]), 996.557482, rel_tol=1e-5)
        assert math.isclose(float(s["rho_c"]), 996.557482, rel_tol=1e-4)

    def test_props_si_rejects_wrong_physical_dimension(self) -> None:
        u = get_ureg()
        with pytest.raises(ValueError, match="Incompatible units"):
            props_si("D", "T", 300 * u.K, "P", 1 * u.m, "Water")

    def test_if97_wrappers_convert_pint_pressure_and_temperature(self) -> None:
        s = (
            Sheet("IF97 Units")
            .define_eval("h_mpa := if97_htp(300 * K, 3 * MPa)")
            .define_eval("h_bar := if97_htp(300 * K, 30 * bar)")
            .define_eval("h_pa := if97_htp(300 * K, 3000000 * Pa)")
            .evaluate()
        )
        assert math.isclose(float(s["h_mpa"]), 115.331273, rel_tol=1e-6)
        assert math.isclose(float(s["h_bar"]), float(s["h_mpa"]), rel_tol=1e-9)
        assert math.isclose(float(s["h_pa"]), float(s["h_mpa"]), rel_tol=1e-9)


# ---------------------------------------------------------------------------
# P0-04: Strict Design Checks without substring false positives
# ---------------------------------------------------------------------------
class TestP004DesignChecksNoFalsePass:
    @pytest.mark.parametrize(
        "text_verdict",
        [
            "Прочность не обеспечена",
            "Недопустимо",
            "Не годен",
            "Условие не выполнено",
            "NOT OK",
        ],
    )
    def test_negative_verdicts_are_fail_and_block_audit(self, text_verdict: str) -> None:
        s = Sheet("Negative Verdict").define_eval(f'state := "{text_verdict}"').evaluate()
        chk = extract_design_checks(s.worksheet, auto_evaluate=False)
        assert chk.ok is False
        assert chk.passed == 0
        assert chk.failed == 1
        assert chk.checks[0].status == "FAIL"

        aud = audit_worksheet(s.worksheet)
        assert aud.ok is False
        assert aud.checks_failed == 1

    def test_arbitrary_russian_text_not_classified_as_pass(self) -> None:
        s = Sheet("Arbitrary Text").define_eval('state := "Исходные данные"').evaluate()
        chk = extract_design_checks(s.worksheet, auto_evaluate=False)
        assert chk.passed == 0
        assert chk.ok is False
        assert chk.unknown == 1
        assert chk.checks[0].status == "UNKNOWN"

        aud = audit_worksheet(s.worksheet)
        assert aud.checks_passed == 0
        assert aud.checks_unknown == 1
        assert any(f.code == "DESIGN_CHECKS_UNKNOWN" for f in aud.findings)

    def test_errored_check_reports_error_status(self) -> None:
        s = Sheet("Errored Check").define_eval("util_err := 1 / 0").evaluate()
        chk = extract_design_checks(s.worksheet, auto_evaluate=False)
        assert chk.ok is False
        assert chk.errors == 1
        assert chk.checks[0].status == "ERROR"


# ---------------------------------------------------------------------------
# P0-05: Unrounded machine float64 values in normative checks
# ---------------------------------------------------------------------------
class TestP005RawValuePrecisionChecks:
    def test_borderline_utilization_and_safety_factor_fail_despite_display_rounding(self) -> None:
        s = (
            Sheet("Borderline Precision")
            .define_eval("util := 1.0000004")
            .define_eval("k_safety := 0.9999996")
            .evaluate()
        )
        # Display shows rounded "1", but raw_value retains exact float64
        r_util = s.worksheet.regions[0].result
        r_sf = s.worksheet.regions[1].result
        assert r_util is not None and r_util.display_value == "1"
        assert r_util.raw_value == pytest.approx(1.0000004, rel=1e-12)
        assert r_sf is not None and r_sf.display_value == "1"
        assert r_sf.raw_value == pytest.approx(0.9999996, rel=1e-12)

        chk = extract_design_checks(s.worksheet, auto_evaluate=False)
        assert chk.ok is False
        assert chk.failed == 2
        assert chk.passed == 0
        by_lbl = {c.label: c for c in chk.checks}
        assert by_lbl["util"].status == "FAIL"
        assert by_lbl["k_safety"].status == "FAIL"


# ---------------------------------------------------------------------------
# P0-06: Stable Region.id in MCDX & transactional Protect Area unlock
# ---------------------------------------------------------------------------
class TestP006ProtectAreaMcdxRoundtrip:
    def test_protected_formula_survives_mcdx_roundtrip_without_id_collision(
        self, tmp_path: pathlib.Path
    ) -> None:
        ws = Worksheet(
            title="Protect Area Roundtrip P0-06",
            regions=[
                Region(id="r0", kind="area", page=1, x=15, y=20, width=165, area_title="Secret", area_height_mm=50),
                Region(id="r1", kind="math", page=1, x=20, y=35, width=120, expression="X1 := 123", operator="define_eval"),
                Region(id="r2", kind="math", page=1, x=20, y=90, width=120, expression="X2 := 55", operator="define_eval"),
            ],
        )
        locked = lock_worksheet_area(ws, area_id="r0", password="SecretPassword!1", iterations=10_000)
        mcdx_path = tmp_path / "protected_p006.mcdx"
        write_mcdx(locked, mcdx_path)
        reloaded = read_mcdx(mcdx_path)

        # Outer region MUST retain its original stable ID `r2` (not be renumbered to `r1`)
        assert {r.id for r in reloaded.regions} == {"r0", "r2"}

        unlocked = unlock_worksheet_area(reloaded, area_id="r0", password="SecretPassword!1")
        assert {r.id for r in unlocked.regions} == {"r0", "r1", "r2"}
        ev = evaluate_worksheet(unlocked)
        vals = {r.id: float(r.result.value) for r in ev.regions if r.kind == "math" and r.result and r.result.ok}
        assert vals == {"r1": 123.0, "r2": 55.0}

    def test_transactional_unlock_preserves_formula_even_on_legacy_id_collision(self) -> None:
        ws = Worksheet(
            title="Legacy Collision",
            regions=[
                Region(id="r0", kind="area", page=1, x=15, y=20, width=165, area_title="Secret", area_height_mm=50),
                Region(id="r1", kind="math", page=1, x=20, y=35, width=120, expression="X1 := 123", operator="define_eval"),
                Region(id="r2", kind="math", page=1, x=20, y=90, width=120, expression="X2 := 55", operator="define_eval"),
            ],
        )
        locked = lock_worksheet_area(ws, area_id="r0", password="pw", iterations=10_000)
        # Simulate legacy external file where outer region collided with encrypted child ID `r1`
        for r in locked.regions:
            if r.id == "r2":
                r.id = "r1"

        # Wrong password leaves locked copy intact
        with pytest.raises(AreaDecryptionError):
            unlock_worksheet_area(locked, area_id="r0", password="wrong")
        area_still_locked = next(r for r in locked.regions if r.id == "r0")
        assert area_still_locked.area_locked is True
        assert area_still_locked.area_encrypted_payload != ""

        # Correct password MUST restore BOTH formulas without dropping `X1 := 123`
        unlocked = unlock_worksheet_area(locked, area_id="r0", password="pw")
        math_exprs = sorted(r.expression for r in unlocked.regions if r.kind == "math")
        assert math_exprs == ["X1 := 123", "X2 := 55"]
        assert len({r.id for r in unlocked.regions}) == 3


# ---------------------------------------------------------------------------
# P0-07: Odesolve coupled systems, strict IC/equation checks & domain bounds
# ---------------------------------------------------------------------------
class TestP007OdesolveStrictSystemsAndBounds:
    def test_conflicting_ode_equations_rejected(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_ode",
                    kind="solve",
                    solve_mode="odesolve",
                    alias="y",
                    targets=["y(t)", "1"],
                    constraints=["y'(t) = 1", "y(0) = 0", "y'(t) = 2"],
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        res = ev.regions[0].result
        assert res is not None and res.ok is False

    def test_missing_initial_condition_rejected(self) -> None:
        ws1 = Worksheet(
            regions=[
                Region(
                    id="sb1",
                    kind="solve",
                    solve_mode="odesolve",
                    alias="y",
                    targets=["y(t)", "1"],
                    constraints=["y'(t) = 2"],
                )
            ]
        )
        assert evaluate_worksheet(ws1).regions[0].result.ok is False  # type: ignore[union-attr]

        # 2nd order ODE missing y'(0) must also fail (no silent 0)
        ws2 = Worksheet(
            regions=[
                Region(
                    id="sb2",
                    kind="solve",
                    solve_mode="odesolve",
                    alias="y",
                    targets=["y(t)", "1"],
                    constraints=["y''(t) + y(t) = 0", "y(0) = 1"],
                )
            ]
        )
        assert evaluate_worksheet(ws2).regions[0].result.ok is False  # type: ignore[union-attr]

    def test_conflicting_initial_conditions_rejected(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_ic",
                    kind="solve",
                    solve_mode="odesolve",
                    alias="y",
                    targets=["y(t)", "1"],
                    constraints=["y'(t) = 1", "y(0) = 0", "y(0) = 5"],
                )
            ]
        )
        assert evaluate_worksheet(ws).regions[0].result.ok is False  # type: ignore[union-attr]

    def test_degenerate_derivative_rejected(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_deg",
                    kind="solve",
                    solve_mode="odesolve",
                    alias="y",
                    targets=["y(t)", "1"],
                    constraints=["0 * y'(t) = 1", "y(0) = 0"],
                )
            ]
        )
        assert evaluate_worksheet(ws).regions[0].result.ok is False  # type: ignore[union-attr]

    def test_out_of_domain_query_rejected_without_clip(self) -> None:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_u",
                    kind="solve",
                    solve_mode="odesolve",
                    alias="y",
                    targets=["y(t)", "1 * s"],
                    constraints=["y'(t) = 2 * m / s", "y(0 * s) = 0 * m"],
                    y=10,
                ),
                Region(id="r_in", kind="math", expression="y(0.5 * s)", operator="eval", y=120),
                Region(id="r_out", kind="math", expression="y(2 * s)", operator="eval", y=150),
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is True
        assert ev.regions[1].result is not None and ev.regions[1].result.ok is True
        assert math.isclose(float(ev.regions[1].result.value), 1.0, rel_tol=1e-5)
        assert ev.regions[2].result is not None and ev.regions[2].result.ok is False
        assert "outside integration interval" in (ev.regions[2].result.error or "").lower()

    def test_coupled_ode_system_solved_accurately(self) -> None:
        # Coupled harmonic system: x'(t) = y(t), y'(t) = -x(t), x(0)=1, y(0)=0
        # Exact solution: x(t) = cos(t), y(t) = -sin(t)
        ws = Worksheet(
            regions=[
                Region(
                    id="sb_sys",
                    kind="solve",
                    solve_mode="odesolve",
                    targets=["[x(t), y(t)]", "3.14159265"],
                    constraints=[
                        "x'(t) = y(t)",
                        "y'(t) = -x(t)",
                        "x(0) = 1",
                        "y(0) = 0",
                    ],
                    y=10,
                ),
                Region(id="rx", kind="math", expression="x(1.0)", operator="eval", y=120),
                Region(id="ry", kind="math", expression="y(1.0)", operator="eval", y=150),
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is True
        assert ev.regions[1].result is not None and ev.regions[1].result.ok is True
        assert ev.regions[2].result is not None and ev.regions[2].result.ok is True
        assert math.isclose(float(ev.regions[1].result.value), math.cos(1.0), rel_tol=1e-4)
        assert math.isclose(float(ev.regions[2].result.value), -math.sin(1.0), rel_tol=1e-4)


# ---------------------------------------------------------------------------
# Independent Verification Book check: zero internal IAPWS self-checking
# ---------------------------------------------------------------------------
def test_verification_extended_500_has_no_internal_iapws_self_reference() -> None:
    src = (ROOT / "openmath" / "verification_extended_500.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and "iapws_if97" in node.module:
            pytest.fail(
                "verification_extended_500.py must use hardcoded official IAPWS-IF97 tables, "
                "not import internal functions from openmath.engine.iapws_if97"
            )

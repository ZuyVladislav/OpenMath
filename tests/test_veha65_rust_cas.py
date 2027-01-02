"""Milestone OM-M65 (`OpenMath v0.9.9`): Native Rust Symbolic CAS (`crates/openmath-cas`)
105-Case Engineering Parity Suite vs SymPy, Pipeline & Matrix Verification,
Security/DoS Hardening, License Audit (0% GPL/AGPL), and Backend Integration.
"""

from __future__ import annotations

import math
import os
import pathlib
import tomllib
from typing import Any

import pytest
import sympy as sp
from fastapi.testclient import TestClient

from openmath.engine.cas_rust import (
    cas_backend_info,
    is_rust_cas_available,
    rust_cancel,
    rust_coeffs,
    rust_collect,
    rust_diff,
    rust_eval_float,
    rust_evaluate_symbolic,
    rust_expand,
    rust_factor,
    rust_fourier,
    rust_integrate,
    rust_invfourier,
    rust_invlaplace,
    rust_invztrans,
    rust_laplace,
    rust_limit,
    rust_matrix_det,
    rust_matrix_eigenvals,
    rust_matrix_inv,
    rust_matrix_rref,
    rust_matrix_solve,
    rust_parfrac,
    rust_rewrite,
    rust_series,
    rust_simplify,
    rust_solve,
    rust_solve_system,
    rust_to_latex,
    rust_ztrans,
)
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.symbolic_transforms import (
    fourier_transform,
    inv_fourier_transform,
    inv_laplace_transform,
    inv_z_transform,
    laplace_transform,
    partial_fractions,
    rewrite_symbolic,
    z_transform,
)
from openmath.mcp_server import dispatch_tool_call
from openmath.models import Region, Worksheet
from openmath.server import create_app

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
_REQUIRE_RUST = os.environ.get("OPENMATH_REQUIRE_RUST_CAS", "").strip() == "1"
_RUST_SKIP = pytest.mark.skipif(
    not is_rust_cas_available() and not _REQUIRE_RUST,
    reason="Native openmath_cas Rust extension is not installed in this environment",
)


def _sym_parse(s: str) -> sp.Basic:
    loc = {
        "I": sp.I,
        "E": sp.E,
        "pi": sp.pi,
        "oo": sp.oo,
        "Abs": sp.Abs,
        "sign": sp.sign,
        "Heaviside": sp.Heaviside,
        "DiracDelta": sp.DiracDelta,
        "KroneckerDelta": sp.KroneckerDelta,
        "factorial": sp.factorial,
        "binomial": sp.binomial,
        "gamma": sp.gamma,
        "Matrix": sp.Matrix,
    }
    return sp.sympify(s, locals=loc)


def _equiv_expr(rust_str: str, ref_expr: sp.Basic, *, deriv_var: str | None = None, numeric_probe: bool = False) -> bool:
    """Verify mathematical equivalence between Rust CAS output and SymPy reference."""
    r_sym = _sym_parse(rust_str)
    if isinstance(ref_expr, sp.MatrixBase) or isinstance(r_sym, sp.MatrixBase):
        rm = sp.Matrix(r_sym)
        em = sp.Matrix(ref_expr)
        if rm.shape != em.shape:
            return False
        return all(sp.simplify(rm[i, j] - em[i, j]) == 0 for i in range(rm.rows) for j in range(rm.cols))

    if deriv_var is not None:
        # For indefinite integrals, verify d/dx(rust - ref) == 0 (up to integration constant!)
        v = sp.Symbol(deriv_var)
        diff_d = sp.simplify(sp.diff(r_sym, v) - sp.diff(ref_expr, v))
        if diff_d == 0:
            return True
        # Probe numerically at safe positive real points
        free = sorted(diff_d.free_symbols, key=str)
        for pt in (0.37, 0.71, 1.23):
            subs = {sym: (pt if str(sym) == deriv_var else 1.7 + 0.3 * idx) for idx, sym in enumerate(free)}
            val = complex(diff_d.subs(subs).evalf())
            if abs(val) > 1e-8:
                return False
        return True

    diff = sp.simplify(r_sym - ref_expr)
    if diff == 0:
        return True
    if sp.simplify(sp.expand(r_sym - ref_expr)) == 0:
        return True
    if sp.simplify(sp.trigsimp(r_sym - ref_expr)) == 0:
        return True

    # Handle positive-parameter equivalences like sqrt(pi/a) vs sqrt(pi)/sqrt(a)
    pos_subs = {
        s: sp.Symbol(str(s), positive=True)
        for s in (r_sym.free_symbols | ref_expr.free_symbols)
        if not r_sym.has(sp.Abs(s)) and not ref_expr.has(sp.Abs(s))
    }
    if pos_subs and sp.simplify((r_sym - ref_expr).subs(pos_subs)) == 0:
        return True

    if numeric_probe:
        free = sorted(r_sym.free_symbols | ref_expr.free_symbols, key=str)
        for probe_idx, base_v in enumerate((0.41, 0.83, 1.37), 1):
            subs = {sym: base_v + 0.19 * (i + probe_idx) for i, sym in enumerate(free)}
            try:
                v1 = complex(r_sym.subs(subs).evalf())
                v2 = complex(ref_expr.subs(subs).evalf())
                if abs(v1 - v2) > 1e-7 * max(1.0, abs(v2)):
                    return False
            except (TypeError, ValueError, ZeroDivisionError):
                return False
        return True
    return False


def _equiv_root_sets(rust_roots: list[str], ref_roots: list[sp.Basic]) -> bool:
    if len(rust_roots) != len(ref_roots):
        return False
    parsed = [_sym_parse(r) for r in rust_roots]
    used = [False] * len(ref_roots)
    for pr in parsed:
        matched = False
        for j, rr in enumerate(ref_roots):
            if used[j]:
                continue
            if sp.simplify(pr - rr) == 0:
                used[j] = True
                matched = True
                break
            try:
                if abs(complex(pr.evalf()) - complex(rr.evalf())) < 1e-7:
                    used[j] = True
                    matched = True
                    break
            except (TypeError, ValueError):
                continue
        if not matched:
            return False
    return True


def _build_cas_105_suite() -> list[tuple[str, str, Any]]:
    """Build exactly 105 engineering CAS verification cases covering all OpenMath CAS categories."""
    x, y, a, b, c, d, s, t, k = sp.symbols("x y a b c d s t k")
    cases: list[tuple[str, str, Any]] = [
        # --- 1. Exact rational arithmetic & cancellation invariance (10 cases) ---
        ("rat_01_cancel_1e12", "simplify", ("10^12 + x^2 + 0.0005 - 10^12", None, x**2 + sp.Rational(1, 2000))),
        ("rat_02_cancel_1e20", "simplify", ("10^20 + 1/3 - 10^20 + 2/3", None, sp.Integer(1))),
        ("rat_03_cancel_1e15", "simplify", ("(10^15 + x + 1e-6) - 10^15", None, x + sp.Rational(1, 1000000))),
        ("rat_04_frac_sum", "simplify", ("(1/3 + 1/6)*x + (1/2)*x", None, x)),
        ("rat_05_pow_rat", "simplify", ("(2/3)^5 + (1/3)^5", None, sp.Rational(33, 243))),
        ("rat_06_radicals", "simplify", ("sqrt(8) + sqrt(18) - sqrt(50)", None, sp.Integer(0))),
        ("rat_07_sqrt_frac", "simplify", ("sqrt(12/25)", None, 2 * sp.sqrt(3) / 5)),
        ("rat_08_nth_roots", "simplify", ("27^(2/3) + 16^(3/4)", None, sp.Integer(17))),
        ("rat_09_factorial", "simplify", ("factorial(10) / (factorial(7) * factorial(3))", None, sp.Integer(120))),
        ("rat_10_complex_pow", "simplify", ("(1 + I)^4 + (1 - I)^4", None, sp.Integer(-8))),
        # --- 2. Simplification, trig/hyperbolic & assumptions (12 cases) ---
        ("simp_11_pythag", "simplify", ("sin(x)^2 + cos(x)^2", None, sp.Integer(1))),
        ("simp_12_pythag_scaled", "simplify", ("3*sin(2*x)^2 + 3*cos(2*x)^2", None, sp.Integer(3))),
        ("simp_13_one_minus_sin2", "simplify", ("1 - sin(x)^2", None, sp.cos(x) ** 2)),
        ("simp_14_hyp_id", "simplify", ("cosh(x)^2 - sinh(x)^2", None, sp.Integer(1))),
        ("simp_15_hyp_plus", "simplify", ("1 + sinh(x)^2", None, sp.cosh(x) ** 2)),
        ("simp_16_tan_cos", "simplify", ("tan(x)*cos(x) - sin(x)", None, sp.Integer(0))),
        ("simp_17_assume_pos", "simplify", ("sqrt(x^2)", ["x>0"], x)),
        ("simp_18_assume_neg", "simplify", ("sqrt(x^2)", ["x<0"], -x)),
        ("simp_19_assume_real", "simplify", ("sqrt(x^2)", ["x=real"], sp.Abs(x))),
        ("simp_20_assume_ln_exp", "simplify", ("ln(exp(x))", ["x=real"], x)),
        ("simp_21_assume_sin_npi", "simplify", ("sin(n*pi)", ["n=integer"], sp.Integer(0))),
        ("simp_22_assume_abs_sqrt", "simplify", ("abs(a) + sqrt(a^2)", ["positive"], 2 * a)),
        # --- 3. Polynomial algebra: expand, factor, collect, coeffs, cancel (15 cases) ---
        ("poly_23_expand_cube", "expand", ("(x + 2)^3", sp.expand((x + 2) ** 3))),
        ("poly_24_expand_biv", "expand", ("(x - y)^4", sp.expand((x - y) ** 4))),
        ("poly_25_expand_trinom", "expand", ("(a + b + c)^2", sp.expand((a + b + c) ** 2))),
        ("poly_26_expand_prod", "expand", ("(2*x - 3)*(x^2 + 4*x + 5)", sp.expand((2 * x - 3) * (x**2 + 4 * x + 5)))),
        ("poly_27_factor_quad", "factor", ("x^2 - 5*x + 6", (x - 2) * (x - 3))),
        ("poly_28_factor_diff_cube", "factor", ("x^3 - 1", (x - 1) * (x**2 + x + 1))),
        ("poly_29_factor_sum_cube", "factor", ("x^3 + 8", (x + 2) * (x**2 - 2 * x + 4))),
        ("poly_30_factor_quartic", "factor", ("x^4 - 16", (x - 2) * (x + 2) * (x**2 + 4))),
        ("poly_31_factor_sophie", "factor", ("x^4 + 4", (x**2 - 2 * x + 2) * (x**2 + 2 * x + 2))),
        ("poly_32_factor_nonmonic", "factor", ("6*x^2 + 11*x - 10", (2 * x + 5) * (3 * x - 2))),
        ("poly_33_factor_group", "factor", ("a*x + a*y + b*x + b*y", (a + b) * (x + y))),
        ("poly_34_collect", "collect", ("(a + b)*x^2 + c*x + d*x^2 + 2", "x", (a + b + d) * x**2 + c * x + 2)),
        ("poly_35_coeffs", "coeffs", ("(x + 2)^3", "x", [sp.Integer(8), sp.Integer(12), sp.Integer(6), sp.Integer(1)])),
        ("poly_36_cancel_uni", "cancel", ("(x^3 - 8)/(x - 2)", x**2 + 2 * x + 4)),
        ("poly_37_cancel_multi", "cancel", ("(x^2 - y^2)/(x - y)", x + y)),
        # --- 4. Partial fractions & rewrite (10 cases) ---
        ("pf_38_simple", "parfrac", ("1 / (s * (s + 2))", "s", partial_fractions("1 / (s * (s + 2))", "s"))),
        ("pf_39_shifted", "parfrac", ("1 / ((s + 1) * (s + 3))", "s", partial_fractions("1 / ((s + 1) * (s + 3))", "s"))),
        ("pf_40_repeated", "parfrac", ("1 / (s * (s + 1)^2)", "s", partial_fractions("1 / (s * (s + 1)^2)", "s"))),
        ("pf_41_linear_num", "parfrac", ("(2*s + 3) / (s^2 + 3*s + 2)", "s", partial_fractions("(2*s + 3) / (s^2 + 3*s + 2)", "s"))),
        ("pf_42_quadratic_den", "parfrac", ("1 / (s * (s^2 + 4))", "s", partial_fractions("1 / (s * (s^2 + 4))", "s"))),
        ("pf_43_improper", "parfrac", ("(s^3 + 1) / (s^2 - 1)", "s", partial_fractions("(s^3 + 1) / (s^2 - 1)", "s"))),
        ("pf_44_symbolic", "parfrac", ("1 / (s * (s + a))", "s", partial_fractions("1 / (s * (s + a))", "s"))),
        ("rw_45_cos_exp", "rewrite", ("cos(x)", "exp", rewrite_symbolic("cos(x)", "exp"))),
        ("rw_46_sin2_cos", "rewrite", ("sin(x)^2", "cos", 1 - sp.cos(x) ** 2)),
        ("rw_47_asinh_ln", "rewrite", ("asinh(x)", "ln", rewrite_symbolic("asinh(x)", "ln"))),
        # --- 5. Differentiation (10 cases) ---
        ("diff_48_poly", "diff", ("x^5 - 3*x^2 + 7", "x", 1, sp.diff(x**5 - 3 * x**2 + 7, x))),
        ("diff_49_prod", "diff", ("x^3 * sin(x)", "x", 1, sp.diff(x**3 * sp.sin(x), x))),
        ("diff_50_damped", "diff", ("exp(-2*x) * cos(3*x)", "x", 1, sp.diff(sp.exp(-2 * x) * sp.cos(3 * x), x))),
        ("diff_51_log_chain", "diff", ("ln(x^2 + 1)", "x", 1, sp.diff(sp.log(x**2 + 1), x))),
        ("diff_52_atan", "diff", ("atan(x / a)", "x", 1, sp.diff(sp.atan(x / a), x))),
        ("diff_53_sqrt", "diff", ("sqrt(1 + x^2)", "x", 1, sp.diff(sp.sqrt(1 + x**2), x))),
        ("diff_54_x_pow_x", "diff", ("x^x", "x", 1, sp.diff(x**x, x))),
        ("diff_55_quot", "diff", ("(x^2 + 1)/(x - 1)", "x", 1, sp.diff((x**2 + 1) / (x - 1), x))),
        ("diff_56_high3", "diff", ("x^4", "x", 3, sp.diff(x**4, x, 3))),
        ("diff_57_high4", "diff", ("sin(2*x)", "x", 4, sp.diff(sp.sin(2 * x), x, 4))),
        # --- 6. Integration: indefinite, definite & improper (12 cases) ---
        ("int_58_poly", "integrate", ("x^3 + 2*x - 1", "x", None, None, sp.integrate(x**3 + 2 * x - 1, x))),
        ("int_59_rat_log", "integrate", ("1 / (x^2 - 1)", "x", None, None, sp.integrate(1 / (x**2 - 1), x))),
        ("int_60_rat_atan", "integrate", ("1 / (x^2 + 4)", "x", None, None, sp.integrate(1 / (x**2 + 4), x))),
        ("int_61_parts_exp", "integrate", ("x * exp(2*x)", "x", None, None, sp.integrate(x * sp.exp(2 * x), x))),
        ("int_62_parts_x2exp", "integrate", ("x^2 * exp(-x)", "x", None, None, sp.integrate(x**2 * sp.exp(-x), x))),
        ("int_63_parts_sin", "integrate", ("x * sin(x)", "x", None, None, sp.integrate(x * sp.sin(x), x))),
        ("int_64_parts_ln", "integrate", ("x * ln(x)", "x", None, None, sp.integrate(x * sp.log(x), x))),
        ("int_65_cyclic", "integrate", ("exp(x) * sin(x)", "x", None, None, sp.integrate(sp.exp(x) * sp.sin(x), x))),
        ("int_66_usub", "integrate", ("2*x * exp(x^2)", "x", None, None, sp.exp(x**2))),
        ("int_67_irrational", "integrate", ("1 / sqrt(1 - x^2)", "x", None, None, sp.asin(x))),
        ("int_68_def_poly", "integrate", ("x^2", "x", "0", "3", sp.Integer(9))),
        ("int_69_improp_exp", "integrate", ("exp(-2*x)", "x", "0", "oo", sp.Rational(1, 2))),
        # --- 7. Series & Limits (10 cases) ---
        ("ser_70_sin", "series", ("sin(x)", "x", "0", 6, sp.series(sp.sin(x), x, 0, 6).removeO())),
        ("ser_71_cos", "series", ("cos(x)", "x", "0", 6, sp.series(sp.cos(x), x, 0, 6).removeO())),
        ("ser_72_exp", "series", ("exp(x)", "x", "0", 5, sp.series(sp.exp(x), x, 0, 5).removeO())),
        ("ser_73_ln1px", "series", ("ln(1 + x)", "x", "0", 5, sp.series(sp.log(1 + x), x, 0, 5).removeO())),
        ("ser_74_geom", "series", ("1 / (1 - x)", "x", "0", 5, sp.series(1 / (1 - x), x, 0, 5).removeO())),
        ("lim_75_sinc", "limit", ("sin(x) / x", "x", "0", "both", sp.Integer(1))),
        ("lim_76_cos", "limit", ("(1 - cos(x)) / x^2", "x", "0", "both", sp.Rational(1, 2))),
        ("lim_77_exp", "limit", ("(exp(x) - 1 - x) / x^2", "x", "0", "both", sp.Rational(1, 2))),
        ("lim_78_euler", "limit", ("(1 + a/x)^x", "x", "oo", "both", sp.exp(a))),
        ("lim_79_rat_inf", "limit", ("(3*x^2 + 2*x) / (5*x^2 - 1)", "x", "oo", "both", sp.Rational(3, 5))),
        # --- 8. Solvers: single & systems (10 cases) ---
        ("sol_80_linear", "solve", ("a*x + b = 0", "x", None, [-b / a])),
        ("sol_81_quad", "solve", ("x^2 - 5*x + 6 = 0", "x", None, [sp.Integer(2), sp.Integer(3)])),
        ("sol_82_irrat", "solve", ("x^2 - 2 = 0", "x", None, [-sp.sqrt(2), sp.sqrt(2)])),
        ("sol_83_complex", "solve", ("x^2 + 1 = 0", "x", None, [-sp.I, sp.I])),
        ("sol_84_cubic", "solve", ("x^3 - 6*x^2 + 11*x - 6 = 0", "x", None, [sp.Integer(1), sp.Integer(2), sp.Integer(3)])),
        ("sol_85_biquad", "solve", ("x^4 - 5*x^2 + 4 = 0", "x", None, [sp.Integer(-2), sp.Integer(-1), sp.Integer(1), sp.Integer(2)])),
        ("sol_86_extraneous", "solve", ("(x^2 - 1)/(x - 1) = 0", "x", None, [sp.Integer(-1)])),
        ("sol_87_exp", "solve", ("exp(2*x) - 5 = 0", "x", None, [sp.log(5) / 2])),
        ("sol_88_assume_empty", "solve", ("x^2 - 4 = 0", "x", ["x > 3"], [])),
        ("sol_89_assume_range", "solve", ("x^2 - 4 = 0", "x", ["1 < x < 5"], [sp.Integer(2)])),
        # --- 9. Integral transforms: Laplace, Fourier, Z (10 cases) ---
        ("tr_90_lap_damped", "laplace", ("exp(-a*t)*sin(w*t)", "t", "s", laplace_transform("exp(-a*t)*sin(w*t)", "t", "s"))),
        ("tr_91_lap_poly_exp", "laplace", ("t^2 * exp(-3*t)", "t", "s", laplace_transform("t^2 * exp(-3*t)", "t", "s"))),
        ("tr_92_ilap_pf", "invlaplace", ("1 / (s * (s + 2))", "s", "t", inv_laplace_transform("1 / (s * (s + 2))", "s", "t"))),
        ("tr_93_ilap_osc", "invlaplace", ("w / (s^2 + w^2)", "s", "t", inv_laplace_transform("w / (s^2 + w^2)", "s", "t"))),
        ("tr_94_fourier_exp", "fourier", ("exp(-a*abs(t))", "t", "w", fourier_transform("exp(-a*abs(t))", "t", "w"))),
        ("tr_95_fourier_lorentz", "fourier", ("1 / (1 + t^2)", "t", "w", fourier_transform("1 / (1 + t^2)", "t", "w"))),
        ("tr_96_ifourier_causal", "invfourier", ("1 / (a + I*w)", "w", "t", inv_fourier_transform("1 / (a + I*w)", "w", "t"))),
        ("tr_97_ztrans_ramp", "ztrans", ("n * a^n", "n", "z", z_transform("n * a^n", "n", "z"))),
        ("tr_98_iztrans_geom", "invztrans", ("z / (z - a)", "z", "n", inv_z_transform("z / (z - a)", "z", "n"))),
        ("tr_99_iztrans_cos", "invztrans", ("z*(z - cos(w)) / (z^2 - 2*z*cos(w) + 1)", "z", "n", inv_z_transform("z*(z - cos(w)) / (z^2 - 2*z*cos(w) + 1)", "z", "n"))),
        # --- 10. Symbolic matrices & chained Mathcad pipelines (6 cases) ---
        ("mat_100_det_2x2", "matrix_det", ("matrix([[2*k, -k], [-k, 2*k]])", 3 * k**2)),
        ("mat_101_det_3x3", "matrix_det", ("matrix([[a, 1, 0], [0, a, 1], [1, 0, a]])", a**3 + 1)),
        ("mat_102_inv_2x2", "matrix_inv", ("matrix([[a, 0], [0, b]])", sp.Matrix([[1 / a, 0], [0, 1 / b]]))),
        ("mat_103_eig_2x2", "matrix_eigenvals", ("matrix([[2*k, -k], [-k, 2*k]])", [k, 3 * k])),
        ("pipe_104_chain_pf_il", "pipeline", ("2 / (s*(s + 2)) -> parfrac, s, invlaplace, s, t", 1 - sp.exp(-2 * t))),
        ("pipe_105_chain_lap_pf", "pipeline", ("1 - exp(-2*t) -> laplace, t, s, parfrac, s", 1 / s - 1 / (s + 2))),
    ]
    assert len(cases) == 105, f"Expected 105 cases, got {len(cases)}"
    return cases


CAS_105_SUITE = _build_cas_105_suite()


@_RUST_SKIP
def test_rust_cas_backend_info_and_active_default() -> None:
    assert is_rust_cas_available(), "OPENMATH_REQUIRE_RUST_CAS=1 requires openmath_cas extension"
    info = cas_backend_info()
    assert info["backend"] == "rust_cas"
    assert info["available"] is True
    assert info["info"]["name"] == "openmath-cas"
    assert info["info"]["license"] == "Apache-2.0"
    assert info["info"]["unsafe_code"] == "forbidden"
    assert info["info"]["arithmetic"] == "exact_big_rational"


@_RUST_SKIP
@pytest.mark.parametrize(("cid", "kind", "spec"), CAS_105_SUITE, ids=[c[0] for c in CAS_105_SUITE])
def test_cas_105_cases_1to1_parity_with_sympy(cid: str, kind: str, spec: Any) -> None:
    if kind == "simplify":
        expr, assump, ref = spec
        got = rust_simplify(expr, assump)
        assert _equiv_expr(got, ref), f"[{cid}] simplify({expr!r}, {assump}) -> {got!r} != {ref!r}"
    elif kind == "expand":
        expr, ref = spec
        got = rust_expand(expr)
        assert _equiv_expr(got, ref), f"[{cid}] expand({expr!r}) -> {got!r} != {ref!r}"
    elif kind == "factor":
        expr, ref = spec
        got = rust_factor(expr)
        assert _equiv_expr(got, ref), f"[{cid}] factor({expr!r}) -> {got!r} != {ref!r}"
        # Verify genuine factorization (product or power, not unfactored sum)
        assert "*" in got or "**" in got, f"[{cid}] expected factored form, got {got!r}"
    elif kind == "collect":
        expr, var, ref = spec
        got = rust_collect(expr, var)
        assert _equiv_expr(got, ref), f"[{cid}] collect({expr!r}, {var}) -> {got!r} != {ref!r}"
    elif kind == "coeffs":
        expr, var, refs = spec
        got = rust_coeffs(expr, var)
        assert len(got) == len(refs)
        assert all(_equiv_expr(g, r) for g, r in zip(got, refs)), f"[{cid}] coeffs -> {got!r} != {refs!r}"
    elif kind == "cancel":
        expr, ref = spec
        got = rust_cancel(expr)
        assert _equiv_expr(got, ref), f"[{cid}] cancel({expr!r}) -> {got!r} != {ref!r}"
    elif kind == "parfrac":
        expr, var, ref = spec
        got = rust_parfrac(expr, var)
        assert _equiv_expr(got, ref), f"[{cid}] parfrac({expr!r}, {var}) -> {got!r} != {ref!r}"
        assert isinstance(_sym_parse(got), sp.Add), f"[{cid}] expected expanded sum of fractions, got {got!r}"
    elif kind == "rewrite":
        expr, tgt, ref = spec
        got = rust_rewrite(expr, tgt)
        assert _equiv_expr(got, ref, numeric_probe=True), f"[{cid}] rewrite({expr!r}, {tgt}) -> {got!r} != {ref!r}"
    elif kind == "diff":
        expr, var, order, ref = spec
        got = rust_diff(expr, var, order)
        assert _equiv_expr(got, ref, numeric_probe=True), f"[{cid}] diff({expr!r}, {var}, {order}) -> {got!r} != {ref!r}"
    elif kind == "integrate":
        expr, var, lo, hi, ref = spec
        got = rust_integrate(expr, var, lower=lo, upper=hi)
        if lo is None:
            assert _equiv_expr(got, ref, deriv_var=var), f"[{cid}] integrate({expr!r}, {var}) -> {got!r} != {ref!r}"
        else:
            assert _equiv_expr(got, ref), f"[{cid}] integrate({expr!r}, {var}, {lo}, {hi}) -> {got!r} != {ref!r}"
    elif kind == "series":
        expr, var, x0, order, ref = spec
        got = rust_series(expr, var, x0, order)
        assert _equiv_expr(got, ref), f"[{cid}] series({expr!r}, {var}, {x0}, {order}) -> {got!r} != {ref!r}"
    elif kind == "limit":
        expr, var, pt, direction, ref = spec
        got = rust_limit(expr, var, pt, direction)
        assert _equiv_expr(got, ref), f"[{cid}] limit({expr!r}, {var}, {pt}) -> {got!r} != {ref!r}"
    elif kind == "solve":
        expr, var, assump, refs = spec
        got = rust_solve(expr, var, assump)
        assert _equiv_root_sets(got, refs), f"[{cid}] solve({expr!r}, {var}, {assump}) -> {got!r} != {refs!r}"
    elif kind == "laplace":
        expr, tv, sv, ref = spec
        got = rust_laplace(expr, tv, sv)
        assert _equiv_expr(got, ref), f"[{cid}] laplace({expr!r}) -> {got!r} != {ref!r}"
    elif kind == "invlaplace":
        expr, sv, tv, ref = spec
        got = rust_invlaplace(expr, sv, tv)
        assert _equiv_expr(got, ref), f"[{cid}] invlaplace({expr!r}) -> {got!r} != {ref!r}"
    elif kind == "fourier":
        expr, tv, wv, ref = spec
        got = rust_fourier(expr, tv, wv)
        assert _equiv_expr(got, ref, numeric_probe=True), f"[{cid}] fourier({expr!r}) -> {got!r} != {ref!r}"
    elif kind == "invfourier":
        expr, wv, tv, ref = spec
        got = rust_invfourier(expr, wv, tv)
        assert _equiv_expr(got, ref, numeric_probe=True), f"[{cid}] invfourier({expr!r}) -> {got!r} != {ref!r}"
    elif kind == "ztrans":
        expr, nv, zv, ref = spec
        got = rust_ztrans(expr, nv, zv)
        assert _equiv_expr(got, ref), f"[{cid}] ztrans({expr!r}) -> {got!r} != {ref!r}"
    elif kind == "invztrans":
        expr, zv, nv, ref = spec
        got = rust_invztrans(expr, zv, nv)
        assert _equiv_expr(got, ref, numeric_probe=True), f"[{cid}] invztrans({expr!r}) -> {got!r} != {ref!r}"
    elif kind == "matrix_det":
        mat_expr, ref = spec
        got = rust_matrix_det(mat_expr)
        assert _equiv_expr(got, ref), f"[{cid}] matrix_det -> {got!r} != {ref!r}"
    elif kind == "matrix_inv":
        mat_expr, ref = spec
        got = rust_matrix_inv(mat_expr)
        assert _equiv_expr(got, ref), f"[{cid}] matrix_inv -> {got!r} != {ref!r}"
    elif kind == "matrix_eigenvals":
        mat_expr, refs = spec
        got = rust_matrix_eigenvals(mat_expr)
        assert _equiv_root_sets(got, refs), f"[{cid}] matrix_eigenvals -> {got!r} != {refs!r}"
    elif kind == "pipeline":
        expr, ref = spec
        out = rust_evaluate_symbolic(expr)
        assert _equiv_expr(out["result_str"], ref), f"[{cid}] pipeline({expr!r}) -> {out['result_str']!r} != {ref!r}"
    else:
        raise AssertionError(f"Unknown case kind {kind!r}")


@_RUST_SKIP
def test_rust_cas_systems_matrices_4x4_float_latex_and_transforms_edge_invariants() -> None:
    # Linear & nonlinear systems
    sol_lin = rust_solve_system(["2*x + y = 7", "x - y = 2"], ["x", "y"])
    assert len(sol_lin) == 1 and sol_lin[0]["x"] == "3" and sol_lin[0]["y"] == "1"

    sol_nl = rust_solve_system(["x + y = 5", "x * y = 6"], ["x", "y"])
    pairs = {(int(d["x"]), int(d["y"])) for d in sol_nl}
    assert pairs == {(2, 3), (3, 2)}

    # 4x4 symbolic determinant & inverse + RREF + linear matrix solve
    det4 = rust_matrix_det("matrix([[a, 1, 0, 0], [0, b, 1, 0], [0, 0, c, 1], [0, 0, 0, d]])")
    assert _equiv_expr(det4, sp.Symbol("a") * sp.Symbol("b") * sp.Symbol("c") * sp.Symbol("d"))
    rref = rust_matrix_rref("matrix([[1, 2, 3], [2, 4, 6]])")
    assert "[1, 2, 3]" in rref and "[0, 0, 0]" in rref
    msol = rust_matrix_solve("matrix([[3, 1], [1, 2]])", "[9, 8]")
    assert msol == "[2, 3]"

    # Arbitrary-precision float (>15 digits!)
    pi_30 = rust_eval_float("pi", 30)
    assert pi_30.startswith("3.14159265358979323846264338328")
    assert "1.414" in rust_eval_float("sqrt(2)", 4)

    # LaTeX rendering
    tex = rust_to_latex("sqrt(x^2 + 1) / (x - 1)")
    assert r"\sqrt{" in tex and r"\frac{" in tex

    # P1-09 invariants: Abs preservation and Fourier divergence rejection
    assert "Abs(a)" in rust_laplace("abs(a) * t", "t", "s")
    assert "Abs(a)" in rust_ztrans("abs(a)", "n", "z")
    assert "Abs(a)" in rust_fourier("abs(a) * exp(-t^2)", "t", "w")
    assert "sign(w)" in rust_fourier("t / (1 + t^2)", "t", "w")
    with pytest.raises(ValueError, match="diverges"):
        rust_fourier("exp(Abs(t))", "t", "w")
    with pytest.raises(ValueError, match="diverges"):
        rust_fourier("exp(t^2)", "t", "w")


@_RUST_SKIP
def test_rust_cas_dos_and_security_vectors_blocked() -> None:
    malicious = [
        "().__class__.__base__.__subclasses__()",
        "__import__('os').system('echo pwned')",
        "eval('2 + 2')",
        "open('pyproject.toml')",
        "[x for x in (1, 2, 3)]",
        "(lambda x: x)(5)",
        "x.__class__",
        "10**1000000",
        "(" * 100 + "x" + ")" * 100,
    ]
    for payload in malicious:
        with pytest.raises(ValueError):
            rust_simplify(payload)

    with pytest.raises(ValueError):
        rust_expand("(x + 1)^200")


@_RUST_SKIP
def test_rust_cas_integrated_in_worksheet_rest_mcp_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Strict Rust mode on worksheet + REST + MCP
    monkeypatch.setenv("OPENMATH_CAS_BACKEND", "rust")
    assert cas_backend_info()["backend"] == "rust_cas"

    ws = Worksheet(
        title="Rust CAS Integration",
        regions=[
            Region(id="r1", kind="math", operator="symbolic", expression="10^12 + x^2 + 0.0005 - 10^12 -> simplify", y=10),
            Region(id="r2", kind="math", operator="symbolic", expression="sqrt(2)*sqrt(x^2) -> simplify, assume, x>0, float, 4", y=30),
            Region(id="r3", kind="math", operator="symbolic", expression="2 / (s*(s + 2)) -> parfrac, s, invlaplace, s, t", y=50),
            Region(id="r4", kind="math", operator="define", expression="K := matrix([[2, -1], [-1, 2]]) * kN / m", y=70),
            Region(id="r5", kind="math", operator="symbolic", expression="K -> eigenvals", y=90),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    assert by_id["r1"].ok and by_id["r1"].display_value == "x**2 + 1/2000"
    assert by_id["r2"].ok and "1.414" in by_id["r2"].display_value and "sqrt" not in by_id["r2"].display_value
    assert by_id["r3"].ok and "exp(-2*t)" in by_id["r3"].display_value
    assert by_id["r5"].ok and "3*kN/m" in by_id["r5"].display_value

    # REST /api/symbolic
    client = TestClient(create_app())
    resp = client.post("/api/symbolic", json={"expression": "exp(-a*abs(t))", "modifiers": "fourier, t, w"})
    assert resp.status_code == 200 and resp.json()["ok"] is True
    assert _equiv_expr(resp.json()["result_str" if "result_str" in resp.json() else "result_text"], 2 * sp.Symbol("a") / (sp.Symbol("a") ** 2 + sp.Symbol("w") ** 2))

    # MCP math_symbolic
    mcp = dispatch_tool_call("math_symbolic", {"expression": "det(matrix([[3, 1], [1, 2]])) -> simplify"})
    assert mcp["ok"] is True and math.isclose(float(mcp["numeric_value"]), 5.0, rel_tol=1e-9)

    # 2. Explicit SymPy fallback switch
    monkeypatch.setenv("OPENMATH_CAS_BACKEND", "sympy")
    assert cas_backend_info()["backend"] == "sympy_python"
    ws_fb = evaluate_worksheet(
        Worksheet(regions=[Region(id="fb", kind="math", operator="symbolic", expression="sin(x)^2 + cos(x)^2 -> simplify", y=10)])
    )
    assert ws_fb.regions[0].result and ws_fb.regions[0].result.ok and ws_fb.regions[0].result.display_value == "1"


def test_openmath_cas_cargo_lock_zero_gpl_agpl() -> None:
    lock_path = REPO_ROOT / "crates" / "openmath-cas" / "Cargo.lock"
    assert lock_path.exists(), "crates/openmath-cas/Cargo.lock must be committed for reproducible --locked builds"
    lock_data = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    names = {pkg["name"] for pkg in lock_data.get("package", [])}
    assert {"openmath-cas", "num-bigint", "num-rational", "serde", "serde_json", "pyo3", "wasm-bindgen"}.issubset(names)
    # Guard against accidental GPL/AGPL crates (rug/gmp/mpfr/flint)
    forbidden = {"rug", "gmp-mpfr-sys", "gpl", "agpl"}
    assert names.isdisjoint(forbidden), f"Forbidden copyleft crates found: {names & forbidden}"

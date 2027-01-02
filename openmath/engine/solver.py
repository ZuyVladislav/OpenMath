"""Solve Block engine (Mathcad Given / Constraints / Find / Minimize / Maximize) with Pint units."""

from __future__ import annotations

import bisect
import math
import re
import time
from typing import Any, Callable

import mpmath
import numpy as np
import pint
from scipy import integrate, optimize
import sympy as _sympy

from openmath.engine.highprec import (
    build_reduced_diff_sympy,
    build_reduced_diff_sympy_with_domain,
    cancel_constant_shift_in_equation,
    eval_reduced_mp,
    extract_localized_ode_features,
    extract_ode_discontinuity_points,
    strip_constant_shift_from_objective,
)
from openmath.models import Region
from openmath.units import format_unit_short, get_ureg, parse_unit, simplify_quantity


def _safe_lmb_cosh(x: float) -> float:
    try:
        return math.cosh(x)
    except OverflowError:
        return math.inf


def _safe_lmb_sinh(x: float) -> float:
    try:
        return math.sinh(x)
    except OverflowError:
        return math.copysign(math.inf, x)


def _safe_lmb_exp(x: float) -> float:
    try:
        return math.exp(x)
    except OverflowError:
        return math.inf if x > 0.0 else 0.0


def _safe_lmb_sech(x: float) -> float:
    ax = abs(float(x))
    if ax > 745.0:
        return 0.0
    if ax > 20.0:
        em = math.exp(-ax)
        return (2.0 * em) / (1.0 + em * em)
    return 1.0 / math.cosh(ax)


def _safe_lmb_csch(x: float) -> float:
    xf = float(x)
    ax = abs(xf)
    if ax > 745.0:
        return 0.0
    if ax > 20.0:
        em = math.exp(-ax)
        return math.copysign((2.0 * em) / (1.0 - em * em), xf)
    return 1.0 / math.sinh(xf)


def _safe_lmb_coth(x: float) -> float:
    xf = float(x)
    if abs(xf) > 25.0:
        return math.copysign(1.0, xf)
    return 1.0 / math.tanh(xf)


_SAFE_LAMBDIFY_MODULES: list[Any] = [
    {
        "cosh": _safe_lmb_cosh,
        "sinh": _safe_lmb_sinh,
        "exp": _safe_lmb_exp,
        "sech": _safe_lmb_sech,
        "csch": _safe_lmb_csch,
        "coth": _safe_lmb_coth,
        "sec": lambda x: 1.0 / math.cos(x),
        "csc": lambda x: 1.0 / math.sin(x),
        "cot": lambda x: 1.0 / math.tan(x),
        "Min": min,
        "Max": max,
        "Mod": lambda a, b: float(np.remainder(float(a), float(b))),
        "sinc": lambda x: 1.0 if abs(float(x)) < 1e-12 else math.sin(float(x)) / float(x),
        "_OmRound": lambda x, n=0: float(round(float(x), int(round(float(n))))),
        "_OmTrunc": lambda x: float(math.trunc(float(x))),
        "Heaviside": lambda x, h0=1.0: (1.0 if x > 0.0 else (0.0 if x < 0.0 else float(h0))),
    },
    "math",
]


def _strip_quantity(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        val = val.to_base_units().magnitude
    if isinstance(val, np.ndarray) and val.size == 1:
        val = val.item()
    if isinstance(val, (complex, np.complexfloating)):
        re_v = float(val.real)
        im_v = float(val.imag)
        if im_v == 0.0:
            return re_v
        # Return signed magnitude penalty so root/SLSQP steers away from complex-valued domain
        return float(math.copysign(math.hypot(re_v, im_v), re_v if re_v != 0.0 else 1.0))
    return float(val)


def _safe_diff(lhs_v: Any, rhs_v: Any) -> Any:
    """Subtract two constraint sides, allowing bare scalar 0 against a Pint Quantity."""
    if isinstance(lhs_v, pint.Quantity) and not isinstance(rhs_v, pint.Quantity):
        if isinstance(rhs_v, (int, float, np.number)) and float(rhs_v) == 0.0:
            return lhs_v
    if isinstance(rhs_v, pint.Quantity) and not isinstance(lhs_v, pint.Quantity):
        if isinstance(lhs_v, (int, float, np.number)) and float(lhs_v) == 0.0:
            return -rhs_v
    return lhs_v - rhs_v


def _strip_outer_parens(expr_s: str) -> str:
    """Remove balanced outer parentheses wrapping an entire constraint (e.g. `(lhs = rhs)`)."""
    s = expr_s.strip()
    while len(s) >= 2 and s[0] == "(" and s[-1] == ")":
        depth = 0
        wraps = True
        for i, ch in enumerate(s):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i < len(s) - 1:
                    wraps = False
                    break
        if wraps and depth == 0:
            s = s[1:-1].strip()
        else:
            break
    return s


def _has_top_level_comparison(expr: str) -> bool:
    """Return True if `expr` contains a top-level relational/equality operator outside parens/brackets/quotes."""
    depth = 0
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n:
                if expr[i] == "\\":
                    i += 2
                    continue
                if expr[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if ch in ("(", "[", "{"):
            depth += 1
        elif ch in (")", "]", "}"):
            depth = max(0, depth - 1)
        elif depth == 0:
            if expr.startswith((":=", "!="), i):
                i += 2
                continue
            if expr.startswith(("<=", ">=", "=="), i):
                return True
            if ch in ("<", ">", "="):
                return True
        i += 1
    return False


def _strip_constraint_label(constraint: str) -> str:
    """Strip optional Mathcad named constraint label (`y1 := lhs = rhs`) when RHS is a top-level constraint."""
    s = _strip_outer_parens(constraint)
    m_lbl = re.match(r"^[^\W\d_]\w*\s*:=\s*(.+)$", s)
    if m_lbl and _has_top_level_comparison(m_lbl.group(1)):
        return _strip_outer_parens(m_lbl.group(1))
    return s


def _extract_real_finite(val: Any) -> float:
    """Strictly convert an evaluated value to a finite real base-unit float (rejects complex/NaN/Inf)."""
    if isinstance(val, pint.Quantity):
        val = val.to_base_units().magnitude
    if isinstance(val, np.ndarray) and val.size == 1:
        val = val.item()
    if isinstance(val, (complex, np.complexfloating)):
        re_v = float(val.real)
        im_v = float(val.imag)
        if im_v != 0.0:
            raise ValueError(f"Complex-valued constraint result ({re_v:g}{im_v:+g}i) in real Solve Block.")
        val = re_v
    fv = float(val)
    if not math.isfinite(fv):
        raise ValueError(f"Non-finite constraint result ({fv}) in Solve Block.")
    return fv


def _split_top_level_comparison(expr: str) -> tuple[str, str, str] | None:
    """Split `expr` on the first top-level relational/equality operator outside parens/brackets/quotes."""
    depth = 0
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n:
                if expr[i] == "\\":
                    i += 2
                    continue
                if expr[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if ch in ("(", "[", "{"):
            depth += 1
        elif ch in (")", "]", "}"):
            depth = max(0, depth - 1)
        elif depth == 0:
            if expr.startswith((":=", "!="), i):
                i += 2
                continue
            for op2 in ("<=", ">=", "=="):
                if expr.startswith(op2, i):
                    return expr[:i].strip(), op2, expr[i + 2 :].strip()
            if ch in ("<", ">", "="):
                return expr[:i].strip(), ch, expr[i + 1 :].strip()
        i += 1
    return None


def _extract_in_unit(val: Any, ref_unit: pint.Unit | None) -> float:
    """Extract a finite real float in `ref_unit` when dimensional, otherwise in base units."""
    if isinstance(val, pint.Quantity):
        if ref_unit is not None:
            return _extract_real_finite(val.to(ref_unit).magnitude)
        return _extract_real_finite(val.to_base_units().magnitude)
    return _extract_real_finite(val)


def _verify_solve_constraints(
    constraints: list[str],
    eval_expr: Callable[[str, dict[str, Any]], Any],
    sol_env: dict[str, Any],
    *,
    eq_rel_tol: float = 1e-7,
    eq_abs_tol: float = 0.0,
    ineq_rel_tol: float = 1e-9,
    ineq_abs_tol: float = 0.0,
    sol_x: np.ndarray | None = None,
    build_env: Callable[[np.ndarray], dict[str, Any]] | None = None,
    strict_eq: bool = False,
    allow_open_boundary: bool = False,
    targets: list[str] | None = None,
    guess_units: dict[str, pint.Unit | None] | None = None,
) -> list[str]:
    """Independently verify EVERY original equality and inequality constraint at `sol_env`.

    Shift-, scale-, and unit-invariant verification:
    - Algebraically cancels arbitrary constant shifts (`10^k + f(x) = 10^k`) via exact SymPy
      reduction and evaluates residuals in adaptive-dps `mpmath` before applying tolerances.
    - Tolerance scales strictly with the REDUCED expression's additive terms, never `max(|lhs|, |rhs|)`.
    - Strict inequalities (`<`, `>`) define open sets and ALWAYS require strictly negative/positive
      residual (`0` boundary tolerance): boundary points are never accepted as attained optima.
    - Non-strict inequalities (`<=`, `>=`) allow only float64 ULP noise on the REDUCED residual
      plus local solver sensitivity (`1e-9 * sum(|d(diff)/dx_i| * |x_i|)`).
    - Equalities (`=`, `==`) reject any positive-definite / infeasible residual regardless of
      physical unit choice or shifted constants of any magnitude (`10^6..10^20+`).
    """
    _ = allow_open_boundary  # Open-set strict inequalities never accept boundary points.
    eps = 2.220446049250313e-16
    violations: list[str] = []
    has_probe = sol_x is not None and build_env is not None and len(sol_x) > 0
    target_list = list(targets) if targets is not None else []
    target_set = set(target_list)

    def _eval_diff_in_ref(lhs_s: str, rhs_s: str | None, env_p: dict[str, Any], ref_u: pint.Unit | None) -> float:
        if rhs_s is None:
            return _extract_in_unit(eval_expr(lhs_s, env_p), ref_u)
        lv = eval_expr(lhs_s, env_p)
        rv = eval_expr(rhs_s, env_p)
        return _extract_in_unit(_safe_diff(lv, rv), ref_u)

    def _build_vec_subs(vec: np.ndarray) -> dict[str, float]:
        return {vn: float(vec[idx]) for idx, vn in enumerate(target_list)}

    def _eval_reduced_diff_float(
        red_expr: _sympy.Expr | None,
        ref_scale: float,
        vec: np.ndarray,
        lhs_s: str,
        rhs_s: str | None,
        ref_u: pint.Unit | None,
    ) -> float:
        if red_expr is not None and target_list and len(vec) == len(target_list):
            mp_r = eval_reduced_mp(red_expr, _build_vec_subs(vec))
            if mp_r is not None:
                return float(mp_r[0] / mpmath.mpf(ref_scale))
        assert build_env is not None
        return _eval_diff_in_ref(lhs_s, rhs_s, build_env(vec), ref_u)

    def _local_grad_and_check(
        lhs_s: str,
        rhs_s: str | None,
        ref_u: pint.Unit | None,
        diff_val: float,
        red_expr: _sympy.Expr | None = None,
        ref_scale: float = 1.0,
        diff_mp: mpmath.mpf | None = None,
    ) -> tuple[float, bool]:
        """Return `(sensitivity_sum, confirmed_root_nearby)` using scale- and shift-invariant local probes."""
        if not has_probe or sol_x is None or build_env is None:
            return 0.0, False
        n_v = len(sol_x)

        # If mpmath sees a strictly non-zero residual that underflows float64 (e.g. exp(-1000), sech(1000)),
        # verify sign change directly in mpmath without ever casting to float64!
        if diff_mp is not None and diff_mp != 0 and (diff_val == 0.0 or abs(diff_mp) < mpmath.mpf("1e-290")):
            if red_expr is not None and target_list and len(sol_x) == len(target_list):
                for i in range(n_v):
                    xi = float(sol_x[i])
                    sc_i = abs(xi) if abs(xi) > 0.0 else 1.0
                    for frac in (1e-9, 1e-6, 1e-4):
                        hi = frac * sc_i
                        xp = sol_x.copy()
                        xm = sol_x.copy()
                        xp[i] = xi + hi
                        xm[i] = xi - hi
                        mp_p = eval_reduced_mp(red_expr, _build_vec_subs(xp))
                        mp_m = eval_reduced_mp(red_expr, _build_vec_subs(xm))
                        if mp_p is not None and mp_p[0] * diff_mp <= 0:
                            return 0.0, True
                        if mp_m is not None and mp_m[0] * diff_mp <= 0:
                            return 0.0, True
            return 0.0, False

        def _f_vec(vec: np.ndarray) -> float:
            return _eval_reduced_diff_float(red_expr, ref_scale, vec, lhs_s, rhs_s, ref_u)

        grad = np.zeros(n_v, dtype=float)
        sens_sum = 0.0
        step_scales = np.empty(n_v, dtype=float)
        for i in range(n_v):
            xi = float(sol_x[i])
            sc_i = abs(xi)
            step_scales[i] = sc_i if sc_i > 0.0 else 1.0
            h_i = 1e-6 * step_scales[i]
            xp = sol_x.copy()
            xm = sol_x.copy()
            xp[i] = xi + h_i
            xm[i] = xi - h_i
            try:
                fp = _f_vec(xp)
                fm = _f_vec(xm)
                gi = (fp - fm) / (2.0 * h_i)
                if math.isfinite(gi):
                    grad[i] = gi
                    if sc_i > 0.0:
                        sens_sum += abs(gi) * sc_i
            except Exception:
                continue

        # Check whether an actual root exists within strict relative proximity (<= 1e-5) of sol_x
        g_scaled = grad * step_scales
        gn2 = float(np.dot(g_scaled, g_scaled))
        if gn2 > 0.0 and math.isfinite(gn2):
            du_norm = abs(diff_val) / math.sqrt(gn2)
            if du_norm <= 1e-5:
                step_vec = -(diff_val / gn2) * (g_scaled * step_scales)
                for mult in (1.0, 2.0, 4.0):
                    x_try = sol_x + mult * step_vec
                    try:
                        f_try = _f_vec(x_try)
                        if math.isfinite(f_try) and f_try * diff_val <= 0.0:
                            return sens_sum, True
                    except Exception:
                        continue
                # Quadratic Newton step contraction check (rejects non-vanishing asymptotes like exp(-k*x) = 0)
                x1 = sol_x + step_vec
                try:
                    f1 = _f_vec(x1)
                    if math.isfinite(f1) and abs(f1) <= 0.05 * abs(diff_val):
                        dir_norm = float(np.linalg.norm(step_vec))
                        if dir_norm > 0.0:
                            u_dir = step_vec / dir_norm
                            h_d = max(1e-7 * dir_norm, 64.0 * eps * max(1.0, float(np.linalg.norm(x1))))
                            df_d = (_f_vec(x1 + h_d * u_dir) - _f_vec(x1 - h_d * u_dir)) / (2.0 * h_d)
                            if math.isfinite(df_d) and abs(df_d) > 0.0:
                                step2 = -f1 / df_d
                                if abs(step2) <= 0.1 * dir_norm:
                                    f2 = _f_vec(x1 + step2 * u_dir)
                                    if math.isfinite(f2) and (f2 * diff_val <= 0.0 or abs(f2) <= 0.05 * abs(f1)):
                                        return sens_sum, True
                except Exception:
                    pass

        # Even-multiplicity tangent root check (e.g. x^2 = 0, (x - 10^9)^2 = 0) in fine IEEE-754 ULP neighborhood:
        # rejects shifted positive-definite minima such as `(x - 10^9)^2 + 1 = 0` or `10^12 + x^2 + 0.0005 = 10^12`.
        if abs(diff_val) > 0.0:
            for i in range(n_v):
                xi = float(sol_x[i])
                if not math.isfinite(xi) or abs(xi) > 1e150:
                    continue
                rad_i = 1e-4 * max(abs(xi), 1e-12)

                def _f_coord(xv: float, _idx: int = i) -> float:
                    xc_arr = sol_x.copy()
                    xc_arr[_idx] = xv
                    return _f_vec(xc_arr)

                x_min_i = xi
                best_abs = abs(diff_val)
                try:
                    opt_c = optimize.minimize_scalar(
                        lambda xv: abs(_f_coord(float(xv))),
                        bounds=(xi - rad_i, xi + rad_i),
                        method="bounded",
                        options={"xatol": max(eps * abs(xi), 1e-15), "maxiter": 40},
                    )
                    xc_v = float(opt_c.x)
                    if math.isfinite(xc_v):
                        yc_v = _f_coord(xc_v)
                        if math.isfinite(yc_v):
                            if yc_v == 0.0 or yc_v * diff_val <= 0.0:
                                return sens_sum, True
                            if abs(yc_v) < best_abs:
                                x_min_i = xc_v
                                best_abs = abs(yc_v)
                except Exception:
                    pass

                ulp_i = eps * max(abs(x_min_i), 1e-15)
                for k_u in (-8.0, -4.0, -2.0, -1.0, 1.0, 2.0, 4.0, 8.0):
                    try:
                        yu = _f_coord(x_min_i + k_u * ulp_i)
                        if math.isfinite(yu):
                            if yu == 0.0 or yu * diff_val <= 0.0:
                                return sens_sum, True
                            if abs(yu) < best_abs:
                                best_abs = abs(yu)
                    except Exception:
                        continue

                if red_expr is not None and target_list and len(sol_x) == len(target_list):
                    # High-precision mpmath ULP check on the REDUCED expression (immune to constant shifts)
                    try:
                        xm_arr = sol_x.copy()
                        xm_arr[i] = x_min_i
                        mp_m = eval_reduced_mp(red_expr, _build_vec_subs(xm_arr))
                        if mp_m is not None:
                            val_m = abs(float(mp_m[0] / mpmath.mpf(ref_scale)))
                            sc_red_m = float(mp_m[1] / mpmath.mpf(ref_scale))
                            if val_m == 0.0 or (sc_red_m > 0.0 and val_m <= 1e-15 * sc_red_m and best_abs <= 1e-15 * sc_red_m):
                                # Confirm genuine tangent vertex (nonzero curvature) rather than flat non-zero constant
                                h_f = max(1024.0 * eps * abs(x_min_i), 1e-11)
                                yp_f = _f_coord(x_min_i + h_f)
                                ym_f = _f_coord(x_min_i - h_f)
                                curv_f = max(abs(yp_f) - val_m, abs(ym_f) - val_m)
                                if curv_f > 0.0 and val_m <= 1e-5 * curv_f:
                                    return sens_sum, True
                    except Exception:
                        pass

                h_fine = max(1024.0 * eps * abs(x_min_i), 1e-11)
                try:
                    yp_f = _f_coord(x_min_i + h_fine)
                    ym_f = _f_coord(x_min_i - h_fine)
                    if math.isfinite(yp_f) and math.isfinite(ym_f):
                        if yp_f * diff_val <= 0.0 or ym_f * diff_val <= 0.0:
                            return sens_sum, True
                        curv_fine = max(abs(yp_f) - best_abs, abs(ym_f) - best_abs)
                        if curv_fine > 0.0 and best_abs <= 1e-5 * curv_fine:
                            return sens_sum, True
                except Exception:
                    continue
        return sens_sum, False

    def _confirm_non_plateau_zero(lhs_s: str, rhs_s: str | None, ref_u: pint.Unit | None) -> bool:
        """Verify that a float64 `diff_num == 0.0` (when `red_expr is None`) is a real root, not a cancellation plateau.

        For shifted infeasible equations like `C_blackbox + f(x)^2 + 1 = C_blackbox` (`C ~ 10^25`),
        `lhs - rhs` evaluates to `0.0` across an entire macroscopic plateau without changing sign.
        Never accepts a flat zero plateau when the expression depends on target variables!
        """
        if not has_probe or sol_x is None or build_env is None:
            return True

        # Check syntactic dependence on target variables
        has_target_var = False
        if target_set:
            combined_src = f"{lhs_s} {rhs_s or ''}"
            for vn in target_set:
                if re.search(rf"\b{re.escape(vn)}\b", combined_src):
                    has_target_var = True
                    break

        # Try cancelling target-independent constant shifts (works even with opaque/non-symbolic functions!)
        if rhs_s is not None and has_target_var:
            cancelled = cancel_constant_shift_in_equation(lhs_s, rhs_s, target_set, sol_env)
            if cancelled is not None:
                c_lhs, c_rhs = cancelled
                try:
                    c_diff = _eval_diff_in_ref(c_lhs, c_rhs, sol_env, ref_u)
                    if not math.isfinite(c_diff) or c_diff != 0.0:
                        return False
                except Exception:
                    pass

        n_v = len(sol_x)
        any_variation = False
        for i in range(n_v):
            xi = float(sol_x[i])
            base_i = max(abs(xi), 1.0)
            fine_zero = False
            for frac in (1e-7, 1e-5, 1e-3, 1e-1, 1.0, 10.0, 1e3, 1e6):
                hi = frac * base_i
                xp = sol_x.copy()
                xm = sol_x.copy()
                xp[i] = xi + hi
                xm[i] = xi - hi
                try:
                    fp = _eval_diff_in_ref(lhs_s, rhs_s, build_env(xp), ref_u)
                    fm = _eval_diff_in_ref(lhs_s, rhs_s, build_env(xm), ref_u)
                except Exception:
                    continue
                if not (math.isfinite(fp) and math.isfinite(fm)):
                    continue
                if fp != 0.0 or fm != 0.0:
                    any_variation = True
                if fp * fm < 0.0:
                    return True
                if frac in (1e-7, 1e-5) and fp == 0.0 and fm == 0.0:
                    fine_zero = True
                if fp != 0.0 and fm != 0.0 and fp * fm > 0.0 and not fine_zero:
                    # Genuine isolated even-multiplicity root grows smoothly from fine scales
                    xp2 = sol_x.copy()
                    xm2 = sol_x.copy()
                    xp2[i] = xi + 2.0 * hi
                    xm2[i] = xi - 2.0 * hi
                    try:
                        fp2 = _eval_diff_in_ref(lhs_s, rhs_s, build_env(xp2), ref_u)
                        fm2 = _eval_diff_in_ref(lhs_s, rhs_s, build_env(xm2), ref_u)
                        if math.isfinite(fp2) and math.isfinite(fm2) and abs(fp2) > abs(fp) and abs(fm2) > abs(fm):
                            return True
                    except Exception:
                        pass
        # Only a true constant identity independent of target variables can pass with zero variation.
        # Any target-dependent expression that evaluates to a flat float64 zero plateau is REJECTED (fail-closed)!
        if has_target_var:
            return False
        return not any_variation

    def _domain_denoms_violated(denoms: list[_sympy.Expr], subs_vec: dict[str, float]) -> bool:
        for d_expr in denoms:
            mp_d = eval_reduced_mp(d_expr, subs_vec)
            if mp_d is None or mp_d[0] == 0:
                return True
        return False

    for raw in _expand_chained_constraints(constraints):
        s = _strip_constraint_label(raw)
        if not s:
            continue
        try:
            sp_cmp = _split_top_level_comparison(s)
            if sp_cmp is None:
                v = eval_expr(s, sol_env)
                ref_u = v.units if isinstance(v, pint.Quantity) else None
                diff_num = _extract_in_unit(v, ref_u)
                red_expr: _sympy.Expr | None = None
                ref_scale = 1.0
                diff_mp_u: mpmath.mpf | None = None
                scale_mp_u: mpmath.mpf | None = None
                dom_denoms_u: list[_sympy.Expr] = []
                if target_set and sol_x is not None and len(sol_x) == len(target_list):
                    built = build_reduced_diff_sympy_with_domain(
                        s, None, var_names=target_set, env=sol_env, var_units=guess_units, ref_unit=ref_u
                    )
                    if built is not None:
                        red_expr, _, ref_scale, dom_denoms_u = built
                        subs_u = _build_vec_subs(sol_x)
                        if dom_denoms_u and _domain_denoms_violated(dom_denoms_u, subs_u):
                            violations.append(f"'{s}' candidate excluded from domain (denominator zero)")
                            continue
                        mp_r = eval_reduced_mp(red_expr, subs_u)
                        if mp_r is not None:
                            diff_mp_u = mp_r[0] / mpmath.mpf(ref_scale)
                            scale_mp_u = mp_r[1] / mpmath.mpf(ref_scale)
                            diff_num = float(diff_mp_u)
                            if diff_mp_u == 0:
                                continue
                if diff_mp_u is None and diff_num == 0.0:
                    if not has_probe or _confirm_non_plateau_zero(s, None, ref_u):
                        continue
                    violations.append(f"'{s}' underflow/cancellation plateau rejected")
                    continue
                if red_expr is not None and not red_expr.free_symbols and (
                    (diff_mp_u is not None and diff_mp_u != 0) or (diff_mp_u is None and diff_num != 0.0)
                ):
                    res_s = mpmath.nstr(diff_mp_u, 6) if diff_mp_u is not None else f"{diff_num:.3g}"
                    violations.append(f"'{s}' is identically infeasible (reduced residual={res_s})")
                    continue
                if has_probe:
                    _, confirmed = _local_grad_and_check(
                        s, None, ref_u, diff_num, red_expr=red_expr, ref_scale=ref_scale, diff_mp=diff_mp_u
                    )
                    if not confirmed:
                        res_s = mpmath.nstr(diff_mp_u, 6) if diff_mp_u is not None else f"{diff_num:.3g}"
                        violations.append(f"'{s}' residual={res_s}")
                else:
                    if diff_mp_u is not None:
                        if abs(diff_mp_u) > mpmath.mpf(eq_abs_tol) + mpmath.mpf(eq_rel_tol) * (scale_mp_u or mpmath.mpf(0)):
                            violations.append(f"'{s}' residual={mpmath.nstr(diff_mp_u, 6)}")
                    elif abs(diff_num) > eq_abs_tol:
                        violations.append(f"'{s}' residual={diff_num:.3g}")
                continue
            lhs_s, op, rhs_s = sp_cmp
            lhs_v = eval_expr(lhs_s, sol_env)
            rhs_v = eval_expr(rhs_s, sol_env)
            diff_v = _safe_diff(lhs_v, rhs_v)
            ref_u = None
            if isinstance(rhs_v, pint.Quantity) and (
                not isinstance(lhs_v, pint.Quantity) or _extract_real_finite(rhs_v.magnitude) != 0.0
            ):
                ref_u = rhs_v.units
            elif isinstance(lhs_v, pint.Quantity):
                ref_u = lhs_v.units
            elif isinstance(diff_v, pint.Quantity):
                ref_u = diff_v.units
            lhs_num = _extract_in_unit(lhs_v, ref_u)
            rhs_num = _extract_in_unit(rhs_v, ref_u)
            diff_num = _extract_in_unit(diff_v, ref_u)
            scale = max(abs(lhs_num), abs(rhs_num))

            # Shift-invariant symbolic reduction & adaptive-dps mpmath evaluation
            red_expr = None
            ref_scale = 1.0
            diff_mp: mpmath.mpf | None = None
            scale_mp: mpmath.mpf | None = None
            dom_denoms: list[_sympy.Expr] = []
            if target_set and sol_x is not None and len(sol_x) == len(target_list):
                built = build_reduced_diff_sympy_with_domain(
                    lhs_s, rhs_s, var_names=target_set, env=sol_env, var_units=guess_units, ref_unit=ref_u
                )
                if built is not None:
                    red_expr, _, ref_scale, dom_denoms = built
                    subs_c = _build_vec_subs(sol_x)
                    if dom_denoms and _domain_denoms_violated(dom_denoms, subs_c):
                        violations.append(f"'{s}' candidate excluded from domain (denominator zero)")
                        continue
                    mp_r = eval_reduced_mp(red_expr, subs_c)
                    if mp_r is not None:
                        diff_mp = mp_r[0] / mpmath.mpf(ref_scale)
                        scale_mp = mp_r[1] / mpmath.mpf(ref_scale)
                        diff_num = float(diff_mp)
                        scale = float(scale_mp)
            else:
                # Even without sol_x/targets, symbolically cancel pure constant shifts (e.g. 10^15 - 10^15)
                built_c = build_reduced_diff_sympy_with_domain(
                    lhs_s, rhs_s, var_names=set(), env=sol_env, ref_unit=ref_u
                )
                if built_c is not None:
                    red_c, _, ref_scale_c, dom_denoms_c = built_c
                    if dom_denoms_c and _domain_denoms_violated(dom_denoms_c, {}):
                        violations.append(f"'{s}' excluded from domain (denominator zero)")
                        continue
                    mp_c = eval_reduced_mp(red_c, {})
                    if mp_c is not None:
                        red_expr = red_c
                        ref_scale = ref_scale_c
                        diff_mp = mp_c[0] / mpmath.mpf(ref_scale_c)
                        scale_mp = mp_c[1] / mpmath.mpf(ref_scale_c)
                        diff_num = float(diff_mp)
                        scale = float(scale_mp)

            # If symbolic path returned None (e.g. opaque function), still strip constant shift before checking
            if diff_mp is None and target_set:
                cancelled_eq = cancel_constant_shift_in_equation(lhs_s, rhs_s, target_set, sol_env)
                if cancelled_eq is not None:
                    c_lhs, c_rhs = cancelled_eq
                    try:
                        c_lv = eval_expr(c_lhs, sol_env)
                        c_rv = eval_expr(c_rhs, sol_env)
                        c_dv = _safe_diff(c_lv, c_rv)
                        c_diff_num = _extract_in_unit(c_dv, ref_u)
                        c_l_num = _extract_in_unit(c_lv, ref_u)
                        c_r_num = _extract_in_unit(c_rv, ref_u)
                        if math.isfinite(c_diff_num):
                            lhs_s, rhs_s = c_lhs, c_rhs
                            diff_num = c_diff_num
                            scale = max(abs(c_l_num), abs(c_r_num))
                    except Exception:
                        pass

            # Tolerance scales strictly from the REDUCED expression (never inflated by cancelled shifts).
            has_vars_in_red = red_expr is None or bool(red_expr.free_symbols)
            machine_tol = (4.0 * eps * scale) if has_vars_in_red else 0.0

            if op in ("==", "="):
                if diff_mp is not None:
                    if diff_mp == 0:
                        continue
                    if not has_vars_in_red:
                        violations.append(
                            f"'{s}' is identically infeasible (reduced residual={mpmath.nstr(diff_mp, 6)})"
                        )
                        continue
                    scale_mp_eff = scale_mp if scale_mp is not None else abs(diff_mp)
                    machine_tol_mp = mpmath.mpf(4) * mpmath.mpf(eps) * scale_mp_eff
                    if strict_eq:
                        st_tol_mp = max(machine_tol_mp, mpmath.mpf("1e-11") * scale_mp_eff)
                        if abs(diff_mp) > st_tol_mp:
                            violations.append(
                                f"'{s}' violated (|diff|={mpmath.nstr(abs(diff_mp), 6)}, strict_tol={mpmath.nstr(st_tol_mp, 4)})"
                            )
                    elif has_probe:
                        _, confirmed = _local_grad_and_check(
                            lhs_s, rhs_s, ref_u, diff_num, red_expr=red_expr, ref_scale=ref_scale, diff_mp=diff_mp
                        )
                        if not confirmed:
                            violations.append(
                                f"'{s}' violated (|diff|={mpmath.nstr(abs(diff_mp), 6)}, machine_tol={mpmath.nstr(machine_tol_mp, 4)})"
                            )
                    else:
                        tol_mp = mpmath.mpf(eq_abs_tol) + mpmath.mpf(eq_rel_tol) * scale_mp_eff
                        if abs(diff_mp) > tol_mp:
                            violations.append(
                                f"'{s}' violated (|diff|={mpmath.nstr(abs(diff_mp), 6)} > tol={mpmath.nstr(tol_mp, 4)})"
                            )
                    continue

                if not has_vars_in_red and diff_num != 0.0:
                    violations.append(f"'{s}' is identically infeasible (reduced residual={diff_num:.3g})")
                    continue
                if diff_num == 0.0:
                    if not has_probe or _confirm_non_plateau_zero(lhs_s, rhs_s, ref_u):
                        continue
                    violations.append(f"'{s}' underflow/cancellation plateau rejected")
                    continue
                if strict_eq:
                    st_tol = max(machine_tol, 1e-11 * scale)
                    if abs(diff_num) > st_tol:
                        violations.append(
                            f"'{s}' violated (|diff|={abs(diff_num):.3g}, strict_tol={st_tol:.3g})"
                        )
                elif has_probe:
                    _, confirmed = _local_grad_and_check(
                        lhs_s, rhs_s, ref_u, diff_num, red_expr=red_expr, ref_scale=ref_scale
                    )
                    if not confirmed:
                        violations.append(
                            f"'{s}' violated (|diff|={abs(diff_num):.3g}, machine_tol={machine_tol:.3g})"
                        )
                else:
                    tol = eq_abs_tol + eq_rel_tol * scale
                    if abs(diff_num) > tol:
                        violations.append(f"'{s}' violated (|diff|={abs(diff_num):.3g} > tol={tol:.3g})")
            elif op == "<":
                is_strict_ok = (diff_mp < 0) if diff_mp is not None else (diff_num < 0.0)
                if is_strict_ok:
                    continue
                violations.append(
                    f"'{s}' strict inequality not attained (open boundary or violated: lhs - rhs = {diff_num:.3g} >= 0)"
                )
            elif op == ">":
                is_strict_ok = (diff_mp > 0) if diff_mp is not None else (diff_num > 0.0)
                if is_strict_ok:
                    continue
                violations.append(
                    f"'{s}' strict inequality not attained (open boundary or violated: lhs - rhs = {diff_num:.3g} <= 0)"
                )
            elif op == "<=":
                if (diff_mp <= 0) if diff_mp is not None else (diff_num <= 0.0):
                    continue
                if has_probe and has_vars_in_red:
                    sens_sum, _ = _local_grad_and_check(
                        lhs_s, rhs_s, ref_u, diff_num, red_expr=red_expr, ref_scale=ref_scale
                    )
                    tol = machine_tol + ineq_rel_tol * sens_sum
                else:
                    tol = machine_tol + ineq_abs_tol
                if diff_num > tol:
                    violations.append(f"'{s}' violated (lhs - rhs = {diff_num:.3g} > tol={tol:.3g})")
            elif op == ">=":
                if (diff_mp >= 0) if diff_mp is not None else (diff_num >= 0.0):
                    continue
                if has_probe and has_vars_in_red:
                    sens_sum, _ = _local_grad_and_check(
                        lhs_s, rhs_s, ref_u, diff_num, red_expr=red_expr, ref_scale=ref_scale
                    )
                    tol = machine_tol + ineq_rel_tol * sens_sum
                else:
                    tol = machine_tol + ineq_abs_tol
                if -diff_num > tol:
                    violations.append(f"'{s}' violated (rhs - lhs = {-diff_num:.3g} > tol={tol:.3g})")
        except Exception as exc:
            violations.append(f"'{s}' evaluation failed ({exc})")

    return violations


def _eval_constraint_residual(
    constraint: str,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
    fixed_scale: float | None = None,
) -> tuple[str, float]:
    """Evaluate a constraint 'lhs = rhs', 'lhs <= rhs', 'lhs >= rhs', 'lhs < rhs', or 'lhs > rhs'."""
    s = _strip_constraint_label(constraint)
    sp = _split_top_level_comparison(s)
    if sp is not None:
        lhs_s, op, rhs_s = sp
        lhs_v = eval_expr(lhs_s, env)
        rhs_v = eval_expr(rhs_s, env)
        diff = _safe_diff(lhs_v, rhs_v)
        scale = fixed_scale if (fixed_scale is not None and fixed_scale > 0) else max(1.0, abs(_strip_quantity(rhs_v)))
        val = _strip_quantity(diff) / scale
        if op in ("<=", "<"):
            return ("ineq", -val)  # scipy SLSQP expects >= 0
        if op in (">=", ">"):
            return ("ineq", val)
        return ("eq", val)

    v = eval_expr(s, env)
    return ("eq", _strip_quantity(v))


def _probe_constraint_scales(
    constraints: list[str],
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
) -> list[float]:
    """Compute constant per-constraint normalization scales once at the initial guess.

    Using a fixed scale per equation preserves exact linearity and smooth Jacobians
    when the right-hand side depends on the solve variables (e.g. `(x - a)/b = (y - c)/d`).
    """
    scales: list[float] = []
    for raw in constraints:
        s = _strip_constraint_label(raw)
        sc = 1.0
        for op in ("<=", ">=", "==", "<", ">", "="):
            if op in s and (op != "=" or ":=" not in s):
                lhs_s, rhs_s = s.split(op, 1)
                try:
                    rv = abs(_strip_quantity(eval_expr(rhs_s.strip(), env)))
                    lv = abs(_strip_quantity(eval_expr(lhs_s.strip(), env)))
                    cand = max(1.0, rv, lv)
                    if math.isfinite(cand):
                        sc = cand
                except Exception:
                    pass
                break
        scales.append(sc)
    return scales


def _expand_chained_constraints(constraints: list[str]) -> list[str]:
    """Split Mathcad chained inequalities like `1 * mm < dw < 5 * mm` into pairwise constraints."""
    import re as _re

    out: list[str] = []
    cmp_re = _re.compile(r"\s*(<=|>=|<|>)\s*")
    for raw in constraints:
        s = _strip_constraint_label(raw)
        if not s:
            continue
        parts = cmp_re.split(s)
        # Normal single comparison has 3 parts: [lhs, op, rhs]. Chained has 5+: [a, op1, b, op2, c, ...].
        if len(parts) >= 5 and len(parts) % 2 == 1:
            # Skip splitting if any segment contains unmatched parentheses
            if all(p.count("(") == p.count(")") for p in parts[0::2]):
                for i in range(0, len(parts) - 2, 2):
                    out.append(f"{parts[i].strip()} {parts[i + 1]} {parts[i + 2].strip()}")
                continue
        out.append(s)
    return out


def execute_solve_block(
    region: Region,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
    precision: int = 4,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Run a Mathcad-style Solve Block and return (updated_env_vars, display_summary)."""
    import re as _re

    ureg = get_ureg()
    targets = list(region.targets) if region.targets else list(region.guesses.keys())
    if not targets:
        raise ValueError("Solve block requires at least one target variable.")

    mode = region.solve_mode or "find"
    objective = (region.objective or "").strip()

    # Mathcad Prime syntax: `Minimize(W, dw, Dm, N)` where `W(dw, Dm, N) := ...` lives in guesses/constraints
    if mode in ("minimize", "maximize") and not objective and len(targets) >= 2:
        fn_name = targets[0].strip()
        fn_pat = _re.compile(rf"^{_re.escape(fn_name)}\s*\(([^)]*)\)$")
        for gkey, gexpr in list(region.guesses.items()):
            m = fn_pat.match(str(gkey).strip())
            if m and str(gexpr).strip():
                objective = str(gexpr).strip()
                targets = targets[1:]
                break
        if not objective and fn_name in env and callable(env[fn_name]):
            args_s = ", ".join(targets[1:])
            objective = f"{fn_name}({args_s})"
            targets = targets[1:]

    # Expand chained inequalities (`1*mm < dw < 5*mm`) into SLSQP-compatible pairs
    expanded_constraints = _expand_chained_constraints(list(region.constraints))

    # Evaluate non-target Guess/Given local definitions into a scoped base env
    local_base = dict(env)
    for gvar, gexpr in region.guesses.items():
        if gvar in targets or not str(gexpr).strip():
            continue
        if "(" in str(gvar):
            continue
        try:
            local_base[gvar] = eval_expr(str(gexpr), local_base)
        except Exception:
            pass

    if mode == "odesolve":
        return _execute_odesolve_block(region, targets, expanded_constraints, eval_expr, local_base, ureg)

    guess_units: dict[str, pint.Unit | None] = {}
    x0: list[float] = []
    for var in targets:
        if var in region.guesses and str(region.guesses[var]).strip():
            gval = eval_expr(str(region.guesses[var]), local_base)
        elif var in local_base:
            gval = local_base[var]
        else:
            gval = 1.0
        if isinstance(gval, pint.Quantity):
            guess_units[var] = gval.units
            x0.append(float(gval.magnitude))
        else:
            guess_units[var] = None
            x0.append(float(gval))

    def _build_env(vec: np.ndarray) -> dict[str, Any]:
        local = dict(local_base)
        for i, var in enumerate(targets):
            u = guess_units[var]
            local[var] = ureg.Quantity(float(vec[i]), u) if u is not None else float(vec[i])
        return local

    x0_arr = np.array(x0, dtype=float)
    target_set_sb = set(targets)

    # Pre-build algebraically reduced symbolic constraint residuals so even shifted systems
    # like `10^15 + x^2 - 4 = 10^15` solve to full precision without float64 cancellation.
    reduced_c_cache: dict[str, tuple[str, Any, float] | None] = {}

    def _get_reduced_constraint_fn(c_str: str, probe_env_c: dict[str, Any]) -> tuple[str, Any, float] | None:
        if c_str in reduced_c_cache:
            return reduced_c_cache[c_str]
        s_cl = _strip_constraint_label(c_str)
        sp_c = _split_top_level_comparison(s_cl)
        if sp_c is None:
            lhs_s, op_c, rhs_s = s_cl, "=", None
        else:
            lhs_s, op_c, rhs_s = sp_c
        kind_c = "ineq" if op_c in ("<=", "<", ">=", ">") else "eq"
        sign_c = -1.0 if op_c in ("<=", "<") else 1.0
        # Validate units / dimensionality once at probe_env_c via eval_expr
        try:
            if rhs_s is None:
                _ = _extract_real_finite(eval_expr(lhs_s, probe_env_c))
            else:
                _ = _extract_real_finite(_safe_diff(eval_expr(lhs_s, probe_env_c), eval_expr(rhs_s, probe_env_c)))
        except Exception:
            reduced_c_cache[c_str] = None
            return None
        built_c = build_reduced_diff_sympy(
            lhs_s, rhs_s, var_names=target_set_sb, env=local_base, var_units=guess_units
        )
        if built_c is None:
            reduced_c_cache[c_str] = None
            return None
        red_e, target_syms_c, _ = built_c
        sym_args = [target_syms_c.get(vn, _sympy.Symbol(vn, real=True)) for vn in targets]
        try:
            fn_fast = _sympy.lambdify(sym_args, red_e, modules=_SAFE_LAMBDIFY_MODULES)
            v_test = float(fn_fast(*[float(x0_arr[i]) for i in range(len(targets))]))
            if not math.isfinite(v_test):
                reduced_c_cache[c_str] = None
                return None
        except Exception:
            reduced_c_cache[c_str] = None
            return None
        res_tuple = (kind_c, fn_fast, sign_c)
        reduced_c_cache[c_str] = res_tuple
        return res_tuple

    def _eval_c_res_fast(c_str: str, vec: np.ndarray, fixed_scale: float = 1.0, probe_env_c: dict[str, Any] | None = None) -> tuple[str, float]:
        rc = reduced_c_cache.get(c_str)
        if rc is None and c_str not in reduced_c_cache and probe_env_c is not None:
            rc = _get_reduced_constraint_fn(c_str, probe_env_c)
        if rc is not None:
            kind_c, fn_fast, sign_c = rc
            try:
                val = float(fn_fast(*[float(vec[i]) for i in range(len(targets))]))
                if math.isfinite(val):
                    sc = fixed_scale if (fixed_scale and fixed_scale > 0.0) else 1.0
                    return kind_c, sign_c * val / sc
            except Exception:
                pass
        return _eval_constraint_residual(c_str, eval_expr, _build_env(vec), fixed_scale=fixed_scale)

    if mode == "find":
        # Check if pure equality system of n equations for n unknowns -> use root / least_squares
        probe_env = _build_env(x0_arr)
        for c_str in expanded_constraints:
            _get_reduced_constraint_fn(c_str, probe_env)
        fixed_scales: list[float] = []
        for c_str in expanded_constraints:
            rc = reduced_c_cache.get(c_str)
            if rc is not None:
                try:
                    rv0 = abs(float(rc[1](*[float(x0_arr[i]) for i in range(len(targets))])))
                    fixed_scales.append(max(1.0, rv0) if math.isfinite(rv0) else 1.0)
                    continue
                except Exception:
                    pass
            fixed_scales.append(_probe_constraint_scales([c_str], eval_expr, probe_env)[0])
        probe_types = [
            _eval_c_res_fast(c, x0_arr, fixed_scale=sc, probe_env_c=probe_env)[0]
            for c, sc in zip(expanded_constraints, fixed_scales)
        ]
        has_ineq = any(t == "ineq" for t in probe_types)

        if not has_ineq and len(expanded_constraints) >= len(targets):
            t_start_sb = time.monotonic()
            sb_budget_sec = 4.0

            class _SolveBudgetExceeded(Exception):
                pass

            def _res_vec(vec: np.ndarray) -> np.ndarray:
                if (time.monotonic() - t_start_sb) > sb_budget_sec:
                    raise _SolveBudgetExceeded()
                return np.array(
                    [
                        _eval_c_res_fast(c, vec, fixed_scale=sc)[1]
                        for c, sc in zip(expanded_constraints, fixed_scales)
                    ],
                    dtype=float,
                )

            best_x = x0_arr
            best_norm = float("inf")
            sol_msg = "time budget exceeded"
            try:
                r0_vec = _res_vec(x0_arr)
                init_norm = float(np.linalg.norm(r0_vec)) if np.all(np.isfinite(r0_vec)) else 1.0
                tol_ok = min(1e-6, max(1e-9, 1e-7 * init_norm))

                if len(expanded_constraints) == len(targets):
                    sol = optimize.root(_res_vec, x0_arr, method="hybr", tol=1e-9, options={"maxfev": 200})
                    sol_msg = str(sol.message)
                    best_x = sol.x if np.all(np.isfinite(sol.x)) else x0_arr
                    best_norm = float(np.linalg.norm(_res_vec(best_x)))
                else:
                    # Overdetermined equality system (M > N, e.g. Markov chains with normalization):
                    # Trust-Region Reflective nonlinear least-squares (`trf`) handles rank-deficient/redundant eqs cleanly.
                    sol_ov = optimize.least_squares(
                        _res_vec,
                        x0_arr,
                        method="trf",
                        xtol=1e-10,
                        ftol=1e-10,
                        gtol=1e-10,
                        x_scale="jac",
                        max_nfev=300,
                    )
                    sol_msg = str(sol_ov.message)
                    best_x = sol_ov.x if np.all(np.isfinite(sol_ov.x)) else x0_arr
                    best_norm = float(np.linalg.norm(_res_vec(best_x)))
                if best_norm > tol_ok:
                    sol_ls = optimize.least_squares(
                        _res_vec,
                        best_x,
                        xtol=1e-9,
                        ftol=1e-9,
                        x_scale="jac",
                        diff_step=1e-4,
                        max_nfev=200,
                    )
                    if np.all(np.isfinite(sol_ls.x)):
                        n_ls = float(np.linalg.norm(_res_vec(sol_ls.x)))
                        if n_ls < best_norm:
                            best_x, best_norm = sol_ls.x, n_ls
                if best_norm > tol_ok:
                    # Derivative-free Powell fallback for piecewise/discontinuous engineering constitutive laws
                    # (e.g. rectangular concrete stress block in RC sections where Jacobian vanishes locally)
                    scale_vec = np.maximum(np.abs(x0_arr) * 10.0, 1e-3)

                    def _df_obj(u_vec: np.ndarray) -> float:
                        rv = _res_vec(u_vec * scale_vec)
                        return float(np.dot(rv, rv))

                    res_pw = optimize.minimize(
                        _df_obj,
                        best_x / scale_vec,
                        method="Powell",
                        options={"maxiter": 100, "maxfev": 800, "xtol": 1e-6, "ftol": 1e-10},
                    )
                    cand_x = res_pw.x * scale_vec
                    if np.all(np.isfinite(cand_x)):
                        n_pw = float(np.linalg.norm(_res_vec(cand_x)))
                        if n_pw < best_norm:
                            best_x, best_norm = cand_x, n_pw
                    if best_norm > tol_ok:
                        sol_ls2 = optimize.least_squares(
                            _res_vec,
                            best_x,
                            xtol=1e-8,
                            ftol=1e-8,
                            x_scale="jac",
                            diff_step=0.05,
                            max_nfev=160,
                        )
                        if np.all(np.isfinite(sol_ls2.x)):
                            n_ls2 = float(np.linalg.norm(_res_vec(sol_ls2.x)))
                            if n_ls2 < best_norm:
                                best_x, best_norm = sol_ls2.x, n_ls2
            except _SolveBudgetExceeded:
                pass
            if not np.all(np.isfinite(best_x)):
                raise RuntimeError(f"Solve block failed to find a finite solution: {sol_msg}")
            violations = _verify_solve_constraints(
                expanded_constraints,
                eval_expr,
                _build_env(best_x),
                sol_x=best_x,
                build_env=_build_env,
                targets=targets,
                guess_units=guess_units,
            )
            if violations:
                raise RuntimeError(
                    f"Solve block did not find a valid solution (residual={best_norm:.3g}): {'; '.join(violations)}"
                )
            sol_x = best_x
        else:
            # Constrained feasibility / underdetermined solve via SLSQP + fallback + mandatory strict verification
            scale_vec = np.where(np.abs(x0_arr) > 1e-12, np.abs(x0_arr), 1.0)
            u0 = x0_arr / scale_vec

            def _feasibility_obj(u_vec: np.ndarray) -> float:
                xv = u_vec * scale_vec
                pen = 0.0
                for c, sc in zip(expanded_constraints, fixed_scales):
                    kind, r = _eval_c_res_fast(c, xv, fixed_scale=sc)
                    if kind == "eq":
                        pen += r * r
                    elif r < 0:
                        pen += r * r
                return pen

            scipy_cons = []
            for idx_c, c_str in enumerate(expanded_constraints):
                kind = probe_types[idx_c]
                sc_c = fixed_scales[idx_c]
                scipy_cons.append(
                    {
                        "type": kind,
                        "fun": (
                            lambda u_vec, cs=c_str, sc=sc_c: _eval_c_res_fast(
                                cs, u_vec * scale_vec, fixed_scale=sc
                            )[1]
                        ),
                    }
                )
            res = optimize.minimize(
                _feasibility_obj, u0, method="SLSQP", constraints=scipy_cons, tol=1e-10, options={"maxiter": 600}
            )
            cand_x = res.x * scale_vec if np.all(np.isfinite(res.x)) else x0_arr
            violations = _verify_solve_constraints(
                expanded_constraints,
                eval_expr,
                _build_env(cand_x),
                sol_x=cand_x,
                build_env=_build_env,
                targets=targets,
                guess_units=guess_units,
            )
            if violations:
                try:
                    res_tc = optimize.minimize(
                        _feasibility_obj,
                        u0,
                        method="trust-constr",
                        constraints=scipy_cons,
                        options={"maxiter": 600},
                    )
                    if np.all(np.isfinite(res_tc.x)):
                        tc_x = res_tc.x * scale_vec
                        tc_viol = _verify_solve_constraints(
                            expanded_constraints,
                            eval_expr,
                            _build_env(tc_x),
                            sol_x=tc_x,
                            build_env=_build_env,
                            targets=targets,
                            guess_units=guess_units,
                        )
                        if not tc_viol:
                            cand_x, violations = tc_x, []
                except Exception:
                    pass
            if violations:
                try:
                    res_pw = optimize.minimize(
                        _feasibility_obj,
                        u0,
                        method="Powell",
                        options={"maxiter": 400, "xtol": 1e-8, "ftol": 1e-12},
                    )
                    if np.all(np.isfinite(res_pw.x)):
                        pw_x = res_pw.x * scale_vec
                        pw_viol = _verify_solve_constraints(
                            expanded_constraints,
                            eval_expr,
                            _build_env(pw_x),
                            sol_x=pw_x,
                            build_env=_build_env,
                            targets=targets,
                            guess_units=guess_units,
                        )
                        if not pw_viol:
                            cand_x, violations = pw_x, []
                except Exception:
                    pass
            if not np.all(np.isfinite(cand_x)) or violations:
                raise RuntimeError(
                    f"Solve block constraints are infeasible: {'; '.join(violations) if violations else res.message}"
                )
            sol_x = cand_x
    elif mode == "minerr":
        # Mathcad Minerr: nonlinear least-squares minimization of constraint residuals (eq + violated ineq)
        # preserving Pint physical units and variable scaling.
        if not expanded_constraints:
            raise ValueError("Solve block in 'minerr' mode requires at least one constraint.")
        scale_vec = np.where(np.abs(x0_arr) > 1e-12, np.abs(x0_arr), 1.0)
        u0 = x0_arr / scale_vec
        t_start_me = time.monotonic()
        me_budget_sec = 4.0

        class _MinerrBudgetExceeded(Exception):
            pass

        best_u_live = u0.copy()
        best_cost_live = float("inf")

        def _minerr_vec(u_vec: np.ndarray) -> np.ndarray:
            nonlocal best_u_live, best_cost_live
            if (time.monotonic() - t_start_me) > me_budget_sec:
                raise _MinerrBudgetExceeded()
            le = _build_env(u_vec * scale_vec)
            res_list: list[float] = []
            for c_str in expanded_constraints:
                # Use unscaled residuals (`fixed_scale=1.0`) so Minerr least-squares weights are
                # strictly invariant under equivalent rearrangements (`x = 2` vs `x - 2 = 0`).
                kind, r = _eval_constraint_residual(c_str, eval_expr, le, fixed_scale=1.0)
                if kind == "eq":
                    res_list.append(r)
                else:
                    # Inequality residual r >= 0 is satisfied; penalize only violation (-r > 0)
                    res_list.append(min(0.0, r))
            arr_r = np.asarray(res_list, dtype=float)
            c_now = float(np.dot(arr_r, arr_r))
            if np.isfinite(c_now) and c_now < best_cost_live:
                best_cost_live = c_now
                best_u_live = np.asarray(u_vec, dtype=float).copy()
            return arr_r

        best_u = u0
        best_cost = float("inf")
        try:
            sol_trf = optimize.least_squares(
                _minerr_vec,
                u0,
                method="trf",
                xtol=1e-10,
                ftol=1e-10,
                gtol=1e-10,
                x_scale="jac",
                max_nfev=400,
            )
            best_u = sol_trf.x if np.all(np.isfinite(sol_trf.x)) else best_u_live
            best_cost = float(np.dot(_minerr_vec(best_u), _minerr_vec(best_u)))
            if best_cost > 1e-10 and (time.monotonic() - t_start_me) < me_budget_sec:
                try:
                    res_pw = optimize.minimize(
                        lambda uv: float(np.dot(_minerr_vec(uv), _minerr_vec(uv))),
                        best_u,
                        method="Powell",
                        options={"maxiter": 200, "xtol": 1e-8, "ftol": 1e-10},
                    )
                    if np.all(np.isfinite(res_pw.x)):
                        c_pw = float(np.dot(_minerr_vec(res_pw.x), _minerr_vec(res_pw.x)))
                        if c_pw < best_cost:
                            best_u, best_cost = res_pw.x, c_pw
                except _MinerrBudgetExceeded:
                    best_u = best_u_live
                except Exception:
                    pass
        except _MinerrBudgetExceeded:
            best_u = best_u_live
        sol_x = best_u * scale_vec
    else:
        sign = 1.0 if mode == "minimize" else -1.0
        if not objective:
            raise ValueError(f"Solve block in '{mode}' mode requires an objective expression.")

        scale_vec = np.where(np.abs(x0_arr) > 1e-12, np.abs(x0_arr), 1.0)
        obj0_raw = eval_expr(objective, _build_env(x0_arr))
        obj_base_unit = obj0_raw.to_base_units().units if isinstance(obj0_raw, pint.Quantity) else None

        # Optional exact symbolic objective for shift- and scale-invariant mpmath comparisons (1e-30..1e30)
        obj_red_built = build_reduced_diff_sympy(
            objective, None, var_names=target_set_sb, env=local_base, var_units=guess_units, ref_unit=obj_base_unit
        )
        obj_red_expr = obj_red_built[0] if obj_red_built is not None else None
        obj_red_ref_scale = obj_red_built[2] if obj_red_built is not None else 1.0

        # Shift-invariant fallback for objectives with opaque/non-symbolic functions (e.g. `10^25 + 1e-25*f_opaque(x)`):
        # dropping target-independent top-level additive shifts never changes the argmin/argmax!
        obj_eval_expr = objective
        if obj_red_expr is None:
            stripped_obj = strip_constant_shift_from_objective(objective, target_set_sb)
            if stripped_obj is not None:
                try:
                    test_s_v = eval_expr(stripped_obj, _build_env(x0_arr))
                    _ = _strip_quantity(test_s_v)
                    obj_eval_expr = stripped_obj
                except Exception:
                    obj_eval_expr = objective

        def _obj_raw_val(u_vec: np.ndarray) -> float:
            le = _build_env(u_vec * scale_vec)
            val = eval_expr(obj_eval_expr, le)
            if obj_base_unit is not None and isinstance(val, pint.Quantity):
                return float(val.to(obj_base_unit).magnitude)
            return _strip_quantity(val)

        def _obj_signed_diff(u_cand: np.ndarray, u_ref: np.ndarray) -> tuple[float, float]:
            """Return `(sign * (f(u_cand) - f(u_ref)), noise_floor)` scale-invariantly (using mpmath when available)."""
            eps_f = 2.220446049250313e-16
            if obj_red_expr is not None:
                xc = u_cand * scale_vec
                xr = u_ref * scale_vec
                mp_c = eval_reduced_mp(obj_red_expr, {vn: float(xc[i]) for i, vn in enumerate(targets)})
                mp_r = eval_reduced_mp(obj_red_expr, {vn: float(xr[i]) for i, vn in enumerate(targets)})
                if mp_c is not None and mp_r is not None:
                    d_mp = (mp_c[0] - mp_r[0]) * mpmath.mpf(sign) / mpmath.mpf(obj_red_ref_scale)
                    sc_mp = max(mp_c[1], mp_r[1]) / mpmath.mpf(obj_red_ref_scale)
                    # mpmath noise is ~10^-(dps-15), practically zero vs float64 variations
                    dps_u = min(mp_c[2], mp_r[2])
                    n_mp = (mpmath.mpf(10) ** (-(dps_u - 15))) * sc_mp
                    return float(d_mp), float(n_mp)
            fc = _obj_raw_val(u_cand)
            fr = _obj_raw_val(u_ref)
            if not (math.isfinite(fc) and math.isfinite(fr)):
                return float("nan"), float("inf")
            return sign * (fc - fr), 32.0 * eps_f * max(abs(fc), abs(fr))

        u0 = x0_arr / scale_vec
        # Scale-invariant objective normalization: probe gradient & unit-step variation with ZERO absolute cutoff
        # so objectives scaled by 1e-30..1e30 (e.g. `1e-20*x`) normalize cleanly to O(1).
        obj0 = abs(_obj_raw_val(u0))
        grad_scale_probe = 0.0
        for j in range(len(u0)):
            for hj in (1e-6 * max(1.0, abs(float(u0[j]))), 1.0):
                up = u0.copy()
                um = u0.copy()
                up[j] += hj
                um[j] -= hj
                try:
                    dp, _ = _obj_signed_diff(up, um)
                    if math.isfinite(dp) and dp != 0.0:
                        grad_scale_probe = max(grad_scale_probe, abs(dp) / (2.0 * hj))
                        break
                except Exception:
                    continue
        if grad_scale_probe > 0.0 and math.isfinite(grad_scale_probe):
            obj_scale = grad_scale_probe
        elif math.isfinite(obj0) and obj0 > 0.0:
            obj_scale = obj0
        else:
            obj_scale = 1.0

        def _obj_fn(u_vec: np.ndarray) -> float:
            return sign * _obj_raw_val(u_vec) / obj_scale

        probe_env = _build_env(x0_arr)
        for c_str in expanded_constraints:
            _get_reduced_constraint_fn(c_str, probe_env)
        scipy_cons = []
        cons_specs: list[tuple[str, str, float]] = []
        for c_str in expanded_constraints:
            kind, r0 = _eval_c_res_fast(c_str, x0_arr, fixed_scale=1.0, probe_env_c=probe_env)
            c_scale = abs(r0) if (math.isfinite(r0) and abs(r0) > 1.0) else 1.0
            cons_specs.append((kind, c_str, c_scale))
            scipy_cons.append(
                {
                    "type": kind,
                    "fun": (
                        lambda u_vec, cs=c_str, sc=c_scale: _eval_c_res_fast(
                            cs, u_vec * scale_vec, fixed_scale=sc
                        )[1]
                    ),
                }
            )

        def _max_violation(u_vec: np.ndarray) -> float:
            if not cons_specs:
                return 0.0
            xv = u_vec * scale_vec
            mv = 0.0
            for kind, cs, sc in cons_specs:
                _, rv_s = _eval_c_res_fast(cs, xv, fixed_scale=sc)
                viol = abs(rv_s) if kind == "eq" else max(0.0, -rv_s)
                if viol > mv:
                    mv = viol
            return mv

        opt_kwargs: dict[str, Any] = {"maxiter": 600}
        if scipy_cons:
            opt_kwargs["ftol"] = 1e-11
        res = optimize.minimize(
            _obj_fn,
            u0,
            method="SLSQP" if scipy_cons else "BFGS",
            constraints=scipy_cons,
            options=opt_kwargs,
        )
        res_viol = _max_violation(res.x) if np.all(np.isfinite(res.x)) else float("inf")
        if not np.all(np.isfinite(res.x)) or not res.success or (scipy_cons and res_viol > 1e-5):
            alt_method = "trust-constr" if scipy_cons else "Nelder-Mead"
            try:
                res_alt = optimize.minimize(
                    _obj_fn,
                    u0,
                    method=alt_method,
                    constraints=scipy_cons if scipy_cons else (),
                    options={"maxiter": 800},
                )
                if np.all(np.isfinite(res_alt.x)):
                    alt_viol = _max_violation(res_alt.x)
                    if (
                        not np.all(np.isfinite(res.x))
                        or (res_alt.success and not res.success and alt_viol <= 1e-5)
                        or (alt_viol < res_viol - 1e-6)
                        or (alt_viol <= 1e-5 and res_alt.fun < res.fun and (res_alt.success or not res.success))
                    ):
                        res = res_alt
            except Exception:
                pass
        if not np.all(np.isfinite(res.x)):
            raise RuntimeError(f"Optimization failed: {res.message}")
        sol_x = res.x * scale_vec
        sol_env_opt = _build_env(sol_x)
        # Verify objective is finite real and EVERY original constraint is strictly satisfied (NO open-boundary bypass!)
        obj_star_raw = _extract_real_finite(eval_expr(objective, sol_env_opt))
        if expanded_constraints:
            opt_violations = _verify_solve_constraints(
                expanded_constraints,
                eval_expr,
                sol_env_opt,
                sol_x=sol_x,
                build_env=_build_env,
                targets=targets,
                guess_units=guess_units,
            )
            if opt_violations:
                raise RuntimeError(
                    f"Optimization problem has no feasible solution: {'; '.join(opt_violations)}"
                )

        # Scale-invariant independent optimality & boundedness verification
        # (rejects unbounded Minimize/Maximize at ANY objective scale 1e-30..1e30 & non-converged stops)
        u_star = np.asarray(res.x, dtype=float)
        f_star = _obj_fn(u_star)
        if not math.isfinite(f_star) or not math.isfinite(obj_star_raw):
            raise RuntimeError("Optimization objective diverged to non-finite value.")

        n_opt = len(u_star)
        g_u = np.zeros(n_opt, dtype=float)
        for j in range(n_opt):
            hj = 1e-6 * max(1.0, abs(float(u_star[j])))
            up = u_star.copy()
            um = u_star.copy()
            up[j] += hj
            um[j] -= hj
            try:
                dg, _ = _obj_signed_diff(up, um)
                if math.isfinite(dg):
                    g_u[j] = dg / (2.0 * hj)
            except Exception:
                pass

        probe_dirs: list[np.ndarray] = []
        gn = float(np.linalg.norm(g_u))
        if gn > 0.0 and math.isfinite(gn):
            probe_dirs.append(-g_u / gn)
        # Project negative gradient onto nullspace of active constraints (catches unbounded rays on subspaces)
        if expanded_constraints and gn > 0.0 and math.isfinite(gn):
            act_rows: list[np.ndarray] = []
            for kind, c_str, c_sc in cons_specs:
                try:
                    _, rv0_s = _eval_c_res_fast(c_str, u_star * scale_vec, fixed_scale=c_sc)
                    if kind == "eq" or abs(rv0_s) <= 1e-4:
                        row = np.zeros(n_opt, dtype=float)
                        for j in range(n_opt):
                            hj = 1e-6 * max(1.0, abs(float(u_star[j])))
                            up = u_star.copy()
                            um = u_star.copy()
                            up[j] += hj
                            um[j] -= hj
                            rp = _eval_c_res_fast(c_str, up * scale_vec, fixed_scale=c_sc)[1]
                            rm = _eval_c_res_fast(c_str, um * scale_vec, fixed_scale=c_sc)[1]
                            row[j] = (rp - rm) / (2.0 * hj)
                        if np.all(np.isfinite(row)) and float(np.linalg.norm(row)) > 0.0:
                            act_rows.append(row)
                except Exception:
                    continue
            if act_rows:
                try:
                    a_mat = np.asarray(act_rows, dtype=float)
                    _, s_a, vt_a = np.linalg.svd(a_mat, full_matrices=True)
                    rank_a = int(np.sum(s_a > 1e-8 * max(1e-300, float(s_a[0]))))
                    if rank_a < n_opt:
                        null_basis = vt_a[rank_a:, :]
                        d_proj = null_basis.T @ (null_basis @ (-g_u))
                        dn = float(np.linalg.norm(d_proj))
                        if dn > 0.0 and math.isfinite(dn):
                            probe_dirs.append(d_proj / dn)
                except Exception:
                    pass
        for j in range(n_opt):
            ej = np.zeros(n_opt, dtype=float)
            ej[j] = 1.0
            probe_dirs.append(ej)
            probe_dirs.append(-ej)

        eq_specs = [(c_str, c_sc) for kind, c_str, c_sc in cons_specs if kind == "eq"]

        def _project_onto_equalities(u_cand: np.ndarray) -> np.ndarray:
            """Project a tangent probe point back onto nonlinear equality constraints via Gauss-Newton steps."""
            if not eq_specs:
                return u_cand
            u_cur = u_cand.copy()
            m_eq = len(eq_specs)
            for _ in range(4):
                if not np.all(np.isfinite(u_cur)):
                    break
                r_vec = np.empty(m_eq, dtype=float)
                xc = u_cur * scale_vec
                for idx_e, (cs_e, sc_e) in enumerate(eq_specs):
                    r_vec[idx_e] = _eval_c_res_fast(cs_e, xc, fixed_scale=sc_e)[1]
                if not np.all(np.isfinite(r_vec)) or float(np.max(np.abs(r_vec))) <= 1e-13:
                    break
                j_eq = np.zeros((m_eq, n_opt), dtype=float)
                for j_col in range(n_opt):
                    hj = 1e-6 * max(1.0, abs(float(u_cur[j_col])))
                    up = u_cur.copy()
                    um = u_cur.copy()
                    up[j_col] += hj
                    um[j_col] -= hj
                    xp = up * scale_vec
                    xm = um * scale_vec
                    for idx_e, (cs_e, sc_e) in enumerate(eq_specs):
                        rp = _eval_c_res_fast(cs_e, xp, fixed_scale=sc_e)[1]
                        rm = _eval_c_res_fast(cs_e, xm, fixed_scale=sc_e)[1]
                        j_eq[idx_e, j_col] = (rp - rm) / (2.0 * hj)
                if not np.all(np.isfinite(j_eq)):
                    break
                du_eq, *_ = np.linalg.lstsq(j_eq, r_vec, rcond=1e-12)
                if not np.all(np.isfinite(du_eq)) or float(np.linalg.norm(du_eq)) <= 1e-14:
                    break
                u_cur = u_cur - du_eq
            return u_cur

        def _is_feasible_point(u_pt: np.ndarray) -> bool:
            x_pt = u_pt * scale_vec
            if not np.all(np.isfinite(x_pt)):
                return False
            if not expanded_constraints:
                return True
            return not _verify_solve_constraints(
                expanded_constraints,
                eval_expr,
                _build_env(x_pt),
                sol_x=x_pt,
                build_env=_build_env,
                strict_eq=True,
                targets=targets,
                guess_units=guess_units,
            )

        u_step_base = max(1.0, float(np.linalg.norm(u_star)))
        # Detect whether any constraint is a strict open inequality (< or >)
        has_strict_ineq = False
        for c_str in expanded_constraints:
            sp_c = _split_top_level_comparison(_strip_constraint_label(c_str))
            if sp_c is not None and sp_c[1] in ("<", ">"):
                has_strict_ineq = True
                break

        # Purely relative local improvement threshold (NO fixed 1e-12 / max(1.0, ...) floor!):
        f_raw_star_abs = abs(_obj_raw_val(u_star))
        rel_local_tol = 1e-7 * f_raw_star_abs
        alphas_local = (1e-4, 1e-3, 1e-2, 1e-1, 1.0)

        # Build fine backtracking step scales for open-boundary attainability detection
        # (catches arbitrary equivalent open constraints like `x^3 > 0`, `x^2 > 0`, `(x - 1)^5 < 0`
        # even when SLSQP stops at distance 1e-8..1e-12 from the open boundary!)
        fine_steps: list[float] = []
        if has_strict_ineq:
            for j_c in range(n_opt):
                cj = abs(float(u_star[j_c]))
                if cj > 0.0 and math.isfinite(cj):
                    fine_steps.extend([0.5 * cj, 0.25 * cj, 0.1 * cj, 0.05 * cj])
            for exp_s in (-5, -6, -7, -8, -9, -10, -11, -12, -13, -14):
                fine_steps.append((10.0**exp_s) * u_step_base)
            # Deduplicate while preserving descending order
            fine_steps = sorted({st for st in fine_steps if st > 0.0 and math.isfinite(st)}, reverse=True)

        for d_vec in probe_dirs:
            # 1. Local strict improvement probe around u_star
            for alpha in alphas_local:
                u_pr_raw = u_star + (alpha * u_step_base) * d_vec
                if not np.all(np.isfinite(u_pr_raw * scale_vec)):
                    continue
                try:
                    u_pr = _project_onto_equalities(u_pr_raw) if eq_specs else u_pr_raw
                    if not _is_feasible_point(u_pr):
                        continue
                    df1, noise1 = _obj_signed_diff(u_pr, u_star)
                    thr1 = max(noise1, rel_local_tol)
                    if math.isfinite(df1) and df1 < -thr1:
                        # Confirm strict continued descent at 2*alpha (rules out solver tolerance jitter around true minimum)
                        u_pr2_raw = u_star + (2.0 * alpha * u_step_base) * d_vec
                        u_pr2 = _project_onto_equalities(u_pr2_raw) if eq_specs else u_pr2_raw
                        if _is_feasible_point(u_pr2):
                            df2, noise2 = _obj_signed_diff(u_pr2, u_pr)
                            if math.isfinite(df2) and df2 < -max(noise2, 0.25 * rel_local_tol):
                                raise RuntimeError(
                                    f"Optimization problem is unbounded or did not converge to a local optimum ({res.message})."
                                )
                        if not res.success:
                            raise RuntimeError(
                                f"Optimization problem did not converge to a local optimum ({res.message})."
                            )
                except RuntimeError:
                    raise
                except Exception:
                    continue

            # 1b. Fine open-boundary attainability probe (strict inequalities < or >):
            # If u* lies near an unattainable open boundary (e.g. `x^3 > 0`, `x^2 > 0`), there exists
            # a feasible interior step `t` toward the boundary with strict monotone descent `f(u*+t*d) < f(u*+0.5*t*d) < f(u*)`
            # while continuing further hits the excluded open boundary!
            if has_strict_ineq:
                for t_step in fine_steps:
                    u_1_raw = u_star + t_step * d_vec
                    if not np.all(np.isfinite(u_1_raw * scale_vec)):
                        continue
                    try:
                        u_1 = _project_onto_equalities(u_1_raw) if eq_specs else u_1_raw
                        if not _is_feasible_point(u_1):
                            continue
                        df_1, n_1 = _obj_signed_diff(u_1, u_star)
                        if not (math.isfinite(df_1) and df_1 < -max(n_1, 1e-6 * f_raw_star_abs)):
                            continue
                        # Verify monotonic descent across intermediate point 0.5*t_step
                        u_half_raw = u_star + (0.5 * t_step) * d_vec
                        u_half = _project_onto_equalities(u_half_raw) if eq_specs else u_half_raw
                        if not _is_feasible_point(u_half):
                            continue
                        df_h1, n_h1 = _obj_signed_diff(u_half, u_star)
                        df_h2, n_h2 = _obj_signed_diff(u_1, u_half)
                        if not (
                            math.isfinite(df_h1)
                            and math.isfinite(df_h2)
                            and df_h1 < -n_h1
                            and df_h2 < -n_h2
                        ):
                            continue
                        # Either continued feasible descent at 1.5*t_step with substantial relative improvement,
                        # OR hitting an infeasible boundary just beyond t_step (open boundary optimum not attained!).
                        u_15_raw = u_star + (1.5 * t_step) * d_vec
                        u_15 = _project_onto_equalities(u_15_raw) if eq_specs else u_15_raw
                        u_4_raw = u_star + (4.0 * t_step) * d_vec
                        u_4 = _project_onto_equalities(u_4_raw) if eq_specs else u_4_raw
                        hits_boundary = (not _is_feasible_point(u_15)) or (not _is_feasible_point(u_4))
                        rel_drop = abs(df_1) / max(f_raw_star_abs, 1e-300)
                        if hits_boundary and rel_drop > 1e-4:
                            raise RuntimeError(
                                "Optimization optimum lies on an unattainable strict open constraint boundary."
                            )
                        if _is_feasible_point(u_15):
                            df_15, n_15 = _obj_signed_diff(u_15, u_1)
                            if math.isfinite(df_15) and df_15 < -max(n_15, 1e-6 * f_raw_star_abs) and rel_drop > 1e-4:
                                raise RuntimeError(
                                    "Optimization optimum not attained (strictly better feasible interior point exists)."
                                )
                    except RuntimeError:
                        raise
                    except Exception:
                        continue

            # 2. Geometric ray growth probe (t = 10^1..10^12) for scale- and shift-invariant unboundedness detection
            # Only triggers when there is NO local barrier around u_star along d_vec (monotone strict improvement).
            prev_u = u_star
            monotone_steps = 0
            for exp_k in (1, 2, 4, 6, 8, 10, 12):
                step_t = (10.0**exp_k) * u_step_base
                u_ray_raw = u_star + step_t * d_vec
                if not np.all(np.isfinite(u_ray_raw * scale_vec)):
                    break
                try:
                    u_ray = _project_onto_equalities(u_ray_raw) if eq_specs else u_ray_raw
                    if not _is_feasible_point(u_ray):
                        break
                    dfr, noiser = _obj_signed_diff(u_ray, prev_u)
                    if math.isfinite(dfr) and dfr < -noiser:
                        monotone_steps += 1
                        prev_u = u_ray
                        if monotone_steps >= 3:
                            # Confirm no local barrier near u_star (avoid false rejection on non-convex local minimum)
                            u_near_raw = u_star + (1e-3 * u_step_base) * d_vec
                            u_near = _project_onto_equalities(u_near_raw) if eq_specs else u_near_raw
                            if _is_feasible_point(u_near):
                                dfn, noisen = _obj_signed_diff(u_near, u_star)
                                if math.isfinite(dfn) and dfn <= max(noisen, 1e-6 * f_raw_star_abs):
                                    raise RuntimeError(
                                        f"Optimization problem is unbounded along feasible ray ({res.message})."
                                    )
                            break
                    else:
                        break
                except RuntimeError:
                    raise
                except Exception:
                    break

        if not res.success:
            if not expanded_constraints and gn > 1e-4 * obj_scale:
                raise RuntimeError(f"Unconstrained optimization failed to converge: {res.message}")
            if float(np.linalg.norm(u_star)) > 1e8 * max(1.0, float(np.linalg.norm(u0))):
                raise RuntimeError(f"Optimization diverged (unbounded problem): {res.message}")

    out_vars: dict[str, Any] = {}
    summary: dict[str, dict[str, Any]] = {}
    for i, var in enumerate(targets):
        u = guess_units[var]
        raw_val: Any = ureg.Quantity(float(sol_x[i]), u) if u is not None else float(sol_x[i])
        t_unit = (region.target_units.get(var, "") or "").strip()
        if isinstance(raw_val, pint.Quantity):
            q = simplify_quantity(raw_val, t_unit, strict=bool(t_unit))
            out_vars[var] = q
            mag = float(q.magnitude)
            u_str = format_unit_short(q.units)
            summary[var] = {
                "value": mag,
                "display": f"{mag:.{precision}g}",
                "unit": u_str,
            }
        else:
            f_raw = float(raw_val)
            if t_unit:
                u_chk = parse_unit(t_unit)
                q_chk = ureg.Quantity(f_raw, ureg.dimensionless).to(u_chk)
                out_vars[var] = q_chk
                mag = float(q_chk.magnitude)
                u_str = format_unit_short(q_chk.units)
                summary[var] = {
                    "value": mag,
                    "display": f"{mag:.{precision}g}",
                    "unit": u_str,
                }
                continue
            out_vars[var] = raw_val
            summary[var] = {
                "value": f_raw,
                "display": f"{f_raw:.{precision}g}",
                "unit": "",
            }

    return out_vars, summary


def _parse_odesolve_targets(
    targets: list[str],
    alias: str,
) -> tuple[list[str], list[str], str, str]:
    """Parse Odesolve target specification into `(out_names, ode_fn_syms, t_var, t_end_expr)`.

    Supports scalar ODEs and coupled ODE systems:
    - `h := odesolve(h(t), t_end[, nsteps])`
    - `h := Odesolve(t, t_end[, nsteps])`
    - `odesolve(h, t, t_end)`
    - `odesolve(matrix([[x(t)], [y(t)]]), t_end)` / `odesolve([x(t), y(t)], t_end)`
    - `odesolve(x(t), y(t), t_end)`
    - `odesolve(matrix([[x], [y]]), t, t_end)` / `odesolve([x, y], t, t_end)`
    """
    if not targets:
        raise ValueError("Odesolve block requires target function(s) and upper integration bound.")

    ident_re = re.compile(r"^[^\W\d_]\w*$")
    ft_re = re.compile(r"^([^\W\d_]\w*)\s*\(\s*([^\W\d_]\w*)\s*\)$")

    def _extract_list_items(raw: str) -> list[str] | None:
        s = raw.strip()
        if s.startswith("matrix(") and s.endswith(")"):
            inner = s[len("matrix(") : -1].strip()
        elif s.startswith("[") and s.endswith("]"):
            inner = s
        else:
            return None
        # Extract `f(t)` or bare identifiers from nested brackets
        items = re.findall(r"[^\W\d_]\w*\s*\(\s*[^\W\d_]\w*\s*\)|[^\W\d_]\w*", inner)
        return items if items else None

    alias_clean = (alias or "").strip()
    alias_list = _extract_list_items(alias_clean) if alias_clean else None

    t_var = "t"
    ode_fn_syms: list[str] = []
    t_end_expr = ""

    first_list = _extract_list_items(targets[0])
    if first_list is not None:
        all_ft = all(ft_re.match(it.strip()) for it in first_list)
        if all_ft:
            t_vars_seen: set[str] = set()
            for it in first_list:
                m = ft_re.match(it.strip())
                assert m is not None
                ode_fn_syms.append(m.group(1))
                t_vars_seen.add(m.group(2))
            if len(t_vars_seen) > 1:
                raise ValueError(f"All Odesolve functions must share the same independent variable, got {sorted(t_vars_seen)}.")
            t_var = next(iter(t_vars_seen))
            if len(targets) < 2:
                raise ValueError("Odesolve block requires upper integration bound `t_end`.")
            t_end_expr = targets[1].strip()
        else:
            ode_fn_syms = [it.strip() for it in first_list if ident_re.match(it.strip())]
            if not ode_fn_syms:
                raise ValueError(f"Invalid Odesolve function vector: {targets[0]}")
            if len(targets) >= 3 and ident_re.match(targets[1].strip()):
                t_var = targets[1].strip()
                t_end_expr = targets[2].strip()
            elif len(targets) >= 2:
                t_end_expr = targets[1].strip()
            else:
                raise ValueError("Odesolve block requires independent variable and upper bound.")
    else:
        # Check if multiple leading targets are `f_i(t)` (e.g. `odesolve(x(t), y(t), t_end)`)
        ft_leading: list[tuple[str, str]] = []
        for tok in targets:
            m = ft_re.match(tok.strip())
            if m:
                ft_leading.append((m.group(1), m.group(2)))
            else:
                break
        if ft_leading:
            t_vars_seen = {tv for _, tv in ft_leading}
            if len(t_vars_seen) > 1:
                raise ValueError(f"All Odesolve functions must share the same independent variable, got {sorted(t_vars_seen)}.")
            ode_fn_syms = [fn for fn, _ in ft_leading]
            t_var = next(iter(t_vars_seen))
            rem = targets[len(ft_leading) :]
            if not rem:
                raise ValueError("Odesolve block requires upper integration bound `t_end`.")
            t_end_expr = rem[0].strip()
        elif len(targets) >= 3 and ident_re.match(targets[0].strip()) and ident_re.match(targets[1].strip()):
            # Either `odesolve(y, t, t_end)` or `odesolve(x, y, t, t_end)`
            # Detect whether targets[-2] is t_var and targets[-1] is t_end (or targets[-2] is t_end and targets[-1] is nsteps)
            if len(targets) == 3:
                ode_fn_syms = [targets[0].strip()]
                t_var = targets[1].strip()
                t_end_expr = targets[2].strip()
            else:
                # Try `odesolve(f1, f2, ..., t_var, t_end)` when leading tokens are bare identifiers
                # vs `odesolve(f, t_var, t_end, nsteps)` when targets[2] is numeric/expr and alias has 1 name
                if alias_list and len(alias_list) >= 2:
                    n_f = len(alias_list)
                    ode_fn_syms = [t.strip() for t in targets[:n_f]]
                    t_var = targets[n_f].strip()
                    t_end_expr = targets[n_f + 1].strip()
                elif all(ident_re.match(t.strip()) for t in targets[:-1]):
                    ode_fn_syms = [t.strip() for t in targets[:-2]]
                    t_var = targets[-2].strip()
                    t_end_expr = targets[-1].strip()
                else:
                    ode_fn_syms = [targets[0].strip()]
                    t_var = targets[1].strip()
                    t_end_expr = targets[2].strip()
        elif len(targets) >= 2:
            if alias_list:
                ode_fn_syms = [it.strip() for it in alias_list]
            else:
                ode_fn_syms = [alias_clean or "y"]
            t_var = targets[0].strip()
            t_end_expr = targets[1].strip()
        else:
            ode_fn_syms = [alias_clean or "y"]
            t_end_expr = targets[0].strip()

    if len(set(ode_fn_syms)) != len(ode_fn_syms):
        raise ValueError(f"Duplicate target function names in Odesolve: {ode_fn_syms}")

    if alias_list and len(alias_list) == len(ode_fn_syms):
        out_names = [it.strip() for it in alias_list]
    elif len(ode_fn_syms) == 1 and alias_clean and ident_re.match(alias_clean):
        out_names = [alias_clean]
    else:
        out_names = list(ode_fn_syms)

    return out_names, ode_fn_syms, t_var, t_end_expr


def _execute_odesolve_block(
    region: Region,
    targets: list[str],
    constraints: list[str],
    eval_expr: Callable[[str, dict[str, Any]], Any],
    local_base: dict[str, Any],
    ureg: pint.UnitRegistry,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Solve a scalar ODE or coupled system of ODEs inside a Mathcad Solve Block (`odesolve(...)`).

    Enforces strict structural checks:
    - Exact match between number of differential equations and unknown functions (no silent ignoring).
    - Mandatory complete set of initial conditions for every function up to `(order - 1)` (no silent `0`).
    - Rejection of conflicting initial conditions and degenerate/unsolvable highest derivatives.
    - Strict domain checking on the returned callable(s) (no silent `np.clip` outside `[t0, t_end]`).
    """
    import re as _re

    out_names, ode_fn_syms, t_var, t_end_expr = _parse_odesolve_targets(targets, region.alias or "")
    n_funcs = len(ode_fn_syms)

    t_end_raw = eval_expr(t_end_expr, local_base)
    t_unit = t_end_raw.units if isinstance(t_end_raw, pint.Quantity) else None
    t_end_val = _extract_real_finite(t_end_raw.magnitude if isinstance(t_end_raw, pint.Quantity) else t_end_raw)

    def _normalize_prime_notation(expr_s: str) -> str:
        """Convert prime derivative notation `y'(arg)`, `y''(arg)`, `y'''(arg)` for target functions."""
        s = expr_s.replace("\u2034", "'''").replace("\u2033", "''").replace("\u2032", "'")
        for fn_sym in ode_fn_syms:
            fe = _re.escape(fn_sym)
            s = _re.sub(rf"\b{fe}'''\s*\(", f"(fderiv({fn_sym}, 3))(", s)
            s = _re.sub(rf"\b{fe}''\s*\(", f"(fderiv({fn_sym}, 2))(", s)
            s = _re.sub(rf"\b{fe}'\s*\(", f"(fderiv({fn_sym}, 1))(", s)
        return s

    def _split_eq(cs: str) -> tuple[str, str] | None:
        sp = _split_top_level_comparison(_strip_constraint_label(cs))
        if sp is None:
            return None
        lhs_s, op, rhs_s = sp
        if op not in ("=", "=="):
            raise ValueError(f"Odesolve does not support inequality constraint '{cs}'.")
        return lhs_s, rhs_s

    tv_esc = _re.escape(t_var)
    ic_patterns: list[tuple[str, int, _re.Pattern[str]]] = []
    for fn_sym in ode_fn_syms:
        fe = _re.escape(fn_sym)
        ic_patterns.append((fn_sym, 0, _re.compile(rf"^{fe}\s*\(([^)]+)\)$")))
        for k in (1, 2, 3):
            ic_patterns.append(
                (fn_sym, k, _re.compile(rf"^\(?\s*fderiv\s*\(\s*{fe}\s*,\s*{k}\s*\)\s*\)?\s*\(([^)]+)\)$"))
            )
            if k == 1:
                ic_patterns.append(
                    (fn_sym, 1, _re.compile(rf"^diff\s*\(\s*{fe}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*,\s*([^,)]+?)(?:\s*,\s*1)?\s*\)$"))
                )
            else:
                ic_patterns.append(
                    (fn_sym, k, _re.compile(rf"^diff\s*\(\s*{fe}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*,\s*([^,)]+?)\s*,\s*{k}\s*\)$"))
                )

    def _to_t_num(t_raw: Any) -> float:
        if t_unit is not None and isinstance(t_raw, pint.Quantity):
            return _extract_real_finite(t_raw.to(t_unit).magnitude)
        if t_unit is not None and not isinstance(t_raw, pint.Quantity):
            v0 = _extract_real_finite(t_raw)
            if v0 == 0.0:
                return 0.0
            raise ValueError(f"Initial condition time '{t_raw}' is missing physical units compatible with '{t_unit}'.")
        if isinstance(t_raw, pint.Quantity):
            return _extract_real_finite(t_raw.magnitude)
        return _extract_real_finite(t_raw)

    # Map (fn_sym, deriv_order) -> (t0_val, ic_value)
    ics: dict[tuple[str, int], tuple[float, Any]] = {}
    ode_eqs: list[tuple[str, str]] = []

    for c_str in constraints:
        norm_c = _normalize_prime_notation(c_str)
        sp = _split_eq(norm_c)
        if sp is None:
            raise ValueError(f"Odesolve constraint must be an equation: '{c_str}'")
        lhs_s, rhs_s = sp
        matched_ic = False
        for fn_sym, order_k, pat in ic_patterns:
            m_ic = pat.match(lhs_s)
            if m_ic and not _re.search(rf"\b{tv_esc}\b", m_ic.group(1)):
                t_ic_raw = eval_expr(m_ic.group(1).strip(), local_base)
                t_ic_num = _to_t_num(t_ic_raw)
                ic_val = eval_expr(rhs_s, local_base)
                # Ensure IC value is real finite
                _extract_real_finite(ic_val)
                key = (fn_sym, order_k)
                if key in ics:
                    prev_t, prev_v = ics[key]
                    same_t = abs(prev_t - t_ic_num) <= 1e-9 * max(1.0, abs(prev_t), abs(t_ic_num))
                    same_v = False
                    try:
                        diff_ic = abs(_extract_real_finite(_safe_diff(prev_v, ic_val)))
                        scale_ic = max(1.0, abs(_extract_real_finite(prev_v)), abs(_extract_real_finite(ic_val)))
                        same_v = diff_ic <= 1e-7 * scale_ic
                    except Exception:
                        same_v = False
                    if not (same_t and same_v):
                        raise ValueError(
                            f"Conflicting initial conditions for {fn_sym} (order {order_k}) in Odesolve block."
                        )
                ics[key] = (t_ic_num, ic_val)
                matched_ic = True
                break
        if not matched_ic:
            ode_eqs.append((lhs_s, rhs_s))

    if not ode_eqs:
        raise ValueError("Odesolve block requires at least one ODE equation constraint.")
    if len(ode_eqs) != n_funcs:
        raise ValueError(
            f"Odesolve system mismatch: expected {n_funcs} differential equation(s) for "
            f"{', '.join(ode_fn_syms)}, got {len(ode_eqs)}."
        )

    def _subst_ode_all(expr_s: str) -> str:
        s = expr_s
        for fi, fn_sym in enumerate(ode_fn_syms):
            fe = _re.escape(fn_sym)
            for k in (3, 2, 1):
                tok = f"__om_ode_f{fi}_d{k}__"
                if k == 1:
                    s = _re.sub(
                        rf"diff\s*\(\s*{fe}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*,\s*{tv_esc}(?:\s*,\s*1)?\s*\)",
                        tok,
                        s,
                    )
                    s = _re.sub(rf"diff\s*\(\s*{fe}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*\)", tok, s)
                else:
                    s = _re.sub(
                        rf"diff\s*\(\s*{fe}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*,\s*{tv_esc}\s*,\s*{k}\s*\)",
                        tok,
                        s,
                    )
                    s = _re.sub(
                        rf"diff\s*\(\s*{fe}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*,\s*{k}\s*\)",
                        tok,
                        s,
                    )
                s = _re.sub(rf"\(?\s*fderiv\s*\(\s*{fe}\s*,\s*{k}\s*\)\s*\)?\s*\(\s*{tv_esc}\s*\)", tok, s)
            s = _re.sub(rf"\b{fe}\s*\(\s*{tv_esc}\s*\)", f"__om_ode_f{fi}_d0__", s)
        return s

    sub_eqs = [(_subst_ode_all(lh), _subst_ode_all(rh)) for lh, rh in ode_eqs]
    all_sub_text = " ".join(f"{lh} {rh}" for lh, rh in sub_eqs)

    fn_orders: list[int] = []
    for fi, fn_sym in enumerate(ode_fn_syms):
        max_ord = 0
        for k in (3, 2, 1):
            if f"__om_ode_f{fi}_d{k}__" in all_sub_text:
                max_ord = k
                break
        if max_ord == 0:
            raise ValueError(f"Odesolve equation(s) contain no derivative for unknown function '{fn_sym}'.")
        fn_orders.append(max_ord)

    # Validate complete and consistent initial conditions (NEVER silently default to 0.0)
    if not ics:
        raise ValueError("Odesolve block requires explicit initial condition(s).")

    t0_candidates = [t_ic for (t_ic, _) in ics.values()]
    t0_val = t0_candidates[0]
    for t_ic in t0_candidates[1:]:
        if abs(t_ic - t0_val) > 1e-9 * max(1.0, abs(t0_val), abs(t_ic)):
            raise ValueError(
                f"Odesolve initial conditions must be specified at a single initial point (got {t0_val:g} and {t_ic:g})."
            )
    if abs(t_end_val - t0_val) <= 1e-15:
        raise ValueError(f"Odesolve integration interval [{t0_val:g}, {t_end_val:g}] is degenerate.")

    state_offsets: list[int] = []
    y0_list: list[float] = []
    state_units: list[pint.Unit | None] = []
    highest_units: list[pint.Unit | None] = []
    fn_y_units: list[pint.Unit | None] = []

    offset = 0
    for fi, (fn_sym, ord_i) in enumerate(zip(ode_fn_syms, fn_orders)):
        state_offsets.append(offset)
        # Check every required initial condition k = 0 .. ord_i - 1
        ic0_entry = ics.get((fn_sym, 0))
        if ic0_entry is None:
            raise ValueError(f"Odesolve block is missing required initial condition '{fn_sym}({t0_val:g}) = ...'.")
        _, ic0_val = ic0_entry
        y_u = ic0_val.units if isinstance(ic0_val, pint.Quantity) else None
        fn_y_units.append(y_u)

        cur_u = y_u
        for k in range(ord_i):
            ic_entry = ics.get((fn_sym, k))
            if ic_entry is None:
                raise ValueError(
                    f"Odesolve block is missing required initial condition for derivative order {k} of '{fn_sym}'."
                )
            _, ic_v = ic_entry
            if k > 0:
                if y_u is not None and t_unit is not None:
                    cur_u = y_u / (t_unit ** k)
                elif isinstance(ic_v, pint.Quantity):
                    cur_u = ic_v.units
                else:
                    cur_u = None
            if cur_u is not None and isinstance(ic_v, pint.Quantity):
                mag_k = _extract_real_finite(ic_v.to(cur_u).magnitude)
            elif cur_u is not None and not isinstance(ic_v, pint.Quantity):
                v_raw = _extract_real_finite(ic_v)
                if v_raw == 0.0:
                    mag_k = 0.0
                else:
                    raise ValueError(
                        f"Initial condition for {fn_sym} (order {k}) is missing physical units compatible with '{cur_u}'."
                    )
            elif isinstance(ic_v, pint.Quantity):
                mag_k = _extract_real_finite(ic_v.magnitude)
            else:
                mag_k = _extract_real_finite(ic_v)
            y0_list.append(mag_k)
            state_units.append(cur_u)

        hi_u = (y_u / (t_unit ** ord_i)) if (y_u is not None and t_unit is not None) else cur_u
        highest_units.append(hi_u)
        offset += ord_i

    # Reject extra unused initial conditions (e.g. y'(0) supplied for a 1st-order ODE)
    for (ic_fn, ic_ord) in ics:
        fi = ode_fn_syms.index(ic_fn)
        if ic_ord >= fn_orders[fi]:
            raise ValueError(
                f"Over-specified initial condition for {ic_fn} (order {ic_ord}) exceeds ODE order {fn_orders[fi]}."
            )

    y0_vec = np.array(y0_list, dtype=float)
    t_start_ode = time.monotonic()
    ode_budget = 4.0

    # Pre-build algebraically reduced symbolic ODE residuals so shifted constants
    # (e.g. `(y'-1.00001)^2 + 1e-8 + 10000 = 10000`) cancel exactly before tolerance checks.
    ode_var_names: list[str] = [t_var]
    ode_var_units: dict[str, pint.Unit | None] = {t_var: t_unit}
    for fi, ord_i in enumerate(fn_orders):
        off = state_offsets[fi]
        for k in range(ord_i):
            vn = f"__om_ode_f{fi}_d{k}__"
            ode_var_names.append(vn)
            ode_var_units[vn] = state_units[off + k]
        hi_vn = f"__om_ode_f{fi}_d{ord_i}__"
        ode_var_names.append(hi_vn)
        ode_var_units[hi_vn] = highest_units[fi]
    ode_var_set = set(ode_var_names)

    def _pack_ode_args(tv: float, st: np.ndarray, highest_vec: np.ndarray) -> list[float]:
        args_v = [float(tv)]
        for fi, ord_i in enumerate(fn_orders):
            off = state_offsets[fi]
            for k in range(ord_i):
                args_v.append(float(st[off + k]))
            args_v.append(float(highest_vec[fi]))
        return args_v

    def _pack_ode_subs(tv: float, st: np.ndarray, highest_vec: np.ndarray) -> dict[str, float]:
        vals = _pack_ode_args(tv, st, highest_vec)
        return dict(zip(ode_var_names, vals))

    # Validate dimensionality once at initial point, then compile reduced expressions if safe
    red_ode_specs: list[tuple[_sympy.Expr, Any, list[Any]] | None] = []
    init_le_chk = dict(local_base)
    init_le_chk[t_var] = ureg.Quantity(t0_val, t_unit) if t_unit is not None else t0_val
    for fi, ord_i in enumerate(fn_orders):
        off = state_offsets[fi]
        for k in range(ord_i):
            u_k = state_units[off + k]
            init_le_chk[f"__om_ode_f{fi}_d{k}__"] = ureg.Quantity(float(y0_vec[off + k]), u_k) if u_k is not None else float(y0_vec[off + k])
        hi_u = highest_units[fi]
        init_le_chk[f"__om_ode_f{fi}_d{ord_i}__"] = ureg.Quantity(0.0, hi_u) if hi_u is not None else 0.0

    # Pre-strip target-independent constant shifts from ODE equations (e.g. `... + 10000 + 0*f_opaque(t) = 10000`)
    # so even equations with non-symbolic terms never have their residual tolerance inflated by constant shifts.
    sub_eqs_eff: list[tuple[str, str]] = []
    for lh_s, rh_s in sub_eqs:
        cancelled_ode = cancel_constant_shift_in_equation(lh_s, rh_s, ode_var_set, local_base)
        if cancelled_ode is not None:
            try:
                _ = _extract_real_finite(
                    _safe_diff(eval_expr(cancelled_ode[0], init_le_chk), eval_expr(cancelled_ode[1], init_le_chk))
                )
                sub_eqs_eff.append(cancelled_ode)
                continue
            except Exception:
                pass
        sub_eqs_eff.append((lh_s, rh_s))

    for lh_s, rh_s in sub_eqs_eff:
        spec_i: tuple[_sympy.Expr, Any, list[Any]] | None = None
        try:
            _ = _extract_real_finite(_safe_diff(eval_expr(lh_s, init_le_chk), eval_expr(rh_s, init_le_chk)))
            built_o = build_reduced_diff_sympy(
                lh_s, rh_s, var_names=ode_var_set, env=local_base, var_units=ode_var_units
            )
            if built_o is not None:
                red_e, target_syms_o, _ = built_o
                sym_args_o = [target_syms_o.get(vn, _sympy.Symbol(vn, real=True)) for vn in ode_var_names]
                fn_o = _sympy.lambdify(sym_args_o, red_e, modules=_SAFE_LAMBDIFY_MODULES)
                term_fns_o = (
                    [_sympy.lambdify(sym_args_o, term, modules=_SAFE_LAMBDIFY_MODULES) for term in red_e.args]
                    if isinstance(red_e, _sympy.Add)
                    else [fn_o]
                )
                probe_args = _pack_ode_args(t0_val, y0_vec, np.zeros(n_funcs, dtype=float))
                v_p = float(fn_o(*probe_args))
                if math.isfinite(v_p):
                    spec_i = (red_e, fn_o, term_fns_o)
        except Exception:
            spec_i = None
        red_ode_specs.append(spec_i)

    def _eval_res_and_scales(
        tv: float,
        st: np.ndarray,
        highest_vec: np.ndarray,
        *,
        high_prec: bool = False,
    ) -> tuple[np.ndarray, np.ndarray]:
        res_vals = np.empty(n_funcs, dtype=float)
        scale_vals = np.empty(n_funcs, dtype=float)
        args_v: list[float] | None = None
        subs_v: dict[str, float] | None = None
        le_fallback: dict[str, Any] | None = None

        for eq_i, (lh_s, rh_s) in enumerate(sub_eqs_eff):
            spec_i = red_ode_specs[eq_i]
            if spec_i is not None:
                red_e, fn_o, term_fns_o = spec_i
                if high_prec:
                    if subs_v is None:
                        subs_v = _pack_ode_subs(tv, st, highest_vec)
                    mp_o = eval_reduced_mp(red_e, subs_v)
                    if mp_o is not None:
                        res_vals[eq_i] = float(mp_o[0])
                        scale_vals[eq_i] = float(mp_o[1])
                        continue
                if args_v is None:
                    args_v = _pack_ode_args(tv, st, highest_vec)
                try:
                    rv_fast = float(fn_o(*args_v))
                    if math.isfinite(rv_fast):
                        sc_fast = abs(rv_fast)
                        for tf in term_fns_o:
                            tv_f = abs(float(tf(*args_v)))
                            if math.isfinite(tv_f) and tv_f > sc_fast:
                                sc_fast = tv_f
                        res_vals[eq_i] = rv_fast
                        scale_vals[eq_i] = sc_fast
                        continue
                except Exception:
                    pass
            if le_fallback is None:
                le_fallback = dict(local_base)
                le_fallback[t_var] = ureg.Quantity(tv, t_unit) if t_unit is not None else tv
                for fi, ord_i in enumerate(fn_orders):
                    off = state_offsets[fi]
                    for k in range(ord_i):
                        u_k = state_units[off + k]
                        val_k = float(st[off + k])
                        le_fallback[f"__om_ode_f{fi}_d{k}__"] = ureg.Quantity(val_k, u_k) if u_k is not None else val_k
                    hi_u = highest_units[fi]
                    hi_v = float(highest_vec[fi])
                    le_fallback[f"__om_ode_f{fi}_d{ord_i}__"] = ureg.Quantity(hi_v, hi_u) if hi_u is not None else hi_v
            lv = eval_expr(lh_s, le_fallback)
            rv = eval_expr(rh_s, le_fallback)
            diff_v = _safe_diff(lv, rv)
            res_vals[eq_i] = _extract_real_finite(diff_v)
            l_num = _extract_real_finite(lv)
            r_num = _extract_real_finite(rv)
            scale_vals[eq_i] = max(abs(l_num), abs(r_num))
        return res_vals, scale_vals

    def _eval_res_vec(tv: float, st: np.ndarray, highest_vec: np.ndarray) -> np.ndarray:
        return _eval_res_and_scales(tv, st, highest_vec)[0]

    def _local_ode_jacobian(tv: float, st: np.ndarray, d_pt: np.ndarray) -> np.ndarray:
        j_mat = np.empty((n_funcs, n_funcs), dtype=float)
        for j in range(n_funcs):
            hj = 1e-6 * max(1.0, abs(float(d_pt[j])))
            dp = d_pt.copy()
            dm = d_pt.copy()
            dp[j] += hj
            dm[j] -= hj
            j_mat[:, j] = (_eval_res_vec(tv, st, dp) - _eval_res_vec(tv, st, dm)) / (2.0 * hj)
        return j_mat

    def _validate_highest_candidate(
        tv: float,
        st: np.ndarray,
        cand: np.ndarray,
        *,
        rel_scale_tol: float = 1e-11,
        rel_jac_tol: float = 1e-7,
    ) -> bool:
        if not np.all(np.isfinite(cand)):
            return False
        try:
            r_fin, sc_fin = _eval_res_and_scales(tv, st, cand)
            j_loc = _local_ode_jacobian(tv, st, cand)
        except Exception:
            return False
        if not (np.all(np.isfinite(r_fin)) and np.all(np.isfinite(j_loc))):
            return False
        sv = np.linalg.svd(j_loc, compute_uv=False)
        if not np.all(np.isfinite(sv)) or sv.size == 0 or float(sv[0]) <= 1e-13:
            return False
        if n_funcs > 1 and float(sv[-1]) <= 1e-9 * float(sv[0]):
            return False
        for eq_i in range(n_funcs):
            sens_i = float(np.sum(np.abs(j_loc[eq_i, :]) * np.maximum(np.abs(cand), 1e-12)))
            tol_i = rel_scale_tol * float(sc_fin[eq_i]) + rel_jac_tol * sens_i
            if abs(float(r_fin[eq_i])) > tol_i:
                return False
        # When residual is non-zero or equation has constant-shift risk, confirm with adaptive-dps mpmath
        if any(s is not None for s in red_ode_specs) and float(np.max(np.abs(r_fin))) > 0.0:
            try:
                r_hp, sc_hp = _eval_res_and_scales(tv, st, cand, high_prec=True)
                for eq_i in range(n_funcs):
                    sens_i = float(np.sum(np.abs(j_loc[eq_i, :]) * np.maximum(np.abs(cand), 1e-12)))
                    tol_i = rel_scale_tol * float(sc_hp[eq_i]) + rel_jac_tol * sens_i
                    if abs(float(r_hp[eq_i])) > tol_i:
                        return False
            except Exception:
                pass
        return True

    def _solve_highest(tv: float, st: np.ndarray) -> np.ndarray:
        z0 = np.zeros(n_funcs, dtype=float)
        r0 = _eval_res_vec(tv, st, z0)
        jac = np.empty((n_funcs, n_funcs), dtype=float)
        for j in range(n_funcs):
            ej = np.zeros(n_funcs, dtype=float)
            ej[j] = 1.0
            jac[:, j] = _eval_res_vec(tv, st, ej) - r0

        d_est: np.ndarray | None = None
        if n_funcs == 1:
            slope = float(jac[0, 0])
            if abs(slope) > 1e-14:
                cand = np.array([-r0[0] / slope], dtype=float)
                if _validate_highest_candidate(tv, st, cand):
                    d_est = cand
                else:
                    try:
                        sol_r = optimize.root_scalar(
                            lambda dv: float(_eval_res_vec(tv, st, np.array([dv], dtype=float))[0]),
                            x0=float(cand[0]),
                            x1=float(cand[0]) + 0.1 * max(1.0, abs(float(cand[0]))),
                            method="secant",
                            xtol=1e-10,
                            maxiter=50,
                        )
                        if sol_r.converged and math.isfinite(float(sol_r.root)):
                            cand2 = np.array([float(sol_r.root)], dtype=float)
                            if _validate_highest_candidate(tv, st, cand2):
                                d_est = cand2
                    except Exception:
                        pass
            else:
                # Non-linear highest derivative (e.g. (y')^2 - y' = c where R(1)-R(0)=0): probe multiple starts
                for x0_try, x1_try in ((0.5, 1.5), (-0.5, -1.5), (2.0, 3.0)):
                    try:
                        sol_r = optimize.root_scalar(
                            lambda dv: float(_eval_res_vec(tv, st, np.array([dv], dtype=float))[0]),
                            x0=x0_try,
                            x1=x1_try,
                            method="secant",
                            xtol=1e-10,
                            maxiter=50,
                        )
                        if sol_r.converged and math.isfinite(float(sol_r.root)):
                            cand2 = np.array([float(sol_r.root)], dtype=float)
                            if _validate_highest_candidate(tv, st, cand2):
                                d_est = cand2
                                break
                    except Exception:
                        continue
        else:
            try:
                sv0 = np.linalg.svd(jac, compute_uv=False)
                if sv0.size == n_funcs and float(sv0[0]) > 1e-13 and float(sv0[-1]) > 1e-10 * float(sv0[0]):
                    cand = np.linalg.solve(jac, -r0)
                    if _validate_highest_candidate(tv, st, cand):
                        d_est = cand
                    else:
                        sol_nl = optimize.root(lambda dv: _eval_res_vec(tv, st, dv), cand, method="hybr", tol=1e-10)
                        if sol_nl.success and _validate_highest_candidate(tv, st, np.asarray(sol_nl.x, dtype=float)):
                            d_est = np.asarray(sol_nl.x, dtype=float)
            except np.linalg.LinAlgError:
                pass
            if d_est is None:
                for start_v in (np.full(n_funcs, 0.5, dtype=float), np.full(n_funcs, -0.5, dtype=float)):
                    sol_nl = optimize.root(
                        lambda dv: _eval_res_vec(tv, st, dv),
                        start_v,
                        method="hybr",
                        tol=1e-10,
                    )
                    if sol_nl.success and _validate_highest_candidate(tv, st, np.asarray(sol_nl.x, dtype=float)):
                        d_est = np.asarray(sol_nl.x, dtype=float)
                        break

        if d_est is None or not np.all(np.isfinite(d_est)):
            raise RuntimeError(
                f"Degenerate or unsolvable ODE highest derivative at {t_var}={tv:g} (cannot resolve equations uniquely)."
            )
        return d_est

    def _ode_rhs(tv: float, st: np.ndarray) -> np.ndarray:
        if (time.monotonic() - t_start_ode) > ode_budget:
            raise RuntimeError("Odesolve exceeded time budget")
        d_hi = _solve_highest(tv, st)
        dst = np.empty_like(st, dtype=float)
        for fi, ord_i in enumerate(fn_orders):
            off = state_offsets[fi]
            for k in range(ord_i - 1):
                dst[off + k] = float(st[off + k + 1])
            dst[off + ord_i - 1] = float(d_hi[fi])
        return dst

    t_lo = min(t0_val, t_end_val)
    t_hi = max(t0_val, t_end_val)
    span_t = abs(t_end_val - t0_val)
    t_eps = 1e-9 * max(1.0, span_t)

    # Detect localized loads / pulses / kinks (e.g. `10000*exp(-((t-0.42)*10000)^2)`, `Heaviside(t-c)`)
    # AND exact piecewise discontinuity boundaries (e.g. `if_cond((t-c)^2 < eps, A, 0)`).
    all_eq_parts = [part for pair in sub_eqs for part in pair]
    localized_feats = extract_localized_ode_features(all_eq_parts, t_var, local_base, t_lo, t_hi)
    disc_breakpoints = extract_ode_discontinuity_points(all_eq_parts, t_var, local_base, t_lo, t_hi)

    if span_t > 0.0 and n_funcs <= 4:
        # Fast probe at t0 to ensure RHS is well-defined and measure per-eval cost before grid scan
        # Warm up first evaluation (AST cache/setup), then measure steady-state per-eval cost
        _ = _ode_rhs(t0_val, y0_vec)
        t_probe0 = time.monotonic()
        _ = _ode_rhs(t0_val, y0_vec)
        dt_one = time.monotonic() - t_probe0
        if dt_one < 0.005:
            n_scan = 2049 if dt_one < 0.0012 else (513 if dt_one < 0.0025 else 128)
            scan_ts = np.linspace(t_lo, t_hi, n_scan)
            scan_mags = np.zeros(n_scan, dtype=float)
            for idx_s, ts_val in enumerate(scan_ts):
                if (time.monotonic() - t_start_ode) > 0.4 * ode_budget:
                    scan_mags = scan_mags[:idx_s]
                    scan_ts = scan_ts[:idx_s]
                    break
                try:
                    rv_s = _ode_rhs(float(ts_val), y0_vec)
                    scan_mags[idx_s] = float(np.linalg.norm(rv_s))
                except Exception:
                    scan_mags[idx_s] = 0.0
            if scan_mags.size >= 8:
                med_m = float(np.median(scan_mags))
                max_m = float(np.max(scan_mags))
                dt_grid = float(scan_ts[1] - scan_ts[0])
                if max_m > max(10.0 * med_m, 1e-6):
                    # Identify local spike peaks OR flat-topped boxcar pulses and refine center + width
                    in_high = False
                    seg_i0 = 0
                    high_thr = max(5.0 * med_m, 0.2 * max_m)
                    for idx_s in range(scan_mags.size):
                        is_hi = scan_mags[idx_s] > high_thr
                        if is_hi and not in_high:
                            in_high = True
                            seg_i0 = idx_s
                        elif (not is_hi or idx_s == scan_mags.size - 1) and in_high:
                            in_high = False
                            seg_i1 = idx_s if is_hi else (idx_s - 1)
                            a_p = float(scan_ts[max(0, seg_i0 - 1)])
                            b_p = float(scan_ts[min(scan_mags.size - 1, seg_i1 + 1)])
                            try:
                                opt_p = optimize.minimize_scalar(
                                    lambda tv_p: -float(np.linalg.norm(_ode_rhs(float(tv_p), y0_vec))),
                                    bounds=(a_p, b_p),
                                    method="bounded",
                                    options={"maxiter": 25},
                                )
                                c_pk = float(opt_p.x)
                                pk_v = -float(opt_p.fun)
                                w_est = max(dt_grid * 0.5, 0.5 * (b_p - a_p))
                                for w_try in (dt_grid * 0.25, dt_grid * 0.05, dt_grid * 0.01, dt_grid * 0.002):
                                    if c_pk + w_try <= t_hi:
                                        mv_w = float(np.linalg.norm(_ode_rhs(c_pk + w_try, y0_vec)))
                                        if mv_w <= 0.5 * pk_v:
                                            w_est = w_try
                                localized_feats.append((c_pk, max(1e-10 * max(1.0, span_t), w_est)))
                            except Exception:
                                localized_feats.append((0.5 * (a_p + b_p), max(dt_grid * 0.25, 0.5 * (b_p - a_p))))

    # Build piecewise integration schedule when localized features exist inside [t_lo, t_hi]
    def _solve_segment(ta: float, tb: float, y_init_s: np.ndarray, max_step_s: float) -> Any:
        kw_rk: dict[str, Any] = {
            "method": "RK45",
            "rtol": 1e-8 if math.isfinite(max_step_s) else 1e-6,
            "atol": 1e-10 if math.isfinite(max_step_s) else 1e-8,
            "dense_output": True,
        }
        if math.isfinite(max_step_s) and max_step_s > 0.0:
            kw_rk["max_step"] = max_step_s
        s_seg = integrate.solve_ivp(_ode_rhs, (ta, tb), y_init_s, **kw_rk)
        if not s_seg.success or s_seg.sol is None:
            kw_rd: dict[str, Any] = {
                "method": "Radau",
                "rtol": 1e-6,
                "atol": 1e-8,
                "dense_output": True,
            }
            if math.isfinite(max_step_s) and max_step_s > 0.0:
                kw_rd["max_step"] = max_step_s
            s_seg = integrate.solve_ivp(_ode_rhs, (ta, tb), y_init_s, **kw_rd)
        if not s_seg.success or s_seg.sol is None:
            raise RuntimeError(f"Odesolve failed on [{ta:g}, {tb:g}]: {s_seg.message}")
        return s_seg

    # Filter features strictly influencing [t_lo, t_hi] and build fine/coarse segment windows
    active_feats: list[tuple[float, float]] = []
    for c_f, w_f in sorted(localized_feats, key=lambda item: item[0]):
        if t_lo - 12.0 * w_f <= c_f <= t_hi + 12.0 * w_f and w_f < 0.1 * span_t:
            if active_feats and abs(c_f - active_feats[-1][0]) <= max(1e-9 * span_t, 0.5 * min(w_f, active_feats[-1][1])):
                active_feats[-1] = (active_feats[-1][0], min(w_f, active_feats[-1][1]))
            else:
                active_feats.append((c_f, w_f))

    ode_segments: list[tuple[float, float, Any, float]] = []  # (ta_ord, tb_ord, seg_sol_dense, seg_char_w)
    if (active_feats or disc_breakpoints) and span_t > 0.0:
        # Build ordered breakpoints along direction of integration from t0_val -> t_end_val
        windows_raw: list[tuple[float, float, float]] = []
        for c_f, w_f in active_feats:
            w_lo = max(t_lo, c_f - 12.0 * w_f)
            w_hi = min(t_hi, c_f + 12.0 * w_f)
            if w_hi > w_lo + 1e-14 * max(1.0, span_t):
                windows_raw.append((w_lo, w_hi, w_f))
        windows_raw.sort(key=lambda item: item[0])
        # Merge overlapping fine windows keeping sharpest step width
        windows: list[tuple[float, float, float]] = []
        for w_lo, w_hi, w_f in windows_raw:
            if windows and w_lo <= windows[-1][1]:
                prev_lo, prev_hi, prev_w = windows[-1]
                windows[-1] = (prev_lo, max(prev_hi, w_hi), min(prev_w, w_f))
            else:
                windows.append((w_lo, w_hi, w_f))

        # Assemble contiguous segments covering [t_lo, t_hi]
        segs_raw: list[tuple[float, float, float]] = []
        cursor = t_lo
        for w_lo, w_hi, w_f in windows:
            if w_lo > cursor + 1e-14 * max(1.0, span_t):
                segs_raw.append((cursor, w_lo, float("inf")))
            segs_raw.append((w_lo, w_hi, min(0.1 * w_f, (w_hi - w_lo) / 64.0)))
            cursor = w_hi
        if t_hi > cursor + 1e-14 * max(1.0, span_t):
            segs_raw.append((cursor, t_hi, float("inf")))
        if not segs_raw:
            segs_raw.append((t_lo, t_hi, float("inf")))

        # Split segments EXACTLY at every algebraic discontinuity breakpoint so RK45 integrates smooth pieces!
        segs_asc: list[tuple[float, float, float]] = []
        for sa, sb, ms in segs_raw:
            inner_pts = [bp for bp in disc_breakpoints if sa + 1e-14 * max(1.0, span_t) < bp < sb - 1e-14 * max(1.0, span_t)]
            if not inner_pts:
                segs_asc.append((sa, sb, ms))
            else:
                pts_chain = [sa] + inner_pts + [sb]
                for idx_c in range(len(pts_chain) - 1):
                    pa_s, pb_s = pts_chain[idx_c], pts_chain[idx_c + 1]
                    seg_len = pb_s - pa_s
                    if seg_len > 1e-14 * max(1.0, span_t):
                        ms_piece = min(ms, seg_len / 16.0) if seg_len < 0.05 * span_t else ms
                        segs_asc.append((pa_s, pb_s, ms_piece))

        # Run segments in integration order (forward or backward)
        is_forward = t_end_val >= t0_val
        ordered_plan = segs_asc if is_forward else [(b, a, ms) for a, b, ms in reversed(segs_asc)]
        y_cur = y0_vec.copy()
        built_segs: list[tuple[float, float, Any, float]] = []
        for sa, sb, ms in ordered_plan:
            seg_res = _solve_segment(sa, sb, y_cur, ms)
            y_cur = np.asarray(seg_res.y[:, -1], dtype=float).ravel()
            built_segs.append((min(sa, sb), max(sa, sb), seg_res.sol, ms))
        built_segs.sort(key=lambda item: item[0])
        ode_segments = built_segs
        seg_starts = [item[0] for item in ode_segments]

        def _piecewise_dense(tq: Any) -> np.ndarray:
            if isinstance(tq, np.ndarray):
                arr_q = np.asarray(tq, dtype=float)
                out_cols = np.empty((len(y0_vec), arr_q.size), dtype=float)
                flat_q = arr_q.ravel()
                for idx_q, tv_q in enumerate(flat_q):
                    pos_s = bisect.bisect_right(seg_starts, float(tv_q)) - 1
                    pos_s = max(0, min(len(ode_segments) - 1, pos_s))
                    out_cols[:, idx_q] = np.asarray(ode_segments[pos_s][2](float(tv_q)), dtype=float).ravel()
                return out_cols.reshape((len(y0_vec),) + arr_q.shape)
            tf_q = float(tq)
            pos_s = bisect.bisect_right(seg_starts, tf_q) - 1
            pos_s = max(0, min(len(ode_segments) - 1, pos_s))
            return np.asarray(ode_segments[pos_s][2](tf_q), dtype=float).ravel()

        sol_dense = _piecewise_dense
    else:
        sol_single = _solve_segment(t0_val, t_end_val, y0_vec, float("inf"))
        sol_dense = sol_single.sol
        ode_segments = [(t_lo, t_hi, sol_single.sol, float("inf"))]

    # Independent trajectory residual verification:
    # 1. Differentiate dense interpolant directly at base points + every detected localized feature
    #    and plug (t, y(t), y'_num(t)) back into every REDUCED ODE equation (verified with mpmath).
    # 2. Independently verify integral balance y(b) - y(a) vs Gauss-Legendre quadrature of RHS on each segment.
    if span_t > 0.0:
        check_points: list[tuple[float, float]] = [
            (t0_val + frac * (t_end_val - t0_val), min(1e-4 * span_t, 0.02 * span_t))
            for frac in (0.1, 0.3, 0.5, 0.7, 0.9)
        ]
        for c_f, w_f in active_feats:
            for off_m in (-0.5, 0.0, 0.5):
                t_fc = c_f + off_m * w_f
                if t_lo + 3.0 * (0.05 * w_f) < t_fc < t_hi - 3.0 * (0.05 * w_f):
                    check_points.append((t_fc, min(1e-4 * span_t, 0.05 * w_f)))
        if len(disc_breakpoints) >= 2:
            for idx_bp in range(len(disc_breakpoints) - 1):
                bp_a, bp_b = disc_breakpoints[idx_bp], disc_breakpoints[idx_bp + 1]
                bp_w = bp_b - bp_a
                if bp_w > 1e-13 * max(1.0, span_t):
                    check_points.append((0.5 * (bp_a + bp_b), min(1e-4 * span_t, 0.05 * bp_w)))

        sample_rows: list[tuple[float, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
        for t_chk, h_fd in check_points:
            st_chk = np.asarray(sol_dense(t_chk), dtype=float).ravel()
            if not np.all(np.isfinite(st_chk)):
                raise RuntimeError(f"Odesolve produced non-finite state at {t_var}={t_chk:g}.")
            h_safe = min(h_fd, 0.4 * min(abs(t_chk - t_lo), abs(t_hi - t_chk)))
            if h_safe <= 1e-15 * max(1.0, span_t):
                continue
            st_p1 = np.asarray(sol_dense(t_chk + h_safe), dtype=float).ravel()
            st_m1 = np.asarray(sol_dense(t_chk - h_safe), dtype=float).ravel()
            # Skip two-sided C^4 finite-difference stencil right across a step discontinuity in RHS
            # (e.g. Heaviside/boxcar jump; integral balance verification below still enforces exact jump integral!)
            try:
                rhs_p_jmp = _ode_rhs(t_chk + 2.0 * h_safe, st_p1)
                rhs_m_jmp = _ode_rhs(t_chk - 2.0 * h_safe, st_m1)
                jmp_mag = float(np.linalg.norm(rhs_p_jmp - rhs_m_jmp))
                jmp_ref = max(float(np.linalg.norm(rhs_p_jmp)), float(np.linalg.norm(rhs_m_jmp)), 1e-12)
                if h_safe <= 1e-3 * span_t and jmp_mag > 0.25 * jmp_ref and jmp_mag > 1e-3:
                    continue
            except Exception:
                pass
            st_p2 = np.asarray(sol_dense(t_chk + 2.0 * h_safe), dtype=float).ravel()
            st_m2 = np.asarray(sol_dense(t_chk - 2.0 * h_safe), dtype=float).ravel()
            dst_num = (-st_p2 + 8.0 * st_p1 - 8.0 * st_m1 + st_m2) / (12.0 * h_safe)
            hi_num = np.array(
                [float(dst_num[state_offsets[fi] + fn_orders[fi] - 1]) for fi in range(n_funcs)],
                dtype=float,
            )
            fd_noise_vec = np.array(
                [
                    64.0 * 2.220446049250313e-16 * abs(float(st_chk[state_offsets[fi] + fn_orders[fi] - 1])) / h_safe
                    for fi in range(n_funcs)
                ],
                dtype=float,
            )
            r_chk, sc_chk = _eval_res_and_scales(t_chk, st_chk, hi_num, high_prec=True)
            j_chk = _local_ode_jacobian(t_chk, st_chk, hi_num)
            if not (np.all(np.isfinite(r_chk)) and np.all(np.isfinite(j_chk))):
                raise RuntimeError(
                    f"Odesolve trajectory failed independent ODE residual verification at {t_var}={t_chk:g}."
                )
            sv_chk = np.linalg.svd(j_chk, compute_uv=False)
            if not np.all(np.isfinite(sv_chk)) or sv_chk.size == 0 or float(sv_chk[0]) <= 1e-13:
                raise RuntimeError(
                    f"Odesolve trajectory has singular ODE Jacobian at {t_var}={t_chk:g}."
                )
            if n_funcs > 1 and float(sv_chk[-1]) <= 1e-9 * float(sv_chk[0]):
                raise RuntimeError(
                    f"Odesolve trajectory has linearly dependent ODE equations at {t_var}={t_chk:g}."
                )
            sample_rows.append((t_chk, hi_num, r_chk, sc_chk, j_chk, sv_chk, fd_noise_vec))

        if sample_rows:
            traj_hi_scale = np.max(np.abs(np.vstack([row[1] for row in sample_rows])), axis=0)
            traj_eq_scale = np.max(np.vstack([row[3] for row in sample_rows]), axis=0)
            for t_chk, hi_num, r_chk, sc_chk, j_chk, _, fd_noise_vec in sample_rows:
                for eq_i in range(n_funcs):
                    eq_sc = max(float(sc_chk[eq_i]), float(traj_eq_scale[eq_i]))
                    hi_sc_vec = np.maximum(np.abs(hi_num), traj_hi_scale)
                    sens_i = float(np.sum(np.abs(j_chk[eq_i, :]) * hi_sc_vec))
                    fd_tol_i = float(np.sum(np.abs(j_chk[eq_i, :]) * fd_noise_vec))
                    tol_i = 5e-3 * eq_sc + 5e-3 * sens_i + fd_tol_i
                    if abs(float(r_chk[eq_i])) > tol_i:
                        raise RuntimeError(
                            f"Odesolve trajectory failed independent ODE residual verification at {t_var}={t_chk:g} "
                            f"(|res|={abs(float(r_chk[eq_i])):.3g} > tol={tol_i:.3g})."
                        )

        # Independent integral-balance verification across ALL segments (unconditional conservation law:
        # y(b) - y(a) == integral_a^b RHS(t, y(t)) dt; catches any missed pulse even when active_feats is empty!)
        gl_nodes, gl_weights = np.polynomial.legendre.leggauss(16)

        def _gl16_panel(pa_v: float, pb_v: float) -> np.ndarray:
            mid_v = 0.5 * (pa_v + pb_v)
            half_v = 0.5 * (pb_v - pa_v)
            acc_v = np.zeros_like(y0_vec, dtype=float)
            for gn_x, gw_w in zip(gl_nodes, gl_weights):
                tq_i = mid_v + half_v * float(gn_x)
                st_q = np.asarray(seg_d(tq_i), dtype=float).ravel()
                acc_v += (half_v * float(gw_w)) * _ode_rhs(tq_i, st_q)
            return acc_v

        for sa, sb, seg_d, ms in ode_segments:
            if not math.isfinite(ms) and (time.monotonic() - t_start_ode) > 0.85 * ode_budget:
                continue
            n_panels = 16 if math.isfinite(ms) else (16 if (span_t > 0 and (time.monotonic() - t_start_ode) < 0.5 * ode_budget) else 4)
            ya = np.asarray(seg_d(sa), dtype=float).ravel()
            yb = np.asarray(seg_d(sb), dtype=float).ravel()
            panels = np.linspace(sa, sb, n_panels + 1)
            panel_ints: list[tuple[float, float, np.ndarray]] = []
            rhs_int = np.zeros_like(ya)
            for p_i in range(n_panels):
                pa, pb = float(panels[p_i]), float(panels[p_i + 1])
                q_p = _gl16_panel(pa, pb)
                panel_ints.append((pa, pb, q_p))
                rhs_int += q_p
            diff_int = (yb - ya) - rhs_int
            sc_int = np.maximum(np.maximum(np.abs(yb - ya), np.abs(rhs_int)), 1e-12)
            if np.any(np.abs(diff_int) > 1e-2 * sc_int + 1e-6):
                # Adaptively bisect ONLY panels where local trajectory increment disagrees with GL16
                # (eliminates Gibbs quadrature error right across jump discontinuities in O(depth) panels,
                # while keeping genuine missed-pulse residuals unattenuated).
                panel_tol = 1e-3 * sc_int / max(n_panels, 1) + 1e-8

                def _refine_panel(pa_r: float, pb_r: float, q_cur: np.ndarray, depth: int) -> np.ndarray:
                    dy_loc = np.asarray(seg_d(pb_r), dtype=float).ravel() - np.asarray(seg_d(pa_r), dtype=float).ravel()
                    if depth >= 7 or np.all(np.abs(dy_loc - q_cur) <= panel_tol):
                        return q_cur
                    pm = 0.5 * (pa_r + pb_r)
                    ql = _gl16_panel(pa_r, pm)
                    qr = _gl16_panel(pm, pb_r)
                    return _refine_panel(pa_r, pm, ql, depth + 1) + _refine_panel(pm, pb_r, qr, depth + 1)

                rhs_int_fine = np.zeros_like(ya)
                for pa, pb, q_p in panel_ints:
                    rhs_int_fine += _refine_panel(pa, pb, q_p, 0)
                diff_int = (yb - ya) - rhs_int_fine
                sc_int = np.maximum(np.maximum(np.abs(yb - ya), np.abs(rhs_int_fine)), 1e-12)
                if np.any(np.abs(diff_int) > 1e-2 * sc_int + 1e-6):
                    raise RuntimeError(
                        f"Odesolve trajectory failed independent integral verification on [{sa:g}, {sb:g}] "
                        f"(max balance error={float(np.max(np.abs(diff_int))):.3g})."
                    )
    else:
        st0 = np.asarray(sol_dense(t0_val), dtype=float).ravel()
        _solve_highest(t0_val, st0)

    def _make_ode_callable(state_idx: int, y_u_item: pint.Unit | None) -> Callable[[Any], Any]:
        def _ode_callable(tq: Any) -> Any:
            if isinstance(tq, pint.Quantity) and t_unit is not None:
                t_num = tq.to(t_unit).magnitude
            elif isinstance(tq, pint.Quantity):
                t_num = tq.magnitude
            elif t_unit is not None:
                if isinstance(tq, np.ndarray):
                    arr_raw = np.asarray(tq, dtype=float)
                    if not np.all(arr_raw == 0.0):
                        raise ValueError(f"Odesolve argument requires physical units compatible with '{t_unit}'.")
                    t_num = arr_raw
                else:
                    if float(tq) != 0.0:
                        raise ValueError(f"Odesolve argument requires physical units compatible with '{t_unit}'.")
                    t_num = 0.0
            else:
                t_num = tq

            if isinstance(t_num, np.ndarray):
                arr_t = np.asarray(t_num, dtype=float)
                if not np.all(np.isfinite(arr_t)) or np.any(arr_t < t_lo - t_eps) or np.any(arr_t > t_hi + t_eps):
                    raise ValueError(
                        f"Odesolve evaluation point(s) outside integration interval [{t_lo:g}, {t_hi:g}]."
                    )
                arr_safe = np.clip(arr_t, t_lo, t_hi)
                res_y = np.asarray(sol_dense(arr_safe)[state_idx], dtype=float)
                return ureg.Quantity(res_y, y_u_item) if y_u_item is not None else res_y

            tf = float(t_num)
            if not math.isfinite(tf) or tf < t_lo - t_eps or tf > t_hi + t_eps:
                raise ValueError(
                    f"Odesolve evaluation point {tf:g} is outside integration interval [{t_lo:g}, {t_hi:g}]."
                )
            tf_safe = min(t_hi, max(t_lo, tf))
            yv = float(sol_dense(tf_safe)[state_idx])
            return ureg.Quantity(yv, y_u_item) if y_u_item is not None else yv

        return _ode_callable

    out_vars: dict[str, Any] = {}
    summary: dict[str, dict[str, Any]] = {}
    for fi, out_nm in enumerate(out_names):
        y_u_i = fn_y_units[fi]
        out_vars[out_nm] = _make_ode_callable(state_offsets[fi], y_u_i)
        summary[out_nm] = {
            "value": f"{out_nm}({t_var})",
            "display": f"Odesolve({out_nm}, [{t0_val:g}, {t_end_val:g}])",
            "unit": format_unit_short(y_u_i) if y_u_i is not None else "",
        }
    return out_vars, summary


"""Solve Block engine (Mathcad Given / Constraints / Find / Minimize / Maximize) with Pint units."""

from __future__ import annotations

import math
import re
import time
from typing import Any, Callable

import numpy as np
import pint
from scipy import integrate, optimize

from openmath.models import Region
from openmath.units import format_unit_short, get_ureg, parse_unit, simplify_quantity


def _strip_quantity(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        val = val.to_base_units().magnitude
    if isinstance(val, np.ndarray) and val.size == 1:
        val = val.item()
    if isinstance(val, (complex, np.complexfloating)):
        re_v = float(val.real)
        im_v = float(val.imag)
        if abs(im_v) <= 1e-7 * max(1.0, abs(re_v)):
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
        if abs(im_v) > 1e-7 * max(1.0, abs(re_v)):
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
) -> list[str]:
    """Independently verify EVERY original equality and inequality constraint at `sol_env`.

    Scale- and unit-invariant verification:
    - Strict inequalities (`<`, `>`) require strictly negative/positive residual (`0` tolerance).
    - Non-strict inequalities (`<=`, `>=`) allow only float64 cancellation noise (`128 * eps * scale`)
      plus local solver sensitivity (`1e-9 * sum(|d(diff)/dx_i| * |x_i|)`), never inflating
      tolerance by `1e-4 * max(|lhs|, |rhs|)` when large constants are added to both sides.
    - Equalities (`=`, `==`) reject any positive-definite / infeasible residual regardless of
      physical unit choice (`0*m` vs `0*mm`) or added constants (`+100`, `+100000`, `+1*m`).
    """
    eps = 2.220446049250313e-16
    violations: list[str] = []
    boundary_strict_specs: list[tuple[str, str, str, pint.Unit | None]] = []
    has_probe = sol_x is not None and build_env is not None and len(sol_x) > 0

    def _eval_diff_in_ref(lhs_s: str, rhs_s: str | None, env_p: dict[str, Any], ref_u: pint.Unit | None) -> float:
        if rhs_s is None:
            return _extract_in_unit(eval_expr(lhs_s, env_p), ref_u)
        lv = eval_expr(lhs_s, env_p)
        rv = eval_expr(rhs_s, env_p)
        return _extract_in_unit(_safe_diff(lv, rv), ref_u)

    def _local_grad_and_check(
        lhs_s: str,
        rhs_s: str | None,
        ref_u: pint.Unit | None,
        diff_val: float,
    ) -> tuple[float, bool]:
        """Return `(sensitivity_sum, confirmed_root_nearby)` using scale-invariant local probes."""
        if not has_probe or sol_x is None or build_env is None:
            return 0.0, False
        n_v = len(sol_x)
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
                fp = _eval_diff_in_ref(lhs_s, rhs_s, build_env(xp), ref_u)
                fm = _eval_diff_in_ref(lhs_s, rhs_s, build_env(xm), ref_u)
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
            # Scaled Newton step to zero the linearized residual: delta_u = -diff_val * g_scaled / gn2
            du_norm = abs(diff_val) / math.sqrt(gn2)
            if du_norm <= 1e-5:
                step_vec = -(diff_val / gn2) * (g_scaled * step_scales)
                for mult in (1.0, 2.0, 4.0):
                    x_try = sol_x + mult * step_vec
                    try:
                        f_try = _eval_diff_in_ref(lhs_s, rhs_s, build_env(x_try), ref_u)
                        if math.isfinite(f_try) and f_try * diff_val <= 0.0:
                            return sens_sum, True
                    except Exception:
                        continue
                # Quadratic Newton step contraction check (rejects non-vanishing asymptotes like exp(-k*x) = 0)
                x1 = sol_x + step_vec
                try:
                    f1 = _eval_diff_in_ref(lhs_s, rhs_s, build_env(x1), ref_u)
                    if math.isfinite(f1) and abs(f1) <= 0.05 * abs(diff_val):
                        dir_norm = float(np.linalg.norm(step_vec))
                        if dir_norm > 0.0:
                            u_dir = step_vec / dir_norm
                            h_d = max(1e-7 * dir_norm, 64.0 * eps * max(1.0, float(np.linalg.norm(x1))))
                            df_d = (
                                _eval_diff_in_ref(lhs_s, rhs_s, build_env(x1 + h_d * u_dir), ref_u)
                                - _eval_diff_in_ref(lhs_s, rhs_s, build_env(x1 - h_d * u_dir), ref_u)
                            ) / (2.0 * h_d)
                            if math.isfinite(df_d) and abs(df_d) > 0.0:
                                step2 = -f1 / df_d
                                if abs(step2) <= 0.1 * dir_norm:
                                    f2 = _eval_diff_in_ref(lhs_s, rhs_s, build_env(x1 + step2 * u_dir), ref_u)
                                    if math.isfinite(f2) and (f2 * diff_val <= 0.0 or abs(f2) <= 0.05 * abs(f1)):
                                        return sens_sum, True
                except Exception:
                    pass

        # Even-multiplicity tangent root check (e.g. x^2 = 0, (x - 10^9)^2 = 0) in fine IEEE-754 ULP neighborhood:
        # rejects shifted positive-definite minima such as `(x - 10^9)^2 + 1 = 0` or `(x - 10^8)^2 + 0.001 = 0`.
        if abs(diff_val) > 0.0:
            for i in range(n_v):
                xi = float(sol_x[i])
                if not math.isfinite(xi) or abs(xi) > 1e150:
                    continue
                rad_i = 1e-4 * max(abs(xi), 1e-12)

                def _f_coord(xv: float, _idx: int = i) -> float:
                    xc_arr = sol_x.copy()
                    xc_arr[_idx] = xv
                    return _eval_diff_in_ref(lhs_s, rhs_s, build_env(xc_arr), ref_u)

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

                if rhs_s is not None:
                    try:
                        xm_arr = sol_x.copy()
                        xm_arr[i] = x_min_i
                        env_m = build_env(xm_arr)
                        sc_m = max(
                            abs(_extract_in_unit(eval_expr(lhs_s, env_m), ref_u)),
                            abs(_extract_in_unit(eval_expr(rhs_s, env_m), ref_u)),
                        )
                        if best_abs <= 4.0 * eps * sc_m:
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

    for raw in _expand_chained_constraints(constraints):
        s = _strip_constraint_label(raw)
        if not s:
            continue
        try:
            sp = _split_top_level_comparison(s)
            if sp is None:
                v = eval_expr(s, sol_env)
                ref_u = v.units if isinstance(v, pint.Quantity) else None
                diff_num = _extract_in_unit(v, ref_u)
                if diff_num == 0.0:
                    continue
                if has_probe:
                    _, confirmed = _local_grad_and_check(s, None, ref_u, diff_num)
                    if not confirmed:
                        violations.append(f"'{s}' residual={diff_num:.3g}")
                else:
                    if abs(diff_num) > eq_abs_tol:
                        violations.append(f"'{s}' residual={diff_num:.3g}")
                continue
            lhs_s, op, rhs_s = sp
            lhs_v = eval_expr(lhs_s, sol_env)
            rhs_v = eval_expr(rhs_s, sol_env)
            diff_v = _safe_diff(lhs_v, rhs_v)
            ref_u: pint.Unit | None = None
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
            machine_tol = 4.0 * eps * scale
            if op in ("==", "="):
                if diff_num == 0.0 or abs(diff_num) <= machine_tol:
                    continue
                if strict_eq:
                    if abs(diff_num) > max(machine_tol, 1e-11 * scale):
                        violations.append(
                            f"'{s}' violated (|diff|={abs(diff_num):.3g}, strict_tol={max(machine_tol, 1e-11 * scale):.3g})"
                        )
                elif has_probe:
                    _, confirmed = _local_grad_and_check(lhs_s, rhs_s, ref_u, diff_num)
                    if not confirmed:
                        violations.append(
                            f"'{s}' violated (|diff|={abs(diff_num):.3g}, machine_tol={machine_tol:.3g})"
                        )
                else:
                    tol = eq_abs_tol + eq_rel_tol * scale
                    if abs(diff_num) > tol:
                        violations.append(f"'{s}' violated (|diff|={abs(diff_num):.3g} > tol={tol:.3g})")
            elif op == "<":
                if diff_num < 0.0:
                    continue
                if allow_open_boundary and has_probe:
                    sens_sum, _ = _local_grad_and_check(lhs_s, rhs_s, ref_u, diff_num)
                    tol = machine_tol + ineq_rel_tol * sens_sum
                    if diff_num <= tol:
                        boundary_strict_specs.append((lhs_s, op, rhs_s, ref_u))
                        continue
                violations.append(f"'{s}' strict inequality violated (lhs - rhs = {diff_num:.3g} >= 0)")
            elif op == ">":
                if diff_num > 0.0:
                    continue
                if allow_open_boundary and has_probe:
                    sens_sum, _ = _local_grad_and_check(lhs_s, rhs_s, ref_u, diff_num)
                    tol = machine_tol + ineq_rel_tol * sens_sum
                    if -diff_num <= tol:
                        boundary_strict_specs.append((lhs_s, op, rhs_s, ref_u))
                        continue
                violations.append(f"'{s}' strict inequality violated (lhs - rhs = {diff_num:.3g} <= 0)")
            elif op == "<=":
                if diff_num <= 0.0:
                    continue
                if has_probe:
                    sens_sum, _ = _local_grad_and_check(lhs_s, rhs_s, ref_u, diff_num)
                    tol = machine_tol + ineq_rel_tol * sens_sum
                else:
                    tol = machine_tol + ineq_abs_tol
                if diff_num > tol:
                    violations.append(f"'{s}' violated (lhs - rhs = {diff_num:.3g} > tol={tol:.3g})")
            elif op == ">=":
                if diff_num >= 0.0:
                    continue
                if has_probe:
                    sens_sum, _ = _local_grad_and_check(lhs_s, rhs_s, ref_u, diff_num)
                    tol = machine_tol + ineq_rel_tol * sens_sum
                else:
                    tol = machine_tol + ineq_abs_tol
                if -diff_num > tol:
                    violations.append(f"'{s}' violated (rhs - lhs = {-diff_num:.3g} > tol={tol:.3g})")
        except Exception as exc:
            violations.append(f"'{s}' evaluation failed ({exc})")

    # For optimization infimum/supremum on an active strict-inequality boundary (e.g. `N > 10` at `N = 10`),
    # verify Slater's condition via a local linear feasibility check (Highs LP): a non-empty strict interior
    # point must exist nearby so contradictory pairs like `x > 0; x < 0` or `x > 1; x <= 1` are ALWAYS rejected
    # while valid Mathcad `Minimize(..., N > 10, tau < tau_all)` passes cleanly.
    if not violations and boundary_strict_specs and has_probe and sol_x is not None and build_env is not None:
        n_v = len(sol_x)
        sc_vec = np.array([abs(float(sol_x[i])) if sol_x[i] != 0.0 else 1.0 for i in range(n_v)], dtype=float)
        ub_rows: list[list[float]] = []
        ub_rhs: list[float] = []
        eq_rows: list[list[float]] = []
        eq_rhs: list[float] = []

        for raw_c in _expand_chained_constraints(constraints):
            cs = _strip_constraint_label(raw_c)
            sp_c = _split_top_level_comparison(cs)
            if sp_c is None:
                continue
            l_s, op_c, r_s = sp_c
            try:
                lv_c = eval_expr(l_s, sol_env)
                rv_c = eval_expr(r_s, sol_env)
                dv_c = _safe_diff(lv_c, rv_c)
                ru_c: pint.Unit | None = None
                if isinstance(rv_c, pint.Quantity) and (
                    not isinstance(lv_c, pint.Quantity) or _extract_real_finite(rv_c.magnitude) != 0.0
                ):
                    ru_c = rv_c.units
                elif isinstance(lv_c, pint.Quantity):
                    ru_c = lv_c.units
                elif isinstance(dv_c, pint.Quantity):
                    ru_c = dv_c.units
                d0_c = _extract_in_unit(dv_c, ru_c)
                scale_c = max(abs(_extract_in_unit(lv_c, ru_c)), abs(_extract_in_unit(rv_c, ru_c)), 1e-30)
                if op_c in ("<", ">", "<=", ">=") and abs(d0_c) > 1e-4 * scale_c:
                    # Inactive constraint well inside interior — does not constrain local inward ray
                    continue
                grad_c = np.zeros(n_v, dtype=float)
                for i in range(n_v):
                    hi = 1e-6 * sc_vec[i]
                    xp = sol_x.copy()
                    xm = sol_x.copy()
                    xp[i] += hi
                    xm[i] -= hi
                    gi = (_eval_diff_in_ref(l_s, r_s, build_env(xp), ru_c) - _eval_diff_in_ref(l_s, r_s, build_env(xm), ru_c)) / (2.0 * hi)
                    if math.isfinite(gi):
                        grad_c[i] = gi * sc_vec[i]
                gn_c = float(np.linalg.norm(grad_c))
                if gn_c <= 1e-18:
                    continue
                g_unit = grad_c / gn_c
                if op_c in ("=", "=="):
                    eq_rows.append(list(g_unit) + [0.0])
                    eq_rhs.append(0.0)
                elif op_c == "<":
                    # Want g_unit . d <= -t  <=>  g_unit . d + t <= 0
                    ub_rows.append(list(g_unit) + [1.0])
                    ub_rhs.append(0.0)
                elif op_c == ">":
                    # Want g_unit . d >= t   <=> -g_unit . d + t <= 0
                    ub_rows.append(list(-g_unit) + [1.0])
                    ub_rhs.append(0.0)
                elif op_c == "<=":
                    # Want g_unit . d <= 0
                    ub_rows.append(list(g_unit) + [0.0])
                    ub_rhs.append(0.0)
                elif op_c == ">=":
                    # Want -g_unit . d <= 0
                    ub_rows.append(list(-g_unit) + [0.0])
                    ub_rhs.append(0.0)
            except Exception:
                continue

        slater_ok = False
        cand_dirs: list[np.ndarray] = []
        if ub_rows:
            c_lp = [0.0] * n_v + [-1.0]
            bounds_lp = [(-1.0, 1.0)] * n_v + [(0.0, 1.0)]
            try:
                lp_res = optimize.linprog(
                    c_lp,
                    A_ub=ub_rows,
                    b_ub=ub_rhs,
                    A_eq=eq_rows if eq_rows else None,
                    b_eq=eq_rhs if eq_rhs else None,
                    bounds=bounds_lp,
                    method="highs",
                )
                if lp_res.success and lp_res.x is not None and float(lp_res.x[-1]) > 1e-6:
                    d_lp = np.asarray(lp_res.x[:n_v], dtype=float)
                    dn = float(np.linalg.norm(d_lp))
                    if dn > 1e-12:
                        cand_dirs.append(d_lp / dn)
            except Exception:
                pass

        for d_in in cand_dirs:
            for eps_in in (1e-6, 1e-5, 1e-4, 1e-3):
                x_in = sol_x + eps_in * (sc_vec * d_in)
                in_viols = _verify_solve_constraints(
                    constraints,
                    eval_expr,
                    build_env(x_in),
                    eq_rel_tol=eq_rel_tol,
                    eq_abs_tol=eq_abs_tol,
                    ineq_rel_tol=ineq_rel_tol,
                    ineq_abs_tol=ineq_abs_tol,
                    sol_x=x_in,
                    build_env=build_env,
                    strict_eq=strict_eq,
                    allow_open_boundary=False,
                )
                if not in_viols:
                    slater_ok = True
                    break
            if slater_ok:
                break
        if not slater_ok:
            violations.append("Strict inequality boundary has empty feasible interior (Slater condition failed)")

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

    if mode == "find":
        # Check if pure equality system of n equations for n unknowns -> use root / least_squares
        probe_env = _build_env(x0_arr)
        fixed_scales = _probe_constraint_scales(expanded_constraints, eval_expr, probe_env)
        probe_types = [
            _eval_constraint_residual(c, eval_expr, probe_env, fixed_scale=sc)[0]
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
                le = _build_env(vec)
                return np.array(
                    [
                        _eval_constraint_residual(c, eval_expr, le, fixed_scale=sc)[1]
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
                expanded_constraints, eval_expr, _build_env(best_x), sol_x=best_x, build_env=_build_env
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
                le = _build_env(u_vec * scale_vec)
                pen = 0.0
                for c in expanded_constraints:
                    kind, r = _eval_constraint_residual(c, eval_expr, le)
                    if kind == "eq":
                        pen += r * r
                    elif r < 0:
                        pen += r * r
                return pen

            scipy_cons = []
            for idx_c, c_str in enumerate(expanded_constraints):
                kind = probe_types[idx_c]
                scipy_cons.append(
                    {
                        "type": kind,
                        "fun": (
                            lambda u_vec, cs=c_str: _eval_constraint_residual(
                                cs, eval_expr, _build_env(u_vec * scale_vec)
                            )[1]
                        ),
                    }
                )
            res = optimize.minimize(
                _feasibility_obj, u0, method="SLSQP", constraints=scipy_cons, tol=1e-10, options={"maxiter": 600}
            )
            cand_x = res.x * scale_vec if np.all(np.isfinite(res.x)) else x0_arr
            violations = _verify_solve_constraints(
                expanded_constraints, eval_expr, _build_env(cand_x), sol_x=cand_x, build_env=_build_env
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
                            expanded_constraints, eval_expr, _build_env(tc_x), sol_x=tc_x, build_env=_build_env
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
                            expanded_constraints, eval_expr, _build_env(pw_x), sol_x=pw_x, build_env=_build_env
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
        obj0 = abs(_strip_quantity(obj0_raw))
        obj_scale = obj0 if (math.isfinite(obj0) and obj0 > 1e-12) else 1.0

        def _obj_fn(u_vec: np.ndarray) -> float:
            le = _build_env(u_vec * scale_vec)
            val = eval_expr(objective, le)
            if obj_base_unit is not None and isinstance(val, pint.Quantity):
                num_v = float(val.to(obj_base_unit).magnitude)
            else:
                num_v = _strip_quantity(val)
            return sign * num_v / obj_scale

        probe_env = _build_env(x0_arr)
        scipy_cons = []
        cons_specs: list[tuple[str, str, float]] = []
        for c_str in expanded_constraints:
            kind, r0 = _eval_constraint_residual(c_str, eval_expr, probe_env)
            c_scale = abs(r0) if (math.isfinite(r0) and abs(r0) > 1.0) else 1.0
            cons_specs.append((kind, c_str, c_scale))
            scipy_cons.append(
                {
                    "type": kind,
                    "fun": (
                        lambda u_vec, cs=c_str, sc=c_scale: _eval_constraint_residual(
                            cs, eval_expr, _build_env(u_vec * scale_vec)
                        )[1]
                        / sc
                    ),
                }
            )

        def _max_violation(u_vec: np.ndarray) -> float:
            if not cons_specs:
                return 0.0
            le = _build_env(u_vec * scale_vec)
            mv = 0.0
            for kind, cs, sc in cons_specs:
                _, rv = _eval_constraint_residual(cs, eval_expr, le)
                rv_s = rv / sc
                viol = abs(rv_s) if kind == "eq" else max(0.0, -rv_s)
                if viol > mv:
                    mv = viol
            return mv

        u0 = x0_arr / scale_vec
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
        # Verify objective is finite real and EVERY original constraint is strictly satisfied
        obj_star_raw = _extract_real_finite(eval_expr(objective, sol_env_opt))
        if expanded_constraints:
            opt_violations = _verify_solve_constraints(
                expanded_constraints,
                eval_expr,
                sol_env_opt,
                sol_x=sol_x,
                build_env=_build_env,
                allow_open_boundary=True,
            )
            if opt_violations:
                raise RuntimeError(
                    f"Optimization problem has no feasible solution: {'; '.join(opt_violations)}"
                )

        # Independent optimality & boundedness verification (reject unbounded Minimize/Maximize & non-converged stops)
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
                gj = (_obj_fn(up) - _obj_fn(um)) / (2.0 * hj)
                if math.isfinite(gj):
                    g_u[j] = gj
            except Exception:
                pass

        probe_dirs: list[np.ndarray] = []
        gn = float(np.linalg.norm(g_u))
        if gn > 1e-12:
            probe_dirs.append(-g_u / gn)
        # Project negative gradient onto nullspace of active constraints (catches unbounded rays on subspaces)
        if expanded_constraints and gn > 1e-12:
            act_rows: list[np.ndarray] = []
            for kind, c_str, c_sc in cons_specs:
                try:
                    _, rv0 = _eval_constraint_residual(c_str, eval_expr, _build_env(u_star * scale_vec))
                    if kind == "eq" or abs(rv0 / c_sc) <= 1e-4:
                        row = np.zeros(n_opt, dtype=float)
                        for j in range(n_opt):
                            hj = 1e-6 * max(1.0, abs(float(u_star[j])))
                            up = u_star.copy()
                            um = u_star.copy()
                            up[j] += hj
                            um[j] -= hj
                            rp = _eval_constraint_residual(c_str, eval_expr, _build_env(up * scale_vec))[1] / c_sc
                            rm = _eval_constraint_residual(c_str, eval_expr, _build_env(um * scale_vec))[1] / c_sc
                            row[j] = (rp - rm) / (2.0 * hj)
                        if np.all(np.isfinite(row)) and float(np.linalg.norm(row)) > 1e-12:
                            act_rows.append(row)
                except Exception:
                    continue
            if act_rows:
                try:
                    a_mat = np.asarray(act_rows, dtype=float)
                    _, s_a, vt_a = np.linalg.svd(a_mat, full_matrices=True)
                    rank_a = int(np.sum(s_a > 1e-8 * max(1.0, float(s_a[0]))))
                    if rank_a < n_opt:
                        null_basis = vt_a[rank_a:, :]
                        d_proj = null_basis.T @ (null_basis @ (-g_u))
                        dn = float(np.linalg.norm(d_proj))
                        if dn > 1e-12:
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
                env_c = _build_env(u_cur * scale_vec)
                for idx_e, (cs_e, sc_e) in enumerate(eq_specs):
                    r_vec[idx_e] = _eval_constraint_residual(cs_e, eval_expr, env_c)[1] / sc_e
                if not np.all(np.isfinite(r_vec)) or float(np.max(np.abs(r_vec))) <= 1e-13:
                    break
                j_eq = np.zeros((m_eq, n_opt), dtype=float)
                for j_col in range(n_opt):
                    hj = 1e-6 * max(1.0, abs(float(u_cur[j_col])))
                    up = u_cur.copy()
                    um = u_cur.copy()
                    up[j_col] += hj
                    um[j_col] -= hj
                    env_p = _build_env(up * scale_vec)
                    env_m = _build_env(um * scale_vec)
                    for idx_e, (cs_e, sc_e) in enumerate(eq_specs):
                        rp = _eval_constraint_residual(cs_e, eval_expr, env_p)[1] / sc_e
                        rm = _eval_constraint_residual(cs_e, eval_expr, env_m)[1] / sc_e
                        j_eq[idx_e, j_col] = (rp - rm) / (2.0 * hj)
                if not np.all(np.isfinite(j_eq)):
                    break
                du_eq, *_ = np.linalg.lstsq(j_eq, r_vec, rcond=1e-12)
                if not np.all(np.isfinite(du_eq)) or float(np.linalg.norm(du_eq)) <= 1e-14:
                    break
                u_cur = u_cur - du_eq
            return u_cur

        u_step_base = max(1.0, float(np.linalg.norm(u_star)))
        f_improve_tol = max(1e-7 * max(1.0, abs(f_star)), 1e-12)
        alphas_probe = (1e-5, 1e-4, 1e-3, 1e-2) if not res.success else (1e-4, 1e-3, 1e-2)
        for d_vec in probe_dirs:
            for alpha in alphas_probe:
                u_pr_raw = u_star + (alpha * u_step_base) * d_vec
                if not np.all(np.isfinite(u_pr_raw * scale_vec)):
                    continue
                try:
                    u_pr = _project_onto_equalities(u_pr_raw) if eq_specs else u_pr_raw
                    x_pr = u_pr * scale_vec
                    if not np.all(np.isfinite(x_pr)):
                        continue
                    env_pr = _build_env(x_pr)
                    if expanded_constraints:
                        pr_viols = _verify_solve_constraints(
                            expanded_constraints,
                            eval_expr,
                            env_pr,
                            sol_x=x_pr,
                            build_env=_build_env,
                            strict_eq=True,
                        )
                        if pr_viols:
                            continue
                    f_pr = _obj_fn(u_pr)
                    if math.isfinite(f_pr) and f_pr < f_star - f_improve_tol:
                        # Confirm this is a genuine feasible descent curve/ray (not numerical jitter)
                        u_pr2_raw = u_star + (2.0 * alpha * u_step_base) * d_vec
                        u_pr2 = _project_onto_equalities(u_pr2_raw) if eq_specs else u_pr2_raw
                        x_pr2 = u_pr2 * scale_vec
                        f_pr2 = _obj_fn(u_pr2) if np.all(np.isfinite(x_pr2)) else f_pr
                        if not expanded_constraints or not _verify_solve_constraints(
                            expanded_constraints,
                            eval_expr,
                            _build_env(x_pr2),
                            sol_x=x_pr2,
                            build_env=_build_env,
                            strict_eq=True,
                        ):
                            if math.isfinite(f_pr2) and f_pr2 < f_pr:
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

        if not res.success:
            # Optimizer explicitly reported failure (e.g. maxiter / unbounded / line search failed)
            if not expanded_constraints and gn > 1e-4 * max(1.0, abs(f_star)):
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

    def _eval_res_and_scales(tv: float, st: np.ndarray, highest_vec: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        le = dict(local_base)
        le[t_var] = ureg.Quantity(tv, t_unit) if t_unit is not None else tv
        for fi, ord_i in enumerate(fn_orders):
            off = state_offsets[fi]
            for k in range(ord_i):
                u_k = state_units[off + k]
                val_k = float(st[off + k])
                le[f"__om_ode_f{fi}_d{k}__"] = ureg.Quantity(val_k, u_k) if u_k is not None else val_k
            hi_u = highest_units[fi]
            hi_v = float(highest_vec[fi])
            le[f"__om_ode_f{fi}_d{ord_i}__"] = ureg.Quantity(hi_v, hi_u) if hi_u is not None else hi_v

        res_vals = np.empty(n_funcs, dtype=float)
        scale_vals = np.empty(n_funcs, dtype=float)
        for eq_i, (lh_s, rh_s) in enumerate(sub_eqs):
            lv = eval_expr(lh_s, le)
            rv = eval_expr(rh_s, le)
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

    sol = integrate.solve_ivp(
        _ode_rhs,
        (t0_val, t_end_val),
        y0_vec,
        method="RK45",
        rtol=1e-6,
        atol=1e-8,
        dense_output=True,
    )
    if not sol.success or sol.sol is None:
        sol = integrate.solve_ivp(
            _ode_rhs,
            (t0_val, t_end_val),
            y0_vec,
            method="Radau",
            rtol=1e-5,
            atol=1e-7,
            dense_output=True,
        )
    if not sol.success or sol.sol is None:
        raise RuntimeError(f"Odesolve failed: {sol.message}")

    sol_dense = sol.sol
    t_lo = min(t0_val, t_end_val)
    t_hi = max(t0_val, t_end_val)
    t_eps = 1e-9 * max(1.0, abs(t_hi - t_lo))

    # Independent trajectory residual verification: differentiate dense interpolant directly (not via _solve_highest)
    # and plug (t, y(t), y'_num(t)) back into every original ODE equation.
    span_t = abs(t_end_val - t0_val)
    if span_t > 0.0:
        h_fd = min(1e-4 * span_t, 0.02 * span_t)
        sample_rows: list[tuple[float, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
        for frac in (0.1, 0.3, 0.5, 0.7, 0.9):
            t_chk = t0_val + frac * (t_end_val - t0_val)
            st_chk = np.asarray(sol_dense(t_chk), dtype=float).ravel()
            if not np.all(np.isfinite(st_chk)):
                raise RuntimeError(f"Odesolve produced non-finite state at {t_var}={t_chk:g}.")
            st_p1 = np.asarray(sol_dense(t_chk + h_fd), dtype=float).ravel()
            st_m1 = np.asarray(sol_dense(t_chk - h_fd), dtype=float).ravel()
            st_p2 = np.asarray(sol_dense(t_chk + 2.0 * h_fd), dtype=float).ravel()
            st_m2 = np.asarray(sol_dense(t_chk - 2.0 * h_fd), dtype=float).ravel()
            dst_num = (-st_p2 + 8.0 * st_p1 - 8.0 * st_m1 + st_m2) / (12.0 * h_fd)
            hi_num = np.array(
                [float(dst_num[state_offsets[fi] + fn_orders[fi] - 1]) for fi in range(n_funcs)],
                dtype=float,
            )
            r_chk, sc_chk = _eval_res_and_scales(t_chk, st_chk, hi_num)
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
            sample_rows.append((t_chk, hi_num, r_chk, sc_chk, j_chk, sv_chk))

        # Scale-invariant trajectory amplitudes (so zero crossings like cos(pi/2)=0 use the orbit scale, not 0)
        traj_hi_scale = np.max(np.abs(np.vstack([row[1] for row in sample_rows])), axis=0)
        traj_eq_scale = np.max(np.vstack([row[3] for row in sample_rows]), axis=0)
        for t_chk, hi_num, r_chk, sc_chk, j_chk, _ in sample_rows:
            for eq_i in range(n_funcs):
                eq_sc = max(float(sc_chk[eq_i]), float(traj_eq_scale[eq_i]))
                hi_sc_vec = np.maximum(np.abs(hi_num), traj_hi_scale)
                sens_i = float(np.sum(np.abs(j_chk[eq_i, :]) * hi_sc_vec))
                tol_i = 5e-3 * eq_sc + 5e-3 * sens_i
                if abs(float(r_chk[eq_i])) > tol_i:
                    raise RuntimeError(
                        f"Odesolve trajectory failed independent ODE residual verification at {t_var}={t_chk:g} "
                        f"(|res|={abs(float(r_chk[eq_i])):.3g} > tol={tol_i:.3g})."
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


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


def _eval_constraint_residual(
    constraint: str,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
    fixed_scale: float | None = None,
) -> tuple[str, float]:
    """Evaluate a constraint 'lhs = rhs', 'lhs <= rhs', 'lhs >= rhs', 'lhs < rhs', or 'lhs > rhs'."""
    s = _strip_constraint_label(constraint)
    for op in ("<=", ">=", "==", "<", ">"):
        if op in s:
            lhs_s, rhs_s = s.split(op, 1)
            lhs_v = eval_expr(lhs_s.strip(), env)
            rhs_v = eval_expr(rhs_s.strip(), env)
            diff = _safe_diff(lhs_v, rhs_v)
            scale = fixed_scale if (fixed_scale is not None and fixed_scale > 0) else max(1.0, abs(_strip_quantity(rhs_v)))
            val = _strip_quantity(diff) / scale
            if op in ("<=", "<"):
                return ("ineq", -val)  # scipy SLSQP expects >= 0
            if op in (">=", ">"):
                return ("ineq", val)
            return ("eq", val)

    if "=" in s and ":=" not in s:
        lhs_s, rhs_s = s.split("=", 1)
        lhs_v = eval_expr(lhs_s.strip(), env)
        rhs_v = eval_expr(rhs_s.strip(), env)
        diff = _safe_diff(lhs_v, rhs_v)
        scale = fixed_scale if (fixed_scale is not None and fixed_scale > 0) else max(1.0, abs(_strip_quantity(rhs_v)))
        return ("eq", _strip_quantity(diff) / scale)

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
            tol_accept = 1e-2
            try:
                r0_vec = _res_vec(x0_arr)
                init_norm = float(np.linalg.norm(r0_vec)) if np.all(np.isfinite(r0_vec)) else 1.0
                tol_ok = max(1e-3, 1e-5 * init_norm)
                tol_accept = max(1e-2, 1e-4 * init_norm)

                if len(expanded_constraints) == len(targets):
                    sol = optimize.root(_res_vec, x0_arr, method="hybr", tol=1e-7, options={"maxfev": 150})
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
                        xtol=1e-7,
                        ftol=1e-7,
                        x_scale="jac",
                        diff_step=1e-3,
                        max_nfev=160,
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
                        options={"maxiter": 80, "maxfev": 600, "xtol": 1e-4, "ftol": 1e-8},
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
                            xtol=1e-6,
                            ftol=1e-6,
                            x_scale="jac",
                            diff_step=0.05,
                            max_nfev=120,
                        )
                        if np.all(np.isfinite(sol_ls2.x)):
                            n_ls2 = float(np.linalg.norm(_res_vec(sol_ls2.x)))
                            if n_ls2 < best_norm:
                                best_x, best_norm = sol_ls2.x, n_ls2
            except _SolveBudgetExceeded:
                pass
            if best_norm > tol_accept:
                raise RuntimeError(f"Solve block did not converge (residual={best_norm:.3g}): {sol_msg}")
            sol_x = best_x
        else:
            # Constrained feasibility / least squares via SLSQP
            def _feasibility_obj(vec: np.ndarray) -> float:
                le = _build_env(vec)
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
                        "fun": (lambda vec, cs=c_str: _eval_constraint_residual(cs, eval_expr, _build_env(vec))[1]),
                    }
                )
            res = optimize.minimize(_feasibility_obj, x0_arr, method="SLSQP", constraints=scipy_cons, tol=1e-9)
            sol_x = res.x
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
                kind, r = _eval_constraint_residual(c_str, eval_expr, le)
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
        if not np.all(np.isfinite(res.x)) or (scipy_cons and (not res.success or res_viol > 1e-5)):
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
                        or (alt_viol < res_viol - 1e-6)
                        or (alt_viol <= 1e-5 and res_alt.fun < res.fun)
                    ):
                        res = res_alt
            except Exception:
                pass
        if not np.all(np.isfinite(res.x)):
            raise RuntimeError(f"Optimization failed: {res.message}")
        sol_x = res.x * scale_vec

    out_vars: dict[str, Any] = {}
    summary: dict[str, dict[str, Any]] = {}
    for i, var in enumerate(targets):
        u = guess_units[var]
        raw_val: Any = ureg.Quantity(float(sol_x[i]), u) if u is not None else float(sol_x[i])
        t_unit = region.target_units.get(var, "")
        if isinstance(raw_val, pint.Quantity):
            q = simplify_quantity(raw_val, t_unit)
            out_vars[var] = q
            mag = float(q.magnitude)
            u_str = format_unit_short(q.units)
            summary[var] = {
                "value": round(mag, precision) if math.isfinite(mag) else mag,
                "display": f"{mag:.{precision}g}",
                "unit": u_str,
            }
        else:
            out_vars[var] = raw_val
            summary[var] = {
                "value": round(float(raw_val), precision),
                "display": f"{float(raw_val):.{precision}g}",
                "unit": "",
            }

    return out_vars, summary


def _execute_odesolve_block(
    region: Region,
    targets: list[str],
    constraints: list[str],
    eval_expr: Callable[[str, dict[str, Any]], Any],
    local_base: dict[str, Any],
    ureg: pint.UnitRegistry,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Solve 1st or 2nd order scalar ODE inside a Mathcad Solve Block (`odesolve(...)`)."""
    import re as _re

    # Parse solver call arguments:
    # - Mathcad Prime: `h := odesolve(h(t), t_end[, nsteps])` -> targets=['h(t)', 't_end']
    # - Mathcad 15: `h := Odesolve(t, t_end[, nsteps])` -> targets=['t', 't_end'], alias='h'
    # - Explicit 3-arg: `odesolve(h, t, t_end)` -> targets=['h', 't', 't_end']
    fn_name = (region.alias or "").strip()
    t_var = "t"
    t_end_expr = ""
    if targets:
        m_ft = _re.match(r"^([^\W\d_]\w*)\s*\(\s*([^\W\d_]\w*)\s*\)$", targets[0].strip())
        if m_ft:
            fn_name = fn_name or m_ft.group(1)
            ode_fn_sym = m_ft.group(1)
            t_var = m_ft.group(2)
            t_end_expr = targets[1].strip() if len(targets) >= 2 else "1"
        elif len(targets) >= 3 and _re.match(r"^[^\W\d_]\w*$", targets[0].strip()) and _re.match(r"^[^\W\d_]\w*$", targets[1].strip()):
            ode_fn_sym = targets[0].strip()
            fn_name = fn_name or ode_fn_sym
            t_var = targets[1].strip()
            t_end_expr = targets[2].strip()
        elif len(targets) >= 2:
            ode_fn_sym = fn_name or "y"
            t_var = targets[0].strip()
            t_end_expr = targets[1].strip()
        else:
            ode_fn_sym = fn_name or "y"
            t_end_expr = targets[0].strip()
    else:
        raise ValueError("Odesolve block requires target function and upper integration bound.")

    if not fn_name:
        fn_name = ode_fn_sym

    t_end_raw = eval_expr(t_end_expr, local_base)
    t_unit = t_end_raw.units if isinstance(t_end_raw, pint.Quantity) else None
    t_end_val = float(t_end_raw.magnitude) if isinstance(t_end_raw, pint.Quantity) else float(t_end_raw)

    # Classify constraints into initial conditions (IC0, IC1) and ODE equation(s)
    ic0_t0: float | None = None
    ic0_val: Any = None
    ic1_t0: float | None = None
    ic1_val: Any = None
    ode_eqs: list[tuple[str, str]] = []

    fn_esc = _re.escape(ode_fn_sym)
    tv_esc = _re.escape(t_var)
    ic0_pat = _re.compile(rf"^{fn_esc}\s*\(([^)]+)\)$")
    ic1_fderiv_pat = _re.compile(rf"^\(?\s*fderiv\s*\(\s*{fn_esc}\s*,\s*1\s*\)\s*\)?\s*\(([^)]+)\)$")
    ic1_diff_pat = _re.compile(rf"^diff\s*\(\s*{fn_esc}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*,\s*([^,)]+?)(?:\s*,\s*1)?\s*\)$")

    def _split_eq(cs: str) -> tuple[str, str] | None:
        s = cs.replace("==", "=")
        depth = 0
        for idx_c, ch in enumerate(s):
            if ch in "([":
                depth += 1
            elif ch in ")]":
                depth = max(0, depth - 1)
            elif ch == "=" and depth == 0:
                if idx_c > 0 and s[idx_c - 1] in "<>!":
                    continue
                return s[:idx_c].strip(), s[idx_c + 1 :].strip()
        return None

    for c_str in constraints:
        sp = _split_eq(c_str)
        if not sp:
            continue
        lhs_s, rhs_s = sp
        m0 = ic0_pat.match(lhs_s)
        m1f = ic1_fderiv_pat.match(lhs_s)
        m1d = ic1_diff_pat.match(lhs_s)
        if m0 and not _re.search(rf"\b{tv_esc}\b", m0.group(1)):
            t0_q = eval_expr(m0.group(1).strip(), local_base)
            ic0_t0 = float(t0_q.to(t_unit).magnitude) if (t_unit is not None and isinstance(t0_q, pint.Quantity)) else float(t0_q.magnitude if isinstance(t0_q, pint.Quantity) else t0_q)
            ic0_val = eval_expr(rhs_s, local_base)
            continue
        if m1f and not _re.search(rf"\b{tv_esc}\b", m1f.group(1)):
            t0_q = eval_expr(m1f.group(1).strip(), local_base)
            ic1_t0 = float(t0_q.to(t_unit).magnitude) if (t_unit is not None and isinstance(t0_q, pint.Quantity)) else float(t0_q.magnitude if isinstance(t0_q, pint.Quantity) else t0_q)
            ic1_val = eval_expr(rhs_s, local_base)
            continue
        if m1d and not _re.search(rf"\b{tv_esc}\b", m1d.group(1)):
            t0_q = eval_expr(m1d.group(1).strip(), local_base)
            ic1_t0 = float(t0_q.to(t_unit).magnitude) if (t_unit is not None and isinstance(t0_q, pint.Quantity)) else float(t0_q.magnitude if isinstance(t0_q, pint.Quantity) else t0_q)
            ic1_val = eval_expr(rhs_s, local_base)
            continue
        ode_eqs.append((lhs_s, rhs_s))

    if not ode_eqs:
        raise ValueError("Odesolve block requires an ODE equation constraint.")

    lhs_ode, rhs_ode = ode_eqs[0]

    def _subst_ode(expr_s: str) -> str:
        s = expr_s
        s = _re.sub(rf"diff\s*\(\s*{fn_esc}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*,\s*{tv_esc}\s*,\s*2\s*\)", "__om_ode_d2__", s)
        s = _re.sub(rf"\(?\s*fderiv\s*\(\s*{fn_esc}\s*,\s*2\s*\)\s*\)?\s*\(\s*{tv_esc}\s*\)", "__om_ode_d2__", s)
        s = _re.sub(rf"diff\s*\(\s*{fn_esc}\s*\(\s*{tv_esc}\s*\)\s*,\s*{tv_esc}\s*,\s*{tv_esc}(?:\s*,\s*1)?\s*\)", "__om_ode_d1__", s)
        s = _re.sub(rf"\(?\s*fderiv\s*\(\s*{fn_esc}\s*,\s*1\s*\)\s*\)?\s*\(\s*{tv_esc}\s*\)", "__om_ode_d1__", s)
        s = _re.sub(rf"\b{fn_esc}\s*\(\s*{tv_esc}\s*\)", "__om_ode_y__", s)
        return s

    lhs_sub = _subst_ode(lhs_ode)
    rhs_sub = _subst_ode(rhs_ode)
    ode_order = 2 if ("__om_ode_d2__" in lhs_sub or "__om_ode_d2__" in rhs_sub) else 1

    t0_val = ic0_t0 if ic0_t0 is not None else (ic1_t0 if ic1_t0 is not None else 0.0)
    y_unit = ic0_val.units if isinstance(ic0_val, pint.Quantity) else None
    y0_mag = float(ic0_val.magnitude) if isinstance(ic0_val, pint.Quantity) else (float(ic0_val) if ic0_val is not None else 0.0)
    if ode_order == 2:
        v_unit = (y_unit / t_unit) if (y_unit is not None and t_unit is not None) else (ic1_val.units if isinstance(ic1_val, pint.Quantity) else y_unit)
        if isinstance(ic1_val, pint.Quantity) and v_unit is not None:
            v0_mag = float(ic1_val.to(v_unit).magnitude)
        elif isinstance(ic1_val, pint.Quantity):
            v0_mag = float(ic1_val.magnitude)
        else:
            v0_mag = float(ic1_val) if ic1_val is not None else 0.0
        d2_unit = (v_unit / t_unit) if (v_unit is not None and t_unit is not None) else v_unit
        y0_vec = np.array([y0_mag, v0_mag], dtype=float)
    else:
        v_unit = (y_unit / t_unit) if (y_unit is not None and t_unit is not None) else y_unit
        d2_unit = None
        y0_vec = np.array([y0_mag], dtype=float)

    t_start_ode = time.monotonic()
    ode_budget = 4.0

    def _eval_res(tv: float, st: np.ndarray, highest_val: float) -> float:
        le = dict(local_base)
        le[t_var] = ureg.Quantity(tv, t_unit) if t_unit is not None else tv
        le["__om_ode_y__"] = ureg.Quantity(float(st[0]), y_unit) if y_unit is not None else float(st[0])
        if ode_order == 2:
            le["__om_ode_d1__"] = ureg.Quantity(float(st[1]), v_unit) if v_unit is not None else float(st[1])
            le["__om_ode_d2__"] = ureg.Quantity(highest_val, d2_unit) if d2_unit is not None else highest_val
        else:
            le["__om_ode_d1__"] = ureg.Quantity(highest_val, v_unit) if v_unit is not None else highest_val
        lv = eval_expr(lhs_sub, le)
        rv = eval_expr(rhs_sub, le)
        return _strip_quantity(_safe_diff(lv, rv))

    def _ode_rhs(tv: float, st: np.ndarray) -> np.ndarray:
        if (time.monotonic() - t_start_ode) > ode_budget:
            raise RuntimeError("Odesolve exceeded time budget")
        r0 = _eval_res(tv, st, 0.0)
        r1 = _eval_res(tv, st, 1.0)
        slope = r1 - r0
        if abs(slope) > 1e-14:
            d_est = -r0 / slope
            r_chk = _eval_res(tv, st, d_est)
            if abs(r_chk) > 1e-5 * max(1.0, abs(r0)):
                try:
                    sol_r = optimize.root_scalar(
                        lambda dv: _eval_res(tv, st, dv),
                        x0=d_est,
                        x1=d_est + 0.1 * max(1.0, abs(d_est)),
                        method="secant",
                        xtol=1e-8,
                        maxiter=30,
                    )
                    if sol_r.converged and math.isfinite(float(sol_r.root)):
                        d_est = float(sol_r.root)
                except Exception:
                    pass
        else:
            d_est = 0.0
        if ode_order == 2:
            return np.array([float(st[1]), float(d_est)], dtype=float)
        return np.array([float(d_est)], dtype=float)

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

    def _ode_callable(tq: Any) -> Any:
        if isinstance(tq, pint.Quantity) and t_unit is not None:
            t_num = tq.to(t_unit).magnitude
        elif isinstance(tq, pint.Quantity):
            t_num = tq.magnitude
        else:
            t_num = tq
        if isinstance(t_num, np.ndarray):
            arr_t = np.clip(np.asarray(t_num, dtype=float), t_lo, t_hi)
            res_y = np.asarray(sol_dense(arr_t)[0], dtype=float)
            return ureg.Quantity(res_y, y_unit) if y_unit is not None else res_y
        tf = float(np.clip(float(t_num), t_lo, t_hi))
        yv = float(sol_dense(tf)[0])
        return ureg.Quantity(yv, y_unit) if y_unit is not None else yv

    out_vars = {fn_name: _ode_callable}
    summary = {fn_name: {"value": f"{fn_name}({t_var})", "display": f"Odesolve({fn_name}, [{t0_val:g}, {t_end_val:g}])", "unit": format_unit_short(y_unit) if y_unit is not None else ""}}
    return out_vars, summary


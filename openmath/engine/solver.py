"""Solve Block engine (Mathcad Given / Constraints / Find / Minimize / Maximize) with Pint units."""

from __future__ import annotations

import math
import time
from typing import Any, Callable

import numpy as np
import pint
from scipy import optimize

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


def _eval_constraint_residual(
    constraint: str,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
) -> tuple[str, float]:
    """Evaluate a constraint 'lhs = rhs', 'lhs <= rhs', 'lhs >= rhs', 'lhs < rhs', or 'lhs > rhs'."""
    s = constraint.strip()
    for op in ("<=", ">=", "==", "<", ">"):
        if op in s:
            lhs_s, rhs_s = s.split(op, 1)
            lhs_v = eval_expr(lhs_s.strip(), env)
            rhs_v = eval_expr(rhs_s.strip(), env)
            diff = _safe_diff(lhs_v, rhs_v)
            scale = max(1.0, abs(_strip_quantity(rhs_v)))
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
        scale = max(1.0, abs(_strip_quantity(rhs_v)))
        return ("eq", _strip_quantity(diff) / scale)

    v = eval_expr(s, env)
    return ("eq", _strip_quantity(v))


def _expand_chained_constraints(constraints: list[str]) -> list[str]:
    """Split Mathcad chained inequalities like `1 * mm < dw < 5 * mm` into pairwise constraints."""
    import re as _re

    out: list[str] = []
    cmp_re = _re.compile(r"\s*(<=|>=|<|>)\s*")
    for raw in constraints:
        s = (raw or "").strip()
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
        probe_types = [_eval_constraint_residual(c, eval_expr, probe_env)[0] for c in expanded_constraints]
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
                    [_eval_constraint_residual(c, eval_expr, le)[1] for c in expanded_constraints],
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

"""Solve Block engine (Mathcad Given / Constraints / Find / Minimize / Maximize) with Pint units."""

from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
import pint
from scipy import optimize

from openmath.models import Region
from openmath.units import format_unit_short, get_ureg, parse_unit, simplify_quantity


def _strip_quantity(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def _eval_constraint_residual(
    constraint: str,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
) -> tuple[str, float]:
    """Evaluate a constraint 'lhs = rhs', 'lhs <= rhs', or 'lhs >= rhs' returning (kind, residual)."""
    s = constraint.strip()
    for op in ("<=", ">=", "=="):
        if op in s:
            lhs_s, rhs_s = s.split(op, 1)
            lhs_v = eval_expr(lhs_s.strip(), env)
            rhs_v = eval_expr(rhs_s.strip(), env)
            diff = lhs_v - rhs_v
            if isinstance(diff, pint.Quantity):
                val = float(diff.to_base_units().magnitude)
            else:
                val = float(diff)
            if op == "<=":
                return ("ineq", -val)  # scipy SLSQP expects >= 0
            if op == ">=":
                return ("ineq", val)
            return ("eq", val)

    if "=" in s and ":=" not in s:
        lhs_s, rhs_s = s.split("=", 1)
        lhs_v = eval_expr(lhs_s.strip(), env)
        rhs_v = eval_expr(rhs_s.strip(), env)
        diff = lhs_v - rhs_v
        if isinstance(diff, pint.Quantity):
            return ("eq", float(diff.to_base_units().magnitude))
        return ("eq", float(diff))

    v = eval_expr(s, env)
    return ("eq", _strip_quantity(v))


def execute_solve_block(
    region: Region,
    eval_expr: Callable[[str, dict[str, Any]], Any],
    env: dict[str, Any],
    precision: int = 4,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Run a Mathcad-style Solve Block and return (updated_env_vars, display_summary)."""
    ureg = get_ureg()
    targets = list(region.targets) if region.targets else list(region.guesses.keys())
    if not targets:
        raise ValueError("Solve block requires at least one target variable.")

    guess_units: dict[str, pint.Unit | None] = {}
    x0: list[float] = []
    for var in targets:
        if var in region.guesses and str(region.guesses[var]).strip():
            gval = eval_expr(str(region.guesses[var]), env)
        elif var in env:
            gval = env[var]
        else:
            gval = 1.0
        if isinstance(gval, pint.Quantity):
            guess_units[var] = gval.units
            x0.append(float(gval.magnitude))
        else:
            guess_units[var] = None
            x0.append(float(gval))

    def _build_env(vec: np.ndarray) -> dict[str, Any]:
        local = dict(env)
        for i, var in enumerate(targets):
            u = guess_units[var]
            local[var] = ureg.Quantity(float(vec[i]), u) if u is not None else float(vec[i])
        return local

    mode = region.solve_mode or "find"
    x0_arr = np.array(x0, dtype=float)

    if mode == "find":
        # Check if pure equality system of n equations for n unknowns -> use root / least_squares
        probe_env = _build_env(x0_arr)
        probe_types = [_eval_constraint_residual(c, eval_expr, probe_env)[0] for c in region.constraints]
        has_ineq = any(t == "ineq" for t in probe_types)

        if not has_ineq and len(region.constraints) == len(targets):
            def _res_vec(vec: np.ndarray) -> np.ndarray:
                le = _build_env(vec)
                return np.array(
                    [_eval_constraint_residual(c, eval_expr, le)[1] for c in region.constraints],
                    dtype=float,
                )

            sol = optimize.root(_res_vec, x0_arr, method="hybr", tol=1e-10)
            if not sol.success or not np.all(np.isfinite(sol.x)):
                sol_ls = optimize.least_squares(_res_vec, x0_arr, xtol=1e-10, ftol=1e-10)
                sol_x = sol_ls.x
                if float(np.linalg.norm(_res_vec(sol_x))) > 1e-4:
                    raise RuntimeError(f"Solve block did not converge: {sol.message}")
            else:
                sol_x = sol.x
        else:
            # Constrained feasibility / least squares via SLSQP
            def _feasibility_obj(vec: np.ndarray) -> float:
                le = _build_env(vec)
                pen = 0.0
                for c in region.constraints:
                    kind, r = _eval_constraint_residual(c, eval_expr, le)
                    if kind == "eq":
                        pen += r * r
                    elif r < 0:
                        pen += r * r
                return pen

            scipy_cons = []
            for idx_c, c_str in enumerate(region.constraints):
                kind = probe_types[idx_c]
                scipy_cons.append(
                    {
                        "type": kind,
                        "fun": (lambda vec, cs=c_str: _eval_constraint_residual(cs, eval_expr, _build_env(vec))[1]),
                    }
                )
            res = optimize.minimize(_feasibility_obj, x0_arr, method="SLSQP", constraints=scipy_cons, tol=1e-9)
            sol_x = res.x
    else:
        sign = 1.0 if mode == "minimize" else -1.0
        if not region.objective.strip():
            raise ValueError(f"Solve block in '{mode}' mode requires an objective expression.")

        def _obj_fn(vec: np.ndarray) -> float:
            le = _build_env(vec)
            val = eval_expr(region.objective, le)
            return sign * _strip_quantity(val)

        probe_env = _build_env(x0_arr)
        scipy_cons = []
        for c_str in region.constraints:
            kind, _ = _eval_constraint_residual(c_str, eval_expr, probe_env)
            scipy_cons.append(
                {
                    "type": kind,
                    "fun": (lambda vec, cs=c_str: _eval_constraint_residual(cs, eval_expr, _build_env(vec))[1]),
                }
            )
        res = optimize.minimize(
            _obj_fn,
            x0_arr,
            method="SLSQP" if scipy_cons else "BFGS",
            constraints=scipy_cons,
            options={"ftol": 1e-10, "maxiter": 500},
        )
        if not np.all(np.isfinite(res.x)):
            raise RuntimeError(f"Optimization failed: {res.message}")
        sol_x = res.x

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

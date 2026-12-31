"""Universal calculation-sheet optimizer (`openmath optimize` & `POST /api/optimize`).

Optimizes any numeric input variables of an OpenMath ``Worksheet`` to minimize or maximize
a target output variable subject to arbitrary inequality constraints (`util_M <= 0.95`,
`sigma_max <= R_y`, `k_safety >= 1.5`) while preserving Pint physical units.

Powered by `scipy.optimize` (SLSQP + deterministic Differential Evolution fallback, 0 GPL).
"""

from __future__ import annotations

import math
import pathlib
import re
from collections.abc import Sequence
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field
from scipy import optimize as sp_opt

from openmath.batch import load_template
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg, parse_unit

_LHS_RE = re.compile(r"^\s*([A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*)\s*:=\s*(.+)$")
_NUM_UNIT_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(.*?)\s*$")
_CONSTRAINT_RE = re.compile(r"^\s*(.+?)\s*(<=|>=|≤|≥|<|>)\s*(.+?)\s*$")


class OptimizeVarSpec(BaseModel):
    """Decision variable bounds and optional unit for worksheet optimization."""

    name: str
    low: float
    high: float
    initial: float | None = None
    unit: str = ""


class OptimizeConstraintSpec(BaseModel):
    """Inequality constraint over worksheet outputs/variables (e.g. `util_M <= 0.95`)."""

    expr: str


class OptimizeRequest(BaseModel):
    """JSON contract for `POST /api/optimize` (UI OptimizeModal & API)."""

    worksheet: Worksheet
    objective: str
    sense: Literal["minimize", "maximize"] = "minimize"
    variables: list[OptimizeVarSpec] = Field(default_factory=list)
    constraints: list[OptimizeConstraintSpec] = Field(default_factory=list)
    method: Literal["auto", "slsqp", "nelder-mead", "differential_evolution"] = "auto"
    max_iter: int = 80
    seed: int = 42


class OptimizeIterationPoint(BaseModel):
    step: int
    vars: dict[str, float]
    objective: float
    feasible: bool


class OptimizeConstraintResult(BaseModel):
    expr: str
    lhs_value: float | None = None
    rhs_value: float | None = None
    margin: float | None = None
    satisfied: bool


class OptimizeResult(BaseModel):
    """Structured result returned by `optimize_worksheet` and `POST /api/optimize`."""

    ok: bool
    feasible: bool
    sense: Literal["minimize", "maximize"]
    objective_name: str
    objective_unit: str = ""
    initial_objective: float | None = None
    optimal_objective: float | None = None
    improvement_pct: float | None = None
    optimal_vars: dict[str, float] = Field(default_factory=dict)
    var_units: dict[str, str] = Field(default_factory=dict)
    constraints: list[OptimizeConstraintResult] = Field(default_factory=list)
    iterations: int = 0
    evaluations: int = 0
    history: list[OptimizeIterationPoint] = Field(default_factory=list)
    message: str = ""
    optimized_worksheet: Worksheet | None = None


def _find_var_region_index(ws: Worksheet, name: str) -> int:
    for idx, r in enumerate(ws.regions):
        if r.kind == "math" and r.alias == name:
            return idx
    for idx, r in enumerate(ws.regions):
        if r.kind == "math":
            m = _LHS_RE.match(r.expression or "")
            if m and m.group(1) == name:
                return idx
    raise ValueError(f"Optimization variable '{name}' not found in worksheet.")


def _extract_var_initial_and_unit(region: Region) -> tuple[float | None, str]:
    m = _LHS_RE.match(region.expression or "")
    if m:
        nm = _NUM_UNIT_RE.match(m.group(2).strip())
        if nm:
            return float(nm.group(1)), nm.group(2).strip()
    if region.result and region.result.ok and isinstance(region.result.value, (int, float)):
        return float(region.result.value), region.result.unit or ""
    return None, ""


def _collect_evaluated_values(ws_eval: Worksheet) -> tuple[dict[str, float], dict[str, str]]:
    vals: dict[str, float] = {}
    units: dict[str, str] = {}
    for r in ws_eval.regions:
        if r.kind != "math" or r.result is None or not r.result.ok:
            continue
        name = r.alias
        if not name:
            m = _LHS_RE.match(r.expression or "")
            if m:
                name = m.group(1)
        if name and isinstance(r.result.value, (int, float)) and not isinstance(r.result.value, bool):
            f = float(r.result.value)
            if math.isfinite(f):
                vals[name] = f
                units[name] = r.result.unit or ""
    return vals, units


def _resolve_term(term: str, vals: dict[str, float], units: dict[str, str] | None = None) -> tuple[float, str]:
    t = term.strip()
    try:
        return float(t), ""
    except ValueError:
        pass
    if t in vals:
        return vals[t], (units.get(t, "") if units else "")
    nm = _NUM_UNIT_RE.match(t)
    if nm and nm.group(2).strip():
        return float(nm.group(1)), nm.group(2).strip()
    raise ValueError(f"Constraint term '{t}' not found among evaluated worksheet variables.")


def _evaluate_constraints(
    constraint_specs: Sequence[OptimizeConstraintSpec],
    vals: dict[str, float],
    units: dict[str, str] | None = None,
) -> list[OptimizeConstraintResult]:
    eps = 2.220446049250313e-16
    ureg = get_ureg()
    out: list[OptimizeConstraintResult] = []
    for cs in constraint_specs:
        m = _CONSTRAINT_RE.match(cs.expr)
        if not m:
            raise ValueError(f"Invalid constraint syntax '{cs.expr}'. Expected e.g. 'util_M <= 0.95'.")
        lhs_s, op, rhs_s = m.group(1), m.group(2), m.group(3)
        try:
            lhs_v, lhs_u = _resolve_term(lhs_s, vals, units)
            rhs_v, rhs_u = _resolve_term(rhs_s, vals, units)
            if lhs_u and rhs_u and lhs_u != rhs_u:
                q_l = ureg.Quantity(lhs_v, parse_unit(lhs_u))
                lhs_v = float(q_l.to(parse_unit(rhs_u)).magnitude)
        except Exception:
            out.append(OptimizeConstraintResult(expr=cs.expr, satisfied=False))
            continue

        tol = 4.0 * eps * max(abs(lhs_v), abs(rhs_v))
        # Convention: margin >= 0 means constraint is satisfied
        if op in ("<=", "≤", "<"):
            margin = rhs_v - lhs_v
            sat = (lhs_v <= rhs_v + tol) if op in ("<=", "≤") else (lhs_v < rhs_v)
        else:
            margin = lhs_v - rhs_v
            sat = (lhs_v >= rhs_v - tol) if op in (">=", "≥") else (lhs_v > rhs_v)

        out.append(
            OptimizeConstraintResult(
                expr=cs.expr,
                lhs_value=float(lhs_v),
                rhs_value=float(rhs_v),
                margin=float(margin),
                satisfied=sat,
            )
        )
    return out


def optimize_worksheet(
    source: Worksheet | str | pathlib.Path,
    *,
    objective: str,
    variables: Sequence[OptimizeVarSpec],
    sense: Literal["minimize", "maximize"] = "minimize",
    constraints: Sequence[OptimizeConstraintSpec] = (),
    method: Literal["auto", "slsqp", "nelder-mead", "differential_evolution"] = "auto",
    max_iter: int = 80,
    seed: int = 42,
) -> OptimizeResult:
    """Optimize numeric input variables of an OpenMath worksheet subject to inequality constraints."""
    if not variables:
        raise ValueError("Provide at least one optimization variable (--var name=low:high).")
    ws_base = source.model_copy(deep=True) if isinstance(source, Worksheet) else load_template(source)

    # Locate variable regions, units, bounds, and initial guess
    var_indices: list[int] = []
    var_units: dict[str, str] = {}
    bounds: list[tuple[float, float]] = []
    x0_list: list[float] = []

    for vs in variables:
        if not (math.isfinite(vs.low) and math.isfinite(vs.high)) or vs.low >= vs.high:
            raise ValueError(f"Variable '{vs.name}' requires finite bounds low < high (got {vs.low} >= {vs.high}).")
        idx = _find_var_region_index(ws_base, vs.name)
        init_val, detected_unit = _extract_var_initial_and_unit(ws_base.regions[idx])
        eff_unit = vs.unit.strip() if vs.unit.strip() else detected_unit
        var_indices.append(idx)
        var_units[vs.name] = eff_unit
        bounds.append((float(vs.low), float(vs.high)))

        x0_val = vs.initial if vs.initial is not None else (init_val if init_val is not None else 0.5 * (vs.low + vs.high))
        x0_val = max(float(vs.low), min(float(vs.high), float(x0_val)))
        x0_list.append(x0_val)

    def _apply_and_eval(x_vec: Sequence[float]) -> tuple[Worksheet, dict[str, float], dict[str, str]]:
        ws_try = ws_base.model_copy(deep=True)
        for v_i, vs in enumerate(variables):
            val = float(x_vec[v_i])
            u = var_units[vs.name]
            rhs = f"{val:.15g} {u}".strip() if u else f"{val:.15g}"
            ws_try.regions[var_indices[v_i]].expression = f"{vs.name} := {rhs}"
        ws_ev = evaluate_worksheet(ws_try)
        vals, units = _collect_evaluated_values(ws_ev)
        return ws_ev, vals, units

    # Baseline evaluation at x0
    _, init_vals, init_units = _apply_and_eval(x0_list)
    if objective not in init_vals:
        raise ValueError(f"Objective variable '{objective}' not found or failed to evaluate.")
    initial_obj = float(init_vals[objective])
    obj_unit = init_units.get(objective, "")
    sign = 1.0 if sense == "minimize" else -1.0
    obj_scale = max(1.0, abs(initial_obj))

    eval_count = 0
    history: list[OptimizeIterationPoint] = []
    best_feasible: tuple[float, list[float]] | None = None
    best_any: tuple[float, list[float]] | None = None
    eval_cache: dict[tuple[float, ...], tuple[float, list[OptimizeConstraintResult]]] = {}

    def _score_point(x_arr: Sequence[float]) -> tuple[float, list[OptimizeConstraintResult]]:
        nonlocal eval_count, best_feasible, best_any
        x_clamped = [max(lo, min(hi, float(v))) for v, (lo, hi) in zip(x_arr, bounds)]
        cache_key = tuple(round(v, 12) for v in x_clamped)
        cached = eval_cache.get(cache_key)
        if cached is not None:
            return cached

        eval_count += 1
        _, vals, cur_units = _apply_and_eval(x_clamped)
        if objective not in vals:
            res_err = (1e18, [OptimizeConstraintResult(expr=c.expr, satisfied=False) for c in constraints])
            eval_cache[cache_key] = res_err
            return res_err

        raw_obj = float(vals[objective])
        c_res = _evaluate_constraints(constraints, vals, cur_units)
        feas = all(c.satisfied for c in c_res)
        signed_obj = sign * raw_obj

        if len(history) < 200:
            history.append(
                OptimizeIterationPoint(
                    step=eval_count,
                    vars={vs.name: round(x_clamped[i], 6) for i, vs in enumerate(variables)},
                    objective=round(raw_obj, 6),
                    feasible=feas,
                )
            )
        if feas and (best_feasible is None or signed_obj < best_feasible[0]):
            best_feasible = (signed_obj, x_clamped)
        if best_any is None or signed_obj < best_any[0]:
            best_any = (signed_obj, x_clamped)

        out_pair = (raw_obj, c_res)
        eval_cache[cache_key] = out_pair
        return out_pair

    def _u_to_x(u_arr: np.ndarray) -> list[float]:
        return [lo + max(0.0, min(1.0, float(u))) * (hi - lo) for u, (lo, hi) in zip(u_arr, bounds)]

    def _x_to_u(x_vec: Sequence[float]) -> np.ndarray:
        return np.asarray([(x - lo) / (hi - lo) for x, (lo, hi) in zip(x_vec, bounds)], dtype=float)

    def _penalized_obj(x_arr: np.ndarray) -> float:
        raw_obj, c_res = _score_point(x_arr)
        if raw_obj >= 1e17:
            return 1e18
        penalty = 0.0
        for c in c_res:
            if not c.satisfied:
                viol = abs(c.margin) if c.margin is not None else 1.0
                penalty += 1e4 * obj_scale * (1.0 + viol * viol)
        return sign * raw_obj + penalty

    # Run selected optimization strategy (normalized u in [0, 1] for numerical stability)
    u0_np = _x_to_u(x0_list)
    u_bounds = [(0.0, 1.0) for _ in bounds]
    chosen_msg = ""

    if method in ("auto", "slsqp"):
        # Build explicit SLSQP inequality constraints (margin >= 0) over normalized u
        slsqp_cons = []
        for c_idx in range(len(constraints)):
            def _make_con(ci: int):
                def _con_fn(u_arr: np.ndarray) -> float:
                    _, c_res = _score_point(_u_to_x(u_arr))
                    m_val = c_res[ci].margin
                    return float(m_val) if m_val is not None else -1e3
                return _con_fn
            slsqp_cons.append({"type": "ineq", "fun": _make_con(c_idx)})

        res_s = sp_opt.minimize(
            lambda u: (sign * _score_point(_u_to_x(u))[0]) / obj_scale,
            u0_np,
            method="SLSQP",
            bounds=u_bounds,
            constraints=slsqp_cons,
            options={"maxiter": max(15, int(max_iter)), "ftol": 1e-6, "eps": 1e-4},
        )
        chosen_msg = f"SLSQP: {res_s.message}"

    if method == "nelder-mead":
        res_nm = sp_opt.minimize(
            lambda u: _penalized_obj(np.asarray(_u_to_x(u), dtype=float)),
            u0_np,
            method="Nelder-Mead",
            options={"maxiter": max(20, int(max_iter) * 2)},
        )
        chosen_msg = f"Nelder-Mead: {res_nm.message}"

    if method == "differential_evolution" or (method == "auto" and best_feasible is None):
        res_de = sp_opt.differential_evolution(
            _penalized_obj,
            bounds=bounds,
            seed=int(seed),
            maxiter=max(8, min(35, int(max_iter) // 2)),
            popsize=6,
            polish=False,
        )
        chosen_msg = f"DifferentialEvolution: {res_de.message}"

    # Select best feasible point (or best overall if infeasible)
    best_x = best_feasible[1] if best_feasible is not None else (best_any[1] if best_any is not None else x0_list)
    final_ws, final_vals, final_units = _apply_and_eval(best_x)
    final_obj = final_vals.get(objective)
    final_cons_raw = _evaluate_constraints(constraints, final_vals, final_units)
    final_cons = [
        OptimizeConstraintResult(
            expr=c.expr,
            lhs_value=round(c.lhs_value, 6) if c.lhs_value is not None else None,
            rhs_value=round(c.rhs_value, 6) if c.rhs_value is not None else None,
            margin=round(c.margin, 6) if c.margin is not None else None,
            satisfied=c.satisfied,
        )
        for c in final_cons_raw
    ]
    is_feasible = all(c.satisfied for c in final_cons)

    improv_pct: float | None = None
    if final_obj is not None and abs(initial_obj) > 1e-12:
        if sense == "minimize":
            improv_pct = round(100.0 * (initial_obj - final_obj) / abs(initial_obj), 2)
        else:
            improv_pct = round(100.0 * (final_obj - initial_obj) / abs(initial_obj), 2)

    return OptimizeResult(
        ok=is_feasible and final_obj is not None,
        feasible=is_feasible,
        sense=sense,
        objective_name=objective,
        objective_unit=final_units.get(objective, obj_unit),
        initial_objective=round(initial_obj, 6),
        optimal_objective=round(final_obj, 6) if final_obj is not None else None,
        improvement_pct=improv_pct,
        optimal_vars={vs.name: round(best_x[i], 6) for i, vs in enumerate(variables)},
        var_units=var_units,
        constraints=final_cons,
        iterations=len(history),
        evaluations=eval_count,
        history=history,
        message=chosen_msg,
        optimized_worksheet=final_ws,
    )


def parse_cli_var_spec(raw: str) -> OptimizeVarSpec:
    """Parse CLI `--var name=low:high[:unit]` specification."""
    if "=" not in raw:
        raise ValueError(f"Expected --var 'name=low:high', got '{raw}'")
    name, spec = raw.split("=", 1)
    parts = spec.split(":")
    if len(parts) < 2:
        raise ValueError(f"Expected bounds 'low:high' for '{name}', got '{spec}'")
    low = float(parts[0])
    high = float(parts[1])
    unit = parts[2].strip() if len(parts) >= 3 else ""
    return OptimizeVarSpec(name=name.strip(), low=low, high=high, unit=unit)

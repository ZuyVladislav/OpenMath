"""Constrained nonlinear optimization, deterministic global optimization, guaranteed
1D root finding (single and all roots), and multi-objective Pareto front extraction.

Built strictly on NumPy and SciPy (`scipy.optimize`, BSD-3) with full Pint
physical-unit support and zero GPL dependencies.

Functions:
- `minimize_constrained(fn, x0, lb, ub, ineq_fn=None, eq_fn=None)` — SLSQP / L-BFGS-B with bounds & constraints
- `global_minimize(fn, lb, ub, seed=42, maxiter=150)` — deterministic `differential_evolution`
- `root_brent(fn, a, b, tol=1e-10)` — guaranteed bracketed root finder (`brentq`, Pint-aware)
- `find_all_roots(fn, a, b, n_scan=100, tol=1e-10)` — scans `[a, b]` and refines every root via `brentq`
- `pareto_front(M, minimize=True)` — extract non-dominated Pareto-optimal rows of objective matrix `M`
- `pareto_indices(M, minimize=True)` — indices of Pareto-optimal rows in `M`
"""

from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
import pint
from scipy import optimize as sp_opt

from openmath.units import get_ureg


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _unpack_vector_with_units(val: Any) -> tuple[np.ndarray, pint.Unit | None, bool]:
    """Return `(float_1d_array, common_unit_or_None, was_scalar)`."""
    if isinstance(val, pint.Quantity):
        mag = val.magnitude
        if isinstance(mag, np.ndarray):
            return np.asarray(mag, dtype=float).ravel(), val.units, False
        return np.array([float(mag)], dtype=float), val.units, True
    if isinstance(val, (int, float, np.number)) and not isinstance(val, bool):
        return np.array([float(val)], dtype=float), None, True
    if isinstance(val, (list, tuple, np.ndarray)):
        raw = list(np.asarray(val, dtype=object).ravel())
        if not raw:
            return np.array([], dtype=float), None, False
        first_u = raw[0].units if isinstance(raw[0], pint.Quantity) else None
        if first_u is not None and all(isinstance(v, pint.Quantity) for v in raw):
            try:
                arr = np.array([float(v.to(first_u).magnitude) for v in raw], dtype=float)
                return arr, first_u, False
            except Exception:
                pass
        return np.array([_as_float(v) for v in raw], dtype=float), None, False
    return np.array([_as_float(val)], dtype=float), None, True


def _align_bound_vec(bound: Any, n: int, unit: pint.Unit | None, default_val: float) -> np.ndarray:
    if bound is None:
        return np.full(n, default_val, dtype=float)
    if isinstance(bound, pint.Quantity):
        mag = bound.to(unit).magnitude if unit is not None else bound.magnitude
        arr = np.asarray(mag, dtype=float).ravel()
    elif isinstance(bound, (int, float, np.number)) and not isinstance(bound, bool):
        arr = np.array([float(bound)], dtype=float)
    else:
        raw = list(np.asarray(bound, dtype=object).ravel())
        out_vals: list[float] = []
        for item in raw:
            if item is None:
                out_vals.append(default_val)
            elif isinstance(item, pint.Quantity) and unit is not None:
                try:
                    out_vals.append(float(item.to(unit).magnitude))
                except Exception:
                    out_vals.append(float(item.magnitude))
            else:
                out_vals.append(_as_float(item))
        arr = np.asarray(out_vals, dtype=float)
    if arr.size == 1 and n > 1:
        return np.full(n, float(arr[0]), dtype=float)
    if arr.size != n:
        raise ValueError(f"Bound length {arr.size} does not match variable dimension {n}.")
    return arr


def _make_callable_adapter(
    fn: Callable[..., Any],
    x_probe: np.ndarray,
    unit: pint.Unit | None,
    was_scalar: bool,
) -> Callable[[np.ndarray], Any]:
    """Adapt user function accepting either `fn(x_vec)` or `fn(x1, x2, ...)` + Pint units."""
    ureg = get_ureg()

    def _wrap_arg(x: np.ndarray) -> Any:
        if was_scalar:
            val = float(x[0])
            return ureg.Quantity(val, unit) if unit is not None else val
        return ureg.Quantity(x, unit) if unit is not None else x

    # Detect calling convention once on probe point
    use_unpacked = False
    if not was_scalar:
        try:
            fn(_wrap_arg(x_probe))
        except TypeError:
            try:
                args = [ureg.Quantity(float(xi), unit) if unit is not None else float(xi) for xi in x_probe]
                fn(*args)
                use_unpacked = True
            except Exception:
                use_unpacked = False

    def _call(x: np.ndarray) -> Any:
        if use_unpacked:
            args = [ureg.Quantity(float(xi), unit) if unit is not None else float(xi) for xi in x]
            return fn(*args)
        return fn(_wrap_arg(x))

    return _call


def _eval_scalar_obj(raw: Any) -> float:
    val = _as_float(raw)
    if not math.isfinite(val):
        return 1e30
    return val


def _eval_constraint_vec(raw: Any) -> np.ndarray:
    if isinstance(raw, pint.Quantity):
        mag = raw.magnitude
        return np.asarray(mag, dtype=float).ravel()
    if isinstance(raw, (int, float, np.number)):
        return np.array([float(raw)], dtype=float)
    arr = np.asarray(raw, dtype=object).ravel()
    return np.array([_as_float(v) for v in arr], dtype=float)


# ----------------------------------------------------------------------
# 1. Constrained Nonlinear Optimization (`minimize_constrained`)
# ----------------------------------------------------------------------


def minimize_constrained(
    fn: Callable[..., Any],
    x0: Any,
    lb: Any = None,
    ub: Any = None,
    ineq_fn: Any = None,
    eq_fn: Any = None,
) -> Any:
    """Minimize `fn(x)` subject to box bounds `[lb, ub]` and optional constraints `ineq_fn(x) >= 0`, `eq_fn(x) == 0`.

    Uses `SLSQP` when inequality/equality constraints are provided, and `L-BFGS-B` for box-only problems.
    Supports Pint physical units on `x0`/`lb`/`ub` and preserves them on the returned optimum.
    """
    if not callable(fn):
        raise TypeError("minimize_constrained expects a callable objective function `fn`.")
    x0_arr, unit, was_scalar = _unpack_vector_with_units(x0)
    n = x0_arr.size
    if n == 0:
        raise ValueError("minimize_constrained requires a non-empty initial guess x0.")

    lb_arr = _align_bound_vec(lb, n, unit, -np.inf)
    ub_arr = _align_bound_vec(ub, n, unit, np.inf)
    if np.any(lb_arr > ub_arr):
        raise ValueError("minimize_constrained requires lb <= ub for every variable.")

    x0_clipped = np.clip(x0_arr, lb_arr, ub_arr)
    bounds = [
        (None if math.isinf(lo) and lo < 0 else float(lo), None if math.isinf(hi) and hi > 0 else float(hi))
        for lo, hi in zip(lb_arr, ub_arr)
    ]

    obj_adapter = _make_callable_adapter(fn, x0_clipped, unit, was_scalar)

    def _obj(x: np.ndarray) -> float:
        return _eval_scalar_obj(obj_adapter(x))

    constraints: list[dict[str, Any]] = []

    def _add_constraints(spec: Any, ctype: str) -> None:
        if spec is None:
            return
        fn_list = list(spec) if isinstance(spec, (list, tuple)) else [spec]
        for cf in fn_list:
            if not callable(cf):
                raise TypeError(f"Constraint in {ctype} must be callable.")
            cad = _make_callable_adapter(cf, x0_clipped, unit, was_scalar)
            constraints.append(
                {
                    "type": ctype,
                    "fun": (lambda x, _a=cad: _eval_constraint_vec(_a(x))),
                }
            )

    _add_constraints(ineq_fn, "ineq")
    _add_constraints(eq_fn, "eq")

    method = "SLSQP" if constraints else "L-BFGS-B"
    res = sp_opt.minimize(
        _obj,
        x0_clipped,
        method=method,
        bounds=bounds,
        constraints=constraints if constraints else (),
        options={"ftol": 1e-10, "maxiter": 500},
    )
    x_opt = np.asarray(res.x, dtype=float)
    ureg = get_ureg()
    if was_scalar:
        return ureg.Quantity(float(x_opt[0]), unit) if unit is not None else float(x_opt[0])
    return ureg.Quantity(x_opt, unit) if unit is not None else x_opt


# ----------------------------------------------------------------------
# 2. Deterministic Global Optimization (`global_minimize`)
# ----------------------------------------------------------------------


def global_minimize(
    fn: Callable[..., Any],
    lb: Any,
    ub: Any,
    seed: Any = 42,
    maxiter: Any = 150,
) -> Any:
    """Globally minimize `fn(x)` on `[lb, ub]` via deterministic `scipy.optimize.differential_evolution`."""
    if not callable(fn):
        raise TypeError("global_minimize expects a callable objective function `fn`.")
    lb_arr, unit, was_scalar = _unpack_vector_with_units(lb)
    n = lb_arr.size
    if n == 0:
        raise ValueError("global_minimize requires non-empty bounds lb and ub.")
    ub_arr = _align_bound_vec(ub, n, unit, np.inf)
    if np.any(~np.isfinite(lb_arr)) or np.any(~np.isfinite(ub_arr)):
        raise ValueError("global_minimize requires finite lower and upper bounds lb and ub.")
    if np.any(lb_arr >= ub_arr):
        raise ValueError("global_minimize requires strictly lb < ub for every variable.")

    mid = 0.5 * (lb_arr + ub_arr)
    obj_adapter = _make_callable_adapter(fn, mid, unit, was_scalar)

    def _obj(x: np.ndarray) -> float:
        return _eval_scalar_obj(obj_adapter(x))

    seed_int = int(round(_as_float(seed)))
    max_it = max(10, min(int(round(_as_float(maxiter))), 1000))
    bounds = list(zip(lb_arr.tolist(), ub_arr.tolist()))

    res = sp_opt.differential_evolution(
        _obj,
        bounds=bounds,
        seed=seed_int,
        maxiter=max_it,
        tol=1e-8,
        polish=True,
    )
    x_opt = np.asarray(res.x, dtype=float)
    ureg = get_ureg()
    if was_scalar:
        return ureg.Quantity(float(x_opt[0]), unit) if unit is not None else float(x_opt[0])
    return ureg.Quantity(x_opt, unit) if unit is not None else x_opt


# ----------------------------------------------------------------------
# 3. Guaranteed 1D Root Finding (`root_brent`, `find_all_roots`)
# ----------------------------------------------------------------------


def _prepare_1d_interval(a: Any, b: Any) -> tuple[float, float, pint.Unit | None]:
    unit = a.units if isinstance(a, pint.Quantity) else (b.units if isinstance(b, pint.Quantity) else None)
    a_v = float(a.to(unit).magnitude) if isinstance(a, pint.Quantity) and unit is not None else float(a)
    b_v = float(b.to(unit).magnitude) if isinstance(b, pint.Quantity) and unit is not None else float(b)
    if a_v == b_v:
        raise ValueError("Root search interval [a, b] must have non-zero width.")
    if a_v > b_v:
        a_v, b_v = b_v, a_v
    return a_v, b_v, unit


def root_brent(
    fn: Callable[[Any], Any],
    a: Any,
    b: Any,
    tol: Any = 1e-10,
) -> Any:
    """Find a guaranteed root of `fn(x) = 0` on `[a, b]` using Brent's method (`brentq`)."""
    if not callable(fn):
        raise TypeError("root_brent expects a callable function `fn(x)`.")
    a_v, b_v, unit = _prepare_1d_interval(a, b)
    xtol = max(1e-15, _as_float(tol))
    ureg = get_ureg()

    def _f(x: float) -> float:
        arg = ureg.Quantity(x, unit) if unit is not None else x
        return _as_float(fn(arg))

    fa, fb = _f(a_v), _f(b_v)
    if abs(fa) <= xtol:
        r = a_v
    elif abs(fb) <= xtol:
        r = b_v
    else:
        if fa * fb > 0.0:
            raise ValueError(
                f"root_brent requires opposite signs at bracket endpoints: f({a_v})={fa:.4g}, f({b_v})={fb:.4g}."
            )
        r = float(sp_opt.brentq(_f, a_v, b_v, xtol=xtol, maxiter=200))
    return ureg.Quantity(r, unit) if unit is not None else r


def find_all_roots(
    fn: Callable[[Any], Any],
    a: Any,
    b: Any,
    n_scan: Any = 100,
    tol: Any = 1e-10,
) -> Any:
    """Scan `[a, b]` on `n_scan` subintervals and locate all real roots of `fn(x) = 0` via `brentq`."""
    if not callable(fn):
        raise TypeError("find_all_roots expects a callable function `fn(x)`.")
    a_v, b_v, unit = _prepare_1d_interval(a, b)
    n_s = max(10, min(int(round(_as_float(n_scan))), 10000))
    xtol = max(1e-14, _as_float(tol))
    ureg = get_ureg()

    def _f(x: float) -> float:
        arg = ureg.Quantity(x, unit) if unit is not None else x
        return _as_float(fn(arg))

    grid = np.linspace(a_v, b_v, n_s + 1)
    vals = np.empty(n_s + 1, dtype=float)
    for i, xv in enumerate(grid):
        try:
            vals[i] = _f(float(xv))
        except Exception:
            vals[i] = math.nan

    raw_roots: list[float] = []
    for i in range(n_s):
        x0, x1 = float(grid[i]), float(grid[i + 1])
        y0, y1 = float(vals[i]), float(vals[i + 1])
        if not (math.isfinite(y0) and math.isfinite(y1)):
            continue
        if abs(y0) <= xtol:
            raw_roots.append(x0)
            continue
        if i == n_s - 1 and abs(y1) <= xtol:
            raw_roots.append(x1)
            continue
        if y0 * y1 < 0.0:
            try:
                r = float(sp_opt.brentq(_f, x0, x1, xtol=xtol, maxiter=200))
                if abs(_f(r)) < 1e-4 * (1.0 + abs(y0) + abs(y1)):
                    raw_roots.append(r)
            except Exception:
                pass

    raw_roots.sort()
    dedup_tol = max(1e-7 * (b_v - a_v), 10.0 * xtol)
    roots: list[float] = []
    for r in raw_roots:
        if not roots or abs(r - roots[-1]) > dedup_tol:
            roots.append(r)

    out_arr = np.asarray(roots, dtype=float)
    return ureg.Quantity(out_arr, unit) if unit is not None else out_arr


# ----------------------------------------------------------------------
# 4. Multi-Objective Pareto Front (`pareto_front`, `pareto_indices`)
# ----------------------------------------------------------------------


def _pareto_mask(M_arr: np.ndarray, minimize: bool = True) -> np.ndarray:
    pts = M_arr if minimize else -M_arr
    n = pts.shape[0]
    is_eff = np.ones(n, dtype=bool)
    for i in range(n):
        if not is_eff[i]:
            continue
        # Any point j that is <= i in all objectives and < i in at least one dominates i
        diff = pts[is_eff] - pts[i]
        dominated_by_other = np.any(np.all(diff <= 0.0, axis=1) & np.any(diff < 0.0, axis=1))
        if dominated_by_other:
            is_eff[i] = False
        else:
            # Remove points strictly dominated by i
            dom_by_i = np.all(pts >= pts[i], axis=1) & np.any(pts > pts[i], axis=1)
            is_eff[dom_by_i] = False
    return is_eff


def pareto_indices(M: Any, minimize: Any = True) -> np.ndarray:
    """Return 0-based indices of Pareto-optimal rows of objective matrix `M`, sorted by column 0."""
    raw = M.magnitude if isinstance(M, pint.Quantity) else M
    arr = np.asarray(raw, dtype=float)
    if arr.ndim != 2 or arr.shape[0] == 0:
        raise ValueError("pareto_indices expects a non-empty 2D matrix of objective values.")
    mask = _pareto_mask(arr, minimize=bool(minimize))
    idxs = np.flatnonzero(mask)
    order = np.argsort(arr[idxs, 0])
    return idxs[order].astype(float)


def pareto_front(M: Any, minimize: Any = True) -> np.ndarray:
    """Return Pareto-optimal rows of objective matrix `M` (default: minimize all criteria), sorted by col 0."""
    raw = M.magnitude if isinstance(M, pint.Quantity) else M
    arr = np.asarray(raw, dtype=float)
    if arr.ndim != 2 or arr.shape[0] == 0:
        raise ValueError("pareto_front expects a non-empty 2D matrix of objective values.")
    mask = _pareto_mask(arr, minimize=bool(minimize))
    front = arr[mask]
    order = np.argsort(front[:, 0])
    return front[order]


def make_optimization_builtins() -> dict[str, Any]:
    """Return constrained/global optimization, root-finding, and Pareto built-ins."""
    return {
        "minimize_constrained": minimize_constrained,
        "global_minimize": global_minimize,
        "root_brent": root_brent,
        "find_all_roots": find_all_roots,
        "pareto_front": pareto_front,
        "pareto_indices": pareto_indices,
    }

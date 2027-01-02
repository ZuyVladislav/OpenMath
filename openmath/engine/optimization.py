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
    if not np.all(np.isfinite(x_opt)):
        raise RuntimeError(f"minimize_constrained failed to find a finite solution: {res.message}")
    raw_f_star = _as_float(obj_adapter(x_opt))
    if not math.isfinite(raw_f_star):
        raise RuntimeError("minimize_constrained objective evaluated to a non-finite value at candidate optimum.")

    # Strictly verify box bounds and all equality/inequality constraints (never return infeasible x_opt)
    eps64 = 2.220446049250313e-16
    for idx_b in range(n):
        lo_b, hi_b = float(lb_arr[idx_b]), float(ub_arr[idx_b])
        xv_b = float(x_opt[idx_b])
        if math.isfinite(lo_b) and xv_b < lo_b - 1e-9 * max(1.0, abs(lo_b)):
            raise RuntimeError(f"minimize_constrained bound violated: x[{idx_b}]={xv_b:g} < lb={lo_b:g}")
        if math.isfinite(hi_b) and xv_b > hi_b + 1e-9 * max(1.0, abs(hi_b)):
            raise RuntimeError(f"minimize_constrained bound violated: x[{idx_b}]={xv_b:g} > ub={hi_b:g}")

    def _is_feasible_pt(x_cand: np.ndarray, *, strict_tol: float = 1e-7) -> bool:
        if not np.all(np.isfinite(x_cand)):
            return False
        for k_b in range(n):
            lo_k, hi_k = float(lb_arr[k_b]), float(ub_arr[k_b])
            xk = float(x_cand[k_b])
            if math.isfinite(lo_k) and xk < lo_k - 16.0 * eps64 * max(1.0, abs(lo_k)):
                return False
            if math.isfinite(hi_k) and xk > hi_k + 16.0 * eps64 * max(1.0, abs(hi_k)):
                return False
        for c_item in constraints:
            c_vals = np.asarray(c_item["fun"](x_cand), dtype=float).ravel()
            if not np.all(np.isfinite(c_vals)):
                return False
            if c_item["type"] == "eq":
                if np.any(np.abs(c_vals) > strict_tol):
                    return False
            else:
                if np.any(c_vals < -strict_tol):
                    return False
        return True

    if not _is_feasible_pt(x_opt, strict_tol=1e-6):
        raise RuntimeError(f"minimize_constrained constraints are infeasible ({res.message}).")

    # Verify boundedness / absence of feasible descent ray
    step_base = max(1.0, float(np.linalg.norm(x_opt)))
    grad_est = np.zeros(n, dtype=float)
    for j in range(n):
        hj = 1e-6 * max(1.0, abs(float(x_opt[j])))
        xp = x_opt.copy()
        xm = x_opt.copy()
        xp[j] += hj
        xm[j] -= hj
        try:
            fp = _as_float(obj_adapter(xp))
            fm = _as_float(obj_adapter(xm))
            if math.isfinite(fp) and math.isfinite(fm):
                grad_est[j] = (fp - fm) / (2.0 * hj)
        except Exception:
            pass
    ray_dirs: list[np.ndarray] = []
    gn = float(np.linalg.norm(grad_est))
    if gn > 1e-12:
        ray_dirs.append(-grad_est / gn)
    for j in range(n):
        ej = np.zeros(n, dtype=float)
        ej[j] = 1.0
        ray_dirs.append(ej)
        ray_dirs.append(-ej)
    f_tol = max(1e-7 * max(1.0, abs(raw_f_star)), 1e-12)
    for d_v in ray_dirs:
        for alpha in (1e-4, 1e-3, 1e-2):
            x1 = x_opt + (alpha * step_base) * d_v
            if not _is_feasible_pt(x1, strict_tol=1e-9):
                continue
            try:
                f1 = _as_float(obj_adapter(x1))
            except Exception:
                continue
            if math.isfinite(f1) and f1 < raw_f_star - f_tol:
                x2 = x_opt + (2.0 * alpha * step_base) * d_v
                if _is_feasible_pt(x2, strict_tol=1e-9):
                    try:
                        f2 = _as_float(obj_adapter(x2))
                        if math.isfinite(f2) and f2 < f1:
                            raise RuntimeError(
                                f"minimize_constrained problem is unbounded or did not converge ({res.message})."
                            )
                    except RuntimeError:
                        raise
                    except Exception:
                        pass
                if not res.success:
                    raise RuntimeError(f"minimize_constrained did not converge to a local minimum ({res.message}).")
    if not res.success and float(np.linalg.norm(x_opt)) > 1e8 * max(1.0, float(np.linalg.norm(x0_clipped))):
        raise RuntimeError(f"minimize_constrained diverged (unbounded problem): {res.message}")

    ureg = get_ureg()
    if was_scalar:
        return ureg.Quantity(float(x_opt[0]), unit) if unit is not None else float(x_opt[0])
    return ureg.Quantity(x_opt, unit) if unit is not None else x_opt


def verify_unconstrained_local_minimum(
    obj_fn: Callable[[np.ndarray], float],
    x_star: np.ndarray,
    x0: np.ndarray,
    *,
    converged: bool = True,
    message: str = "",
) -> None:
    """Reject unbounded or non-converged unconstrained optimization (`Minimize(f, x)` / `Maximize(f, x)`)."""
    x_arr = np.asarray(x_star, dtype=float).ravel()
    x0_arr = np.asarray(x0, dtype=float).ravel()
    if x_arr.size == 0 or not np.all(np.isfinite(x_arr)):
        raise ValueError(f"Optimization failed to converge to a finite point ({message}).")
    f_star = float(obj_fn(x_arr))
    if not math.isfinite(f_star):
        raise ValueError("Optimization objective diverged to a non-finite value.")

    n = x_arr.size
    grad = np.zeros(n, dtype=float)
    for j in range(n):
        hj = 1e-6 * max(1.0, abs(float(x_arr[j])))
        xp = x_arr.copy()
        xm = x_arr.copy()
        xp[j] += hj
        xm[j] -= hj
        try:
            fp = float(obj_fn(xp))
            fm = float(obj_fn(xm))
            if math.isfinite(fp) and math.isfinite(fm):
                grad[j] = (fp - fm) / (2.0 * hj)
        except Exception:
            pass

    dirs: list[np.ndarray] = []
    gn = float(np.linalg.norm(grad))
    if gn > 0.0 and math.isfinite(gn):
        dirs.append(-grad / gn)
    for j in range(n):
        ej = np.zeros(n, dtype=float)
        ej[j] = 1.0
        dirs.append(ej)
        dirs.append(-ej)

    eps_o = 2.220446049250313e-16
    step_base = max(1.0, float(np.linalg.norm(x_arr)))
    rel_local_tol = 1e-7 * abs(f_star)
    for d_v in dirs:
        for alpha in (1e-4, 1e-3, 1e-2, 1e-1, 1.0):
            x1 = x_arr + (alpha * step_base) * d_v
            if not np.all(np.isfinite(x1)):
                continue
            try:
                f1 = float(obj_fn(x1))
            except Exception:
                continue
            noise1 = max(32.0 * eps_o * max(abs(f1), abs(f_star)), rel_local_tol)
            if math.isfinite(f1) and f1 < f_star - noise1:
                x2 = x_arr + (2.0 * alpha * step_base) * d_v
                if np.all(np.isfinite(x2)):
                    try:
                        f2 = float(obj_fn(x2))
                        noise2 = max(32.0 * eps_o * max(abs(f2), abs(f1)), 0.25 * rel_local_tol)
                        if math.isfinite(f2) and f2 < f1 - noise2:
                            raise ValueError(
                                f"Optimization problem is unbounded or did not converge to a local optimum ({message})."
                            )
                    except ValueError:
                        raise
                    except Exception:
                        pass
                if not converged:
                    raise ValueError(f"Optimization did not converge to a local optimum ({message}).")

        # Scale-invariant geometric ray unboundedness check (t = 10^1..10^12)
        prev_f = f_star
        mono = 0
        for exp_k in (1, 2, 4, 6, 8, 10, 12):
            xr = x_arr + ((10.0**exp_k) * step_base) * d_v
            if not np.all(np.isfinite(xr)):
                break
            try:
                fr = float(obj_fn(xr))
            except Exception:
                break
            noiser = 32.0 * eps_o * max(abs(fr), abs(prev_f))
            if math.isfinite(fr) and fr < prev_f - noiser:
                mono += 1
                prev_f = fr
                if mono >= 3:
                    # Confirm no local barrier near x_arr
                    try:
                        fn_near = float(obj_fn(x_arr + (1e-3 * step_base) * d_v))
                        if math.isfinite(fn_near) and fn_near <= f_star + 32.0 * eps_o * max(abs(fn_near), abs(f_star)):
                            raise ValueError(
                                f"Optimization problem is unbounded along ray ({message})."
                            )
                    except ValueError:
                        raise
                    except Exception:
                        pass
                    break
            else:
                break

    if not converged:
        if gn > 1e-4 * max(abs(f_star), 1e-300) or float(np.linalg.norm(x_arr)) > 1e8 * max(
            1.0, float(np.linalg.norm(x0_arr))
        ):
            raise ValueError(f"Optimization failed to converge ({message}).")


def verify_real_root_1d(
    f_fn: Callable[[float], float],
    r_sol: float,
    *,
    bracket: tuple[float, float] | None = None,
    hp_fn: Callable[[Any], Any] | None = None,
    hp_dps: int = 64,
) -> bool:
    """Shift-, scale-, and underflow-invariant verification that `r_sol` is an actual real root of `f_fn(x) = 0`.

    Never blindly trusts `f_fn(r_sol) == 0.0` (which can arise from float64 underflow such as
    `exp(-1000) == 0.0` or catastrophic cancellation such as `(10^16 + x^2 + 1) - 10^16 == 0.0`).
    When an arbitrary-precision `mpmath` evaluator `hp_fn` is provided, verifies roots in
    high precision with sign-change or exact stationary-vertex zero confirmation.
    """
    eps = 2.220446049250313e-16
    if not math.isfinite(r_sol):
        return False

    a_b = -math.inf
    b_b = math.inf
    span_b = 0.0
    if bracket is not None:
        a_b, b_b = min(bracket[0], bracket[1]), max(bracket[0], bracket[1])
        span_b = abs(b_b - a_b)
        if r_sol < a_b - 1e-12 * max(1.0, span_b) or r_sol > b_b + 1e-12 * max(1.0, span_b):
            return False

    # 1. Arbitrary-precision mpmath verification path (immune to float64 underflow & cancellation)
    if hp_fn is not None:
        import mpmath

        eval_denoms = getattr(hp_fn, "_om_eval_denoms", None)
        eval_with_scale = getattr(hp_fn, "_om_eval_with_scale", None)
        base_dps = max(64, int(hp_dps))

        def _domain_ok_mp(x_pt: Any, x_ref_mag: Any, dps_chk: int = base_dps) -> bool:
            """Reject points where any original (un-cancelled) denominator vanishes or crosses zero."""
            if not callable(eval_denoms):
                return True
            d0 = eval_denoms(x_pt, dps_chk)
            if d0 is None:
                return False
            if not d0:
                return True
            h_dom = max(mpmath.mpf("1e-11") * x_ref_mag, mpmath.mpf("1e-18"))
            dp = eval_denoms(x_pt + h_dom, dps_chk)
            dm = eval_denoms(x_pt - h_dom, dps_chk)
            if dp is None or dm is None or len(dp) != len(d0) or len(dm) != len(d0):
                return False
            for v0, vp, vm in zip(d0, dp, dm):
                if v0 == 0:
                    return False
                # Detect removable singularity (e.g. `(x - 1/3)^2 / (x - 1/3)` where float64 r_sol is 1 ULP off):
                # denominator crosses zero inside tiny neighborhood of the candidate root.
                if vp * vm <= 0:
                    # Bisect to check if denominator actually hits zero within 1e-9 of x_pt
                    da, db = x_pt - h_dom, x_pt + h_dom
                    fa_d, fb_d = vm, vp
                    if fa_d == 0 or fb_d == 0:
                        return False
                    if fa_d * fb_d < 0:
                        return False
            return True

        def _confirm_continuous_bracket_mp(xa: Any, fa: Any, xb: Any, fb: Any, x_ref_mag: Any) -> bool:
            """Confirm a genuine continuous root (rejects poles like 1/(x-0.4), tan(x) and step jumps)."""
            if xa == xb:
                return False
            lo_x, hi_x = (xa, xb) if xa < xb else (xb, xa)
            f_lo, f_hi = (fa, fb) if xa < xb else (fb, fa)
            if f_lo == 0:
                return _domain_ok_mp(lo_x, x_ref_mag)
            if f_hi == 0:
                return _domain_ok_mp(hi_x, x_ref_mag)
            if f_lo * f_hi > 0:
                return False
            # Macro reference magnitude away from potential pole/jump
            macro_ref = mpmath.mpf(0)
            for m_step in (mpmath.mpf("1e-3"), mpmath.mpf("1e-2")):
                hm = m_step * x_ref_mag
                vp = hp_fn(lo_x + hm)
                vm = hp_fn(lo_x - hm)
                for vv in (vp, vm):
                    if vv is not None and mpmath.isfinite(vv):
                        macro_ref = max(macro_ref, abs(vv))

            init_gap = abs(f_hi - f_lo)
            init_min = min(abs(f_lo), abs(f_hi))
            # Reject immediate pole signature: candidate residual >> macro values away from candidate!
            if macro_ref > 0 and min(abs(f_lo), abs(f_hi)) > mpmath.mpf("100") * macro_ref:
                return False

            # Bisect 44 times (interval shrinks by ~1.7e13x):
            # - Continuous root: |f(hi) - f(lo)| and min(|f|) collapse toward 0.
            # - Pole (1/(x-c), tan(x)): |f(mid)| explodes upward or returns None.
            # - Step jump (sign, Heaviside): |f(hi) - f(lo)| stays constant > 0!
            a_c, b_c = lo_x, hi_x
            fa_c, fb_c = f_lo, f_hi
            best_min = init_min
            for _ in range(44):
                mid = (a_c + b_c) / 2
                fm = hp_fn(mid)
                if fm is None or not mpmath.isfinite(fm):
                    return False
                if fm == 0:
                    return _domain_ok_mp(mid, x_ref_mag)
                # Pole growth check: value at midpoint explodes dramatically beyond endpoints
                if abs(fm) > mpmath.mpf("100") * max(abs(fa_c), abs(fb_c), macro_ref, mpmath.mpf(1)):
                    return False
                if fa_c * fm < 0:
                    b_c, fb_c = mid, fm
                else:
                    a_c, fa_c = mid, fm
                cur_min = min(abs(fa_c), abs(fb_c))
                if cur_min < best_min:
                    best_min = cur_min
                if cur_min == 0:
                    return _domain_ok_mp(a_c if abs(fa_c) == 0 else b_c, x_ref_mag)

            fin_gap = abs(fb_c - fa_c)
            fin_min = min(abs(fa_c), abs(fb_c))
            x_root_est = (a_c + b_c) / 2
            # Must contract dramatically relative to both initial bracket jump AND macro scale
            if init_gap > 0 and fin_gap > mpmath.mpf("1e-4") * init_gap:
                return False
            if macro_ref > 0 and fin_min > mpmath.mpf("1e-6") * macro_ref:
                return False
            if not _domain_ok_mp(x_root_est, x_ref_mag):
                return False
            # Also check returned float64 candidate r_sol itself is genuinely close to root (not a 1e12 pole residual)
            if macro_ref > 0 and abs(y0_mp) > mpmath.mpf("1e-2") * max(macro_ref, mpmath.mpf(1)):
                # Allow steep continuous roots only if |y0_mp| matches |f'(x)| * O(eps * x_mag)
                span_fin = abs(b_c - a_c)
                slope_est = abs(fb_c - fa_c) / span_fin if span_fin > 0 else mpmath.mpf(0)
                if abs(y0_mp) > mpmath.mpf("1e-6") * max(slope_est * x_ref_mag, macro_ref, mpmath.mpf(1)):
                    return False
            return True

        with mpmath.workdps(base_dps):
            num_r, den_r = float(r_sol).as_integer_ratio()
            x0_mp = mpmath.mpf(num_r) / mpmath.mpf(den_r)
            x_mag_mp = max(abs(x0_mp), mpmath.mpf(1))
            if not _domain_ok_mp(x0_mp, x_mag_mp):
                return False
            y0_mp = hp_fn(x0_mp)
            if y0_mp is not None and mpmath.isfinite(y0_mp):
                # Case A: exact zero in high-precision mpmath
                if y0_mp == 0:
                    # Verify non-degenerate root (function takes non-zero values near r_sol, or changes sign)
                    for step_p in (mpmath.mpf("1e-12"), mpmath.mpf("1e-9"), mpmath.mpf("1e-6"), mpmath.mpf("1e-3")):
                        h_mp = step_p * x_mag_mp
                        yp_m = hp_fn(x0_mp + h_mp)
                        ym_m = hp_fn(x0_mp - h_mp)
                        if yp_m is not None and ym_m is not None and mpmath.isfinite(yp_m) and mpmath.isfinite(ym_m):
                            if yp_m != 0 or ym_m != 0:
                                return True
                    return False

                # Case B: non-zero y0_mp — verify genuine CONTINUOUS sign change or true multiple-root zero in mpmath
                h_d = max(mpmath.mpf("1e-12") * x_mag_mp, mpmath.mpf("1e-20"))
                fp_m = hp_fn(x0_mp + h_d)
                fm_m = hp_fn(x0_mp - h_d)
                if fp_m is not None and fm_m is not None and mpmath.isfinite(fp_m) and mpmath.isfinite(fm_m):
                    if fp_m * y0_mp <= 0:
                        if _confirm_continuous_bracket_mp(x0_mp, y0_mp, x0_mp + h_d, fp_m, x_mag_mp):
                            return True
                    if fm_m * y0_mp <= 0:
                        if _confirm_continuous_bracket_mp(x0_mp - h_d, fm_m, x0_mp, y0_mp, x_mag_mp):
                            return True
                    df_mp = (fp_m - fm_m) / (2 * h_d)
                    if mpmath.isfinite(df_mp) and df_mp != 0:
                        dx_mp = -y0_mp / df_mp
                        if abs(dx_mp) <= mpmath.mpf("1e-4") * x_mag_mp:
                            for mult in (1, 2, 4):
                                xt_mp = x0_mp + mult * dx_mp
                                if bracket is not None and (
                                    float(xt_mp) < a_b - 1e-5 * max(1.0, span_b)
                                    or float(xt_mp) > b_b + 1e-5 * max(1.0, span_b)
                                ):
                                    continue
                                ft_mp = hp_fn(xt_mp)
                                if ft_mp is not None and mpmath.isfinite(ft_mp) and ft_mp * y0_mp <= 0:
                                    if _confirm_continuous_bracket_mp(x0_mp, y0_mp, xt_mp, ft_mp, x_mag_mp):
                                        return True
                            # Even-multiplicity root: refine stationary point x_stat via Newton/secant on f'(x) = 0
                            # inside local neighborhood of x0_mp, then verify an EXACT zero at the vertex
                            # (never accept positive shifted vertices like `x^2 + 1e-90` via arbitrary thresholds!).
                            x_cur = x0_mp
                            last_step = x_mag_mp
                            converged_stat = False
                            for _ in range(16):
                                hc = max(mpmath.mpf("1e-14") * max(abs(x_cur), mpmath.mpf(1)), mpmath.mpf("1e-24"))
                                f_c = hp_fn(x_cur)
                                f_p = hp_fn(x_cur + hc)
                                f_m = hp_fn(x_cur - hc)
                                if f_c is None or f_p is None or f_m is None:
                                    break
                                if f_c == 0:
                                    return _domain_ok_mp(x_cur, x_mag_mp)
                                if f_c * y0_mp < 0:
                                    if _confirm_continuous_bracket_mp(x0_mp, y0_mp, x_cur, f_c, x_mag_mp):
                                        return True
                                    break
                                d1 = (f_p - f_m) / (2 * hc)
                                d2 = (f_p - 2 * f_c + f_m) / (hc * hc)
                                if d2 == 0 or not mpmath.isfinite(d2):
                                    break
                                step_s = -d1 / d2
                                if abs(step_s) > mpmath.mpf("1e-3") * x_mag_mp:
                                    break
                                x_cur = x_cur + step_s
                                last_step = abs(step_s)
                                if last_step <= mpmath.mpf("1e-18") * x_mag_mp:
                                    converged_stat = True
                                    break
                            if (converged_stat or last_step <= mpmath.mpf("1e-10") * x_mag_mp) and abs(
                                x_cur - x0_mp
                            ) <= mpmath.mpf("1e-4") * x_mag_mp:
                                if bracket is None or (
                                    a_b - 1e-5 * max(1.0, span_b) <= float(x_cur) <= b_b + 1e-5 * max(1.0, span_b)
                                ):
                                    if not _domain_ok_mp(x_cur, x_mag_mp):
                                        return False
                                    res_stat = eval_with_scale(x_cur, base_dps) if callable(eval_with_scale) else None
                                    f_stat = res_stat[0] if res_stat is not None else hp_fn(x_cur)
                                    stat_term_scale = res_stat[1] if res_stat is not None else abs(f_stat) if f_stat is not None else mpmath.mpf(0)
                                    h_curv = mpmath.mpf("1e-6") * x_mag_mp
                                    f_cp = hp_fn(x_cur + h_curv)
                                    f_cm = hp_fn(x_cur - h_curv)
                                    if (
                                        f_stat is not None
                                        and f_cp is not None
                                        and f_cm is not None
                                        and mpmath.isfinite(f_stat)
                                        and mpmath.isfinite(f_cp)
                                        and mpmath.isfinite(f_cm)
                                    ):
                                        if f_stat == 0:
                                            return True
                                        if f_stat * y0_mp < 0:
                                            return _confirm_continuous_bracket_mp(x0_mp, y0_mp, x_cur, f_stat, x_mag_mp)
                                        dp_c = f_cp - f_stat
                                        dm_c = f_cm - f_stat
                                        # Must be a true symmetric U-shaped vertex AND f_stat must be pure
                                        # rounding noise (<< term_scale at current dps AND shrinks by >= 10^20x
                                        # when refined at dps + 60). Rejects `x^2 + 1e-90` and `(x-pi)^2 + 1e-90`!
                                        if (
                                            dp_c * dm_c > 0
                                            and abs(f_stat) < min(abs(f_cp), abs(f_cm))
                                            and min(abs(dp_c), abs(dm_c)) >= mpmath.mpf("0.2") * max(abs(dp_c), abs(dm_c))
                                        ):
                                            noise_tol = (mpmath.mpf(10) ** (-(base_dps - 12))) * stat_term_scale
                                            if stat_term_scale > 0 and abs(f_stat) <= noise_tol and callable(eval_with_scale):
                                                hi_dps = min(320, base_dps + 64)
                                                with mpmath.workdps(hi_dps):
                                                    xh = +x_cur
                                                    for _ in range(8):
                                                        hh = max(mpmath.mpf("1e-22") * x_mag_mp, mpmath.mpf("1e-30"))
                                                        rc = eval_with_scale(xh, hi_dps)
                                                        rp = eval_with_scale(xh + hh, hi_dps)
                                                        rm = eval_with_scale(xh - hh, hi_dps)
                                                        if rc is None or rp is None or rm is None:
                                                            break
                                                        if rc[0] == 0:
                                                            return True
                                                        d1h = (rp[0] - rm[0]) / (2 * hh)
                                                        d2h = (rp[0] - 2 * rc[0] + rm[0]) / (hh * hh)
                                                        if d2h == 0 or not mpmath.isfinite(d2h):
                                                            break
                                                        st_h = -d1h / d2h
                                                        xh = xh + st_h
                                                        if abs(st_h) <= mpmath.mpf("1e-30") * x_mag_mp:
                                                            break
                                                    r_hi = eval_with_scale(xh, hi_dps)
                                                    if r_hi is not None and (
                                                        r_hi[0] == 0 or abs(r_hi[0]) <= mpmath.mpf("1e-20") * abs(f_stat)
                                                    ):
                                                        return True
                # If high-precision evaluator succeeded and found NO continuous sign change and NO exact zero vertex -> REJECT!
                return False
            # If high-precision evaluator returned None at x0_mp (e.g. pole/NaN/complex/removed point) -> REJECT!
            return False

    # 2. Pure float64 fallback (for user-defined Python callables not convertible to SymPy)
    def _confirm_continuous_bracket_f64(xa: float, fa: float, xb: float, fb: float, x_ref_mag: float) -> bool:
        if not (math.isfinite(xa) and math.isfinite(xb) and math.isfinite(fa) and math.isfinite(fb)):
            return False
        if fa == 0.0 or fb == 0.0:
            return True
        if fa * fb > 0.0:
            return False
        lo_x, hi_x = (xa, xb) if xa < xb else (xb, xa)
        f_lo, f_hi = (fa, fb) if xa < xb else (fb, fa)
        macro_ref = 0.0
        for m_step in (1e-3, 1e-2):
            hm = m_step * x_ref_mag
            for xp in (lo_x + hm, lo_x - hm):
                try:
                    vv = float(f_fn(xp))
                    if math.isfinite(vv):
                        macro_ref = max(macro_ref, abs(vv))
                except Exception:
                    pass
        init_gap = abs(f_hi - f_lo)
        if macro_ref > 0.0 and min(abs(f_lo), abs(f_hi)) > 100.0 * macro_ref:
            return False
        a_c, b_c = lo_x, hi_x
        fa_c, fb_c = f_lo, f_hi
        for _ in range(42):
            mid = 0.5 * (a_c + b_c)
            if mid == a_c or mid == b_c:
                break
            try:
                fm = float(f_fn(mid))
            except Exception:
                return False
            if not math.isfinite(fm):
                return False
            if fm == 0.0:
                return True
            if abs(fm) > 100.0 * max(abs(fa_c), abs(fb_c), macro_ref, 1.0):
                return False
            if fa_c * fm < 0.0:
                b_c, fb_c = mid, fm
            else:
                a_c, fa_c = mid, fm
        fin_gap = abs(fb_c - fa_c)
        fin_min = min(abs(fa_c), abs(fb_c))
        if init_gap > 0.0 and fin_gap > 1e-3 * init_gap and fin_min > 1e-6 * max(macro_ref, 1.0):
            return False
        if macro_ref > 0.0 and fin_min > 1e-5 * macro_ref:
            return False
        return True

    try:
        y0 = float(f_fn(r_sol))
    except Exception:
        return False
    if not math.isfinite(y0):
        return False

    x_mag = max(abs(r_sol), 1.0)
    if y0 == 0.0:
        # Never blindly accept y0 == 0.0 (could be float64 underflow like exp(-1000) or cancellation
        # plateau like `(10^16 + x^2 + 1) - 10^16 == 0.0` across an entire interval around x=0!).
        # Require either a genuine sign change across r_sol OR isolated non-zero growth starting
        # immediately at fine scales (1e-7..1e-5), ruling out flat macroscopic zero plateaus.
        saw_fine_zero_plateau = False
        for frac in (1e-12, 1e-9, 1e-7, 1e-5, 1e-4, 1e-2):
            h_z = frac * x_mag
            xp_z = r_sol + h_z
            xm_z = r_sol - h_z
            if bracket is not None:
                xp_z = min(b_b, xp_z)
                xm_z = max(a_b, xm_z)
                if xp_z <= r_sol or xm_z >= r_sol:
                    continue
            try:
                yp_z = float(f_fn(xp_z))
                ym_z = float(f_fn(xm_z))
            except Exception:
                continue
            if not (math.isfinite(yp_z) and math.isfinite(ym_z)):
                continue
            if yp_z * ym_z < 0.0:
                if _confirm_continuous_bracket_f64(xm_z, ym_z, xp_z, yp_z, x_mag):
                    return True
            if frac in (1e-7, 1e-5) and yp_z == 0.0 and ym_z == 0.0:
                saw_fine_zero_plateau = True
            if yp_z != 0.0 and ym_z != 0.0 and yp_z * ym_z > 0.0 and not saw_fine_zero_plateau:
                # Confirm smooth growth away from r_sol (genuine isolated tangent vertex, not cancellation plateau)
                try:
                    yp2 = float(f_fn(r_sol + 2.0 * h_z))
                    ym2 = float(f_fn(r_sol - 2.0 * h_z))
                    if math.isfinite(yp2) and math.isfinite(ym2) and abs(yp2) > abs(yp_z) and abs(ym2) > abs(ym_z):
                        return True
                except Exception:
                    pass
        return False

    h_s = max(1e-7 * x_mag, 64.0 * eps * x_mag)
    try:
        fp = float(f_fn(r_sol + h_s))
        fm = float(f_fn(r_sol - h_s))
        df = (fp - fm) / (2.0 * h_s)
    except Exception:
        df = 0.0

    if math.isfinite(df) and abs(df) > 0.0:
        dx = -y0 / df
        if abs(dx) <= 1e-5 * x_mag:
            for mult in (1.0, 2.0, 4.0):
                xt = r_sol + mult * dx
                if bracket is not None and (
                    xt < a_b - 1e-5 * max(1.0, span_b) or xt > b_b + 1e-5 * max(1.0, span_b)
                ):
                    continue
                try:
                    ft = float(f_fn(xt))
                    if math.isfinite(ft) and ft * y0 < 0.0:
                        if _confirm_continuous_bracket_f64(r_sol, y0, xt, ft, x_mag):
                            return True
                except Exception:
                    continue
            # Quadratic Newton step contraction check (rejects constant-step asymptotes like exp(-k*x))
            x1 = r_sol + dx
            if bracket is None or (a_b - 1e-5 * max(1.0, span_b) <= x1 <= b_b + 1e-5 * max(1.0, span_b)):
                try:
                    y1 = float(f_fn(x1))
                    if math.isfinite(y1) and abs(y1) <= 0.05 * abs(y0):
                        df1 = (float(f_fn(x1 + h_s)) - float(f_fn(x1 - h_s))) / (2.0 * h_s)
                        if math.isfinite(df1) and abs(df1) > 0.0:
                            dx2 = -y1 / df1
                            if abs(dx2) <= 0.1 * abs(dx):
                                y2 = float(f_fn(x1 + dx2))
                                if math.isfinite(y2) and (y2 * y0 < 0.0 or (y2 != 0.0 and abs(y2) <= 0.05 * abs(y1))):
                                    return True
                except Exception:
                    pass

    # Even-multiplicity tangent root check at fine IEEE-754 ULP neighborhood around local vertex
    if abs(r_sol) > 1e150:
        return False
    rad = 1e-4 * max(abs(r_sol), 1e-12)
    lo_m = max(a_b, r_sol - rad) if bracket is not None else (r_sol - rad)
    hi_m = min(b_b, r_sol + rad) if bracket is not None else (r_sol + rad)
    x_min = r_sol
    best_abs = abs(y0)
    if hi_m > lo_m:
        try:
            opt_m = sp_opt.minimize_scalar(
                lambda xv: abs(float(f_fn(xv))),
                bounds=(lo_m, hi_m),
                method="bounded",
                options={"xatol": max(eps * abs(r_sol), 1e-15), "maxiter": 40},
            )
            xc = float(opt_m.x)
            if math.isfinite(xc):
                yc = float(f_fn(xc))
                if math.isfinite(yc):
                    if yc * y0 < 0.0:
                        return True
                    if abs(yc) < best_abs:
                        x_min = xc
                        best_abs = abs(yc)
        except Exception:
            pass

    ulp_x = eps * max(abs(x_min), 1e-15)
    for k_ulp in (-8.0, -4.0, -2.0, -1.0, 1.0, 2.0, 4.0, 8.0):
        xu = x_min + k_ulp * ulp_x
        if bracket is not None and (xu < a_b or xu > b_b):
            continue
        try:
            yu = float(f_fn(xu))
            if math.isfinite(yu):
                if yu * y0 < 0.0:
                    return True
                if abs(yu) < best_abs:
                    best_abs = abs(yu)
        except Exception:
            continue

    h_fine = max(1024.0 * eps * abs(x_min), 1e-11)
    try:
        yp_f = float(f_fn(x_min + h_fine))
        ym_f = float(f_fn(x_min - h_fine))
        if not (math.isfinite(yp_f) and math.isfinite(ym_f)):
            return False
        if yp_f * y0 < 0.0 or ym_f * y0 < 0.0:
            return True
        curv_fine = max(abs(yp_f) - best_abs, abs(ym_f) - best_abs)
        return bool(curv_fine > 0.0 and best_abs <= 1e-5 * curv_fine)
    except Exception:
        return False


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
    if fa == 0.0:
        r = a_v
    elif fb == 0.0:
        r = b_v
    else:
        if fa * fb > 0.0:
            raise ValueError(
                f"root_brent requires opposite signs at bracket endpoints: f({a_v})={fa:.4g}, f({b_v})={fb:.4g}."
            )
        r = float(sp_opt.brentq(_f, a_v, b_v, xtol=min(xtol, 1e-12), rtol=1e-12, maxiter=200))
    if not verify_real_root_1d(_f, r, bracket=(a_v, b_v)):
        raise ValueError(f"root_brent found no real root in [{a_v:g}, {b_v:g}] (residual={abs(_f(r)):.3g}).")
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
        if y0 == 0.0:
            if verify_real_root_1d(_f, x0, bracket=(a_v, b_v)):
                raw_roots.append(x0)
            continue
        if i == n_s - 1 and y1 == 0.0:
            if verify_real_root_1d(_f, x1, bracket=(a_v, b_v)):
                raw_roots.append(x1)
            continue
        if y0 * y1 < 0.0:
            try:
                r = float(sp_opt.brentq(_f, x0, x1, xtol=min(xtol, 1e-12), rtol=1e-12, maxiter=200))
                if verify_real_root_1d(_f, r, bracket=(x0, x1)):
                    raw_roots.append(r)
            except Exception:
                pass
        elif (
            i > 0
            and math.isfinite(vals[i - 1])
            and vals[i - 1] * y0 > 0.0
            and y0 * y1 > 0.0
            and abs(y0) < abs(vals[i - 1])
            and abs(y0) <= abs(y1)
        ):
            # Probe possible even-multiplicity tangent root (no sign change on either side)
            try:
                lo_t = float(grid[i - 1])
                hi_t = x1
                opt_t = sp_opt.minimize_scalar(
                    lambda xv: abs(_f(xv)),
                    bounds=(lo_t, hi_t),
                    method="bounded",
                    options={"xatol": 1e-12, "maxiter": 60},
                )
                rt = float(opt_t.x)
                if verify_real_root_1d(_f, rt, bracket=(lo_t, hi_t)):
                    raw_roots.append(rt)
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

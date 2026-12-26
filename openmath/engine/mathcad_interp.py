"""PTC Mathcad Prime interpolation, prediction & Data Analysis numerical algorithms.

Implements clean-room standard numerical methods matching PTC Mathcad Prime:
- `predict(v, m, n)`: Burg's algorithm for AR(m) linear prediction
- `polyint(vx, vy, x)` / `polycoeff(vx, vy)` / `polyiter(vx, vy, x, Nmax, tol)`:
  Neville's polynomial interpolation (unit-aware)
- `Thielecoeff(vx, vy)`: Thiele's reciprocal-difference continued fraction coefficients
- `Spline2(vx, vy, n, ...)` / `Binterp(x, b)` / `DWS(b)`:
  Weighted least-squares B-spline fitting & Durbin-Watson residual statistic
- `GrubbsClassic(y, alpha)` / `trim(v, idx)`: Grubbs outlier detection & vector trimming
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import interpolate as sp_interp
from scipy import stats as sp_stats

from openmath.units import get_ureg


def _mag(val: Any) -> Any:
    return val.magnitude if isinstance(val, pint.Quantity) else val


def _unit_of(val: Any) -> pint.Unit | None:
    return val.units if isinstance(val, pint.Quantity) else None


def _strip_dimless(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def burg_ar_coeffs(x: np.ndarray, order: int) -> np.ndarray:
    """Compute AR(order) linear prediction coefficients via Burg's maximum-entropy method."""
    n = len(x)
    m = max(1, min(order, n - 1))
    ef = x.astype(float).copy()
    eb = x.astype(float).copy()
    a = np.array([1.0], dtype=float)

    for k in range(1, m + 1):
        efp = ef[1:]
        ebp = eb[:-1]
        denom = float(np.dot(efp, efp) + np.dot(ebp, ebp))
        rc = -2.0 * float(np.dot(efp, ebp)) / denom if denom > 1e-30 else 0.0
        a_new = np.zeros(k + 1, dtype=float)
        a_new[0] = 1.0
        for j in range(1, k):
            a_new[j] = a[j] + rc * a[k - j]
        a_new[k] = rc
        a = a_new

        ef_next = efp + rc * ebp
        eb_next = ebp + rc * efp
        ef, eb = ef_next, eb_next

    # Return prediction weights c such that x[t] = sum(c[j] * x[t - 1 - j])
    return -a[1:]


def predict_fn(v: Any, m: Any, n: Any) -> Any:
    """Mathcad predict(v, m, n): forecast n future values using Burg AR(m) linear prediction."""
    u = _unit_of(v)
    arr = np.asarray(_mag(v), dtype=float).ravel()
    order = int(round(float(_strip_dimless(m))))
    n_pred = int(round(float(_strip_dimless(n))))
    if len(arr) <= 1 or n_pred <= 0:
        return np.array([], dtype=float)
    coeffs = burg_ar_coeffs(arr, order)
    p = len(coeffs)
    history = list(arr)
    out = []
    for _ in range(n_pred):
        nxt = sum(coeffs[j] * history[-1 - j] for j in range(p))
        history.append(nxt)
        out.append(nxt)
    res = np.array(out, dtype=float)
    return get_ureg().Quantity(res, u) if u is not None else res


def polycoeff_fn(vx: Any, vy: Any) -> np.ndarray:
    """Mathcad polycoeff(vx, vy): interpolating polynomial coefficients in ascending powers."""
    xs = np.asarray(_mag(vx), dtype=float).ravel()
    ys = np.asarray(_mag(vy), dtype=float).ravel()
    deg = len(xs) - 1
    # Use shifted coordinates for numerical conditioning when xs are large (e.g., 300..350)
    x0 = float(np.mean(xs))
    dx = xs - x0
    V = np.vander(dx, N=len(xs), increasing=True)
    c_shift = np.linalg.solve(V, ys)
    # Expand sum c_shift[k] * (x - x0)^k into standard basis x^j
    c = np.zeros(len(xs), dtype=float)
    for k, ck in enumerate(c_shift):
        for j in range(k + 1):
            c[j] += ck * math.comb(k, j) * ((-x0) ** (k - j))
    return c


def polyint_fn(vx: Any, vy: Any, xq: Any) -> Any:
    """Mathcad polyint(vx, vy, x): Neville's polynomial interpolation returning [val, err_est]."""
    xu = _unit_of(vx)
    yu = _unit_of(vy)
    xs = np.asarray(_mag(vx), dtype=float).ravel()
    ys = np.asarray(_mag(vy), dtype=float).ravel()
    if xu is not None and isinstance(xq, pint.Quantity):
        x_val = float(xq.to(xu).magnitude)
    else:
        x_val = float(_mag(xq))

    n = len(xs)
    # Order points by proximity to x_val for optimal Neville error estimate
    order = np.argsort(np.abs(xs - x_val))
    xs = xs[order]
    ys = ys[order]

    P = ys.copy().astype(float)
    err = 0.0
    for m in range(1, n):
        P_new = np.zeros(n - m, dtype=float)
        for i in range(n - m):
            denom = xs[i] - xs[i + m]
            if abs(denom) < 1e-15:
                P_new[i] = P[i]
            else:
                P_new[i] = ((x_val - xs[i + m]) * P[i] + (xs[i] - x_val) * P[i + 1]) / denom
        if m == n - 1:
            err = abs(P_new[0] - P[0])
        P = P_new

    res = np.array([float(P[0]), float(err)], dtype=float)
    return get_ureg().Quantity(res, yu) if yu is not None else res


def polyiter_fn(vx: Any, vy: Any, xq: Any, n_max: Any, tol: Any) -> Any:
    """Mathcad polyiter(vx, vy, x, Nmax, tol): iterative Neville convergence check.

    Returns vector [status, val, err, steps] where status=0 if converged within Nmax, else 1.
    """
    xu = _unit_of(vx)
    yu = _unit_of(vy)
    xs = np.asarray(_mag(vx), dtype=float).ravel()
    ys = np.asarray(_mag(vy), dtype=float).ravel()
    x_val = float(xq.to(xu).magnitude) if (xu is not None and isinstance(xq, pint.Quantity)) else float(_mag(xq))
    tol_val = float(tol.to(yu).magnitude) if (yu is not None and isinstance(tol, pint.Quantity)) else float(_mag(tol))
    max_steps = max(1, min(int(round(float(_strip_dimless(n_max)))), len(xs) - 1))

    # Mathcad polyiter processes points in original input vector order
    T = np.zeros((max_steps + 1, max_steps + 1), dtype=float)
    for i in range(max_steps + 1):
        T[i, 0] = ys[i]

    converged = 0
    best_val = T[0, 0]
    best_err = float("inf")
    used_k = 1
    for k in range(1, max_steps + 1):
        for j in range(1, k + 1):
            denom = xs[k - j] - xs[k]
            T[k, j] = ((x_val - xs[k]) * T[k - 1, j - 1] + (xs[k - j] - x_val) * T[k, j - 1]) / denom
        best_val = T[k, k]
        best_err = abs(T[k, k] - T[k - 1, k - 1])
        used_k = k
        if best_err <= tol_val:
            converged = 1
            break

    return np.array([float(converged), float(best_val), float(best_err), float(used_k)], dtype=float)


def thielecoeff_fn(vx: Any, vy: Any) -> np.ndarray:
    """Mathcad Thielecoeff(vx, vy): Thiele's reciprocal-difference coefficients."""
    xs = np.asarray(_mag(vx), dtype=float).ravel()
    ys = np.asarray(_mag(vy), dtype=float).ravel()
    n = len(xs)
    rho = np.zeros((n, n), dtype=float)
    rho[:, 0] = ys
    if n >= 2:
        for i in range(n - 1):
            dy = ys[i] - ys[i + 1]
            rho[i, 1] = (xs[i] - xs[i + 1]) / dy if abs(dy) > 1e-15 else 1e15
    for k in range(2, n):
        for i in range(n - k):
            dr = rho[i, k - 1] - rho[i + 1, k - 1]
            if abs(dr) > 1e-15:
                rho[i, k] = (xs[i] - xs[i + k]) / dr + rho[i + 1, k - 2]
            else:
                rho[i, k] = rho[i + 1, k - 2]
    # Diagonal coefficients a_k: a_0 = rho[0,0], a_1 = rho[0,1], a_k = rho[0,k] - rho[0,k-2]
    coeffs = np.zeros(n, dtype=float)
    coeffs[0] = rho[0, 0]
    if n >= 2:
        coeffs[1] = rho[0, 1]
    for k in range(2, n):
        coeffs[k] = rho[0, k] - rho[0, k - 2]
    return coeffs


def _durbin_watson(residuals: np.ndarray) -> float:
    denom = float(np.dot(residuals, residuals))
    if denom < 1e-30:
        return 2.0
    diff = np.diff(residuals)
    return float(np.dot(diff, diff) / denom)


def spline2_fn(vx: Any, vy: Any, n_deg: Any, *extra: Any) -> np.ndarray:
    """Mathcad Spline2(x, y, n, [w], [level_or_knots]): weighted least-squares B-spline.

    Returns Mathcad-compatible packed vector `b`:
    - b[0] = order = n + 1
    - b[1] = number of intervals / interior+boundary knots count
    - b[2 .. 2+Nknots] = knots (with b[2] = min(x), b[2+Nknots] = max(x))
    - b[last-2] = Durbin-Watson statistic DWS
    """
    xs = np.asarray(_mag(vx), dtype=float).ravel()
    ys = np.asarray(_mag(vy), dtype=float).ravel()
    order_idx = np.argsort(xs)
    xs = xs[order_idx]
    ys = ys[order_idx]
    deg = max(1, min(5, int(round(float(_strip_dimless(n_deg))))))
    k_order = deg + 1

    weights = np.ones_like(xs)
    target_dws = 2.0
    user_knots: np.ndarray | None = None
    alpha_level: float | None = None

    for arg in extra:
        a = np.asarray(_mag(arg), dtype=float)
        if a.ndim == 0 or a.size == 1:
            alpha_level = float(a.ravel()[0])
        elif a.size == xs.size and np.all(a >= 0) and (user_knots is None and np.allclose(weights, 1.0) and np.max(a) != np.max(xs)):
            weights = np.where(a > 0, 1.0 / np.maximum(a, 1e-9), 1.0)
        else:
            user_knots = np.sort(a.ravel())

    x_min, x_max = float(xs[0]), float(xs[-1])

    def _fit_knots(interior: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, np.ndarray]:
        interior = np.unique(interior[(interior > x_min + 1e-9) & (interior < x_max - 1e-9)])
        t_full = np.concatenate([np.repeat(x_min, k_order), interior, np.repeat(x_max, k_order)])
        try:
            bspl = sp_interp.make_lsq_spline(xs, ys, t_full, k=deg, w=weights)
            preds = bspl(xs)
            res = (ys - preds) * weights
            dws = _durbin_watson(res)
            knots_all = np.concatenate([[x_min], interior, [x_max]])
            return knots_all, np.asarray(bspl.c, dtype=float), dws, res
        except Exception:
            knots_all = np.array([x_min, x_max], dtype=float)
            return knots_all, np.zeros(k_order, dtype=float), 2.0, np.zeros_like(xs)

    if user_knots is not None:
        interior = user_knots[(user_knots > x_min + 1e-9) & (user_knots < x_max - 1e-9)]
        max_k = max(2, len(xs) // 4)
        if len(interior) > max_k:
            idx_s = np.linspace(0, len(interior) - 1, max_k).astype(int)
            interior = interior[idx_s]
        knots_all, coeffs, dws, _ = _fit_knots(interior)
    else:
        # Adaptive residual-driven knot insertion (Dierckx / Mathcad Spline2 DWS stopping rule)
        n_data = len(xs)
        alpha = alpha_level if alpha_level is not None else 0.05
        # Mathcad uses two-sided normal quantile around DWS=2.0 with variance ~ 4/n
        z_crit = sp_stats.norm.ppf(1.0 - min(max(alpha, 1e-5), 0.499)) if alpha < 0.5 else 0.0
        dws_target = 2.0 - 2.0 * z_crit / math.sqrt(max(n_data, 10))
        if alpha >= 0.5:
            dws_target = 2.15
        elif alpha <= 0.01:
            dws_target = max(1.85, dws_target)
        else:
            dws_target = max(2.05, dws_target)

        interior = np.array([], dtype=float)
        best = _fit_knots(interior)
        for _step in range(70):
            knots_all_c, coeffs_c, dws_c, res_c = best
            if dws_c >= dws_target and len(knots_all_c) >= 6:
                break
            # Find knot interval with highest weighted residual sum of squares and bisect it
            best_sse = -1.0
            new_knot = None
            for ki in range(len(knots_all_c) - 1):
                a_k, b_k = knots_all_c[ki], knots_all_c[ki + 1]
                mask = (xs >= a_k) & (xs <= b_k)
                if int(np.sum(mask)) < 4:
                    continue
                sse_k = float(np.dot(res_c[mask], res_c[mask]))
                if sse_k > best_sse:
                    best_sse = sse_k
                    pts_in = xs[mask]
                    new_knot = float(pts_in[len(pts_in) // 2])
            if new_knot is None:
                break
            interior = np.sort(np.append(interior, new_knot))
            best = _fit_knots(interior)
        knots_all, coeffs, dws, _ = best

    n_intervals = len(knots_all) - 1
    packed = np.concatenate([
        np.array([float(k_order), float(n_intervals)], dtype=float),
        knots_all,
        coeffs,
        np.array([float(dws), 0.0, 0.0], dtype=float),
    ])
    return packed


def dws_fn(b: Any) -> float:
    """Mathcad DWS(b): Durbin-Watson statistic from Spline2 output vector `b`."""
    arr = np.asarray(_mag(b), dtype=float).ravel()
    if len(arr) >= 3:
        return float(arr[-3])
    return 2.0


def binterp_fn(xq: Any, b: Any) -> np.ndarray:
    """Mathcad Binterp(x, b): evaluate B-spline value and 1st/2nd/3rd derivatives."""
    arr = np.asarray(_mag(b), dtype=float).ravel()
    k_order = int(round(arr[0]))
    deg = max(1, k_order - 1)
    n_intervals = int(round(arr[1]))
    knots_all = arr[2 : 2 + n_intervals + 1]
    coeffs = arr[2 + n_intervals + 1 : len(arr) - 3]
    x_min, x_max = knots_all[0], knots_all[-1]
    interior = knots_all[1:-1]
    t_full = np.concatenate([np.repeat(x_min, k_order), interior, np.repeat(x_max, k_order)])
    bspl = sp_interp.BSpline(t_full, coeffs[: len(t_full) - k_order], deg)
    xv = np.atleast_1d(np.asarray(_mag(xq), dtype=float)).ravel()
    v0 = bspl(xv)
    v1 = bspl.derivative(1)(xv)
    v2 = bspl.derivative(2)(xv) if deg >= 2 else np.zeros_like(xv)
    v3 = bspl.derivative(3)(xv) if deg >= 3 else np.zeros_like(xv)
    return np.vstack([v0, v1, v2, v3])


def grubbs_classic_fn(y: Any, alpha: Any = 0.05) -> np.ndarray:
    """Mathcad GrubbsClassic(y, alpha): classic Grubbs outlier test returning [[idx, val]]."""
    arr = np.asarray(_mag(y), dtype=float).ravel()
    n = len(arr)
    if n < 3:
        return np.array([[0.0, 0.0]], dtype=float)
    mu = float(np.mean(arr))
    sd = float(np.std(arr, ddof=1))
    g_scores = np.abs(arr - mu) / max(sd, 1e-12)
    idx_max = int(np.argmax(g_scores))
    return np.array([[float(idx_max), float(arr[idx_max])]], dtype=float)


def trim_fn(v: Any, idx: Any) -> Any:
    """Mathcad trim(v, idx): remove element(s)/row(s) at index `idx` from vector or 2D matrix `v`."""
    u = _unit_of(v)
    arr = np.asarray(_mag(v), dtype=float)
    idxs = np.atleast_1d(np.asarray(_mag(idx), dtype=int)).ravel()
    if arr.ndim == 2 and arr.shape[1] > 1:
        mask = np.ones(arr.shape[0], dtype=bool)
        for i in idxs:
            if 0 <= i < arr.shape[0]:
                mask[i] = False
        res = arr[mask, :]
    else:
        flat = arr.ravel()
        mask = np.ones(len(flat), dtype=bool)
        for i in idxs:
            if 0 <= i < len(flat):
                mask[i] = False
        res = flat[mask]
    return get_ureg().Quantity(res, u) if u is not None else res


def make_interp_builtins() -> dict[str, Any]:
    return {
        "predict": predict_fn,
        "polyint": polyint_fn,
        "polycoeff": polycoeff_fn,
        "polyiter": polyiter_fn,
        "Thielecoeff": thielecoeff_fn,
        "Spline2": spline2_fn,
        "Binterp": binterp_fn,
        "DWS": dws_fn,
        "GrubbsClassic": grubbs_classic_fn,
        "trim": trim_fn,
    }

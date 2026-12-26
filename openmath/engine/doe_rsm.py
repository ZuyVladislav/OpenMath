"""Design of Experiments (DoE), Response Surface Methodology (RSM),
and Global Sensitivity Analysis (Sobol' indices S1 / ST via Saltelli-Jansen).

Built strictly on NumPy and SciPy (`scipy.stats.qmc`, BSD-3) with zero GPL
and zero extra dependencies.

Functions:
- `doe_full_factorial(bounds, levels=2)` — 2^k, 3^k, or mixed-level full factorial design matrix.
- `doe_latin_hypercube(bounds, n_samples, seed=42)` — stratified Latin Hypercube Sampling (LHS).
- `rsm_fit_quadratic(X, y)` — fit full 2nd-order response surface polynomial with R2, RMSE,
  coefficients, and stationary point analysis.
- `rsm_predict(model, x_new)` — evaluate fitted quadratic RSM at a single point or matrix of points.
- `sobol_indices(func, bounds, n_samples=256, seed=42)` — first-order (S1) and total-effect (ST)
  Sobol' global sensitivity indices using Saltelli (2010) and Jansen (1999) estimators.
"""

from __future__ import annotations

import inspect
import itertools
import math
from typing import Any, Callable

import numpy as np
import pint
from scipy.stats import qmc


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    if isinstance(val, np.ndarray) and val.size == 1:
        return float(val.ravel()[0])
    return float(val)


def _parse_bounds(bounds: Any) -> tuple[np.ndarray, np.ndarray]:
    arr = np.asarray(bounds.magnitude if isinstance(bounds, pint.Quantity) else bounds, dtype=object)
    if arr.ndim == 1 and arr.size == 2:
        arr = arr.reshape(1, 2)
    if arr.ndim != 2 or arr.shape[1] != 2 or arr.shape[0] == 0:
        raise ValueError("bounds must be a (k, 2) list/matrix of [low, high] pairs.")
    lo = np.array([_as_float(row[0]) for row in arr], dtype=float)
    hi = np.array([_as_float(row[1]) for row in arr], dtype=float)
    if np.any(hi <= lo):
        raise ValueError("Each factor bound must satisfy low < high.")
    return lo, hi


def _as_2d_float(val: Any, name: str) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=object)
    if arr.ndim == 1:
        arr = arr.reshape(-1, 1)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError(f"{name} must be a non-empty 2D matrix.")
    flat = [_as_float(v) for v in arr.ravel()]
    return np.asarray(flat, dtype=float).reshape(arr.shape)


def _as_1d_float(val: Any, name: str) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=object).ravel()
    if arr.size == 0:
        raise ValueError(f"{name} must be non-empty.")
    return np.asarray([_as_float(v) for v in arr], dtype=float)


def _build_quad_design(X: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """Construct full quadratic design matrix [1, x_i, x_i^2, x_i*x_j (i<j)]."""
    n_samples, k = X.shape
    cols: list[np.ndarray] = [np.ones(n_samples, dtype=float)]
    names: list[str] = ["1"]
    for i in range(k):
        cols.append(X[:, i])
        names.append(f"x{i}")
    for i in range(k):
        cols.append(X[:, i] ** 2)
        names.append(f"x{i}^2")
    for i in range(k):
        for j in range(i + 1, k):
            cols.append(X[:, i] * X[:, j])
            names.append(f"x{i}*x{j}")
    return np.column_stack(cols), names


def doe_full_factorial(bounds: Any, levels: Any = 2) -> np.ndarray:
    """Generate a full factorial design matrix (2^k, 3^k, or per-factor levels)."""
    lo, hi = _parse_bounds(bounds)
    k = lo.size
    if isinstance(levels, (list, tuple, np.ndarray)) and not isinstance(levels, pint.Quantity):
        lev_list = [int(round(_as_float(v))) for v in np.asarray(levels, dtype=object).ravel()]
        if len(lev_list) != k:
            raise ValueError(f"levels length ({len(lev_list)}) must match number of factors ({k}).")
    else:
        lev_i = int(round(_as_float(levels)))
        lev_list = [lev_i] * k

    if any(lv < 2 for lv in lev_list):
        raise ValueError("Each factor in doe_full_factorial must have at least 2 levels.")

    total_runs = 1
    for lv in lev_list:
        total_runs *= lv
        if total_runs > 100_000:
            raise ValueError("doe_full_factorial exceeds 100,000 design points; use doe_latin_hypercube.")

    grids = [np.linspace(float(lo[i]), float(hi[i]), lev_list[i]) for i in range(k)]
    rows = list(itertools.product(*grids))
    return np.asarray(rows, dtype=float)


def doe_latin_hypercube(bounds: Any, n_samples: Any, seed: Any = 42) -> np.ndarray:
    """Generate a stratified Latin Hypercube Sampling (LHS) design matrix in `bounds`."""
    lo, hi = _parse_bounds(bounds)
    k = lo.size
    n_i = int(round(_as_float(n_samples)))
    if n_i < 2 or n_i > 100_000:
        raise ValueError("n_samples must be between 2 and 100,000.")
    seed_i = int(round(_as_float(seed)))
    rng = np.random.default_rng(seed_i)
    try:
        sampler = qmc.LatinHypercube(d=k, rng=rng)
    except TypeError:
        sampler = qmc.LatinHypercube(d=k, seed=seed_i)
    unit_pts = sampler.random(n=n_i)
    return qmc.scale(unit_pts, lo, hi)


def rsm_fit_quadratic(X: Any, y: Any) -> dict[str, Any]:
    """Fit a full 2nd-order Response Surface Model (RSM) via ordinary least squares.

    Model form: ``y_hat(x) = b0 + b^T x + x^T B x``.
    Returns dict with `R2`, `R2_adj`, `rmse`, `coeffs`, `term_names`, `b0`,
    `linear`, `quadratic_matrix`, `stationary_point`, `stationary_value`, and `stationary_type`.
    """
    X_arr = _as_2d_float(X, "X")
    y_arr = _as_1d_float(y, "y")
    n_samples, k = X_arr.shape
    if y_arr.size != n_samples:
        raise ValueError(f"X rows ({n_samples}) and y length ({y_arr.size}) must match.")

    # Standardize inputs to [-1, 1] for numerical stability, then map coefficients back
    x_center = 0.5 * (np.min(X_arr, axis=0) + np.max(X_arr, axis=0))
    x_half = 0.5 * (np.max(X_arr, axis=0) - np.min(X_arr, axis=0))
    x_half = np.where(x_half > 1e-12, x_half, 1.0)
    Z = (X_arr - x_center) / x_half

    Phi_z, term_names = _build_quad_design(Z)
    p = Phi_z.shape[1]
    if n_samples < p:
        raise ValueError(f"rsm_fit_quadratic requires at least {p} samples for {k} factors (got {n_samples}).")

    beta_z, *_ = np.linalg.lstsq(Phi_z, y_arr, rcond=None)
    y_hat = Phi_z @ beta_z
    residuals = y_arr - y_hat
    ss_res = float(np.sum(residuals ** 2))
    ss_tot = float(np.sum((y_arr - float(np.mean(y_arr))) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-15 else 1.0
    r2_adj = 1.0 - (1.0 - r2) * (n_samples - 1) / max(n_samples - p, 1) if n_samples > p else r2
    rmse = float(math.sqrt(ss_res / n_samples))

    # Extract standardized canonical form: y = c0 + g^T z + z^T H z
    c0_z = float(beta_z[0])
    g_z = beta_z[1 : 1 + k].astype(float)
    H_z = np.zeros((k, k), dtype=float)
    for i in range(k):
        H_z[i, i] = float(beta_z[1 + k + i])
    idx = 1 + 2 * k
    for i in range(k):
        for j in range(i + 1, k):
            val = 0.5 * float(beta_z[idx])
            H_z[i, j] = val
            H_z[j, i] = val
            idx += 1

    # Convert back to original coordinates x = x_center + diag(x_half) * z
    # z = D_inv (x - c), where D_inv = diag(1 / x_half)
    inv_s = 1.0 / x_half
    B_orig = (inv_s[:, None] * H_z) * inv_s[None, :]
    b_orig = inv_s * g_z - 2.0 * (B_orig @ x_center)
    b0_orig = float(c0_z - float(np.dot(g_z, x_center * inv_s)) + float(x_center @ B_orig @ x_center))

    # Reconstruct ordered flat coefficient vector matching term_names in original x
    coeffs_orig: list[float] = [b0_orig]
    coeffs_orig.extend(float(v) for v in b_orig)
    coeffs_orig.extend(float(B_orig[i, i]) for i in range(k))
    for i in range(k):
        for j in range(i + 1, k):
            coeffs_orig.append(float(2.0 * B_orig[i, j]))

    # Stationary point: grad(y) = b_orig + 2 * B_orig * x* = 0
    stationary_point: list[float] | None = None
    stationary_value: float | None = None
    stationary_type = "degenerate"
    hess = 2.0 * B_orig
    try:
        eigvals = np.linalg.eigvalsh(hess)
        if float(np.min(np.abs(eigvals))) > 1e-10 * max(1.0, float(np.max(np.abs(eigvals)))):
            x_star = np.linalg.solve(hess, -b_orig)
            stationary_point = [float(v) for v in x_star]
            stationary_value = float(b0_orig + float(np.dot(b_orig, x_star)) + float(x_star @ B_orig @ x_star))
            if np.all(eigvals > 0.0):
                stationary_type = "minimum"
            elif np.all(eigvals < 0.0):
                stationary_type = "maximum"
            else:
                stationary_type = "saddle"
    except np.linalg.LinAlgError:
        stationary_point = None

    return {
        "kind": "rsm_quadratic_model",
        "n_factors": k,
        "n_samples": n_samples,
        "R2": float(r2),
        "R2_adj": float(r2_adj),
        "rmse": float(rmse),
        "term_names": term_names,
        "coeffs": coeffs_orig,
        "b0": b0_orig,
        "linear": [float(v) for v in b_orig],
        "quadratic_matrix": B_orig.tolist(),
        "stationary_point": stationary_point,
        "stationary_value": stationary_value,
        "stationary_type": stationary_type,
    }


def rsm_predict(model: Any, x_new: Any) -> Any:
    """Evaluate a fitted quadratic RSM model at a single point or `(m, k)` matrix of points."""
    if not isinstance(model, dict) or model.get("kind") != "rsm_quadratic_model":
        raise TypeError("rsm_predict expects a model dict returned by rsm_fit_quadratic(...).")
    k = int(model["n_factors"])
    b0 = float(model["b0"])
    b_lin = np.asarray(model["linear"], dtype=float)
    B_mat = np.asarray(model["quadratic_matrix"], dtype=float)

    raw = x_new.magnitude if isinstance(x_new, pint.Quantity) else x_new
    arr = np.asarray(raw, dtype=object)
    if arr.ndim == 0:
        if k != 1:
            raise ValueError(f"Expected {k} coordinates for rsm_predict, got scalar.")
        xv = np.array([_as_float(arr)], dtype=float)
        return float(b0 + float(np.dot(b_lin, xv)) + float(xv @ B_mat @ xv))
    if arr.ndim == 1:
        xv = np.asarray([_as_float(v) for v in arr], dtype=float)
        if xv.size == k:
            return float(b0 + float(np.dot(b_lin, xv)) + float(xv @ B_mat @ xv))
        if k == 1:
            return b0 + b_lin[0] * xv + B_mat[0, 0] * (xv ** 2)
        raise ValueError(f"Point dimension {xv.size} does not match model n_factors={k}.")
    if arr.ndim == 2:
        pts = np.asarray([_as_float(v) for v in arr.ravel()], dtype=float).reshape(arr.shape)
        if pts.shape[1] != k:
            raise ValueError(f"Input matrix columns ({pts.shape[1]}) must match model n_factors={k}.")
        quad = np.einsum("mi,ij,mj->m", pts, B_mat, pts)
        return b0 + pts @ b_lin + quad
    raise ValueError("x_new must be a 1D point or 2D matrix of points.")


def sobol_indices(
    func: Callable[..., Any],
    bounds: Any,
    n_samples: Any = 256,
    seed: Any = 42,
) -> dict[str, Any]:
    """Compute first-order (S1) and total-effect (ST) Sobol' global sensitivity indices.

    Uses quasi-random scrambled Sobol' sequences (`scipy.stats.qmc.Sobol`) with
    Saltelli (2010) estimator for S1 and Jansen (1999) estimator for ST.
    """
    if not callable(func):
        raise TypeError("sobol_indices expects a callable func(x1, ..., xk) or func(x_vec).")
    lo, hi = _parse_bounds(bounds)
    k = lo.size
    n_req = int(round(_as_float(n_samples)))
    if n_req < 16 or n_req > 65536:
        raise ValueError("n_samples for sobol_indices must be between 16 and 65536.")
    seed_i = int(round(_as_float(seed)))

    # Detect whether func takes unpacked args or a single vector arg
    mode = "unpacked"
    try:
        sig = inspect.signature(func)
        params = [
            p
            for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        if not has_varargs and len(params) == 1 and k > 1:
            mode = "vector"
    except (TypeError, ValueError):
        mode = "unpacked"

    def _eval_batch(M: np.ndarray) -> np.ndarray:
        out = np.empty(M.shape[0], dtype=float)
        for r_i in range(M.shape[0]):
            row = M[r_i]
            if mode == "vector":
                val = func(row)
            else:
                try:
                    val = func(*[float(v) for v in row])
                except TypeError:
                    val = func(row)
            out[r_i] = _as_float(val)
        return out

    # Use scrambled Sobol sequence of dimension 2*k split into A (0..k-1) and B (k..2k-1).
    # Round up to next power of 2 for balanced Sobol' net properties when <= 65536.
    m_pow = int(math.ceil(math.log2(n_req)))
    n_eff = 1 << m_pow
    rng = np.random.default_rng(seed_i)
    try:
        sampler = qmc.Sobol(d=2 * k, scramble=True, rng=rng)
    except TypeError:
        sampler = qmc.Sobol(d=2 * k, scramble=True, seed=seed_i)
    U = sampler.random_base2(m=m_pow)
    A = qmc.scale(U[:, :k], lo, hi)
    B = qmc.scale(U[:, k:], lo, hi)

    y_A = _eval_batch(A)
    y_B = _eval_batch(B)
    y_all = np.concatenate([y_A, y_B])
    mean_y = float(np.mean(y_all))
    var_y = float(np.var(y_all, ddof=0))

    if var_y <= 1e-18:
        return {
            "kind": "sobol_indices_result",
            "S1": [0.0] * k,
            "ST": [0.0] * k,
            "n_factors": k,
            "n_samples": n_eff,
            "n_evals": n_eff * (k + 2),
            "mean": mean_y,
            "variance": var_y,
        }

    s1_list: list[float] = []
    st_list: list[float] = []
    for i in range(k):
        AB_i = A.copy()
        AB_i[:, i] = B[:, i]
        y_AB_i = _eval_batch(AB_i)
        # Saltelli (2010) first-order estimator: (1/N) * sum(y_B * (y_AB_i - y_A)) / Var(Y)
        s1_val = float(np.mean(y_B * (y_AB_i - y_A)) / var_y)
        # Jansen (1999) total-effect estimator: (1/(2N)) * sum((y_A - y_AB_i)^2) / Var(Y)
        st_val = float(0.5 * np.mean((y_A - y_AB_i) ** 2) / var_y)
        s1_list.append(s1_val)
        st_list.append(st_val)

    return {
        "kind": "sobol_indices_result",
        "S1": s1_list,
        "ST": st_list,
        "n_factors": k,
        "n_samples": n_eff,
        "n_evals": n_eff * (k + 2),
        "mean": mean_y,
        "variance": var_y,
    }


def make_doe_rsm_builtins() -> dict[str, Any]:
    """Return DoE, RSM, and Sobol' global sensitivity built-ins."""
    return {
        "doe_full_factorial": doe_full_factorial,
        "doe_latin_hypercube": doe_latin_hypercube,
        "rsm_fit_quadratic": rsm_fit_quadratic,
        "rsm_predict": rsm_predict,
        "sobol_indices": sobol_indices,
    }

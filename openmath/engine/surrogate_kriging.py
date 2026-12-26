"""Surrogate Modeling (Ordinary Kriging / Gaussian Process Regression with RBF kernel)
and Bayesian Optimization acquisition (Expected Improvement, EI).

Built strictly on NumPy and SciPy (`scipy.linalg.cho_factor`, `cho_solve`,
`solve_triangular`, `scipy.stats.norm`, BSD-3) with zero GPL and zero extra dependencies.

Functions:
- `kriging_fit(X, y, length_scale=1.0, noise=1e-6)`
  — fit an RBF Gaussian Process / Ordinary Kriging surrogate via Cholesky factorization.
- `kriging_predict(model, X_new)`
  — predict posterior `mean` and uncertainty `std` at single or multiple candidate points.
- `bayesian_next_point(model, X_candidates, mode="min", xi=0.01)`
  — select the optimal next sample from `X_candidates` maximizing Expected Improvement (EI).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pint
from scipy import linalg as sp_linalg
from scipy import stats as sp_stats


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    if isinstance(val, np.ndarray) and val.size == 1:
        return float(val.ravel()[0])
    return float(val)


def _as_2d_float(val: Any, name: str, expected_cols: int | None = None) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=object)
    if arr.ndim == 0:
        arr = arr.reshape(1, 1)
    elif arr.ndim == 1:
        if expected_cols is not None and expected_cols > 1 and arr.size == expected_cols:
            arr = arr.reshape(1, expected_cols)
        else:
            arr = arr.reshape(-1, 1)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError(f"{name} must be a non-empty 1D/2D array.")
    flat = [_as_float(v) for v in arr.ravel()]
    out = np.asarray(flat, dtype=float).reshape(arr.shape)
    if expected_cols is not None and out.shape[1] != expected_cols:
        raise ValueError(f"{name} must have {expected_cols} columns (got {out.shape[1]}).")
    return out


def _as_1d_float(val: Any, name: str) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=object).ravel()
    if arr.size == 0:
        raise ValueError(f"{name} must be non-empty.")
    return np.asarray([_as_float(v) for v in arr], dtype=float)


def _rbf_kernel(X1: np.ndarray, X2: np.ndarray, ell: np.ndarray, sigma_f2: float) -> np.ndarray:
    """Compute anisotropic or isotropic RBF kernel matrix sigma_f2 * exp(-0.5 * ||(x1-x2)/ell||^2)."""
    Z1 = X1 / ell[None, :]
    Z2 = X2 / ell[None, :]
    diff = Z1[:, None, :] - Z2[None, :, :]
    sq_dist = np.sum(diff * diff, axis=2)
    return sigma_f2 * np.exp(-0.5 * sq_dist)


def kriging_fit(
    X: Any,
    y: Any,
    length_scale: Any = 1.0,
    noise: Any = 1e-6,
) -> dict[str, Any]:
    """Fit an Ordinary Kriging / Gaussian Process surrogate with RBF kernel."""
    X_arr = _as_2d_float(X, "X")
    y_arr = _as_1d_float(y, "y")
    n_samples, n_features = X_arr.shape
    if y_arr.size != n_samples:
        raise ValueError(f"X rows ({n_samples}) must match y length ({y_arr.size}).")
    if n_samples < 2:
        raise ValueError("kriging_fit requires at least 2 training samples.")

    if isinstance(length_scale, (list, tuple, np.ndarray)) and not isinstance(length_scale, pint.Quantity):
        ell = _as_1d_float(length_scale, "length_scale")
        if ell.size == 1:
            ell = np.full(n_features, float(ell[0]), dtype=float)
        elif ell.size != n_features:
            raise ValueError(f"length_scale length ({ell.size}) must match X columns ({n_features}).")
    else:
        ell = np.full(n_features, _as_float(length_scale), dtype=float)
    if np.any(ell <= 0.0):
        raise ValueError("length_scale must be strictly positive.")

    noise_f = max(_as_float(noise), 1e-12)
    y_mean = float(np.mean(y_arr))
    y_centered = y_arr - y_mean
    sigma_f2 = float(np.var(y_centered, ddof=0))
    if sigma_f2 <= 1e-12:
        sigma_f2 = 1.0

    K_base = _rbf_kernel(X_arr, X_arr, ell, sigma_f2)
    nugget = noise_f * max(sigma_f2, 1.0)
    L_chol = None
    jitter = nugget
    for _ in range(8):
        try:
            K_reg = K_base + jitter * np.eye(n_samples, dtype=float)
            c, lower = sp_linalg.cho_factor(K_reg, lower=True, check_finite=False)
            L_chol = np.tril(c)
            alpha = sp_linalg.cho_solve((c, lower), y_centered, check_finite=False)
            break
        except np.linalg.LinAlgError:
            jitter = max(jitter * 10.0, 1e-9)
    if L_chol is None:
        raise ValueError("kriging_fit failed: covariance matrix is not positive definite.")

    return {
        "kind": "kriging_model",
        "n_samples": n_samples,
        "n_features": n_features,
        "X": X_arr.tolist(),
        "y": y_arr.tolist(),
        "y_mean": y_mean,
        "y_min": float(np.min(y_arr)),
        "y_max": float(np.max(y_arr)),
        "sigma_f2": sigma_f2,
        "length_scale": ell.tolist(),
        "noise": noise_f,
        "L_chol": L_chol.tolist(),
        "alpha": alpha.tolist(),
    }


def kriging_predict(model: Any, X_new: Any) -> dict[str, Any]:
    """Predict posterior mean and standard deviation using a fitted `kriging_fit` model."""
    if not isinstance(model, dict) or model.get("kind") != "kriging_model":
        raise TypeError("kriging_predict expects a model dict returned by kriging_fit(...).")

    n_features = int(model["n_features"])
    X_train = np.asarray(model["X"], dtype=float)
    ell = np.asarray(model["length_scale"], dtype=float)
    sigma_f2 = float(model["sigma_f2"])
    y_mean = float(model["y_mean"])
    L_chol = np.asarray(model["L_chol"], dtype=float)
    alpha = np.asarray(model["alpha"], dtype=float)

    X_q = _as_2d_float(X_new, "X_new", expected_cols=n_features)
    K_star = _rbf_kernel(X_q, X_train, ell, sigma_f2)

    mean_pred = y_mean + K_star @ alpha
    v = sp_linalg.solve_triangular(L_chol, K_star.T, lower=True, check_finite=False)
    var_pred = np.maximum(0.0, sigma_f2 - np.sum(v * v, axis=0))
    std_pred = np.sqrt(var_pred)

    return {
        "kind": "kriging_prediction",
        "mean": [float(m) for m in mean_pred],
        "std": [float(s) for s in std_pred],
    }


def bayesian_next_point(
    model: Any,
    X_candidates: Any,
    mode: Any = "min",
    xi: Any = 0.01,
) -> dict[str, Any]:
    """Select the next evaluation point maximizing Expected Improvement (EI)."""
    if not isinstance(model, dict) or model.get("kind") != "kriging_model":
        raise TypeError("bayesian_next_point expects a model dict returned by kriging_fit(...).")

    mode_s = str(mode or "min").strip().lower()
    if mode_s not in ("min", "max"):
        raise ValueError("mode must be 'min' or 'max'.")
    xi_f = _as_float(xi)

    n_features = int(model["n_features"])
    X_cand = _as_2d_float(X_candidates, "X_candidates", expected_cols=n_features)
    pred = kriging_predict(model, X_cand)
    mu = np.asarray(pred["mean"], dtype=float)
    sigma = np.asarray(pred["std"], dtype=float)

    if mode_s == "min":
        y_best = float(model["y_min"])
        imp = y_best - mu - xi_f
    else:
        y_best = float(model["y_max"])
        imp = mu - y_best - xi_f

    ei = np.zeros_like(mu, dtype=float)
    pos = sigma > 1e-12
    if np.any(pos):
        z = imp[pos] / sigma[pos]
        ei[pos] = np.maximum(0.0, imp[pos] * sp_stats.norm.cdf(z) + sigma[pos] * sp_stats.norm.pdf(z))

    best_idx = int(np.argmax(ei))
    return {
        "kind": "bayesian_next_point",
        "index": best_idx,
        "x_next": [float(v) for v in X_cand[best_idx]],
        "ei": float(ei[best_idx]),
        "pred_mean": float(mu[best_idx]),
        "pred_std": float(sigma[best_idx]),
        "mode": mode_s,
    }


def make_surrogate_kriging_builtins() -> dict[str, Any]:
    """Return Kriging / Gaussian Process and Bayesian Optimization built-ins."""
    return {
        "kriging_fit": kriging_fit,
        "kriging_predict": kriging_predict,
        "bayesian_next_point": bayesian_next_point,
    }

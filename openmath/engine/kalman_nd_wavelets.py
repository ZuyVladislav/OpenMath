"""Multi-dimensional Linear Kalman Filter (ND), Ricker (Mexican Hat) Continuous
Wavelet Transform (CWT), and Holt's Linear Exponential Smoothing Forecast.

Built strictly on NumPy and SciPy (`scipy.signal.convolve`, BSD-3) with zero GPL
and zero deprecated SciPy APIs.

Functions:
- `kalman_filter_nd(F, H, Q, R, z_seq, x0, P0)`
  — discrete-time ND linear Kalman filter with Joseph-form covariance update;
    returns `x_est`, `P_trace`, `innovations`, `x_final`, `P_final`.
- `kalman_nd_final(res)` — extract final state estimate vector `x_final`.
- `ricker_cwt(x, widths)`
  — continuous wavelet transform using L2-normalized Ricker (Mexican hat) wavelets
    via `scipy.signal.convolve`; returns `coeffs`, `widths`, `peak_idx`, `peak_width`.
- `holt_forecast(y, alpha=0.3, beta=0.1, horizon=5)`
  — Holt's double exponential smoothing with linear trend; returns `fitted`, `forecast`,
    `mae`, `rmse`, `level`, `trend`.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import signal as sp_signal


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    if isinstance(val, np.ndarray) and val.size == 1:
        return float(val.ravel()[0])
    return float(val)


def _as_2d(val: Any, name: str) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=object)
    if arr.ndim == 0:
        arr = arr.reshape(1, 1)
    elif arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError(f"{name} must be a non-empty 2D matrix.")
    return np.asarray([_as_float(v) for v in arr.ravel()], dtype=float).reshape(arr.shape)


def _as_1d(val: Any, name: str) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=object).ravel()
    if arr.size == 0:
        raise ValueError(f"{name} must be non-empty.")
    return np.asarray([_as_float(v) for v in arr], dtype=float)


def kalman_filter_nd(
    F: Any,
    H: Any,
    Q: Any,
    R: Any,
    z_seq: Any,
    x0: Any,
    P0: Any,
) -> dict[str, Any]:
    """Discrete-time multi-dimensional linear Kalman filter with Joseph-form update.

    Parameters
    ----------
    F : `(n, n)` state transition matrix
    H : `(m, n)` measurement observation matrix
    Q : `(n, n)` process noise covariance matrix
    R : `(m, m)` measurement noise covariance matrix
    z_seq : `(T, m)` sequence of measurements (or 1D length `T` when `m == 1`)
    x0 : `(n,)` initial state estimate
    P0 : `(n, n)` initial error covariance matrix
    """
    F_m = _as_2d(F, "F")
    n = F_m.shape[0]
    if F_m.shape != (n, n):
        raise ValueError(f"F must be square (got {F_m.shape}).")

    H_m = _as_2d(H, "H")
    if H_m.shape[1] != n:
        if H_m.shape[0] == n and H_m.shape[1] != n:
            raise ValueError(f"H columns ({H_m.shape[1]}) must equal state dim ({n}).")
        raise ValueError(f"H must have {n} columns (got {H_m.shape}).")
    m = H_m.shape[0]

    Q_m = _as_2d(Q, "Q")
    if Q_m.shape != (n, n):
        raise ValueError(f"Q must have shape {(n, n)} (got {Q_m.shape}).")

    R_m = _as_2d(R, "R")
    if R_m.shape != (m, m):
        raise ValueError(f"R must have shape {(m, m)} (got {R_m.shape}).")

    x_curr = _as_1d(x0, "x0")
    if x_curr.size != n:
        raise ValueError(f"x0 length ({x_curr.size}) must equal state dim ({n}).")

    P_curr = _as_2d(P0, "P0")
    if P_curr.shape != (n, n):
        raise ValueError(f"P0 must have shape {(n, n)} (got {P_curr.shape}).")

    raw_z = z_seq.magnitude if isinstance(z_seq, pint.Quantity) else z_seq
    z_obj = np.asarray(raw_z, dtype=object)
    if z_obj.ndim == 1:
        if m != 1:
            raise ValueError(f"1D z_seq only supported when measurement dim m=1 (got m={m}).")
        Z = np.asarray([_as_float(v) for v in z_obj], dtype=float).reshape(-1, 1)
    elif z_obj.ndim == 2:
        Z = np.asarray([_as_float(v) for v in z_obj.ravel()], dtype=float).reshape(z_obj.shape)
        if Z.shape[1] != m:
            raise ValueError(f"z_seq columns ({Z.shape[1]}) must match measurement dim m={m}.")
    else:
        raise ValueError("z_seq must be a 1D or 2D sequence of measurements.")

    n_steps = Z.shape[0]
    I_n = np.eye(n, dtype=float)
    x_hist = np.zeros((n_steps, n), dtype=float)
    innov_hist = np.zeros((n_steps, m), dtype=float)
    p_trace: list[float] = []

    for k in range(n_steps):
        # Predict
        x_pred = F_m @ x_curr
        P_pred = F_m @ P_curr @ F_m.T + Q_m

        # Innovation
        y_k = Z[k] - H_m @ x_pred
        S_k = H_m @ P_pred @ H_m.T + R_m
        # Solve K = P_pred * H^T * S^{-1}
        K_k = np.linalg.solve(S_k.T, (P_pred @ H_m.T).T).T

        # Update (Joseph stabilized form guarantees symmetric PSD covariance)
        x_curr = x_pred + K_k @ y_k
        I_KH = I_n - K_k @ H_m
        P_curr = I_KH @ P_pred @ I_KH.T + K_k @ R_m @ K_k.T
        P_curr = 0.5 * (P_curr + P_curr.T)

        x_hist[k] = x_curr
        innov_hist[k] = y_k
        p_trace.append(float(np.trace(P_curr)))

    return {
        "kind": "kalman_nd_result",
        "n_steps": n_steps,
        "state_dim": n,
        "meas_dim": m,
        "x_est": x_hist.tolist(),
        "P_trace": p_trace,
        "innovations": innov_hist.tolist(),
        "x_final": x_curr.tolist(),
        "P_final": P_curr.tolist(),
    }


def kalman_nd_final(res: Any) -> np.ndarray:
    """Return final estimated state vector from `kalman_filter_nd`."""
    if not isinstance(res, dict) or "x_final" not in res:
        raise TypeError("kalman_nd_final expects a result dict from kalman_filter_nd(...).")
    return np.asarray(res["x_final"], dtype=float)


def _ricker_wavelet(n_points: int, a: float) -> np.ndarray:
    """L2-normalized Ricker (Mexican hat) wavelet of width parameter `a`."""
    t = np.arange(0, n_points, dtype=float) - 0.5 * (n_points - 1)
    norm_c = 2.0 / (math.sqrt(3.0 * a) * (math.pi ** 0.25))
    u2 = (t / a) ** 2
    return norm_c * (1.0 - u2) * np.exp(-0.5 * u2)


def ricker_cwt(x: Any, widths: Any) -> dict[str, Any]:
    """Continuous Wavelet Transform with Ricker (Mexican hat) wavelets via `scipy.signal.convolve`.

    Returns dict with `coeffs` (n_widths x len(x)), `widths`, `peak_idx`, `peak_width`, `peak_value`.
    """
    sig = _as_1d(x, "x")
    w_arr = _as_1d(widths, "widths")
    if np.any(w_arr <= 0.0):
        raise ValueError("All widths for ricker_cwt must be strictly positive.")

    n_sig = sig.size
    n_w = w_arr.size
    coeffs = np.zeros((n_w, n_sig), dtype=float)

    for i, a in enumerate(w_arr):
        a_f = float(a)
        m_len = int(round(10.0 * a_f))
        m_len = max(5, min(m_len, max(n_sig, 11)))
        if m_len % 2 == 0:
            m_len += 1
        psi = _ricker_wavelet(m_len, a_f)
        coeffs[i] = sp_signal.convolve(sig, psi, mode="same")

    abs_c = np.abs(coeffs)
    flat_idx = int(np.argmax(abs_c))
    peak_row, peak_col = divmod(flat_idx, n_sig)

    return {
        "kind": "ricker_cwt_result",
        "widths": [float(w) for w in w_arr],
        "coeffs": coeffs.tolist(),
        "peak_idx": int(peak_col),
        "peak_width": float(w_arr[peak_row]),
        "peak_value": float(abs_c[peak_row, peak_col]),
    }


def holt_forecast(
    y: Any,
    alpha: Any = 0.3,
    beta: Any = 0.1,
    horizon: Any = 5,
) -> dict[str, Any]:
    """Holt's double exponential smoothing (linear trend) for load/wear forecasting.

    Parameters
    ----------
    y : 1D time series of length >= 2
    alpha : level smoothing factor in (0, 1]
    beta : trend smoothing factor in [0, 1]
    horizon : number of future steps to forecast (>= 1)
    """
    unit_str = str(y.units) if isinstance(y, pint.Quantity) else ""
    y_arr = _as_1d(y, "y")
    if y_arr.size < 2:
        raise ValueError("holt_forecast requires at least 2 observations.")

    alpha_f = _as_float(alpha)
    beta_f = _as_float(beta)
    horizon_i = int(round(_as_float(horizon)))
    if not (0.0 < alpha_f <= 1.0):
        raise ValueError("alpha must be in (0, 1].")
    if not (0.0 <= beta_f <= 1.0):
        raise ValueError("beta must be in [0, 1].")
    if horizon_i < 1 or horizon_i > 10_000:
        raise ValueError("horizon must be between 1 and 10,000.")

    level = float(y_arr[0])
    trend = float(y_arr[1] - y_arr[0])
    fitted = [float(y_arr[0])]

    for t in range(1, y_arr.size):
        y_hat = level + trend
        fitted.append(float(y_hat))
        prev_level = level
        level = alpha_f * float(y_arr[t]) + (1.0 - alpha_f) * y_hat
        trend = beta_f * (level - prev_level) + (1.0 - beta_f) * trend

    forecast = [float(level + h * trend) for h in range(1, horizon_i + 1)]
    errs = y_arr[1:] - np.asarray(fitted[1:], dtype=float)
    mae = float(np.mean(np.abs(errs)))
    rmse = float(math.sqrt(float(np.mean(errs ** 2))))

    return {
        "kind": "holt_forecast_result",
        "alpha": alpha_f,
        "beta": beta_f,
        "horizon": horizon_i,
        "level": level,
        "trend": trend,
        "fitted": fitted,
        "forecast": forecast,
        "mae": mae,
        "rmse": rmse,
        "unit": unit_str,
    }


def make_kalman_nd_wavelets_builtins() -> dict[str, Any]:
    """Return ND Kalman filter, Ricker CWT, and Holt forecast built-ins."""
    return {
        "kalman_filter_nd": kalman_filter_nd,
        "kalman_nd_final": kalman_nd_final,
        "ricker_cwt": ricker_cwt,
        "holt_forecast": holt_forecast,
    }

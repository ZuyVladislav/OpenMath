"""State-Space Control Theory (Controllability, Observability, Continuous LQR),
1D Kalman Filter, and Digital Filter Frequency Response (`freqz`).

Built strictly on NumPy and SciPy (`scipy.linalg.solve_continuous_are`, `scipy.signal.freqz`,
BSD-3) with Pint physical-unit support and zero GPL dependencies.

Functions:
- `ss_controllability(A, B)` — controllability matrix rank & boolean check
- `ss_observability(A, C)` — observability matrix rank & boolean check
- `lqr_gain(A, B, Q, R)` — continuous-time LQR via Algebraic Riccati Equation (`K`, `poles_cl`, `is_stable`)
- `lqr_K(res)` / `lqr_max_real_pole(res)` — convenient accessors for worksheets
- `kalman_filter_1d(z_meas, Q_proc, R_meas, x0=0, P0=1)` — 1D discrete Kalman filter (Pint-aware)
- `kalman_x_est(res)` / `kalman_k_final(res)` — convenient accessors for worksheets
- `freqz_response(b, a, fs=1.0, n_pts=128)` — digital filter magnitude (dB) & phase (deg) response
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import linalg as sp_linalg
from scipy import signal as sp_signal

from openmath.units import get_ureg


def _as_mat2d(val: Any) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=float)
    if arr.ndim == 0:
        return arr.reshape(1, 1)
    if arr.ndim == 1:
        return arr.reshape(-1, 1)
    return arr


def _as_vec1d_with_unit(val: Any) -> tuple[np.ndarray, Any]:
    if isinstance(val, pint.Quantity):
        return np.asarray(val.magnitude, dtype=float).ravel(), val.units
    arr = np.asarray(val)
    if arr.dtype == object:
        items = list(arr.ravel())
        first_q = next((it for it in items if isinstance(it, pint.Quantity)), None)
        if first_q is not None:
            u = first_q.units
            return np.asarray(
                [float(it.to(u).magnitude) if isinstance(it, pint.Quantity) else float(it) for it in items],
                dtype=float,
            ), u
        return np.asarray([float(it) for it in items], dtype=float), None
    return np.asarray(arr, dtype=float).ravel(), None


def _as_scalar(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    return float(val)


def ss_controllability(A: Any, B: Any) -> dict[str, Any]:
    """Compute controllability matrix `Ct = [B, A*B, ..., A^(n-1)*B]`, rank, and controllability flag."""
    A_m = _as_mat2d(A)
    B_m = _as_mat2d(B)
    n = A_m.shape[0]
    if A_m.shape[1] != n:
        raise ValueError(f"State matrix A must be square, got {A_m.shape}.")
    if B_m.shape[0] != n:
        raise ValueError(f"Input matrix B row count ({B_m.shape[0]}) must match A ({n}).")

    blocks = [B_m]
    cur = B_m
    for _ in range(1, n):
        cur = A_m @ cur
        blocks.append(cur)
    C_mat = np.hstack(blocks)
    rank = int(np.linalg.matrix_rank(C_mat))
    return {
        "kind": "ss_controllability",
        "n": n,
        "rank": rank,
        "is_controllable": bool(rank == n),
        "matrix": C_mat.tolist(),
    }


def ss_observability(A: Any, C: Any) -> dict[str, Any]:
    """Compute observability matrix `Ob = [C; C*A; ...; C*A^(n-1)]`, rank, and observability flag."""
    A_m = _as_mat2d(A)
    raw_c = C.magnitude if isinstance(C, pint.Quantity) else C
    C_m = np.asarray(raw_c, dtype=float)
    if C_m.ndim == 1:
        C_m = C_m.reshape(1, -1)
    n = A_m.shape[0]
    if A_m.shape[1] != n:
        raise ValueError(f"State matrix A must be square, got {A_m.shape}.")
    if C_m.shape[1] != n:
        raise ValueError(f"Output matrix C column count ({C_m.shape[1]}) must match A ({n}).")

    blocks = [C_m]
    cur = C_m
    for _ in range(1, n):
        cur = cur @ A_m
        blocks.append(cur)
    O_mat = np.vstack(blocks)
    rank = int(np.linalg.matrix_rank(O_mat))
    return {
        "kind": "ss_observability",
        "n": n,
        "rank": rank,
        "is_observable": bool(rank == n),
        "matrix": O_mat.tolist(),
    }


def ss_rank(res: Any) -> int:
    """Return integer rank from `ss_controllability(...)` or `ss_observability(...)`."""
    if not isinstance(res, dict) or "rank" not in res:
        raise TypeError("ss_rank expects a result dict from ss_controllability or ss_observability.")
    return int(res["rank"])


def lqr_gain(A: Any, B: Any, Q: Any, R: Any) -> dict[str, Any]:
    """Synthesize continuous-time Linear Quadratic Regulator `u = -K*x` via CARE.

    Solves `A^T P + P A - P B R^-1 B^T P + Q = 0` via `scipy.linalg.solve_continuous_are`,
    returning optimal gain matrix `K`, closed-loop poles `poles_cl`, `max_real_pole`, and `is_stable`.
    """
    A_m = _as_mat2d(A)
    B_m = _as_mat2d(B)
    Q_m = _as_mat2d(Q)
    R_m = _as_mat2d(R)
    n = A_m.shape[0]
    if A_m.shape[1] != n:
        raise ValueError(f"Matrix A must be square, got {A_m.shape}.")
    if B_m.shape[0] != n:
        raise ValueError(f"Matrix B rows ({B_m.shape[0]}) must match A ({n}).")
    m = B_m.shape[1]
    if Q_m.shape != (n, n):
        raise ValueError(f"Weight matrix Q must be ({n}, {n}), got {Q_m.shape}.")
    if R_m.shape != (m, m):
        raise ValueError(f"Weight matrix R must be ({m}, {m}), got {R_m.shape}.")

    P = sp_linalg.solve_continuous_are(A_m, B_m, Q_m, R_m)
    K = np.linalg.solve(R_m, B_m.T @ P)
    A_cl = A_m - B_m @ K
    poles = np.linalg.eigvals(A_cl)
    order = np.argsort(np.real(poles))
    poles = poles[order]
    max_re = float(np.max(np.real(poles)))
    poles_out = [
        {"real": round(float(p.real), 6), "imag": round(float(p.imag), 6)}
        for p in poles
    ]
    return {
        "kind": "lqr_result",
        "K": K.tolist(),
        "P": P.tolist(),
        "poles_cl": poles_out,
        "max_real_pole": max_re,
        "is_stable": bool(max_re < -1e-9),
    }


def lqr_K(res: Any) -> np.ndarray:
    """Return gain matrix `K` (or 1D vector for SISO) from `lqr_gain(...)`."""
    if not isinstance(res, dict) or "K" not in res:
        raise TypeError("lqr_K expects a result dict from lqr_gain(...).")
    arr = np.asarray(res["K"], dtype=float)
    return arr.ravel() if arr.shape[0] == 1 else arr


def lqr_max_real_pole(res: Any) -> float:
    """Return largest real part of closed-loop poles from `lqr_gain(...)` (< 0 means stable)."""
    if not isinstance(res, dict) or "max_real_pole" not in res:
        raise TypeError("lqr_max_real_pole expects a result dict from lqr_gain(...).")
    return float(res["max_real_pole"])


def kalman_filter_1d(
    z_meas: Any,
    Q_proc: Any,
    R_meas: Any,
    x0: Any = 0.0,
    P0: Any = 1.0,
) -> dict[str, Any]:
    """Run a scalar 1D discrete Kalman filter on measurement sequence `z_meas` (Pint-aware).

    State model: `x_k = x_{k-1} + w_k`, `w_k ~ N(0, Q_proc)`, `z_k = x_k + v_k`, `v_k ~ N(0, R_meas)`.
    Returns dict with `x_est` (with original Pint unit if provided), `P_est`, `K_gain`,
    `x_final`, `K_final`, and `n_samples`.
    """
    ureg = get_ureg()
    z_arr, z_u = _as_vec1d_with_unit(z_meas)
    n = int(z_arr.size)
    if n < 1:
        raise ValueError("kalman_filter_1d requires at least 1 measurement sample.")

    q_val = _as_scalar(Q_proc)
    r_val = _as_scalar(R_meas)
    if q_val < 0.0 or r_val <= 0.0:
        raise ValueError("kalman_filter_1d requires Q_proc >= 0 and R_meas > 0.")

    if isinstance(x0, pint.Quantity) and z_u is not None:
        x_cur = float(x0.to(z_u).magnitude)
    else:
        x_cur = _as_scalar(x0)
    p_cur = max(1e-12, _as_scalar(P0))

    x_est = np.zeros(n, dtype=float)
    p_est = np.zeros(n, dtype=float)
    k_gain = np.zeros(n, dtype=float)

    for k in range(n):
        # Predict
        x_pred = x_cur
        p_pred = p_cur + q_val
        # Update
        k_k = p_pred / (p_pred + r_val)
        x_cur = x_pred + k_k * (float(z_arr[k]) - x_pred)
        p_cur = (1.0 - k_k) * p_pred

        x_est[k] = x_cur
        p_est[k] = p_cur
        k_gain[k] = k_k

    x_est_out: Any = ureg.Quantity(x_est, z_u) if z_u is not None else x_est.tolist()
    x_fin_out: Any = ureg.Quantity(float(x_est[-1]), z_u) if z_u is not None else float(x_est[-1])
    return {
        "kind": "kalman_filter_1d",
        "x_est": x_est_out,
        "x_est_values": x_est.tolist(),
        "P_est": p_est.tolist(),
        "K_gain": k_gain.tolist(),
        "x_final": x_fin_out,
        "K_final": float(k_gain[-1]),
        "P_final": float(p_est[-1]),
        "n_samples": n,
    }


def kalman_x_est(res: Any) -> Any:
    """Return filtered state estimate vector `x_est` from `kalman_filter_1d(...)`."""
    if not isinstance(res, dict) or "x_est" not in res:
        raise TypeError("kalman_x_est expects a result dict from kalman_filter_1d(...).")
    val = res["x_est"]
    return val if isinstance(val, pint.Quantity) else np.asarray(val, dtype=float)


def kalman_k_final(res: Any) -> float:
    """Return steady-state / final Kalman gain `K_final` from `kalman_filter_1d(...)`."""
    if not isinstance(res, dict) or "K_final" not in res:
        raise TypeError("kalman_k_final expects a result dict from kalman_filter_1d(...).")
    return float(res["K_final"])


def freqz_response(b: Any, a: Any, fs: Any = 1.0, n_pts: Any = 128) -> dict[str, Any]:
    """Compute digital filter frequency response via `scipy.signal.freqz`.

    Returns dict with `freqs` [Hz], `mag_db` [dB], `phase_deg` [deg], and `fs` [Hz].
    """
    b_arr, _ = _as_vec1d_with_unit(b)
    a_arr, _ = _as_vec1d_with_unit(a)
    if b_arr.size < 1 or a_arr.size < 1:
        raise ValueError("freqz_response requires non-empty numerator b and denominator a.")
    if isinstance(fs, pint.Quantity):
        try:
            fs_val = float(fs.to("Hz").magnitude)
        except Exception:
            fs_val = float(fs.magnitude)
    else:
        fs_val = float(fs)
    if fs_val <= 0.0:
        raise ValueError("freqz_response requires positive sampling frequency fs.")
    n_i = max(8, min(int(round(_as_scalar(n_pts))), 16_384))

    w_hz, h_resp = sp_signal.freqz(b_arr, a_arr, worN=n_i, fs=fs_val)
    mag_db = 20.0 * np.log10(np.maximum(np.abs(h_resp), 1e-12))
    phase_deg = np.degrees(np.unwrap(np.angle(h_resp)))
    return {
        "kind": "freqz_response",
        "freqs": [round(float(f), 6) for f in w_hz.tolist()],
        "mag_db": [round(float(m), 6) for m in mag_db.tolist()],
        "phase_deg": [round(float(p), 6) for p in phase_deg.tolist()],
        "fs": fs_val,
    }


def make_state_space_kalman_builtins() -> dict[str, Any]:
    """Return state-space control, LQR, Kalman filter, and freqz built-ins."""
    return {
        "ss_controllability": ss_controllability,
        "ss_observability": ss_observability,
        "ss_rank": ss_rank,
        "lqr_gain": lqr_gain,
        "lqr_K": lqr_K,
        "lqr_max_real_pole": lqr_max_real_pole,
        "kalman_filter_1d": kalman_filter_1d,
        "kalman_x_est": kalman_x_est,
        "kalman_k_final": kalman_k_final,
        "freqz_response": freqz_response,
    }

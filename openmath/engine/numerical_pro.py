"""Applied Numerical Mathematics & Time-Frequency Signal Analysis (HiGHS MILP, PCHIP,
numerical differentiation with Pint units, and STFT peak frequency tracking).

Built strictly on NumPy and SciPy (`scipy.optimize.milp`, `scipy.interpolate.PchipInterpolator`,
`scipy.signal.stft`, BSD-3 / MIT HiGHS) with zero GPL dependencies.

Functions:
- `milp_solve(c, A_ub=None, b_ub=None, bounds=None, integrality=None)` — Mixed-Integer Linear Programming
- `milp_x(res)` / `milp_val(res)` — solution vector and objective value extractors
- `pchip_interp(vx, vy, xq)` — shape-preserving monotone Hermite interpolation (Pint-aware)
- `num_derivative(vx, vy, order=1)` — numerical derivative of tabulated data (`dy/dx`, `d2y/dx2`, Pint-aware)
- `stft_peak_track(x, fs, nperseg=64)` — Short-Time Fourier Transform dominant frequency tracker
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import interpolate as sp_interp
from scipy import optimize as sp_opt
from scipy import signal as sp_signal

from openmath.units import get_ureg


def _unwrap_1d(val: Any) -> tuple[np.ndarray, Any]:
    """Flatten 1D or column (N, 1) array (including Pint Quantity or object array of Quantities)."""
    if isinstance(val, pint.Quantity):
        return np.asarray(val.magnitude, dtype=float).ravel(), val.units
    arr = np.asarray(val)
    if arr.dtype == object:
        items = list(arr.ravel())
        first_q = next((it for it in items if isinstance(it, pint.Quantity)), None)
        if first_q is not None:
            u = first_q.units
            nums = [float(it.to(u).magnitude) if isinstance(it, pint.Quantity) else float(it) for it in items]
            return np.asarray(nums, dtype=float), u
        return np.asarray([float(it) for it in items], dtype=float), None
    return np.asarray(arr, dtype=float).ravel(), None


def _unwrap_2d(val: Any) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=float)
    if arr.ndim == 1:
        return arr.reshape(1, -1)
    return arr


def _scalar_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    return float(val)


def milp_solve(
    c: Any,
    A_ub: Any = None,
    b_ub: Any = None,
    bounds: Any = None,
    integrality: Any = None,
) -> dict[str, Any]:
    """Solve Mixed-Integer Linear Program: minimize `c @ x` subject to `A_ub @ x <= b_ub`.

    Parameters
    ----------
    c : objective cost vector of length `n`
    A_ub : optional `(m, n)` upper-bound constraint matrix
    b_ub : optional length-`m` upper-bound RHS vector
    bounds : optional list of `[lb, ub]` pairs per variable (default `[0, inf)` for each);
             `None` or `"inf"` / `"-inf"` are accepted for unbounded sides
    integrality : scalar (`0`=continuous, `1`=integer) or length-`n` vector (default `1` for all vars)
    """
    c_arr, _ = _unwrap_1d(c)
    n = int(c_arr.size)
    if n < 1:
        raise ValueError("milp_solve requires a non-empty objective vector c.")

    constraints = []
    if A_ub is not None and b_ub is not None:
        A_mat = _unwrap_2d(A_ub)
        b_arr, _ = _unwrap_1d(b_ub)
        if A_mat.shape[1] != n:
            raise ValueError(f"A_ub column count ({A_mat.shape[1]}) must match len(c) ({n}).")
        if A_mat.shape[0] != b_arr.size:
            raise ValueError(f"A_ub row count ({A_mat.shape[0]}) must match len(b_ub) ({b_arr.size}).")
        constraints.append(sp_opt.LinearConstraint(A_mat, -np.inf, b_arr))

    if bounds is None:
        lb = np.zeros(n, dtype=float)
        ub = np.full(n, np.inf, dtype=float)
    else:
        raw_b = bounds.magnitude if isinstance(bounds, pint.Quantity) else bounds
        b_rows = list(raw_b)
        if len(b_rows) == 2 and not isinstance(b_rows[0], (list, tuple, np.ndarray)):
            # Single [lb, ub] pair applied to all variables
            b_rows = [b_rows] * n
        if len(b_rows) != n:
            raise ValueError(f"bounds length ({len(b_rows)}) must match len(c) ({n}).")
        lb_list: list[float] = []
        ub_list: list[float] = []
        for row in b_rows:
            r_list = list(row)
            if len(r_list) < 2:
                raise ValueError("Each bounds entry must be [lb, ub].")
            lo_v = -np.inf if (r_list[0] is None or str(r_list[0]).strip().lower() in ("-inf", "none")) else _scalar_float(r_list[0])
            hi_v = np.inf if (r_list[1] is None or str(r_list[1]).strip().lower() in ("inf", "+inf", "none")) else _scalar_float(r_list[1])
            lb_list.append(float(lo_v))
            ub_list.append(float(hi_v))
        lb = np.array(lb_list, dtype=float)
        ub = np.array(ub_list, dtype=float)

    if integrality is None:
        integ = np.ones(n, dtype=int)
    elif isinstance(integrality, (int, float, np.number, pint.Quantity)):
        integ = np.full(n, int(round(_scalar_float(integrality))), dtype=int)
    else:
        integ_f, _ = _unwrap_1d(integrality)
        if integ_f.size != n:
            raise ValueError(f"integrality length ({integ_f.size}) must match len(c) ({n}).")
        integ = np.round(integ_f).astype(int)

    res = sp_opt.milp(
        c=c_arr,
        integrality=integ,
        bounds=sp_opt.Bounds(lb, ub),
        constraints=constraints if constraints else None,
    )
    x_list = [float(v) for v in res.x.tolist()] if res.x is not None else []
    fun_val = float(res.fun) if (res.fun is not None and math.isfinite(float(res.fun))) else float("nan")
    return {
        "kind": "milp_result",
        "success": bool(res.success),
        "status": int(res.status),
        "message": str(res.message),
        "x": x_list,
        "fun": fun_val,
    }


def milp_x(res: Any) -> np.ndarray:
    """Extract optimal decision vector `x` from a `milp_solve(...)` result dict."""
    if not isinstance(res, dict) or "x" not in res:
        raise TypeError("milp_x expects a result dict returned by milp_solve(...).")
    return np.asarray(res["x"], dtype=float)


def milp_val(res: Any) -> float:
    """Extract optimal objective value `fun` from a `milp_solve(...)` result dict."""
    if not isinstance(res, dict) or "fun" not in res:
        raise TypeError("milp_val expects a result dict returned by milp_solve(...).")
    return float(res["fun"])


def pchip_interp(vx: Any, vy: Any, xq: Any) -> Any:
    """Monotone Piecewise Cubic Hermite Interpolating Polynomial (PCHIP) with Pint unit preservation."""
    ureg = get_ureg()
    x_arr, x_u = _unwrap_1d(vx)
    y_arr, y_u = _unwrap_1d(vy)
    if x_arr.size < 2 or y_arr.size < 2:
        raise ValueError("pchip_interp requires at least 2 data points.")
    n = min(x_arr.size, y_arr.size)
    x_arr = x_arr[:n]
    y_arr = y_arr[:n]
    if np.any(np.diff(x_arr) < 0.0):
        order = np.argsort(x_arr)
        x_arr = x_arr[order]
        y_arr = y_arr[order]
    if np.any(np.diff(x_arr) <= 0.0):
        raise ValueError("pchip_interp requires strictly distinct x coordinates.")

    interp_obj = sp_interp.PchipInterpolator(x_arr, y_arr, extrapolate=True)

    # Scalar vs vector query handling
    is_scalar = isinstance(xq, (int, float, np.number)) or (
        isinstance(xq, pint.Quantity) and not isinstance(xq.magnitude, np.ndarray)
    )
    if is_scalar:
        if isinstance(xq, pint.Quantity) and x_u is not None:
            xq_num = float(xq.to(x_u).magnitude)
        else:
            xq_num = _scalar_float(xq)
        y_out = float(interp_obj(xq_num))
        return ureg.Quantity(y_out, y_u) if y_u is not None else y_out

    xq_arr, xq_u = _unwrap_1d(xq)
    if xq_u is not None and x_u is not None and xq_u != x_u:
        xq_arr = np.asarray(ureg.Quantity(xq_arr, xq_u).to(x_u).magnitude, dtype=float)
    y_vec = np.asarray(interp_obj(xq_arr), dtype=float)
    return ureg.Quantity(y_vec, y_u) if y_u is not None else y_vec


def num_derivative(vx: Any, vy: Any, order: Any = 1) -> Any:
    """Compute 1st or 2nd numerical derivative `d^k y / dx^k` of tabulated data via `np.gradient`."""
    ureg = get_ureg()
    x_arr, x_u = _unwrap_1d(vx)
    y_arr, y_u = _unwrap_1d(vy)
    ord_i = int(round(_scalar_float(order)))
    if ord_i not in (1, 2):
        raise ValueError(f"num_derivative supports order=1 or order=2, got {ord_i}.")
    n = min(x_arr.size, y_arr.size)
    if n < 2:
        raise ValueError("num_derivative requires at least 2 data points.")
    x_arr = x_arr[:n]
    y_arr = y_arr[:n]
    edge_ord = 2 if n >= 3 else 1

    dy = np.gradient(y_arr, x_arr, edge_order=edge_ord)
    if ord_i == 2:
        if n < 3:
            raise ValueError("num_derivative(order=2) requires at least 3 data points.")
        dy = np.gradient(dy, x_arr, edge_order=edge_ord)

    if y_u is not None and x_u is not None:
        return ureg.Quantity(dy, y_u / (x_u ** ord_i))
    if y_u is not None:
        return ureg.Quantity(dy, y_u)
    if x_u is not None:
        return ureg.Quantity(dy, ureg.dimensionless / (x_u ** ord_i))
    return np.asarray(dy, dtype=float)


def stft_peak_track(x: Any, fs: Any, nperseg: Any = 64) -> dict[str, Any]:
    """Compute Short-Time Fourier Transform (STFT) and track dominant peak frequency over time.

    Returns a dict with `times` [s], `peak_freqs` [Hz], `peak_amps`, `f_min`, `f_max`,
    `f_mean` [Hz], and `n_frames`.
    """
    x_arr, _ = _unwrap_1d(x)
    if x_arr.size < 4:
        raise ValueError("stft_peak_track requires a signal with at least 4 samples.")

    if isinstance(fs, pint.Quantity):
        try:
            fs_hz = float(fs.to("Hz").magnitude)
        except Exception:
            fs_hz = float(fs.magnitude)
    else:
        fs_hz = float(fs)
    if fs_hz <= 0.0:
        raise ValueError("stft_peak_track requires positive sampling frequency fs.")

    nseg = max(4, min(int(round(_scalar_float(nperseg))), int(x_arr.size)))
    freqs, times, zxx = sp_signal.stft(x_arr, fs=fs_hz, nperseg=nseg)
    mag = np.abs(zxx)
    # Exclude DC bin (index 0) when searching for oscillation peak if higher bins exist
    start_bin = 1 if mag.shape[0] > 2 else 0
    sub_mag = mag[start_bin:, :]
    df = float(freqs[1] - freqs[0]) if len(freqs) > 1 else 0.0

    peak_freqs: list[float] = []
    peak_amps: list[float] = []
    for k in range(mag.shape[1]):
        col = sub_mag[:, k]
        rel_idx = int(np.argmax(col))
        bin_idx = rel_idx + start_bin
        f_est = float(freqs[bin_idx])
        amp_est = float(mag[bin_idx, k])
        # Parabolic bin interpolation for sharper instantaneous frequency tracking
        if start_bin < bin_idx < len(freqs) - 1:
            m_l, m_c, m_r = float(mag[bin_idx - 1, k]), amp_est, float(mag[bin_idx + 1, k])
            denom = m_l - 2.0 * m_c + m_r
            if abs(denom) > 1e-12:
                delta = 0.5 * (m_l - m_r) / denom
                if abs(delta) <= 0.5:
                    f_est += delta * df
        peak_freqs.append(round(f_est, 6))
        peak_amps.append(round(amp_est, 6))

    return {
        "kind": "stft_peak_track",
        "times": [round(float(t), 6) for t in times.tolist()],
        "peak_freqs": peak_freqs,
        "peak_amps": peak_amps,
        "f_min": float(min(peak_freqs)) if peak_freqs else 0.0,
        "f_max": float(max(peak_freqs)) if peak_freqs else 0.0,
        "f_mean": float(np.mean(peak_freqs)) if peak_freqs else 0.0,
        "n_frames": len(peak_freqs),
        "fs": fs_hz,
    }


def make_numerical_pro_builtins() -> dict[str, Any]:
    """Return applied numerical mathematics built-ins for OpenMath worksheets."""
    return {
        "milp_solve": milp_solve,
        "milp_x": milp_x,
        "milp_val": milp_val,
        "pchip_interp": pchip_interp,
        "num_derivative": num_derivative,
        "stft_peak_track": stft_peak_track,
    }

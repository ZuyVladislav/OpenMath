"""Stiff/Non-Stiff ODE System Integrator, Step-Response Metrics, and Vibration/Signal Diagnostics.

Built strictly on NumPy and SciPy (`scipy.integrate.solve_ivp`, `scipy.signal.hilbert`,
`scipy.signal.correlate`, BSD-3) with zero GPL dependencies.

Functions:
- `ode_solve_ivp(rhs, y0, t_start, t_end, method="RK45", n_points=100)`
  — integrate scalar or vector ODE systems (including stiff systems via `Radau`/`BDF`),
    returning an `(n_points, 1 + dim)` matrix `[t, y1, y2, ...]`.
- `step_metrics(t, y)`
  — compute transient step-response metrics: `rise_time`, `settling_time`,
    `overshoot_pct`, `steady_state`, `peak_value`, `peak_time`.
- `hilbert_envelope(x)`
  — instantaneous analytic signal envelope `|hilbert(x)|` for bearing/vibration demodulation.
- `xcorr_lag(x, y, fs=1.0)`
  — normalized cross-correlation lag estimation with parabolic subsample refinement.
"""

from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
import pint
from scipy import integrate as sp_integrate
from scipy import signal as sp_signal

from openmath.units import get_ureg

_VALID_IVP_METHODS = {
    "rk45": "RK45",
    "rk23": "RK23",
    "dop853": "DOP853",
    "radau": "Radau",
    "bdf": "BDF",
    "lsoda": "LSODA",
}


def _to_1d_float(val: Any) -> tuple[np.ndarray, Any]:
    """Unwrap Pint Quantity / list / matrix into a 1D float64 array and optional Pint unit."""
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


def _scalar_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    return float(val)


def _unwrap_state_units(val: Any) -> tuple[np.ndarray, list[Any], bool]:
    """Unwrap scalar/vector state `y0` preserving per-component Pint units."""
    if isinstance(val, pint.Quantity):
        mag = val.magnitude
        if np.ndim(mag) == 0:
            return np.array([float(mag)], dtype=float), [val.units], True
        arr = np.asarray(mag, dtype=float).ravel()
        return arr, [val.units] * arr.size, False
    if isinstance(val, (int, float, np.number)) and not isinstance(val, bool):
        return np.array([float(val)], dtype=float), [None], True
    arr = np.asarray(val, dtype=object).ravel()
    mags = np.empty(arr.size, dtype=float)
    units_list: list[Any] = []
    for idx_i, it in enumerate(arr):
        if isinstance(it, pint.Quantity):
            mags[idx_i] = float(it.magnitude)
            units_list.append(it.units)
        else:
            mags[idx_i] = float(it)
            units_list.append(None)
    return mags, units_list, False


def ode_solve_ivp(
    rhs: Callable[[Any, Any], Any],
    y0: Any,
    t_start: Any,
    t_end: Any,
    method: str = "RK45",
    n_points: Any = 100,
    rtol: Any = 1e-6,
    atol: Any = 1e-9,
) -> np.ndarray:
    """Solve initial value problem `dy/dt = rhs(t, y)` on `[t_start, t_end]` with full Pint unit support.

    Supports both non-stiff (`RK45`, `RK23`, `DOP853`) and stiff (`Radau`, `BDF`, `LSODA`)
    solvers, including homogeneous and heterogeneous per-component physical units on `t` and `y`.
    Returns a 2D NumPy matrix of shape `(n_points, 1 + dim)` with columns `[t, y1, ...]`.
    """
    if not callable(rhs):
        raise TypeError("ode_solve_ivp requires a callable rhs(t, y) as first argument.")

    m_key = str(method or "RK45").strip().lower()
    if m_key not in _VALID_IVP_METHODS:
        raise ValueError(
            f"Unsupported ODE method {method!r}; expected one of {', '.join(_VALID_IVP_METHODS.values())}."
        )
    scipy_method = _VALID_IVP_METHODS[m_key]
    ureg = get_ureg()

    t_u = t_start.units if isinstance(t_start, pint.Quantity) else (t_end.units if isinstance(t_end, pint.Quantity) else None)
    t0 = float(t_start.to(t_u).magnitude) if (t_u is not None and isinstance(t_start, pint.Quantity)) else float(_scalar_float(t_start))
    t1 = float(t_end.to(t_u).magnitude) if (t_u is not None and isinstance(t_end, pint.Quantity)) else float(_scalar_float(t_end))
    n_pts = max(2, int(round(_scalar_float(n_points))))
    if n_pts > 50_000:
        raise ValueError("ode_solve_ivp n_points must be <= 50000.")

    y0_arr, y_units, is_scalar_y = _unwrap_state_units(y0)
    dim = int(y0_arr.size)
    if dim < 1:
        raise ValueError("ode_solve_ivp requires a non-empty initial state y0.")

    has_any_unit = (t_u is not None) or any(u is not None for u in y_units)
    rate_units: list[Any] = []
    for yu in y_units:
        if yu is not None and t_u is not None:
            rate_units.append(yu / t_u)
        elif yu is not None:
            rate_units.append(yu)
        elif t_u is not None:
            rate_units.append(t_u ** (-1))
        else:
            rate_units.append(None)

    def _pack_y_arg(y_vec: np.ndarray) -> Any:
        if is_scalar_y:
            return ureg.Quantity(float(y_vec[0]), y_units[0]) if y_units[0] is not None else float(y_vec[0])
        if all(u is None for u in y_units):
            return y_vec
        if all(u == y_units[0] for u in y_units) and y_units[0] is not None:
            return ureg.Quantity(y_vec, y_units[0])
        out_o = np.empty(dim, dtype=object)
        for idx_i in range(dim):
            out_o[idx_i] = ureg.Quantity(float(y_vec[idx_i]), y_units[idx_i]) if y_units[idx_i] is not None else float(y_vec[idx_i])
        return out_o

    def _wrapped_rhs(t_val: float, y_vec: np.ndarray) -> np.ndarray:
        t_arg: Any = ureg.Quantity(t_val, t_u) if t_u is not None else t_val
        arg_y = _pack_y_arg(y_vec)
        raw = rhs(t_arg, arg_y)
        if isinstance(raw, pint.Quantity):
            mag = np.atleast_1d(np.asarray(raw.magnitude, dtype=float)).ravel()
            if mag.size != dim:
                raise ValueError(f"rhs(t, y) returned length {mag.size}, expected {dim}.")
            out_arr = np.empty(dim, dtype=float)
            for idx_i in range(dim):
                ru = rate_units[idx_i]
                out_arr[idx_i] = float(ureg.Quantity(float(mag[idx_i]), raw.units).to(ru).magnitude) if ru is not None else float(mag[idx_i])
            return out_arr
        raw_arr = np.atleast_1d(np.asarray(raw, dtype=object)).ravel()
        if raw_arr.size != dim:
            raise ValueError(f"rhs(t, y) returned length {raw_arr.size}, expected {dim}.")
        out_arr = np.empty(dim, dtype=float)
        for idx_i in range(dim):
            el = raw_arr[idx_i]
            ru = rate_units[idx_i]
            if isinstance(el, pint.Quantity):
                out_arr[idx_i] = float(el.to(ru).magnitude) if ru is not None else float(el.magnitude)
            else:
                out_arr[idx_i] = float(el)
        return out_arr

    rtol_f = max(1e-12, min(1e-1, float(_scalar_float(rtol))))
    atol_f = max(1e-15, min(1e-2, float(_scalar_float(atol))))
    t_eval = np.linspace(t0, t1, n_pts)
    methods_to_try = [scipy_method]
    if scipy_method in ("RK45", "RK23", "DOP853"):
        methods_to_try.extend(["Radau", "BDF"])
    elif scipy_method == "Radau":
        methods_to_try.append("BDF")
    elif scipy_method == "BDF":
        methods_to_try.append("Radau")

    sol = None
    last_msg = ""
    for cand_m in methods_to_try:
        try:
            cand_sol = sp_integrate.solve_ivp(
                _wrapped_rhs,
                (t0, t1),
                y0_arr,
                method=cand_m,
                t_eval=t_eval,
                rtol=rtol_f,
                atol=atol_f,
            )
            if cand_sol.success and np.all(np.isfinite(cand_sol.y)) and cand_sol.y.shape[1] == n_pts:
                sol = cand_sol
                break
            last_msg = str(cand_sol.message)
        except Exception as exc:
            last_msg = str(exc)

    if sol is None:
        raise RuntimeError(f"ode_solve_ivp ({scipy_method}) failed: {last_msg}")

    return np.column_stack([sol.t, sol.y.T])


def _first_crossing_time(t: np.ndarray, y: np.ndarray, level: float, direction: float) -> float:
    """Linearly interpolated first crossing time where y crosses `level` in `direction` (+1/-1)."""
    for i in range(len(t) - 1):
        d0 = (y[i] - level) * direction
        d1 = (y[i + 1] - level) * direction
        if d0 >= 0.0:
            return float(t[i])
        if d0 < 0.0 and d1 >= 0.0:
            denom = y[i + 1] - y[i]
            if abs(denom) < 1e-15:
                return float(t[i + 1])
            frac = (level - y[i]) / denom
            return float(t[i] + frac * (t[i + 1] - t[i]))
    return float("nan")


def step_metrics(t: Any, y: Any, settling_tol: Any = 0.02) -> dict[str, Any]:
    """Compute classical step-response quality metrics from time vector `t` and response `y`.

    Returns a dict with:
    - `steady_state`: final steady-state value (mean of last 5% samples, min 1 sample)
    - `rise_time`: 10% -> 90% rise time (same unit as `t` if Pint Quantity)
    - `settling_time`: time after which `|y - y_ss| <= settling_tol * |y_ss - y_0|`
    - `overshoot_pct`: percentage overshoot relative to step amplitude `|y_ss - y_0|`
    - `peak_value`, `peak_time`: peak amplitude and corresponding time
    """
    ureg = get_ureg()
    t_arr, t_u = _to_1d_float(t)
    y_arr, y_u = _to_1d_float(y)
    n = min(t_arr.size, y_arr.size)
    if n < 3:
        raise ValueError("step_metrics requires at least 3 samples in t and y.")
    t_arr = t_arr[:n]
    y_arr = y_arr[:n]

    if np.any(np.diff(t_arr) < 0.0):
        order = np.argsort(t_arr)
        t_arr = t_arr[order]
        y_arr = y_arr[order]

    tol = max(1e-6, min(0.5, _scalar_float(settling_tol)))
    tail_n = max(1, min(5, n // 20))
    y_ss = float(np.mean(y_arr[-tail_n:]))
    y0 = float(y_arr[0])
    step_amp = y_ss - y0
    direction = 1.0 if step_amp >= 0.0 else -1.0
    amp_abs = abs(step_amp)

    if amp_abs <= 1e-15:
        rise_t = 0.0
        settle_t = 0.0
        overshoot_pct = 0.0
        idx_peak = int(np.argmax(np.abs(y_arr)))
        peak_val = float(y_arr[idx_peak])
        peak_t = float(t_arr[idx_peak])
    else:
        lvl_10 = y0 + 0.1 * step_amp
        lvl_90 = y0 + 0.9 * step_amp
        t10 = _first_crossing_time(t_arr, y_arr, lvl_10, direction)
        t90 = _first_crossing_time(t_arr, y_arr, lvl_90, direction)
        rise_t = float(t90 - t10) if (math.isfinite(t10) and math.isfinite(t90)) else float("nan")

        # Peak in step direction
        shifted = (y_arr - y0) * direction
        idx_peak = int(np.argmax(shifted))
        peak_val = float(y_arr[idx_peak])
        peak_t = float(t_arr[idx_peak])
        overshoot_pct = max(0.0, float((shifted[idx_peak] - amp_abs) / amp_abs * 100.0))

        # Settling time: last sample outside +/- tol * |y_ss - y0| band
        band = tol * amp_abs
        outside = np.where(np.abs(y_arr - y_ss) > band)[0]
        if outside.size == 0:
            settle_t = float(t_arr[0])
        else:
            last_out = int(outside[-1])
            if last_out >= n - 1:
                settle_t = float(t_arr[-1])
            else:
                settle_t = float(t_arr[last_out + 1])

    def _wrap_t(v: float) -> Any:
        return ureg.Quantity(v, t_u) if t_u is not None else v

    def _wrap_y(v: float) -> Any:
        return ureg.Quantity(v, y_u) if y_u is not None else v

    return {
        "steady_state": _wrap_y(y_ss),
        "rise_time": _wrap_t(rise_t),
        "settling_time": _wrap_t(settle_t),
        "overshoot_pct": float(overshoot_pct),
        "peak_value": _wrap_y(peak_val),
        "peak_time": _wrap_t(peak_t),
    }


def hilbert_envelope(x: Any) -> Any:
    """Compute instantaneous amplitude envelope `|hilbert(x)|` of a 1D signal (preserving Pint units)."""
    ureg = get_ureg()
    x_arr, x_u = _to_1d_float(x)
    if x_arr.size < 2:
        raise ValueError("hilbert_envelope requires a signal with at least 2 samples.")
    analytic = sp_signal.hilbert(x_arr)
    env = np.abs(analytic).astype(float)
    return ureg.Quantity(env, x_u) if x_u is not None else env


def xcorr_lag(x: Any, y: Any, fs: Any = 1.0) -> dict[str, Any]:
    """Compute cross-correlation lag between signals `x` and `y` at sample rate `fs`.

    Positive `lag_samples` / `lag_time` means `y` lags behind `x` (i.e. `y[n] ≈ x[n - lag]`).
    Uses parabolic 3-point interpolation around the discrete peak for subsample precision.
    """
    ureg = get_ureg()
    x_arr, _ = _to_1d_float(x)
    y_arr, _ = _to_1d_float(y)
    if x_arr.size < 2 or y_arr.size < 2:
        raise ValueError("xcorr_lag requires signals with at least 2 samples.")

    fs_is_hz = False
    if isinstance(fs, pint.Quantity):
        try:
            fs_val = float(fs.to("Hz").magnitude)
            fs_is_hz = True
        except Exception:
            fs_val = float(fs.magnitude)
    else:
        fs_val = float(fs)
    if fs_val <= 0.0:
        raise ValueError("xcorr_lag requires positive sampling frequency fs.")

    x0 = x_arr - float(np.mean(x_arr))
    y0 = y_arr - float(np.mean(y_arr))
    denom = float(np.linalg.norm(x0) * np.linalg.norm(y0))
    if denom <= 1e-15:
        lag_time: Any = ureg.Quantity(0.0, "s") if fs_is_hz else 0.0
        return {
            "lag_samples": 0.0,
            "lag_time": lag_time,
            "corr_peak": 0.0,
            "fs": fs_val,
        }

    # correlate(y0, x0) peaks at lag = +d when y[n] = x[n - d]
    cc = sp_signal.correlate(y0, x0, mode="full") / denom
    lags = sp_signal.correlation_lags(y0.size, x0.size, mode="full")
    idx = int(np.argmax(cc))
    lag_s = float(lags[idx])
    peak_c = float(cc[idx])

    # Parabolic subsample refinement when peak is strictly interior
    if 0 < idx < len(cc) - 1:
        y_m, y_0, y_p = float(cc[idx - 1]), float(cc[idx]), float(cc[idx + 1])
        d_parab = y_m - 2.0 * y_0 + y_p
        if abs(d_parab) > 1e-12:
            delta = 0.5 * (y_m - y_p) / d_parab
            if abs(delta) <= 0.5:
                lag_s += delta
                peak_c = float(y_0 - 0.25 * (y_m - y_p) * delta)

    lag_t_val = lag_s / fs_val
    lag_time_out: Any = ureg.Quantity(lag_t_val, "s") if fs_is_hz else float(lag_t_val)
    return {
        "lag_samples": float(lag_s),
        "lag_time": lag_time_out,
        "corr_peak": float(min(1.0, max(-1.0, peak_c))),
        "fs": fs_val,
    }


def make_ode_signals_pro_builtins() -> dict[str, Any]:
    """Return stiff ODE & signal-diagnostics built-in functions for OpenMath worksheets."""
    return {
        "ode_solve_ivp": ode_solve_ivp,
        "step_metrics": step_metrics,
        "hilbert_envelope": hilbert_envelope,
        "xcorr_lag": xcorr_lag,
    }

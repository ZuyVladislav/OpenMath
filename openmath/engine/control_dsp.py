"""Industrial Control Systems (LTI transfer functions) & Digital Signal Processing (DSP).

Built strictly on NumPy and SciPy (`scipy.signal`, BSD-3) with Pint physical-unit support
(Hz/kHz/MHz, rad/s, s/ms) and zero GPL dependencies.

Control Systems (TAU):
- `tf_eval(num, den, w)` — frequency response G(j*w) at scalar or array angular/linear frequency
- `tf_bode(num, den, w_min, w_max, n=200)` — [w, mag_dB, phase_deg] Bode table
- `tf_nyquist(num, den, w_min, w_max, n=200)` — [w, Re(G), Im(G)] Nyquist table
- `tf_poles(den)` — poles of denominator polynomial
- `tf_zeros(num)` — zeros of numerator polynomial
- `tf_is_stable(den)` — 1 if all poles satisfy Re(p) < 0, else 0
- `tf_margins(num, den)` — [GM_dB, PM_deg, w_cg, w_cp] gain/phase stability margins
- `tf_step(num, den, t_end, n=200)` — [t, y(t)] unit step response
- `tf_step_info(num, den, t_end=None)` — [y_ss, rise_time, peak_time, overshoot_pct, settling_time]

Digital Signal Processing (DSP):
- Windows: `hanning(N)`, `hamming(N)`, `blackman(N)`, `kaiser(N, beta=14.0)`
- Zero-phase Butterworth IIR filters (`sosfiltfilt`, Pint Hz/kHz aware):
  `butter_lowpass`, `butter_highpass`, `butter_bandpass`
- Spectral & correlation: `psd_welch`, `convolve`, `xcorr`
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import optimize as sp_opt
from scipy import signal as sp_signal

from openmath.units import get_ureg


def _to_1d_float(val: Any) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    return np.atleast_1d(np.asarray(raw, dtype=float)).ravel()


def _to_scalar_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _freq_to_rad_s(val: Any) -> Any:
    """Convert frequency scalar/array to angular frequency in rad/s (supports Hz, kHz, rad/s, or bare numbers)."""
    if isinstance(val, pint.Quantity):
        u_dim = val.dimensionality
        ureg = get_ureg()
        # Check if angular frequency (rad/s) vs cyclic frequency (Hz = 1/s)
        u_str = str(val.units).lower()
        if "hertz" in u_str or u_str == "hz" or u_str.endswith("hz"):
            hz_val = val.to("Hz").magnitude
            return 2.0 * math.pi * hz_val
        if "radian" in u_str:
            return val.to("rad / s").magnitude
        if u_dim == ureg.Quantity(1.0, "1 / s").dimensionality:
            return val.to("1 / s").magnitude
        return val.to_base_units().magnitude
    return val


def _freq_to_hz(val: Any) -> float:
    """Convert sampling/cutoff frequency to scalar Hz (supports Pint Hz, kHz, MHz, rad/s)."""
    if isinstance(val, pint.Quantity):
        u_str = str(val.units).lower()
        if "radian" in u_str:
            return float(val.to("rad / s").magnitude) / (2.0 * math.pi)
        return float(val.to("Hz").magnitude)
    return float(val)


def _time_to_sec(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("s").magnitude)
    return float(val)


def _poly_clean(coeffs: Any) -> np.ndarray:
    arr = _to_1d_float(coeffs)
    if arr.size == 0:
        raise ValueError("Transfer function polynomial must be non-empty.")
    # Trim leading exact zeros unless all zero
    nz = np.flatnonzero(np.abs(arr) > 0.0)
    if nz.size == 0:
        return np.array([0.0], dtype=float)
    return arr[nz[0] :]


def _eval_tf_at_omega(num: np.ndarray, den: np.ndarray, omega: np.ndarray) -> np.ndarray:
    s = 1j * omega
    n_val = np.polyval(num, s)
    d_val = np.polyval(den, s)
    return n_val / d_val


# --- Control Systems (LTI Transfer Functions) ---


def tf_eval(num: Any, den: Any, w: Any) -> Any:
    """Evaluate transfer function frequency response G(j*w) at angular/cyclic frequency `w`."""
    b = _poly_clean(num)
    a = _poly_clean(den)
    w_raw = _freq_to_rad_s(w)
    is_scalar = np.isscalar(w_raw) or (isinstance(w_raw, np.ndarray) and w_raw.ndim == 0)
    w_arr = np.atleast_1d(np.asarray(w_raw, dtype=float))
    resp = _eval_tf_at_omega(b, a, w_arr)
    if is_scalar:
        c = complex(resp.ravel()[0])
        return float(c.real) if abs(c.imag) < 1e-13 else c
    return resp


def tf_bode(num: Any, den: Any, w_min: Any, w_max: Any, n: Any = 200) -> np.ndarray:
    """Compute Bode frequency response table `[w, mag_dB, phase_deg]` on log-spaced grid."""
    b = _poly_clean(num)
    a = _poly_clean(den)
    w1 = float(_freq_to_rad_s(w_min))
    w2 = float(_freq_to_rad_s(w_max))
    if w1 <= 0.0 or w2 <= w1:
        raise ValueError("tf_bode requires 0 < w_min < w_max.")
    n_pts = max(2, min(int(round(_to_scalar_float(n))), 10_000))
    w = np.logspace(math.log10(w1), math.log10(w2), n_pts)
    resp = _eval_tf_at_omega(b, a, w)
    mag_db = 20.0 * np.log10(np.maximum(np.abs(resp), 1e-300))
    phase_deg = np.degrees(np.unwrap(np.angle(resp)))
    return np.column_stack([w, mag_db, phase_deg])


def tf_nyquist(num: Any, den: Any, w_min: Any, w_max: Any, n: Any = 200) -> np.ndarray:
    """Compute Nyquist contour table `[w, Re(G(jw)), Im(G(jw))]` on log-spaced grid."""
    b = _poly_clean(num)
    a = _poly_clean(den)
    w1 = float(_freq_to_rad_s(w_min))
    w2 = float(_freq_to_rad_s(w_max))
    if w1 <= 0.0 or w2 <= w1:
        raise ValueError("tf_nyquist requires 0 < w_min < w_max.")
    n_pts = max(2, min(int(round(_to_scalar_float(n))), 10_000))
    w = np.logspace(math.log10(w1), math.log10(w2), n_pts)
    resp = _eval_tf_at_omega(b, a, w)
    return np.column_stack([w, np.real(resp), np.imag(resp)])


def tf_poles(den: Any) -> np.ndarray:
    """Compute poles (roots of denominator polynomial `den`)."""
    a = _poly_clean(den)
    if a.size <= 1:
        return np.array([], dtype=float)
    roots = np.roots(a)
    if np.all(np.abs(np.imag(roots)) < 1e-10):
        return np.sort(np.real(roots))
    order = np.argsort(np.real(roots))
    return roots[order]


def tf_zeros(num: Any) -> np.ndarray:
    """Compute zeros (roots of numerator polynomial `num`)."""
    b = _poly_clean(num)
    if b.size <= 1:
        return np.array([], dtype=float)
    roots = np.roots(b)
    if np.all(np.abs(np.imag(roots)) < 1e-10):
        return np.sort(np.real(roots))
    order = np.argsort(np.real(roots))
    return roots[order]


def tf_is_stable(den: Any) -> int:
    """Return 1 if the continuous-time denominator is Hurwitz stable (all Re(p) < 0), else 0."""
    a = _poly_clean(den)
    if a.size <= 1:
        return 1 if abs(a[0]) > 0.0 else 0
    roots = np.roots(a)
    return 1 if bool(np.all(np.real(roots) < -1e-12)) else 0


def tf_margins(num: Any, den: Any) -> np.ndarray:
    """Compute stability margins `[GM_dB, PM_deg, w_cg, w_cp]` for open-loop LTI G(s) = num(s)/den(s).

    - `GM_dB`: gain margin in dB at phase-crossover frequency `w_cg` (phase = -180 deg); `inf` if none.
    - `PM_deg`: phase margin in degrees at gain-crossover frequency `w_cp` (|G(jw)| = 1); `inf` if none.
    - `w_cg`: phase-crossover angular frequency (rad/s); `nan` if none.
    - `w_cp`: gain-crossover angular frequency (rad/s); `nan` if none.
    """
    b = _poly_clean(num)
    a = _poly_clean(den)

    # Determine adaptive frequency sweep covering all dynamic features (poles/zeros)
    nz_roots = []
    for poly in (b, a):
        if poly.size > 1:
            for r in np.roots(poly):
                mag_r = abs(r)
                if mag_r > 1e-9:
                    nz_roots.append(mag_r)
    w_lo = min(1e-4, min(nz_roots) * 1e-3) if nz_roots else 1e-4
    w_hi = max(1e5, max(nz_roots) * 1e3) if nz_roots else 1e5
    w_grid = np.logspace(math.log10(w_lo), math.log10(w_hi), 4000)
    resp = _eval_tf_at_omega(b, a, w_grid)
    mags = np.abs(resp)
    # Use unwrapped phase in degrees, anchored near 0 / -90*k at low frequency
    ph_rad = np.unwrap(np.angle(resp))
    ph_deg = np.degrees(ph_rad)

    # 1. Gain-crossover frequency w_cp where log(|G(jw)|) = 0 -> Phase Margin
    log_mag = np.log10(np.maximum(mags, 1e-300))
    pm_best = math.inf
    w_cp_best = math.nan
    for idx in range(len(w_grid) - 1):
        y0, y1 = log_mag[idx], log_mag[idx + 1]
        if y0 == 0.0 or (y0 * y1 < 0.0):
            try:
                w_cross = float(
                    sp_opt.brentq(
                        lambda ww: math.log10(max(abs(_eval_tf_at_omega(b, a, np.array([ww]))[0]), 1e-300)),
                        float(w_grid[idx]),
                        float(w_grid[idx + 1]),
                        xtol=1e-10,
                    )
                )
            except Exception:
                w_cross = 0.5 * (float(w_grid[idx]) + float(w_grid[idx + 1]))
            g_c = _eval_tf_at_omega(b, a, np.array([w_cross]))[0]
            ang_deg = math.degrees(math.atan2(g_c.imag, g_c.real))
            # Wrap into (-360, 0] for standard phase margin 180 + phase
            if ang_deg > 0.0:
                ang_deg -= 360.0
            pm_cand = 180.0 + ang_deg
            if pm_cand < pm_best:
                pm_best = pm_cand
                w_cp_best = w_cross

    # 2. Phase-crossover frequency w_cg where Im(G(jw)) = 0 and Re(G(jw)) < 0 -> Gain Margin
    imag_g = np.imag(resp)
    real_g = np.real(resp)
    gm_db_best = math.inf
    w_cg_best = math.nan
    for idx in range(len(w_grid) - 1):
        im0, im1 = imag_g[idx], imag_g[idx + 1]
        if (im0 == 0.0 or (im0 * im1 < 0.0)) and (real_g[idx] < 0.0 or real_g[idx + 1] < 0.0):
            try:
                w_cross = float(
                    sp_opt.brentq(
                        lambda ww: float(np.imag(_eval_tf_at_omega(b, a, np.array([ww]))[0])),
                        float(w_grid[idx]),
                        float(w_grid[idx + 1]),
                        xtol=1e-10,
                    )
                )
            except Exception:
                w_cross = 0.5 * (float(w_grid[idx]) + float(w_grid[idx + 1]))
            g_c = _eval_tf_at_omega(b, a, np.array([w_cross]))[0]
            if g_c.real < -1e-15:
                mag_c = abs(g_c)
                gm_db = -20.0 * math.log10(mag_c)
                if gm_db < gm_db_best:
                    gm_db_best = gm_db
                    w_cg_best = w_cross

    return np.array([gm_db_best, pm_best, w_cg_best, w_cp_best], dtype=float)


def tf_step(num: Any, den: Any, t_end: Any, n: Any = 200) -> np.ndarray:
    """Compute unit step response table `[t, y(t)]` for continuous-time LTI system."""
    b = _poly_clean(num)
    a = _poly_clean(den)
    tf_end = _time_to_sec(t_end)
    if tf_end <= 0.0:
        raise ValueError("tf_step requires t_end > 0.")
    n_pts = max(2, min(int(round(_to_scalar_float(n))), 10_000))
    t_vec = np.linspace(0.0, tf_end, n_pts)
    sys = sp_signal.TransferFunction(b, a)
    t_out, y_out = sp_signal.step(sys, T=t_vec)
    return np.column_stack([t_out, y_out])


def tf_step_info(num: Any, den: Any, t_end: Any = None) -> np.ndarray:
    """Compute step-response metrics `[y_ss, rise_time, peak_time, overshoot_pct, settling_time]`.

    Uses 10%–90% rise time and 2% settling-time band.
    """
    b = _poly_clean(num)
    a = _poly_clean(den)
    if t_end is not None:
        tf_end = _time_to_sec(t_end)
    else:
        poles = np.roots(a) if a.size > 1 else np.array([-1.0])
        neg_re = [abs(float(np.real(p))) for p in poles if float(np.real(p)) < -1e-9]
        slowest = min(neg_re) if neg_re else 1.0
        tf_end = max(5.0, min(500.0, 14.0 / slowest))

    tbl = tf_step(b, a, tf_end, n=1200)
    t = tbl[:, 0]
    y = tbl[:, 1]
    # Steady-state value: DC gain b[-1]/a[-1] when stable and a[-1] != 0, else final sample
    if tf_is_stable(a) and abs(a[-1]) > 1e-15:
        y_ss = float(b[-1] / a[-1])
    else:
        y_ss = float(y[-1])

    sign_ss = 1.0 if y_ss >= 0.0 else -1.0
    y_norm = y * sign_ss
    ss_mag = abs(y_ss)

    # Peak value and peak time
    idx_peak = int(np.argmax(y_norm))
    y_peak = float(y_norm[idx_peak])
    peak_time = float(t[idx_peak])
    overshoot_pct = max(0.0, 100.0 * (y_peak - ss_mag) / ss_mag) if ss_mag > 1e-12 else 0.0

    # Rise time (10% to 90% of y_ss)
    rise_time = math.nan
    if ss_mag > 1e-12:
        i10 = np.flatnonzero(y_norm >= 0.1 * ss_mag)
        i90 = np.flatnonzero(y_norm >= 0.9 * ss_mag)
        if i10.size > 0 and i90.size > 0:
            t10 = float(t[i10[0]])
            t90 = float(t[i90[0]])
            if i10[0] > 0:
                k = i10[0]
                dy = y_norm[k] - y_norm[k - 1]
                if abs(dy) > 1e-15:
                    t10 = float(t[k - 1] + (0.1 * ss_mag - y_norm[k - 1]) / dy * (t[k] - t[k - 1]))
            if i90[0] > 0:
                k = i90[0]
                dy = y_norm[k] - y_norm[k - 1]
                if abs(dy) > 1e-15:
                    t90 = float(t[k - 1] + (0.9 * ss_mag - y_norm[k - 1]) / dy * (t[k] - t[k - 1]))
            rise_time = max(0.0, t90 - t10)

    # 2% settling time: last time |y(t) - y_ss| > 0.02 * |y_ss|
    settling_time = float(t[-1])
    if ss_mag > 1e-12:
        outside = np.flatnonzero(np.abs(y - y_ss) > 0.02 * ss_mag)
        if outside.size == 0:
            settling_time = 0.0
        elif outside[-1] + 1 < len(t):
            settling_time = float(t[outside[-1] + 1])
        else:
            settling_time = float(t[-1])

    return np.array([y_ss, rise_time, peak_time, overshoot_pct, settling_time], dtype=float)


# --- Digital Signal Processing (DSP) ---


def hanning_fn(n: Any) -> np.ndarray:
    m = max(1, int(round(_to_scalar_float(n))))
    return np.hanning(m)


def hamming_fn(n: Any) -> np.ndarray:
    m = max(1, int(round(_to_scalar_float(n))))
    return np.hamming(m)


def blackman_fn(n: Any) -> np.ndarray:
    m = max(1, int(round(_to_scalar_float(n))))
    return np.blackman(m)


def kaiser_fn(n: Any, beta: Any = 14.0) -> np.ndarray:
    m = max(1, int(round(_to_scalar_float(n))))
    return np.kaiser(m, float(_to_scalar_float(beta)))


def _butter_filter(sig: Any, wn: Any, fs: Any, btype: str, order: Any = 4) -> Any:
    ureg = get_ureg()
    sig_u = sig.units if isinstance(sig, pint.Quantity) else None
    arr = _to_1d_float(sig)
    fs_hz = _freq_to_hz(fs)
    nyq = 0.5 * fs_hz
    if nyq <= 0.0:
        raise ValueError("Sampling frequency fs must be positive.")
    ord_i = max(1, int(round(_to_scalar_float(order))))
    if isinstance(wn, tuple):
        f_lo = _freq_to_hz(wn[0])
        f_hi = _freq_to_hz(wn[1])
        if not (0.0 < f_lo < f_hi < nyq):
            raise ValueError(f"Bandpass cutoffs must satisfy 0 < f_lo < f_hi < fs/2 ({nyq} Hz).")
        wn_norm: Any = [f_lo / nyq, f_hi / nyq]
    else:
        fc_hz = _freq_to_hz(wn)
        if not (0.0 < fc_hz < nyq):
            raise ValueError(f"Cutoff frequency {fc_hz} Hz must lie in (0, fs/2={nyq} Hz).")
        wn_norm = fc_hz / nyq
    sos = sp_signal.butter(ord_i, wn_norm, btype=btype, output="sos")
    padlen = min(3 * (2 * sos.shape[0] + 1), max(0, arr.size - 1))
    out = sp_signal.sosfiltfilt(sos, arr, padlen=padlen)
    return ureg.Quantity(out, sig_u) if sig_u is not None else out


def butter_lowpass(sig: Any, fc: Any, fs: Any, order: Any = 4) -> Any:
    """Zero-phase Butterworth low-pass filter (`sosfiltfilt`, Pint Hz/kHz & signal-unit aware)."""
    return _butter_filter(sig, fc, fs, btype="low", order=order)


def butter_highpass(sig: Any, fc: Any, fs: Any, order: Any = 4) -> Any:
    """Zero-phase Butterworth high-pass filter (`sosfiltfilt`, Pint Hz/kHz & signal-unit aware)."""
    return _butter_filter(sig, fc, fs, btype="high", order=order)


def butter_bandpass(sig: Any, f_lo: Any, f_hi: Any, fs: Any, order: Any = 4) -> Any:
    """Zero-phase Butterworth band-pass filter (`sosfiltfilt`, Pint Hz/kHz & signal-unit aware)."""
    return _butter_filter(sig, (f_lo, f_hi), fs, btype="band", order=order)


def psd_welch(sig: Any, fs: Any, nperseg: Any = 256) -> np.ndarray:
    """Welch power spectral density estimate returning `[freq_Hz, PSD]`."""
    arr = _to_1d_float(sig)
    fs_hz = _freq_to_hz(fs)
    nseg = max(8, min(int(round(_to_scalar_float(nperseg))), arr.size))
    freqs, pxx = sp_signal.welch(arr, fs=fs_hz, nperseg=nseg)
    return np.column_stack([freqs, pxx])


def convolve_fn(a: Any, b: Any, mode: str = "full") -> Any:
    """Discrete linear 1D convolution preserving Pint physical units."""
    ureg = get_ureg()
    ua = a.units if isinstance(a, pint.Quantity) else None
    ub = b.units if isinstance(b, pint.Quantity) else None
    out = np.convolve(_to_1d_float(a), _to_1d_float(b), mode=str(mode))
    if ua is not None and ub is not None:
        return ureg.Quantity(out, ua * ub)
    if ua is not None:
        return ureg.Quantity(out, ua)
    if ub is not None:
        return ureg.Quantity(out, ub)
    return out


def xcorr_fn(a: Any, b: Any = None) -> Any:
    """Cross-correlation of 1D signals `a` and `b` (or autocorrelation if `b` is omitted)."""
    ureg = get_ureg()
    b_in = a if b is None else b
    ua = a.units if isinstance(a, pint.Quantity) else None
    ub = b_in.units if isinstance(b_in, pint.Quantity) else None
    out = np.correlate(_to_1d_float(a), _to_1d_float(b_in), mode="full")
    if ua is not None and ub is not None:
        return ureg.Quantity(out, ua * ub)
    if ua is not None:
        return ureg.Quantity(out, ua)
    if ub is not None:
        return ureg.Quantity(out, ub)
    return out


def make_control_dsp_builtins() -> dict[str, Any]:
    """Return Control Systems & DSP built-in functions dictionary."""
    return {
        # Control Systems (TAU)
        "tf_eval": tf_eval,
        "tf_bode": tf_bode,
        "tf_nyquist": tf_nyquist,
        "tf_poles": tf_poles,
        "tf_zeros": tf_zeros,
        "tf_is_stable": tf_is_stable,
        "tf_margins": tf_margins,
        "tf_step": tf_step,
        "tf_step_info": tf_step_info,
        # Digital Signal Processing (DSP)
        "hanning": hanning_fn,
        "hamming": hamming_fn,
        "blackman": blackman_fn,
        "kaiser": kaiser_fn,
        "butter_lowpass": butter_lowpass,
        "butter_highpass": butter_highpass,
        "butter_bandpass": butter_bandpass,
        "psd_welch": psd_welch,
        "convolve": convolve_fn,
        "xcorr": xcorr_fn,
    }

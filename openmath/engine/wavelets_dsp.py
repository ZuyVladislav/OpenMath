"""Wavelets (DWT/IDWT) and Digital Signal Processing (FIR/IIR/Butterworth/Chebyshev/PSD) for OpenMath.

Pure Apache-2.0 implementation built on NumPy and SciPy (`scipy.signal`):
- `dwt` / `idwt` (aliases `wave` / `iwave`): orthogonal discrete wavelet transform (`haar`, `db2`, `db4`, `db6`, `sym4`)
- `fir` / `fir_coeffs`: windowed-sinc FIR filter design and filtering
- `iir`: direct IIR digital filter (`lfilter` / zero-phase `filtfilt`)
- `butter`: Butterworth digital lowpass/highpass/bandpass/bandstop filter (SOS zero-phase)
- `cheby`: Chebyshev Type I/II digital filter (SOS zero-phase)
- `psd`: Welch Power Spectral Density returning a 2-column `[freq_Hz, Pxx]` matrix
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import signal as sp_signal

from openmath.units import get_ureg

# Orthonormal scaling (low-pass decomposition) filters h[n], normalized so sum(h^2) = 1
_WAVELET_LOWPASS: dict[str, tuple[float, ...]] = {
    "haar": (1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0)),
    "db1": (1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0)),
    "db2": (
        (1.0 + math.sqrt(3.0)) / (4.0 * math.sqrt(2.0)),
        (3.0 + math.sqrt(3.0)) / (4.0 * math.sqrt(2.0)),
        (3.0 - math.sqrt(3.0)) / (4.0 * math.sqrt(2.0)),
        (1.0 - math.sqrt(3.0)) / (4.0 * math.sqrt(2.0)),
    ),
    "db4": (
        0.2303778133088965,
        0.7148465705529157,
        0.6308807679298589,
        -0.027983769416859854,
        -0.18703481171909309,
        0.030841381835560764,
        0.0328830116668852,
        -0.010597401785069032,
    ),
    "db6": (
        0.11154074335010947,
        0.49462389039845306,
        0.7511339080210954,
        0.31525035170919763,
        -0.22626469396543983,
        -0.12976686756726194,
        0.09750160558732304,
        0.027522865530305727,
        -0.03158203931748603,
        0.0005538422011614961,
        0.004777257510945511,
        -0.0010773010853084796,
    ),
    "sym4": (
        -0.07576571478927333,
        -0.02963552764599851,
        0.49761866763201545,
        0.8037387518059161,
        0.29785779560527736,
        -0.09921954357684722,
        -0.012603967262037833,
        0.0322231006040427,
    ),
}


def _strip_signal(x: Any) -> tuple[np.ndarray, Any | None]:
    unit = None
    raw = x
    if isinstance(x, pint.Quantity):
        unit = x.units
        raw = x.magnitude
    arr = np.asarray(raw, dtype=float).ravel()
    if arr.size == 0:
        raise ValueError("Signal vector cannot be empty")
    return arr, unit


def _to_hz(val: Any) -> np.ndarray | float:
    """Convert scalar or 2-element cutoff frequency / sample rate to Hz float(s)."""
    if isinstance(val, pint.Quantity):
        try:
            q = val.to("Hz")
            mag = q.magnitude
        except Exception:
            mag = val.magnitude
        arr = np.asarray(mag, dtype=float).ravel()
    else:
        arr = np.asarray(val, dtype=float).ravel()
    if arr.size == 1:
        return float(arr[0])
    return arr


def _normalize_btype(btype: str) -> str:
    b = str(btype).strip().lower()
    aliases = {
        "low": "lowpass",
        "lowpass": "lowpass",
        "lp": "lowpass",
        "high": "highpass",
        "highpass": "highpass",
        "hp": "highpass",
        "band": "bandpass",
        "bandpass": "bandpass",
        "bp": "bandpass",
        "stop": "bandstop",
        "bandstop": "bandstop",
        "notch": "bandstop",
        "bs": "bandstop",
    }
    if b not in aliases:
        raise ValueError(f"Unsupported filter type {btype!r} (expected low/high/bandpass/bandstop)")
    return aliases[b]


def _wavelet_filters(wavelet: str) -> tuple[np.ndarray, np.ndarray]:
    key = str(wavelet).strip().lower()
    if key not in _WAVELET_LOWPASS:
        supported = ", ".join(sorted(_WAVELET_LOWPASS))
        raise ValueError(f"Unsupported wavelet {wavelet!r} (supported: {supported})")
    h = np.asarray(_WAVELET_LOWPASS[key], dtype=float)
    # Quadrature mirror high-pass filter: g[k] = (-1)^k * h[L - 1 - k]
    L = h.size
    g = np.array([((-1.0) ** k) * h[L - 1 - k] for k in range(L)], dtype=float)
    return h, g


def _build_orthogonal_dwt_matrix(n: int, h: np.ndarray, g: np.ndarray) -> np.ndarray:
    """Build exact n x n periodic orthogonal DWT matrix W (rows 0..n/2-1 = cA, rows n/2..n-1 = cD)."""
    half = n // 2
    L = h.size
    W = np.zeros((n, n), dtype=float)
    for r in range(half):
        base = 2 * r
        for k in range(L):
            col = (base + k) % n
            W[r, col] += h[k]
            W[half + r, col] += g[k]
    return W


def dwt(x: Any, wavelet: str = "haar") -> Any:
    """Compute 1-level orthonormal Discrete Wavelet Transform `[cA | cD]` (`haar`, `db2`, `db4`, `db6`, `sym4`).

    Returns a concatenated 1D vector `[cA, cD]` of even length `N` (Mathcad `wave` compatible),
    preserving exact inverse reconstruction via `idwt`.
    """
    arr, unit = _strip_signal(x)
    h, g = _wavelet_filters(wavelet)
    if arr.size % 2 != 0:
        arr = np.append(arr, arr[-1])
    n = arr.size
    half = n // 2
    L = h.size
    # Fast O(N*L) periodic orthogonal convolution with downsampling by 2
    cA = np.zeros(half, dtype=float)
    cD = np.zeros(half, dtype=float)
    idx_even = np.arange(0, n, 2)
    for k in range(L):
        shifted = arr[(idx_even + k) % n]
        cA += h[k] * shifted
        cD += g[k] * shifted
    out = np.concatenate([cA, cD])
    return get_ureg().Quantity(out, unit) if unit is not None else out


def idwt(c: Any, cD: Any = None, wavelet: str = "haar") -> Any:
    """Compute 1-level inverse orthonormal Discrete Wavelet Transform from `[cA | cD]` or `(cA, cD)`."""
    if cD is not None and isinstance(cD, str):
        # Support positional call idwt(coeffs, "db4")
        wavelet = cD
        cD = None

    c_arr, unit = _strip_signal(c)
    if cD is not None:
        d_arr, _ = _strip_signal(cD)
        if c_arr.size != d_arr.size:
            raise ValueError(f"idwt(cA, cD) requires equal lengths, got {c_arr.size} and {d_arr.size}")
        cA_vec, cD_vec = c_arr, d_arr
    else:
        if c_arr.size % 2 != 0:
            raise ValueError(f"idwt concatenated coefficient vector must have even length, got {c_arr.size}")
        half = c_arr.size // 2
        cA_vec, cD_vec = c_arr[:half], c_arr[half:]

    h, g = _wavelet_filters(wavelet)
    half = cA_vec.size
    n = 2 * half
    L = h.size
    # Exact transpose W^T * [cA; cD] since W is orthogonal
    out = np.zeros(n, dtype=float)
    idx_even = np.arange(0, n, 2)
    for k in range(L):
        cols = (idx_even + k) % n
        np.add.at(out, cols, h[k] * cA_vec + g[k] * cD_vec)
    return get_ureg().Quantity(out, unit) if unit is not None else out


def fir_coeffs(
    cutoff: Any,
    fs: Any = 1.0,
    numtaps: Any = 31,
    btype: str = "low",
    window: str = "hamming",
) -> np.ndarray:
    """Design FIR filter tap coefficients `b` using the window method (`scipy.signal.firwin`)."""
    ntaps = int(round(float(numtaps.magnitude if isinstance(numtaps, pint.Quantity) else numtaps)))
    if ntaps < 3:
        raise ValueError("fir_coeffs requires numtaps >= 3")
    fs_hz = float(_to_hz(fs))
    if fs_hz <= 0.0:
        raise ValueError("Sampling frequency fs must be positive")
    fc = _to_hz(cutoff)
    bt = _normalize_btype(btype)
    # Odd tap count required by firwin when Nyquist gain is non-zero (highpass / bandstop)
    if bt in ("highpass", "bandstop") and ntaps % 2 == 0:
        ntaps += 1
    b = sp_signal.firwin(ntaps, fc, window=str(window), pass_zero=bt, fs=fs_hz)
    return np.asarray(b, dtype=float)


def fir(
    x: Any,
    cutoff: Any,
    fs: Any = 1.0,
    numtaps: Any = 31,
    btype: str = "low",
    window: str = "hamming",
) -> Any:
    """Filter 1D signal `x` with a windowed-sinc FIR filter (zero-phase when signal length permits)."""
    arr, unit = _strip_signal(x)
    b = fir_coeffs(cutoff=cutoff, fs=fs, numtaps=numtaps, btype=btype, window=window)
    padlen = 3 * len(b)
    if arr.size > padlen:
        y = sp_signal.filtfilt(b, [1.0], arr)
    else:
        y = sp_signal.lfilter(b, [1.0], arr)
    y = np.asarray(y, dtype=float)
    return get_ureg().Quantity(y, unit) if unit is not None else y


def iir(x: Any, b: Any, a: Any, zero_phase: Any = False) -> Any:
    """Filter 1D signal `x` using IIR transfer function coefficients `b` (numerator) and `a` (denominator)."""
    arr, unit = _strip_signal(x)
    b_arr = np.asarray(b.magnitude if isinstance(b, pint.Quantity) else b, dtype=float).ravel()
    a_arr = np.asarray(a.magnitude if isinstance(a, pint.Quantity) else a, dtype=float).ravel()
    if b_arr.size == 0 or a_arr.size == 0:
        raise ValueError("iir requires non-empty filter coefficients b and a")
    zp = bool(zero_phase.magnitude if isinstance(zero_phase, pint.Quantity) else zero_phase)
    padlen = 3 * max(len(b_arr), len(a_arr))
    if zp and arr.size > padlen:
        y = sp_signal.filtfilt(b_arr, a_arr, arr)
    else:
        y = sp_signal.lfilter(b_arr, a_arr, arr)
    y = np.asarray(y, dtype=float)
    return get_ureg().Quantity(y, unit) if unit is not None else y


def butter(
    x: Any,
    cutoff: Any,
    fs: Any = 1.0,
    order: Any = 4,
    btype: str = "low",
) -> Any:
    """Apply a digital Butterworth filter (`low`/`high`/`bandpass`/`bandstop`) in numerically stable SOS form."""
    arr, unit = _strip_signal(x)
    ord_i = int(round(float(order.magnitude if isinstance(order, pint.Quantity) else order)))
    if ord_i < 1 or ord_i > 20:
        raise ValueError(f"butter order must be in [1, 20], got {ord_i}")
    fs_hz = float(_to_hz(fs))
    if fs_hz <= 0.0:
        raise ValueError("Sampling frequency fs must be positive")
    fc = _to_hz(cutoff)
    bt = _normalize_btype(btype)
    sos = sp_signal.butter(ord_i, fc, btype=bt, fs=fs_hz, output="sos")
    padlen = 3 * (2 * sos.shape[0] + 1)
    if arr.size > padlen:
        y = sp_signal.sosfiltfilt(sos, arr)
    else:
        y = sp_signal.sosfilt(sos, arr)
    y = np.asarray(y, dtype=float)
    return get_ureg().Quantity(y, unit) if unit is not None else y


def cheby(
    x: Any,
    cutoff: Any,
    fs: Any = 1.0,
    order: Any = 4,
    rp: Any = 1.0,
    btype: str = "low",
    kind: Any = 1,
) -> Any:
    """Apply a digital Chebyshev Type I (`kind=1`, ripple `rp` dB) or Type II (`kind=2`, stopband `rp` dB) filter."""
    arr, unit = _strip_signal(x)
    ord_i = int(round(float(order.magnitude if isinstance(order, pint.Quantity) else order)))
    rp_f = float(rp.magnitude if isinstance(rp, pint.Quantity) else rp)
    kind_i = int(round(float(kind.magnitude if isinstance(kind, pint.Quantity) else kind)))
    if ord_i < 1 or ord_i > 20:
        raise ValueError(f"cheby order must be in [1, 20], got {ord_i}")
    if rp_f <= 0.0:
        raise ValueError("cheby ripple/attenuation rp must be positive (in dB)")
    fs_hz = float(_to_hz(fs))
    if fs_hz <= 0.0:
        raise ValueError("Sampling frequency fs must be positive")
    fc = _to_hz(cutoff)
    bt = _normalize_btype(btype)
    if kind_i == 1:
        sos = sp_signal.cheby1(ord_i, rp_f, fc, btype=bt, fs=fs_hz, output="sos")
    elif kind_i == 2:
        sos = sp_signal.cheby2(ord_i, rp_f, fc, btype=bt, fs=fs_hz, output="sos")
    else:
        raise ValueError(f"cheby kind must be 1 or 2, got {kind_i}")
    padlen = 3 * (2 * sos.shape[0] + 1)
    if arr.size > padlen:
        y = sp_signal.sosfiltfilt(sos, arr)
    else:
        y = sp_signal.sosfilt(sos, arr)
    y = np.asarray(y, dtype=float)
    return get_ureg().Quantity(y, unit) if unit is not None else y


def psd(x: Any, fs: Any = 1.0, nperseg: Any = None) -> np.ndarray:
    """Estimate Power Spectral Density via Welch's method; returns N x 2 matrix `[freq_Hz, Pxx]`."""
    arr, _ = _strip_signal(x)
    fs_hz = float(_to_hz(fs))
    if fs_hz <= 0.0:
        raise ValueError("Sampling frequency fs must be positive")
    if nperseg is None:
        seg = min(256, arr.size)
    else:
        seg = int(round(float(nperseg.magnitude if isinstance(nperseg, pint.Quantity) else nperseg)))
        seg = max(4, min(seg, arr.size))
    freqs, pxx = sp_signal.welch(arr, fs=fs_hz, nperseg=seg)
    return np.column_stack([np.asarray(freqs, dtype=float), np.asarray(pxx, dtype=float)])


def make_wavelets_dsp_builtins() -> dict[str, Any]:
    """Return Wavelets and DSP builtins for the OpenMath evaluation environment."""
    return {
        "dwt": dwt,
        "idwt": idwt,
        "wave": dwt,
        "iwave": idwt,
        "fir": fir,
        "fir_coeffs": fir_coeffs,
        "iir": iir,
        "butter": butter,
        "cheby": cheby,
        "psd": psd,
    }

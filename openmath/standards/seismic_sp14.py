"""Seismic design loads per SP 14.13330.2018 (spectral method, Russian Federation) with Pint units.

Provides:
- Dynamic amplification factor `sp14_beta(T, soil='II')` (SP 14.13330 §5.6, categories I, II, III)
- Design seismic horizontal force `sp14_seismic_force(m, T, intensity=8, soil='II', K1=0.25, K0=1.0, eta=1.0)` [kN]
- Design acceleration response spectrum table `sp14_response_spectrum(T_list, intensity=8, soil='II')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pint

from openmath.units import get_ureg

# SP 14.13330.2018 Table 4.1: design peak ground acceleration A (fraction of g) by seismic intensity (MSK-64)
_INTENSITY_A: dict[int, float] = {
    7: 0.10,
    8: 0.20,
    9: 0.40,
}

# SP 14.13330.2018 §5.6: spectral curve corner periods T1, T2 [s] and plateau height beta_max
# Soil categories I, II: beta_max = 2.5, T1 = 0.1 s, T2 = 0.4 s
# Soil category III:     beta_max = 2.5, T1 = 0.1 s, T2 = 0.8 s
_SOIL_PARAMS: dict[str, tuple[float, float, float]] = {
    "I":   (0.1, 0.4, 2.5),
    "II":  (0.1, 0.4, 2.5),
    "III": (0.1, 0.8, 2.5),
}

_SOIL_ALIASES: dict[str, str] = {
    "1": "I", "i": "I",
    "2": "II", "ii": "II",
    "3": "III", "iii": "III",
}

_G0 = 9.80665  # m/s^2


def _norm_soil(soil: Any) -> str:
    if isinstance(soil, pint.Quantity):
        soil = soil.magnitude
    if isinstance(soil, float) and soil.is_integer():
        raw = str(int(soil))
    else:
        raw = str(soil).strip().lower()
    key = _SOIL_ALIASES.get(raw)
    if key is None:
        raise KeyError(f"SP 14.13330 soil category '{soil}' invalid. Expected 'I', 'II', or 'III' (or 1, 2, 3).")
    return key


def _norm_intensity(intensity: Any) -> int:
    if isinstance(intensity, pint.Quantity):
        intensity = intensity.magnitude
    val = int(round(float(intensity)))
    if val not in _INTENSITY_A:
        raise KeyError(f"SP 14.13330 seismic intensity '{intensity}' unsupported. Expected 7, 8, or 9.")
    return val


def _to_sec(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("s").magnitude)
    return float(val)


def _to_kg(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("kg").magnitude)
    # Bare number: interpret in tonnes if small? Standard SI in OpenMath is kg (or Pint 't'/'kg')
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def sp14_beta(T: Any, soil: Any = "II") -> float:
    """Compute SP 14.13330.2018 §5.6 dynamic amplification factor beta(T) (dimensionless).

    Args:
        T: Fundamental natural period of vibration (Pint time or seconds).
        soil: Soil category 'I', 'II', or 'III' (or 1, 2, 3).
    """
    t_s = _to_sec(T)
    if t_s < 0:
        raise ValueError("Natural period T must be non-negative.")
    s_key = _norm_soil(soil)
    t1, t2, b_max = _SOIL_PARAMS[s_key]

    if t_s <= t1:
        val = 1.0 + 15.0 * t_s
    elif t_s <= t2:
        val = b_max
    else:
        # Descending branch: beta(T) = beta_max * (T2 / T)^0.5, bounded below by 0.8 (SP 14 §5.6)
        val = max(0.8, b_max * ((t2 / t_s) ** 0.5))
    return round(float(val), 6)


def sp14_seismic_force(
    m: Any,
    T: Any,
    intensity: Any = 8,
    soil: Any = "II",
    K1: Any = 0.25,
    K0: Any = 1.0,
    eta: Any = 1.0,
) -> pint.Quantity:
    """Compute design horizontal seismic force S_ik [kN] per SP 14.13330.2018 §5.5.

    Formula: ``S = K0 * K1 * Q * A * beta(T) * eta``, where ``Q = m * g``.

    Args:
        m: Concentrated mass (Pint mass e.g. '50 t' or '50000 kg'; bare float in kg).
        T: Mode natural period (Pint time or seconds).
        intensity: Site seismicity 7, 8, or 9 (MSK-64).
        soil: Soil category 'I', 'II', or 'III'.
        K1: Structural ductility/damage reduction factor (default 0.25).
        K0: Building importance factor (default 1.0).
        eta: Mode shape coefficient eta_ik (default 1.0).
    """
    m_kg = _to_kg(m)
    if m_kg < 0:
        raise ValueError("Seismic mass m must be non-negative.")
    a_g = _INTENSITY_A[_norm_intensity(intensity)]
    beta = sp14_beta(T, soil=soil)
    k1_f = _to_float(K1)
    k0_f = _to_float(K0)
    eta_f = _to_float(eta)

    q_n = m_kg * _G0
    s_kn = (k0_f * k1_f * q_n * a_g * beta * eta_f) / 1000.0
    return get_ureg().Quantity(s_kn, "kN")


def sp14_response_spectrum(
    T_values: Any,
    intensity: Any = 8,
    soil: Any = "II",
    K1: Any = 1.0,
    K0: Any = 1.0,
) -> list[float]:
    """Compute design spectral accelerations S_a(T) [m/s^2] for a vector of periods T [s]."""
    a_g = _INTENSITY_A[_norm_intensity(intensity)]
    s_key = _norm_soil(soil)
    k1_f = _to_float(K1)
    k0_f = _to_float(K0)

    if isinstance(T_values, pint.Quantity):
        t_arr = np.atleast_1d(np.asarray(T_values.to("s").magnitude, dtype=float))
    elif isinstance(T_values, (list, tuple, np.ndarray)):
        t_arr = np.atleast_1d(np.asarray(T_values, dtype=float)).ravel()
    else:
        t_arr = np.asarray([float(T_values)], dtype=float)

    out: list[float] = []
    for t_s in t_arr:
        beta = sp14_beta(float(t_s), soil=s_key)
        sa = k0_f * k1_f * a_g * _G0 * beta
        out.append(round(float(sa), 4))
    return out

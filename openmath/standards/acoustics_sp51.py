"""Architectural & industrial acoustics per SP 51.13330.2011 (noise protection) with Pint units.

Provides:
- Energetic dB summation `db_sum` (re-exported for SP 51 compatibility)
- Distance attenuation in free/hemi-free field `sound_attenuation_distance(L_ref, r, r_ref=1.0, Q=2.0)` [dB]
- Sound insulation mass law `sound_insulation_mass_law(m_surf, f=500.0)` [dB]
- Sabine room reverberation time `sabine_reverb_time(V, A_abs)` [s]

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.standards.vibration import db_sum
from openmath.units import get_ureg


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def sound_attenuation_distance(
    L_ref: Any,
    r: Any,
    r_ref: Any = 1.0,
    Q: Any = 2.0,
) -> float:
    """Compute sound pressure level L(r) [dB] at distance r from a point source (SP 51.13330).

    Formula:
        ``L(r) = L_ref - 20 * log10(r / r_ref)`` when referenced at `r_ref` with identical radiation factor,
        or with directivity factor ``Q`` adjustment relative to free field (Q=1 sphere, Q=2 hemisphere on floor):
        ``L(r) = L_ref - 20 * log10(r / r_ref) + 10 * log10(Q / 2)`` when Q != 2 (default Q=2 preserves standard
        hemispherical attenuation ``L_ref - 20*log10(r/r_ref)``).
    """
    l0 = _to_float(L_ref)
    r_m = _to_unit(r, "m") if isinstance(r, pint.Quantity) else float(r)
    r0_m = _to_unit(r_ref, "m") if isinstance(r_ref, pint.Quantity) else float(r_ref)
    q_f = _to_float(Q)

    if r_m <= 0 or r0_m <= 0 or q_f <= 0:
        raise ValueError("Distances r, r_ref and directivity factor Q must be strictly positive.")

    att = 20.0 * math.log10(r_m / r0_m)
    q_corr = 10.0 * math.log10(q_f / 2.0) if abs(q_f - 2.0) > 1e-9 else 0.0
    return round(l0 - att + q_corr, 4)


def sound_insulation_mass_law(m_surf: Any, f: Any = 500.0) -> float:
    """Compute airborne sound insulation index R [dB] of a single homogeneous wall via the Mass Law (SP 51).

    Formula (field incidence): ``R = 20 * log10(m_surf * f) - 47.2`` [dB],
    where `m_surf` is surface density [kg/m^2] and `f` is frequency [Hz] (default 500 Hz reference).
    """
    m_kgm2 = _to_unit(m_surf, "kg / m**2") if isinstance(m_surf, pint.Quantity) else float(m_surf)
    f_hz = _to_unit(f, "Hz") if isinstance(f, pint.Quantity) else float(f)
    if m_kgm2 <= 0 or f_hz <= 0:
        raise ValueError("Surface mass m_surf and frequency f must be strictly positive.")
    return round(20.0 * math.log10(m_kgm2 * f_hz) - 47.2, 3)


def sabine_reverb_time(V: Any, A_abs: Any) -> pint.Quantity:
    """Compute room reverberation time T_60 [s] using Sabine's formula (SP 51.13330): ``T_60 = 0.161 * V / A_abs``.

    Args:
        V: Room volume (Pint volume e.g. '300 m^3' or bare float in m^3).
        A_abs: Equivalent sound absorption area (Pint area e.g. '45 m^2' or bare float in m^2 sabin).
    """
    v_m3 = _to_unit(V, "m**3") if isinstance(V, pint.Quantity) else float(V)
    a_m2 = _to_unit(A_abs, "m**2") if isinstance(A_abs, pint.Quantity) else float(A_abs)
    if v_m3 <= 0 or a_m2 <= 0:
        raise ValueError("Room volume V and equivalent absorption area A_abs must be strictly positive.")
    t60_s = 0.161 * v_m3 / a_m2
    return get_ureg().Quantity(round(t60_s, 4), "s")


__all__ = [
    "db_sum",
    "sabine_reverb_time",
    "sound_attenuation_distance",
    "sound_insulation_mass_law",
]

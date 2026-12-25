"""Mechanical vibration, isolation transmissibility, and industrial acoustics library with Pint units.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint

from openmath.units import get_ureg


def _to_unit(val: Any, unit: str, name: str) -> float:
    if isinstance(val, pint.Quantity):
        v = float(val.to(unit).magnitude)
    else:
        v = float(val)
    if not math.isfinite(v):
        raise ValueError(f"Parameter '{name}' must be finite, got {val!r}")
    return v


def vib_natural_freq(k: Any, m: Any) -> pint.Quantity:
    """Undamped SDOF natural frequency f_n = (1 / (2*pi)) * sqrt(k / m) [Hz].

    Supports Pint units for stiffness k (N/m, kN/m, N/mm) and mass m (kg, g, tonne).
    Bare numbers default to k [N/m] and m [kg].
    """
    k_nm = _to_unit(k, "N / m", "k")
    m_kg = _to_unit(m, "kg", "m")
    if k_nm <= 0 or m_kg <= 0:
        raise ValueError(f"Stiffness k ({k_nm} N/m) and mass m ({m_kg} kg) must be positive")
    fn_hz = math.sqrt(k_nm / m_kg) / (2.0 * math.pi)
    return get_ureg().Quantity(fn_hz, "Hz")


def vib_transmissibility(r: Any, zeta: Any = 0.05) -> float:
    """Vibration isolator transmissibility T_R = sqrt((1 + (2*zeta*r)^2) / ((1 - r^2)^2 + (2*zeta*r)^2)).

    Where ``r = f / f_n`` is the frequency ratio and ``zeta`` is the damping ratio.
    """
    r_val = float(r.to_base_units().magnitude if isinstance(r, pint.Quantity) else r)
    z_val = float(zeta.to_base_units().magnitude if isinstance(zeta, pint.Quantity) else zeta)
    if r_val < 0 or z_val < 0:
        raise ValueError(f"Frequency ratio r ({r_val}) and damping zeta ({z_val}) must be non-negative")

    num = 1.0 + (2.0 * z_val * r_val) ** 2
    den = (1.0 - r_val * r_val) ** 2 + (2.0 * z_val * r_val) ** 2
    if den <= 1e-18:
        raise ValueError("Resonance singularity: r = 1 with zeta = 0 gives infinite transmissibility")
    return math.sqrt(num / den)


def spl_db(p: Any, p_ref: Any = 20e-6) -> float:
    """Sound Pressure Level (SPL) in dB relative to reference pressure p_ref = 20 uPa.

    Formula: L_p = 20 * log10(p / p_ref)
    Supports Pint units (Pa, mPa, uPa) or bare numbers in Pa.
    """
    p_pa = _to_unit(p, "Pa", "p")
    p0_pa = _to_unit(p_ref, "Pa", "p_ref")
    if p_pa <= 0 or p0_pa <= 0:
        raise ValueError(f"Acoustic pressures must be positive (got p={p_pa} Pa, p_ref={p0_pa} Pa)")
    return 20.0 * math.log10(p_pa / p0_pa)


def db_sum(*args: Any) -> float:
    """Energetic (logarithmic) sum of sound/vibration levels in dB: 10 * log10(sum(10^(L_i / 10))).

    Accepts either a single list/tuple/ndarray of dB levels (`db_sum([70, 70])`)
    or variadic numeric levels (`db_sum(70, 70, 73)`).
    """
    if not args:
        raise ValueError("db_sum requires at least one dB level")

    levels: list[float] = []
    for item in args:
        if isinstance(item, pint.Quantity):
            item = item.magnitude
        if isinstance(item, np.ndarray):
            levels.extend(float(x) for x in item.ravel())
        elif isinstance(item, (list, tuple)):
            for sub in item:
                if isinstance(sub, (list, tuple, np.ndarray)):
                    levels.extend(float(x) for x in np.asarray(sub, dtype=float).ravel())
                else:
                    levels.append(float(sub.magnitude if isinstance(sub, pint.Quantity) else sub))
        else:
            levels.append(float(item))

    if not levels:
        raise ValueError("db_sum received an empty sequence")

    energy = sum(10.0 ** (lv / 10.0) for lv in levels)
    return 10.0 * math.log10(energy)

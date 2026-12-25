"""Geotechnics & foundation calculations per SP 22.13330.2016 (Russian Soil Mechanics Code) with Pint units.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

# SP 22.13330.2016 Table 5.5 dimensionless factors: (phi_II_deg, M_gamma, M_q, M_c)
_SP22_M_TABLE: tuple[tuple[float, float, float, float], ...] = (
    (0.0,  0.00, 1.00, 3.14),
    (5.0,  0.09, 1.32, 3.66),
    (10.0, 0.18, 1.73, 4.17),
    (15.0, 0.32, 2.27, 4.79),
    (20.0, 0.51, 3.06, 5.66),
    (22.0, 0.61, 3.44, 6.04),
    (24.0, 0.72, 3.87, 6.45),
    (26.0, 0.84, 4.37, 6.90),
    (28.0, 0.98, 4.93, 7.40),
    (30.0, 1.15, 5.59, 7.95),
    (32.0, 1.34, 6.35, 8.55),
    (35.0, 1.68, 7.71, 9.58),
    (40.0, 2.46, 10.84, 11.73),
    (45.0, 3.66, 15.64, 14.64),
)


def _to_deg(phi: Any) -> float:
    if isinstance(phi, pint.Quantity):
        return float(phi.to("deg").magnitude)
    return float(phi)


def _to_unit(val: Any, unit: str, name: str) -> float:
    if isinstance(val, pint.Quantity):
        v = float(val.to(unit).magnitude)
    else:
        v = float(val)
    if not math.isfinite(v):
        raise ValueError(f"Parameter '{name}' must be finite, got {val!r}")
    return v


def sp22_m_factors(phi_II: Any) -> tuple[float, float, float]:
    """Interpolate SP 22.13330.2016 Table 5.5 factors (M_gamma, M_q, M_c) for soil friction angle phi_II [deg]."""
    phi_deg = _to_deg(phi_II)
    if phi_deg < -1e-6 or phi_deg > 45.0 + 1e-6:
        raise ValueError(f"SP 22.13330 Table 5.5: phi_II={phi_deg:.2f} deg outside supported range [0, 45] deg")
    phi_c = max(0.0, min(45.0, phi_deg))
    for i in range(len(_SP22_M_TABLE) - 1):
        r0, r1 = _SP22_M_TABLE[i], _SP22_M_TABLE[i + 1]
        if r0[0] <= phi_c <= r1[0]:
            w = (phi_c - r0[0]) / (r1[0] - r0[0])
            return (
                r0[1] + w * (r1[1] - r0[1]),
                r0[2] + w * (r1[2] - r0[2]),
                r0[3] + w * (r1[3] - r0[3]),
            )
    r = _SP22_M_TABLE[-1]
    return (r[1], r[2], r[3])


def sp22_soil_resistance(
    b: Any,
    d: Any,
    gamma_II: Any,
    gamma_II_prime: Any,
    phi_II: Any,
    c_II: Any,
    gamma_c1: Any = 1.2,
    gamma_c2: Any = 1.0,
    k: Any = 1.0,
    db: Any = 0.0,
) -> pint.Quantity:
    """Design soil resistance R [kPa] per SP 22.13330.2016 Eq. (5.7).

    R = (gamma_c1 * gamma_c2 / k) * [M_gamma * k_z * b * gamma_II + M_q * d * gamma_II_prime
        + (M_q - 1) * db * gamma_II_prime + M_c * c_II]

    Bare numbers default to: b [m], d [m], gamma_II [kN/m^3], gamma_II_prime [kN/m^3],
    phi_II [deg], c_II [kPa], db [m].
    """
    b_m = _to_unit(b, "m", "b")
    d_m = _to_unit(d, "m", "d")
    g_kn_m3 = _to_unit(gamma_II, "kN / m**3", "gamma_II")
    gp_kn_m3 = _to_unit(gamma_II_prime, "kN / m**3", "gamma_II_prime")
    c_kpa = _to_unit(c_II, "kPa", "c_II")
    db_m = _to_unit(db, "m", "db")
    gc1 = float(gamma_c1.magnitude if isinstance(gamma_c1, pint.Quantity) else gamma_c1)
    gc2 = float(gamma_c2.magnitude if isinstance(gamma_c2, pint.Quantity) else gamma_c2)
    k_val = float(k.magnitude if isinstance(k, pint.Quantity) else k)

    if b_m <= 0 or d_m < 0 or g_kn_m3 <= 0 or gp_kn_m3 <= 0 or c_kpa < 0 or k_val <= 0:
        raise ValueError("Invalid SP 22.13330 soil/footing parameters")

    m_gamma, m_q, m_c = sp22_m_factors(phi_II)
    k_z = 1.0 if b_m < 10.0 else (8.0 / b_m + 0.2)

    r_kpa = (gc1 * gc2 / k_val) * (
        m_gamma * k_z * b_m * g_kn_m3
        + m_q * d_m * gp_kn_m3
        + (m_q - 1.0) * db_m * gp_kn_m3
        + m_c * c_kpa
    )
    return get_ureg().Quantity(r_kpa, "kPa")


def rankine_ka(phi: Any) -> float:
    """Rankine active earth pressure coefficient K_a = tan^2(45 deg - phi / 2)."""
    phi_deg = _to_deg(phi)
    if not (0.0 <= phi_deg < 90.0):
        raise ValueError(f"Friction angle phi must be in [0, 90) deg, got {phi_deg}")
    rad = math.radians(45.0 - 0.5 * phi_deg)
    t = math.tan(rad)
    return t * t


def rankine_kp(phi: Any) -> float:
    """Rankine passive earth pressure coefficient K_p = tan^2(45 deg + phi / 2)."""
    phi_deg = _to_deg(phi)
    if not (0.0 <= phi_deg < 90.0):
        raise ValueError(f"Friction angle phi must be in [0, 90) deg, got {phi_deg}")
    rad = math.radians(45.0 + 0.5 * phi_deg)
    t = math.tan(rad)
    return t * t


def footing_edge_pressure(N: Any, M: Any, b: Any, l: Any, side: str = "max") -> pint.Quantity:
    """Edge pressure under a rectangular footing (width ``b``, length ``l``) [kPa].

    p_max/min = N / (b * l) +/- 6 * |M| / (l * b^2)
    Supports ``side="max"`` (default), ``side="min"``, or ``side="mean"``.
    Bare numbers default to N [kN], M [kN*m], b [m], l [m].
    """
    n_kn = _to_unit(N, "kN", "N")
    m_knm = abs(_to_unit(M, "kN * m", "M"))
    b_m = _to_unit(b, "m", "b")
    l_m = _to_unit(l, "m", "l")

    if b_m <= 0 or l_m <= 0:
        raise ValueError("Footing dimensions b and l must be positive")

    p_mean = n_kn / (b_m * l_m)
    dp = 6.0 * m_knm / (l_m * b_m * b_m)
    s = str(side).strip().lower()
    if s in ("max", "edge", "top"):
        p_res = p_mean + dp
    elif s == "min":
        p_res = p_mean - dp
    elif s in ("mean", "avg"):
        p_res = p_mean
    else:
        raise ValueError(f"Unknown footing_edge_pressure side='{side}'. Use 'max', 'min', or 'mean'.")
    return get_ureg().Quantity(p_res, "kPa")

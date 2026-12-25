"""Fillet welds (SP 16.13330.2017) and helical compression springs (GOST 13765-86) with Pint units.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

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


def _to_scalar(val: Any, name: str) -> float:
    v = float(val.magnitude if isinstance(val, pint.Quantity) else val)
    if not math.isfinite(v):
        raise ValueError(f"Parameter '{name}' must be finite, got {val!r}")
    return v


# ---------------------------------------------------------------------------
# Fillet welds (SP 16.13330.2017 Section 14.1.16)
# ---------------------------------------------------------------------------

def weld_fillet_capacity(
    kf: Any,
    lw: Any,
    Rwf: Any,
    beta_f: Any = 0.7,
    gamma_c: Any = 1.0,
) -> pint.Quantity:
    """Shear load capacity N [kN] of a fillet weld per SP 16.13330.2017: N = beta_f * kf * lw * Rwf * gamma_c.

    Bare numbers default to kf [mm], lw [mm], Rwf [MPa].
    """
    kf_mm = _to_unit(kf, "mm", "kf")
    lw_mm = _to_unit(lw, "mm", "lw")
    rwf_mpa = _to_unit(Rwf, "MPa", "Rwf")
    bf = _to_scalar(beta_f, "beta_f")
    gc = _to_scalar(gamma_c, "gamma_c")

    if kf_mm <= 0 or lw_mm <= 0 or rwf_mpa <= 0 or bf <= 0 or gc <= 0:
        raise ValueError("Fillet weld parameters (kf, lw, Rwf, beta_f, gamma_c) must be positive")

    # 1 mm^2 * 1 MPa = 1 N -> divide by 1000 for kN
    n_kn = bf * kf_mm * lw_mm * rwf_mpa * gc / 1000.0
    return get_ureg().Quantity(n_kn, "kN")


def weld_fillet_leg(
    N: Any,
    lw: Any,
    Rwf: Any,
    beta_f: Any = 0.7,
    gamma_c: Any = 1.0,
) -> pint.Quantity:
    """Required fillet weld leg size kf [mm] per SP 16.13330.2017: kf = N / (beta_f * lw * Rwf * gamma_c).

    Bare numbers default to N [kN], lw [mm], Rwf [MPa].
    """
    n_n = _to_unit(N, "N", "N") if isinstance(N, pint.Quantity) else float(N) * 1000.0
    lw_mm = _to_unit(lw, "mm", "lw")
    rwf_mpa = _to_unit(Rwf, "MPa", "Rwf")
    bf = _to_scalar(beta_f, "beta_f")
    gc = _to_scalar(gamma_c, "gamma_c")

    if n_n < 0 or lw_mm <= 0 or rwf_mpa <= 0 or bf <= 0 or gc <= 0:
        raise ValueError("Invalid fillet weld parameters for weld_fillet_leg")

    kf_mm = n_n / (bf * lw_mm * rwf_mpa * gc)
    return get_ureg().Quantity(kf_mm, "mm")


# ---------------------------------------------------------------------------
# Helical compression springs (GOST 13765-86 / GOST 13764-86)
# ---------------------------------------------------------------------------

def spring_wahl_factor(D: Any, d: Any) -> float:
    """Wahl curvature/shear stress correction factor K_W = (4C - 1)/(4C - 4) + 0.615/C where C = D/d."""
    d_mean = _to_unit(D, "mm", "D")
    d_wire = _to_unit(d, "mm", "d")
    if d_wire <= 0 or d_mean <= d_wire:
        raise ValueError(f"Spring index C = D/d must exceed 1 (got D={d_mean} mm, d={d_wire} mm)")
    c_idx = d_mean / d_wire
    return (4.0 * c_idx - 1.0) / (4.0 * c_idx - 4.0) + 0.615 / c_idx


def spring_stiffness(G: Any, d: Any, D: Any, n: Any) -> pint.Quantity:
    """Helical spring axial stiffness c = G * d^4 / (8 * D^3 * n) [N/mm].

    Bare numbers default to G [GPa], d [mm], D [mm], n [active coils].
    """
    g_mpa = _to_unit(G, "MPa", "G") if isinstance(G, pint.Quantity) else float(G) * 1000.0
    d_mm = _to_unit(d, "mm", "d")
    d_mean = _to_unit(D, "mm", "D")
    n_coils = _to_scalar(n, "n")

    if g_mpa <= 0 or d_mm <= 0 or d_mean <= 0 or n_coils <= 0:
        raise ValueError("Spring stiffness parameters (G, d, D, n) must be positive")

    # MPa * mm^4 / mm^3 = (N/mm^2) * mm = N/mm
    c_n_mm = g_mpa * (d_mm**4) / (8.0 * (d_mean**3) * n_coils)
    return get_ureg().Quantity(c_n_mm, "N / mm")


def spring_shear_stress(F: Any, d: Any, D: Any) -> pint.Quantity:
    """Maximum inner-fiber torsional shear stress tau [MPa] with Wahl correction: tau = K_W * 8*F*D / (pi*d^3).

    Bare numbers default to F [N], d [mm], D [mm].
    """
    f_n = _to_unit(F, "N", "F")
    d_mm = _to_unit(d, "mm", "d")
    d_mean = _to_unit(D, "mm", "D")

    if f_n < 0 or d_mm <= 0 or d_mean <= d_mm:
        raise ValueError("Invalid spring stress parameters")

    k_w = spring_wahl_factor(d_mean, d_mm)
    tau_mpa = k_w * 8.0 * f_n * d_mean / (math.pi * (d_mm**3))
    return get_ureg().Quantity(tau_mpa, "MPa")


def spring_natural_freq(
    d: Any,
    D: Any,
    n: Any,
    G: Any = 78.5,
    rho: Any = 7850.0,
) -> pint.Quantity:
    """First longitudinal surge natural frequency f_1 [Hz] of a fixed-end helical spring.

    Formula: f_1 = (d / (2 * pi * D^2 * n)) * sqrt(G / (2 * rho))
    Bare numbers default to d [mm], D [mm], n [active coils], G [GPa], rho [kg/m^3].
    """
    d_m = _to_unit(d, "m", "d") if isinstance(d, pint.Quantity) else float(d) * 1e-3
    d_mean_m = _to_unit(D, "m", "D") if isinstance(D, pint.Quantity) else float(D) * 1e-3
    n_coils = _to_scalar(n, "n")
    g_pa = _to_unit(G, "Pa", "G") if isinstance(G, pint.Quantity) else float(G) * 1e9
    rho_kg_m3 = _to_unit(rho, "kg / m**3", "rho")

    if d_m <= 0 or d_mean_m <= 0 or n_coils <= 0 or g_pa <= 0 or rho_kg_m3 <= 0:
        raise ValueError("Spring natural frequency parameters must be positive")

    f1_hz = (d_m / (2.0 * math.pi * (d_mean_m**2) * n_coils)) * math.sqrt(g_pa / (2.0 * rho_kg_m3))
    return get_ureg().Quantity(f1_hz, "Hz")

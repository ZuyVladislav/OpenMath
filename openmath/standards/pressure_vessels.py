"""Pressure vessels strength calculations (GOST 34233.2-2016 / ASME VIII Div. 1) with Pint units.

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


def vessel_shell_thickness(
    P: Any,
    D: Any,
    sigma_adm: Any,
    phi_w: Any = 0.9,
    c: Any = 2.0,
) -> pint.Quantity:
    """Required cylindrical pressure vessel shell thickness [mm] per GOST 34233.2-2016.

    Formula: s = (P * D) / (2 * sigma_adm * phi_w - P) + c
    Supports Pint units for P (MPa/Pa/bar), D (mm/m), sigma_adm (MPa/Pa), and c (mm/m).
    Bare numbers default to P [MPa], D [mm], sigma_adm [MPa], c [mm].
    """
    p_mpa = _to_unit(P, "MPa", "P")
    d_mm = _to_unit(D, "mm", "D")
    sig_mpa = _to_unit(sigma_adm, "MPa", "sigma_adm")
    phi = _to_scalar(phi_w, "phi_w")
    c_mm = _to_unit(c, "mm", "c")

    if p_mpa < 0 or d_mm <= 0 or sig_mpa <= 0 or c_mm < 0:
        raise ValueError("Invalid vessel shell parameters: require P >= 0, D > 0, sigma_adm > 0, c >= 0")
    if not (0.0 < phi <= 1.0):
        raise ValueError(f"Weld joint efficiency phi_w must be in (0, 1], got {phi}")

    denom = 2.0 * sig_mpa * phi - p_mpa
    if denom <= 0:
        raise ValueError(
            f"Design pressure P={p_mpa:.3g} MPa exceeds thin-wall shell strength limit 2*sigma*phi={2*sig_mpa*phi:.3g} MPa"
        )
    s_mm = (p_mpa * d_mm) / denom + c_mm
    return get_ureg().Quantity(s_mm, "mm")


def vessel_head_thickness(
    P: Any,
    D: Any,
    sigma_adm: Any,
    phi_w: Any = 0.9,
    c: Any = 2.0,
    H_ratio: Any = 0.25,
) -> pint.Quantity:
    """Required elliptical pressure vessel head thickness [mm] per GOST 34233.2-2016 (standard H/D = 0.25).

    Formula: R = D^2 / (4 * H) = D / (4 * H_ratio); s = (P * R) / (2 * sigma_adm * phi_w - 0.5 * P) + c
    """
    p_mpa = _to_unit(P, "MPa", "P")
    d_mm = _to_unit(D, "mm", "D")
    sig_mpa = _to_unit(sigma_adm, "MPa", "sigma_adm")
    phi = _to_scalar(phi_w, "phi_w")
    c_mm = _to_unit(c, "mm", "c")
    hr = _to_scalar(H_ratio, "H_ratio")

    if p_mpa < 0 or d_mm <= 0 or sig_mpa <= 0 or c_mm < 0 or hr <= 0:
        raise ValueError("Invalid elliptical head parameters")
    if not (0.0 < phi <= 1.0):
        raise ValueError(f"Weld joint efficiency phi_w must be in (0, 1], got {phi}")

    r_crown = d_mm / (4.0 * hr)  # For standard GOST 6533 elliptical head (H = 0.25*D), R = D
    denom = 2.0 * sig_mpa * phi - 0.5 * p_mpa
    if denom <= 0:
        raise ValueError("Design pressure exceeds elliptical head strength limit")

    s_mm = (p_mpa * r_crown) / denom + c_mm
    return get_ureg().Quantity(s_mm, "mm")


def vessel_mawp(
    s: Any,
    D: Any,
    sigma_adm: Any,
    phi_w: Any = 0.9,
    c: Any = 2.0,
) -> pint.Quantity:
    """Maximum Allowable Working Pressure (MAWP) [MPa] of a cylindrical shell per GOST 34233.2-2016.

    Formula: [p] = 2 * sigma_adm * phi_w * (s - c) / (D + (s - c))
    """
    s_mm = _to_unit(s, "mm", "s")
    d_mm = _to_unit(D, "mm", "D")
    sig_mpa = _to_unit(sigma_adm, "MPa", "sigma_adm")
    phi = _to_scalar(phi_w, "phi_w")
    c_mm = _to_unit(c, "mm", "c")

    s_eff = s_mm - c_mm
    if s_eff <= 0:
        raise ValueError(f"Effective wall thickness s - c must be positive (got s={s_mm} mm, c={c_mm} mm)")
    if d_mm <= 0 or sig_mpa <= 0 or not (0.0 < phi <= 1.0):
        raise ValueError("Invalid vessel_mawp parameters")

    mawp_mpa = 2.0 * sig_mpa * phi * s_eff / (d_mm + s_eff)
    return get_ureg().Quantity(mawp_mpa, "MPa")

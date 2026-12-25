"""HVAC ventilation duct sizing, aerodynamic pressure drop, and fan power (SP 60.13330 / ASHRAE) with Pint units.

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


def duct_equiv_diameter(a: Any, b: Any, mode: str = "huebscher") -> pint.Quantity:
    """Equivalent circular diameter D_eq [mm] of a rectangular duct (a x b).

    - ``mode="huebscher"`` (default, equal friction per ASHRAE / SP 60): D_eq = 1.30 * (a*b)^0.625 / (a+b)^0.25
    - ``mode="hydraulic"`` (hydraulic diameter): D_h = 2 * a * b / (a + b)
    """
    a_mm = _to_unit(a, "mm", "a")
    b_mm = _to_unit(b, "mm", "b")
    if a_mm <= 0 or b_mm <= 0:
        raise ValueError(f"Duct sides a ({a_mm} mm) and b ({b_mm} mm) must be positive")

    m = str(mode).strip().lower()
    if m.startswith("hyd"):
        d_mm = 2.0 * a_mm * b_mm / (a_mm + b_mm)
    else:
        d_mm = 1.30 * ((a_mm * b_mm) ** 0.625) / ((a_mm + b_mm) ** 0.25)
    return get_ureg().Quantity(d_mm, "mm")


def duct_velocity(Q: Any, a: Any, b: Any | None = None) -> pint.Quantity:
    """Airflow velocity v [m/s] in a rectangular (a x b) or circular (diameter a) duct.

    Bare numbers default to Q [m^3/h], a [mm], b [mm].
    """
    q_m3_s = _to_unit(Q, "m**3 / s", "Q") if isinstance(Q, pint.Quantity) else float(Q) / 3600.0
    a_m = _to_unit(a, "m", "a") if isinstance(a, pint.Quantity) else float(a) * 1e-3
    if q_m3_s < 0 or a_m <= 0:
        raise ValueError("Invalid duct_velocity parameters: require Q >= 0 and a > 0")

    if b is None:
        area_m2 = math.pi * (a_m**2) / 4.0
    else:
        b_m = _to_unit(b, "m", "b") if isinstance(b, pint.Quantity) else float(b) * 1e-3
        if b_m <= 0:
            raise ValueError("Duct side b must be positive")
        area_m2 = a_m * b_m

    return get_ureg().Quantity(q_m3_s / area_m2, "m / s")


def duct_dynamic_pressure(v: Any, rho: Any = 1.2) -> pint.Quantity:
    """Dynamic (velocity) pressure P_d = 0.5 * rho * v^2 [Pa]."""
    v_ms = _to_unit(v, "m / s", "v")
    rho_val = _to_unit(rho, "kg / m**3", "rho")
    if rho_val <= 0:
        raise ValueError("Air density rho must be positive")
    return get_ureg().Quantity(0.5 * rho_val * v_ms * v_ms, "Pa")


def duct_pressure_drop(
    L: Any,
    D_eq: Any,
    v: Any,
    roughness: Any = 0.15,
    rho: Any = 1.2,
    nu: Any = 1.51e-5,
) -> pint.Quantity:
    """Straight-duct friction pressure drop dP [Pa] using Darcy-Weisbach + Altshul friction factor.

    Bare numbers default to L [m], D_eq [mm], v [m/s], roughness [mm], rho [kg/m^3], nu [m^2/s].
    """
    l_m = _to_unit(L, "m", "L")
    d_m = _to_unit(D_eq, "m", "D_eq") if isinstance(D_eq, pint.Quantity) else float(D_eq) * 1e-3
    v_ms = _to_unit(v, "m / s", "v")
    eps_m = _to_unit(roughness, "m", "roughness") if isinstance(roughness, pint.Quantity) else float(roughness) * 1e-3
    rho_val = _to_unit(rho, "kg / m**3", "rho")
    nu_val = _to_unit(nu, "m**2 / s", "nu")

    if l_m < 0 or d_m <= 0 or v_ms < 0 or eps_m < 0 or rho_val <= 0 or nu_val <= 0:
        raise ValueError("Invalid duct_pressure_drop parameters")
    if v_ms == 0.0 or l_m == 0.0:
        return get_ureg().Quantity(0.0, "Pa")

    re_num = v_ms * d_m / nu_val
    if re_num < 2300.0:
        lam = 64.0 / max(re_num, 1e-9)
    else:
        lam = 0.11 * ((eps_m / d_m + 68.0 / re_num) ** 0.25)

    dp_pa = lam * (l_m / d_m) * (0.5 * rho_val * v_ms * v_ms)
    return get_ureg().Quantity(dp_pa, "Pa")


def fan_power(Q: Any, dP: Any, eta: Any = 0.65) -> pint.Quantity:
    """Fan electrical/shaft power N = Q * dP / eta [kW].

    Bare numbers default to Q [m^3/h], dP [Pa], eta [-].
    """
    q_m3_s = _to_unit(Q, "m**3 / s", "Q") if isinstance(Q, pint.Quantity) else float(Q) / 3600.0
    dp_pa = _to_unit(dP, "Pa", "dP")
    eff = _to_scalar(eta, "eta")
    if q_m3_s < 0 or dp_pa < 0 or not (0.0 < eff <= 1.0):
        raise ValueError("Invalid fan_power parameters: require Q >= 0, dP >= 0, 0 < eta <= 1")
    power_kw = (q_m3_s * dp_pa) / eff / 1000.0
    return get_ureg().Quantity(power_kw, "kW")

"""Piping strength (GOST 32388 / ASME B31.3), pipe thermal insulation, and pump hydraulics with Pint units.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

_G_STD = 9.80665  # m / s^2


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


def _to_celsius(T: Any, name: str) -> float:
    if isinstance(T, pint.Quantity):
        u_str = str(T.units).lower()
        if "kelvin" in u_str or str(T.units) == "K":
            return float(T.to("K").magnitude) - 273.15
        if "celsius" in u_str or "degc" in u_str:
            return float(T.to("degC").magnitude)
        return float(T.magnitude)
    v = float(T)
    if not math.isfinite(v):
        raise ValueError(f"Temperature '{name}' must be finite, got {T!r}")
    return v


# ---------------------------------------------------------------------------
# Piping (GOST 32388-2013 / ASME B31.3)
# ---------------------------------------------------------------------------

def pipe_wall_thickness(
    P: Any,
    D_out: Any,
    sigma_adm: Any,
    phi_w: Any = 1.0,
    c: Any = 1.5,
) -> pint.Quantity:
    """Required pipe wall thickness [mm] per GOST 32388-2013 / ASME B31.3.

    Formula (outer diameter basis): s = (P * D_out) / (2 * sigma_adm * phi_w + P) + c
    Bare numbers default to P [MPa], D_out [mm], sigma_adm [MPa], c [mm].
    """
    p_mpa = _to_unit(P, "MPa", "P")
    d_mm = _to_unit(D_out, "mm", "D_out")
    sig_mpa = _to_unit(sigma_adm, "MPa", "sigma_adm")
    phi = _to_scalar(phi_w, "phi_w")
    c_mm = _to_unit(c, "mm", "c")

    if p_mpa < 0 or d_mm <= 0 or sig_mpa <= 0 or c_mm < 0:
        raise ValueError("Invalid pipe_wall_thickness parameters")
    if not (0.0 < phi <= 1.0):
        raise ValueError(f"Weld factor phi_w must be in (0, 1], got {phi}")

    s_mm = (p_mpa * d_mm) / (2.0 * sig_mpa * phi + p_mpa) + c_mm
    return get_ureg().Quantity(s_mm, "mm")


def pipe_thermal_expansion(
    L: Any,
    dT: Any,
    alpha_t: Any = 12.0e-6,
) -> pint.Quantity:
    """Linear thermal expansion dL = alpha_t * L * dT [mm] of a pipeline segment.

    Bare numbers default to L [m], dT [K or degC], alpha_t [1/K].
    """
    l_mm = _to_unit(L, "mm", "L") if isinstance(L, pint.Quantity) else float(L) * 1000.0
    if isinstance(dT, pint.Quantity):
        u_str = str(dT.units).lower()
        if "delta_degc" in u_str or "kelvin" in u_str or str(dT.units) == "K":
            dt_k = float(dT.to("delta_degC").magnitude) if "delta" in u_str else float(dT.to("K").magnitude)
        else:
            dt_k = float(dT.magnitude)
    else:
        dt_k = float(dT)
    alpha = _to_unit(alpha_t, "1 / K", "alpha_t")

    if l_mm < 0 or alpha < 0:
        raise ValueError("Length L and thermal expansion coefficient alpha_t must be non-negative")

    dl_mm = alpha * l_mm * dt_k
    return get_ureg().Quantity(dl_mm, "mm")


# ---------------------------------------------------------------------------
# Cylindrical pipe thermal insulation
# ---------------------------------------------------------------------------

def _cylindrical_thermal_resistances(
    D_in: Any,
    t_ins: Any,
    k_ins: Any,
    h_out: Any,
) -> tuple[float, float]:
    """Return (R_ins [m*K/W], R_ext [m*K/W]) per unit pipe length."""
    d_in_m = _to_unit(D_in, "m", "D_in") if isinstance(D_in, pint.Quantity) else float(D_in) * 1e-3
    t_ins_m = _to_unit(t_ins, "m", "t_ins") if isinstance(t_ins, pint.Quantity) else float(t_ins) * 1e-3
    k_w_mk = _to_unit(k_ins, "W / (m * K)", "k_ins")
    h_w_m2k = _to_unit(h_out, "W / (m**2 * K)", "h_out")

    if d_in_m <= 0 or t_ins_m < 0 or k_w_mk <= 0 or h_w_m2k <= 0:
        raise ValueError("Invalid pipe insulation parameters: require D_in > 0, t_ins >= 0, k_ins > 0, h_out > 0")

    r1 = 0.5 * d_in_m
    r2 = r1 + t_ins_m
    r_ins = math.log(r2 / r1) / (2.0 * math.pi * k_w_mk) if t_ins_m > 0 else 0.0
    r_ext = 1.0 / (2.0 * math.pi * r2 * h_w_m2k)
    return r_ins, r_ext


def pipe_heat_loss_per_m(
    D_in: Any,
    t_ins: Any,
    k_ins: Any,
    T_in: Any,
    T_amb: Any,
    h_out: Any = 10.0,
) -> pint.Quantity:
    """Linear heat loss rate q_l [W/m] through an insulated cylindrical pipe.

    Bare numbers default to D_in [mm], t_ins [mm], k_ins [W/(m*K)], T_in [C], T_amb [C], h_out [W/(m^2*K)].
    """
    r_ins, r_ext = _cylindrical_thermal_resistances(D_in, t_ins, k_ins, h_out)
    t_in_c = _to_celsius(T_in, "T_in")
    t_amb_c = _to_celsius(T_amb, "T_amb")
    q_w_m = (t_in_c - t_amb_c) / (r_ins + r_ext)
    return get_ureg().Quantity(q_w_m, "W / m")


def pipe_insulation_surface_temp(
    D_in: Any,
    t_ins: Any,
    k_ins: Any,
    T_in: Any,
    T_amb: Any,
    h_out: Any = 10.0,
) -> pint.Quantity:
    """Outer surface temperature T_surf [degC] of an insulated cylindrical pipe."""
    r_ins, r_ext = _cylindrical_thermal_resistances(D_in, t_ins, k_ins, h_out)
    t_in_c = _to_celsius(T_in, "T_in")
    t_amb_c = _to_celsius(T_amb, "T_amb")
    q_w_m = (t_in_c - t_amb_c) / (r_ins + r_ext)
    t_surf_c = t_amb_c + q_w_m * r_ext
    return get_ureg().Quantity(t_surf_c, "degC")


# ---------------------------------------------------------------------------
# Centrifugal pumps
# ---------------------------------------------------------------------------

def pump_npsh_available(
    P_atm: Any,
    P_vap: Any,
    z_s: Any,
    h_loss: Any,
    rho: Any = 998.2,
) -> pint.Quantity:
    """Available Net Positive Suction Head NPSH_a [m] = (P_atm - P_vap)/(rho*g) + z_s - h_loss.

    Bare numbers default to P_atm [kPa], P_vap [kPa], z_s [m], h_loss [m], rho [kg/m^3].
    """
    p_atm_pa = _to_unit(P_atm, "Pa", "P_atm") if isinstance(P_atm, pint.Quantity) else float(P_atm) * 1000.0
    p_vap_pa = _to_unit(P_vap, "Pa", "P_vap") if isinstance(P_vap, pint.Quantity) else float(P_vap) * 1000.0
    z_m = _to_unit(z_s, "m", "z_s")
    hl_m = _to_unit(h_loss, "m", "h_loss")
    rho_val = _to_unit(rho, "kg / m**3", "rho")

    if rho_val <= 0 or hl_m < 0:
        raise ValueError("Density rho must be positive and head loss h_loss must be non-negative")

    npsh_m = (p_atm_pa - p_vap_pa) / (rho_val * _G_STD) + z_m - hl_m
    return get_ureg().Quantity(npsh_m, "m")


def pump_shaft_power(
    Q: Any,
    H: Any,
    rho: Any = 998.2,
    eta: Any = 0.75,
) -> pint.Quantity:
    """Pump shaft power N_shaft [kW] = rho * g * Q * H / eta.

    Supports Pint flow rates Q (m^3/h, m^3/s, L/s, L/min), head H (m), density rho (kg/m^3).
    Bare numbers default to Q [m^3/h], H [m], rho [kg/m^3], eta [-].
    """
    q_m3_s = _to_unit(Q, "m**3 / s", "Q") if isinstance(Q, pint.Quantity) else float(Q) / 3600.0
    h_m = _to_unit(H, "m", "H")
    rho_val = _to_unit(rho, "kg / m**3", "rho")
    eff = _to_scalar(eta, "eta")

    if q_m3_s < 0 or h_m < 0 or rho_val <= 0 or not (0.0 < eff <= 1.0):
        raise ValueError("Invalid pump_shaft_power parameters")

    power_kw = (rho_val * _G_STD * q_m3_s * h_m) / eff / 1000.0
    return get_ureg().Quantity(power_kw, "kW")

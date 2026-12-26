"""Marine vessel hydrostatic stability, cryogenic LNG boil-off rate, and thermal radiation shields with Pint units.

Provides:
- Naval architecture transverse metacentric height GM & stability check (IMO IS Code):
  `vessel_stability_gm(V_disp, I_wp, KB, KG, rho_water=1025, prop='GM')`
- Cryogenic tank conductive heat leak & daily boil-off rate (LNG / LN2 / LH2):
  `cryo_boiloff_rate(area, thickness, k_ins, T_amb, T_cryo, h_vap=199, mass_fluid=1000, prop='BOR_pct_day')`
- Stefan-Boltzmann radiative heat transfer between gray surfaces with N radiation shields:
  `radiation_heat_transfer(T1, T2, area, eps1=0.85, eps2=0.85, n_shields=0, prop='Q_rad')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

from typing import Any

import pint

from openmath.units import get_ureg

# Exact CODATA 2018 Stefan-Boltzmann constant [W / (m^2 * K^4)]
_SIGMA_SB = 5.670374419e-8


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def vessel_stability_gm(
    V_disp: Any,
    I_wp: Any,
    KB: Any,
    KG: Any,
    rho_water: Any = 1025.0,
    prop: str = "GM",
) -> pint.Quantity | bool:
    """Compute vessel metacentric radius BM, metacentric height GM, displacement mass, and initial stability.

    Args:
        V_disp: Underwater displaced volume (Pint m^3 or bare float in m^3).
        I_wp: Transverse second moment of waterplane area (Pint m^4 or bare float in m^4).
        KB: Vertical center of buoyancy above keel (Pint m/mm or bare float in m).
        KG: Vertical center of gravity above keel (Pint m/mm or bare float in m).
        rho_water: Water density (Pint kg/m^3 or bare float in kg/m^3, default 1025 for seawater).
        prop: ``BM`` [m], ``KM`` [m], ``GM`` [m], ``mass_t`` [metric_ton], or ``is_stable`` (bool).
    """
    v_m3 = _to_unit(V_disp, "m**3") if isinstance(V_disp, pint.Quantity) else float(V_disp)
    i_m4 = _to_unit(I_wp, "m**4") if isinstance(I_wp, pint.Quantity) else float(I_wp)
    kb_m = _to_unit(KB, "m") if isinstance(KB, pint.Quantity) else float(KB)
    kg_m = _to_unit(KG, "m") if isinstance(KG, pint.Quantity) else float(KG)
    rho_kgm3 = _to_unit(rho_water, "kg / m**3") if isinstance(rho_water, pint.Quantity) else float(rho_water)

    if v_m3 <= 0 or i_m4 <= 0 or kb_m < 0 or kg_m < 0 or rho_kgm3 <= 0:
        raise ValueError("vessel_stability_gm requires V_disp, I_wp, rho_water > 0 and KB, KG >= 0.")

    bm_m = i_m4 / v_m3
    km_m = kb_m + bm_m
    gm_m = km_m - kg_m
    mass_t = (rho_kgm3 * v_m3) / 1000.0
    is_stable = bool(gm_m > 0.0)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr == "bm":
        return ureg.Quantity(round(bm_m, 5), "m")
    if pr == "km":
        return ureg.Quantity(round(km_m, 5), "m")
    if pr == "gm":
        return ureg.Quantity(round(gm_m, 5), "m")
    if pr in ("mass_t", "mass", "disp_t"):
        return ureg.Quantity(round(mass_t, 4), "metric_ton")
    if pr in ("is_stable", "stable", "ok"):
        return is_stable
    raise KeyError(
        f"Unknown vessel_stability_gm property '{prop}'. Expected 'BM', 'KM', 'GM', 'mass_t', or 'is_stable'."
    )


def cryo_boiloff_rate(
    area: Any,
    thickness: Any,
    k_ins: Any,
    T_amb: Any,
    T_cryo: Any,
    h_vap: Any = 199.0,
    mass_fluid: Any = 1000.0,
    prop: str = "BOR_pct_day",
) -> pint.Quantity | float:
    """Compute cryogenic storage tank heat ingress, daily boil-off mass, and Boil-Off Rate (BOR %/day).

    Args:
        area: Tank outer/mean heat-transfer surface area (Pint m^2 or bare float in m^2).
        thickness: Thermal insulation thickness (Pint m/mm or bare float in m).
        k_ins: Effective insulation thermal conductivity (Pint W/(m*K) or bare float in W/(m*K)).
        T_amb: Ambient temperature (Pint K/degC or bare float in K).
        T_cryo: Cryogenic liquid boiling temperature (Pint K/degC or bare float in K, e.g. 111 K for LNG, 77 K for LN2).
        h_vap: Latent heat of vaporization (Pint kJ/kg or J/kg, or bare float in kJ/kg; default 199 for LN2).
        mass_fluid: Stored cryogenic liquid mass (Pint kg/metric_ton or bare float in kg, default 1000 kg).
        prop: ``Q_leak`` [W], ``boiloff_kg_day`` [kg/day], or ``BOR_pct_day`` (%/day float).
    """
    a_m2 = _to_unit(area, "m**2") if isinstance(area, pint.Quantity) else float(area)
    t_m = _to_unit(thickness, "m") if isinstance(thickness, pint.Quantity) else float(thickness)
    k_wmk = _to_unit(k_ins, "W / (m * K)") if isinstance(k_ins, pint.Quantity) else float(k_ins)
    t_amb_k = _to_unit(T_amb, "K") if isinstance(T_amb, pint.Quantity) else float(T_amb)
    t_cryo_k = _to_unit(T_cryo, "K") if isinstance(T_cryo, pint.Quantity) else float(T_cryo)
    hv_kjkg = _to_unit(h_vap, "kJ / kg") if isinstance(h_vap, pint.Quantity) else float(h_vap)
    m_kg = _to_unit(mass_fluid, "kg") if isinstance(mass_fluid, pint.Quantity) else float(mass_fluid)

    if a_m2 <= 0 or t_m <= 0 or k_wmk <= 0 or t_amb_k <= t_cryo_k or t_cryo_k <= 0 or hv_kjkg <= 0 or m_kg <= 0:
        raise ValueError("Invalid cryo_boiloff_rate parameters: require positive geometry/properties and T_amb > T_cryo > 0.")

    q_leak_w = (k_wmk * a_m2 * (t_amb_k - t_cryo_k)) / t_m
    boiloff_kg_day = (q_leak_w * 86400.0) / (hv_kjkg * 1000.0)
    bor_pct_day = (boiloff_kg_day / m_kg) * 100.0

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("q_leak", "q"):
        return ureg.Quantity(round(q_leak_w, 4), "W")
    if pr in ("boiloff_kg_day", "m_boil", "boiloff"):
        return ureg.Quantity(round(boiloff_kg_day, 4), "kg / day")
    if pr in ("bor_pct_day", "bor"):
        return round(bor_pct_day, 5)
    raise KeyError(
        f"Unknown cryo_boiloff_rate property '{prop}'. Expected 'Q_leak', 'boiloff_kg_day', or 'BOR_pct_day'."
    )


def radiation_heat_transfer(
    T1: Any,
    T2: Any,
    area: Any,
    eps1: Any = 0.85,
    eps2: Any = 0.85,
    n_shields: Any = 0,
    prop: str = "Q_rad",
) -> pint.Quantity | float:
    """Compute radiative heat transfer between parallel gray surfaces with N thermal radiation shields.

    Args:
        T1, T2: Absolute temperatures of surfaces 1 and 2 (Pint K/degC or bare float in K).
        area: Radiating surface area (Pint m^2 or bare float in m^2).
        eps1, eps2: Emissivities of surfaces 1 and 2 (0 < eps <= 1, default 0.85).
        n_shields: Number of interposed radiation shields (>= 0, default 0; shields have emissivity (eps1+eps2)/2).
        prop: ``Q_rad`` [W], ``q_flux`` [W/m^2], or ``shield_factor`` (Q_N / Q_0).
    """
    t1_k = _to_unit(T1, "K") if isinstance(T1, pint.Quantity) else float(T1)
    t2_k = _to_unit(T2, "K") if isinstance(T2, pint.Quantity) else float(T2)
    a_m2 = _to_unit(area, "m**2") if isinstance(area, pint.Quantity) else float(area)
    e1 = _to_float(eps1)
    e2 = _to_float(eps2)
    n_s = _to_float(n_shields)

    if t1_k <= 0 or t2_k <= 0 or a_m2 <= 0 or not (0.0 < e1 <= 1.0) or not (0.0 < e2 <= 1.0) or n_s < 0.0:
        raise ValueError("radiation_heat_transfer requires T1,T2,area > 0, emissivities in (0, 1], and n_shields >= 0.")

    e_s = 0.5 * (e1 + e2)
    r0 = (1.0 / e1) + (1.0 / e2) - 1.0
    r_n = r0 + n_s * ((2.0 / e_s) - 1.0)
    shield_factor = r0 / r_n

    q_rad_w = (_SIGMA_SB * a_m2 * ((t1_k ** 4) - (t2_k ** 4))) / r_n
    q_flux_wm2 = q_rad_w / a_m2

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("q_rad", "q"):
        return ureg.Quantity(round(q_rad_w, 5), "W")
    if pr in ("q_flux", "flux"):
        return ureg.Quantity(round(q_flux_wm2, 5), "W / m**2")
    if pr in ("shield_factor", "factor"):
        return round(shield_factor, 6)
    raise KeyError(
        f"Unknown radiation_heat_transfer property '{prop}'. Expected 'Q_rad', 'q_flux', or 'shield_factor'."
    )

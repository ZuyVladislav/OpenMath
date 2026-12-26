"""Civil infrastructure, Rankine retaining walls, road geometry (SP 34), and Joukowsky water hammer with Pint units.

Provides:
- Rankine gravity/cantilever retaining wall stability check (sliding & overturning):
  `retaining_wall_rankine(H_wall, gamma_soil, phi_deg, B_base, W_wall, mu_base=0.45, q_surcharge=0, prop='FOS_sliding')`
- Highway horizontal curve superelevation & minimum radius (SP 34.13330 / AASHTO):
  `road_curve_superelevation(V_kmh, R_curve, f_lat=0.15, i_max=0.06, prop='i_req')`
- Highway stopping sight distance (SP 34.13330 / AASHTO):
  `road_stopping_distance(V_kmh, grade_pct=0, mu_tire=0.40, t_react=1.5)`
- Direct & indirect Joukowsky water hammer surge pressure:
  `water_hammer_joukowsky(v_flow, c_wave=1200, rho=1000, L_pipe=100, t_close=0.1, prop='dP_max')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

_G0 = 9.80665


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def retaining_wall_rankine(
    H_wall: Any,
    gamma_soil: Any,
    phi_deg: Any,
    B_base: Any,
    W_wall: Any,
    mu_base: Any = 0.45,
    q_surcharge: Any = 0.0,
    prop: str = "FOS_sliding",
) -> pint.Quantity | float | bool:
    """Evaluate active earth pressure and sliding/overturning safety factors of a retaining wall (Rankine theory).

    Args:
        H_wall: Retained soil height H (Pint m/mm or bare float in m).
        gamma_soil: Soil unit weight (Pint kN/m^3 or bare float in kN/m^3).
        phi_deg: Soil internal friction angle phi (Pint deg/rad or bare float in deg).
        B_base: Base footing width B (Pint m/mm or bare float in m).
        W_wall: Stabilizing self-weight per meter length of wall (Pint kN/m or bare float in kN/m).
        mu_base: Base-soil friction coefficient (default 0.45).
        q_surcharge: Uniform surface surcharge load (Pint kPa or kN/m^2, or bare float in kPa, default 0).
        prop: ``K_a``, ``E_a`` [kN/m], ``M_ot`` [kN*m/m], ``M_stab`` [kN*m/m], ``FOS_sliding``, ``FOS_overturning``, or ``ok``.
    """
    h_m = _to_unit(H_wall, "m") if isinstance(H_wall, pint.Quantity) else float(H_wall)
    gam_knm3 = _to_unit(gamma_soil, "kN / m**3") if isinstance(gamma_soil, pint.Quantity) else float(gamma_soil)
    phi_d = _to_unit(phi_deg, "deg") if isinstance(phi_deg, pint.Quantity) else float(phi_deg)
    b_m = _to_unit(B_base, "m") if isinstance(B_base, pint.Quantity) else float(B_base)
    w_knm = _to_unit(W_wall, "kN / m") if isinstance(W_wall, pint.Quantity) else float(W_wall)
    mu_f = _to_float(mu_base)
    q_kpa = _to_unit(q_surcharge, "kPa") if isinstance(q_surcharge, pint.Quantity) else float(q_surcharge)

    if h_m <= 0 or gam_knm3 <= 0 or not (0.0 < phi_d < 89.0) or b_m <= 0 or w_knm <= 0 or mu_f <= 0 or q_kpa < 0:
        raise ValueError("Invalid retaining_wall_rankine parameters.")

    phi_rad = math.radians(phi_d)
    ka = (1.0 - math.sin(phi_rad)) / (1.0 + math.sin(phi_rad))
    ea_soil = 0.5 * ka * gam_knm3 * (h_m ** 2)
    ea_q = ka * q_kpa * h_m
    ea_tot = ea_soil + ea_q

    m_ot = ea_soil * (h_m / 3.0) + ea_q * (h_m / 2.0)
    m_stab = w_knm * (b_m / 2.0)

    fos_sl = (mu_f * w_knm) / ea_tot if ea_tot > 0 else float("inf")
    fos_ot = m_stab / m_ot if m_ot > 0 else float("inf")
    is_ok = bool(fos_sl >= 1.5 and fos_ot >= 2.0)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("k_a", "ka"):
        return round(ka, 6)
    if pr in ("e_a", "ea"):
        return ureg.Quantity(round(ea_tot, 4), "kN / m")
    if pr == "m_ot":
        return ureg.Quantity(round(m_ot, 4), "kN * m / m")
    if pr == "m_stab":
        return ureg.Quantity(round(m_stab, 4), "kN * m / m")
    if pr in ("fos_sliding", "fos_sl", "sliding"):
        return round(fos_sl, 5)
    if pr in ("fos_overturning", "fos_ot", "overturning"):
        return round(fos_ot, 5)
    if pr == "ok":
        return is_ok
    raise KeyError(
        f"Unknown retaining_wall_rankine property '{prop}'. "
        "Expected 'K_a', 'E_a', 'M_ot', 'M_stab', 'FOS_sliding', 'FOS_overturning', or 'ok'."
    )


def road_curve_superelevation(
    V_kmh: Any,
    R_curve: Any,
    f_lat: Any = 0.15,
    i_max: Any = 0.06,
    prop: str = "i_req",
) -> pint.Quantity | float | bool:
    """Compute required highway horizontal curve superelevation and minimum radius per SP 34.13330 / AASHTO.

    Args:
        V_kmh: Design vehicle speed (Pint km/hr or m/s, or bare float in km/h).
        R_curve: Horizontal curve radius (Pint m or bare float in m).
        f_lat: Design side friction factor (default 0.15).
        i_max: Maximum permitted superelevation slope (default 0.06 = 60‰).
        prop: ``i_req`` (dimensionless cross-slope), ``R_min`` [m], or ``ok`` (bool).
    """
    v_ms = _to_unit(V_kmh, "m / s") if isinstance(V_kmh, pint.Quantity) else float(V_kmh) / 3.6
    r_m = _to_unit(R_curve, "m") if isinstance(R_curve, pint.Quantity) else float(R_curve)
    fl = _to_float(f_lat)
    im = _to_float(i_max)

    if v_ms < 0 or r_m <= 0 or fl <= 0 or im < 0:
        raise ValueError("road_curve_superelevation requires V >= 0, R > 0, f_lat > 0, i_max >= 0.")

    i_raw = (v_ms ** 2) / (_G0 * r_m) - fl
    i_req = max(0.0, i_raw)
    r_min = (v_ms ** 2) / (_G0 * (im + fl))
    is_ok = bool(i_raw <= im + 1e-12 and r_m >= r_min - 1e-9)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("i_req", "i", "e_req"):
        return round(i_req, 5)
    if pr in ("r_min", "rmin"):
        return ureg.Quantity(round(r_min, 3), "m")
    if pr == "ok":
        return is_ok
    raise KeyError(f"Unknown road_curve_superelevation property '{prop}'. Expected 'i_req', 'R_min', or 'ok'.")


def road_stopping_distance(
    V_kmh: Any,
    grade_pct: Any = 0.0,
    mu_tire: Any = 0.40,
    t_react: Any = 1.5,
) -> pint.Quantity:
    """Compute highway stopping sight distance (reaction + braking distance) per SP 34.13330 / AASHTO.

    Args:
        V_kmh: Design vehicle speed (Pint km/hr or m/s, or bare float in km/h).
        grade_pct: Longitudinal road grade in percent (+ uphill, - downhill, default 0).
        mu_tire: Longitudinal tire-pavement friction coefficient (default 0.40).
        t_react: Driver perception-reaction time (Pint s or bare float in s, default 1.5 s).
    """
    v_ms = _to_unit(V_kmh, "m / s") if isinstance(V_kmh, pint.Quantity) else float(V_kmh) / 3.6
    g_pct = _to_float(grade_pct)
    mu_f = _to_float(mu_tire)
    t_s = _to_unit(t_react, "s") if isinstance(t_react, pint.Quantity) else float(t_react)

    eff_mu = mu_f + g_pct / 100.0
    if v_ms < 0 or t_s < 0 or eff_mu <= 0.0:
        raise ValueError("road_stopping_distance requires V >= 0, t_react >= 0, and mu_tire + grade_pct/100 > 0.")

    s_stop_m = v_ms * t_s + (v_ms ** 2) / (2.0 * _G0 * eff_mu)
    return get_ureg().Quantity(round(s_stop_m, 3), "m")


def water_hammer_joukowsky(
    v_flow: Any,
    c_wave: Any = 1200.0,
    rho: Any = 1000.0,
    L_pipe: Any = 100.0,
    t_close: Any = 0.1,
    prop: str = "dP_max",
) -> pint.Quantity | bool:
    """Compute direct or indirect Joukowsky water hammer surge pressure and wave reflection phase.

    Args:
        v_flow: Steady liquid flow velocity prior to valve closure (Pint m/s or bare float in m/s).
        c_wave: Pressure wave speed in pipe (Pint m/s or bare float in m/s, default 1200 m/s).
        rho: Fluid density (Pint kg/m^3 or bare float in kg/m^3, default 1000).
        L_pipe: Pipeline length upstream of valve (Pint m or bare float in m, default 100 m).
        t_close: Valve closure duration (Pint s or bare float in s, default 0.1 s).
        prop: ``dP_max`` [MPa], ``T_phase`` [s], or ``is_direct`` (bool: True when t_close <= T_phase).
    """
    v_ms = _to_unit(v_flow, "m / s") if isinstance(v_flow, pint.Quantity) else float(v_flow)
    c_ms = _to_unit(c_wave, "m / s") if isinstance(c_wave, pint.Quantity) else float(c_wave)
    rho_kgm3 = _to_unit(rho, "kg / m**3") if isinstance(rho, pint.Quantity) else float(rho)
    l_m = _to_unit(L_pipe, "m") if isinstance(L_pipe, pint.Quantity) else float(L_pipe)
    t_s = _to_unit(t_close, "s") if isinstance(t_close, pint.Quantity) else float(t_close)

    if v_ms < 0 or c_ms <= 0 or rho_kgm3 <= 0 or l_m <= 0 or t_s <= 0:
        raise ValueError("water_hammer_joukowsky requires v_flow >= 0 and strictly positive c_wave, rho, L_pipe, t_close.")

    t_phase_s = (2.0 * l_m) / c_ms
    is_direct = bool(t_s <= t_phase_s + 1e-12)
    dp_direct_pa = rho_kgm3 * c_ms * v_ms
    dp_pa = dp_direct_pa if is_direct else dp_direct_pa * (t_phase_s / t_s)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("dp_max", "dp", "pressure"):
        return ureg.Quantity(round(dp_pa / 1e6, 5), "MPa")
    if pr in ("t_phase", "t_p", "phase"):
        return ureg.Quantity(round(t_phase_s, 5), "s")
    if pr in ("is_direct", "direct"):
        return is_direct
    raise KeyError(
        f"Unknown water_hammer_joukowsky property '{prop}'. Expected 'dP_max', 'T_phase', or 'is_direct'."
    )

"""Oil & gas tubulars (API 5C3), Weymouth gas pipelines, and driven piles (SP 24.13330) with Pint units.

Provides:
- Casing burst & elastic collapse resistance (API 5C3 / ISO 10400 / GOST 632):
  `casing_burst_collapse(D_out, wall, Sy, SF_burst=1.1, prop='P_burst')`
- High-pressure gas pipeline flow capacity (Weymouth equation, GPSA / Menon):
  `gas_pipeline_weymouth(P1, P2, D_in, L_pipe, T_gas=288, Z_comp=0.90, SG_gas=0.60, prop='Q_std_m3_h')`
- Driven pile bearing capacity in soil (SP 24.13330.2021 Sec. 7.2.2):
  `sp24_driven_pile_capacity(side_or_d, L_embed, R_tip, f_side, gamma_c=1.0, gamma_cr=1.0, gamma_cf=1.0, shape='square', prop='N_allow')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

# API 5C3 steel elastic constants for collapse formula
_E_API_STEEL_MPA = 206842.7
_NU_API_STEEL = 0.30


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def casing_burst_collapse(
    D_out: Any,
    wall: Any,
    Sy: Any,
    SF_burst: Any = 1.1,
    prop: str = "P_burst",
) -> pint.Quantity | float:
    """Compute oilfield casing internal yield (burst), allowable pressure, elastic collapse, and D/t (API 5C3 / GOST 632).

    Args:
        D_out: Outside casing diameter (Pint mm/m/in or bare float in mm).
        wall: Nominal wall thickness t (Pint mm/m/in or bare float in mm).
        Sy: Minimum specified yield strength (Pint MPa/Pa/psi or bare float in MPa).
        SF_burst: Burst design safety factor (default 1.1).
        prop: ``P_burst`` [MPa], ``P_allow`` [MPa], ``P_collapse_elastic`` [MPa], or ``D_t_ratio``.
    """
    d_mm = _to_unit(D_out, "mm") if isinstance(D_out, pint.Quantity) else float(D_out)
    t_mm = _to_unit(wall, "mm") if isinstance(wall, pint.Quantity) else float(wall)
    sy_mpa = _to_unit(Sy, "MPa") if isinstance(Sy, pint.Quantity) else float(Sy)
    sf = _to_float(SF_burst)

    if d_mm <= 0 or t_mm <= 0 or t_mm >= 0.5 * d_mm or sy_mpa <= 0 or sf <= 0:
        raise ValueError("casing_burst_collapse requires 0 < wall < D_out/2, Sy > 0, and SF_burst > 0.")

    dt = d_mm / t_mm
    # API 5C3 Sec. 4.1 Barlow internal yield with 12.5% wall thickness manufacturing tolerance (0.875)
    p_burst_mpa = 0.875 * (2.0 * sy_mpa * t_mm) / d_mm
    p_allow_mpa = p_burst_mpa / sf
    p_col_el_mpa = (2.0 * _E_API_STEEL_MPA) / ((1.0 - _NU_API_STEEL ** 2) * dt * ((dt - 1.0) ** 2))

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("p_burst", "burst"):
        return ureg.Quantity(round(p_burst_mpa, 4), "MPa")
    if pr in ("p_allow", "allow"):
        return ureg.Quantity(round(p_allow_mpa, 4), "MPa")
    if pr in ("p_collapse_elastic", "p_collapse", "collapse"):
        return ureg.Quantity(round(p_col_el_mpa, 4), "MPa")
    if pr in ("d_t_ratio", "d_t", "dt"):
        return round(dt, 4)
    raise KeyError(
        f"Unknown casing_burst_collapse property '{prop}'. "
        "Expected 'P_burst', 'P_allow', 'P_collapse_elastic', or 'D_t_ratio'."
    )


def gas_pipeline_weymouth(
    P1: Any,
    P2: Any,
    D_in: Any,
    L_pipe: Any,
    T_gas: Any = 288.0,
    Z_comp: Any = 0.90,
    SG_gas: Any = 0.60,
    prop: str = "Q_std_m3_h",
) -> pint.Quantity | float:
    """Compute high-pressure gas transmission pipeline flow rate and mean gas velocity via Weymouth equation.

    Args:
        P1: Upstream absolute pressure (Pint MPa/bar/kPa/Pa or bare float in MPa).
        P2: Downstream absolute pressure (Pint MPa/bar/kPa/Pa or bare float in MPa; P2 < P1).
        D_in: Internal pipe diameter (Pint mm/m or bare float in mm).
        L_pipe: Pipeline segment length (Pint km/m or bare float in km).
        T_gas: Flowing gas temperature (Pint K/degC or bare float in K, default 288 K).
        Z_comp: Average gas compressibility factor Z (default 0.90).
        SG_gas: Gas specific gravity relative to air (default 0.60 for natural gas).
        prop: ``Q_std_m3_h`` [m^3/h], ``Q_std_m3_day`` [m^3/day], or ``v_mean`` [m/s].
    """
    p1_kpa = _to_unit(P1, "kPa") if isinstance(P1, pint.Quantity) else float(P1) * 1000.0
    p2_kpa = _to_unit(P2, "kPa") if isinstance(P2, pint.Quantity) else float(P2) * 1000.0
    d_mm = _to_unit(D_in, "mm") if isinstance(D_in, pint.Quantity) else float(D_in)
    l_km = _to_unit(L_pipe, "km") if isinstance(L_pipe, pint.Quantity) else float(L_pipe)
    t_k = _to_unit(T_gas, "K") if isinstance(T_gas, pint.Quantity) else float(T_gas)
    z_f = _to_float(Z_comp)
    sg_f = _to_float(SG_gas)

    if p1_kpa <= p2_kpa or p2_kpa <= 0 or d_mm <= 0 or l_km <= 0 or t_k <= 0 or z_f <= 0 or sg_f <= 0:
        raise ValueError("gas_pipeline_weymouth requires P1 > P2 > 0 and strictly positive D_in, L_pipe, T_gas, Z, SG.")

    # Standard reference conditions (ISO 13443 / GPSA): T_b = 288.15 K, P_b = 101.325 kPa
    t_b = 288.15
    p_b = 101.325
    q_std_day = (
        3.7435e-3
        * (t_b / p_b)
        * math.sqrt((p1_kpa ** 2 - p2_kpa ** 2) / (sg_f * t_k * l_km * z_f))
        * (d_mm ** (8.0 / 3.0))
    )
    q_std_h = q_std_day / 24.0

    # Mean flowing pressure and actual mean gas velocity
    p_mean_kpa = (2.0 / 3.0) * (p1_kpa + p2_kpa - (p1_kpa * p2_kpa) / (p1_kpa + p2_kpa))
    q_std_s = q_std_h / 3600.0
    q_act_m3s = q_std_s * (p_b / p_mean_kpa) * (t_k / t_b) * z_f
    area_m2 = math.pi * ((d_mm / 1000.0) ** 2) / 4.0
    v_mean_ms = q_act_m3s / area_m2

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("q_std_m3_h", "q_h", "q"):
        return ureg.Quantity(round(q_std_h, 3), "m**3 / hour")
    if pr in ("q_std_m3_day", "q_day"):
        return ureg.Quantity(round(q_std_day, 2), "m**3 / day")
    if pr in ("v_mean", "v", "vel"):
        return ureg.Quantity(round(v_mean_ms, 4), "m / s")
    raise KeyError(
        f"Unknown gas_pipeline_weymouth property '{prop}'. Expected 'Q_std_m3_h', 'Q_std_m3_day', or 'v_mean'."
    )


def sp24_driven_pile_capacity(
    side_or_d: Any,
    L_embed: Any,
    R_tip: Any,
    f_side: Any,
    gamma_c: Any = 1.0,
    gamma_cr: Any = 1.0,
    gamma_cf: Any = 1.0,
    shape: str = "square",
    prop: str = "N_allow",
) -> pint.Quantity:
    """Compute driven pile tip, shaft, ultimate (F_d), and allowable (N_allow) capacity per SP 24.13330.2021.

    Args:
        side_or_d: Square pile side width or circular pile diameter (Pint m/mm/cm or bare float in m).
        L_embed: Embedded pile length in bearing soil (Pint m/mm or bare float in m).
        R_tip: Design soil resistance under pile tip R (Pint kPa/MPa or bare float in kPa).
        f_side: Mean design shaft skin friction f_i (Pint kPa/MPa or bare float in kPa).
        gamma_c, gamma_cr, gamma_cf: SP 24.13330 working condition factors (default 1.0).
        shape: ``square`` (default) or ``circle`` / ``round``.
        prop: ``F_tip`` [kN], ``F_side`` [kN], ``F_d`` [kN], or ``N_allow`` [kN] (F_d / 1.4).
    """
    b_m = _to_unit(side_or_d, "m") if isinstance(side_or_d, pint.Quantity) else float(side_or_d)
    l_m = _to_unit(L_embed, "m") if isinstance(L_embed, pint.Quantity) else float(L_embed)
    r_kpa = _to_unit(R_tip, "kPa") if isinstance(R_tip, pint.Quantity) else float(R_tip)
    f_kpa = _to_unit(f_side, "kPa") if isinstance(f_side, pint.Quantity) else float(f_side)
    gc = _to_float(gamma_c)
    gcr = _to_float(gamma_cr)
    gcf = _to_float(gamma_cf)

    if b_m <= 0 or l_m <= 0 or r_kpa < 0 or f_kpa < 0 or gc <= 0 or gcr <= 0 or gcf <= 0:
        raise ValueError("Invalid sp24_driven_pile_capacity parameters.")

    sh = str(shape).strip().lower()
    if sh in ("square", "sq", "квадрат"):
        area_m2 = b_m * b_m
        perim_m = 4.0 * b_m
    elif sh in ("circle", "round", "cyl", "круг"):
        area_m2 = math.pi * (b_m ** 2) / 4.0
        perim_m = math.pi * b_m
    else:
        raise KeyError(f"Unknown pile shape '{shape}'. Expected 'square' or 'circle'.")

    f_tip_kn = gc * gcr * r_kpa * area_m2
    f_side_kn = gc * gcf * f_kpa * perim_m * l_m
    f_d_kn = f_tip_kn + f_side_kn
    # SP 24.13330 Sec. 7.1.11 reliability factor gamma_k = 1.4 for analytical soil calculation
    n_allow_kn = f_d_kn / 1.4

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("f_tip", "tip"):
        return ureg.Quantity(round(f_tip_kn, 4), "kN")
    if pr in ("f_side", "side"):
        return ureg.Quantity(round(f_side_kn, 4), "kN")
    if pr in ("f_d", "fd", "ultimate"):
        return ureg.Quantity(round(f_d_kn, 4), "kN")
    if pr in ("n_allow", "n", "allow"):
        return ureg.Quantity(round(n_allow_kn, 4), "kN")
    raise KeyError(
        f"Unknown sp24_driven_pile_capacity property '{prop}'. Expected 'F_tip', 'F_side', 'F_d', or 'N_allow'."
    )

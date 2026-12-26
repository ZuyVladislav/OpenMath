"""Saturated steam (IAPWS-IF97), ISO 2533 Standard Atmosphere (ISA), aerodynamics, and orbital mechanics with Pint units.

Provides:
- Saturated steam (0.01..370 degC, IAPWS-IF97 reference grid):
  * `steam_sat_pressure(T)` [MPa]
  * `steam_sat_temp(P)` [degC]
  * `steam_sat_enthalpy(T, prop='h_g')` (`h_f`, `h_g`, `h_fg` [kJ/kg])
  * `steam_sat_density(T, prop='rho_g')` (`rho_f`, `rho_g` [kg/m^3])
- International Standard Atmosphere ISA (ISO 2533, 0..50 km):
  * `isa_atmosphere(altitude, prop='rho')` (`T` [K], `P` [Pa], `rho` [kg/m^3], `a` [m/s], `mu` [Pa*s])
- Aerodynamics & Orbital Mechanics:
  * `aero_lift_drag(rho, V, S, Cl, Cd, prop='L')` (`L`, `D` [N], `q` [Pa], `LD`)
  * `mach_number(V, T=288.15)` (dimensionless)
  * `tsiolkovsky_dv(Isp, m0, mf)` [m/s]
  * `orbital_velocity(altitude)` [km/s]
  * `orbital_period(altitude)` [min]

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

# IAPWS-IF97 saturated water/steam reference table (0.01 .. 370 degC)
# Columns: (T_C, P_MPa, h_f_kJkg, h_g_kJkg, rho_f_kgm3, rho_g_kgm3)
_STEAM_TABLE: tuple[tuple[float, float, float, float, float, float], ...] = (
    (0.01,  0.0006117, 0.0,     2500.9, 999.8,  0.004855),
    (5.0,   0.0008726, 21.02,   2510.1, 999.9,  0.006798),
    (10.0,  0.0012281, 42.02,   2519.2, 999.7,  0.009407),
    (20.0,  0.0023392, 83.91,   2537.4, 998.2,  0.017314),
    (30.0,  0.0042469, 125.74,  2555.6, 995.6,  0.030415),
    (40.0,  0.0073851, 167.53,  2573.5, 992.2,  0.051242),
    (50.0,  0.012352,  209.34,  2591.3, 988.0,  0.083147),
    (60.0,  0.019947,  251.18,  2608.8, 983.2,  0.13043),
    (70.0,  0.031202,  293.07,  2626.1, 977.8,  0.19843),
    (80.0,  0.047416,  335.02,  2643.0, 971.8,  0.29367),
    (90.0,  0.070183,  377.04,  2659.6, 965.3,  0.42390),
    (100.0, 0.10142,   419.17,  2675.6, 958.4,  0.59817),
    (110.0, 0.14338,   461.42,  2691.1, 951.0,  0.82693),
    (120.0, 0.19867,   503.81,  2706.0, 943.1,  1.1221),
    (140.0, 0.36154,   589.16,  2733.5, 926.1,  1.9667),
    (160.0, 0.61823,   675.47,  2757.5, 907.4,  3.2596),
    (180.0, 1.0028,    763.05,  2777.2, 887.0,  5.1574),
    (200.0, 1.5549,    852.26,  2792.0, 864.7,  7.8610),
    (220.0, 2.3196,    943.58,  2801.0, 840.2,  11.615),
    (240.0, 3.3470,    1037.6,  2803.0, 813.4,  16.750),
    (260.0, 4.6923,    1135.0,  2796.6, 783.6,  23.717),
    (280.0, 6.4166,    1236.9,  2779.9, 750.3,  33.178),
    (300.0, 8.5879,    1345.0,  2749.6, 712.1,  46.168),
    (320.0, 11.284,    1462.2,  2700.6, 667.1,  64.590),
    (340.0, 14.601,    1594.5,  2621.8, 610.7,  92.764),
    (360.0, 18.666,    1761.7,  2481.5, 527.6,  143.90),
    (370.0, 21.044,    1890.7,  2334.5, 451.4,  201.84),
)

# ISO 2533 Standard Atmosphere layers (0 .. 51 km):
# (h_base_m, T_base_K, lapse_K_per_m, P_base_Pa)
_ISA_LAYERS: tuple[tuple[float, float, float, float], ...] = (
    (0.0,     288.15, -0.0065, 101325.0),
    (11000.0, 216.65,  0.0,    22632.06),
    (20000.0, 216.65,  0.0010, 5474.889),
    (32000.0, 228.65,  0.0028, 868.0187),
    (47000.0, 270.65,  0.0,    110.9063),
)

_G0 = 9.80665  # m/s^2
_R_AIR = 287.05287  # J / (kg * K)
_GAMMA_AIR = 1.4
_MU_EARTH = 3.986004418e14  # m^3 / s^2
_R_EARTH = 6_371_000.0  # m


def _to_temp_c(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        try:
            return float(val.to("degC").magnitude)
        except Exception:
            return float(val.to("K").magnitude) - 273.15
    return float(val)


def _to_temp_k(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("K").magnitude)
    return float(val)


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def _bracket_steam_by_T(t_c: float) -> tuple[int, float]:
    if t_c < _STEAM_TABLE[0][0] - 1e-6 or t_c > _STEAM_TABLE[-1][0] + 1e-6:
        raise ValueError(f"Saturated steam temperature T={t_c:.2f} degC out of range [0.01, 370] degC.")
    t_clamped = max(_STEAM_TABLE[0][0], min(_STEAM_TABLE[-1][0], t_c))
    for i in range(len(_STEAM_TABLE) - 1):
        t0, t1 = _STEAM_TABLE[i][0], _STEAM_TABLE[i + 1][0]
        if t0 <= t_clamped <= t1:
            return i, (t_clamped - t0) / (t1 - t0)
    return len(_STEAM_TABLE) - 2, 1.0


def steam_sat_pressure(T: Any) -> pint.Quantity:
    """Compute saturated steam pressure P_sat [MPa] at temperature T (0.01..370 degC, IAPWS-IF97)."""
    t_c = _to_temp_c(T)
    i, _ = _bracket_steam_by_T(t_c)
    t0, p0 = _STEAM_TABLE[i][0] + 273.15, _STEAM_TABLE[i][1]
    t1, p1 = _STEAM_TABLE[i + 1][0] + 273.15, _STEAM_TABLE[i + 1][1]
    t_k = max(t0, min(t1, t_c + 273.15))
    # Clausius-Clapeyron log-linear interpolation in 1/T
    w = (1.0 / t_k - 1.0 / t0) / (1.0 / t1 - 1.0 / t0)
    p_mpa = math.exp(math.log(p0) + w * (math.log(p1) - math.log(p0)))
    return get_ureg().Quantity(round(p_mpa, 6), "MPa")


def steam_sat_temp(P: Any) -> pint.Quantity:
    """Compute saturation temperature T_sat [degC] for steam pressure P (Pint Pa/bar/MPa or bare MPa)."""
    p_mpa = _to_unit(P, "MPa") if isinstance(P, pint.Quantity) else float(P)
    p_min, p_max = _STEAM_TABLE[0][1], _STEAM_TABLE[-1][1]
    if p_mpa < p_min * 0.999 or p_mpa > p_max * 1.001:
        raise ValueError(f"Saturated steam pressure P={p_mpa:.6f} MPa out of range [{p_min}, {p_max}] MPa.")
    p_c = max(p_min, min(p_max, p_mpa))
    for i in range(len(_STEAM_TABLE) - 1):
        p0, p1 = _STEAM_TABLE[i][1], _STEAM_TABLE[i + 1][1]
        if p0 <= p_c <= p1:
            t0, t1 = _STEAM_TABLE[i][0] + 273.15, _STEAM_TABLE[i + 1][0] + 273.15
            w = (math.log(p_c) - math.log(p0)) / (math.log(p1) - math.log(p0))
            inv_t = (1.0 / t0) + w * (1.0 / t1 - 1.0 / t0)
            t_degc = (1.0 / inv_t) - 273.15
            return get_ureg().Quantity(round(t_degc, 3), "degC")
    return get_ureg().Quantity(_STEAM_TABLE[-1][0], "degC")


def steam_sat_enthalpy(T: Any, prop: str = "h_g") -> pint.Quantity:
    """Compute saturated water/steam specific enthalpy (`h_f`, `h_g`, or `h_fg` [kJ/kg]) at T (0.01..370 degC)."""
    t_c = _to_temp_c(T)
    i, frac = _bracket_steam_by_T(t_c)
    hf = _STEAM_TABLE[i][2] + frac * (_STEAM_TABLE[i + 1][2] - _STEAM_TABLE[i][2])
    hg = _STEAM_TABLE[i][3] + frac * (_STEAM_TABLE[i + 1][3] - _STEAM_TABLE[i][3])

    p = str(prop).strip().lower()
    ureg = get_ureg()
    if p in ("h_f", "hf", "liquid"):
        return ureg.Quantity(round(hf, 3), "kJ / kg")
    if p in ("h_g", "hg", "vapor", "steam"):
        return ureg.Quantity(round(hg, 3), "kJ / kg")
    if p in ("h_fg", "hfg", "latent", "r"):
        return ureg.Quantity(round(hg - hf, 3), "kJ / kg")
    raise KeyError(f"Unknown steam_sat_enthalpy property '{prop}'. Expected 'h_f', 'h_g', or 'h_fg'.")


def steam_sat_density(T: Any, prop: str = "rho_g") -> pint.Quantity:
    """Compute saturated liquid (`rho_f`) or vapor (`rho_g`) density [kg/m^3] at T (0.01..370 degC)."""
    t_c = _to_temp_c(T)
    i, frac = _bracket_steam_by_T(t_c)
    rf = _STEAM_TABLE[i][4] + frac * (_STEAM_TABLE[i + 1][4] - _STEAM_TABLE[i][4])
    # Log-linear interpolation for vapor density
    rg0, rg1 = _STEAM_TABLE[i][5], _STEAM_TABLE[i + 1][5]
    rg = math.exp(math.log(rg0) + frac * (math.log(rg1) - math.log(rg0)))

    p = str(prop).strip().lower()
    ureg = get_ureg()
    if p in ("rho_f", "rhof", "liquid"):
        return ureg.Quantity(round(rf, 4), "kg / m**3")
    if p in ("rho_g", "rhog", "vapor", "steam"):
        return ureg.Quantity(round(rg, 6), "kg / m**3")
    raise KeyError(f"Unknown steam_sat_density property '{prop}'. Expected 'rho_f' or 'rho_g'.")


def isa_atmosphere(altitude: Any, prop: str = "rho") -> pint.Quantity:
    """Compute ISO 2533 International Standard Atmosphere (ISA) properties for altitude 0..50 km.

    Args:
        altitude: Geopotential altitude (Pint m/km/ft or bare float in m).
        prop: ``T`` [K], ``P`` [Pa], ``rho`` [kg/m^3], ``a`` [m/s] (speed of sound), ``mu`` [Pa*s] (Sutherland viscosity).
    """
    h_m = _to_unit(altitude, "m") if isinstance(altitude, pint.Quantity) else float(altitude)
    if h_m < -2000.0 or h_m > 51000.0:
        raise ValueError(f"ISA altitude {h_m:.1f} m out of supported range [0, 50000] m.")

    # Select layer
    layer = _ISA_LAYERS[0]
    for candidate in _ISA_LAYERS:
        if h_m >= candidate[0]:
            layer = candidate
    hb, tb, lapse, pb = layer
    dh = h_m - hb

    if abs(lapse) < 1e-12:
        T_k = tb
        P_pa = pb * math.exp(-_G0 * dh / (_R_AIR * tb))
    else:
        T_k = tb + lapse * dh
        P_pa = pb * ((T_k / tb) ** (-_G0 / (lapse * _R_AIR)))

    rho = P_pa / (_R_AIR * T_k)
    a_ms = math.sqrt(_GAMMA_AIR * _R_AIR * T_k)
    # Sutherland's law for dry air dynamic viscosity [Pa*s]
    mu_pas = 1.458e-6 * (T_k ** 1.5) / (T_k + 110.4)

    ureg = get_ureg()
    p = str(prop).strip().lower()
    if p == "t":
        return ureg.Quantity(round(T_k, 4), "K")
    if p == "p":
        return ureg.Quantity(round(P_pa, 4), "Pa")
    if p in ("rho", "density"):
        return ureg.Quantity(round(rho, 6), "kg / m**3")
    if p in ("a", "c", "sound_speed"):
        return ureg.Quantity(round(a_ms, 4), "m / s")
    if p in ("mu", "viscosity"):
        return ureg.Quantity(mu_pas, "Pa * s")
    raise KeyError(f"Unknown isa_atmosphere property '{prop}'. Expected 'T', 'P', 'rho', 'a', or 'mu'.")


def aero_lift_drag(
    rho: Any,
    V: Any,
    S: Any,
    Cl: Any,
    Cd: Any,
    prop: str = "L",
) -> pint.Quantity | float:
    """Compute aerodynamic lift L [N], drag D [N], dynamic pressure q [Pa], or L/D ratio."""
    rho_si = _to_unit(rho, "kg / m**3") if isinstance(rho, pint.Quantity) else float(rho)
    v_ms = _to_unit(V, "m / s") if isinstance(V, pint.Quantity) else float(V)
    s_m2 = _to_unit(S, "m**2") if isinstance(S, pint.Quantity) else float(S)
    cl_f = _to_float(Cl)
    cd_f = _to_float(Cd)
    if rho_si <= 0 or s_m2 <= 0 or v_ms < 0:
        raise ValueError("aero_lift_drag requires rho > 0, S > 0, and V >= 0.")

    q_pa = 0.5 * rho_si * (v_ms ** 2)
    lift_n = q_pa * s_m2 * cl_f
    drag_n = q_pa * s_m2 * cd_f

    ureg = get_ureg()
    p = str(prop).strip().lower()
    if p in ("l", "lift"):
        return ureg.Quantity(round(lift_n, 4), "N")
    if p in ("d", "drag"):
        return ureg.Quantity(round(drag_n, 4), "N")
    if p in ("q", "q_dyn"):
        return ureg.Quantity(round(q_pa, 4), "Pa")
    if p in ("ld", "l_d", "ratio"):
        if abs(cd_f) < 1e-12:
            raise ValueError("Drag coefficient Cd must be non-zero for L/D ratio.")
        return round(cl_f / cd_f, 4)
    raise KeyError(f"Unknown aero_lift_drag property '{prop}'. Expected 'L', 'D', 'q', or 'LD'.")


def mach_number(V: Any, T: Any = 288.15) -> float:
    """Compute Mach number M = V / sqrt(gamma * R * T) in dry air."""
    v_ms = _to_unit(V, "m / s") if isinstance(V, pint.Quantity) else float(V)
    t_k = _to_temp_k(T)
    if t_k <= 0 or v_ms < 0:
        raise ValueError("mach_number requires V >= 0 and T > 0 K.")
    a_ms = math.sqrt(_GAMMA_AIR * _R_AIR * t_k)
    return round(v_ms / a_ms, 6)


def tsiolkovsky_dv(Isp: Any, m0: Any, mf: Any) -> pint.Quantity:
    """Compute rocket delta-v [m/s] via Tsiolkovsky equation: ``dv = Isp * g0 * ln(m0 / mf)``."""
    isp_s = _to_unit(Isp, "s") if isinstance(Isp, pint.Quantity) else float(Isp)
    m0_f = _to_unit(m0, "kg") if isinstance(m0, pint.Quantity) else float(m0)
    mf_f = _to_unit(mf, "kg") if isinstance(mf, pint.Quantity) else float(mf)
    if isp_s <= 0 or m0_f <= 0 or mf_f <= 0 or m0_f < mf_f:
        raise ValueError("tsiolkovsky_dv requires Isp > 0 and m0 >= mf > 0.")
    dv_ms = isp_s * _G0 * math.log(m0_f / mf_f)
    return get_ureg().Quantity(round(dv_ms, 4), "m / s")


def orbital_velocity(altitude: Any) -> pint.Quantity:
    """Compute circular Earth orbital velocity [km/s] at altitude h (Pint km/m or bare float in km)."""
    h_m = _to_unit(altitude, "m") if isinstance(altitude, pint.Quantity) else float(altitude) * 1000.0
    if h_m < 0:
        raise ValueError("Orbital altitude must be non-negative.")
    r_m = _R_EARTH + h_m
    v_kms = math.sqrt(_MU_EARTH / r_m) / 1000.0
    return get_ureg().Quantity(round(v_kms, 5), "km / s")


def orbital_period(altitude: Any) -> pint.Quantity:
    """Compute circular Earth orbital period [min] at altitude h (Pint km/m or bare float in km)."""
    h_m = _to_unit(altitude, "m") if isinstance(altitude, pint.Quantity) else float(altitude) * 1000.0
    if h_m < 0:
        raise ValueError("Orbital altitude must be non-negative.")
    r_m = _R_EARTH + h_m
    t_min = (2.0 * math.pi * math.sqrt((r_m ** 3) / _MU_EARTH)) / 60.0
    return get_ureg().Quantity(round(t_min, 4), "min")

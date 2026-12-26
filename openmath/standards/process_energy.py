"""Chemical process engineering, oil & gas, and renewable energy / energy audit library with Pint units.

Provides:
- Peng-Robinson real gas Equation of State: `eos_peng_robinson(T, P, Tc, Pc, omega, prop='Z')`
- Reaction kinetics & solution chemistry: `arrhenius_rate(A, Ea, T)`, `ph_henderson(pKa, c_base, c_acid)`
- Equipment corrosion allowance: `corrosion_allowance(rate_mm_yr, design_life_yr, min_allow_mm=1.0)` [mm]
- Renewable energy & decarbonization:
  * `pv_array_output(area, irradiance, eta_stc=0.21, temp_C=25, gamma_pct_K=-0.35)` [kW]
  * `wind_turbine_power(rotor_diam, wind_speed, Cp=0.42, rho=1.225)` [kW]
  * `energy_co2_savings(E_annual_kWh, grid_factor=0.45)` [tonne]

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint

from openmath.units import get_ureg

_R_GAS = 8.314462618  # J / (mol * K)


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def eos_peng_robinson(
    T: Any,
    P: Any,
    Tc: Any,
    Pc: Any,
    omega: Any,
    prop: str = "Z",
) -> pint.Quantity | float:
    """Solve Peng-Robinson cubic Equation of State for real gas compressibility Z or molar volume V_m.

    Args:
        T: Fluid temperature (Pint K/degC or bare float in K).
        P: Fluid pressure (Pint Pa/bar/MPa or bare float in Pa).
        Tc: Critical temperature (Pint K/degC or bare float in K).
        Pc: Critical pressure (Pint Pa/bar/MPa or bare float in Pa).
        omega: Pitzer acentric factor (dimensionless).
        prop: ``'Z'`` (vapor compressibility factor, default), ``'Z_liquid'`` (liquid root),
              ``'V_m'`` (molar volume [m^3/mol]), or ``'rho_molar'`` [mol/m^3].
    """
    t_k = _to_unit(T, "K") if isinstance(T, pint.Quantity) else float(T)
    p_pa = _to_unit(P, "Pa") if isinstance(P, pint.Quantity) else float(P)
    tc_k = _to_unit(Tc, "K") if isinstance(Tc, pint.Quantity) else float(Tc)
    pc_pa = _to_unit(Pc, "Pa") if isinstance(Pc, pint.Quantity) else float(Pc)
    w = _to_float(omega)

    if t_k <= 0 or p_pa <= 0 or tc_k <= 0 or pc_pa <= 0:
        raise ValueError("Peng-Robinson EOS requires strictly positive T, P, Tc, Pc.")

    tr = t_k / tc_k
    pr = p_pa / pc_pa
    kappa = 0.37464 + 1.54226 * w - 0.26992 * (w ** 2)
    alpha = (1.0 + kappa * (1.0 - math.sqrt(tr))) ** 2

    A = 0.45724 * pr * alpha / (tr ** 2)
    B = 0.07780 * pr / tr

    # Z^3 - (1 - B)*Z^2 + (A - 3*B^2 - 2*B)*Z - (A*B - B^2 - B^3) = 0
    coeffs = [1.0, -(1.0 - B), A - 3.0 * (B ** 2) - 2.0 * B, -(A * B - (B ** 2) - (B ** 3))]
    roots = np.roots(coeffs)
    real_roots = sorted(float(r.real) for r in roots if abs(r.imag) < 1e-7 and r.real > B)
    if not real_roots:
        real_roots = sorted(float(r.real) for r in roots if abs(r.imag) < 1e-6 and r.real > 0)
    if not real_roots:
        raise ValueError("Peng-Robinson EOS failed to find a positive real compressibility root.")

    z_vap = real_roots[-1]
    z_liq = real_roots[0]

    ureg = get_ureg()
    pr_key = str(prop).strip().lower()
    if pr_key in ("z", "z_vapor", "z_vap"):
        return round(z_vap, 6)
    if pr_key in ("z_liquid", "z_liq"):
        return round(z_liq, 6)
    if pr_key in ("v_m", "vm", "molar_volume"):
        vm = z_vap * _R_GAS * t_k / p_pa  # m^3 / mol
        return ureg.Quantity(vm, "m**3 / mol")
    if pr_key in ("rho_molar", "c_molar"):
        vm = z_vap * _R_GAS * t_k / p_pa
        return ureg.Quantity(1.0 / vm, "mol / m**3")
    raise KeyError(
        f"Unknown eos_peng_robinson property '{prop}'. Expected 'Z', 'Z_liquid', 'V_m', or 'rho_molar'."
    )


def arrhenius_rate(A: Any, Ea: Any, T: Any) -> float:
    """Compute chemical reaction rate constant via Arrhenius law: ``k = A * exp(-Ea / (R * T))``.

    Args:
        A: Pre-exponential frequency factor (same units as returned k).
        Ea: Activation energy (Pint J/mol or kJ/mol, or bare float in J/mol).
        T: Absolute temperature (Pint K/degC or bare float in K).
    """
    a_val = _to_float(A)
    ea_jmol = _to_unit(Ea, "J / mol") if isinstance(Ea, pint.Quantity) else float(Ea)
    t_k = _to_unit(T, "K") if isinstance(T, pint.Quantity) else float(T)
    if a_val < 0 or t_k <= 0:
        raise ValueError("arrhenius_rate requires A >= 0 and T > 0 K.")
    return float(a_val * math.exp(-ea_jmol / (_R_GAS * t_k)))


def ph_henderson(pKa: Any, c_base: Any, c_acid: Any) -> float:
    """Compute buffer solution pH via the Henderson-Hasselbalch equation: ``pH = pKa + log10(c_base / c_acid)``."""
    pka = _to_float(pKa)
    cb = _to_float(c_base)
    ca = _to_float(c_acid)
    if cb <= 0 or ca <= 0:
        raise ValueError("Buffer concentrations c_base and c_acid must be strictly positive.")
    return round(pka + math.log10(cb / ca), 4)


def corrosion_allowance(
    rate_mm_yr: Any,
    design_life_yr: Any,
    min_allow_mm: Any = 1.0,
) -> pint.Quantity:
    """Compute pressure vessel / pipeline corrosion allowance [mm]: ``max(min_allow_mm, rate * design_life)``."""
    r = _to_unit(rate_mm_yr, "mm / year") if isinstance(rate_mm_yr, pint.Quantity) else float(rate_mm_yr)
    life = _to_unit(design_life_yr, "year") if isinstance(design_life_yr, pint.Quantity) else float(design_life_yr)
    cmin = _to_unit(min_allow_mm, "mm") if isinstance(min_allow_mm, pint.Quantity) else float(min_allow_mm)
    if r < 0 or life < 0 or cmin < 0:
        raise ValueError("Corrosion rate, design life, and minimum allowance must be non-negative.")
    return get_ureg().Quantity(round(max(cmin, r * life), 4), "mm")


def pv_array_output(
    area: Any,
    irradiance: Any,
    eta_stc: Any = 0.21,
    temp_C: Any = 25.0,
    gamma_pct_K: Any = -0.35,
) -> pint.Quantity:
    """Compute solar photovoltaic array electric power output [kW] with cell temperature derating.

    Formula: ``P = area * irradiance * eta_stc * (1 + (gamma_pct_K / 100) * (temp_C - 25))``.
    """
    a_m2 = _to_unit(area, "m**2") if isinstance(area, pint.Quantity) else float(area)
    g_wm2 = _to_unit(irradiance, "W / m**2") if isinstance(irradiance, pint.Quantity) else float(irradiance)
    eta = _to_float(eta_stc)
    tc = _to_unit(temp_C, "degC") if isinstance(temp_C, pint.Quantity) else float(temp_C)
    gamma = _to_float(gamma_pct_K)

    if a_m2 <= 0 or g_wm2 < 0 or eta <= 0 or eta > 1.0:
        raise ValueError("pv_array_output requires area > 0, irradiance >= 0, and 0 < eta_stc <= 1.")
    temp_factor = max(0.0, 1.0 + (gamma / 100.0) * (tc - 25.0))
    p_kw = (a_m2 * g_wm2 * eta * temp_factor) / 1000.0
    return get_ureg().Quantity(round(p_kw, 4), "kW")


def wind_turbine_power(
    rotor_diam: Any,
    wind_speed: Any,
    Cp: Any = 0.42,
    rho: Any = 1.225,
) -> pint.Quantity:
    """Compute wind turbine mechanical/electrical power output [kW]: ``0.5 * rho * A * Cp * v^3``."""
    d_m = _to_unit(rotor_diam, "m") if isinstance(rotor_diam, pint.Quantity) else float(rotor_diam)
    v_ms = _to_unit(wind_speed, "m / s") if isinstance(wind_speed, pint.Quantity) else float(wind_speed)
    cp_f = _to_float(Cp)
    rho_kgm3 = _to_unit(rho, "kg / m**3") if isinstance(rho, pint.Quantity) else float(rho)

    betz = 16.0 / 27.0
    if d_m <= 0 or v_ms < 0 or rho_kgm3 <= 0:
        raise ValueError("wind_turbine_power requires rotor_diam > 0, wind_speed >= 0, and rho > 0.")
    if cp_f <= 0 or cp_f > betz + 1e-6:
        raise ValueError(f"Power coefficient Cp={cp_f} must be in (0, 0.5926] (Betz limit).")

    swept_m2 = math.pi * (d_m ** 2) / 4.0
    p_kw = (0.5 * rho_kgm3 * swept_m2 * cp_f * (v_ms ** 3)) / 1000.0
    return get_ureg().Quantity(round(p_kw, 4), "kW")


def energy_co2_savings(E_annual_kWh: Any, grid_factor: Any = 0.45) -> pint.Quantity:
    """Compute annual CO2 emissions avoided [metric tonnes/yr] from clean electricity generation.

    Args:
        E_annual_kWh: Annual renewable electricity yield (Pint kWh/MWh or bare float in kWh).
        grid_factor: Grid emission intensity [kg CO2 / kWh] (default 0.45 kg/kWh).
    """
    e_kwh = _to_unit(E_annual_kWh, "kWh") if isinstance(E_annual_kWh, pint.Quantity) else float(E_annual_kWh)
    gf = _to_float(grid_factor)
    if e_kwh < 0 or gf < 0:
        raise ValueError("Annual energy and grid emission factor must be non-negative.")
    tonnes_co2 = (e_kwh * gf) / 1000.0
    return get_ureg().Quantity(round(tonnes_co2, 4), "tonne")

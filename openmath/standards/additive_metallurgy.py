"""Additive manufacturing (SLM/LPBF, FDM) and metallurgy/weldability (IIW CEV, ASTM E140) with Pint units.

Provides:
- SLM/LPBF volumetric energy density & build rate:
  `slm_energy_density(P_laser, v_scan, hatch, layer, prop='E_v')`
- FDM/FFF 3D print mass, build time & filament cost estimation:
  `fdm_print_estimate(volume_cm3, infill_pct=20, rho=1.24, flow_mm3_s=10, cost_per_kg=25, prop='mass_g')`
- Steel carbon equivalent (IIW CEV / Ito-Bessyo Pcm) & weldability preheat (EN 1011-2):
  `steel_carbon_equivalent(C, Mn=0, Cr=0, Mo=0, V=0, Ni=0, Cu=0, prop='CEV')`
- Steel hardness & ultimate tensile strength conversion (ASTM E140 / GOST 22761):
  `hardness_to_uts(value, scale='HB', prop='Rm')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

# ASTM E140 Table 1 / GOST 22761 calibration table for non-austenitic steels: (HB, HV, HRC, Rm_MPa)
_ASTM_E140_TABLE: tuple[tuple[float, float, float, float], ...] = (
    (100.0, 105.0,  0.0,  345.0),
    (120.0, 126.0,  0.0,  410.0),
    (150.0, 158.0,  0.0,  510.0),
    (180.0, 189.0, 10.0,  610.0),
    (200.0, 210.0, 15.0,  680.0),
    (225.0, 238.0, 20.0,  760.0),
    (253.0, 266.0, 25.0,  850.0),
    (286.0, 302.0, 30.0,  965.0),
    (327.0, 345.0, 35.0, 1105.0),
    (371.0, 392.0, 40.0, 1255.0),
    (421.0, 446.0, 45.0, 1425.0),
    (481.0, 513.0, 50.0, 1635.0),
    (560.0, 595.0, 55.0, 1930.0),
    (615.0, 697.0, 60.0, 2180.0),
)


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def slm_energy_density(
    P_laser: Any,
    v_scan: Any,
    hatch: Any,
    layer: Any,
    prop: str = "E_v",
) -> pint.Quantity | str:
    """Compute SLM/LPBF volumetric energy density E_v [J/mm^3], build rate [cm^3/h], and melt regime.

    Args:
        P_laser: Laser beam power (Pint W/kW or bare float in W).
        v_scan: Laser scan speed (Pint mm/s or m/s, or bare float in mm/s).
        hatch: Hatch spacing between adjacent tracks (Pint mm/um or bare float in mm).
        layer: Powder bed layer thickness (Pint mm/um or bare float in mm).
        prop: ``E_v`` [J/mm^3], ``build_rate`` [cm^3/h], or ``regime``.
    """
    p_w = _to_unit(P_laser, "W") if isinstance(P_laser, pint.Quantity) else float(P_laser)
    v_mms = _to_unit(v_scan, "mm / s") if isinstance(v_scan, pint.Quantity) else float(v_scan)
    h_mm = _to_unit(hatch, "mm") if isinstance(hatch, pint.Quantity) else float(hatch)
    t_mm = _to_unit(layer, "mm") if isinstance(layer, pint.Quantity) else float(layer)

    if p_w <= 0 or v_mms <= 0 or h_mm <= 0 or t_mm <= 0:
        raise ValueError("slm_energy_density requires strictly positive P_laser, v_scan, hatch, and layer.")

    vol_rate_mm3_s = v_mms * h_mm * t_mm
    ev_j_mm3 = p_w / vol_rate_mm3_s
    build_rate_cm3_h = vol_rate_mm3_s * 3.6  # 1 mm^3/s = 3.6 cm^3/h

    if ev_j_mm3 < 35.0:
        regime = "lack_of_fusion"
    elif ev_j_mm3 <= 120.0:
        regime = "optimal_conduction"
    else:
        regime = "keyhole_overmelt"

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("e_v", "ev", "energy_density"):
        return ureg.Quantity(round(ev_j_mm3, 5), "J / mm**3")
    if pr in ("build_rate", "rate"):
        return ureg.Quantity(round(build_rate_cm3_h, 4), "cm**3 / hour")
    if pr == "regime":
        return regime
    raise KeyError(f"Unknown slm_energy_density property '{prop}'. Expected 'E_v', 'build_rate', or 'regime'.")


def fdm_print_estimate(
    volume_cm3: Any,
    infill_pct: Any = 20.0,
    rho: Any = 1.24,
    flow_mm3_s: Any = 10.0,
    cost_per_kg: Any = 25.0,
    prop: str = "mass_g",
) -> pint.Quantity | float:
    """Estimate FDM/FFF 3D print filament mass, print duration, and material cost.

    Args:
        volume_cm3: Solid CAD part volume (Pint cm^3/mm^3 or bare float in cm^3).
        infill_pct: Infill percentage 0..100 (default 20%).
        rho: Filament density (Pint g/cm^3 or kg/m^3, or bare float in g/cm^3; default 1.24 for PLA).
        flow_mm3_s: Effective hotend volumetric flow rate (Pint mm^3/s or bare float in mm^3/s, default 10).
        cost_per_kg: Filament spool price per kg (currency units/kg, default 25).
        prop: ``mass_g`` [g], ``time_h`` [hour], or ``cost`` (float).
    """
    vol_cm3 = _to_unit(volume_cm3, "cm**3") if isinstance(volume_cm3, pint.Quantity) else float(volume_cm3)
    infill = _to_float(infill_pct)
    rho_gcm3 = _to_unit(rho, "g / cm**3") if isinstance(rho, pint.Quantity) else float(rho)
    flow = _to_unit(flow_mm3_s, "mm**3 / s") if isinstance(flow_mm3_s, pint.Quantity) else float(flow_mm3_s)
    price = _to_float(cost_per_kg)

    if vol_cm3 <= 0 or not (0.0 <= infill <= 100.0) or rho_gcm3 <= 0 or flow <= 0 or price < 0:
        raise ValueError("Invalid fdm_print_estimate parameters.")

    # Shell/perimeter allowance: 15% solid walls + 85% * infill (equals 1.0 exactly at 100% infill)
    eff_fraction = 0.15 + 0.85 * (infill / 100.0)
    eff_vol_cm3 = vol_cm3 * eff_fraction
    mass_g = eff_vol_cm3 * rho_gcm3
    time_h = (eff_vol_cm3 * 1000.0 / flow) / 3600.0
    cost = (mass_g / 1000.0) * price

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("mass_g", "mass", "m"):
        return ureg.Quantity(round(mass_g, 4), "g")
    if pr in ("time_h", "time", "t"):
        return ureg.Quantity(round(time_h, 4), "hour")
    if pr == "cost":
        return round(cost, 4)
    raise KeyError(f"Unknown fdm_print_estimate property '{prop}'. Expected 'mass_g', 'time_h', or 'cost'.")


def steel_carbon_equivalent(
    C: Any,
    Mn: Any = 0.0,
    Cr: Any = 0.0,
    Mo: Any = 0.0,
    V: Any = 0.0,
    Ni: Any = 0.0,
    Cu: Any = 0.0,
    prop: str = "CEV",
) -> float | str:
    """Compute steel weldability carbon equivalents (IIW CEV & Ito-Bessyo Pcm) and preheat temperature (EN 1011-2).

    Args:
        C, Mn, Cr, Mo, V, Ni, Cu: Alloying element mass percentages [wt.%].
        prop: ``CEV`` (IIW), ``Pcm`` (Ito-Bessyo), ``weldability`` class, or ``T_preheat_C`` [degC].
    """
    c_f = _to_float(C)
    mn_f = _to_float(Mn)
    cr_f = _to_float(Cr)
    mo_f = _to_float(Mo)
    v_f = _to_float(V)
    ni_f = _to_float(Ni)
    cu_f = _to_float(Cu)

    if min(c_f, mn_f, cr_f, mo_f, v_f, ni_f, cu_f) < 0.0:
        raise ValueError("All steel chemical element mass percentages must be non-negative.")

    cev = c_f + mn_f / 6.0 + (cr_f + mo_f + v_f) / 5.0 + (ni_f + cu_f) / 15.0
    pcm = c_f + (mn_f + cu_f + cr_f) / 20.0 + ni_f / 60.0 + mo_f / 15.0 + v_f / 10.0

    if cev <= 0.35:
        weldability = "excellent"
    elif cev <= 0.45:
        weldability = "good"
    elif cev <= 0.55:
        weldability = "fair_preheat"
    else:
        weldability = "poor_hard_to_weld"

    t_preheat_c = 0.0 if cev <= 0.40 else min(350.0, 350.0 * math.sqrt(cev - 0.40))

    pr = str(prop).strip().lower()
    if pr == "cev":
        return round(cev, 5)
    if pr == "pcm":
        return round(pcm, 5)
    if pr == "weldability":
        return weldability
    if pr in ("t_preheat_c", "t_preheat", "preheat"):
        return round(t_preheat_c, 2)
    raise KeyError(
        f"Unknown steel_carbon_equivalent property '{prop}'. Expected 'CEV', 'Pcm', 'weldability', or 'T_preheat_C'."
    )


def _interp_table(x_col: int, y_col: int, val: float) -> float:
    rows = [r for r in _ASTM_E140_TABLE if not (x_col == 2 and r[2] <= 0.0)]
    if val <= rows[0][x_col]:
        # Linear extrapolation from first segment (clamped >= 0)
        x0, y0 = rows[0][x_col], rows[0][y_col]
        x1, y1 = rows[1][x_col], rows[1][y_col]
        return max(0.0, y0 + (y1 - y0) * (val - x0) / max(1e-9, x1 - x0))
    if val >= rows[-1][x_col]:
        x0, y0 = rows[-2][x_col], rows[-2][y_col]
        x1, y1 = rows[-1][x_col], rows[-1][y_col]
        return y1 + (y1 - y0) * (val - x1) / max(1e-9, x1 - x0)
    for i in range(len(rows) - 1):
        x0, x1 = rows[i][x_col], rows[i + 1][x_col]
        if x0 <= val <= x1:
            t = (val - x0) / max(1e-9, x1 - x0)
            return rows[i][y_col] + t * (rows[i + 1][y_col] - rows[i][y_col])
    return rows[-1][y_col]


def hardness_to_uts(
    value: Any,
    scale: str = "HB",
    prop: str = "Rm",
) -> pint.Quantity | float:
    """Convert steel hardness (HB, HV, HRC) and ultimate tensile strength Rm [MPa] per ASTM E140 / GOST 22761.

    Args:
        value: Measured hardness value (or Pint MPa if scale='Rm').
        scale: Input scale: ``HB``, ``HV``, ``HRC``, or ``Rm``.
        prop: Requested output: ``Rm`` [MPa], ``HB``, ``HV``, or ``HRC``.
    """
    sc = str(scale).strip().upper()
    col_map = {"HB": 0, "HV": 1, "HRC": 2, "RM": 3}
    if sc not in col_map:
        raise KeyError(f"Unknown hardness scale '{scale}'. Expected 'HB', 'HV', 'HRC', or 'Rm'.")
    val_f = _to_unit(value, "MPa") if (sc == "RM" and isinstance(value, pint.Quantity)) else _to_float(value)
    if val_f <= 0:
        raise ValueError("hardness_to_uts requires strictly positive input value.")

    in_col = col_map[sc]
    pr = str(prop).strip().upper()
    if pr not in col_map:
        raise KeyError(f"Unknown hardness_to_uts property '{prop}'. Expected 'Rm', 'HB', 'HV', or 'HRC'.")
    out_col = col_map[pr]

    res = val_f if in_col == out_col else _interp_table(in_col, out_col, val_f)
    if pr == "RM":
        return get_ureg().Quantity(round(res, 2), "MPa")
    return round(res, 2)

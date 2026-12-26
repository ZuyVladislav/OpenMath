"""Manufacturing engineering: CNC milling, CNC turning, and sheet-metal air bending with Pint units.

Provides:
- CNC milling cutting parameters (Sandvik Coromant / Kosilova):
  `cnc_milling_params(D_tool, z_teeth, Vc, fz, ap, ae, kc=1800, eta=0.80, prop='P_cut')`
- CNC turning cutting parameters & theoretical surface roughness Ra:
  `cnc_turning_params(D_part, Vc, f_rev, ap, kc=1800, eta=0.80, r_nose=0.8, prop='P_cut')`
- Sheet-metal V-die air bending (DIN 6935 bend allowance/deduction & press tonnage):
  `sheet_metal_bending(thickness, bend_radius, angle_deg, bend_length, Rm=400, V_die=0, K_factor=0.40, prop='F_bend')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def cnc_milling_params(
    D_tool: Any,
    z_teeth: Any,
    Vc: Any,
    fz: Any,
    ap: Any,
    ae: Any,
    kc: Any = 1800.0,
    eta: Any = 0.80,
    prop: str = "P_cut",
) -> pint.Quantity | float:
    """Compute CNC milling spindle speed, feed rate, MRR, cutting force, spindle power, and torque.

    Args:
        D_tool: Cutter diameter (Pint mm/m or bare float in mm).
        z_teeth: Number of effective cutter flutes/teeth (>= 1).
        Vc: Cutting speed (Pint m/min or m/s, or bare float in m/min).
        fz: Feed per tooth (Pint mm/m or bare float in mm).
        ap: Axial depth of cut (Pint mm/m or bare float in mm).
        ae: Radial width of cut (Pint mm/m or bare float in mm).
        kc: Specific cutting force (Pint MPa or N/mm^2, or bare float in MPa, default 1800).
        eta: Machine spindle mechanical efficiency (0 < eta <= 1, default 0.80).
        prop: ``n_rpm`` [rpm], ``Vf`` [mm/min], ``MRR`` [cm^3/min], ``Fc`` [N], ``P_cut`` [kW], ``P_net`` [kW], or ``T_spindle`` [N*m].
    """
    d_mm = _to_unit(D_tool, "mm") if isinstance(D_tool, pint.Quantity) else float(D_tool)
    z = int(round(_to_float(z_teeth)))
    vc_mpm = _to_unit(Vc, "m / minute") if isinstance(Vc, pint.Quantity) else float(Vc)
    fz_mm = _to_unit(fz, "mm") if isinstance(fz, pint.Quantity) else float(fz)
    ap_mm = _to_unit(ap, "mm") if isinstance(ap, pint.Quantity) else float(ap)
    ae_mm = _to_unit(ae, "mm") if isinstance(ae, pint.Quantity) else float(ae)
    kc_mpa = _to_unit(kc, "MPa") if isinstance(kc, pint.Quantity) else float(kc)
    eta_f = _to_float(eta)

    if d_mm <= 0 or z < 1 or vc_mpm <= 0 or fz_mm <= 0 or ap_mm <= 0 or ae_mm <= 0 or kc_mpa <= 0 or not (0.0 < eta_f <= 1.0):
        raise ValueError("cnc_milling_params requires positive cutting parameters and 0 < eta <= 1.")

    n_rpm = (1000.0 * vc_mpm) / (math.pi * d_mm)
    vf_mm_min = fz_mm * z * n_rpm
    mrr_cm3_min = (ap_mm * ae_mm * vf_mm_min) / 1000.0
    p_net_kw = (mrr_cm3_min * kc_mpa) / 60000.0
    p_cut_kw = p_net_kw / eta_f
    fc_n = (60000.0 * p_net_kw) / vc_mpm
    t_spindle_nm = (fc_n * (d_mm / 2.0)) / 1000.0

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("n_rpm", "n", "rpm"):
        return ureg.Quantity(round(n_rpm, 3), "rpm")
    if pr in ("vf", "feed"):
        return ureg.Quantity(round(vf_mm_min, 3), "mm / minute")
    if pr in ("mrr", "q"):
        return ureg.Quantity(round(mrr_cm3_min, 4), "cm**3 / minute")
    if pr in ("fc", "f_c", "force"):
        return ureg.Quantity(round(fc_n, 3), "N")
    if pr in ("p_cut", "p", "power"):
        return ureg.Quantity(round(p_cut_kw, 5), "kW")
    if pr == "p_net":
        return ureg.Quantity(round(p_net_kw, 5), "kW")
    if pr in ("t_spindle", "t", "torque"):
        return ureg.Quantity(round(t_spindle_nm, 4), "N * m")
    raise KeyError(
        f"Unknown cnc_milling_params property '{prop}'. "
        "Expected 'n_rpm', 'Vf', 'MRR', 'Fc', 'P_cut', 'P_net', or 'T_spindle'."
    )


def cnc_turning_params(
    D_part: Any,
    Vc: Any,
    f_rev: Any,
    ap: Any,
    kc: Any = 1800.0,
    eta: Any = 0.80,
    r_nose: Any = 0.8,
    prop: str = "P_cut",
) -> pint.Quantity | float:
    """Compute CNC turning spindle speed, MRR, tangential force, drive power, and theoretical Ra roughness.

    Args:
        D_part: Workpiece diameter (Pint mm/m or bare float in mm).
        Vc: Cutting speed (Pint m/min or m/s, or bare float in m/min).
        f_rev: Feed per revolution (Pint mm or bare float in mm/rev).
        ap: Depth of cut (Pint mm/m or bare float in mm).
        kc: Specific cutting force (Pint MPa or bare float in MPa, default 1800).
        eta: Drive efficiency (0 < eta <= 1, default 0.80).
        r_nose: Insert nose radius (Pint mm or bare float in mm, default 0.8 mm).
        prop: ``n_rpm`` [rpm], ``MRR`` [cm^3/min], ``Fc`` [N], ``P_cut`` [kW], or ``Ra_um`` [um].
    """
    d_mm = _to_unit(D_part, "mm") if isinstance(D_part, pint.Quantity) else float(D_part)
    vc_mpm = _to_unit(Vc, "m / minute") if isinstance(Vc, pint.Quantity) else float(Vc)
    f_mm = _to_unit(f_rev, "mm") if isinstance(f_rev, pint.Quantity) else float(f_rev)
    ap_mm = _to_unit(ap, "mm") if isinstance(ap, pint.Quantity) else float(ap)
    kc_mpa = _to_unit(kc, "MPa") if isinstance(kc, pint.Quantity) else float(kc)
    eta_f = _to_float(eta)
    r_mm = _to_unit(r_nose, "mm") if isinstance(r_nose, pint.Quantity) else float(r_nose)

    if d_mm <= 0 or vc_mpm <= 0 or f_mm <= 0 or ap_mm <= 0 or kc_mpa <= 0 or r_mm <= 0 or not (0.0 < eta_f <= 1.0):
        raise ValueError("cnc_turning_params requires positive cutting parameters, r_nose > 0, and 0 < eta <= 1.")

    n_rpm = (1000.0 * vc_mpm) / (math.pi * d_mm)
    mrr_cm3_min = vc_mpm * ap_mm * f_mm
    fc_n = ap_mm * f_mm * kc_mpa
    p_net_kw = (fc_n * vc_mpm) / 60000.0
    p_cut_kw = p_net_kw / eta_f
    ra_um = ((f_mm ** 2) / (32.0 * r_mm)) * 1000.0

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("n_rpm", "n", "rpm"):
        return ureg.Quantity(round(n_rpm, 3), "rpm")
    if pr in ("mrr", "q"):
        return ureg.Quantity(round(mrr_cm3_min, 4), "cm**3 / minute")
    if pr in ("fc", "f_c", "force"):
        return ureg.Quantity(round(fc_n, 3), "N")
    if pr in ("p_cut", "p", "power"):
        return ureg.Quantity(round(p_cut_kw, 5), "kW")
    if pr in ("ra_um", "ra"):
        return ureg.Quantity(round(ra_um, 4), "um")
    raise KeyError(f"Unknown cnc_turning_params property '{prop}'. Expected 'n_rpm', 'MRR', 'Fc', 'P_cut', or 'Ra_um'.")


def sheet_metal_bending(
    thickness: Any,
    bend_radius: Any,
    angle_deg: Any,
    bend_length: Any,
    Rm: Any = 400.0,
    V_die: Any = 0.0,
    K_factor: Any = 0.40,
    prop: str = "F_bend",
) -> pint.Quantity | float:
    """Compute sheet-metal bend allowance (BA), bend deduction (BD), V-die width, and air-bending force.

    Args:
        thickness: Sheet thickness t (Pint mm/m or bare float in mm).
        bend_radius: Inner bend radius R (Pint mm/m or bare float in mm).
        angle_deg: Bend angle alpha (0..180 deg, Pint deg/rad or bare float in deg).
        bend_length: Length of bend line L (Pint mm/m or bare float in mm).
        Rm: Ultimate tensile strength of sheet metal (Pint MPa or bare float in MPa, default 400).
        V_die: V-die opening width (Pint mm or bare float in mm; 0 = auto 8*t for t<=12 mm else 10*t).
        K_factor: Neutral axis K-factor (typically 0.33..0.50, default 0.40).
        prop: ``BA`` [mm], ``BD`` [mm], ``V_die`` [mm], or ``F_bend`` [kN].
    """
    t_mm = _to_unit(thickness, "mm") if isinstance(thickness, pint.Quantity) else float(thickness)
    r_mm = _to_unit(bend_radius, "mm") if isinstance(bend_radius, pint.Quantity) else float(bend_radius)
    ang_deg = _to_unit(angle_deg, "deg") if isinstance(angle_deg, pint.Quantity) else float(angle_deg)
    l_mm = _to_unit(bend_length, "mm") if isinstance(bend_length, pint.Quantity) else float(bend_length)
    rm_mpa = _to_unit(Rm, "MPa") if isinstance(Rm, pint.Quantity) else float(Rm)
    v_mm = _to_unit(V_die, "mm") if isinstance(V_die, pint.Quantity) else float(V_die)
    kf = _to_float(K_factor)

    if t_mm <= 0 or r_mm < 0 or not (0.0 < ang_deg < 180.0) or l_mm <= 0 or rm_mpa <= 0 or not (0.0 < kf <= 1.0):
        raise ValueError("sheet_metal_bending requires valid positive geometry, 0 < angle_deg < 180, and 0 < K_factor <= 1.")

    if v_mm <= 0.0:
        v_mm = (8.0 * t_mm) if t_mm <= 12.0 else (10.0 * t_mm)

    ang_rad = math.radians(ang_deg)
    ba_mm = ang_rad * (r_mm + kf * t_mm)
    ossb_mm = math.tan(0.5 * ang_rad) * (r_mm + t_mm)
    bd_mm = 2.0 * ossb_mm - ba_mm
    f_bend_kn = (1.33 * rm_mpa * l_mm * (t_mm ** 2)) / (v_mm * 1000.0)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr == "ba":
        return ureg.Quantity(round(ba_mm, 5), "mm")
    if pr == "bd":
        return ureg.Quantity(round(bd_mm, 5), "mm")
    if pr in ("v_die", "v"):
        return ureg.Quantity(round(v_mm, 4), "mm")
    if pr in ("f_bend", "f", "force"):
        return ureg.Quantity(round(f_bend_kn, 4), "kN")
    raise KeyError(f"Unknown sheet_metal_bending property '{prop}'. Expected 'BA', 'BD', 'V_die', or 'F_bend'.")

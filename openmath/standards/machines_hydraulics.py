"""Machine elements (shafts, GOST 1139 splines) and hydraulic cylinder drives with Pint units.

Provides:
- Equivalent shaft diameter under combined bending & torsion:
  `shaft_equivalent_diameter(M_bend, T_torque, sigma_allow, theory='von_mises'|'tresca')` [mm]
- First critical bending speed of a simply supported solid shaft:
  `shaft_critical_rpm(d, L, E=210e9, rho=7850)` [rpm]
- Straight-sided spline bearing stress per GOST 1139-80:
  `spline_gost1139_bearing(T_torque, d_in, D_out, z, l_work, psi=0.75)` [MPa]
- Hydraulic cylinder forces, velocities, and rod Euler buckling:
  `hydraulic_cylinder_calc(P, D_bore, d_rod, stroke, flow, prop='F_push')`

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


def shaft_equivalent_diameter(
    M_bend: Any,
    T_torque: Any,
    sigma_allow: Any,
    theory: str = "von_mises",
) -> pint.Quantity:
    """Compute minimum solid circular shaft diameter [mm] under combined bending M and torque T.

    Args:
        M_bend: Bending moment (Pint N*m/kN*m or bare float in N*m).
        T_torque: Torsional moment (Pint N*m/kN*m or bare float in N*m).
        sigma_allow: Allowable normal stress (Pint MPa/Pa or bare float in MPa).
        theory: ``'von_mises'`` (M_eq = sqrt(M^2 + 0.75*T^2)) or ``'tresca'`` (sqrt(M^2 + T^2)).
    """
    m_nm = _to_unit(M_bend, "N*m") if isinstance(M_bend, pint.Quantity) else float(M_bend)
    t_nm = _to_unit(T_torque, "N*m") if isinstance(T_torque, pint.Quantity) else float(T_torque)
    sig_pa = _to_unit(sigma_allow, "Pa") if isinstance(sigma_allow, pint.Quantity) else float(sigma_allow) * 1e6
    if sig_pa <= 0:
        raise ValueError("Allowable stress sigma_allow must be strictly positive.")

    th = str(theory).strip().lower().replace("-", "_").replace(" ", "_")
    if th in ("von_mises", "mises", "4", "energy"):
        m_eq = math.hypot(m_nm, math.sqrt(0.75) * t_nm)
    elif th in ("tresca", "3", "max_shear"):
        m_eq = math.hypot(m_nm, t_nm)
    else:
        raise KeyError(f"Unknown failure theory '{theory}'. Expected 'von_mises' or 'tresca'.")

    d_m = ((32.0 * m_eq) / (math.pi * sig_pa)) ** (1.0 / 3.0)
    return get_ureg().Quantity(round(d_m * 1000.0, 4), "mm")


def shaft_critical_rpm(
    d: Any,
    L: Any,
    E: Any = 210e9,
    rho: Any = 7850.0,
) -> pint.Quantity:
    """Compute first bending critical speed n_cr [rpm] of a simply supported uniform solid circular shaft.

    Formula: ``omega_1 = (pi^2 / L^2) * sqrt(E * I / (rho * A)) = (pi^2 * d / (4 * L^2)) * sqrt(E / rho)``,
    ``n_cr = (30 / pi) * omega_1``.
    """
    d_m = _to_unit(d, "m") if isinstance(d, pint.Quantity) else float(d)
    l_m = _to_unit(L, "m") if isinstance(L, pint.Quantity) else float(L)
    e_pa = _to_unit(E, "Pa") if isinstance(E, pint.Quantity) else float(E)
    rho_si = _to_unit(rho, "kg / m**3") if isinstance(rho, pint.Quantity) else float(rho)

    if d_m <= 0 or l_m <= 0 or e_pa <= 0 or rho_si <= 0:
        raise ValueError("shaft_critical_rpm requires strictly positive d, L, E, and rho.")

    omega_1 = ((math.pi ** 2) * d_m / (4.0 * (l_m ** 2))) * math.sqrt(e_pa / rho_si)
    n_rpm = (30.0 / math.pi) * omega_1
    return get_ureg().Quantity(round(n_rpm, 2), "rpm")


def spline_gost1139_bearing(
    T_torque: Any,
    d_in: Any,
    D_out: Any,
    z: Any,
    l_work: Any,
    psi: Any = 0.75,
) -> pint.Quantity:
    """Compute bearing (crushing) stress sigma_cm [MPa] of a straight-sided spline joint per GOST 1139-80.

    Formula: ``sigma_cm = 2 * T / (psi * z * h * l_work * d_m)``, where ``d_m = (d_in + D_out) / 2``
    and effective contact tooth height ``h = 0.45 * (D_out - d_in)`` (accounting for chamfers).
    """
    t_nmm = _to_unit(T_torque, "N*mm") if isinstance(T_torque, pint.Quantity) else float(T_torque) * 1e3
    d_mm = _to_unit(d_in, "mm") if isinstance(d_in, pint.Quantity) else float(d_in)
    D_mm = _to_unit(D_out, "mm") if isinstance(D_out, pint.Quantity) else float(D_out)
    z_f = _to_float(z)
    l_mm = _to_unit(l_work, "mm") if isinstance(l_work, pint.Quantity) else float(l_work)
    psi_f = _to_float(psi)

    if t_nmm < 0 or d_mm <= 0 or D_mm <= d_mm or z_f <= 0 or l_mm <= 0 or psi_f <= 0:
        raise ValueError("spline_gost1139_bearing requires D_out > d_in > 0, z > 0, l_work > 0, psi > 0.")

    d_m = 0.5 * (d_mm + D_mm)
    h_eff = 0.45 * (D_mm - d_mm)
    sigma_mpa = (2.0 * t_nmm) / (psi_f * z_f * h_eff * l_mm * d_m)
    return get_ureg().Quantity(round(sigma_mpa, 4), "MPa")


def hydraulic_cylinder_calc(
    P: Any,
    D_bore: Any,
    d_rod: Any,
    stroke: Any,
    flow: Any,
    prop: str = "F_push",
    E_rod: Any = 210e9,
    mu_len: Any = 1.0,
) -> pint.Quantity | float:
    """Compute hydraulic cylinder thrust forces, speeds, and Euler rod buckling capacity.

    Args:
        P: Working hydraulic pressure (Pint MPa/bar/Pa or bare float in MPa).
        D_bore: Piston bore diameter (Pint mm/m or bare float in mm).
        d_rod: Piston rod diameter (Pint mm/m or bare float in mm).
        stroke: Cylinder working stroke (Pint mm/m or bare float in mm).
        flow: Volumetric oil flow rate (Pint L/min, m^3/s or bare float in L/min).
        prop: ``F_push`` [kN], ``F_pull`` [kN], ``v_extend`` [m/s], ``v_retract`` [m/s],
              ``P_cr_buckling`` [kN], or ``safety_buckling`` (dimensionless).
        E_rod: Rod steel Young's modulus (default 210 GPa).
        mu_len: Effective buckling length factor (1.0 pinned-pinned, 2.0 cantilevered).
    """
    p_pa = _to_unit(P, "Pa") if isinstance(P, pint.Quantity) else float(P) * 1e6
    D_m = _to_unit(D_bore, "m") if isinstance(D_bore, pint.Quantity) else float(D_bore) / 1000.0
    d_m = _to_unit(d_rod, "m") if isinstance(d_rod, pint.Quantity) else float(d_rod) / 1000.0
    s_m = _to_unit(stroke, "m") if isinstance(stroke, pint.Quantity) else float(stroke) / 1000.0
    q_m3s = _to_unit(flow, "m**3 / s") if isinstance(flow, pint.Quantity) else float(flow) / 60000.0
    e_pa = _to_unit(E_rod, "Pa") if isinstance(E_rod, pint.Quantity) else float(E_rod)
    mu_f = _to_float(mu_len)

    if p_pa <= 0 or D_m <= d_m or d_m <= 0 or s_m <= 0 or q_m3s <= 0:
        raise ValueError("hydraulic_cylinder_calc requires P > 0, D_bore > d_rod > 0, stroke > 0, flow > 0.")

    a_bore = math.pi * (D_m ** 2) / 4.0
    a_ann = math.pi * ((D_m ** 2) - (d_m ** 2)) / 4.0
    f_push_kn = (p_pa * a_bore) / 1000.0
    f_pull_kn = (p_pa * a_ann) / 1000.0
    v_ext = q_m3s / a_bore
    v_ret = q_m3s / a_ann

    # Euler critical buckling force of extended rod (free length ~ 1.15 * stroke)
    i_rod = math.pi * (d_m ** 4) / 64.0
    l_eff = mu_f * 1.15 * s_m
    p_cr_kn = ((math.pi ** 2) * e_pa * i_rod / (l_eff ** 2)) / 1000.0
    safety_b = p_cr_kn / f_push_kn

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("f_push", "f_ext", "push"):
        return ureg.Quantity(round(f_push_kn, 4), "kN")
    if pr in ("f_pull", "f_ret", "pull"):
        return ureg.Quantity(round(f_pull_kn, 4), "kN")
    if pr in ("v_extend", "v_ext"):
        return ureg.Quantity(round(v_ext, 5), "m / s")
    if pr in ("v_retract", "v_ret"):
        return ureg.Quantity(round(v_ret, 5), "m / s")
    if pr in ("p_cr_buckling", "p_cr", "f_cr"):
        return ureg.Quantity(round(p_cr_kn, 4), "kN")
    if pr in ("safety_buckling", "k_buckling", "sf"):
        return round(safety_b, 4)
    raise KeyError(
        f"Unknown hydraulic_cylinder_calc property '{prop}'. "
        "Expected F_push, F_pull, v_extend, v_retract, P_cr_buckling, or safety_buckling."
    )

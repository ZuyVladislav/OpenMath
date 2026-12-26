"""Thick-Walled Cylinders (Lamé), Rotating Disks, Circular Plate Bending (Timoshenko),
and Elasto-Plastic Ramberg-Osgood / Neuber Notch Stress Analysis.

Built strictly on NumPy and SciPy (`scipy.optimize.brentq`, BSD-3) with full Pint
physical-unit support and zero GPL dependencies.

Functions:
- `lame_thick_cylinder(r_in, r_out, p_in, p_out=0, nu=0.3, E=210e3)`
  — radial/hoop/von Mises stresses [MPa] and inner/outer radial displacements [mm].
- `rotating_disk_stress(r_in, r_out, omega_rpm, rho, nu=0.3)`
  — solid or annular rotating disk peak hoop & radial stress [MPa] and rim tip speed [m/s].
- `rotating_disk_sigma_theta(r, r_in, r_out, omega_rpm, rho, nu=0.3)`
  — hoop stress profile sigma_theta(r) [MPa] along disk radius.
- `rotating_disk_sigma_r(r, r_in, r_out, omega_rpm, rho, nu=0.3)`
  — radial stress profile sigma_r(r) [MPa] along disk radius.
- `ramberg_osgood_strain(sigma, E, sigma_y, n_hard=10, offset=0.002)`
- `ramberg_osgood_stress(eps, E, sigma_y, n_hard=10, offset=0.002)`
- `neuber_notch_stress(sigma_nom, Kt, E, sigma_y, n_hard=10, offset=0.002)`
  — local elasto-plastic notch stress [MPa] and strain via Neuber's rule.
- `circular_plate_bending(R, h, load, E, nu=0.3, bc="clamped", load_type="uniform")`
  — Timoshenko maximum deflection `w_max` [mm] and stress `sigma_max` [MPa].
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import optimize as sp_opt

from openmath.units import get_ureg


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    if isinstance(val, np.ndarray) and val.size == 1:
        return float(val.ravel()[0])
    return float(val)


def _to_unit_val(val: Any, target_unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(target_unit).magnitude)
    return _as_float(val)


def _to_omega_rad_s(val: Any) -> float:
    """Convert angular velocity to rad/s (supports Pint `rad/s`, `rpm`, or bare numeric RPM)."""
    if isinstance(val, pint.Quantity):
        u_str = str(val.units)
        if "radian" in u_str:
            return float(val.to("rad / s").magnitude)
        if "rpm" in u_str or "minute" in u_str:
            return float(val.to("rpm").magnitude) * (2.0 * math.pi / 60.0)
        # Generic 1/s frequency -> assume rev/s or rad/s
        return float(val.to("1 / s").magnitude)
    return _as_float(val) * (2.0 * math.pi / 60.0)


def lame_thick_cylinder(
    r_in: Any,
    r_out: Any,
    p_in: Any,
    p_out: Any = 0.0,
    nu: Any = 0.3,
    E: Any = 210e3,
    field: Any = None,
) -> Any:
    """Lamé analytical solution for a thick-walled pressurized cylinder.

    Bare numeric defaults: `r_in`, `r_out` in `mm`; `p_in`, `p_out`, `E` in `MPa`.
    Pint Quantities in any compatible length/stress units are converted automatically.
    """
    ureg = get_ureg()
    a = _to_unit_val(r_in, "mm")
    b = _to_unit_val(r_out, "mm")
    pi_mpa = _to_unit_val(p_in, "MPa")
    po_mpa = _to_unit_val(p_out, "MPa")
    nu_f = _as_float(nu)
    E_mpa = _to_unit_val(E, "MPa")

    if a <= 0.0 or b <= a:
        raise ValueError("lame_thick_cylinder requires 0 < r_in < r_out.")
    if E_mpa <= 0.0:
        raise ValueError("Young's modulus E must be strictly positive.")

    a2 = a * a
    b2 = b * b
    denom = b2 - a2

    s_theta_in = (pi_mpa * (b2 + a2) - 2.0 * po_mpa * b2) / denom
    s_theta_out = (2.0 * pi_mpa * a2 - po_mpa * (b2 + a2)) / denom
    s_r_in = -pi_mpa
    s_r_out = -po_mpa
    s_z_closed = (pi_mpa * a2 - po_mpa * b2) / denom

    s_vm_in = math.sqrt(max(s_theta_in ** 2 - s_theta_in * s_r_in + s_r_in ** 2, 0.0))
    s_vm_closed = math.sqrt(
        max(
            0.5
            * (
                (s_theta_in - s_r_in) ** 2
                + (s_r_in - s_z_closed) ** 2
                + (s_z_closed - s_theta_in) ** 2
            ),
            0.0,
        )
    )

    u_in_mm = (a / E_mpa) * (s_theta_in - nu_f * s_r_in)
    u_out_mm = (b / E_mpa) * (s_theta_out - nu_f * s_r_out)

    out: dict[str, Any] = {
        "kind": "lame_thick_cylinder",
        "sigma_theta_in": ureg.Quantity(s_theta_in, "MPa"),
        "sigma_theta_out": ureg.Quantity(s_theta_out, "MPa"),
        "sigma_r_in": ureg.Quantity(s_r_in, "MPa"),
        "sigma_r_out": ureg.Quantity(s_r_out, "MPa"),
        "sigma_z_closed": ureg.Quantity(s_z_closed, "MPa"),
        "sigma_vm_in": ureg.Quantity(s_vm_in, "MPa"),
        "sigma_vm_closed": ureg.Quantity(s_vm_closed, "MPa"),
        "u_in": ureg.Quantity(u_in_mm, "mm"),
        "u_out": ureg.Quantity(u_out_mm, "mm"),
    }
    if field is not None and str(field).strip():
        key = str(field).strip()
        if key not in out:
            raise ValueError(f"Unknown field '{key}' for lame_thick_cylinder.")
        return out[key]
    return out


def rotating_disk_stress(
    r_in: Any,
    r_out: Any,
    omega_rpm: Any,
    rho: Any,
    nu: Any = 0.3,
) -> dict[str, Any]:
    """Timoshenko analytical stress solution for a solid (r_in=0) or annular rotating disk.

    Bare numeric defaults: `r_in`, `r_out` in `m`; `omega_rpm` in `rpm`; `rho` in `kg/m^3`.
    Pint Quantities in any compatible units are converted automatically.
    """
    ureg = get_ureg()
    ri = _to_unit_val(r_in, "m")
    ro = _to_unit_val(r_out, "m")
    omega = _to_omega_rad_s(omega_rpm)
    rho_si = _to_unit_val(rho, "kg / m**3")
    nu_f = _as_float(nu)

    if ri < 0.0 or ro <= ri:
        raise ValueError("rotating_disk_stress requires 0 <= r_in < r_out.")
    if rho_si <= 0.0:
        raise ValueError("Material density rho must be strictly positive.")

    v_tip = abs(omega) * ro
    fac = rho_si * (omega ** 2)

    if ri <= 1e-12:
        # Solid circular disk: peak stresses at r = 0
        s_theta_max_pa = ((3.0 + nu_f) / 8.0) * fac * (ro ** 2)
        s_r_max_pa = s_theta_max_pa
    else:
        # Annular disk: peak hoop stress at inner bore r = r_in, peak radial at sqrt(r_in * r_out)
        s_theta_max_pa = ((3.0 + nu_f) / 4.0) * fac * (ro ** 2 + ((1.0 - nu_f) / (3.0 + nu_f)) * (ri ** 2))
        s_r_max_pa = ((3.0 + nu_f) / 8.0) * fac * ((ro - ri) ** 2)

    return {
        "kind": "rotating_disk_stress",
        "sigma_theta_max": ureg.Quantity(s_theta_max_pa * 1e-6, "MPa"),
        "sigma_r_max": ureg.Quantity(s_r_max_pa * 1e-6, "MPa"),
        "v_tip": ureg.Quantity(v_tip, "m / s"),
        "omega_rad_s": ureg.Quantity(omega, "rad / s"),
    }


def rotating_disk_sigma_theta(
    r: Any,
    r_in: Any,
    r_out: Any,
    omega_rpm: Any,
    rho: Any,
    nu: Any = 0.3,
) -> pint.Quantity:
    """Hoop stress sigma_theta(r) [MPa] at radial coordinate `r` of a rotating disk."""
    ureg = get_ureg()
    rv = _to_unit_val(r, "m")
    ri = _to_unit_val(r_in, "m")
    ro = _to_unit_val(r_out, "m")
    omega = _to_omega_rad_s(omega_rpm)
    rho_si = _to_unit_val(rho, "kg / m**3")
    nu_f = _as_float(nu)

    fac = ((3.0 + nu_f) / 8.0) * rho_si * (omega ** 2)
    if ri <= 1e-12:
        s_pa = fac * (ro ** 2 - ((1.0 + 3.0 * nu_f) / (3.0 + nu_f)) * (rv ** 2))
    else:
        r_eff = max(rv, ri)
        s_pa = fac * (
            ro ** 2 + ri ** 2 + (ri ** 2 * ro ** 2) / (r_eff ** 2) - ((1.0 + 3.0 * nu_f) / (3.0 + nu_f)) * (r_eff ** 2)
        )
    return ureg.Quantity(s_pa * 1e-6, "MPa")


def rotating_disk_sigma_r(
    r: Any,
    r_in: Any,
    r_out: Any,
    omega_rpm: Any,
    rho: Any,
    nu: Any = 0.3,
) -> pint.Quantity:
    """Radial stress sigma_r(r) [MPa] at radial coordinate `r` of a rotating disk."""
    ureg = get_ureg()
    rv = _to_unit_val(r, "m")
    ri = _to_unit_val(r_in, "m")
    ro = _to_unit_val(r_out, "m")
    omega = _to_omega_rad_s(omega_rpm)
    rho_si = _to_unit_val(rho, "kg / m**3")
    nu_f = _as_float(nu)

    fac = ((3.0 + nu_f) / 8.0) * rho_si * (omega ** 2)
    if ri <= 1e-12:
        s_pa = fac * (ro ** 2 - rv ** 2)
    else:
        r_eff = max(rv, ri)
        s_pa = fac * (ro ** 2 + ri ** 2 - (ri ** 2 * ro ** 2) / (r_eff ** 2) - r_eff ** 2)
    return ureg.Quantity(s_pa * 1e-6, "MPa")


def ramberg_osgood_strain(
    sigma: Any,
    E: Any,
    sigma_y: Any,
    n_hard: Any = 10.0,
    offset: Any = 0.002,
) -> float:
    """Ramberg-Osgood total strain eps(sigma) = sigma/E + offset * sign(sigma) * (|sigma|/sigma_y)^n."""
    s_mpa = _to_unit_val(sigma, "MPa")
    E_mpa = _to_unit_val(E, "MPa")
    sy_mpa = _to_unit_val(sigma_y, "MPa")
    n_f = _as_float(n_hard)
    off = _as_float(offset)
    if E_mpa <= 0.0 or sy_mpa <= 0.0 or n_f <= 0.0:
        raise ValueError("E, sigma_y, and n_hard must be strictly positive.")
    sign = 1.0 if s_mpa >= 0.0 else -1.0
    return float(s_mpa / E_mpa + sign * off * ((abs(s_mpa) / sy_mpa) ** n_f))


def ramberg_osgood_stress(
    eps: Any,
    E: Any,
    sigma_y: Any,
    n_hard: Any = 10.0,
    offset: Any = 0.002,
) -> pint.Quantity:
    """Invert the Ramberg-Osgood relation to find stress [MPa] for a given total strain `eps`."""
    ureg = get_ureg()
    eps_f = _as_float(eps)
    E_mpa = _to_unit_val(E, "MPa")
    sy_mpa = _to_unit_val(sigma_y, "MPa")
    n_f = _as_float(n_hard)
    off = _as_float(offset)
    if E_mpa <= 0.0 or sy_mpa <= 0.0 or n_f <= 0.0:
        raise ValueError("E, sigma_y, and n_hard must be strictly positive.")

    if abs(eps_f) <= 1e-15:
        return ureg.Quantity(0.0, "MPa")

    sign = 1.0 if eps_f >= 0.0 else -1.0
    target = abs(eps_f)

    def _f(s: float) -> float:
        return s / E_mpa + off * ((s / sy_mpa) ** n_f) - target

    hi = max(E_mpa * target, sy_mpa)
    while _f(hi) < 0.0:
        hi *= 2.0
    s_sol = sp_opt.brentq(_f, 0.0, hi, xtol=1e-11, rtol=1e-11)
    return ureg.Quantity(sign * float(s_sol), "MPa")


def neuber_notch_stress(
    sigma_nom: Any,
    Kt: Any,
    E: Any,
    sigma_y: Any,
    n_hard: Any = 10.0,
    offset: Any = 0.002,
) -> dict[str, Any]:
    """Neuber's rule for local elasto-plastic notch stress & strain with Ramberg-Osgood hardening.

    Solves ``sigma_loc * eps_loc = (Kt * sigma_nom)^2 / E`` where
    ``eps_loc = sigma_loc / E + offset * (sigma_loc / sigma_y)^n``.
    """
    ureg = get_ureg()
    s_nom = _to_unit_val(sigma_nom, "MPa")
    kt_f = _as_float(Kt)
    E_mpa = _to_unit_val(E, "MPa")
    sy_mpa = _to_unit_val(sigma_y, "MPa")
    n_f = _as_float(n_hard)
    off = _as_float(offset)

    if kt_f <= 0.0 or E_mpa <= 0.0 or sy_mpa <= 0.0 or n_f <= 0.0:
        raise ValueError("Kt, E, sigma_y, and n_hard must be strictly positive.")

    sign = 1.0 if s_nom >= 0.0 else -1.0
    s_el = abs(kt_f * s_nom)
    if s_el <= 1e-15:
        return {
            "kind": "neuber_notch_result",
            "sigma_loc": ureg.Quantity(0.0, "MPa"),
            "eps_loc": 0.0,
            "sigma_elastic": ureg.Quantity(0.0, "MPa"),
            "Kt": float(kt_f),
        }

    rhs = (s_el ** 2) / E_mpa

    def _neuber_eq(s: float) -> float:
        eps_s = s / E_mpa + off * ((s / sy_mpa) ** n_f)
        return s * eps_s - rhs

    s_loc = float(sp_opt.brentq(_neuber_eq, 0.0, s_el, xtol=1e-11, rtol=1e-11))
    eps_loc = s_loc / E_mpa + off * ((s_loc / sy_mpa) ** n_f)

    return {
        "kind": "neuber_notch_result",
        "sigma_loc": ureg.Quantity(sign * s_loc, "MPa"),
        "eps_loc": float(sign * eps_loc),
        "sigma_elastic": ureg.Quantity(sign * s_el, "MPa"),
        "Kt": float(kt_f),
    }


def circular_plate_bending(
    R: Any,
    h: Any,
    load: Any,
    E: Any,
    nu: Any = 0.3,
    bc: Any = "clamped",
    load_type: Any = "uniform",
    field: Any = None,
) -> Any:
    """Timoshenko small-deflection bending of a thin circular plate.

    Parameters
    ----------
    R, h : plate radius and thickness (`m` if bare numeric, or Pint length)
    load : uniform pressure (`Pa` if bare numeric, or Pint stress) for `load_type="uniform"`,
           or concentrated central force (`N` if bare numeric, or Pint force) for `load_type="center"`.
    E : Young's modulus (`Pa` if bare numeric, or Pint stress)
    nu : Poisson's ratio (default 0.3)
    bc : `"clamped"` or `"simply_supported"`
    load_type : `"uniform"` or `"center"`
    """
    ureg = get_ureg()
    R_m = _to_unit_val(R, "m")
    h_m = _to_unit_val(h, "m")
    E_pa = _to_unit_val(E, "Pa")
    nu_f = _as_float(nu)
    bc_s = str(bc or "clamped").strip().lower()
    lt_s = str(load_type or "uniform").strip().lower()

    if R_m <= 0.0 or h_m <= 0.0 or E_pa <= 0.0:
        raise ValueError("R, h, and E must be strictly positive.")
    if bc_s not in ("clamped", "simply_supported"):
        raise ValueError("bc must be 'clamped' or 'simply_supported'.")
    if lt_s not in ("uniform", "center"):
        raise ValueError("load_type must be 'uniform' or 'center'.")

    D = E_pa * (h_m ** 3) / (12.0 * (1.0 - nu_f * nu_f))

    if lt_s == "uniform":
        q_pa = _to_unit_val(load, "Pa")
        if bc_s == "clamped":
            w_m = abs(q_pa) * (R_m ** 4) / (64.0 * D)
            sigma_pa = 0.75 * abs(q_pa) * ((R_m / h_m) ** 2)
        else:
            w_m = ((5.0 + nu_f) / (64.0 * (1.0 + nu_f))) * abs(q_pa) * (R_m ** 4) / D
            sigma_pa = (3.0 * (3.0 + nu_f) / 8.0) * abs(q_pa) * ((R_m / h_m) ** 2)
    else:
        P_n = _to_unit_val(load, "N")
        # Effective contact radius r0 for finite peak bending stress under concentrated load
        r0 = max(0.05 * R_m, 0.25 * h_m)
        r_ratio = max(R_m / r0, 1.05)
        if bc_s == "clamped":
            w_m = abs(P_n) * (R_m ** 2) / (16.0 * math.pi * D)
            s_center = (3.0 * abs(P_n) / (2.0 * math.pi * h_m ** 2)) * (1.0 + nu_f) * math.log(r_ratio)
            s_edge = 3.0 * abs(P_n) / (2.0 * math.pi * h_m ** 2)
            sigma_pa = max(s_center, s_edge)
        else:
            w_m = ((3.0 + nu_f) / (16.0 * math.pi * (1.0 + nu_f))) * abs(P_n) * (R_m ** 2) / D
            sigma_pa = (3.0 * abs(P_n) / (2.0 * math.pi * h_m ** 2)) * ((1.0 + nu_f) * math.log(r_ratio) + 1.0)

    out: dict[str, Any] = {
        "kind": "circular_plate_bending",
        "bc": bc_s,
        "load_type": lt_s,
        "w_max": ureg.Quantity(w_m * 1e3, "mm"),
        "sigma_max": ureg.Quantity(sigma_pa * 1e-6, "MPa"),
        "D_Nm": float(D),
    }
    if field is not None and str(field).strip():
        key = str(field).strip()
        if key not in out:
            raise ValueError(f"Unknown field '{key}' for circular_plate_bending.")
        return out[key]
    return out


def lame_sigma_vm(res: Any) -> pint.Quantity:
    """Extract inner-wall von Mises stress (`MPa`) from `lame_thick_cylinder` result."""
    if not isinstance(res, dict) or "sigma_vm_in" not in res:
        raise TypeError("lame_sigma_vm expects a result dict from lame_thick_cylinder(...).")
    return res["sigma_vm_in"]


def disk_sigma_theta_max(res: Any) -> pint.Quantity:
    """Extract peak hoop stress (`MPa`) from `rotating_disk_stress` result."""
    if not isinstance(res, dict) or "sigma_theta_max" not in res:
        raise TypeError("disk_sigma_theta_max expects a result dict from rotating_disk_stress(...).")
    return res["sigma_theta_max"]


def disk_v_tip(res: Any) -> pint.Quantity:
    """Extract rim tip speed (`m/s`) from `rotating_disk_stress` result."""
    if not isinstance(res, dict) or "v_tip" not in res:
        raise TypeError("disk_v_tip expects a result dict from rotating_disk_stress(...).")
    return res["v_tip"]


def neuber_sigma_loc(res: Any) -> pint.Quantity:
    """Extract local elasto-plastic notch stress (`MPa`) from `neuber_notch_stress` result."""
    if not isinstance(res, dict) or "sigma_loc" not in res:
        raise TypeError("neuber_sigma_loc expects a result dict from neuber_notch_stress(...).")
    return res["sigma_loc"]


def stress3d_von_mises(res: Any) -> pint.Quantity:
    """Extract von Mises equivalent stress (`MPa`) from `principal_stresses_3d` result."""
    if not isinstance(res, dict) or "von_mises" not in res:
        raise TypeError("stress3d_von_mises expects a result dict from principal_stresses_3d(...).")
    return res["von_mises"]


def make_plasticity_shells_builtins() -> dict[str, Any]:
    """Return Lamé cylinder, rotating disk, circular plate, and Ramberg-Osgood/Neuber built-ins."""
    return {
        "lame_thick_cylinder": lame_thick_cylinder,
        "lame_sigma_vm": lame_sigma_vm,
        "rotating_disk_stress": rotating_disk_stress,
        "rotating_disk_sigma_theta": rotating_disk_sigma_theta,
        "rotating_disk_sigma_r": rotating_disk_sigma_r,
        "disk_sigma_theta_max": disk_sigma_theta_max,
        "disk_v_tip": disk_v_tip,
        "ramberg_osgood_strain": ramberg_osgood_strain,
        "ramberg_osgood_stress": ramberg_osgood_stress,
        "neuber_notch_stress": neuber_notch_stress,
        "neuber_sigma_loc": neuber_sigma_loc,
        "stress3d_von_mises": stress3d_von_mises,
        "circular_plate_bending": circular_plate_bending,
    }

"""Hertzian Contact Mechanics (Sphere-on-Sphere/Plane & Cylinder-on-Cylinder/Plane)
and Linear Elastic Fracture Mechanics (Mode-I Stress Intensity Factor K_I with
Tada-Paris-Irwin finite-width corrections).

Built strictly on NumPy and SciPy (`scipy.optimize.brentq`, BSD-3) with full Pint
physical-unit support and zero GPL dependencies.

Functions:
- `hertz_contact_sphere(F, R1, R2, E1, nu1, E2, nu2)`
  — effective modulus `E_star` [MPa], contact radius `a_radius` [mm], peak pressure
    `p_max` [MPa], indentation `delta` [um], subsurface max shear `tau_max` [MPa] at `z_tau` [mm].
- `hertz_contact_cylinder(F, L, R1, R2, E1, nu1, E2, nu2)`
  — contact half-width `b_halfwidth` [mm], `p_max` [MPa], `tau_max` [MPa], `z_tau` [mm].
- `sif_mode1_plate(sigma, a_crack, W_plate, geometry="center"|"edge", K_Ic=0)`
  — Mode-I stress intensity factor `K_I` [MPa*m^0.5], geometry factor `Y`,
    `safety_factor`, and critical crack size `a_crit` [mm].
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


def _to_unit(val: Any, unit_s: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit_s).magnitude)
    return _as_float(val)


def _effective_modulus_pa(E1: Any, nu1: Any, E2: Any, nu2: Any) -> float:
    e1 = _to_unit(E1, "Pa")
    e2 = _to_unit(E2, "Pa")
    n1 = _as_float(nu1)
    n2 = _as_float(nu2)
    if e1 <= 0.0 or e2 <= 0.0:
        raise ValueError("Young's moduli E1 and E2 must be strictly positive.")
    inv_e = (1.0 - n1 * n1) / e1 + (1.0 - n2 * n2) / e2
    return 1.0 / inv_e


def _effective_radius_m(R1: Any, R2: Any) -> float:
    """Compute effective radius 1/R* = 1/R1 + 1/R2 (R2=0 or inf denotes a flat plane; R2<0 concave)."""
    r1 = _to_unit(R1, "m")
    if r1 <= 0.0:
        raise ValueError("Radius R1 must be strictly positive.")
    if R2 is None:
        inv_r2 = 0.0
    else:
        r2 = _to_unit(R2, "m")
        inv_r2 = 0.0 if (math.isinf(r2) or abs(r2) <= 1e-15 or abs(r2) >= 1e9) else (1.0 / r2)
    inv_r = (1.0 / r1) + inv_r2
    if inv_r <= 0.0:
        raise ValueError("Effective contact curvature 1/R1 + 1/R2 must be strictly positive.")
    return 1.0 / inv_r


def hertz_contact_sphere(
    F: Any,
    R1: Any,
    R2: Any,
    E1: Any,
    nu1: Any,
    E2: Any,
    nu2: Any,
) -> dict[str, Any]:
    """Hertzian point contact between two elastic spheres (set R2=inf or 0 for sphere-on-flat).

    Bare numeric defaults: `F` in `N`, `R1`/`R2` in `m`, `E1`/`E2` in `Pa`.
    Pint Quantities in any compatible units are converted automatically.
    """
    ureg = get_ureg()
    F_n = _to_unit(F, "N")
    if F_n <= 0.0:
        raise ValueError("Contact load F must be strictly positive.")
    R_star = _effective_radius_m(R1, R2)
    E_star = _effective_modulus_pa(E1, nu1, E2, nu2)

    a_m = ((3.0 * F_n * R_star) / (4.0 * E_star)) ** (1.0 / 3.0)
    p_max_pa = (3.0 * F_n) / (2.0 * math.pi * a_m * a_m)
    delta_m = (a_m * a_m) / R_star
    # Subsurface maximum octahedral/Tresca shear stress (Johnson, Contact Mechanics, nu ~ 0.3)
    tau_max_pa = 0.31 * p_max_pa
    z_tau_m = 0.48 * a_m

    return {
        "kind": "hertz_contact_sphere",
        "E_star": ureg.Quantity(E_star * 1e-6, "MPa"),
        "R_star": ureg.Quantity(R_star * 1e3, "mm"),
        "a_radius": ureg.Quantity(a_m * 1e3, "mm"),
        "p_max": ureg.Quantity(p_max_pa * 1e-6, "MPa"),
        "delta": ureg.Quantity(delta_m * 1e6, "um"),
        "tau_max": ureg.Quantity(tau_max_pa * 1e-6, "MPa"),
        "z_tau": ureg.Quantity(z_tau_m * 1e3, "mm"),
    }


def hertz_contact_cylinder(
    F: Any,
    L: Any,
    R1: Any,
    R2: Any,
    E1: Any,
    nu1: Any,
    E2: Any,
    nu2: Any,
) -> dict[str, Any]:
    """Hertzian line contact between two parallel cylinders of length L (R2=inf or 0 for flat).

    Bare numeric defaults: `F` in `N`, `L`/`R1`/`R2` in `m`, `E1`/`E2` in `Pa`.
    """
    ureg = get_ureg()
    F_n = _to_unit(F, "N")
    L_m = _to_unit(L, "m")
    if F_n <= 0.0 or L_m <= 0.0:
        raise ValueError("Contact load F and contact length L must be strictly positive.")
    R_star = _effective_radius_m(R1, R2)
    E_star = _effective_modulus_pa(E1, nu1, E2, nu2)

    b_m = math.sqrt((4.0 * F_n * R_star) / (math.pi * L_m * E_star))
    p_max_pa = (2.0 * F_n) / (math.pi * b_m * L_m)
    tau_max_pa = 0.30 * p_max_pa
    z_tau_m = 0.78 * b_m

    return {
        "kind": "hertz_contact_cylinder",
        "E_star": ureg.Quantity(E_star * 1e-6, "MPa"),
        "R_star": ureg.Quantity(R_star * 1e3, "mm"),
        "b_halfwidth": ureg.Quantity(b_m * 1e3, "mm"),
        "p_max": ureg.Quantity(p_max_pa * 1e-6, "MPa"),
        "tau_max": ureg.Quantity(tau_max_pa * 1e-6, "MPa"),
        "z_tau": ureg.Quantity(z_tau_m * 1e3, "mm"),
    }


def _sif_y_factor(a_m: float, W_m: float, geom: str) -> float:
    if geom == "center":
        # Center crack of total length 2a in plate width W: Feddersen secant correction
        arg = math.pi * a_m / W_m
        if arg >= 0.495 * math.pi:
            return 1e6
        return 1.0 / math.sqrt(math.cos(arg))
    # Single-edge crack of length a in plate width W: Tada-Paris-Irwin polynomial
    alpha = a_m / W_m
    if alpha >= 0.95:
        return 1e6
    return 1.12 - 0.231 * alpha + 10.55 * (alpha ** 2) - 21.72 * (alpha ** 3) + 30.39 * (alpha ** 4)


def sif_mode1_plate(
    sigma: Any,
    a_crack: Any,
    W_plate: Any,
    geometry: Any = "center",
    K_Ic: Any = 0.0,
) -> dict[str, Any]:
    """Mode-I Stress Intensity Factor K_I [MPa*sqrt(m)] for a finite-width cracked plate.

    Parameters
    ----------
    sigma : remote tensile stress (`MPa` if bare numeric, or Pint stress)
    a_crack : half-crack length `a` for `geometry="center"` (total crack `2a`), or
              full edge crack length `a` for `geometry="edge"` (`mm` if bare numeric, or Pint length)
    W_plate : plate width (`mm` if bare numeric, or Pint length)
    geometry : `"center"` or `"edge"`
    K_Ic : optional fracture toughness (`MPa * m**0.5`) to compute `safety_factor` and `a_crit` [mm]
    """
    ureg = get_ureg()
    sig_mpa = _to_unit(sigma, "MPa")
    a_mm = _to_unit(a_crack, "mm")
    W_mm = _to_unit(W_plate, "mm")
    geom = str(geometry or "center").strip().lower()
    if geom not in ("center", "edge"):
        raise ValueError("geometry must be 'center' or 'edge'.")
    if a_mm <= 0.0 or W_mm <= 0.0:
        raise ValueError("a_crack and W_plate must be strictly positive.")
    max_a_mm = (0.49 * W_mm) if geom == "center" else (0.85 * W_mm)
    if a_mm >= max_a_mm:
        raise ValueError(f"Crack size a={a_mm} mm exceeds valid plate ratio for geometry={geom!r}.")

    a_m = a_mm * 1e-3
    W_m = W_mm * 1e-3
    Y = _sif_y_factor(a_m, W_m, geom)
    K_I_val = abs(sig_mpa) * Y * math.sqrt(math.pi * a_m)

    if isinstance(K_Ic, pint.Quantity):
        kic_val = float(K_Ic.to("MPa * m**0.5").magnitude)
    else:
        kic_val = _as_float(K_Ic)

    sf = (kic_val / K_I_val) if (kic_val > 0.0 and K_I_val > 1e-12) else 0.0
    a_crit_mm = 0.0
    if kic_val > 0.0 and abs(sig_mpa) > 1e-12:
        def _f_crit(am: float) -> float:
            return abs(sig_mpa) * _sif_y_factor(am, W_m, geom) * math.sqrt(math.pi * am) - kic_val

        hi_m = max_a_mm * 1e-3
        if _f_crit(hi_m) >= 0.0:
            a_crit_mm = float(sp_opt.brentq(_f_crit, 1e-9, hi_m, xtol=1e-10)) * 1e3
        else:
            # Critical crack exceeds plate width -> fallback infinite-plate estimate
            y0 = 1.0 if geom == "center" else 1.12
            a_crit_mm = ((kic_val / (y0 * abs(sig_mpa))) ** 2 / math.pi) * 1e3

    k_unit = ureg("MPa * m**0.5")
    return {
        "kind": "sif_mode1_plate",
        "geometry": geom,
        "Y": float(Y),
        "K_I": ureg.Quantity(K_I_val, k_unit),
        "safety_factor": float(sf),
        "a_crit": ureg.Quantity(a_crit_mm, "mm"),
    }


def hertz_p_max(res: Any) -> pint.Quantity:
    """Extract peak Hertzian contact pressure (`MPa`)."""
    if not isinstance(res, dict) or "p_max" not in res:
        raise TypeError("hertz_p_max expects a result dict from hertz_contact_sphere/cylinder.")
    return res["p_max"]


def hertz_a_radius(res: Any) -> pint.Quantity:
    """Extract contact radius `a_radius` or half-width `b_halfwidth` (`mm`)."""
    if not isinstance(res, dict):
        raise TypeError("hertz_a_radius expects a Hertz contact result dict.")
    if "a_radius" in res:
        return res["a_radius"]
    if "b_halfwidth" in res:
        return res["b_halfwidth"]
    raise TypeError("Expected Hertz result dict with 'a_radius' or 'b_halfwidth'.")


def sif_K_I(res: Any) -> pint.Quantity:
    """Extract Mode-I stress intensity factor `K_I` (`MPa * m**0.5`)."""
    if not isinstance(res, dict) or "K_I" not in res:
        raise TypeError("sif_K_I expects a result dict from sif_mode1_plate.")
    return res["K_I"]


def sif_a_crit(res: Any) -> pint.Quantity:
    """Extract critical crack length `a_crit` (`mm`) from `sif_mode1_plate`."""
    if not isinstance(res, dict) or "a_crit" not in res:
        raise TypeError("sif_a_crit expects a result dict from sif_mode1_plate.")
    return res["a_crit"]


def make_contact_fracture_pro_builtins() -> dict[str, Any]:
    """Return Hertz contact mechanics and Mode-I fracture mechanics built-ins."""
    return {
        "hertz_contact_sphere": hertz_contact_sphere,
        "hertz_contact_cylinder": hertz_contact_cylinder,
        "hertz_p_max": hertz_p_max,
        "hertz_a_radius": hertz_a_radius,
        "sif_mode1_plate": sif_mode1_plate,
        "sif_K_I": sif_K_I,
        "sif_a_crit": sif_a_crit,
    }

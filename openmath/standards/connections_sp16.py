"""Steel connections, bolted joints, column baseplates, and buckling stability per SP 16.13330.2017 with Pint units.

Provides:
- Bolted shear/bearing joint check (SP 16.13330 Section 14.2):
  `sp16_bolt_group_check(N_shear, n_bolts, d_bolt, bolt_class='8.8', t_min=10, steel_Ry=240, n_planes=1, prop='util')`
- Steel column baseplate bearing & thickness check (SP 16 + SP 63):
  `column_baseplate_check(N_axial, M_moment, B_plate, L_plate, concrete='B25', steel_Ry=240, prop='util')`
- Buckling stability reduction factor phi(lambda_bar) (SP 16.13330 Table D.1 curves a/b/c):
  `sp16_buckling_phi(lambda_bar, curve='b')`
- Axially compressed steel column stability check (SP 16.13330 Section 7.1.3):
  `sp16_column_stability(N_axial, A, i_min, L_ef, steel_Ry=240, curve='b', E=206000, prop='util')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.standards.concrete_sp63 import sp63_concrete
from openmath.units import get_ureg

# SP 16.13330.2017 Table G.5: design shear strength R_bs [MPa] of bolts by strength class
_BOLT_RBS_MPA: dict[str, float] = {
    "4.6": 150.0,
    "4.8": 160.0,
    "5.6": 190.0,
    "5.8": 200.0,
    "6.8": 240.0,
    "8.8": 320.0,
    "10.9": 400.0,
    "12.9": 480.0,
}

# SP 16.13330.2017 Table 7: buckling curve coefficients (alpha, beta) for section types a, b, c
_SP16_BUCKLING_CURVES: dict[str, tuple[float, float]] = {
    "a": (0.03, 0.06),
    "b": (0.04, 0.09),
    "c": (0.04, 0.14),
}


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def sp16_bolt_group_check(
    N_shear: Any,
    n_bolts: Any,
    d_bolt: Any,
    bolt_class: str = "8.8",
    t_min: Any = 10.0,
    steel_Ry: Any = 240.0,
    n_planes: Any = 1,
    prop: str = "util",
) -> pint.Quantity | float | bool:
    """Check steel bolted connection in shear and bearing per SP 16.13330.2017 Section 14.2.

    Args:
        N_shear: Factored shear force on bolt group (Pint kN/N or bare float in kN).
        n_bolts: Number of bolts in the connection (>= 1).
        d_bolt: Nominal bolt shank diameter (Pint mm/m or bare float in mm).
        bolt_class: ISO/GOST bolt strength class ('4.6', '5.8', '8.8', '10.9', '12.9').
        t_min: Minimum total thickness of connected plates in one direction (Pint mm or bare float in mm).
        steel_Ry: Design yield strength of connected steel plates (Pint MPa or bare float in MPa).
        n_planes: Number of shear planes per bolt (1 for single shear, 2 for double shear).
        prop: ``N_bs`` [kN], ``N_bp`` [kN], ``N_cap`` [kN], ``util`` (N_shear / min(N_bs, N_bp)), or ``ok`` (bool).
    """
    n_sh_kn = _to_unit(N_shear, "kN") if isinstance(N_shear, pint.Quantity) else float(N_shear)
    nb = int(round(_to_float(n_bolts)))
    d_mm = _to_unit(d_bolt, "mm") if isinstance(d_bolt, pint.Quantity) else float(d_bolt)
    t_mm = _to_unit(t_min, "mm") if isinstance(t_min, pint.Quantity) else float(t_min)
    ry_mpa = _to_unit(steel_Ry, "MPa") if isinstance(steel_Ry, pint.Quantity) else float(steel_Ry)
    ns = int(round(_to_float(n_planes)))

    cls_key = str(bolt_class).strip()
    if cls_key not in _BOLT_RBS_MPA:
        raise KeyError(
            f"Unknown SP 16 bolt strength class '{bolt_class}'. Available: {', '.join(_BOLT_RBS_MPA.keys())}."
        )
    if n_sh_kn < 0 or nb < 1 or d_mm <= 0 or t_mm <= 0 or ry_mpa <= 0 or ns < 1:
        raise ValueError("sp16_bolt_group_check requires N_shear >= 0 and strictly positive n_bolts, d_bolt, t_min, Ry, n_planes.")

    r_bs_mpa = _BOLT_RBS_MPA[cls_key]
    # Bearing resistance for accuracy class B plates (SP 16 Table 5: ~2.0 * Ry)
    r_bp_mpa = 2.0 * ry_mpa
    gamma_b = 0.90  # Multi-bolt connection class B (SP 16 Table 41)

    a_b_mm2 = math.pi * (d_mm ** 2) / 4.0
    # 1 MPa * 1 mm^2 = 1 N = 1e-3 kN
    n_bs_kn = nb * (r_bs_mpa * a_b_mm2 * ns * gamma_b) / 1000.0
    n_bp_kn = nb * (r_bp_mpa * d_mm * t_mm * gamma_b) / 1000.0
    n_cap_kn = min(n_bs_kn, n_bp_kn)
    util = n_sh_kn / n_cap_kn if n_cap_kn > 0 else float("inf")

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr == "n_bs":
        return ureg.Quantity(round(n_bs_kn, 4), "kN")
    if pr == "n_bp":
        return ureg.Quantity(round(n_bp_kn, 4), "kN")
    if pr in ("n_cap", "cap"):
        return ureg.Quantity(round(n_cap_kn, 4), "kN")
    if pr in ("util", "ratio"):
        return round(util, 5)
    if pr == "ok":
        return bool(util <= 1.0)
    raise KeyError(f"Unknown sp16_bolt_group_check property '{prop}'. Expected 'N_bs', 'N_bp', 'N_cap', 'util', or 'ok'.")


def column_baseplate_check(
    N_axial: Any,
    M_moment: Any,
    B_plate: Any,
    L_plate: Any,
    concrete: str = "B25",
    steel_Ry: Any = 240.0,
    prop: str = "util",
) -> pint.Quantity | float | bool:
    """Check steel column baseplate bearing stress on concrete footing and required plate thickness.

    Args:
        N_axial: Axial compressive load on column base (Pint kN/N or bare float in kN).
        M_moment: Bending moment in plane of L_plate (Pint kN*m/N*m or bare float in kN*m).
        B_plate: Baseplate width perpendicular to bending plane (Pint mm/m or bare float in mm).
        L_plate: Baseplate length in bending plane (Pint mm/m or bare float in mm).
        concrete: Foundation concrete class per SP 63 ('B15'..'B60', default 'B25').
        steel_Ry: Baseplate steel design yield strength (Pint MPa or bare float in MPa, default 240).
        prop: ``sigma_max`` [MPa], ``R_b_loc`` [MPa], ``t_req`` [mm], ``util`` (sigma_max / R_b_loc), or ``ok`` (bool).
    """
    n_n = _to_unit(N_axial, "N") if isinstance(N_axial, pint.Quantity) else float(N_axial) * 1000.0
    m_nm = abs(_to_unit(M_moment, "N * m") if isinstance(M_moment, pint.Quantity) else float(M_moment) * 1000.0)
    b_m = _to_unit(B_plate, "m") if isinstance(B_plate, pint.Quantity) else float(B_plate) / 1000.0
    l_m = _to_unit(L_plate, "m") if isinstance(L_plate, pint.Quantity) else float(L_plate) / 1000.0
    ry_mpa = _to_unit(steel_Ry, "MPa") if isinstance(steel_Ry, pint.Quantity) else float(steel_Ry)

    if n_n <= 0 or b_m <= 0 or l_m <= 0 or ry_mpa <= 0:
        raise ValueError("column_baseplate_check requires strictly positive N_axial, B_plate, L_plate, and steel_Ry.")

    rb_mpa = float(sp63_concrete(concrete, "Rb").to("MPa").magnitude)
    # Local bearing resistance of foundation concrete under baseplate (SP 63 Sec. 8.1.44 conservative factor 1.2)
    rb_loc_mpa = 1.2 * rb_mpa

    ecc_m = m_nm / n_n
    if ecc_m >= 0.5 * l_m:
        raise ValueError(
            f"Overturning eccentricity e={ecc_m:.4f} m >= L_plate/2={0.5*l_m:.4f} m; enlarge baseplate L_plate."
        )

    if ecc_m <= l_m / 6.0:
        sigma_max_pa = (n_n / (b_m * l_m)) * (1.0 + 6.0 * ecc_m / l_m)
    else:
        c_comp = 3.0 * (0.5 * l_m - ecc_m)
        sigma_max_pa = (2.0 * n_n) / (b_m * c_comp)

    sigma_max_mpa = sigma_max_pa / 1e6
    # Characteristic cantilever projection of baseplate ~0.25 * max(B, L)
    c_cant_mm = 0.25 * max(b_m, l_m) * 1000.0
    # Bending moment per unit width m1 = 0.5 * sigma_max * c_cant^2 -> t_req = sqrt(6 * m1 / Ry) = c_cant * sqrt(3 * sigma_max / Ry)
    t_req_mm = c_cant_mm * math.sqrt(3.0 * sigma_max_mpa / ry_mpa)
    util = sigma_max_mpa / rb_loc_mpa

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("sigma_max", "sigma"):
        return ureg.Quantity(round(sigma_max_mpa, 4), "MPa")
    if pr in ("r_b_loc", "rb_loc", "rbloc"):
        return ureg.Quantity(round(rb_loc_mpa, 4), "MPa")
    if pr in ("t_req", "t"):
        return ureg.Quantity(round(t_req_mm, 3), "mm")
    if pr in ("util", "ratio"):
        return round(util, 5)
    if pr == "ok":
        return bool(util <= 1.0)
    raise KeyError(
        f"Unknown column_baseplate_check property '{prop}'. Expected 'sigma_max', 'R_b_loc', 't_req', 'util', or 'ok'."
    )


def sp16_buckling_phi(lambda_bar: Any, curve: str = "b") -> float:
    """Compute axial buckling stability factor phi(lambda_bar) per SP 16.13330.2017 Section 7.1.3 & Table D.1.

    Args:
        lambda_bar: Non-dimensional slenderness lambda_bar = (L_ef / i_min) * sqrt(Ry / E) (>= 0).
        curve: Buckling curve type ('a', 'b', or 'c' per SP 16 Table 7).
    """
    lb = _to_float(lambda_bar)
    if lb < 0:
        raise ValueError("sp16_buckling_phi requires lambda_bar >= 0.")

    c_key = str(curve).strip().lower()
    # Accept Cyrillic 'а', 'в', 'с' transparently
    cyr_map = {"а": "a", "б": "b", "в": "b", "с": "c"}
    c_key = cyr_map.get(c_key, c_key)
    if c_key not in _SP16_BUCKLING_CURVES:
        raise KeyError(f"Unknown SP 16 buckling curve '{curve}'. Expected 'a', 'b', or 'c'.")

    if lb <= 0.4:
        return 1.0

    alpha, beta = _SP16_BUCKLING_CURVES[c_key]
    delta = 9.87 * (1.0 - alpha + beta * lb) + (lb ** 2)
    disc = max(0.0, (delta ** 2) - 39.48 * (lb ** 2))
    phi = 0.5 * (delta - math.sqrt(disc)) / (lb ** 2)

    # SP 16.13330.2017 Sec. 7.1.3 upper Euler cap for high slenderness
    if lb > 3.8:
        phi = min(phi, 7.6 / (lb ** 2))

    return round(min(1.0, max(0.0, phi)), 5)


def sp16_column_stability(
    N_axial: Any,
    A: Any,
    i_min: Any,
    L_ef: Any,
    steel_Ry: Any = 240.0,
    curve: str = "b",
    E: Any = 206000.0,
    prop: str = "util",
) -> pint.Quantity | float | bool:
    """Check axially compressed steel column stability per SP 16.13330.2017 Section 7.1.3.

    Args:
        N_axial: Axial compressive force (Pint kN/N or bare float in kN).
        A: Gross cross-sectional area (Pint cm^2/mm^2/m^2 or bare float in cm^2).
        i_min: Minimum radius of gyration (Pint cm/mm/m or bare float in cm).
        L_ef: Effective buckling length (Pint m/mm/cm or bare float in m).
        steel_Ry: Design yield strength Ry (Pint MPa or bare float in MPa, default 240).
        curve: Buckling curve type ('a', 'b', or 'c', default 'b').
        E: Young's modulus of steel (Pint MPa/GPa or bare float in MPa, default 206000 MPa).
        prop: ``lambda``, ``lambda_bar``, ``phi``, ``sigma`` [MPa], ``N_cr`` [kN], ``util``, or ``ok``.
    """
    n_n = _to_unit(N_axial, "N") if isinstance(N_axial, pint.Quantity) else float(N_axial) * 1000.0
    a_m2 = _to_unit(A, "m**2") if isinstance(A, pint.Quantity) else float(A) * 1e-4
    i_m = _to_unit(i_min, "m") if isinstance(i_min, pint.Quantity) else float(i_min) * 1e-2
    l_m = _to_unit(L_ef, "m") if isinstance(L_ef, pint.Quantity) else float(L_ef)
    ry_pa = _to_unit(steel_Ry, "Pa") if isinstance(steel_Ry, pint.Quantity) else float(steel_Ry) * 1e6
    e_pa = _to_unit(E, "Pa") if isinstance(E, pint.Quantity) else float(E) * 1e6

    if n_n < 0 or a_m2 <= 0 or i_m <= 0 or l_m <= 0 or ry_pa <= 0 or e_pa <= 0:
        raise ValueError("sp16_column_stability requires N_axial >= 0 and strictly positive A, i_min, L_ef, Ry, E.")

    slenderness = l_m / i_m
    lambda_bar = slenderness * math.sqrt(ry_pa / e_pa)
    phi = sp16_buckling_phi(lambda_bar, curve=curve)
    n_cap_n = phi * a_m2 * ry_pa
    sigma_pa = n_n / (phi * a_m2) if phi > 0 else float("inf")
    util = n_n / n_cap_n if n_cap_n > 0 else float("inf")

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("lambda", "lam"):
        return round(slenderness, 4)
    if pr in ("lambda_bar", "lbar", "lam_bar"):
        return round(lambda_bar, 5)
    if pr == "phi":
        return phi
    if pr == "sigma":
        return ureg.Quantity(round(sigma_pa / 1e6, 4), "MPa")
    if pr in ("n_cr", "n_cap", "cap"):
        return ureg.Quantity(round(n_cap_n / 1000.0, 4), "kN")
    if pr in ("util", "ratio"):
        return round(util, 5)
    if pr == "ok":
        return bool(util <= 1.0)
    raise KeyError(
        f"Unknown sp16_column_stability property '{prop}'. "
        "Expected 'lambda', 'lambda_bar', 'phi', 'sigma', 'N_cr', 'util', or 'ok'."
    )

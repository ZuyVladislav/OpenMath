"""Composite laminate analysis (CLT), heat pump thermodynamics, and control valve Kv/Cv sizing with Pint units.

Provides:
- Classical Lamination Theory (CLT) for orthotropic multilayer composites:
  `clt_laminate_analysis(E1, E2, G12, nu12, ply_angles_deg, ply_thickness, Nx=0, Ny=0, Nxy=0, prop='Ex_eff', ...)`
- Heat pump / refrigeration Carnot & real cycle performance:
  `heat_pump_cop(T_evap, T_cond, eta_carnot=0.52, Q_heat=10, prop='COP_real')`
- Control valve flow coefficient sizing (IEC 60534 / GOST R 52720):
  `valve_kv_cv(Q_vol, dP, rho=1000, prop='Kv')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
import re
from typing import Any

import numpy as np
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


def _parse_ply_angles(ply_angles_deg: Any) -> list[float]:
    """Parse layup angles from list/ndarray or aerospace laminate notation like '[0/45/-45/90]_s'."""
    if isinstance(ply_angles_deg, str):
        raw = ply_angles_deg.strip()
        if not raw:
            raise ValueError("ply_angles_deg string must not be empty.")
        # Match aerospace notation e.g. [0/45/-45/90]_s, [0/90]_2s, [0/45/-45/90]s
        m = re.fullmatch(
            r"\[([^\]]+)\]\s*(?:_?\s*(\d*)\s*([sS]))?(?:_?\s*(\d+))?",
            raw,
        )
        if m:
            inner = m.group(1)
            rep_before_s = int(m.group(2)) if m.group(2) else 1
            is_sym = bool(m.group(3))
            rep_after = int(m.group(4)) if m.group(4) else 1
            tokens = [tok.strip() for tok in re.split(r"[/,;\s]+", inner) if tok.strip()]
            if not tokens:
                raise ValueError(f"No ply angles parsed from '{ply_angles_deg}'.")
            base: list[float] = []
            for tok in tokens:
                # Support optional ply multiplicity like 0_2 or 45*2
                mt = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*(?:_|\*)\s*(\d+)", tok)
                if mt:
                    base.extend([float(mt.group(1))] * int(mt.group(2)))
                else:
                    base.append(float(tok))
            half = base * max(1, rep_before_s)
            if is_sym:
                angles = half + list(reversed(half))
            else:
                angles = half
            return angles * max(1, rep_after)
        # Fallback: comma/slash/whitespace separated numbers
        tokens = [tok.strip() for tok in re.split(r"[/,;\s]+", raw.strip("[]()")) if tok.strip()]
        if not tokens:
            raise ValueError(f"No ply angles parsed from '{ply_angles_deg}'.")
        return [float(tok) for tok in tokens]

    if isinstance(ply_angles_deg, pint.Quantity):
        arr = np.asarray(ply_angles_deg.to("deg").magnitude, dtype=float).ravel()
        if arr.size == 0:
            raise ValueError("ply_angles_deg must contain at least one ply.")
        return [float(x) for x in arr]

    if isinstance(ply_angles_deg, np.ndarray):
        flat = ply_angles_deg.ravel()
        if flat.size == 0:
            raise ValueError("ply_angles_deg must contain at least one ply.")
        out: list[float] = []
        for item in flat:
            if isinstance(item, pint.Quantity):
                out.append(float(item.to("deg").magnitude))
            else:
                out.append(float(item))
        return out

    if isinstance(ply_angles_deg, (list, tuple)):
        if not ply_angles_deg:
            raise ValueError("ply_angles_deg must contain at least one ply.")
        out = []
        for item in ply_angles_deg:
            if isinstance(item, pint.Quantity):
                out.append(float(item.to("deg").magnitude))
            else:
                out.append(float(item))
        return out

    return [float(ply_angles_deg)]


def _qbar_matrix(q11: float, q22: float, q12: float, q66: float, theta_deg: float) -> np.ndarray:
    rad = math.radians(theta_deg)
    c = math.cos(rad)
    s = math.sin(rad)
    c2 = c * c
    s2 = s * s
    c4 = c2 * c2
    s4 = s2 * s2
    sc = s * c

    qbar11 = q11 * c4 + 2.0 * (q12 + 2.0 * q66) * s2 * c2 + q22 * s4
    qbar22 = q11 * s4 + 2.0 * (q12 + 2.0 * q66) * s2 * c2 + q22 * c4
    qbar12 = (q11 + q22 - 4.0 * q66) * s2 * c2 + q12 * (s4 + c4)
    qbar66 = (q11 + q22 - 2.0 * q12 - 2.0 * q66) * s2 * c2 + q66 * (s4 + c4)
    qbar16 = (q11 - q12 - 2.0 * q66) * s * (c ** 3) + (q12 - q22 + 2.0 * q66) * (s ** 3) * c
    qbar26 = (q11 - q12 - 2.0 * q66) * (s ** 3) * c + (q12 - q22 + 2.0 * q66) * s * (c ** 3)

    return np.array(
        [
            [qbar11, qbar12, qbar16],
            [qbar12, qbar22, qbar26],
            [qbar16, qbar26, qbar66],
        ],
        dtype=float,
    )


def clt_laminate_analysis(
    E1: Any,
    E2: Any,
    G12: Any,
    nu12: Any,
    ply_angles_deg: Any,
    ply_thickness: Any,
    Nx: Any = 0.0,
    Ny: Any = 0.0,
    Nxy: Any = 0.0,
    prop: str = "Ex_eff",
    Xt: Any = 1500.0,
    Xc: Any = 1200.0,
    Yt: Any = 50.0,
    Yc: Any = 250.0,
    S12: Any = 70.0,
) -> pint.Quantity | np.ndarray | float:
    """Classical Lamination Theory (CLT) stiffness (A/B/D), effective moduli, strains, and Tsai-Hill safety factor.

    Args:
        E1, E2, G12: Longitudinal, transverse, and in-plane shear moduli (Pint GPa/MPa/Pa or bare float in GPa).
        nu12: Major Poisson's ratio (dimensionless).
        ply_angles_deg: Layup sequence as list/vector of angles in degrees or notation string e.g. ``'[0/45/-45/90]_s'``.
        ply_thickness: Single-ply thickness (Pint mm/m or bare float in mm).
        Nx, Ny, Nxy: In-plane stress resultants (Pint kN/m or N/m, or bare float in kN/m).
        prop: Requested output:
            ``Ex_eff`` [GPa], ``Ey_eff`` [GPa], ``Gxy_eff`` [GPa], ``nu_xy_eff``, ``thickness`` [mm],
            ``A`` (3x3 N/m), ``B`` (3x3 N), ``D`` (3x3 N*m), ``eps_x``, ``eps_y``, ``gamma_xy``,
            ``sigma1_max`` [MPa], ``sigma2_max`` [MPa], ``tau12_max`` [MPa],
            ``tsai_hill_fi`` (max Tsai-Hill failure index), or ``safety_factor`` (1/sqrt(FI_max)).
        Xt, Xc, Yt, Yc, S12: Ply strength allowables (Pint MPa/Pa or bare float in MPa; defaults for CFRP T300/5208).
    """
    e1_pa = _to_unit(E1, "Pa") if isinstance(E1, pint.Quantity) else float(E1) * 1e9
    e2_pa = _to_unit(E2, "Pa") if isinstance(E2, pint.Quantity) else float(E2) * 1e9
    g12_pa = _to_unit(G12, "Pa") if isinstance(G12, pint.Quantity) else float(G12) * 1e9
    nu12_f = _to_float(nu12)
    t_ply_m = _to_unit(ply_thickness, "m") if isinstance(ply_thickness, pint.Quantity) else float(ply_thickness) * 1e-3

    nx_nm = _to_unit(Nx, "N / m") if isinstance(Nx, pint.Quantity) else float(Nx) * 1e3
    ny_nm = _to_unit(Ny, "N / m") if isinstance(Ny, pint.Quantity) else float(Ny) * 1e3
    nxy_nm = _to_unit(Nxy, "N / m") if isinstance(Nxy, pint.Quantity) else float(Nxy) * 1e3

    xt_pa = _to_unit(Xt, "Pa") if isinstance(Xt, pint.Quantity) else float(Xt) * 1e6
    xc_pa = _to_unit(Xc, "Pa") if isinstance(Xc, pint.Quantity) else float(Xc) * 1e6
    yt_pa = _to_unit(Yt, "Pa") if isinstance(Yt, pint.Quantity) else float(Yt) * 1e6
    yc_pa = _to_unit(Yc, "Pa") if isinstance(Yc, pint.Quantity) else float(Yc) * 1e6
    s12_pa = _to_unit(S12, "Pa") if isinstance(S12, pint.Quantity) else float(S12) * 1e6

    angles = _parse_ply_angles(ply_angles_deg)

    if e1_pa <= 0 or e2_pa <= 0 or g12_pa <= 0 or t_ply_m <= 0:
        raise ValueError("clt_laminate_analysis requires strictly positive E1, E2, G12, and ply_thickness.")
    if min(xt_pa, xc_pa, yt_pa, yc_pa, s12_pa) <= 0:
        raise ValueError("Ply strength allowables Xt, Xc, Yt, Yc, S12 must be strictly positive.")

    nu21_f = nu12_f * (e2_pa / e1_pa)
    denom = 1.0 - nu12_f * nu21_f
    if denom <= 0.0:
        raise ValueError("Invalid Poisson's ratio: 1 - nu12 * nu21 must be strictly positive.")

    q11 = e1_pa / denom
    q22 = e2_pa / denom
    q12 = nu12_f * e2_pa / denom
    q66 = g12_pa

    n_plies = len(angles)
    h_total = n_plies * t_ply_m

    a_mat = np.zeros((3, 3), dtype=float)
    b_mat = np.zeros((3, 3), dtype=float)
    d_mat = np.zeros((3, 3), dtype=float)
    ply_data: list[tuple[float, float, float, np.ndarray]] = []

    for idx, ang in enumerate(angles):
        z0 = -0.5 * h_total + idx * t_ply_m
        z1 = z0 + t_ply_m
        qb = _qbar_matrix(q11, q22, q12, q66, ang)
        a_mat += qb * (z1 - z0)
        b_mat += 0.5 * qb * (z1 * z1 - z0 * z0)
        d_mat += (1.0 / 3.0) * qb * (z1 ** 3 - z0 ** 3)
        ply_data.append((ang, z0, z1, qb))

    # Clean negligible floating-point noise in B for symmetric layups
    b_mat = np.where(np.abs(b_mat) < 1e-9 * np.max(np.abs(a_mat)), 0.0, b_mat)

    abd = np.block([[a_mat, b_mat], [b_mat, d_mat]])
    abd_inv = np.linalg.inv(abd)
    a_comp = abd_inv[:3, :3]

    ex_eff_gpa = (1.0 / (h_total * a_comp[0, 0])) / 1e9
    ey_eff_gpa = (1.0 / (h_total * a_comp[1, 1])) / 1e9
    gxy_eff_gpa = (1.0 / (h_total * a_comp[2, 2])) / 1e9
    nu_xy_eff = -a_comp[0, 1] / a_comp[0, 0]

    load_vec = np.array([nx_nm, ny_nm, nxy_nm, 0.0, 0.0, 0.0], dtype=float)
    def_vec = abd_inv @ load_vec
    eps0 = def_vec[:3]
    kappa = def_vec[3:]

    max_s1_pa = 0.0
    max_s2_pa = 0.0
    max_t12_pa = 0.0
    max_fi = 0.0

    for ang, z0, z1, qb in ply_data:
        rad = math.radians(ang)
        c = math.cos(rad)
        s = math.sin(rad)
        t_sig = np.array(
            [
                [c * c, s * s, 2.0 * s * c],
                [s * s, c * c, -2.0 * s * c],
                [-s * c, s * c, c * c - s * s],
            ],
            dtype=float,
        )
        for z_eval in (z0, z1):
            eps_xy = eps0 + z_eval * kappa
            sig_xy = qb @ eps_xy
            sig_12 = t_sig @ sig_xy
            s1, s2, t12 = float(sig_12[0]), float(sig_12[1]), float(sig_12[2])

            max_s1_pa = max(max_s1_pa, abs(s1))
            max_s2_pa = max(max_s2_pa, abs(s2))
            max_t12_pa = max(max_t12_pa, abs(t12))

            x_lim = xt_pa if s1 >= 0.0 else xc_pa
            y_lim = yt_pa if s2 >= 0.0 else yc_pa
            fi = (s1 / x_lim) ** 2 - (s1 * s2) / (x_lim ** 2) + (s2 / y_lim) ** 2 + (t12 / s12_pa) ** 2
            max_fi = max(max_fi, fi)

    sf_th = (1.0 / math.sqrt(max_fi)) if max_fi > 1e-18 else float("inf")

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("ex_eff", "ex"):
        return ureg.Quantity(round(ex_eff_gpa, 6), "GPa")
    if pr in ("ey_eff", "ey"):
        return ureg.Quantity(round(ey_eff_gpa, 6), "GPa")
    if pr in ("gxy_eff", "gxy"):
        return ureg.Quantity(round(gxy_eff_gpa, 6), "GPa")
    if pr in ("nu_xy_eff", "nuxy_eff", "nu_xy"):
        return round(float(nu_xy_eff), 6)
    if pr in ("thickness", "h", "h_total"):
        return ureg.Quantity(round(h_total * 1000.0, 6), "mm")
    if pr == "a":
        return np.round(a_mat, 3)
    if pr == "b":
        return np.round(b_mat, 6)
    if pr == "d":
        return np.round(d_mat, 6)
    if pr in ("eps_x", "eps0_x"):
        return float(eps0[0])
    if pr in ("eps_y", "eps0_y"):
        return float(eps0[1])
    if pr in ("gamma_xy", "eps0_xy"):
        return float(eps0[2])
    if pr in ("sigma1_max", "s1_max"):
        return ureg.Quantity(round(max_s1_pa / 1e6, 4), "MPa")
    if pr in ("sigma2_max", "s2_max"):
        return ureg.Quantity(round(max_s2_pa / 1e6, 4), "MPa")
    if pr in ("tau12_max", "t12_max"):
        return ureg.Quantity(round(max_t12_pa / 1e6, 4), "MPa")
    if pr in ("tsai_hill_fi", "tsai_hill", "fi"):
        return round(float(max_fi), 6)
    if pr in ("safety_factor", "sf", "sf_th"):
        return round(float(sf_th), 5) if math.isfinite(sf_th) else float("inf")
    raise KeyError(
        f"Unknown clt_laminate_analysis property '{prop}'. Expected 'Ex_eff', 'Ey_eff', 'Gxy_eff', "
        "'nu_xy_eff', 'thickness', 'A', 'B', 'D', 'eps_x', 'eps_y', 'gamma_xy', 'sigma1_max', "
        "'sigma2_max', 'tau12_max', 'tsai_hill_fi', or 'safety_factor'."
    )


def _temp_to_kelvin_hvac(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("K").magnitude)
    f = float(val)
    # Bare floats <= 150 in HVAC heat pump context represent degrees Celsius
    return f + 273.15 if f <= 150.0 else f


def heat_pump_cop(
    T_evap: Any,
    T_cond: Any,
    eta_carnot: Any = 0.52,
    Q_heat: Any = 10.0,
    prop: str = "COP_real",
) -> pint.Quantity | float:
    """Compute Carnot and real heat pump / refrigeration COP, compressor power, evaporator load, and EER.

    Args:
        T_evap: Evaporating temperature (Pint degC/K, or bare float in degC if <= 150 else K).
        T_cond: Condensing temperature (Pint degC/K, or bare float in degC if <= 150 else K).
        eta_carnot: Second-law Carnot efficiency factor (typically 0.45..0.60, default 0.52).
        Q_heat: Heating capacity at condenser (Pint kW/W or bare float in kW, default 10 kW).
        prop: ``COP_carnot``, ``COP_real``, ``P_comp`` [kW], ``Q_evap`` [kW], or ``EER``.
    """
    t_ev_k = _temp_to_kelvin_hvac(T_evap)
    t_co_k = _temp_to_kelvin_hvac(T_cond)
    eta = _to_float(eta_carnot)
    q_heat_kw = _to_unit(Q_heat, "kW") if isinstance(Q_heat, pint.Quantity) else float(Q_heat)

    if t_ev_k <= 0 or t_co_k <= t_ev_k:
        raise ValueError("heat_pump_cop requires 0 < T_evap < T_cond.")
    if not (0.0 < eta <= 1.0) or q_heat_kw <= 0:
        raise ValueError("heat_pump_cop requires 0 < eta_carnot <= 1 and Q_heat > 0.")

    cop_carnot = t_co_k / (t_co_k - t_ev_k)
    cop_real = eta * cop_carnot
    p_comp_kw = q_heat_kw / cop_real
    q_evap_kw = q_heat_kw - p_comp_kw
    eer = q_evap_kw / p_comp_kw

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("cop_carnot", "carnot"):
        return round(cop_carnot, 5)
    if pr in ("cop_real", "cop"):
        return round(cop_real, 5)
    if pr in ("p_comp", "p_el", "power"):
        return ureg.Quantity(round(p_comp_kw, 5), "kW")
    if pr in ("q_evap", "q_cool"):
        return ureg.Quantity(round(q_evap_kw, 5), "kW")
    if pr in ("eer", "cop_cool"):
        return round(eer, 5)
    raise KeyError(
        f"Unknown heat_pump_cop property '{prop}'. Expected 'COP_carnot', 'COP_real', 'P_comp', 'Q_evap', or 'EER'."
    )


def valve_kv_cv(
    Q_vol: Any,
    dP: Any,
    rho: Any = 1000.0,
    prop: str = "Kv",
) -> float:
    """Compute liquid control valve flow coefficients Kv (metric, IEC 60534) and Cv (US gpm / psi^0.5).

    Args:
        Q_vol: Volumetric flow rate (Pint m^3/h, L/min, L/s, m^3/s or bare float in m^3/h).
        dP: Pressure drop across valve (Pint bar, kPa, MPa, Pa, psi or bare float in bar).
        rho: Fluid density (Pint kg/m^3 or bare float in kg/m^3, default 1000).
        prop: ``Kv`` (m^3/h at 1 bar water) or ``Cv`` (US gpm at 1 psi water; Cv = 1.1561 * Kv).
    """
    q_m3h = _to_unit(Q_vol, "m**3 / hour") if isinstance(Q_vol, pint.Quantity) else float(Q_vol)
    dp_bar = _to_unit(dP, "bar") if isinstance(dP, pint.Quantity) else float(dP)
    rho_kgm3 = _to_unit(rho, "kg / m**3") if isinstance(rho, pint.Quantity) else float(rho)

    if q_m3h < 0 or dp_bar <= 0 or rho_kgm3 <= 0:
        raise ValueError("valve_kv_cv requires Q_vol >= 0, dP > 0, and rho > 0.")

    kv = q_m3h * math.sqrt((rho_kgm3 / 1000.0) / dp_bar)
    cv = kv * 1.156099

    pr = str(prop).strip().lower()
    if pr == "kv":
        return round(kv, 5)
    if pr == "cv":
        return round(cv, 5)
    raise KeyError(f"Unknown valve_kv_cv property '{prop}'. Expected 'Kv' or 'Cv'.")

"""Mechanical drives per GOST standards (gears, V-belts, AIR electric motors) with Pint units.

Provides:
- Cylindrical spur gears per GOST 21354-87:
  * `gear_spur_geometry(m, z1, z2, prop='a_w', x1=0, x2=0)`
  * `gear_contact_stress(T1, m, z1, z2, b_w, K_H=1.3, Z_M=275, Z_H=1.76, Z_eps=0.88)` [MPa]
  * `gear_bending_stress(T1, m, z1, b_w, Y_F=3.7, K_F=1.3, Y_eps=0.75)` [MPa]
- V-belt drives per GOST 1284.1-89 / 1284.3-96:
  * `belt_v_drive(P, n1, d1, d2, a, profile='B', prop='z_belts', C_p=1.1)`
- Induction electric motors AIR series (GOST R 51689):
  * `motor_air_pick(P_req, n_sync=1500, prop='P_nom')`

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


def gear_spur_geometry(
    m: Any,
    z1: Any,
    z2: Any,
    prop: str = "a_w",
    x1: Any = 0.0,
    x2: Any = 0.0,
) -> pint.Quantity | float:
    """Compute standard spur gear pair geometric dimensions per GOST 21354-87 / GOST 16532.

    Args:
        m: Module (Pint length or mm).
        z1, z2: Tooth counts of pinion and wheel.
        prop: ``a_w`` (center distance [mm]), ``d1``/``d2`` (pitch diameters [mm]),
              ``da1``/``da2`` (tip diameters [mm]), ``df1``/``df2`` (root diameters [mm]),
              ``u`` (gear ratio z2/z1), ``h`` (tooth height 2.25*m [mm]), ``eps_a`` (contact ratio).
        x1, x2: Profile shift coefficients (default 0).
    """
    m_mm = _to_unit(m, "mm") if isinstance(m, pint.Quantity) else float(m)
    z1_f = _to_float(z1)
    z2_f = _to_float(z2)
    x1_f = _to_float(x1)
    x2_f = _to_float(x2)
    if m_mm <= 0 or z1_f <= 0 or z2_f <= 0:
        raise ValueError("Gear module m and tooth counts z1, z2 must be positive.")

    d1 = m_mm * z1_f
    d2 = m_mm * z2_f
    a_w = 0.5 * m_mm * (z1_f + z2_f) + m_mm * (x1_f + x2_f)
    da1 = d1 + 2.0 * m_mm * (1.0 + x1_f)
    da2 = d2 + 2.0 * m_mm * (1.0 + x2_f)
    df1 = d1 - 2.0 * m_mm * (1.25 - x1_f)
    df2 = d2 - 2.0 * m_mm * (1.25 - x2_f)
    u = z2_f / z1_f
    h_tooth = 2.25 * m_mm
    # Approximate transverse contact ratio for 20-deg involute spur gears
    eps_a = 1.88 - 3.2 * (1.0 / z1_f + 1.0 / z2_f)

    ureg = get_ureg()
    p = str(prop).strip().lower()
    if p in ("a_w", "aw", "a"):
        return ureg.Quantity(a_w, "mm")
    if p == "d1":
        return ureg.Quantity(d1, "mm")
    if p == "d2":
        return ureg.Quantity(d2, "mm")
    if p == "da1":
        return ureg.Quantity(da1, "mm")
    if p == "da2":
        return ureg.Quantity(da2, "mm")
    if p == "df1":
        return ureg.Quantity(df1, "mm")
    if p == "df2":
        return ureg.Quantity(df2, "mm")
    if p == "h":
        return ureg.Quantity(h_tooth, "mm")
    if p in ("u", "ratio", "i"):
        return round(u, 6)
    if p in ("eps_a", "eps", "contact_ratio"):
        return round(eps_a, 4)
    raise KeyError(
        f"Unknown gear_spur_geometry property '{prop}'. "
        "Available: a_w, d1, d2, da1, da2, df1, df2, h, u, eps_a."
    )


def gear_contact_stress(
    T1: Any,
    m: Any,
    z1: Any,
    z2: Any,
    b_w: Any,
    K_H: Any = 1.3,
    Z_M: Any = 275.0,
    Z_H: Any = 1.76,
    Z_eps: Any = 0.88,
) -> pint.Quantity:
    """Compute Hertzian contact stress sigma_H [MPa] of a spur gear pair per GOST 21354-87.

    Formula: ``sigma_H = Z_M * Z_H * Z_eps * sqrt(F_t * K_H * (u + 1) / (b_w * d1 * u))``,
    where ``F_t = 2 * T1 / d1`` and ``Z_M = 275 MPa^(1/2)`` for steel-on-steel gears.
    """
    t1_nmm = _to_unit(T1, "N*mm") if isinstance(T1, pint.Quantity) else float(T1) * 1e3
    m_mm = _to_unit(m, "mm") if isinstance(m, pint.Quantity) else float(m)
    b_mm = _to_unit(b_w, "mm") if isinstance(b_w, pint.Quantity) else float(b_w)
    z1_f = _to_float(z1)
    z2_f = _to_float(z2)
    kh_f = _to_float(K_H)
    zm_f = _to_float(Z_M)
    zh_f = _to_float(Z_H)
    zeps_f = _to_float(Z_eps)

    if t1_nmm < 0 or m_mm <= 0 or b_mm <= 0 or z1_f <= 0 or z2_f <= 0:
        raise ValueError("Gear parameters T1 >= 0, m > 0, b_w > 0, z1 > 0, z2 > 0 required.")

    d1 = m_mm * z1_f
    u = z2_f / z1_f
    ft_n = 2.0 * t1_nmm / d1
    sigma_h = zm_f * zh_f * zeps_f * math.sqrt((ft_n * kh_f * (u + 1.0)) / (b_mm * d1 * u))
    return get_ureg().Quantity(sigma_h, "MPa")


def gear_bending_stress(
    T1: Any,
    m: Any,
    z1: Any,
    b_w: Any,
    Y_F: Any = 3.7,
    K_F: Any = 1.3,
    Y_eps: Any = 0.75,
) -> pint.Quantity:
    """Compute tooth root bending stress sigma_F [MPa] of a spur pinion per GOST 21354-87.

    Formula: ``sigma_F = Y_F * Y_eps * F_t * K_F / (b_w * m)``.
    """
    t1_nmm = _to_unit(T1, "N*mm") if isinstance(T1, pint.Quantity) else float(T1) * 1e3
    m_mm = _to_unit(m, "mm") if isinstance(m, pint.Quantity) else float(m)
    b_mm = _to_unit(b_w, "mm") if isinstance(b_w, pint.Quantity) else float(b_w)
    z1_f = _to_float(z1)
    yf_f = _to_float(Y_F)
    kf_f = _to_float(K_F)
    yeps_f = _to_float(Y_eps)

    if t1_nmm < 0 or m_mm <= 0 or b_mm <= 0 or z1_f <= 0:
        raise ValueError("Gear parameters T1 >= 0, m > 0, b_w > 0, z1 > 0 required.")

    d1 = m_mm * z1_f
    ft_n = 2.0 * t1_nmm / d1
    sigma_f = yf_f * yeps_f * (ft_n * kf_f) / (b_mm * m_mm)
    return get_ureg().Quantity(sigma_f, "MPa")


# GOST 1284.1-89 / 1284.3-96 classical V-belt profile base power rating P0 [kW] at v=10 m/s
# (P0_10_kW, d1_ref_mm, q_belt_kg_m)
_VBELT_PROFILES: dict[str, tuple[float, float, float]] = {
    "Z": (0.85,  63.0,  0.06),
    "A": (1.85,  100.0, 0.10),
    "B": (3.60,  140.0, 0.18),
    "C": (7.50,  224.0, 0.30),
    "D": (16.50, 355.0, 0.60),
}

_VBELT_ALIASES: dict[str, str] = {
    "z": "Z", "o": "Z", "о": "Z", "0": "Z",
    "a": "A", "а": "A",
    "b": "B", "б": "B", "в": "B",
    "c": "C", "с": "C",
    "d": "D", "д": "D",
}


def belt_v_drive(
    P: Any,
    n1: Any,
    d1: Any,
    d2: Any,
    a: Any,
    profile: str = "B",
    prop: str = "z_belts",
    C_p: Any = 1.1,
) -> pint.Quantity | int | float:
    """Compute classical V-belt drive parameters per GOST 1284.1-89 / 1284.3-96.

    Args:
        P: Transmitted power (Pint power or kW).
        n1: Driving pulley speed [rpm].
        d1, d2: Driving and driven pulley pitch diameters (Pint length or mm).
        a: Center distance (Pint length or mm).
        profile: Belt section ``Z``(O), ``A``, ``B``(Б), ``C``(В), ``D``(Г).
        prop: ``v`` [m/s], ``L`` [mm], ``alpha1`` [deg], ``z_belts`` [int], ``F_t`` [N], ``F_r`` [N].
        C_p: Service / dynamic load factor (default 1.1).
    """
    p_kw = _to_unit(P, "kW") if isinstance(P, pint.Quantity) else float(P)
    n1_rpm = _to_unit(n1, "rpm") if isinstance(n1, pint.Quantity) else float(n1)
    d1_mm = _to_unit(d1, "mm") if isinstance(d1, pint.Quantity) else float(d1)
    d2_mm = _to_unit(d2, "mm") if isinstance(d2, pint.Quantity) else float(d2)
    a_mm = _to_unit(a, "mm") if isinstance(a, pint.Quantity) else float(a)
    cp_f = _to_float(C_p)

    if p_kw <= 0 or n1_rpm <= 0 or d1_mm <= 0 or d2_mm <= 0 or a_mm <= 0:
        raise ValueError("Belt drive inputs P, n1, d1, d2, a must be strictly positive.")

    prof_key = _VBELT_ALIASES.get(str(profile).strip().lower())
    if prof_key is None:
        raise KeyError(f"Unknown V-belt profile '{profile}'. Expected Z, A, B, C, or D.")

    p0_ref, d1_ref, _q_belt = _VBELT_PROFILES[prof_key]

    v_ms = math.pi * d1_mm * n1_rpm / 60000.0
    L_mm = 2.0 * a_mm + 0.5 * math.pi * (d1_mm + d2_mm) + ((d2_mm - d1_mm) ** 2) / (4.0 * a_mm)
    ratio_arg = max(-0.99, min(0.99, (d2_mm - d1_mm) / (2.0 * a_mm)))
    alpha1_deg = 180.0 - 2.0 * math.degrees(math.asin(ratio_arg))

    # Wrap angle factor C_alpha (GOST 1284.3)
    c_alpha = max(0.65, min(1.0, 1.0 - 0.0025 * (180.0 - alpha1_deg)))
    # Speed & pulley diameter scaling for single-belt rated power
    v_factor = max(0.25, (v_ms / 10.0) * (1.0 - 0.00055 * (v_ms ** 2)))
    d_factor = max(0.6, min(1.25, (d1_mm / d1_ref) ** 0.35))
    p0_eff = max(0.15, p0_ref * v_factor * d_factor)

    z_exact = (p_kw * cp_f) / (p0_eff * c_alpha)
    z_belts = max(1, int(math.ceil(z_exact)))

    ft_n = (p_kw * 1000.0) / v_ms
    # Shaft radial load F_r = 2 * F_0 * z * sin(alpha1/2) ~= 1.75 * F_t * sin(alpha1/2) for V-belts
    fr_n = 1.75 * ft_n * math.sin(math.radians(alpha1_deg / 2.0))

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr == "v":
        return ureg.Quantity(round(v_ms, 4), "m/s")
    if pr in ("l", "length"):
        return ureg.Quantity(round(L_mm, 2), "mm")
    if pr in ("alpha1", "alpha"):
        return ureg.Quantity(round(alpha1_deg, 2), "deg")
    if pr in ("z_belts", "z", "belts"):
        return int(z_belts)
    if pr in ("f_t", "ft"):
        return ureg.Quantity(round(ft_n, 2), "N")
    if pr in ("f_r", "fr", "shaft_load"):
        return ureg.Quantity(round(fr_n, 2), "N")
    raise KeyError(
        f"Unknown belt_v_drive property '{prop}'. Available: v, L, alpha1, z_belts, F_t, F_r."
    )


# Standard 3-phase asynchronous induction motors AIR series (GOST R 51689):
# (frame_code, P_nom_kW, n_sync_rpm, n_nom_rpm, eta_frac, cos_phi)
_AIR_MOTORS: tuple[tuple[str, float, int, float, float, float], ...] = (
    # 3000 rpm (2-pole)
    ("АИР71B2",  1.1,  3000, 2810.0, 0.775, 0.85),
    ("АИР80A2",  1.5,  3000, 2850.0, 0.810, 0.85),
    ("АИР80B2",  2.2,  3000, 2850.0, 0.830, 0.87),
    ("АИР90L2",  3.0,  3000, 2850.0, 0.845, 0.88),
    ("АИР100S2", 4.0,  3000, 2880.0, 0.865, 0.89),
    ("АИР100L2", 5.5,  3000, 2880.0, 0.875, 0.89),
    ("АИР112M2", 7.5,  3000, 2900.0, 0.880, 0.88),
    ("АИР132M2", 11.0, 3000, 2920.0, 0.890, 0.89),
    ("АИР160S2", 15.0, 3000, 2940.0, 0.895, 0.90),
    ("АИР160M2", 18.5, 3000, 2940.0, 0.900, 0.90),
    ("АИР180S2", 22.0, 3000, 2950.0, 0.905, 0.90),
    ("АИР180M2", 30.0, 3000, 2950.0, 0.910, 0.90),
    # 1500 rpm (4-pole)
    ("АИР71A4",  0.55, 1500, 1380.0, 0.715, 0.76),
    ("АИР71B4",  0.75, 1500, 1380.0, 0.750, 0.78),
    ("АИР80A4",  1.1,  1500, 1410.0, 0.775, 0.81),
    ("АИР80B4",  1.5,  1500, 1410.0, 0.790, 0.83),
    ("АИР90L4",  2.2,  1500, 1420.0, 0.810, 0.83),
    ("АИР100S4", 3.0,  1500, 1425.0, 0.820, 0.83),
    ("АИР100L4", 4.0,  1500, 1430.0, 0.840, 0.84),
    ("АИР112M4", 5.5,  1500, 1440.0, 0.855, 0.85),
    ("АИР132S4", 7.5,  1500, 1450.0, 0.875, 0.86),
    ("АИР132M4", 11.0, 1500, 1455.0, 0.880, 0.87),
    ("АИР160S4", 15.0, 1500, 1460.0, 0.890, 0.88),
    ("АИР160M4", 18.5, 1500, 1465.0, 0.900, 0.88),
    ("АИР180S4", 22.0, 1500, 1470.0, 0.905, 0.89),
    ("АИР180M4", 30.0, 1500, 1470.0, 0.910, 0.90),
    ("АИР200M4", 37.0, 1500, 1475.0, 0.920, 0.90),
    ("АИР200L4", 45.0, 1500, 1475.0, 0.925, 0.90),
    # 1000 rpm (6-pole)
    ("АИР80B6",  1.1,  1000, 930.0,  0.750, 0.74),
    ("АИР90L6",  1.5,  1000, 940.0,  0.770, 0.76),
    ("АИР100L6", 2.2,  1000, 950.0,  0.800, 0.76),
    ("АИР112MA6",3.0,  1000, 960.0,  0.820, 0.81),
    ("АИР112MB6",4.0,  1000, 960.0,  0.830, 0.81),
    ("АИР132S6", 5.5,  1000, 965.0,  0.850, 0.81),
    ("АИР132M6", 7.5,  1000, 970.0,  0.865, 0.82),
    ("АИР160S6", 11.0, 1000, 975.0,  0.880, 0.84),
    ("АИР160M6", 15.0, 1000, 975.0,  0.890, 0.86),
    ("АИР180M6", 18.5, 1000, 980.0,  0.895, 0.86),
    ("АИР200M6", 22.0, 1000, 980.0,  0.905, 0.87),
    ("АИР200L6", 30.0, 1000, 980.0,  0.910, 0.87),
)


def motor_air_pick(
    P_req: Any,
    n_sync: Any = 1500,
    prop: str = "P_nom",
) -> pint.Quantity | str | float:
    """Select the smallest standard AIR induction motor (GOST R 51689) with P_nom >= P_req.

    Args:
        P_req: Required shaft power (Pint power or kW).
        n_sync: Synchronous speed: 1000, 1500, or 3000 [rpm].
        prop: ``model`` (frame name, e.g. 'АИР112M4'), ``P_nom`` [kW], ``n_nom`` [rpm],
              ``eta`` (efficiency fraction), ``cos_phi`` (power factor), ``T_nom`` [N*m].
    """
    p_kw = _to_unit(P_req, "kW") if isinstance(P_req, pint.Quantity) else float(P_req)
    ns_rpm = int(round(_to_unit(n_sync, "rpm") if isinstance(n_sync, pint.Quantity) else float(n_sync)))
    if p_kw <= 0:
        raise ValueError("Required motor power P_req must be strictly positive.")

    # Snap n_sync to nearest standard synchronous speed (1000, 1500, 3000)
    sync_bucket = min((1000, 1500, 3000), key=lambda s: abs(s - ns_rpm))
    candidates = [m for m in _AIR_MOTORS if m[2] == sync_bucket and m[1] >= p_kw - 1e-9]
    if not candidates:
        raise ValueError(
            f"No AIR motor at {sync_bucket} rpm satisfies P_req={p_kw:.2f} kW (max available in catalog)."
        )

    code, p_nom, _ns, n_nom, eta, cos_phi = candidates[0]
    t_nom = 9550.0 * p_nom / n_nom  # N*m

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("model", "name", "type", "frame", "code"):
        return code
    if pr in ("p_nom", "p", "power"):
        return ureg.Quantity(p_nom, "kW")
    if pr in ("n_nom", "n", "rpm"):
        return ureg.Quantity(n_nom, "rpm")
    if pr in ("eta", "eff", "efficiency"):
        return float(eta)
    if pr in ("cos_phi", "cosphi", "pf"):
        return float(cos_phi)
    if pr in ("t_nom", "t", "torque"):
        return ureg.Quantity(round(t_nom, 3), "N*m")
    raise KeyError(
        f"Unknown motor_air_pick property '{prop}'. Available: model, P_nom, n_nom, eta, cos_phi, T_nom."
    )

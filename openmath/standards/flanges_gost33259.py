"""Steel pipeline flanges per GOST 33259-2015 (Types 01 flat & 11 weld-neck) with Pint units.

Covers DN 15..300 across PN 6, 10, 16, 25, 40:
- Outer flange diameter `D` [mm]
- Bolt circle diameter `D1` [mm]
- Flange thickness `b` [mm] and weld-neck height `H` [mm]
- Number of bolts `n_bolts`, nominal bolt diameter `d_bolt` [mm], hole diameter `d_hole` [mm]
- Recommended bolt tightening torque `torque` [N*m]

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

# GOST 33259-2015 dimensional tables:
# Key: (dn, pn) -> (D_mm, D1_mm, b_mm, H_wn_mm, n_bolts, d_bolt_mm, d_hole_mm)
# PN 10 and PN 16 share identical bolt patterns for DN 15..150 per GOST 33259 / EN 1092-1.
_FLANGE_BASE_PN6: dict[int, tuple[float, float, float, float, int, int, float]] = {
    15:  (80,  55,  12, 30, 4,  10, 11),
    20:  (90,  65,  14, 32, 4,  10, 11),
    25:  (100, 75,  14, 35, 4,  10, 11),
    32:  (120, 90,  14, 35, 4,  12, 14),
    40:  (130, 100, 14, 38, 4,  12, 14),
    50:  (140, 110, 14, 38, 4,  12, 14),
    65:  (160, 130, 14, 38, 4,  12, 14),
    80:  (190, 150, 16, 42, 4,  16, 18),
    100: (210, 170, 16, 45, 4,  16, 18),
    125: (240, 200, 18, 48, 8,  16, 18),
    150: (265, 225, 18, 48, 8,  16, 18),
    200: (320, 280, 20, 55, 8,  16, 18),
    250: (375, 335, 22, 60, 12, 16, 18),
    300: (440, 395, 22, 62, 12, 20, 22),
}

_FLANGE_BASE_PN10: dict[int, tuple[float, float, float, float, int, int, float]] = {
    15:  (95,  65,  14, 35, 4,  12, 14),
    20:  (105, 75,  16, 38, 4,  12, 14),
    25:  (115, 85,  16, 38, 4,  12, 14),
    32:  (140, 100, 16, 40, 4,  16, 18),
    40:  (150, 110, 16, 42, 4,  16, 18),
    50:  (165, 125, 18, 45, 4,  16, 18),
    65:  (185, 145, 18, 45, 4,  16, 18),
    80:  (200, 160, 20, 50, 8,  16, 18),
    100: (220, 180, 20, 52, 8,  16, 18),
    125: (250, 210, 22, 55, 8,  16, 18),
    150: (285, 240, 22, 55, 8,  20, 22),
    200: (340, 295, 24, 62, 8,  20, 22),
    250: (395, 350, 26, 68, 12, 20, 22),
    300: (445, 400, 26, 68, 12, 20, 22),
}

_FLANGE_BASE_PN16: dict[int, tuple[float, float, float, float, int, int, float]] = {
    **_FLANGE_BASE_PN10,
    200: (340, 295, 24, 62, 12, 20, 22),
    250: (405, 355, 26, 70, 12, 24, 26),
    300: (460, 410, 28, 78, 12, 24, 26),
}

_FLANGE_BASE_PN25: dict[int, tuple[float, float, float, float, int, int, float]] = {
    15:  (95,  65,  16, 38, 4,  12, 14),
    20:  (105, 75,  18, 40, 4,  12, 14),
    25:  (115, 85,  18, 40, 4,  12, 14),
    32:  (140, 100, 18, 42, 4,  16, 18),
    40:  (150, 110, 18, 45, 4,  16, 18),
    50:  (165, 125, 20, 48, 4,  16, 18),
    65:  (185, 145, 22, 52, 8,  16, 18),
    80:  (200, 160, 24, 58, 8,  16, 18),
    100: (235, 190, 24, 65, 8,  20, 22),
    125: (270, 220, 26, 68, 8,  24, 26),
    150: (300, 250, 28, 75, 8,  24, 26),
    200: (360, 310, 30, 80, 12, 24, 26),
    250: (425, 370, 32, 88, 12, 27, 30),
    300: (485, 430, 34, 92, 16, 27, 30),
}

_FLANGE_BASE_PN40: dict[int, tuple[float, float, float, float, int, int, float]] = {
    15:  (95,  65,  16, 38, 4,  12, 14),
    20:  (105, 75,  18, 40, 4,  12, 14),
    25:  (115, 85,  18, 40, 4,  12, 14),
    32:  (140, 100, 18, 42, 4,  16, 18),
    40:  (150, 110, 18, 45, 4,  16, 18),
    50:  (165, 125, 20, 48, 4,  16, 18),
    65:  (185, 145, 22, 52, 8,  16, 18),
    80:  (200, 160, 24, 58, 8,  16, 18),
    100: (235, 190, 24, 65, 8,  20, 22),
    125: (270, 220, 26, 68, 8,  24, 26),
    150: (300, 250, 28, 75, 8,  24, 26),
    200: (375, 320, 34, 88, 12, 27, 30),
    250: (450, 385, 38, 105, 12, 30, 33),
    300: (515, 450, 42, 115, 16, 30, 33),
}

_PN_TABLES: dict[int, dict[int, tuple[float, float, float, float, int, int, float]]] = {
    6: _FLANGE_BASE_PN6,
    10: _FLANGE_BASE_PN10,
    16: _FLANGE_BASE_PN16,
    25: _FLANGE_BASE_PN25,
    40: _FLANGE_BASE_PN40,
}

# Metric coarse thread tensile stress area A_s [mm^2] for flange studs/bolts (GOST 24705)
_BOLT_STRESS_AREA_MM2: dict[int, float] = {
    10: 58.0,
    12: 84.3,
    16: 157.0,
    20: 245.0,
    24: 353.0,
    27: 459.0,
    30: 561.0,
}


def _to_int_nom(val: Any, label: str) -> int:
    if isinstance(val, pint.Quantity):
        val = val.magnitude
    s = str(val).strip().upper().replace("DN", "").replace("PN", "").replace("ДУ", "").replace("РУ", "").strip()
    try:
        return int(round(float(s)))
    except ValueError as exc:
        raise KeyError(f"Invalid {label} value '{val}'.") from exc


def _lookup_flange_row(dn: Any, pn: Any) -> tuple[float, float, float, float, int, int, float]:
    pn_i = _to_int_nom(pn, "PN")
    dn_i = _to_int_nom(dn, "DN")
    if pn_i not in _PN_TABLES:
        raise KeyError(f"GOST 33259 PN={pn_i} not supported. Available PN: {', '.join(map(str, _PN_TABLES))}.")
    tbl = _PN_TABLES[pn_i]
    if dn_i not in tbl:
        raise KeyError(f"GOST 33259 DN={dn_i} not found. Available DN: {', '.join(map(str, tbl))}.")
    return tbl[dn_i]


def gost_flange_bolt_torque(
    dn: Any,
    pn: Any = 16,
    mu: Any = 0.16,
    sigma_bolt: Any = 160.0,
) -> pint.Quantity:
    """Compute recommended single-bolt tightening torque [N*m] for a GOST 33259 flange joint.

    Uses ``F_0 = sigma_bolt * A_s`` and ``T = K * F_0 * d_bolt`` with nut factor ``K = 1.25 * mu``.
    """
    _D, _D1, _b, _H, _n, d_bolt, _dh = _lookup_flange_row(dn, pn)
    mu_f = float(mu.magnitude) if isinstance(mu, pint.Quantity) else float(mu)
    sig_mpa = float(sigma_bolt.to("MPa").magnitude) if isinstance(sigma_bolt, pint.Quantity) else float(sigma_bolt)
    if mu_f <= 0 or sig_mpa <= 0:
        raise ValueError("Friction coefficient mu and bolt prestress sigma_bolt must be positive.")

    area_mm2 = _BOLT_STRESS_AREA_MM2.get(d_bolt, math.pi * (0.85 * d_bolt) ** 2 / 4.0)
    f0_n = sig_mpa * area_mm2  # MPa * mm^2 = N
    k_nut = 1.25 * mu_f
    torque_nm = k_nut * f0_n * (d_bolt / 1000.0)
    return get_ureg().Quantity(round(torque_nm, 2), "N*m")


def gost_flange(
    dn: Any,
    pn: Any = 16,
    prop: str = "D",
    flange_type: str = "11",
) -> pint.Quantity | int:
    """Return GOST 33259-2015 flange dimension or bolting property with Pint units.

    Args:
        dn: Nominal bore DN 15..300 (e.g. 100 or 'DN100').
        pn: Nominal pressure PN 6, 10, 16, 25, 40 (bar).
        prop: ``D`` [mm], ``D1`` [mm], ``b`` [mm], ``H`` [mm], ``n_bolts`` [int],
              ``d_bolt`` [mm], ``d_hole`` [mm], or ``torque`` [N*m].
        flange_type: ``'11'`` / ``'wn'`` / ``'воротниковый'`` (weld-neck, default) or
                     ``'01'`` / ``'flat'`` / ``'плоский'`` (flat plate, PN <= 25).
    """
    D, D1, b, H_wn, n_bolts, d_bolt, d_hole = _lookup_flange_row(dn, pn)
    ft_raw = str(flange_type).strip().lower()
    is_flat = ft_raw in ("01", "1", "flat", "plate", "плоский")
    if is_flat and _to_int_nom(pn, "PN") > 25:
        raise ValueError("GOST 33259 Type 01 flat flanges are limited to PN <= 25 (use type '11' weld-neck for PN 40).")

    ureg = get_ureg()
    p_s = str(prop).strip()
    if p_s == "D":
        return ureg.Quantity(float(D), "mm")
    if p_s == "D1":
        return ureg.Quantity(float(D1), "mm")
    if p_s == "b":
        return ureg.Quantity(float(b), "mm")
    if p_s == "H":
        return ureg.Quantity(float(b if is_flat else H_wn), "mm")

    pl = p_s.lower()
    if pl == "d":
        return ureg.Quantity(float(D), "mm")
    if pl == "d1":
        return ureg.Quantity(float(D1), "mm")
    if pl == "h":
        return ureg.Quantity(float(b if is_flat else H_wn), "mm")
    if pl in ("n_bolts", "n", "bolts"):
        return int(n_bolts)
    if pl in ("d_bolt", "bolt", "m"):
        return ureg.Quantity(float(d_bolt), "mm")
    if pl in ("d_hole", "hole"):
        return ureg.Quantity(float(d_hole), "mm")
    if pl in ("torque", "t", "m_tight"):
        return gost_flange_bolt_torque(dn, pn)

    raise KeyError(
        f"Unknown GOST 33259 flange property '{prop}'. "
        "Available: D, D1, b, H, n_bolts, d_bolt, d_hole, torque."
    )

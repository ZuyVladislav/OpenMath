"""Engineering cross-section geometric properties calculator with full Pint physical units.

Supported standard cross-sections:
- ``section_rect(b, h, prop)``: solid rectangle (width ``b``, height ``h``)
- ``section_circle(d, prop)``: solid circular cross-section (diameter ``d``)
- ``section_annulus(D, d, prop)``: hollow circular tube (outer ``D``, inner ``d``)
- ``section_tbeam(bf, tf, hw, tw, prop)``: T-section (top flange ``bf x tf``, web ``hw x tw``)
- ``section_box(B, H, t, prop)``: closed rectangular hollow box (outer ``B x H``, wall ``t``)

Returned properties & Pint units:
- ``A`` [mm^2]: cross-sectional area
- ``Ix``, ``Iy``, ``Ip`` [cm^4]: second moments of area & polar moment of inertia
- ``Wx``, ``Wy``, ``Wp``, ``Wx_top``, ``Wx_bot`` [cm^3]: elastic / polar section moduli
- ``ix``, ``iy``, ``y_c`` [mm]: radii of gyration and centroid distance from bottom fiber
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

_SECTION_UNITS: dict[str, str] = {
    "A": "mm**2",
    "Ix": "cm**4",
    "Iy": "cm**4",
    "Ip": "cm**4",
    "Wx": "cm**3",
    "Wy": "cm**3",
    "Wp": "cm**3",
    "Wx_top": "cm**3",
    "Wx_bot": "cm**3",
    "ix": "mm",
    "iy": "mm",
    "y_c": "mm",
}


def _to_mm(val: Any, name: str) -> float:
    if isinstance(val, pint.Quantity):
        v = float(val.to("mm").magnitude)
    else:
        v = float(val)
    if not math.isfinite(v):
        raise ValueError(f"Section parameter '{name}' must be finite, got {val!r}")
    return v


def _format_prop(props_mm: dict[str, float], prop: str, section_name: str) -> pint.Quantity:
    """Convert raw mm-based section property into standard engineering Pint units."""
    p_s = str(prop).strip()
    if p_s in props_mm:
        key = p_s
    else:
        key = next((k for k in props_mm if k.lower() == p_s.lower()), None)
        if key is None:
            raise KeyError(
                f"{section_name}: unknown property '{prop}'. Available: {', '.join(props_mm.keys())}"
            )

    raw_mm = props_mm[key]
    unit = _SECTION_UNITS[key]
    if unit == "cm**4":
        val = raw_mm / 1e4  # 1 cm^4 = 10^4 mm^4
    elif unit == "cm**3":
        val = raw_mm / 1e3  # 1 cm^3 = 10^3 mm^3
    else:
        val = raw_mm
    return get_ureg().Quantity(val, unit)


def section_rect(b: Any, h: Any, prop: str = "Ix") -> pint.Quantity:
    """Geometric properties of a solid rectangle of width ``b`` and height ``h``."""
    b_mm = _to_mm(b, "b")
    h_mm = _to_mm(h, "h")
    if b_mm <= 0 or h_mm <= 0:
        raise ValueError(f"section_rect: b and h must be positive (got b={b_mm} mm, h={h_mm} mm)")

    area = b_mm * h_mm
    ix_4 = b_mm * (h_mm**3) / 12.0
    iy_4 = h_mm * (b_mm**3) / 12.0
    ip_4 = ix_4 + iy_4
    wx = ix_4 / (0.5 * h_mm)
    wy = iy_4 / (0.5 * b_mm)
    r_max = 0.5 * math.hypot(b_mm, h_mm)
    wp = ip_4 / r_max

    return _format_prop(
        {
            "A": area,
            "Ix": ix_4,
            "Iy": iy_4,
            "Wx": wx,
            "Wy": wy,
            "ix": math.sqrt(ix_4 / area),
            "iy": math.sqrt(iy_4 / area),
            "Ip": ip_4,
            "Wp": wp,
            "y_c": 0.5 * h_mm,
        },
        prop,
        "section_rect",
    )


def section_circle(d: Any, prop: str = "Ix") -> pint.Quantity:
    """Geometric properties of a solid circular section of diameter ``d``."""
    d_mm = _to_mm(d, "d")
    if d_mm <= 0:
        raise ValueError(f"section_circle: diameter d must be positive (got {d_mm} mm)")

    area = math.pi * (d_mm**2) / 4.0
    ix_4 = math.pi * (d_mm**4) / 64.0
    ip_4 = math.pi * (d_mm**4) / 32.0
    wx = math.pi * (d_mm**3) / 32.0
    wp = math.pi * (d_mm**3) / 16.0
    rg = d_mm / 4.0

    return _format_prop(
        {
            "A": area,
            "Ix": ix_4,
            "Iy": ix_4,
            "Wx": wx,
            "Wy": wx,
            "ix": rg,
            "iy": rg,
            "Ip": ip_4,
            "Wp": wp,
            "y_c": 0.5 * d_mm,
        },
        prop,
        "section_circle",
    )


def section_annulus(D: Any, d: Any, prop: str = "Ix") -> pint.Quantity:
    """Geometric properties of a hollow circular (annular) section with outer ``D`` and inner ``d``."""
    d_out = _to_mm(D, "D")
    d_in = _to_mm(d, "d")
    if d_out <= 0 or d_in < 0 or d_in >= d_out:
        raise ValueError(f"section_annulus: require 0 <= d < D (got D={d_out} mm, d={d_in} mm)")

    area = math.pi * (d_out**2 - d_in**2) / 4.0
    ix_4 = math.pi * (d_out**4 - d_in**4) / 64.0
    ip_4 = math.pi * (d_out**4 - d_in**4) / 32.0
    wx = ix_4 / (0.5 * d_out)
    wp = ip_4 / (0.5 * d_out)
    rg = math.sqrt(ix_4 / area)

    return _format_prop(
        {
            "A": area,
            "Ix": ix_4,
            "Iy": ix_4,
            "Wx": wx,
            "Wy": wx,
            "ix": rg,
            "iy": rg,
            "Ip": ip_4,
            "Wp": wp,
            "y_c": 0.5 * d_out,
        },
        prop,
        "section_annulus",
    )


def section_tbeam(bf: Any, tf: Any, hw: Any, tw: Any, prop: str = "Ix") -> pint.Quantity:
    """Geometric properties of a T-section (top flange ``bf x tf`` above web ``hw x tw``)."""
    bf_mm = _to_mm(bf, "bf")
    tf_mm = _to_mm(tf, "tf")
    hw_mm = _to_mm(hw, "hw")
    tw_mm = _to_mm(tw, "tw")
    if bf_mm <= 0 or tf_mm <= 0 or hw_mm <= 0 or tw_mm <= 0:
        raise ValueError("section_tbeam: all dimensions (bf, tf, hw, tw) must be positive")

    a_w = hw_mm * tw_mm
    a_f = bf_mm * tf_mm
    area = a_w + a_f

    y_w = 0.5 * hw_mm
    y_f = hw_mm + 0.5 * tf_mm
    y_c = (a_w * y_w + a_f * y_f) / area
    h_tot = hw_mm + tf_mm
    y_top = h_tot - y_c

    ix_4 = (
        tw_mm * (hw_mm**3) / 12.0 + a_w * ((y_c - y_w) ** 2)
        + bf_mm * (tf_mm**3) / 12.0 + a_f * ((y_f - y_c) ** 2)
    )
    iy_4 = hw_mm * (tw_mm**3) / 12.0 + tf_mm * (bf_mm**3) / 12.0
    ip_4 = ix_4 + iy_4

    wx_top = ix_4 / y_top
    wx_bot = ix_4 / y_c
    wx_min = min(wx_top, wx_bot)
    wy = iy_4 / (0.5 * max(bf_mm, tw_mm))
    r_max = max(y_c, y_top, 0.5 * max(bf_mm, tw_mm))
    wp = ip_4 / r_max

    return _format_prop(
        {
            "A": area,
            "Ix": ix_4,
            "Iy": iy_4,
            "Wx": wx_min,
            "Wx_top": wx_top,
            "Wx_bot": wx_bot,
            "Wy": wy,
            "ix": math.sqrt(ix_4 / area),
            "iy": math.sqrt(iy_4 / area),
            "Ip": ip_4,
            "Wp": wp,
            "y_c": y_c,
        },
        prop,
        "section_tbeam",
    )


def section_box(B: Any, H: Any, t: Any, prop: str = "Ix") -> pint.Quantity:
    """Geometric properties of a closed rectangular box section (outer ``B x H``, wall thickness ``t``)."""
    b_mm = _to_mm(B, "B")
    h_mm = _to_mm(H, "H")
    t_mm = _to_mm(t, "t")
    if b_mm <= 0 or h_mm <= 0 or t_mm <= 0:
        raise ValueError("section_box: B, H, and t must be positive")
    if 2.0 * t_mm >= b_mm or 2.0 * t_mm >= h_mm:
        raise ValueError(f"section_box: require 2*t < min(B, H) (got B={b_mm}, H={h_mm}, t={t_mm} mm)")

    bi = b_mm - 2.0 * t_mm
    hi = h_mm - 2.0 * t_mm
    area = b_mm * h_mm - bi * hi
    ix_4 = (b_mm * (h_mm**3) - bi * (hi**3)) / 12.0
    iy_4 = (h_mm * (b_mm**3) - hi * (bi**3)) / 12.0
    ip_4 = ix_4 + iy_4
    wx = ix_4 / (0.5 * h_mm)
    wy = iy_4 / (0.5 * b_mm)
    # Bredt thin-walled torsional modulus Wp = 2 * t * A_mean for closed box section
    wp = 2.0 * t_mm * (b_mm - t_mm) * (h_mm - t_mm)

    return _format_prop(
        {
            "A": area,
            "Ix": ix_4,
            "Iy": iy_4,
            "Wx": wx,
            "Wy": wy,
            "ix": math.sqrt(ix_4 / area),
            "iy": math.sqrt(iy_4 / area),
            "Ip": ip_4,
            "Wp": wp,
            "y_c": 0.5 * h_mm,
        },
        prop,
        "section_box",
    )

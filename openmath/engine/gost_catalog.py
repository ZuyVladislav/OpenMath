"""GOST rolled steel profiles & structural steel catalog with Pint physical units.

Includes real standard reference tables:
- I-beams (GOST 8239-89): h, b, s, t, A, m, Ix, Wx, ix, Iy, Wy, iy
- Channels (GOST 8240-97): h, b, s, t, A, m, Ix, Wx, ix, Iy, Wy, iy
- Equal-leg angles (GOST 8509-93): b, t, A, m, Ix, ix
- Structural & machine-building steels (GOST 27772 / GOST 380 / GOST 4543):
  Ry (yield), Ru (ultimate), E (Young's modulus), G (shear modulus), rho (density), nu
"""

from __future__ import annotations

from typing import Any

import pint

from openmath.units import get_ureg

# GOST 8239-89 hot-rolled I-beams:
# (h_mm, b_mm, s_mm, t_mm, A_cm2, m_kg_m, Ix_cm4, Wx_cm3, ix_cm, Iy_cm4, Wy_cm3, iy_cm)
_IBEAM_GOST_8239: dict[str, dict[str, float]] = {
    "10":  {"h": 100, "b": 55,  "s": 4.5,  "t": 7.2,  "A": 12.0,  "m": 9.46,  "Ix": 198,    "Wx": 39.7,  "ix": 4.06, "Iy": 17.9,  "Wy": 6.49,  "iy": 1.22},
    "12":  {"h": 120, "b": 64,  "s": 4.8,  "t": 7.3,  "A": 14.7,  "m": 11.5,  "Ix": 350,    "Wx": 58.4,  "ix": 4.88, "Iy": 27.9,  "Wy": 8.72,  "iy": 1.38},
    "14":  {"h": 140, "b": 73,  "s": 4.9,  "t": 7.5,  "A": 17.4,  "m": 13.7,  "Ix": 572,    "Wx": 81.7,  "ix": 5.73, "Iy": 41.9,  "Wy": 11.5,  "iy": 1.55},
    "16":  {"h": 160, "b": 81,  "s": 5.0,  "t": 7.8,  "A": 20.2,  "m": 15.9,  "Ix": 873,    "Wx": 109.0, "ix": 6.57, "Iy": 58.6,  "Wy": 14.5,  "iy": 1.70},
    "18":  {"h": 180, "b": 90,  "s": 5.1,  "t": 8.1,  "A": 23.4,  "m": 18.4,  "Ix": 1290,   "Wx": 143.0, "ix": 7.42, "Iy": 82.6,  "Wy": 18.4,  "iy": 1.88},
    "20":  {"h": 200, "b": 100, "s": 5.2,  "t": 8.4,  "A": 26.8,  "m": 21.0,  "Ix": 1840,   "Wx": 184.0, "ix": 8.28, "Iy": 115.0, "Wy": 23.1,  "iy": 2.07},
    "22":  {"h": 220, "b": 110, "s": 5.4,  "t": 8.7,  "A": 30.6,  "m": 24.0,  "Ix": 2550,   "Wx": 232.0, "ix": 9.13, "Iy": 157.0, "Wy": 28.6,  "iy": 2.27},
    "24":  {"h": 240, "b": 115, "s": 5.6,  "t": 9.5,  "A": 34.8,  "m": 27.3,  "Ix": 3460,   "Wx": 289.0, "ix": 9.97, "Iy": 198.0, "Wy": 34.5,  "iy": 2.37},
    "27":  {"h": 270, "b": 125, "s": 6.0,  "t": 9.8,  "A": 40.2,  "m": 31.5,  "Ix": 5010,   "Wx": 371.0, "ix": 11.2, "Iy": 260.0, "Wy": 41.5,  "iy": 2.54},
    "30":  {"h": 300, "b": 135, "s": 6.5,  "t": 10.2, "A": 46.5,  "m": 36.5,  "Ix": 7080,   "Wx": 472.0, "ix": 12.3, "Iy": 337.0, "Wy": 49.9,  "iy": 2.69},
    "33":  {"h": 330, "b": 140, "s": 7.0,  "t": 11.2, "A": 53.8,  "m": 42.2,  "Ix": 9840,   "Wx": 597.0, "ix": 13.5, "Iy": 419.0, "Wy": 59.9,  "iy": 2.79},
    "36":  {"h": 360, "b": 145, "s": 7.5,  "t": 12.3, "A": 61.9,  "m": 48.6,  "Ix": 13380,  "Wx": 743.0, "ix": 14.7, "Iy": 516.0, "Wy": 71.1,  "iy": 2.89},
    "40":  {"h": 400, "b": 155, "s": 8.3,  "t": 13.0, "A": 72.6,  "m": 57.0,  "Ix": 19062,  "Wx": 953.0, "ix": 16.2, "Iy": 667.0, "Wy": 86.1,  "iy": 3.03},
    "45":  {"h": 450, "b": 160, "s": 9.0,  "t": 14.2, "A": 84.7,  "m": 66.5,  "Ix": 27696,  "Wx": 1231.0,"ix": 18.1, "Iy": 808.0, "Wy": 101.0, "iy": 3.09},
    "50":  {"h": 500, "b": 170, "s": 10.0, "t": 15.2, "A": 100.0, "m": 78.5,  "Ix": 39727,  "Wx": 1589.0,"ix": 19.9, "Iy": 1043.0,"Wy": 123.0, "iy": 3.23},
    "55":  {"h": 550, "b": 180, "s": 11.0, "t": 16.5, "A": 118.0, "m": 92.6,  "Ix": 55962,  "Wx": 2035.0,"ix": 21.8, "Iy": 1356.0,"Wy": 151.0, "iy": 3.39},
    "60":  {"h": 600, "b": 190, "s": 12.0, "t": 17.8, "A": 138.0, "m": 108.0, "Ix": 76806,  "Wx": 2560.0,"ix": 23.6, "Iy": 1725.0,"Wy": 182.0, "iy": 3.54},
}

# GOST 8240-97 hot-rolled channels (series P - parallel flanges):
_CHANNEL_GOST_8240: dict[str, dict[str, float]] = {
    "5":   {"h": 50,  "b": 32,  "s": 4.4, "t": 7.0,  "A": 6.16,  "m": 4.84, "Ix": 22.8,   "Wx": 9.10,  "ix": 1.92, "Iy": 5.61,  "Wy": 2.75, "iy": 0.95},
    "6.5": {"h": 65,  "b": 36,  "s": 4.4, "t": 7.2,  "A": 7.51,  "m": 5.90, "Ix": 48.6,   "Wx": 15.0,  "ix": 2.54, "Iy": 8.70,  "Wy": 3.68, "iy": 1.08},
    "8":   {"h": 80,  "b": 40,  "s": 4.5, "t": 7.4,  "A": 8.98,  "m": 7.05, "Ix": 89.4,   "Wx": 22.4,  "ix": 3.16, "Iy": 12.8,  "Wy": 4.75, "iy": 1.19},
    "10":  {"h": 100, "b": 46,  "s": 4.5, "t": 7.6,  "A": 10.9,  "m": 8.59, "Ix": 174.0,  "Wx": 34.8,  "ix": 3.99, "Iy": 20.4,  "Wy": 6.46, "iy": 1.37},
    "12":  {"h": 120, "b": 52,  "s": 4.8, "t": 7.8,  "A": 13.3,  "m": 10.4, "Ix": 304.0,  "Wx": 50.6,  "ix": 4.78, "Iy": 31.2,  "Wy": 8.52, "iy": 1.53},
    "14":  {"h": 140, "b": 58,  "s": 4.9, "t": 8.1,  "A": 15.6,  "m": 12.3, "Ix": 491.0,  "Wx": 70.2,  "ix": 5.60, "Iy": 45.4,  "Wy": 11.0, "iy": 1.70},
    "16":  {"h": 160, "b": 64,  "s": 5.0, "t": 8.4,  "A": 18.1,  "m": 14.2, "Ix": 747.0,  "Wx": 93.4,  "ix": 6.42, "Iy": 63.3,  "Wy": 13.8, "iy": 1.87},
    "18":  {"h": 180, "b": 70,  "s": 5.1, "t": 8.7,  "A": 20.7,  "m": 16.3, "Ix": 1090.0, "Wx": 121.0, "ix": 7.24, "Iy": 86.0,  "Wy": 17.0, "iy": 2.04},
    "20":  {"h": 200, "b": 76,  "s": 5.2, "t": 9.0,  "A": 23.4,  "m": 18.4, "Ix": 1520.0, "Wx": 152.0, "ix": 8.07, "Iy": 113.0, "Wy": 20.5, "iy": 2.20},
    "22":  {"h": 220, "b": 82,  "s": 5.4, "t": 9.5,  "A": 26.7,  "m": 21.0, "Ix": 2110.0, "Wx": 192.0, "ix": 8.89, "Iy": 151.0, "Wy": 25.1, "iy": 2.37},
    "24":  {"h": 240, "b": 90,  "s": 5.6, "t": 10.0, "A": 30.6,  "m": 24.0, "Ix": 2900.0, "Wx": 242.0, "ix": 9.73, "Iy": 208.0, "Wy": 31.6, "iy": 2.60},
    "27":  {"h": 270, "b": 95,  "s": 6.0, "t": 10.5, "A": 35.2,  "m": 27.7, "Ix": 4160.0, "Wx": 308.0, "ix": 10.9, "Iy": 262.0, "Wy": 37.3, "iy": 2.73},
    "30":  {"h": 300, "b": 100, "s": 6.5, "t": 11.0, "A": 40.5,  "m": 31.8, "Ix": 5810.0, "Wx": 387.0, "ix": 12.0, "Iy": 327.0, "Wy": 43.6, "iy": 2.84},
    "33":  {"h": 330, "b": 105, "s": 7.0, "t": 11.7, "A": 46.5,  "m": 36.5, "Ix": 7980.0, "Wx": 484.0, "ix": 13.1, "Iy": 410.0, "Wy": 51.8, "iy": 2.97},
    "36":  {"h": 360, "b": 110, "s": 7.5, "t": 12.6, "A": 53.4,  "m": 41.9, "Ix": 10820.0,"Wx": 601.0, "ix": 14.2, "Iy": 513.0, "Wy": 61.7, "iy": 3.10},
    "40":  {"h": 400, "b": 115, "s": 8.0, "t": 13.5, "A": 61.5,  "m": 48.3, "Ix": 15220.0,"Wx": 761.0, "ix": 15.7, "Iy": 642.0, "Wy": 73.4, "iy": 3.23},
}

# GOST 8509-93 equal-leg angles:
_ANGLE_GOST_8509: dict[str, dict[str, float]] = {
    "25x3":   {"b": 25,  "t": 3,  "A": 1.43, "m": 1.12, "Ix": 0.81,  "ix": 0.75},
    "32x4":   {"b": 32,  "t": 4,  "A": 2.43, "m": 1.91, "Ix": 2.26,  "ix": 0.96},
    "40x4":   {"b": 40,  "t": 4,  "A": 3.08, "m": 2.42, "Ix": 4.58,  "ix": 1.22},
    "50x5":   {"b": 50,  "t": 5,  "A": 4.80, "m": 3.77, "Ix": 11.2,  "ix": 1.53},
    "63x5":   {"b": 63,  "t": 5,  "A": 6.13, "m": 4.81, "Ix": 23.1,  "ix": 1.94},
    "75x6":   {"b": 75,  "t": 6,  "A": 8.73, "m": 6.85, "Ix": 46.6,  "ix": 2.31},
    "90x7":   {"b": 90,  "t": 7,  "A": 12.28,"m": 9.64, "Ix": 94.3,  "ix": 2.77},
    "100x8":  {"b": 100, "t": 8,  "A": 15.59,"m": 12.24,"Ix": 147.0, "ix": 3.07},
    "125x10": {"b": 125, "t": 10, "A": 24.33,"m": 19.10,"Ix": 359.0, "ix": 3.84},
}

# Structural and machine-building steels (GOST 27772-2015 / GOST 380 / GOST 1050 / GOST 4543):
_STEEL_GOST: dict[str, dict[str, float]] = {
    "Ст3":   {"Ry": 230, "Ru": 370, "sigma_T": 245, "sigma_B": 370, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С235":  {"Ry": 230, "Ru": 360, "sigma_T": 235, "sigma_B": 360, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С245":  {"Ry": 240, "Ru": 370, "sigma_T": 245, "sigma_B": 370, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С255":  {"Ry": 245, "Ru": 380, "sigma_T": 255, "sigma_B": 380, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С345":  {"Ry": 325, "Ru": 460, "sigma_T": 345, "sigma_B": 490, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С390":  {"Ry": 380, "Ru": 510, "sigma_T": 390, "sigma_B": 530, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "09Г2С": {"Ry": 325, "Ru": 470, "sigma_T": 345, "sigma_B": 490, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "20":    {"Ry": 245, "Ru": 410, "sigma_T": 245, "sigma_B": 410, "E": 206, "G": 80, "rho": 7850, "nu": 0.30},
    "35":    {"Ry": 315, "Ru": 530, "sigma_T": 315, "sigma_B": 530, "E": 206, "G": 80, "rho": 7850, "nu": 0.30},
    "45":    {"Ry": 355, "Ru": 600, "sigma_T": 355, "sigma_B": 600, "E": 210, "G": 81, "rho": 7850, "nu": 0.30},
    "40Х":   {"Ry": 785, "Ru": 980, "sigma_T": 785, "sigma_B": 980, "E": 212, "G": 81, "rho": 7850, "nu": 0.30},
}

# Latin aliases for steel grades
_STEEL_ALIASES: dict[str, str] = {
    "st3": "Ст3", "ct3": "Ст3", "ст3": "Ст3",
    "c235": "С235", "s235": "С235", "с235": "С235",
    "c245": "С245", "s245": "С245", "с245": "С245",
    "c255": "С255", "s255": "С255", "с255": "С255",
    "c345": "С345", "s345": "С345", "с345": "С345",
    "c390": "С390", "s390": "С390", "с390": "С390",
    "09g2s": "09Г2С", "09г2с": "09Г2С",
    "20": "20", "35": "35", "45": "45",
    "40x": "40Х", "40kh": "40Х", "40х": "40Х",
}

_PROP_UNITS: dict[str, str] = {
    "h": "mm",
    "b": "mm",
    "s": "mm",
    "t": "mm",
    "A": "cm**2",
    "m": "kg / m",
    "Ix": "cm**4",
    "Wx": "cm**3",
    "ix": "cm",
    "Iy": "cm**4",
    "Wy": "cm**3",
    "iy": "cm",
    "Ry": "MPa",
    "Ru": "MPa",
    "sigma_T": "MPa",
    "sigma_B": "MPa",
    "E": "GPa",
    "G": "GPa",
    "rho": "kg / m**3",
    "nu": "",
}


def _norm_profile_key(profile: Any) -> str:
    if isinstance(profile, pint.Quantity):
        profile = profile.magnitude
    if isinstance(profile, float) and profile.is_integer():
        return str(int(profile))
    s = str(profile).strip().replace("×", "x").replace("х", "x").replace("Х", "x").replace(" ", "")
    return s


def _lookup_prop(table: dict[str, dict[str, float]], key: str, prop: str, catalog_name: str) -> Any:
    if key not in table:
        avail = ", ".join(table.keys())
        raise KeyError(f"{catalog_name}: profile '{key}' not found. Available: {avail}")
    row = table[key]
    prop_key = prop.strip()
    # Case-insensitive property match
    matched = None
    for k in row:
        if k.lower() == prop_key.lower():
            matched = k
            break
    if matched is None:
        raise KeyError(f"{catalog_name}['{key}']: unknown property '{prop}'. Available: {', '.join(row.keys())}")
    val = row[matched]
    u = _PROP_UNITS.get(matched, "")
    return get_ureg().Quantity(val, u) if u else float(val)


def _pick_by_wx(table: dict[str, dict[str, float]], w_req: Any, catalog_name: str) -> float:
    """Pick the smallest standard profile whose Wx >= w_req (unit-aware, returns numeric profile No)."""
    if isinstance(w_req, pint.Quantity):
        w_cm3 = float(w_req.to("cm**3").magnitude)
    else:
        w_cm3 = float(w_req)
    for key, row in table.items():
        if row["Wx"] >= w_cm3:
            return float(key)
    raise ValueError(f"{catalog_name}: required Wx={w_cm3:.1f} cm^3 exceeds largest standard profile")


def make_gost_builtins() -> dict[str, Any]:
    """Return GOST catalog functions ready to inject into the OpenMath engine."""

    def gost_ibeam(profile: Any, prop: str = "Wx") -> Any:
        return _lookup_prop(_IBEAM_GOST_8239, _norm_profile_key(profile), str(prop), "GOST 8239-89 I-beam")

    def gost_pick_ibeam(w_req: Any) -> float:
        return _pick_by_wx(_IBEAM_GOST_8239, w_req, "GOST 8239-89 I-beam")

    def gost_channel(profile: Any, prop: str = "Wx") -> Any:
        return _lookup_prop(_CHANNEL_GOST_8240, _norm_profile_key(profile), str(prop), "GOST 8240-97 Channel")

    def gost_pick_channel(w_req: Any) -> float:
        return _pick_by_wx(_CHANNEL_GOST_8240, w_req, "GOST 8240-97 Channel")

    def gost_angle(profile: Any, prop: str = "A") -> Any:
        return _lookup_prop(_ANGLE_GOST_8509, _norm_profile_key(profile), str(prop), "GOST 8509-93 Angle")

    def gost_steel(grade: Any, prop: str = "Ry") -> Any:
        raw = str(grade).strip()
        if isinstance(grade, float) and grade.is_integer():
            raw = str(int(grade))
        canonical = _STEEL_ALIASES.get(raw.lower(), raw)
        return _lookup_prop(_STEEL_GOST, canonical, str(prop), "GOST Steel")

    def gost_list(kind: str = "ibeam") -> list[str]:
        k = str(kind).strip().lower()
        if k in ("ibeam", "двутавр"):
            return list(_IBEAM_GOST_8239.keys())
        if k in ("channel", "швеллер"):
            return list(_CHANNEL_GOST_8240.keys())
        if k in ("angle", "уголок"):
            return list(_ANGLE_GOST_8509.keys())
        if k in ("steel", "сталь"):
            return list(_STEEL_GOST.keys())
        raise ValueError(f"Unknown GOST catalog '{kind}'. Use ibeam, channel, angle, or steel.")

    return {
        "gost_ibeam": gost_ibeam,
        "gost_pick_ibeam": gost_pick_ibeam,
        "gost_channel": gost_channel,
        "gost_pick_channel": gost_pick_channel,
        "gost_angle": gost_angle,
        "gost_steel": gost_steel,
        "gost_list": gost_list,
        # Russian aliases
        "двутавр": gost_ibeam,
        "подбор_двутавра": gost_pick_ibeam,
        "швеллер": gost_channel,
        "подбор_швеллера": gost_pick_channel,
        "уголок": gost_angle,
        "сталь": gost_steel,
    }

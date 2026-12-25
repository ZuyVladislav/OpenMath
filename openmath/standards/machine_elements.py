"""Machine elements reference library: GOST 8338 bearings, ISO 281 L10h life, GOST 24705 threads, GOST 23360 keys."""

from __future__ import annotations

from typing import Any

import pint

from openmath.units import get_ureg

# GOST 8338-75 (ISO 15 / 6200 & 6300 series) single-row deep groove ball bearings:
# d, D, B [mm]; C, C0 [kN]; n_lim [rpm] (grease); m [kg]
_BEARINGS_GOST_8338: dict[str, dict[str, float]] = {
    "204": {"d": 20, "D": 47,  "B": 14, "C": 12.7, "C0": 6.55, "n_lim": 15000, "m": 0.11},
    "205": {"d": 25, "D": 52,  "B": 15, "C": 14.0, "C0": 7.80, "n_lim": 12000, "m": 0.13},
    "206": {"d": 30, "D": 62,  "B": 16, "C": 19.5, "C0": 11.2, "n_lim": 10000, "m": 0.20},
    "207": {"d": 35, "D": 72,  "B": 17, "C": 25.5, "C0": 15.3, "n_lim": 9000,  "m": 0.29},
    "208": {"d": 40, "D": 80,  "B": 18, "C": 30.7, "C0": 19.0, "n_lim": 8500,  "m": 0.37},
    "209": {"d": 45, "D": 85,  "B": 19, "C": 33.2, "C0": 21.6, "n_lim": 7500,  "m": 0.41},
    "210": {"d": 50, "D": 90,  "B": 20, "C": 35.1, "C0": 23.2, "n_lim": 7000,  "m": 0.46},
    "212": {"d": 60, "D": 110, "B": 22, "C": 52.5, "C0": 36.0, "n_lim": 6000,  "m": 0.78},
    "305": {"d": 25, "D": 62,  "B": 17, "C": 22.5, "C0": 11.6, "n_lim": 11000, "m": 0.23},
    "306": {"d": 30, "D": 72,  "B": 19, "C": 28.1, "C0": 16.0, "n_lim": 9000,  "m": 0.35},
    "307": {"d": 35, "D": 80,  "B": 21, "C": 33.2, "C0": 19.0, "n_lim": 8500,  "m": 0.46},
    "308": {"d": 40, "D": 90,  "B": 23, "C": 41.0, "C0": 24.0, "n_lim": 7500,  "m": 0.63},
    "309": {"d": 45, "D": 100, "B": 25, "C": 52.7, "C0": 31.5, "n_lim": 6700,  "m": 0.83},
    "310": {"d": 50, "D": 110, "B": 27, "C": 61.8, "C0": 38.0, "n_lim": 6000,  "m": 1.07},
    "312": {"d": 60, "D": 130, "B": 31, "C": 81.9, "C0": 52.0, "n_lim": 5000,  "m": 1.70},
}

_BEARING_UNITS: dict[str, str] = {
    "d": "mm",
    "D": "mm",
    "B": "mm",
    "C": "kN",
    "C0": "kN",
    "n_lim": "rpm",
    "m": "kg",
}

# GOST 24705-2004 / ISO 724 metric coarse threads:
# d, P, d2, d1, d3 [mm]; As [mm^2]
_THREADS_GOST_24705: dict[str, dict[str, float]] = {
    "M4":  {"d": 4.0,  "P": 0.70, "d2": 3.545,  "d1": 3.242,  "d3": 3.141,  "As": 8.78},
    "M5":  {"d": 5.0,  "P": 0.80, "d2": 4.480,  "d1": 4.134,  "d3": 4.019,  "As": 14.2},
    "M6":  {"d": 6.0,  "P": 1.00, "d2": 5.350,  "d1": 4.917,  "d3": 4.773,  "As": 20.1},
    "M8":  {"d": 8.0,  "P": 1.25, "d2": 7.188,  "d1": 6.647,  "d3": 6.466,  "As": 36.6},
    "M10": {"d": 10.0, "P": 1.50, "d2": 9.026,  "d1": 8.376,  "d3": 8.160,  "As": 58.0},
    "M12": {"d": 12.0, "P": 1.75, "d2": 10.863, "d1": 10.106, "d3": 9.853,  "As": 84.3},
    "M14": {"d": 14.0, "P": 2.00, "d2": 12.701, "d1": 11.835, "d3": 11.546, "As": 115.0},
    "M16": {"d": 16.0, "P": 2.00, "d2": 14.701, "d1": 13.835, "d3": 13.546, "As": 157.0},
    "M18": {"d": 18.0, "P": 2.50, "d2": 16.376, "d1": 15.294, "d3": 14.933, "As": 192.0},
    "M20": {"d": 20.0, "P": 2.50, "d2": 18.376, "d1": 17.294, "d3": 16.933, "As": 245.0},
    "M22": {"d": 22.0, "P": 2.50, "d2": 20.376, "d1": 19.294, "d3": 18.933, "As": 303.0},
    "M24": {"d": 24.0, "P": 3.00, "d2": 22.051, "d1": 20.752, "d3": 20.319, "As": 353.0},
    "M27": {"d": 27.0, "P": 3.00, "d2": 25.051, "d1": 23.752, "d3": 23.319, "As": 459.0},
    "M30": {"d": 30.0, "P": 3.50, "d2": 27.727, "d1": 26.211, "d3": 25.706, "As": 561.0},
    "M36": {"d": 36.0, "P": 4.00, "d2": 33.402, "d1": 31.670, "d3": 31.093, "As": 817.0},
    "M42": {"d": 42.0, "P": 4.50, "d2": 39.077, "d1": 37.129, "d3": 36.479, "As": 1121.0},
    "M48": {"d": 48.0, "P": 5.00, "d2": 44.752, "d1": 42.587, "d3": 41.866, "As": 1473.0},
}

_THREAD_UNITS: dict[str, str] = {
    "d": "mm",
    "P": "mm",
    "d2": "mm",
    "d1": "mm",
    "d3": "mm",
    "As": "mm**2",
}

# GOST 23360-78 parallel keys: (d_min_excl, d_max_incl, b, h, t1, t2) [mm]
_KEYS_GOST_23360: tuple[tuple[float, float, float, float, float, float], ...] = (
    (6,   8,   2,  2,  1.2, 1.0),
    (8,   10,  3,  3,  1.8, 1.4),
    (10,  12,  4,  4,  2.5, 1.8),
    (12,  17,  5,  5,  3.0, 2.3),
    (17,  22,  6,  6,  3.5, 2.8),
    (22,  30,  8,  7,  4.0, 3.3),
    (30,  38,  10, 8,  5.0, 3.3),
    (38,  44,  12, 8,  5.0, 3.3),
    (44,  50,  14, 9,  5.5, 3.8),
    (50,  58,  16, 10, 6.0, 4.3),
    (58,  65,  18, 11, 7.0, 4.4),
    (65,  75,  20, 12, 7.5, 4.9),
    (75,  85,  22, 14, 9.0, 5.4),
    (85,  95,  25, 14, 9.0, 5.4),
    (95,  110, 28, 16, 10.0, 6.4),
    (110, 130, 32, 18, 11.0, 7.4),
    (130, 150, 36, 20, 12.0, 8.4),
    (150, 170, 40, 22, 13.0, 9.4),
    (170, 200, 45, 25, 15.0, 10.4),
)


def gost_bearing(designation: Any, prop: str = "C") -> Any:
    """Return GOST 8338 / ISO 6200-6300 deep-groove ball bearing parameter with Pint units."""
    if isinstance(designation, pint.Quantity):
        designation = designation.magnitude
    if isinstance(designation, float) and designation.is_integer():
        key = str(int(designation))
    else:
        key = str(designation).strip().upper()
    # Map ISO 6208 -> GOST 208, 6308 -> 308
    if len(key) == 4 and key.startswith("6") and key[1:] in _BEARINGS_GOST_8338:
        key = key[1:]
    if key not in _BEARINGS_GOST_8338:
        raise KeyError(
            f"GOST 8338 bearing '{designation}' not found. Available: {', '.join(_BEARINGS_GOST_8338.keys())} (or ISO 62xx/63xx)"
        )
    row = _BEARINGS_GOST_8338[key]
    prop_s = str(prop).strip()
    if prop_s in row:
        matched = prop_s
    else:
        matched = next((k for k in row if k.lower() == prop_s.lower()), None)
    if matched is None:
        raise KeyError(f"Bearing '{key}': unknown property '{prop}'. Available: {', '.join(row.keys())}")
    return get_ureg().Quantity(row[matched], _BEARING_UNITS[matched])


def bearing_life_l10h(C: Any, P: Any, rpm: Any, p: Any = 3.0) -> pint.Quantity:
    """Compute basic rating bearing life L10h [hour] per ISO 281 / GOST 18855.

    Formula: L10h = (10^6 / (60 * n_rpm)) * (C / P)^p
    Supports Pint units for C, P (e.g. kN / N) and rpm (e.g. rpm, rad/s, or numeric rev/min).
    """
    ureg = get_ureg()
    if isinstance(C, pint.Quantity) and isinstance(P, pint.Quantity):
        ratio = float((C / P).to_base_units().magnitude)
    elif isinstance(C, pint.Quantity):
        ratio = float(C.to("kN").magnitude) / float(P)
    elif isinstance(P, pint.Quantity):
        ratio = float(C) / float(P.to("kN").magnitude)
    else:
        ratio = float(C) / float(P)

    if ratio <= 0:
        raise ValueError("Bearing load ratio C/P must be positive")

    if isinstance(rpm, pint.Quantity):
        u_str = str(rpm.units).lower()
        if "rad" in u_str:
            n_rpm = float(rpm.to("rad/s").magnitude) * 60.0 / (2.0 * 3.141592653589793)
        elif "turn" in u_str or "rev" in u_str or "rpm" in u_str:
            n_rpm = float(rpm.to("rpm").magnitude)
        else:
            # Plain frequency (e.g. Hz = 1/s) -> rev/min
            n_rpm = float(rpm.to("1/s").magnitude) * 60.0
    else:
        n_rpm = float(rpm)
    if n_rpm <= 0:
        raise ValueError("Bearing rotational speed must be positive")

    exp_p = float(p.magnitude if isinstance(p, pint.Quantity) else p)
    l10h = (1e6 / (60.0 * n_rpm)) * (ratio ** exp_p)
    return ureg.Quantity(l10h, "hour")


def gost_thread(size: Any, prop: str = "P") -> pint.Quantity:
    """Return GOST 24705-2004 / ISO 724 metric coarse thread geometry with Pint units."""
    raw = str(size).strip().upper().replace("М", "M")
    if isinstance(size, float) and size.is_integer():
        raw = f"M{int(size)}"
    elif not raw.startswith("M"):
        raw = f"M{raw}"
    if raw not in _THREADS_GOST_24705:
        raise KeyError(
            f"GOST 24705 thread '{size}' not found. Available: {', '.join(_THREADS_GOST_24705.keys())}"
        )
    row = _THREADS_GOST_24705[raw]
    matched = next((k for k in row if k.lower() == str(prop).strip().lower()), None)
    if matched is None:
        raise KeyError(f"Thread '{raw}': unknown property '{prop}'. Available: {', '.join(row.keys())}")
    return get_ureg().Quantity(row[matched], _THREAD_UNITS[matched])


def gost_key(d_shaft: Any, prop: str = "b") -> pint.Quantity:
    """Return GOST 23360-78 parallel key dimensions (`b`, `h`, `t1`, `t2`) in mm for shaft diameter `d_shaft`."""
    if isinstance(d_shaft, pint.Quantity):
        d_mm = float(d_shaft.to("mm").magnitude)
    else:
        d_mm = float(d_shaft)

    for d_min, d_max, b, h, t1, t2 in _KEYS_GOST_23360:
        if d_min < d_mm <= d_max or (d_min == 6 and d_mm == 6):
            row = {"b": b, "h": h, "t1": t1, "t2": t2}
            matched = next((k for k in row if k.lower() == str(prop).strip().lower()), None)
            if matched is None:
                raise KeyError(f"GOST 23360 key: unknown property '{prop}'. Available: b, h, t1, t2")
            return get_ureg().Quantity(row[matched], "mm")

    raise ValueError(f"GOST 23360 key: shaft diameter {d_mm:.2f} mm is outside supported range (6..200 mm)")

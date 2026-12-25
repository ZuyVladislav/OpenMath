"""Open thermophysical property correlations for liquid water (0..100 C) and dry air (-40..400 C).

Zero external or GPL dependencies (piecewise-linear interpolation of standard NIST/Vargaftik
reference tables at 101.325 kPa with full Pint physical units).
"""

from __future__ import annotations

from typing import Any

import pint

from openmath.units import get_ureg

# Liquid water at 101.325 kPa: T_C, rho [kg/m^3], cp [J/(kg*K)], k [W/(m*K)], mu [mPa*s], Pr [-]
_WATER_TABLE: tuple[tuple[float, float, float, float, float, float], ...] = (
    (0.0,   999.84, 4217.6, 0.5610, 1.7918, 13.47),
    (10.0,  999.70, 4192.1, 0.5800, 1.3065, 9.44),
    (20.0,  998.21, 4181.8, 0.5984, 1.0016, 7.00),
    (30.0,  995.65, 4178.4, 0.6154, 0.7972, 5.41),
    (40.0,  992.22, 4178.5, 0.6305, 0.6527, 4.33),
    (50.0,  988.04, 4180.6, 0.6435, 0.5465, 3.55),
    (60.0,  983.20, 4184.3, 0.6543, 0.4660, 2.98),
    (70.0,  977.76, 4189.5, 0.6631, 0.4035, 2.55),
    (80.0,  971.79, 4196.3, 0.6700, 0.3540, 2.22),
    (90.0,  965.31, 4205.0, 0.6753, 0.3142, 1.96),
    (100.0, 958.35, 4215.9, 0.6791, 0.2816, 1.75),
)

# Dry air at 101.325 kPa: T_C, rho [kg/m^3], cp [J/(kg*K)], k [W/(m*K)], mu [1e-5 Pa*s], Pr [-]
_AIR_TABLE: tuple[tuple[float, float, float, float, float, float], ...] = (
    (-40.0, 1.5140, 1005.0, 0.0211, 1.512, 0.720),
    (-20.0, 1.3945, 1005.0, 0.0227, 1.616, 0.716),
    (0.0,   1.2922, 1005.0, 0.0243, 1.716, 0.711),
    (20.0,  1.2041, 1006.0, 0.0259, 1.813, 0.707),
    (40.0,  1.1272, 1007.0, 0.0274, 1.907, 0.703),
    (60.0,  1.0595, 1008.0, 0.0289, 1.999, 0.699),
    (80.0,  0.9994, 1010.0, 0.0304, 2.088, 0.695),
    (100.0, 0.9458, 1012.0, 0.0318, 2.174, 0.692),
    (150.0, 0.8340, 1018.0, 0.0354, 2.382, 0.686),
    (200.0, 0.7459, 1026.0, 0.0389, 2.577, 0.681),
    (250.0, 0.6746, 1035.0, 0.0422, 2.760, 0.678),
    (300.0, 0.6158, 1046.0, 0.0454, 2.934, 0.677),
    (350.0, 0.5664, 1057.0, 0.0485, 3.099, 0.676),
    (400.0, 0.5243, 1069.0, 0.0515, 3.258, 0.677),
)


def _to_celsius(T: Any) -> float:
    """Convert numeric degC, Pint degC, or Pint Kelvin into degrees Celsius."""
    if isinstance(T, pint.Quantity):
        u_str = str(T.units)
        if "kelvin" in u_str.lower() or u_str == "K":
            return float(T.to("K").magnitude) - 273.15
        if "celsius" in u_str.lower() or "degC" in u_str:
            return float(T.to("degC").magnitude)
        return float(T.magnitude)
    return float(T)


def _interp_table(
    table: tuple[tuple[float, float, float, float, float, float], ...],
    t_c: float,
    fluid_name: str,
) -> tuple[float, float, float, float, float]:
    t_min, t_max = table[0][0], table[-1][0]
    if t_c < t_min - 1e-6 or t_c > t_max + 1e-6:
        raise ValueError(f"{fluid_name}: temperature {t_c:.2f} °C outside valid range [{t_min:.0f}, {t_max:.0f}] °C")
    t_clamped = max(t_min, min(t_max, t_c))
    for i in range(len(table) - 1):
        r0, r1 = table[i], table[i + 1]
        if r0[0] <= t_clamped <= r1[0]:
            w = (t_clamped - r0[0]) / (r1[0] - r0[0])
            return (
                r0[1] + w * (r1[1] - r0[1]),
                r0[2] + w * (r1[2] - r0[2]),
                r0[3] + w * (r1[3] - r0[3]),
                r0[4] + w * (r1[4] - r0[4]),
                r0[5] + w * (r1[5] - r0[5]),
            )
    r = table[-1]
    return r[1], r[2], r[3], r[4], r[5]


def _format_fluid_prop(
    rho: float,
    cp: float,
    k: float,
    mu_pa_s: float,
    pr: float,
    prop: str,
    fluid_name: str,
) -> Any:
    ureg = get_ureg()
    p = str(prop).strip().lower()
    if p == "rho":
        return ureg.Quantity(rho, "kg / m**3")
    if p == "cp":
        return ureg.Quantity(cp, "J / (kg * K)")
    if p in ("k", "lambda", "lambda_t"):
        return ureg.Quantity(k, "W / (m * K)")
    if p == "mu":
        return ureg.Quantity(mu_pa_s, "Pa * s")
    if p == "nu":
        return ureg.Quantity(mu_pa_s / rho, "m**2 / s")
    if p == "pr":
        return float(pr)
    raise KeyError(f"{fluid_name}: unknown property '{prop}'. Available: rho, cp, k, mu, nu, Pr")


def water_prop(T: Any, prop: str = "rho") -> Any:
    """Return thermophysical property of liquid water (0..100 °C, 1 atm) with Pint units."""
    t_c = _to_celsius(T)
    rho, cp, k, mu_mpa_s, pr = _interp_table(_WATER_TABLE, t_c, "water_prop")
    return _format_fluid_prop(rho, cp, k, mu_mpa_s * 1e-3, pr, prop, "water_prop")


def air_prop(T: Any, prop: str = "rho") -> Any:
    """Return thermophysical property of dry air (-40..400 °C, 1 atm) with Pint units."""
    t_c = _to_celsius(T)
    rho, cp, k, mu_1e5, pr = _interp_table(_AIR_TABLE, t_c, "air_prop")
    return _format_fluid_prop(rho, cp, k, mu_1e5 * 1e-5, pr, prop, "air_prop")

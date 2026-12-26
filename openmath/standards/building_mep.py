"""Building MEP & civil hydraulics engineering calculations with Pint units.

Provides:
- Interior lighting lumen method (SP 52.13330):
  `lighting_lumen_method(E_req, area, lumen_fixture, util_factor=0.65, maint_factor=0.80, prop='n_fixtures')`
- Water sprinkler fire-protection hydraulics (SP 485.1311500 / SP 10 / NFPA 13):
  `sprinkler_flow_calc(K_factor, P_bar, n_heads=1, duration_min=60, prop='Q_lps')`
- Open-channel gravity flow via Manning-Chezy formula (rectangular & trapezoidal channels):
  `manning_open_channel(width, depth, slope, n_manning=0.013, side_slope=0.0, prop='Q')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

_G0 = 9.80665


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def lighting_lumen_method(
    E_req: Any,
    area: Any,
    lumen_fixture: Any,
    util_factor: Any = 0.65,
    maint_factor: Any = 0.80,
    prop: str = "n_fixtures",
) -> pint.Quantity | int | float:
    """Compute required number of luminaires, actual illuminance, and total luminous flux per SP 52.13330.

    Args:
        E_req: Target maintained illuminance (Pint lux or bare float in lx).
        area: Room working plane area (Pint m^2 or bare float in m^2).
        lumen_fixture: Initial luminous flux of a single luminaire (Pint lumen or bare float in lm).
        util_factor: Coefficient of utilization UF (0 < UF <= 1, default 0.65).
        maint_factor: Maintenance factor MF = 1 / K_z (0 < MF <= 1, default 0.80).
        prop: ``n_fixtures`` (int), ``E_actual`` [lx], ``flux_total`` [lm], or ``flux_required`` [lm].
    """
    e_lx = _to_unit(E_req, "lux") if isinstance(E_req, pint.Quantity) else float(E_req)
    a_m2 = _to_unit(area, "m**2") if isinstance(area, pint.Quantity) else float(area)
    lm_fix = _to_unit(lumen_fixture, "lumen") if isinstance(lumen_fixture, pint.Quantity) else float(lumen_fixture)
    uf = _to_float(util_factor)
    mf = _to_float(maint_factor)

    if e_lx <= 0 or a_m2 <= 0 or lm_fix <= 0 or not (0.0 < uf <= 1.0) or not (0.0 < mf <= 1.0):
        raise ValueError(
            "lighting_lumen_method requires strictly positive E_req, area, lumen_fixture and UF, MF in (0, 1]."
        )

    flux_req = (e_lx * a_m2) / (uf * mf)
    n_fix = max(1, int(math.ceil(flux_req / lm_fix - 1e-12)))
    flux_tot = n_fix * lm_fix
    e_actual = (flux_tot * uf * mf) / a_m2

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("n_fixtures", "n", "count"):
        return n_fix
    if pr in ("e_actual", "e", "illuminance"):
        return ureg.Quantity(round(e_actual, 3), "lux")
    if pr in ("flux_total", "flux"):
        return ureg.Quantity(round(flux_tot, 2), "lumen")
    if pr in ("flux_required", "flux_req"):
        return ureg.Quantity(round(flux_req, 2), "lumen")
    raise KeyError(
        f"Unknown lighting_lumen_method property '{prop}'. "
        "Expected 'n_fixtures', 'E_actual', 'flux_total', or 'flux_required'."
    )


def sprinkler_flow_calc(
    K_factor: Any,
    P_bar: Any,
    n_heads: Any = 1,
    duration_min: Any = 60.0,
    prop: str = "Q_lps",
) -> pint.Quantity | float:
    """Compute fire sprinkler discharge flow rate and fire-water tank volume (SP 485.1311500 / NFPA 13).

    Args:
        K_factor: Metric sprinkler K-factor in L/(min * bar^0.5) (e.g. 80 for standard DN15 head).
        P_bar: Operating nozzle pressure (Pint bar/kPa/MPa/Pa or bare float in bar).
        n_heads: Number of simultaneously operating sprinkler heads (>= 1).
        duration_min: Required fire-fighting duration (Pint min/s/hr or bare float in minutes, default 60).
        prop: ``Q_lps`` [L/s], ``Q_m3h`` [m^3/h], ``Q_lpm`` [L/min], or ``V_tank`` [m^3].
    """
    kf = _to_float(K_factor)
    p_b = _to_unit(P_bar, "bar") if isinstance(P_bar, pint.Quantity) else float(P_bar)
    nh = int(round(_to_float(n_heads)))
    dur_m = _to_unit(duration_min, "minute") if isinstance(duration_min, pint.Quantity) else float(duration_min)

    if kf <= 0 or p_b <= 0 or nh < 1 or dur_m <= 0:
        raise ValueError("sprinkler_flow_calc requires strictly positive K_factor, P_bar, n_heads, and duration_min.")

    q_lpm = nh * kf * math.sqrt(p_b)
    q_lps = q_lpm / 60.0
    q_m3h = q_lpm * 60.0 / 1000.0
    v_tank_m3 = (q_lpm * dur_m) / 1000.0

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("q_lps", "q"):
        return ureg.Quantity(round(q_lps, 5), "L / s")
    if pr in ("q_m3h", "q_h"):
        return ureg.Quantity(round(q_m3h, 4), "m**3 / hour")
    if pr == "q_lpm":
        return ureg.Quantity(round(q_lpm, 4), "L / minute")
    if pr in ("v_tank", "v", "volume"):
        return ureg.Quantity(round(v_tank_m3, 4), "m**3")
    raise KeyError(
        f"Unknown sprinkler_flow_calc property '{prop}'. Expected 'Q_lps', 'Q_m3h', 'Q_lpm', or 'V_tank'."
    )


def manning_open_channel(
    width: Any,
    depth: Any,
    slope: Any,
    n_manning: Any = 0.013,
    side_slope: Any = 0.0,
    prop: str = "Q",
) -> pint.Quantity | float | str:
    """Compute uniform open-channel flow (area, hydraulic radius, velocity, discharge, Froude number, regime).

    Args:
        width: Bottom width b of channel (Pint m/mm/cm or bare float in m).
        depth: Flow depth y (Pint m/mm/cm or bare float in m).
        slope: Longitudinal bed slope S (dimensionless, e.g. 0.001).
        n_manning: Manning roughness coefficient n (default 0.013 for smooth concrete).
        side_slope: Side bank slope m = horizontal / vertical (0 for rectangular channel).
        prop: ``A`` [m^2], ``R_h`` [m], ``v`` [m/s], ``Q`` [m^3/s], ``Fr``, or ``regime``.
    """
    b_m = _to_unit(width, "m") if isinstance(width, pint.Quantity) else float(width)
    y_m = _to_unit(depth, "m") if isinstance(depth, pint.Quantity) else float(depth)
    s_f = _to_float(slope)
    n_f = _to_float(n_manning)
    m_f = _to_float(side_slope)

    if b_m < 0 or y_m <= 0 or s_f <= 0 or n_f <= 0 or m_f < 0 or (b_m == 0 and m_f == 0):
        raise ValueError(
            "manning_open_channel requires depth, slope, n_manning > 0, width >= 0, side_slope >= 0 (not both zero)."
        )

    area_m2 = (b_m + m_f * y_m) * y_m
    wetted_p_m = b_m + 2.0 * y_m * math.sqrt(1.0 + m_f * m_f)
    r_h_m = area_m2 / wetted_p_m
    top_w_m = b_m + 2.0 * m_f * y_m
    d_h_m = area_m2 / top_w_m

    v_ms = (1.0 / n_f) * (r_h_m ** (2.0 / 3.0)) * math.sqrt(s_f)
    q_m3s = area_m2 * v_ms
    fr = v_ms / math.sqrt(_G0 * d_h_m)

    if fr < 0.99:
        regime = "subcritical"
    elif fr <= 1.01:
        regime = "critical"
    else:
        regime = "supercritical"

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("a", "area"):
        return ureg.Quantity(round(area_m2, 5), "m**2")
    if pr in ("r_h", "rh", "hydraulic_radius"):
        return ureg.Quantity(round(r_h_m, 5), "m")
    if pr in ("v", "vel", "velocity"):
        return ureg.Quantity(round(v_ms, 5), "m / s")
    if pr in ("q", "flow", "discharge"):
        return ureg.Quantity(round(q_m3s, 5), "m**3 / s")
    if pr in ("fr", "froude"):
        return round(fr, 5)
    if pr in ("regime", "flow_regime"):
        return regime
    raise KeyError(
        f"Unknown manning_open_channel property '{prop}'. Expected 'A', 'R_h', 'v', 'Q', 'Fr', or 'regime'."
    )

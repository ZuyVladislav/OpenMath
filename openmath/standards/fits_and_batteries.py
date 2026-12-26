"""ISO 286 / GOST 25346 tolerances & fits and traction battery pack engineering with Pint units.

Provides:
- ISO 286-2 / GOST 25346-2013 limits and fits (1..500 mm, holes H6/H7/H8/H9/H11 & shafts e8..s6):
  `iso286_fit(nominal_mm, hole_zone='H7', shaft_zone='g6', prop='summary')`
- Series-parallel battery pack electrical, gravimetric & thermal sizing:
  `battery_pack_design(V_cell, Ah_cell, n_series, n_parallel, C_rate=1.0, mass_cell_g=48, R_int_mOhm=20, prop='E_kWh')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import re
from typing import Any

import pint

from openmath.units import get_ureg

# ISO 286-1:2010 / GOST 25346-2013 primary nominal diameter upper bounds [mm] (13 steps: >0..500 mm)
_ISO286_MAIN_UPPERS: tuple[float, ...] = (
    3.0, 6.0, 10.0, 18.0, 30.0, 50.0, 80.0, 120.0, 180.0, 250.0, 315.0, 400.0, 500.0
)

# Standard tolerance grades IT6, IT7, IT8, IT9, IT11 [um]
_ISO286_IT_UM: dict[int, tuple[float, ...]] = {
    6:  (6.0,  8.0,  9.0,  11.0, 13.0, 16.0, 19.0, 22.0, 25.0,  29.0,  32.0,  36.0,  40.0),
    7:  (10.0, 12.0, 15.0, 18.0, 21.0, 25.0, 30.0, 35.0, 40.0,  46.0,  52.0,  57.0,  63.0),
    8:  (14.0, 18.0, 22.0, 27.0, 33.0, 39.0, 46.0, 54.0, 63.0,  72.0,  81.0,  89.0,  97.0),
    9:  (25.0, 30.0, 36.0, 43.0, 52.0, 62.0, 74.0, 87.0, 100.0, 115.0, 130.0, 140.0, 155.0),
    11: (60.0, 75.0, 90.0, 110.0, 130.0, 160.0, 190.0, 220.0, 250.0, 290.0, 320.0, 360.0, 400.0),
}

# Upper fundamental deviation es [um] (<= 0) for clearance shafts e, f, g, h across the 13 main steps
_SHAFT_ES_UM: dict[str, tuple[float, ...]] = {
    "e": (-14.0, -20.0, -25.0, -32.0, -40.0, -50.0, -60.0, -72.0, -85.0, -100.0, -110.0, -125.0, -135.0),
    "f": (-6.0,  -10.0, -13.0, -16.0, -20.0, -25.0, -30.0, -36.0, -43.0, -50.0,  -56.0,  -62.0,  -68.0),
    "g": (-2.0,  -4.0,  -5.0,  -6.0,  -7.0,  -9.0,  -10.0, -12.0, -14.0, -15.0,  -17.0,  -18.0,  -20.0),
    "h": (0.0,   0.0,   0.0,   0.0,   0.0,   0.0,   0.0,   0.0,   0.0,   0.0,    0.0,    0.0,    0.0),
}

# Lower fundamental deviation ei [um] (>= 0) for transition/interference shafts k, m, n, p across 13 main steps
_SHAFT_EI_MAIN_UM: dict[str, tuple[float, ...]] = {
    "k": (0.0, 1.0,  1.0,  1.0,  2.0,  2.0,  2.0,  3.0,  3.0,  4.0,  4.0,  4.0,  5.0),
    "m": (2.0, 4.0,  6.0,  7.0,  8.0,  9.0,  11.0, 13.0, 15.0, 17.0, 20.0, 21.0, 23.0),
    "n": (4.0, 8.0,  10.0, 12.0, 15.0, 17.0, 20.0, 23.0, 27.0, 31.0, 34.0, 37.0, 40.0),
    "p": (6.0, 12.0, 15.0, 18.0, 22.0, 26.0, 32.0, 37.0, 43.0, 50.0, 56.0, 62.0, 68.0),
}

# Sub-step upper bounds [mm] for r, s interference shafts per ISO 286-2 Table 2
_ISO286_SUB_UPPERS: tuple[float, ...] = (
    3.0, 6.0, 10.0, 18.0, 30.0, 50.0, 65.0, 80.0, 100.0, 120.0,
    140.0, 160.0, 180.0, 200.0, 225.0, 250.0, 280.0, 315.0, 355.0, 400.0, 450.0, 500.0,
)
_SHAFT_EI_SUB_UM: dict[str, tuple[float, ...]] = {
    "r": (10.0, 15.0, 19.0, 23.0, 28.0, 34.0, 41.0, 43.0, 51.0, 54.0, 63.0, 65.0, 68.0, 77.0, 80.0, 84.0, 94.0, 98.0, 108.0, 114.0, 126.0, 132.0),
    "s": (14.0, 19.0, 23.0, 28.0, 35.0, 43.0, 53.0, 59.0, 71.0, 79.0, 92.0, 100.0, 108.0, 122.0, 130.0, 140.0, 158.0, 170.0, 190.0, 208.0, 232.0, 252.0),
}


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def _step_index(nominal_mm: float, uppers: tuple[float, ...]) -> int:
    if nominal_mm <= 0.0 or nominal_mm > uppers[-1]:
        raise ValueError(f"ISO 286 nominal diameter must be in (0, {uppers[-1]}] mm, got {nominal_mm}.")
    for idx, hi in enumerate(uppers):
        if nominal_mm <= hi:
            return idx
    return len(uppers) - 1


def _parse_zone(zone: str, expected_upper: bool) -> tuple[str, int]:
    raw = str(zone).strip()
    m = re.fullmatch(r"([A-Za-z]+)(\d+)", raw)
    if not m:
        raise ValueError(f"Invalid ISO 286 tolerance zone '{zone}'. Example: 'H7' or 'g6'.")
    letters, grade_s = m.group(1), m.group(2)
    grade = int(grade_s)
    if grade not in _ISO286_IT_UM:
        raise KeyError(f"Unsupported IT grade '{grade}' in zone '{zone}'. Supported IT grades: 6, 7, 8, 9, 11.")
    if expected_upper:
        letters = letters.upper()
    else:
        letters = letters.lower()
    return letters, grade


def _hole_deviations_um(nominal_mm: float, hole_zone: str) -> tuple[float, float]:
    letter, grade = _parse_zone(hole_zone, expected_upper=True)
    idx = _step_index(nominal_mm, _ISO286_MAIN_UPPERS)
    it_val = _ISO286_IT_UM[grade][idx]
    if letter == "H":
        return it_val, 0.0
    if letter == "JS":
        return it_val / 2.0, -it_val / 2.0
    raise KeyError(f"Unsupported ISO 286 hole zone '{hole_zone}'. Supported: H6, H7, H8, H9, H11, JS6..JS9.")


def _shaft_deviations_um(nominal_mm: float, shaft_zone: str) -> tuple[float, float]:
    letter, grade = _parse_zone(shaft_zone, expected_upper=False)
    idx = _step_index(nominal_mm, _ISO286_MAIN_UPPERS)
    it_val = _ISO286_IT_UM[grade][idx]
    if letter in _SHAFT_ES_UM:
        es = _SHAFT_ES_UM[letter][idx]
        return es, es - it_val
    if letter == "js":
        return it_val / 2.0, -it_val / 2.0
    if letter in _SHAFT_EI_MAIN_UM:
        ei = _SHAFT_EI_MAIN_UM[letter][idx]
        return ei + it_val, ei
    if letter in _SHAFT_EI_SUB_UM:
        sub_idx = _step_index(nominal_mm, _ISO286_SUB_UPPERS)
        ei = _SHAFT_EI_SUB_UM[letter][sub_idx]
        return ei + it_val, ei
    raise KeyError(
        f"Unsupported ISO 286 shaft zone '{shaft_zone}'. "
        "Supported letters: e, f, g, h, js, k, m, n, p, r, s."
    )


def iso286_fit(
    nominal_mm: Any,
    hole_zone: str = "H7",
    shaft_zone: str = "g6",
    prop: str = "summary",
) -> pint.Quantity | str:
    """Compute ISO 286 / GOST 25346 hole/shaft limit deviations, clearances/interferences, and fit type.

    Args:
        nominal_mm: Nominal diameter in 1..500 mm (Pint mm/m or bare float in mm).
        hole_zone: Hole tolerance zone (e.g. ``H6``, ``H7``, ``H8``, ``H9``, ``H11``).
        shaft_zone: Shaft tolerance zone (e.g. ``e8``, ``f7``, ``g6``, ``h6``, ``h7``, ``js6``, ``k6``, ``m6``, ``n6``, ``p6``, ``r6``, ``s6``).
        prop: ``ES``, ``EI``, ``es``, ``ei``, ``S_max``, ``S_min``, ``N_max``, ``N_min`` [um], ``fit_type``, or ``summary``.
    """
    d_mm = _to_unit(nominal_mm, "mm") if isinstance(nominal_mm, pint.Quantity) else float(nominal_mm)
    es_h, ei_h = _hole_deviations_um(d_mm, hole_zone)
    es_s, ei_s = _shaft_deviations_um(d_mm, shaft_zone)

    s_max = es_h - ei_s
    s_min = ei_h - es_s
    n_max = es_s - ei_h
    n_min = ei_s - es_h

    if s_min >= 0.0:
        fit_type = "clearance"
    elif n_min >= 0.0:
        fit_type = "interference"
    else:
        fit_type = "transition"

    ureg = get_ureg()
    raw_p = str(prop).strip()
    if raw_p == "ES":
        return ureg.Quantity(round(es_h, 3), "um")
    if raw_p == "EI":
        return ureg.Quantity(round(ei_h, 3), "um")
    if raw_p == "es":
        return ureg.Quantity(round(es_s, 3), "um")
    if raw_p == "ei":
        return ureg.Quantity(round(ei_s, 3), "um")

    pr = raw_p.lower()
    if pr == "s_max":
        return ureg.Quantity(round(s_max, 3), "um")
    if pr == "s_min":
        return ureg.Quantity(round(s_min, 3), "um")
    if pr == "n_max":
        return ureg.Quantity(round(n_max, 3), "um")
    if pr == "n_min":
        return ureg.Quantity(round(n_min, 3), "um")
    if pr in ("fit_type", "type"):
        return fit_type
    if pr == "summary":
        return (
            f"Ø{d_mm:g} {hole_zone}({es_h:+g}/{ei_h:+g}) / {shaft_zone}({es_s:+g}/{ei_s:+g}) "
            f"[{fit_type}]: S_max={s_max:+g} um, S_min={s_min:+g} um"
        )
    raise KeyError(
        f"Unknown iso286_fit property '{prop}'. "
        "Expected 'ES', 'EI', 'es', 'ei', 'S_max', 'S_min', 'N_max', 'N_min', 'fit_type', or 'summary'."
    )


def battery_pack_design(
    V_cell: Any,
    Ah_cell: Any,
    n_series: Any,
    n_parallel: Any,
    C_rate: Any = 1.0,
    mass_cell_g: Any = 48.0,
    R_int_mOhm: Any = 20.0,
    prop: str = "E_kWh",
) -> pint.Quantity | float:
    """Compute series-parallel traction/industrial battery pack electrical, gravimetric & thermal parameters.

    Args:
        V_cell: Nominal single-cell voltage (Pint V or bare float in V).
        Ah_cell: Single-cell capacity (Pint A*hr or bare float in Ah).
        n_series: Number of cells in series (Ns >= 1).
        n_parallel: Number of parallel strings (Np >= 1).
        C_rate: Discharge rate in C (e.g. 1.0, 2.0).
        mass_cell_g: Single-cell mass (Pint g/kg or bare float in g, default 48 g).
        R_int_mOhm: Single-cell internal DC resistance (Pint mohm/ohm or bare float in mOhm, default 20 mOhm).
        prop: ``V_pack`` [V], ``E_kWh`` [kWh], ``I_load`` [A], ``P_load`` [kW], ``m_pack`` [kg],
            ``E_spec`` [Wh/kg], ``P_heat`` [W], ``dV_load`` [V], or ``R_pack`` [mohm].
    """
    v_c = _to_unit(V_cell, "V") if isinstance(V_cell, pint.Quantity) else float(V_cell)
    ah_c = _to_unit(Ah_cell, "A * hour") if isinstance(Ah_cell, pint.Quantity) else float(Ah_cell)
    ns = int(round(_to_float(n_series)))
    np_ = int(round(_to_float(n_parallel)))
    c_r = _to_float(C_rate)
    m_kg_c = _to_unit(mass_cell_g, "kg") if isinstance(mass_cell_g, pint.Quantity) else float(mass_cell_g) / 1000.0
    r_ohm_c = _to_unit(R_int_mOhm, "ohm") if isinstance(R_int_mOhm, pint.Quantity) else float(R_int_mOhm) / 1000.0

    if v_c <= 0 or ah_c <= 0 or ns < 1 or np_ < 1 or c_r < 0 or m_kg_c <= 0 or r_ohm_c < 0:
        raise ValueError(
            "battery_pack_design requires positive V_cell, Ah_cell, n_series, n_parallel, mass_cell_g and non-negative C_rate, R_int."
        )

    v_pack = ns * v_c
    q_pack_ah = np_ * ah_c
    e_wh = v_pack * q_pack_ah
    e_kwh = e_wh / 1000.0
    i_load = c_r * q_pack_ah
    r_pack_ohm = (ns / np_) * r_ohm_c
    dv_load = i_load * r_pack_ohm
    p_heat_w = (i_load ** 2) * r_pack_ohm
    p_load_kw = max(0.0, (v_pack - dv_load) * i_load) / 1000.0
    m_pack_kg = ns * np_ * m_kg_c
    e_spec_whkg = e_wh / m_pack_kg

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("v_pack", "v"):
        return ureg.Quantity(round(v_pack, 4), "V")
    if pr in ("e_kwh", "e"):
        return ureg.Quantity(round(e_kwh, 5), "kWh")
    if pr in ("i_load", "i"):
        return ureg.Quantity(round(i_load, 4), "A")
    if pr in ("p_load", "p"):
        return ureg.Quantity(round(p_load_kw, 5), "kW")
    if pr in ("m_pack", "m", "mass"):
        return ureg.Quantity(round(m_pack_kg, 4), "kg")
    if pr in ("e_spec", "specific_energy"):
        return ureg.Quantity(round(e_spec_whkg, 3), "Wh / kg")
    if pr in ("p_heat", "heat"):
        return ureg.Quantity(round(p_heat_w, 4), "W")
    if pr in ("dv_load", "dv"):
        return ureg.Quantity(round(dv_load, 4), "V")
    if pr in ("r_pack", "r"):
        return ureg.Quantity(round(r_pack_ohm * 1000.0, 4), "mohm")
    raise KeyError(
        f"Unknown battery_pack_design property '{prop}'. "
        "Expected 'V_pack', 'E_kWh', 'I_load', 'P_load', 'm_pack', 'E_spec', 'P_heat', 'dV_load', or 'R_pack'."
    )

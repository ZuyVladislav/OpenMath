"""Reinforced concrete structures per SP 63.13330.2018 (Russian Federation) with Pint units.

Provides:
- Concrete classes B15..B60 (`Rb`, `Rbn`, `Rbt`, `Rbtn` [MPa], `Eb` [GPa])
- Reinforcement classes A240, A400, A500, B500 (`Rs`, `Rsn`, `Rsc`, `Rsw` [MPa], `Es` [GPa], `xi_R`)
- Longitudinal tensile rebar area for rectangular beams (`sp63_beam_rebar_area`)
- Cracking moment M_crc (`sp63_cracking_moment`)
- Standard rebar diameter picker Ø8..Ø32 (`sp63_pick_rebar`)

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

# SP 63.13330.2018 Tables 6.7, 6.8, 6.11 (heavyweight concrete)
# Rb, Rbn, Rbt, Rbtn [MPa]; Eb [GPa]
_CONCRETE_SP63: dict[str, dict[str, float]] = {
    "B15": {"Rb": 8.5,  "Rbn": 11.0, "Rbt": 0.75, "Rbtn": 1.10, "Eb": 24.0},
    "B20": {"Rb": 11.5, "Rbn": 15.0, "Rbt": 0.90, "Rbtn": 1.35, "Eb": 27.5},
    "B25": {"Rb": 14.5, "Rbn": 18.5, "Rbt": 1.05, "Rbtn": 1.55, "Eb": 30.0},
    "B30": {"Rb": 17.0, "Rbn": 22.0, "Rbt": 1.15, "Rbtn": 1.75, "Eb": 32.5},
    "B35": {"Rb": 19.5, "Rbn": 25.5, "Rbt": 1.30, "Rbtn": 1.95, "Eb": 34.5},
    "B40": {"Rb": 22.0, "Rbn": 29.0, "Rbt": 1.40, "Rbtn": 2.10, "Eb": 36.0},
    "B45": {"Rb": 25.0, "Rbn": 32.0, "Rbt": 1.50, "Rbtn": 2.25, "Eb": 37.0},
    "B50": {"Rb": 27.5, "Rbn": 36.0, "Rbt": 1.60, "Rbtn": 2.45, "Eb": 38.0},
    "B55": {"Rb": 30.0, "Rbn": 39.5, "Rbt": 1.70, "Rbtn": 2.60, "Eb": 39.0},
    "B60": {"Rb": 33.0, "Rbn": 43.0, "Rbt": 1.80, "Rbtn": 2.75, "Eb": 39.5},
}

_CONCRETE_UNITS: dict[str, str] = {
    "Rb": "MPa",
    "Rbn": "MPa",
    "Rbt": "MPa",
    "Rbtn": "MPa",
    "Eb": "GPa",
}

# SP 63.13330.2018 Tables 6.13, 6.14 (reinforcement steel)
# Rs, Rsn, Rsc, Rsw [MPa]; Es [GPa]; xi_R (dimensionless, eps_b2 = 0.0035)
_REBAR_SP63: dict[str, dict[str, float]] = {
    "A240": {"Rs": 210.0, "Rsn": 240.0, "Rsc": 210.0, "Rsw": 170.0, "Es": 200.0, "xi_R": 0.612},
    "A400": {"Rs": 350.0, "Rsn": 400.0, "Rsc": 350.0, "Rsw": 280.0, "Es": 200.0, "xi_R": 0.531},
    "A500": {"Rs": 435.0, "Rsn": 500.0, "Rsc": 400.0, "Rsw": 300.0, "Es": 200.0, "xi_R": 0.493},
    "B500": {"Rs": 415.0, "Rsn": 500.0, "Rsc": 360.0, "Rsw": 300.0, "Es": 200.0, "xi_R": 0.502},
}

_REBAR_UNITS: dict[str, str] = {
    "Rs": "MPa",
    "Rsn": "MPa",
    "Rsc": "MPa",
    "Rsw": "MPa",
    "Es": "GPa",
    "xi_R": "",
}

# Standard longitudinal rebar diameters [mm] per GOST 34028-2016
_REBAR_DIAMETERS_MM: tuple[int, ...] = (8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32)


def _norm_concrete(grade: Any) -> str:
    raw = str(grade).strip().upper().replace(" ", "")
    raw = raw.replace("В", "B")  # Cyrillic В -> Latin B
    if raw not in _CONCRETE_SP63:
        raise KeyError(
            f"SP 63.13330 concrete class '{grade}' not found. Available: {', '.join(_CONCRETE_SP63.keys())}."
        )
    return raw


def _norm_rebar(grade: Any) -> str:
    raw = str(grade).strip().upper().replace(" ", "")
    raw = raw.replace("А", "A").replace("В", "B").replace("С", "C")
    if raw in ("A500C", "A500S"):
        raw = "A500"
    if raw in ("B500C", "B500S"):
        raw = "B500"
    if raw not in _REBAR_SP63:
        raise KeyError(
            f"SP 63.13330 rebar class '{grade}' not found. Available: {', '.join(_REBAR_SP63.keys())}."
        )
    return raw


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def sp63_concrete(grade: Any, prop: str = "Rb") -> pint.Quantity:
    """Return SP 63.13330.2018 concrete class property (B15..B60) with Pint units."""
    key = _norm_concrete(grade)
    row = _CONCRETE_SP63[key]
    p_s = str(prop).strip()
    if p_s in row:
        p_key = p_s
    elif p_s.lower() == "e":
        p_key = "Eb"
    else:
        p_key = next((k for k in row if k.lower() == p_s.lower()), None)
        if p_key is None:
            raise KeyError(f"Unknown concrete property '{prop}'. Available: {', '.join(row.keys())}.")
    return get_ureg().Quantity(row[p_key], _CONCRETE_UNITS[p_key])


def sp63_rebar(grade: Any, prop: str = "Rs") -> pint.Quantity | float:
    """Return SP 63.13330.2018 rebar class property (A240/A400/A500/B500) with Pint units."""
    key = _norm_rebar(grade)
    row = _REBAR_SP63[key]
    p_s = str(prop).strip()
    if p_s in row:
        p_key = p_s
    elif p_s.lower() in ("xir", "xi_r"):
        p_key = "xi_R"
    elif p_s.lower() == "e":
        p_key = "Es"
    else:
        p_key = next((k for k in row if k.lower() == p_s.lower()), None)
        if p_key is None:
            raise KeyError(f"Unknown rebar property '{prop}'. Available: {', '.join(row.keys())}.")
    u = _REBAR_UNITS[p_key]
    return get_ureg().Quantity(row[p_key], u) if u else float(row[p_key])


def sp63_beam_rebar_area(
    M: Any,
    b: Any,
    h0: Any,
    concrete: str = "B25",
    rebar: str = "A500",
    gamma_b1: Any = 0.9,
) -> pint.Quantity:
    """Compute required tensile rebar area A_s [cm^2] for a singly reinforced rectangular RC beam (SP 63.13330 §8.1.8).

    Args:
        M: Design bending moment (Pint moment or kN*m if plain float).
        b: Section width (Pint length or m if plain float).
        h0: Effective depth h - a (Pint length or m if plain float).
        concrete: Concrete class B15..B60.
        rebar: Reinforcement class A240/A400/A500/B500.
        gamma_b1: Concrete service factor (default 0.9 for long-term loads).
    """
    m_nm = _to_unit(M, "N*m") if isinstance(M, pint.Quantity) else float(M) * 1e3
    b_m = _to_unit(b, "m") if isinstance(b, pint.Quantity) else float(b)
    h0_m = _to_unit(h0, "m") if isinstance(h0, pint.Quantity) else float(h0)
    gb1 = float(gamma_b1.magnitude) if isinstance(gamma_b1, pint.Quantity) else float(gamma_b1)

    if b_m <= 0 or h0_m <= 0:
        raise ValueError("Section width b and effective depth h0 must be positive.")
    if m_nm < 0:
        raise ValueError("Design bending moment M must be non-negative.")

    c_row = _CONCRETE_SP63[_norm_concrete(concrete)]
    r_row = _REBAR_SP63[_norm_rebar(rebar)]
    rb_pa = c_row["Rb"] * 1e6 * gb1
    rs_pa = r_row["Rs"] * 1e6
    xi_r = r_row["xi_R"]
    alpha_r = xi_r * (1.0 - 0.5 * xi_r)

    alpha_m = m_nm / (rb_pa * b_m * (h0_m ** 2))
    if alpha_m > alpha_r:
        raise ValueError(
            f"Section over-reinforced: alpha_m={alpha_m:.4f} > alpha_R={alpha_r:.4f} "
            f"(increase b/h0, raise concrete class, or add compression steel)."
        )

    xi = 1.0 - math.sqrt(max(0.0, 1.0 - 2.0 * alpha_m))
    as_m2 = (xi * rb_pa * b_m * h0_m) / rs_pa
    # Minimum constructive reinforcement ratio mu_min = 0.1% (SP 63 §10.3.6)
    as_min_m2 = 0.001 * b_m * h0_m
    as_cm2 = max(as_m2, as_min_m2) * 1e4
    return get_ureg().Quantity(as_cm2, "cm**2")


def sp63_cracking_moment(
    b: Any,
    h: Any,
    concrete: str = "B25",
    As: Any = 0.0,
    h0: Any = None,
) -> pint.Quantity:
    """Compute flexural cracking moment M_crc [kN*m] of a rectangular RC beam per SP 63.13330 §8.2.10.

    Uses ``M_crc = R_bt,ser * W_pl``, where ``W_pl = 1.3 * W_red`` and ``W_red = I_red / y_t``.
    """
    b_m = _to_unit(b, "m") if isinstance(b, pint.Quantity) else float(b)
    h_m = _to_unit(h, "m") if isinstance(h, pint.Quantity) else float(h)
    if b_m <= 0 or h_m <= 0:
        raise ValueError("Section dimensions b and h must be positive.")

    c_row = _CONCRETE_SP63[_norm_concrete(concrete)]
    rbt_ser_pa = c_row["Rbtn"] * 1e6
    eb_gpa = c_row["Eb"]

    as_m2 = _to_unit(As, "m**2") if isinstance(As, pint.Quantity) else float(As) * 1e-4
    if as_m2 > 0:
        h0_m = (_to_unit(h0, "m") if isinstance(h0, pint.Quantity) else float(h0)) if h0 is not None else (h_m - 0.04)
        alpha_s = 200.0 / eb_gpa
        a_b = b_m * h_m
        a_red = a_b + alpha_s * as_m2
        # Distance from compressed fiber to centroid of transformed section
        y_c = (a_b * (0.5 * h_m) + alpha_s * as_m2 * h0_m) / a_red
        y_t = h_m - y_c
        i_red = (b_m * (h_m ** 3) / 12.0) + a_b * ((0.5 * h_m - y_c) ** 2) + alpha_s * as_m2 * ((h0_m - y_c) ** 2)
        w_red = i_red / y_t
    else:
        w_red = b_m * (h_m ** 2) / 6.0

    w_pl = 1.3 * w_red
    m_crc_knm = (rbt_ser_pa * w_pl) / 1e3
    return get_ureg().Quantity(m_crc_knm, "kN*m")


def sp63_pick_rebar(As_req: Any, n_bars: Any = 4, prop: str = "d") -> pint.Quantity | float:
    """Pick the smallest standard rebar diameter Ø8..Ø32 [mm] for required area As_req and bar count n_bars.

    Properties:
    - ``d``: chosen bar diameter [mm]
    - ``As``: actual total steel area of n_bars [cm^2]
    - ``As1``: single bar cross-section area [cm^2]
    - ``ratio``: utilization ratio As_req / As_actual (dimensionless)
    """
    as_req_cm2 = _to_unit(As_req, "cm**2") if isinstance(As_req, pint.Quantity) else float(As_req)
    n = int(round(float(n_bars.magnitude) if isinstance(n_bars, pint.Quantity) else float(n_bars)))
    if n <= 0:
        raise ValueError("Number of bars n_bars must be a positive integer.")
    if as_req_cm2 <= 0:
        raise ValueError("Required rebar area As_req must be positive.")

    chosen_d = None
    chosen_as1 = 0.0
    for d in _REBAR_DIAMETERS_MM:
        as1_cm2 = math.pi * (d ** 2) / 400.0
        if n * as1_cm2 >= as_req_cm2 - 1e-9:
            chosen_d = d
            chosen_as1 = as1_cm2
            break

    if chosen_d is None:
        raise ValueError(
            f"Required area {as_req_cm2:.2f} cm^2 exceeds {n}xØ32 ({n * math.pi * 32**2 / 400.0:.2f} cm^2). "
            "Increase n_bars."
        )

    ureg = get_ureg()
    as_tot = n * chosen_as1
    p = str(prop).strip().lower()
    if p in ("d", "diam", "diameter"):
        return ureg.Quantity(float(chosen_d), "mm")
    if p in ("as", "area", "as_fact"):
        return ureg.Quantity(round(as_tot, 4), "cm**2")
    if p in ("as1", "a1"):
        return ureg.Quantity(round(chosen_as1, 4), "cm**2")
    if p in ("ratio", "util"):
        return round(as_req_cm2 / as_tot, 4)
    raise KeyError(f"Unknown sp63_pick_rebar property '{prop}'. Expected 'd', 'As', 'As1', or 'ratio'.")

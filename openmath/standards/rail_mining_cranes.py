"""Heavy machinery: hoisting cranes (GOST 33709 / ISO 4308), Hertz wheel-rail contact, and rail traction (Davis).

Provides:
- Crane hoisting wire rope safety check (ISO 4308-1 / GOST 33709.1):
  `wire_rope_safety_gost(Q_load, n_falls, F_break, regime='M5', pulley_eta=0.98, prop='Z_p')`
- Crane wheel / rail line-contact Hertz stress & half-width:
  `crane_wheel_hertz_contact(F_wheel, D_wheel, b_rail, E=210000, prop='sigma_H')`
- Railway train running resistance & traction power (Davis formula):
  `train_traction_davis(mass_t, V_kmh, grade_permille=0, a_start=0, prop='F_tr')`

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

_G0 = 9.80665

# ISO 4308-1 / GOST 33709.1 minimum wire rope safety factors Z_p_min by hoist duty class M1..M8
_ROPE_ZP_MIN: dict[str, float] = {
    "M1": 3.15,
    "M2": 3.35,
    "M3": 3.55,
    "M4": 4.00,
    "M5": 4.50,
    "M6": 5.60,
    "M7": 7.10,
    "M8": 9.00,
}


def _to_unit(val: Any, unit: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(val)


def _to_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to_base_units().magnitude)
    return float(val)


def wire_rope_safety_gost(
    Q_load: Any,
    n_falls: Any,
    F_break: Any,
    regime: str = "M5",
    pulley_eta: Any = 0.98,
    prop: str = "Z_p",
) -> pint.Quantity | float | bool:
    """Check crane wire rope maximum line pull and safety factor Z_p per GOST 33709.1 / ISO 4308-1.

    Args:
        Q_load: Suspended hoist weight (Pint kN/N/tf or bare float in kN).
        n_falls: Number of load-bearing rope falls in reeving (>= 1).
        F_break: Minimum breaking force of wire rope (Pint kN/N or bare float in kN).
        regime: ISO/GOST hoist duty group ('M1'..'M8', default 'M5').
        pulley_eta: Overall sheave/reeving efficiency (0 < eta <= 1, default 0.98).
        prop: ``S_max`` [kN], ``Z_p``, ``Z_p_min``, or ``ok`` (bool).
    """
    q_kn = _to_unit(Q_load, "kN") if isinstance(Q_load, pint.Quantity) else float(Q_load)
    nf = int(round(_to_float(n_falls)))
    fb_kn = _to_unit(F_break, "kN") if isinstance(F_break, pint.Quantity) else float(F_break)
    eta = _to_float(pulley_eta)

    reg_key = str(regime).strip().upper().replace("М", "M")
    if reg_key not in _ROPE_ZP_MIN:
        raise KeyError(f"Unknown crane duty regime '{regime}'. Expected one of: {', '.join(_ROPE_ZP_MIN.keys())}.")
    if q_kn <= 0 or nf < 1 or fb_kn <= 0 or not (0.0 < eta <= 1.0):
        raise ValueError("wire_rope_safety_gost requires positive Q_load, n_falls, F_break and 0 < pulley_eta <= 1.")

    s_max_kn = q_kn / (nf * eta)
    zp = fb_kn / s_max_kn
    zp_min = _ROPE_ZP_MIN[reg_key]
    is_ok = bool(zp >= zp_min)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("s_max", "s"):
        return ureg.Quantity(round(s_max_kn, 4), "kN")
    if pr in ("z_p", "zp", "sf"):
        return round(zp, 5)
    if pr in ("z_p_min", "zp_min"):
        return zp_min
    if pr == "ok":
        return is_ok
    raise KeyError(f"Unknown wire_rope_safety_gost property '{prop}'. Expected 'S_max', 'Z_p', 'Z_p_min', or 'ok'.")


def crane_wheel_hertz_contact(
    F_wheel: Any,
    D_wheel: Any,
    b_rail: Any,
    E: Any = 210000.0,
    prop: str = "sigma_H",
) -> pint.Quantity:
    """Compute Hertz line-contact stress sigma_H and contact half-width for a steel crane wheel on rail.

    Args:
        F_wheel: Vertical wheel load (Pint kN/N or bare float in kN).
        D_wheel: Wheel tread diameter (Pint mm/m or bare float in mm).
        b_rail: Effective flat contact width of rail head (Pint mm/m or bare float in mm).
        E: Young's modulus of steel wheel/rail (Pint MPa/GPa or bare float in MPa, default 210000 MPa).
        prop: ``sigma_H`` [MPa] or ``a_contact`` [mm].
    """
    f_n = _to_unit(F_wheel, "N") if isinstance(F_wheel, pint.Quantity) else float(F_wheel) * 1000.0
    d_mm = _to_unit(D_wheel, "mm") if isinstance(D_wheel, pint.Quantity) else float(D_wheel)
    b_mm = _to_unit(b_rail, "mm") if isinstance(b_rail, pint.Quantity) else float(b_rail)
    e_mpa = _to_unit(E, "MPa") if isinstance(E, pint.Quantity) else float(E)

    if f_n <= 0 or d_mm <= 0 or b_mm <= 0 or e_mpa <= 0:
        raise ValueError("crane_wheel_hertz_contact requires strictly positive F_wheel, D_wheel, b_rail, and E.")

    nu = 0.30
    sigma_h_mpa = math.sqrt((f_n * e_mpa) / (math.pi * (1.0 - nu * nu) * b_mm * d_mm))
    a_mm = math.sqrt((2.0 * f_n * (1.0 - nu * nu) * d_mm) / (math.pi * b_mm * e_mpa))

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("sigma_h", "sigma"):
        return ureg.Quantity(round(sigma_h_mpa, 4), "MPa")
    if pr in ("a_contact", "a"):
        return ureg.Quantity(round(a_mm, 5), "mm")
    raise KeyError(f"Unknown crane_wheel_hertz_contact property '{prop}'. Expected 'sigma_H' or 'a_contact'.")


def train_traction_davis(
    mass_t: Any,
    V_kmh: Any,
    grade_permille: Any = 0.0,
    a_start: Any = 0.0,
    prop: str = "F_tr",
) -> pint.Quantity:
    """Compute railway train running resistance, tractive effort, and wheel-rim power via Davis formula.

    Args:
        mass_t: Total train mass (Pint metric_ton/kg or bare float in metric tonnes).
        V_kmh: Train speed (Pint km/hr or m/s, or bare float in km/h).
        grade_permille: Track ruling gradient in permille [‰] (+ uphill, - downhill).
        a_start: Starting/acceleration rate (Pint m/s^2 or bare float in m/s^2, default 0).
        prop: ``W_total`` [kN], ``F_tr`` [kN], or ``P_rim`` [kW].
    """
    m_t = _to_unit(mass_t, "metric_ton") if isinstance(mass_t, pint.Quantity) else float(mass_t)
    v_kmh = _to_unit(V_kmh, "km / hour") if isinstance(V_kmh, pint.Quantity) else float(V_kmh)
    grade = _to_float(grade_permille)
    a_ms2 = _to_unit(a_start, "m / s**2") if isinstance(a_start, pint.Quantity) else float(a_start)

    if m_t <= 0 or v_kmh < 0:
        raise ValueError("train_traction_davis requires mass_t > 0 and V_kmh >= 0.")

    # Specific running resistance w0 [N/kN] (Davis / rail traction standard)
    w0 = 1.5 + 0.015 * v_kmh + 0.0003 * (v_kmh ** 2)
    # W_total [kN]: (N/kN) * (m_t * 1000 kg * g / 1000 N/kN) / 1000 = (w0 + grade) * m_t * g / 1000
    w_tot_kn = (w0 + grade) * m_t * _G0 / 1000.0
    # Inertial acceleration force with 6% rotating-mass factor (1 t * 1 m/s^2 = 1 kN)
    f_acc_kn = 1.06 * m_t * a_ms2
    f_tr_kn = w_tot_kn + f_acc_kn
    p_rim_kw = f_tr_kn * (v_kmh / 3.6)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("w_total", "w"):
        return ureg.Quantity(round(w_tot_kn, 4), "kN")
    if pr in ("f_tr", "f", "traction"):
        return ureg.Quantity(round(f_tr_kn, 4), "kN")
    if pr in ("p_rim", "p", "power"):
        return ureg.Quantity(round(p_rim_kw, 4), "kW")
    raise KeyError(f"Unknown train_traction_davis property '{prop}'. Expected 'W_total', 'F_tr', or 'P_rim'.")

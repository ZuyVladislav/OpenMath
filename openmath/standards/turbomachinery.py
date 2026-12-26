"""Turbomachinery, compressors, pump affinity laws, and Brayton gas turbine cycles with Pint units.

Provides:
- Isentropic/real gas compressor performance:
  `compressor_isentropic(P1, P2, T1, k=1.4, eta_is=0.82, m_dot=1.0, cp=1005, prop='T2')`
- Centrifugal pump / fan affinity laws:
  `affinity_laws_pump(Q1, H1, P1, n1, n2, D1=1.0, D2=1.0, prop='Q2')`
- Pump specific speed and impeller classification:
  `pump_specific_speed(n_rpm, Q, H, prop='n_s')`
- Ideal & real Brayton gas turbine cycle analysis:
  `brayton_cycle_efficiency(pressure_ratio, k=1.4, T1=288, T3=1400, eta_c=0.85, eta_t=0.88, cp=1005, prop='eta_real')`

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


def compressor_isentropic(
    P1: Any,
    P2: Any,
    T1: Any,
    k: Any = 1.4,
    eta_is: Any = 0.82,
    m_dot: Any = 1.0,
    cp: Any = 1005.0,
    prop: str = "T2",
) -> pint.Quantity | float:
    """Compute real gas compressor discharge temperature, specific work, shaft power, and pressure ratio.

    Args:
        P1, P2: Suction and discharge absolute pressures (consistent units or Pint Pa/bar/MPa).
        T1: Suction temperature (Pint K/degC or bare float in K).
        k: Specific heat ratio c_p / c_v (default 1.4 for air).
        eta_is: Isentropic efficiency (0 < eta_is <= 1, default 0.82).
        m_dot: Mass flow rate (Pint kg/s or bare float in kg/s).
        cp: Specific heat at constant pressure (Pint J/(kg*K) or bare float in J/(kg*K)).
        prop: ``T2`` [K], ``T2s`` [K], ``w_spec`` [kJ/kg], ``P_shaft`` [kW], or ``ratio`` (P2/P1).
    """
    p1_pa = _to_unit(P1, "Pa") if isinstance(P1, pint.Quantity) else float(P1)
    p2_pa = _to_unit(P2, "Pa") if isinstance(P2, pint.Quantity) else float(P2)
    t1_k = _to_unit(T1, "K") if isinstance(T1, pint.Quantity) else float(T1)
    k_f = _to_float(k)
    eta = _to_float(eta_is)
    md = _to_unit(m_dot, "kg / s") if isinstance(m_dot, pint.Quantity) else float(m_dot)
    cp_si = _to_unit(cp, "J / (kg * K)") if isinstance(cp, pint.Quantity) else float(cp)

    if p1_pa <= 0 or p2_pa <= 0 or t1_k <= 0 or k_f <= 1.0 or not (0.0 < eta <= 1.0) or md < 0 or cp_si <= 0:
        raise ValueError("Invalid compressor parameters: require P1,P2,T1,cp > 0, k > 1, 0 < eta_is <= 1, m_dot >= 0.")

    ratio = p2_pa / p1_pa
    t2s_k = t1_k * (ratio ** ((k_f - 1.0) / k_f))
    t2_k = t1_k + (t2s_k - t1_k) / eta
    w_spec_kjkg = (cp_si * (t2_k - t1_k)) / 1000.0
    p_shaft_kw = md * w_spec_kjkg

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr == "t2":
        return ureg.Quantity(round(t2_k, 4), "K")
    if pr == "t2s":
        return ureg.Quantity(round(t2s_k, 4), "K")
    if pr in ("w_spec", "w", "work"):
        return ureg.Quantity(round(w_spec_kjkg, 4), "kJ / kg")
    if pr in ("p_shaft", "p", "power"):
        return ureg.Quantity(round(p_shaft_kw, 4), "kW")
    if pr in ("ratio", "pi_c", "pr"):
        return round(ratio, 6)
    raise KeyError(
        f"Unknown compressor_isentropic property '{prop}'. Expected 'T2', 'T2s', 'w_spec', 'P_shaft', or 'ratio'."
    )


def affinity_laws_pump(
    Q1: Any,
    H1: Any,
    P1: Any,
    n1: Any,
    n2: Any,
    D1: Any = 1.0,
    D2: Any = 1.0,
    prop: str = "Q2",
) -> pint.Quantity | float:
    """Scale pump/fan flow Q2, head H2, and shaft power P2 via turbomachinery affinity laws.

    Preserves input Pint units of Q1, H1, and P1 respectively.
    """
    n1_f = _to_unit(n1, "rpm") if isinstance(n1, pint.Quantity) else float(n1)
    n2_f = _to_unit(n2, "rpm") if isinstance(n2, pint.Quantity) else float(n2)
    d1_f = _to_unit(D1, "m") if isinstance(D1, pint.Quantity) else float(D1)
    d2_f = _to_unit(D2, "m") if isinstance(D2, pint.Quantity) else float(D2)

    if n1_f <= 0 or n2_f < 0 or d1_f <= 0 or d2_f <= 0:
        raise ValueError("affinity_laws_pump requires n1 > 0, n2 >= 0, D1 > 0, D2 > 0.")

    nr = n2_f / n1_f
    dr = d2_f / d1_f

    pr = str(prop).strip().lower()
    if pr in ("q2", "q", "flow"):
        return Q1 * nr * (dr ** 3)
    if pr in ("h2", "h", "head"):
        return H1 * (nr ** 2) * (dr ** 2)
    if pr in ("p2", "p", "power"):
        return P1 * (nr ** 3) * (dr ** 5)
    raise KeyError(f"Unknown affinity_laws_pump property '{prop}'. Expected 'Q2', 'H2', or 'P2'.")


def pump_specific_speed(
    n_rpm: Any,
    Q: Any,
    H: Any,
    prop: str = "n_s",
) -> float | str:
    """Compute European/GOST pump specific speed n_s = 3.65 * n * sqrt(Q) / H^(3/4) and impeller class.

    Args:
        n_rpm: Shaft speed (Pint rpm or bare float in rpm).
        Q: Volumetric flow rate (Pint m^3/s, m^3/h, L/s or bare float in m^3/s).
        H: Total dynamic head (Pint m or bare float in m).
        prop: ``n_s`` (dimensionless specific speed) or ``impeller_type`` (classification string).
    """
    n_f = _to_unit(n_rpm, "rpm") if isinstance(n_rpm, pint.Quantity) else float(n_rpm)
    q_m3s = _to_unit(Q, "m**3 / s") if isinstance(Q, pint.Quantity) else float(Q)
    h_m = _to_unit(H, "m") if isinstance(H, pint.Quantity) else float(H)

    if n_f <= 0 or q_m3s <= 0 or h_m <= 0:
        raise ValueError("pump_specific_speed requires strictly positive n_rpm, Q, and H.")

    ns = 3.65 * n_f * math.sqrt(q_m3s) / (h_m ** 0.75)

    if ns < 80.0:
        imp = "radial_low"
    elif ns < 150.0:
        imp = "radial_normal"
    elif ns < 300.0:
        imp = "radial_high"
    elif ns < 600.0:
        imp = "mixed_flow"
    else:
        imp = "axial"

    pr = str(prop).strip().lower()
    if pr in ("n_s", "ns"):
        return round(ns, 3)
    if pr in ("impeller_type", "type", "impeller"):
        return imp
    raise KeyError(f"Unknown pump_specific_speed property '{prop}'. Expected 'n_s' or 'impeller_type'.")


def brayton_cycle_efficiency(
    pressure_ratio: Any,
    k: Any = 1.4,
    T1: Any = 288.0,
    T3: Any = 1400.0,
    eta_c: Any = 0.85,
    eta_t: Any = 0.88,
    cp: Any = 1005.0,
    prop: str = "eta_real",
) -> pint.Quantity | float:
    """Compute ideal and real Brayton gas-turbine cycle efficiency, net work, and back-work ratio.

    Args:
        pressure_ratio: Compressor pressure ratio r_p = P2 / P1 (> 1).
        k: Specific heat ratio (default 1.4).
        T1: Compressor inlet temperature (Pint K/degC or bare K, default 288 K).
        T3: Turbine inlet temperature TIT (Pint K/degC or bare K, default 1400 K).
        eta_c, eta_t: Compressor and turbine isentropic efficiencies (0..1].
        cp: Specific heat at constant pressure [J/(kg*K)] (default 1005).
        prop: ``eta_ideal``, ``eta_real``, ``w_net`` [kJ/kg], or ``back_work_ratio``.
    """
    rp = _to_float(pressure_ratio)
    k_f = _to_float(k)
    t1_k = _to_unit(T1, "K") if isinstance(T1, pint.Quantity) else float(T1)
    t3_k = _to_unit(T3, "K") if isinstance(T3, pint.Quantity) else float(T3)
    ec = _to_float(eta_c)
    et = _to_float(eta_t)
    cp_si = _to_unit(cp, "J / (kg * K)") if isinstance(cp, pint.Quantity) else float(cp)

    if rp <= 1.0 or k_f <= 1.0 or t1_k <= 0 or t3_k <= t1_k or not (0.0 < ec <= 1.0) or not (0.0 < et <= 1.0):
        raise ValueError("Invalid Brayton parameters: require pressure_ratio > 1, k > 1, T3 > T1 > 0, efficiencies in (0, 1].")

    exp_k = (k_f - 1.0) / k_f
    eta_ideal = 1.0 - (rp ** (-exp_k))

    t2s = t1_k * (rp ** exp_k)
    t2 = t1_k + (t2s - t1_k) / ec
    t4s = t3_k * (rp ** (-exp_k))
    t4 = t3_k - et * (t3_k - t4s)

    wc_kjkg = cp_si * (t2 - t1_k) / 1000.0
    wt_kjkg = cp_si * (t3_k - t4) / 1000.0
    wnet_kjkg = wt_kjkg - wc_kjkg
    qin_kjkg = cp_si * (t3_k - t2) / 1000.0
    if qin_kjkg <= 0:
        raise ValueError("Compressor outlet temperature T2 >= turbine inlet T3; increase T3 or lower pressure_ratio.")

    eta_real = wnet_kjkg / qin_kjkg
    bwr = wc_kjkg / wt_kjkg if wt_kjkg > 0 else 1.0

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("eta_ideal", "ideal"):
        return round(eta_ideal, 5)
    if pr in ("eta_real", "real", "eta"):
        return round(eta_real, 5)
    if pr in ("w_net", "wnet", "work"):
        return ureg.Quantity(round(wnet_kjkg, 4), "kJ / kg")
    if pr in ("back_work_ratio", "bwr"):
        return round(bwr, 5)
    raise KeyError(
        f"Unknown brayton_cycle_efficiency property '{prop}'. "
        "Expected 'eta_ideal', 'eta_real', 'w_net', or 'back_work_ratio'."
    )

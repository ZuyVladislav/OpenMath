"""Electrical power systems: reactive power compensation, 3-phase short-circuit (IEC 60909), and power transformers.

Provides:
- Reactive power factor correction:
  `power_factor_correction(P_kW, cos_phi1, cos_phi2, U_line=400, freq=50, prop='Q_c')`
- Three-phase short-circuit behind transformer (IEC 60909 / GOST R 52735):
  `short_circuit_3ph(S_tr_kVA, U_sec_V, u_k_pct, R_line=0, X_line=0, prop='I_k3')`
- Power transformer losses & efficiency:
  `transformer_losses_efficiency(S_nom_kVA, P_0_kW, P_k_kW, load_factor, cos_phi=0.85, prop='eta_pct')`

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


def power_factor_correction(
    P_kW: Any,
    cos_phi1: Any,
    cos_phi2: Any,
    U_line: Any = 400.0,
    freq: Any = 50.0,
    prop: str = "Q_c",
) -> pint.Quantity:
    """Compute capacitor bank sizing and line current reduction for 3-phase power factor correction.

    Args:
        P_kW: Active load power (Pint kW/W or bare float in kW).
        cos_phi1: Initial power factor (0 < cos_phi1 < 1).
        cos_phi2: Target power factor (cos_phi1 < cos_phi2 <= 1).
        U_line: Line-to-line RMS voltage (Pint V/kV or bare float in V, default 400 V).
        freq: Grid frequency (Pint Hz or bare float in Hz, default 50 Hz).
        prop: ``Q_c`` [kVA / kvar], ``C_delta`` [uF], ``C_star`` [uF], ``I_before`` [A], ``I_after`` [A].
    """
    p_kw = _to_unit(P_kW, "kW") if isinstance(P_kW, pint.Quantity) else float(P_kW)
    c1 = _to_float(cos_phi1)
    c2 = _to_float(cos_phi2)
    u_v = _to_unit(U_line, "V") if isinstance(U_line, pint.Quantity) else float(U_line)
    f_hz = _to_unit(freq, "Hz") if isinstance(freq, pint.Quantity) else float(freq)

    if p_kw <= 0 or u_v <= 0 or f_hz <= 0:
        raise ValueError("power_factor_correction requires P_kW > 0, U_line > 0, and freq > 0.")
    if not (0.0 < c1 < 1.0) or not (0.0 < c2 <= 1.0):
        raise ValueError("Power factors cos_phi1 and cos_phi2 must lie in (0, 1].")
    if c2 < c1:
        raise ValueError("Target power factor cos_phi2 must be >= initial cos_phi1.")

    tan1 = math.tan(math.acos(c1))
    tan2 = math.tan(math.acos(c2))
    qc_kvar = p_kw * (tan1 - tan2)  # kvar (= kVA reactive)
    qc_var = qc_kvar * 1000.0

    omega = 2.0 * math.pi * f_hz
    c_delta_f = qc_var / (3.0 * omega * (u_v ** 2))
    c_star_f = 3.0 * c_delta_f

    p_w = p_kw * 1000.0
    i_before = p_w / (math.sqrt(3.0) * u_v * c1)
    i_after = p_w / (math.sqrt(3.0) * u_v * c2)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("q_c", "qc", "kvar"):
        return ureg.Quantity(round(qc_kvar, 4), "kVA")
    if pr in ("c_delta", "cdelta"):
        return ureg.Quantity(round(c_delta_f * 1e6, 4), "uF")
    if pr in ("c_star", "cstar", "c_y"):
        return ureg.Quantity(round(c_star_f * 1e6, 4), "uF")
    if pr in ("i_before", "i1"):
        return ureg.Quantity(round(i_before, 4), "A")
    if pr in ("i_after", "i2"):
        return ureg.Quantity(round(i_after, 4), "A")
    raise KeyError(
        f"Unknown power_factor_correction property '{prop}'. "
        "Expected Q_c, C_delta, C_star, I_before, or I_after."
    )


def short_circuit_3ph(
    S_tr_kVA: Any,
    U_sec_V: Any = 400.0,
    u_k_pct: Any = 6.0,
    R_line: Any = 0.0,
    X_line: Any = 0.0,
    prop: str = "I_k3",
    c_factor: Any = 1.05,
) -> pint.Quantity:
    """Compute 3-phase short-circuit current behind a step-down transformer (IEC 60909 / GOST R 52735).

    Args:
        S_tr_kVA: Transformer rated apparent power (Pint kVA/MVA or bare float in kVA).
        U_sec_V: Secondary nominal line voltage (Pint V/kV or bare float in V, default 400 V).
        u_k_pct: Transformer short-circuit impedance voltage in % (typically 4..8%).
        R_line: Downstream cable/busbar resistance (Pint ohm/milliohm or bare float in ohm).
        X_line: Downstream cable/busbar reactance (Pint ohm/milliohm or bare float in ohm).
        prop: ``I_k3`` (steady symmetrical 3ph SC current [kA]), ``i_ud`` (peak impulse SC current [kA]),
              or ``Z_total`` (total positive-sequence impedance [milliohm]).
        c_factor: Voltage factor c per IEC 60909 (default 1.05 for LV).
    """
    s_va = _to_unit(S_tr_kVA, "V * A") if isinstance(S_tr_kVA, pint.Quantity) else float(S_tr_kVA) * 1000.0
    u_v = _to_unit(U_sec_V, "V") if isinstance(U_sec_V, pint.Quantity) else float(U_sec_V)
    uk = _to_float(u_k_pct)
    r_l = _to_unit(R_line, "ohm") if isinstance(R_line, pint.Quantity) else float(R_line)
    x_l = _to_unit(X_line, "ohm") if isinstance(X_line, pint.Quantity) else float(X_line)
    c_f = _to_float(c_factor)

    if s_va <= 0 or u_v <= 0 or uk <= 0 or r_l < 0 or x_l < 0 or c_f <= 0:
        raise ValueError("short_circuit_3ph requires S_tr > 0, U_sec > 0, u_k_pct > 0, R_line >= 0, X_line >= 0.")

    z_tr = (uk / 100.0) * (u_v ** 2) / s_va
    # Standard distribution transformer R/Z ratio ~ 0.20 (X/R ~ 4.9)
    r_tr = 0.20 * z_tr
    x_tr = math.sqrt(max(0.0, (z_tr ** 2) - (r_tr ** 2)))

    r_tot = r_tr + r_l
    x_tot = x_tr + x_l
    z_tot = math.hypot(r_tot, x_tot)

    ik3_ka = (c_f * u_v) / (math.sqrt(3.0) * z_tot) / 1000.0
    # IEC 60909 peak factor kappa = 1.02 + 0.98 * exp(-3 * R / X)
    rx_ratio = (r_tot / x_tot) if x_tot > 1e-12 else 10.0
    k_ud = 1.02 + 0.98 * math.exp(-3.0 * rx_ratio)
    i_ud_ka = math.sqrt(2.0) * k_ud * ik3_ka

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("i_k3", "ik3", "ik"):
        return ureg.Quantity(round(ik3_ka, 4), "kA")
    if pr in ("i_ud", "iud", "ip", "peak"):
        return ureg.Quantity(round(i_ud_ka, 4), "kA")
    if pr in ("z_total", "z_tot", "z"):
        return ureg.Quantity(round(z_tot * 1000.0, 4), "milliohm")
    raise KeyError(
        f"Unknown short_circuit_3ph property '{prop}'. Expected 'I_k3', 'i_ud', or 'Z_total'."
    )


def transformer_losses_efficiency(
    S_nom_kVA: Any,
    P_0_kW: Any,
    P_k_kW: Any,
    load_factor: Any,
    cos_phi: Any = 0.85,
    prop: str = "eta_pct",
) -> pint.Quantity | float:
    """Compute power transformer total power loss, efficiency, and optimal load factor.

    Args:
        S_nom_kVA: Transformer rated power (Pint kVA/MVA or bare float in kVA).
        P_0_kW: No-load (core/iron) losses (Pint kW/W or bare float in kW).
        P_k_kW: Rated short-circuit (copper/winding) losses (Pint kW/W or bare float in kW).
        load_factor: Loading ratio beta = S_load / S_nom (> 0).
        cos_phi: Secondary load power factor (0 < cos_phi <= 1, default 0.85).
        prop: ``P_loss`` [kW], ``eta_pct`` [%], or ``load_optimal`` (dimensionless beta_opt = sqrt(P_0 / P_k)).
    """
    s_kva = _to_unit(S_nom_kVA, "kVA") if isinstance(S_nom_kVA, pint.Quantity) else float(S_nom_kVA)
    p0 = _to_unit(P_0_kW, "kW") if isinstance(P_0_kW, pint.Quantity) else float(P_0_kW)
    pk = _to_unit(P_k_kW, "kW") if isinstance(P_k_kW, pint.Quantity) else float(P_k_kW)
    beta = _to_float(load_factor)
    pf = _to_float(cos_phi)

    if s_kva <= 0 or p0 < 0 or pk <= 0 or beta < 0 or not (0.0 < pf <= 1.0):
        raise ValueError("Invalid transformer parameters: require S_nom > 0, P_0 >= 0, P_k > 0, load_factor >= 0, 0 < cos_phi <= 1.")

    p_loss = p0 + (beta ** 2) * pk
    p_out = beta * s_kva * pf
    eta_pct = (100.0 * p_out / (p_out + p_loss)) if (p_out + p_loss) > 0 else 0.0
    beta_opt = math.sqrt(p0 / pk)

    ureg = get_ureg()
    pr = str(prop).strip().lower()
    if pr in ("p_loss", "loss", "ploss"):
        return ureg.Quantity(round(p_loss, 4), "kW")
    if pr in ("eta_pct", "eta", "efficiency"):
        return round(eta_pct, 4)
    if pr in ("load_optimal", "beta_opt", "opt"):
        return round(beta_opt, 4)
    raise KeyError(
        f"Unknown transformer_losses_efficiency property '{prop}'. "
        "Expected 'P_loss', 'eta_pct', or 'load_optimal'."
    )

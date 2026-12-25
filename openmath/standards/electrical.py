"""Electrical engineering library (PUE 7th ed. / GOST 31996-2012 cables & AC RLC circuits) with Pint units.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import pint

from openmath.units import get_ureg

# Specific resistivity rho [ohm * mm^2 / m] at 20 C (standard engineering reference values)
_RESISTIVITY_OHM_MM2_PER_M: dict[str, float] = {
    "Cu": 0.0175,
    "Al": 0.0283,
}

# PUE 7th ed. Tables 1.3.6 & 1.3.7 (3-core PVC insulated cables, 0.66/1 kV):
# S [mm^2] -> I_ampacity [A] for (material, laying)
_CABLE_AMPACITY_PUE: dict[tuple[str, str], dict[float, float]] = {
    ("Cu", "air"): {
        1.5: 19.0, 2.5: 27.0, 4.0: 36.0, 6.0: 46.0, 10.0: 63.0, 16.0: 85.0,
        25.0: 112.0, 35.0: 138.0, 50.0: 168.0, 70.0: 213.0, 95.0: 258.0,
        120.0: 299.0, 150.0: 344.0, 185.0: 392.0, 240.0: 461.0,
    },
    ("Cu", "ground"): {
        1.5: 27.0, 2.5: 36.0, 4.0: 47.0, 6.0: 60.0, 10.0: 82.0, 16.0: 108.0,
        25.0: 140.0, 35.0: 169.0, 50.0: 201.0, 70.0: 246.0, 95.0: 293.0,
        120.0: 334.0, 150.0: 377.0, 185.0: 424.0, 240.0: 491.0,
    },
    ("Al", "air"): {
        2.5: 21.0, 4.0: 28.0, 6.0: 36.0, 10.0: 50.0, 16.0: 66.0, 25.0: 87.0,
        35.0: 107.0, 50.0: 131.0, 70.0: 166.0, 95.0: 201.0, 120.0: 233.0,
        150.0: 268.0, 185.0: 306.0, 240.0: 360.0,
    },
    ("Al", "ground"): {
        2.5: 28.0, 4.0: 37.0, 6.0: 46.0, 10.0: 64.0, 16.0: 84.0, 25.0: 109.0,
        35.0: 132.0, 50.0: 157.0, 70.0: 192.0, 95.0: 229.0, 120.0: 261.0,
        150.0: 295.0, 185.0: 332.0, 240.0: 384.0,
    },
}


def _norm_material(material: Any) -> str:
    m = str(material).strip().lower()
    if m in ("cu", "copper", "медь", "м"):
        return "Cu"
    if m in ("al", "aluminum", "aluminium", "алюминий", "а"):
        return "Al"
    raise KeyError(f"Unknown conductor material '{material}'. Use 'Cu' or 'Al'.")


def _norm_laying(laying: Any) -> str:
    ly = str(laying).strip().lower()
    if ly in ("air", "воздух", "tray", "лоток", "open"):
        return "air"
    if ly in ("ground", "earth", "soil", "земля", "грунт", "trench"):
        return "ground"
    raise KeyError(f"Unknown cable laying method '{laying}'. Use 'air' or 'ground'.")


def _to_unit_float(val: Any, unit: str, name: str) -> float:
    if isinstance(val, pint.Quantity):
        v = float(val.to(unit).magnitude)
    else:
        v = float(val)
    if not math.isfinite(v):
        raise ValueError(f"Parameter '{name}' must be finite, got {val!r}")
    return v


def elec_3ph_current(P: Any, U_line: Any = 400.0, cos_phi: Any = 0.85, eta: Any = 1.0) -> pint.Quantity:
    """Compute 3-phase AC load current [A]: I = P / (sqrt(3) * U_line * cos_phi * eta)."""
    p_w = _to_unit_float(P, "W", "P")
    u_v = _to_unit_float(U_line, "V", "U_line")
    cosphi = float(cos_phi.magnitude if isinstance(cos_phi, pint.Quantity) else cos_phi)
    eff = float(eta.magnitude if isinstance(eta, pint.Quantity) else eta)

    if u_v <= 0:
        raise ValueError("Line voltage U_line must be positive")
    if not (0.0 < cosphi <= 1.0):
        raise ValueError(f"Power factor cos_phi must be in (0, 1], got {cosphi}")
    if not (0.0 < eff <= 1.0):
        raise ValueError(f"Efficiency eta must be in (0, 1], got {eff}")

    current_a = p_w / (math.sqrt(3.0) * u_v * cosphi * eff)
    return get_ureg().Quantity(current_a, "A")


def elec_voltage_drop(
    I: Any,
    L: Any,
    S_mm2: Any,
    material: str = "Cu",
    phases: Any = 3,
) -> pint.Quantity:
    """Compute resistive voltage drop dU [V] along a cable line (PUE / GOST 31996)."""
    i_a = _to_unit_float(I, "A", "I")
    l_m = _to_unit_float(L, "m", "L")
    s_val = _to_unit_float(S_mm2, "mm**2", "S_mm2")
    mat = _norm_material(material)
    ph = round(float(phases.magnitude if isinstance(phases, pint.Quantity) else phases))

    if l_m < 0 or s_val <= 0:
        raise ValueError(f"Invalid cable geometry: L={l_m} m, S={s_val} mm^2")
    if ph not in (1, 3):
        raise ValueError(f"phases must be 1 or 3, got {ph}")

    rho = _RESISTIVITY_OHM_MM2_PER_M[mat]
    k_phase = math.sqrt(3.0) if ph == 3 else 2.0
    du_v = k_phase * i_a * rho * l_m / s_val
    return get_ureg().Quantity(du_v, "V")


def elec_voltage_drop_pct(
    I: Any,
    L: Any,
    S_mm2: Any,
    material: str = "Cu",
    phases: Any = 3,
    U_line: Any | None = None,
) -> float:
    """Compute relative voltage drop dU% (dimensionless percentage, e.g. 2.5 means 2.5%)."""
    ph = round(float(phases.magnitude if isinstance(phases, pint.Quantity) else phases))
    du_v = float(elec_voltage_drop(I, L, S_mm2, material=material, phases=ph).to("V").magnitude)
    if U_line is None:
        u_v = 400.0 if ph == 3 else 230.0
    else:
        u_v = _to_unit_float(U_line, "V", "U_line")
    if u_v <= 0:
        raise ValueError("Voltage U_line must be positive")
    return 100.0 * du_v / u_v


def gost_cable_ampacity(S_mm2: Any, material: str = "Cu", laying: str = "air") -> pint.Quantity:
    """Return PUE 7th ed. permissible continuous current [A] for standard cable cross-section (1.5..240 mm^2)."""
    s_val = _to_unit_float(S_mm2, "mm**2", "S_mm2")
    mat = _norm_material(material)
    lay = _norm_laying(laying)
    table = _CABLE_AMPACITY_PUE[(mat, lay)]

    matched = next((k for k in table if abs(k - s_val) < 1e-6), None)
    if matched is None:
        avail = ", ".join(f"{k:g}" for k in table.keys())
        raise KeyError(
            f"PUE cable ({mat}, {lay}): standard cross-section {s_val:g} mm^2 not found. Available: {avail}"
        )
    return get_ureg().Quantity(table[matched], "A")


def gost_cable_pick(I_load: Any, material: str = "Cu", laying: str = "air") -> pint.Quantity:
    """Select minimum standard cable cross-section [mm^2] per PUE whose ampacity >= I_load."""
    i_a = _to_unit_float(I_load, "A", "I_load")
    if i_a <= 0:
        raise ValueError("Load current I_load must be positive")
    mat = _norm_material(material)
    lay = _norm_laying(laying)
    table = _CABLE_AMPACITY_PUE[(mat, lay)]

    for s_mm2, i_max in table.items():
        if i_max >= i_a:
            return get_ureg().Quantity(s_mm2, "mm**2")
    raise ValueError(
        f"PUE cable ({mat}, {lay}): load current {i_a:.1f} A exceeds single-cable limit ({max(table.values()):.0f} A)"
    )


def rlc_impedance(R: Any, L: Any, C: Any, f: Any) -> pint.Quantity:
    """Return series AC RLC circuit impedance magnitude |Z| [ohm].

    Supports RL circuits (``C=0`` or ``None``) and RC circuits (``L=0`` or ``None``).
    """
    r_ohm = _to_unit_float(R, "ohm", "R")
    f_hz = _to_unit_float(f, "Hz", "f")
    if r_ohm < 0 or f_hz <= 0:
        raise ValueError(f"Invalid RLC parameters: R={r_ohm} ohm, f={f_hz} Hz")

    omega = 2.0 * math.pi * f_hz
    xl = 0.0
    if L is not None:
        l_h = _to_unit_float(L, "H", "L")
        if l_h < 0:
            raise ValueError("Inductance L must be non-negative")
        xl = omega * l_h

    xc = 0.0
    if C is not None:
        c_f = _to_unit_float(C, "F", "C")
        if c_f < 0:
            raise ValueError("Capacitance C must be non-negative")
        if c_f > 0:
            xc = 1.0 / (omega * c_f)

    z_mag = math.hypot(r_ohm, xl - xc)
    return get_ureg().Quantity(z_mag, "ohm")


def rlc_resonance(L: Any, C: Any) -> pint.Quantity:
    """Return LC/RLC series resonance frequency f0 = 1 / (2*pi*sqrt(L*C)) [Hz]."""
    l_h = _to_unit_float(L, "H", "L")
    c_f = _to_unit_float(C, "F", "C")
    if l_h <= 0 or c_f <= 0:
        raise ValueError(f"Inductance L ({l_h} H) and capacitance C ({c_f} F) must be positive")
    f0 = 1.0 / (2.0 * math.pi * math.sqrt(l_h * c_f))
    return get_ureg().Quantity(f0, "Hz")

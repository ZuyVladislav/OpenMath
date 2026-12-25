"""Fatigue life (Wohler S-N, Palmgren-Miner, Goodman, Soderberg) and Linear Elastic
Fracture Mechanics (Mode-I stress intensity K_I, Paris crack growth life).

Built strictly on NumPy/SciPy (BSD-3) with full Pint physical-unit support and zero GPL.

Functions:
- `sn_cycles(sigma_a, sigma_e, N0=2e6, m=9)` — Wohler S-N curve cycles to failure
- `miner_damage(n_vec, N_vec)` — Palmgren-Miner cumulative fatigue damage ratio D
- `goodman_safety(sigma_a, sigma_m, sigma_e, sigma_u)` — modified Goodman safety factor
- `soderberg_safety(sigma_a, sigma_m, sigma_e, sigma_y)` — Soderberg safety factor
- `stress_intensity_ki(sigma, a, Y=1.12)` — Mode-I stress intensity factor K_I (`MPa * m**0.5`)
- `paris_crack_life(a0, ac, dsigma, C, m, Y=1.12)` — Paris law fatigue crack propagation cycles
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint

from openmath.units import get_ureg


def _as_dimless(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _as_stress_pa(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("Pa").magnitude)
    return float(val)


def _as_stress_mpa(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("MPa").magnitude)
    return float(val)


def _as_length_m(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("m").magnitude)
    return float(val)


def _to_float_vec(val: Any) -> np.ndarray:
    if isinstance(val, pint.Quantity):
        mag = val.to(get_ureg().dimensionless).magnitude if val.dimensionless else val.magnitude
        return np.asarray(mag, dtype=float).ravel()
    return np.asarray(val, dtype=float).ravel()


def sn_cycles(
    sigma_a: Any,
    sigma_e: Any,
    N0: Any = 2e6,
    m: Any = 9.0,
) -> float:
    """Compute Wohler S-N curve cycles to failure: `N = N0 * (sigma_e / sigma_a) ** m`."""
    sa = _as_stress_pa(sigma_a)
    se = _as_stress_pa(sigma_e)
    n0_v = _as_dimless(N0)
    m_v = _as_dimless(m)
    if sa <= 0.0 or se <= 0.0:
        raise ValueError("sn_cycles requires positive sigma_a and sigma_e.")
    if n0_v <= 0.0 or m_v <= 0.0:
        raise ValueError("sn_cycles requires positive N0 and m.")
    return float(n0_v * ((se / sa) ** m_v))


def miner_damage(n_vec: Any, N_vec: Any) -> float:
    """Compute Palmgren-Miner cumulative fatigue damage `D = sum(n_i / N_i)`."""
    n_arr = _to_float_vec(n_vec)
    N_arr = _to_float_vec(N_vec)
    if n_arr.size != N_arr.size:
        raise ValueError(f"miner_damage length mismatch: {n_arr.size} vs {N_arr.size}.")
    if n_arr.size == 0:
        return 0.0
    if np.any(n_arr < 0.0):
        raise ValueError("miner_damage requires non-negative applied cycles n_vec.")
    if np.any(N_arr <= 0.0):
        raise ValueError("miner_damage requires positive fatigue lives N_vec.")
    return float(np.sum(n_arr / N_arr))


def goodman_safety(
    sigma_a: Any,
    sigma_m: Any,
    sigma_e: Any,
    sigma_u: Any,
) -> float:
    """Compute modified Goodman fatigue safety factor `n_G = 1 / (|sigma_a|/sigma_e + max(sigma_m, 0)/sigma_u)`."""
    sa = abs(_as_stress_pa(sigma_a))
    sm = _as_stress_pa(sigma_m)
    se = _as_stress_pa(sigma_e)
    su = _as_stress_pa(sigma_u)
    if se <= 0.0 or su <= 0.0:
        raise ValueError("goodman_safety requires positive sigma_e and sigma_u.")
    denom = (sa / se) + (max(sm, 0.0) / su)
    if denom <= 0.0:
        raise ValueError("goodman_safety requires non-zero alternating or tensile mean stress.")
    return float(1.0 / denom)


def soderberg_safety(
    sigma_a: Any,
    sigma_m: Any,
    sigma_e: Any,
    sigma_y: Any,
) -> float:
    """Compute Soderberg fatigue safety factor `n_S = 1 / (|sigma_a|/sigma_e + max(sigma_m, 0)/sigma_y)`."""
    sa = abs(_as_stress_pa(sigma_a))
    sm = _as_stress_pa(sigma_m)
    se = _as_stress_pa(sigma_e)
    sy = _as_stress_pa(sigma_y)
    if se <= 0.0 or sy <= 0.0:
        raise ValueError("soderberg_safety requires positive sigma_e and sigma_y.")
    denom = (sa / se) + (max(sm, 0.0) / sy)
    if denom <= 0.0:
        raise ValueError("soderberg_safety requires non-zero alternating or tensile mean stress.")
    return float(1.0 / denom)


def stress_intensity_ki(
    sigma: Any,
    a: Any,
    Y: Any = 1.12,
) -> pint.Quantity:
    """Compute Mode-I stress intensity factor `K_I = Y * sigma * sqrt(pi * a)` in `MPa * m**0.5`."""
    ureg = get_ureg()
    sig_pa = _as_stress_pa(sigma)
    a_m = _as_length_m(a)
    y_v = _as_dimless(Y)
    if a_m < 0.0:
        raise ValueError("stress_intensity_ki requires non-negative crack length a.")
    ki_pa_sqrt_m = y_v * sig_pa * math.sqrt(math.pi * a_m)
    return ureg.Quantity(ki_pa_sqrt_m * 1e-6, "MPa * m**0.5")


def paris_crack_life(
    a0: Any,
    ac: Any,
    dsigma: Any,
    C: Any,
    m: Any,
    Y: Any = 1.12,
) -> float:
    """Integrate Paris law `da/dN = C * (Y * dsigma * sqrt(pi * a))^m` from `a0` to `ac`.

    Units convention (BS 7910 / ASTM E647):
    - `a0`, `ac`: meters (or Pint length)
    - `dsigma`: MPa (or Pint stress, converted to MPa)
    - `C`: `m / (MPa * m**0.5)**m`
    """
    a0_m = _as_length_m(a0)
    ac_m = _as_length_m(ac)
    ds_mpa = _as_stress_mpa(dsigma)
    c_val = _as_dimless(C)
    m_val = _as_dimless(m)
    y_val = _as_dimless(Y)

    if a0_m <= 0.0 or ac_m <= a0_m:
        raise ValueError("paris_crack_life requires 0 < a0 < ac.")
    if ds_mpa <= 0.0 or c_val <= 0.0 or y_val <= 0.0:
        raise ValueError("paris_crack_life requires positive dsigma, C, and Y.")

    base = y_val * ds_mpa * math.sqrt(math.pi)
    if abs(m_val - 2.0) < 1e-12:
        return float(math.log(ac_m / a0_m) / (c_val * (base ** 2)))

    exp_p = 1.0 - 0.5 * m_val
    num = (ac_m ** exp_p) - (a0_m ** exp_p)
    den = c_val * (base ** m_val) * exp_p
    return float(num / den)


def make_fatigue_fracture_builtins() -> dict[str, Any]:
    """Return fatigue & fracture mechanics built-in functions."""
    return {
        "sn_cycles": sn_cycles,
        "miner_damage": miner_damage,
        "goodman_safety": goodman_safety,
        "soderberg_safety": soderberg_safety,
        "stress_intensity_ki": stress_intensity_ki,
        "paris_crack_life": paris_crack_life,
    }

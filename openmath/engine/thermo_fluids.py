"""Psychrometrics (HVAC), compressible gas dynamics, and 2D steady-state heat conduction.

Built strictly on NumPy and SciPy (`scipy.optimize`, `scipy.sparse.linalg`, BSD-3)
with full Pint physical-unit support and zero GPL dependencies.

Psychrometrics (ASHRAE / Arden Buck):
- `psychro_psat(T)` — saturation water vapor pressure (`kPa`)
- `psychro_dewpoint(T, RH)` — dew point temperature (`degC`)
- `psychro_humidity_ratio(T, RH, P=101.325 kPa)` — humidity ratio W (`g / kg`)
- `psychro_enthalpy(T, RH, P=101.325 kPa)` — moist air specific enthalpy h (`kJ / kg`)

Compressible Gas Dynamics:
- `mach_number(v, T, k=1.4, R_spec=287.05)` — Mach number `M = v / sqrt(k * R_spec * T)`
- `isentropic_T_ratio(M, k=1.4)` — static-to-stagnation temperature ratio `T / T0`
- `isentropic_P_ratio(M, k=1.4)` — static-to-stagnation pressure ratio `P / P0`
- `normal_shock_M2(M1, k=1.4)` — downstream Mach number across a normal shock (`M1 >= 1`)

2D Steady-State Heat Conduction (FDM sparse solver):
- `heat_plate_2d(Lx, Ly, nx, ny, T_left, T_right, T_bottom, T_top, q_gen=0, k=50)` — 2D `(ny, nx)` temperature grid
- `heat_plate_max(T_mat)` — maximum temperature in a 2D heat plate grid
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import optimize as sp_opt
from scipy import sparse as sp_sparse
from scipy.sparse import linalg as sp_spla

from openmath.units import get_ureg


def _as_dimless(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _as_temp_c(val: Any) -> float:
    """Convert temperature to degrees Celsius (plain floats treated as degC)."""
    if isinstance(val, pint.Quantity):
        return float(val.to("degC").magnitude)
    return float(val)


def _as_temp_k(val: Any) -> float:
    """Convert temperature to Kelvin (plain floats treated as Kelvin)."""
    if isinstance(val, pint.Quantity):
        return float(val.to("K").magnitude)
    return float(val)


def _as_pressure_kpa(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to("kPa").magnitude)
    return float(val)


def _as_rh_frac(rh: Any) -> float:
    """Normalize relative humidity to fraction in (0, 1]. Accepts 0..1, 1..100, or Pint %."""
    if isinstance(rh, pint.Quantity):
        val = float(rh.to(get_ureg().dimensionless).magnitude)
    else:
        val = float(rh)
    if val > 1.0:
        val /= 100.0
    if not (0.0 < val <= 1.0 + 1e-9):
        raise ValueError(f"Relative humidity must be in (0, 1] or (0, 100]%, got {rh!r}.")
    return min(val, 1.0)


def _psat_kpa_scalar(t_c: float) -> float:
    """Arden Buck (1996) saturation vapor pressure over liquid water / ice in kPa."""
    if t_c >= 0.0:
        return 0.61121 * math.exp((18.678 - t_c / 234.5) * (t_c / (257.14 + t_c)))
    return 0.61115 * math.exp((23.036 - t_c / 333.7) * (t_c / (279.82 + t_c)))


# ----------------------------------------------------------------------
# 1. Psychrometrics (HVAC)
# ----------------------------------------------------------------------


def psychro_psat(T: Any) -> pint.Quantity:
    """Compute saturation vapor pressure of water at dry-bulb temperature `T` (`kPa`)."""
    t_c = _as_temp_c(T)
    if t_c < -100.0 or t_c > 200.0:
        raise ValueError(f"psychro_psat temperature out of valid range [-100, 200] degC: {t_c}")
    return get_ureg().Quantity(_psat_kpa_scalar(t_c), "kPa")


def psychro_dewpoint(T: Any, RH: Any) -> pint.Quantity:
    """Compute dew point temperature (`degC`) from dry-bulb temperature `T` and relative humidity `RH`."""
    t_c = _as_temp_c(T)
    phi = _as_rh_frac(RH)
    if abs(phi - 1.0) < 1e-12:
        return get_ureg().Quantity(t_c, "degC")
    pv_target = phi * _psat_kpa_scalar(t_c)
    # Exact inversion of Arden Buck curve via Brent's method
    lo = -100.0
    hi = t_c
    if _psat_kpa_scalar(lo) >= pv_target:
        t_dp = lo
    else:
        t_dp = float(sp_opt.brentq(lambda x: _psat_kpa_scalar(x) - pv_target, lo, hi, xtol=1e-9))
    return get_ureg().Quantity(t_dp, "degC")


def psychro_humidity_ratio(T: Any, RH: Any, P: Any = None) -> pint.Quantity:
    """Compute humidity ratio `W = 0.621945 * Pv / (P - Pv)` in `g / kg` (dry air)."""
    t_c = _as_temp_c(T)
    phi = _as_rh_frac(RH)
    p_kpa = 101.325 if P is None else _as_pressure_kpa(P)
    pv_kpa = phi * _psat_kpa_scalar(t_c)
    if pv_kpa >= p_kpa:
        raise ValueError("Partial vapor pressure exceeds or equals total atmospheric pressure P.")
    w_g_per_kg = 621.945 * pv_kpa / (p_kpa - pv_kpa)
    return get_ureg().Quantity(w_g_per_kg, "g / kg")


def psychro_enthalpy(T: Any, RH: Any, P: Any = None) -> pint.Quantity:
    """Compute moist air specific enthalpy `h = 1.006*T + W*(2501 + 1.86*T)` in `kJ / kg`."""
    t_c = _as_temp_c(T)
    w_kg_per_kg = float(psychro_humidity_ratio(T, RH, P=P).to("dimensionless").magnitude)
    h_kj_kg = 1.006 * t_c + w_kg_per_kg * (2501.0 + 1.86 * t_c)
    return get_ureg().Quantity(h_kj_kg, "kJ / kg")


# ----------------------------------------------------------------------
# 2. Compressible Gas Dynamics
# ----------------------------------------------------------------------


def mach_number(
    v: Any,
    T: Any,
    k: Any = 1.4,
    R_spec: Any = 287.05,
) -> float:
    """Compute Mach number `M = v / sqrt(k * R_spec * T)`."""
    v_ms = float(v.to("m / s").magnitude) if isinstance(v, pint.Quantity) else float(v)
    t_k = _as_temp_k(T)
    k_val = _as_dimless(k)
    r_val = float(R_spec.to("J / (kg * K)").magnitude) if isinstance(R_spec, pint.Quantity) else float(R_spec)
    if t_k <= 0.0 or k_val <= 1.0 or r_val <= 0.0:
        raise ValueError("mach_number requires T > 0 K, k > 1, and R_spec > 0.")
    a_sound = math.sqrt(k_val * r_val * t_k)
    return float(v_ms / a_sound)


def isentropic_T_ratio(M: Any, k: Any = 1.4) -> float:
    """Compute isentropic static-to-stagnation temperature ratio `T / T0 = (1 + (k-1)/2 * M^2)^(-1)`."""
    m_v = _as_dimless(M)
    k_v = _as_dimless(k)
    if k_v <= 1.0:
        raise ValueError("isentropic_T_ratio requires k > 1.")
    return float(1.0 / (1.0 + 0.5 * (k_v - 1.0) * m_v * m_v))


def isentropic_P_ratio(M: Any, k: Any = 1.4) -> float:
    """Compute isentropic static-to-stagnation pressure ratio `P / P0 = (T / T0)^(k / (k - 1))`."""
    k_v = _as_dimless(k)
    t_rat = isentropic_T_ratio(M, k_v)
    return float(t_rat ** (k_v / (k_v - 1.0)))


def normal_shock_M2(M1: Any, k: Any = 1.4) -> float:
    """Compute downstream Mach number `M2` across a normal shock wave for upstream `M1 >= 1`."""
    m1_v = _as_dimless(M1)
    k_v = _as_dimless(k)
    if k_v <= 1.0:
        raise ValueError("normal_shock_M2 requires k > 1.")
    if m1_v < 1.0 - 1e-12:
        raise ValueError(f"normal_shock_M2 requires supersonic upstream Mach M1 >= 1, got {m1_v}.")
    m1_sq = max(m1_v * m1_v, 1.0)
    num = 1.0 + 0.5 * (k_v - 1.0) * m1_sq
    den = k_v * m1_sq - 0.5 * (k_v - 1.0)
    return float(math.sqrt(num / den))


# ----------------------------------------------------------------------
# 3. 2D Steady-State Heat Conduction (Sparse FDM Solver)
# ----------------------------------------------------------------------


def _extract_bc_temp(val: Any, target_unit: str | None) -> float:
    if isinstance(val, pint.Quantity):
        if target_unit is not None:
            return float(val.to(target_unit).magnitude)
        return float(val.magnitude)
    return float(val)


def heat_plate_2d(
    Lx: Any,
    Ly: Any,
    nx: Any,
    ny: Any,
    T_left: Any,
    T_right: Any,
    T_bottom: Any,
    T_top: Any,
    q_gen: Any = 0.0,
    k: Any = 50.0,
) -> np.ndarray:
    """Solve 2D steady-state heat conduction `k * (d2T/dx2 + d2T/dy2) + q_gen = 0` on `[0, Lx] x [0, Ly]`.

    Uses second-order finite differences with `scipy.sparse.linalg.spsolve`.
    Returns a `(ny, nx)` float64 matrix compatible with `contour` and `surface3d` plots
    (row 0 = bottom `y = 0`, row `ny - 1` = top `y = Ly`; col 0 = left `x = 0`, col `nx - 1` = right `x = Lx`).
    """
    lx_m = float(Lx.to("m").magnitude) if isinstance(Lx, pint.Quantity) else float(Lx)
    ly_m = float(Ly.to("m").magnitude) if isinstance(Ly, pint.Quantity) else float(Ly)
    if lx_m <= 0.0 or ly_m <= 0.0:
        raise ValueError("heat_plate_2d requires positive Lx and Ly.")

    nx_i = int(round(_as_dimless(nx)))
    ny_i = int(round(_as_dimless(ny)))
    if nx_i < 3 or ny_i < 3:
        raise ValueError("heat_plate_2d requires nx >= 3 and ny >= 3.")
    if nx_i * ny_i > 40000:
        raise ValueError("heat_plate_2d grid too large (nx * ny must be <= 40000).")

    k_si = float(k.to("W / (m * K)").magnitude) if isinstance(k, pint.Quantity) else float(k)
    q_si = float(q_gen.to("W / m**3").magnitude) if isinstance(q_gen, pint.Quantity) else float(q_gen)
    if k_si <= 0.0:
        raise ValueError("heat_plate_2d requires positive thermal conductivity k.")

    # Choose common temperature unit for boundary conditions
    bc_raw = (T_left, T_right, T_bottom, T_top)
    target_t_unit: str | None = None
    for b in bc_raw:
        if isinstance(b, pint.Quantity):
            u_str = str(b.units)
            if "celsius" in u_str.lower() or "degc" in u_str.lower():
                target_t_unit = "degC"
                break
            target_t_unit = "K"

    tl = _extract_bc_temp(T_left, target_t_unit)
    tr = _extract_bc_temp(T_right, target_t_unit)
    tb = _extract_bc_temp(T_bottom, target_t_unit)
    tt = _extract_bc_temp(T_top, target_t_unit)

    dx = lx_m / (nx_i - 1)
    dy = ly_m / (ny_i - 1)
    inv_dx2 = 1.0 / (dx * dx)
    inv_dy2 = 1.0 / (dy * dy)
    diag = 2.0 * (inv_dx2 + inv_dy2)
    rhs_src = q_si / k_si

    # Interior grid dimensions: (ny_i - 2) x (nx_i - 2)
    ix_n = nx_i - 2
    iy_n = ny_i - 2
    n_int = ix_n * iy_n

    rows_idx: list[int] = []
    cols_idx: list[int] = []
    vals: list[float] = []
    rhs = np.full(n_int, rhs_src, dtype=float)

    for iy in range(iy_n):
        for ix in range(ix_n):
            p = iy * ix_n + ix
            rows_idx.append(p)
            cols_idx.append(p)
            vals.append(diag)

            # Left neighbor (x - dx)
            if ix > 0:
                rows_idx.append(p)
                cols_idx.append(p - 1)
                vals.append(-inv_dx2)
            else:
                rhs[p] += inv_dx2 * tl

            # Right neighbor (x + dx)
            if ix < ix_n - 1:
                rows_idx.append(p)
                cols_idx.append(p + 1)
                vals.append(-inv_dx2)
            else:
                rhs[p] += inv_dx2 * tr

            # Bottom neighbor (y - dy)
            if iy > 0:
                rows_idx.append(p)
                cols_idx.append(p - ix_n)
                vals.append(-inv_dy2)
            else:
                rhs[p] += inv_dy2 * tb

            # Top neighbor (y + dy)
            if iy < iy_n - 1:
                rows_idx.append(p)
                cols_idx.append(p + ix_n)
                vals.append(-inv_dy2)
            else:
                rhs[p] += inv_dy2 * tt

    A_mat = sp_sparse.csr_matrix((vals, (rows_idx, cols_idx)), shape=(n_int, n_int))
    sol = sp_spla.spsolve(A_mat, rhs)

    T_grid = np.zeros((ny_i, nx_i), dtype=float)
    T_grid[:, 0] = tl
    T_grid[:, -1] = tr
    T_grid[0, :] = tb
    T_grid[-1, :] = tt
    # Average corners for clean contour visualization
    T_grid[0, 0] = 0.5 * (tl + tb)
    T_grid[0, -1] = 0.5 * (tr + tb)
    T_grid[-1, 0] = 0.5 * (tl + tt)
    T_grid[-1, -1] = 0.5 * (tr + tt)
    T_grid[1:-1, 1:-1] = np.asarray(sol, dtype=float).reshape((iy_n, ix_n))
    return T_grid


def heat_plate_max(T_mat: Any) -> float:
    """Return maximum temperature in a 2D temperature field returned by `heat_plate_2d`."""
    arr = T_mat.magnitude if isinstance(T_mat, pint.Quantity) else T_mat
    return float(np.max(np.asarray(arr, dtype=float)))


def make_thermo_fluids_builtins() -> dict[str, Any]:
    """Return psychrometrics, compressible gas dynamics, and 2D heat conduction built-ins."""
    return {
        "psychro_psat": psychro_psat,
        "psychro_dewpoint": psychro_dewpoint,
        "psychro_humidity_ratio": psychro_humidity_ratio,
        "psychro_enthalpy": psychro_enthalpy,
        "mach_number": mach_number,
        "isentropic_T_ratio": isentropic_T_ratio,
        "isentropic_P_ratio": isentropic_P_ratio,
        "normal_shock_M2": normal_shock_M2,
        "heat_plate_2d": heat_plate_2d,
        "heat_plate_max": heat_plate_max,
    }

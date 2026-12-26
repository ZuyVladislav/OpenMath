"""1D Transient Partial Differential Equation Solvers:
- Crank-Nicolson unconditionally stable 1D heat diffusion (`pde_heat_1d`)
- Explicit 2nd-order CFL-guarded 1D wave equation (`pde_wave_1d`)

Built strictly on NumPy and SciPy (`scipy.sparse`, `scipy.sparse.linalg.splu`, BSD-3)
with Pint physical-unit support and zero GPL dependencies.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import sparse as sp_sparse
from scipy.sparse import linalg as sp_spla


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    if isinstance(val, np.ndarray) and val.size == 1:
        return float(val.ravel()[0])
    return float(val)


def _to_si(val: Any, unit_si: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit_si).magnitude)
    return _as_float(val)


def _eval_initial_profile(spec: Any, x_grid: np.ndarray) -> np.ndarray:
    """Evaluate scalar, vector, or callable initial profile on `x_grid`."""
    if callable(spec):
        return np.array([_as_float(spec(float(xv))) for xv in x_grid], dtype=float)
    raw = spec.magnitude if isinstance(spec, pint.Quantity) else spec
    arr = np.asarray(raw, dtype=object)
    if arr.ndim == 0:
        return np.full(x_grid.size, _as_float(arr), dtype=float)
    flat = np.asarray([_as_float(v) for v in arr.ravel()], dtype=float)
    if flat.size == 1:
        return np.full(x_grid.size, float(flat[0]), dtype=float)
    if flat.size == x_grid.size:
        return flat.copy()
    x_src = np.linspace(float(x_grid[0]), float(x_grid[-1]), flat.size)
    return np.interp(x_grid, x_src, flat)


def pde_heat_1d(
    L: Any,
    alpha: Any,
    T_init: Any,
    T_left: Any,
    T_right: Any,
    t_end: Any,
    nx: Any = 40,
    nt: Any = 60,
) -> dict[str, Any]:
    """Solve 1D transient heat equation dT/dt = alpha * d^2T/dx^2 via Crank-Nicolson.

    Parameters
    ----------
    L : slab thickness (`m` if bare numeric, or Pint length)
    alpha : thermal diffusivity (`m^2/s` if bare numeric, or Pint `L^2/T`)
    T_init : initial temperature (uniform scalar, 1D array, or callable `T0(x)`)
    T_left, T_right : fixed Dirichlet boundary temperatures at x=0 and x=L
    t_end : final time (`s` if bare numeric, or Pint time)
    nx : spatial intervals (default 40 -> nx+1 nodes)
    nt : time steps (default 60)
    """
    L_m = _to_si(L, "m")
    alpha_si = _to_si(alpha, "m**2 / s")
    t_end_s = _to_si(t_end, "s")
    T_l = _as_float(T_left)
    T_r = _as_float(T_right)
    nx_i = max(4, min(int(round(_as_float(nx))), 2000))
    nt_i = max(1, min(int(round(_as_float(nt))), 10000))

    if L_m <= 0.0 or alpha_si <= 0.0 or t_end_s <= 0.0:
        raise ValueError("L, alpha, and t_end must be strictly positive.")

    x_grid = np.linspace(0.0, L_m, nx_i + 1)
    dx = L_m / nx_i
    dt = t_end_s / nt_i
    t_grid = np.linspace(0.0, t_end_s, nt_i + 1)

    T = _eval_initial_profile(T_init, x_grid)
    T[0] = T_l
    T[-1] = T_r

    n_int = nx_i - 1
    r = 0.5 * alpha_si * dt / (dx * dx)

    # Crank-Nicolson tridiagonal matrices: A * T_int^{n+1} = B * T_int^n + bc_vec
    main_a = np.full(n_int, 1.0 + 2.0 * r, dtype=float)
    off_a = np.full(n_int - 1, -r, dtype=float)
    A = sp_sparse.diags([off_a, main_a, off_a], [-1, 0, 1], format="csc")
    lu = sp_spla.splu(A)

    main_b = np.full(n_int, 1.0 - 2.0 * r, dtype=float)
    off_b = np.full(n_int - 1, r, dtype=float)
    B = sp_sparse.diags([off_b, main_b, off_b], [-1, 0, 1], format="csc")

    bc_vec = np.zeros(n_int, dtype=float)
    bc_vec[0] = 2.0 * r * T_l
    bc_vec[-1] = 2.0 * r * T_r

    mid_idx = nx_i // 2
    T_center_hist = [float(T[mid_idx])]

    T_int = T[1:-1].copy()
    for _ in range(nt_i):
        rhs = B @ T_int + bc_vec
        T_int = lu.solve(rhs)
        T[1:-1] = T_int
        T[0] = T_l
        T[-1] = T_r
        T_center_hist.append(float(T[mid_idx]))

    return {
        "kind": "pde_heat_1d_result",
        "nx": nx_i,
        "nt": nt_i,
        "L_m": float(L_m),
        "Fo": float(alpha_si * t_end_s / (L_m * L_m)),
        "x": x_grid.tolist(),
        "x_mm": (x_grid * 1e3).tolist(),
        "t": t_grid.tolist(),
        "T_final": T.tolist(),
        "T_center_hist": T_center_hist,
        "T_center_end": float(T[mid_idx]),
    }


def pde_wave_1d(
    L: Any,
    c_wave: Any,
    u0_vec: Any,
    t_end: Any,
    nx: Any = 50,
) -> dict[str, Any]:
    """Solve 1D wave equation d^2u/dt^2 = c^2 * d^2u/dx^2 with fixed ends u(0)=u(L)=0.

    Uses explicit 2nd-order central differences with automatic CFL <= 0.9 time-step selection.
    `u0_vec` may be a 1D vector (interpolated onto `nx+1` grid) or a callable `u0(x)`.
    """
    L_m = _to_si(L, "m")
    c_si = _to_si(c_wave, "m / s")
    t_end_s = _to_si(t_end, "s")
    nx_i = max(4, min(int(round(_as_float(nx))), 2000))

    if L_m <= 0.0 or c_si <= 0.0 or t_end_s < 0.0:
        raise ValueError("L and c_wave must be strictly positive, t_end >= 0.")

    x_grid = np.linspace(0.0, L_m, nx_i + 1)
    dx = L_m / nx_i

    u_prev = _eval_initial_profile(u0_vec, x_grid)
    u_prev[0] = 0.0
    u_prev[-1] = 0.0

    if t_end_s <= 1e-15:
        return {
            "kind": "pde_wave_1d_result",
            "nx": nx_i,
            "nt": 0,
            "cfl": 0.0,
            "t_end": 0.0,
            "x": x_grid.tolist(),
            "u_final": u_prev.tolist(),
            "u_max": float(np.max(np.abs(u_prev))),
        }

    # Guarantee stability CFL = c * dt / dx <= 0.9
    dt_max = 0.9 * dx / c_si
    nt_i = max(1, int(math.ceil(t_end_s / dt_max)))
    dt = t_end_s / nt_i
    cfl = c_si * dt / dx
    cfl2 = cfl * cfl

    # 2nd-order Taylor startup step for zero initial velocity du/dt(x, 0) = 0
    u_curr = u_prev.copy()
    u_curr[1:-1] = u_prev[1:-1] + 0.5 * cfl2 * (u_prev[2:] - 2.0 * u_prev[1:-1] + u_prev[:-2])
    u_curr[0] = 0.0
    u_curr[-1] = 0.0

    u_peak = max(float(np.max(np.abs(u_prev))), float(np.max(np.abs(u_curr))))

    for _ in range(1, nt_i):
        u_next = np.zeros_like(u_curr)
        u_next[1:-1] = 2.0 * u_curr[1:-1] - u_prev[1:-1] + cfl2 * (u_curr[2:] - 2.0 * u_curr[1:-1] + u_curr[:-2])
        u_prev, u_curr = u_curr, u_next
        u_peak = max(u_peak, float(np.max(np.abs(u_curr))))

    return {
        "kind": "pde_wave_1d_result",
        "nx": nx_i,
        "nt": nt_i,
        "cfl": float(cfl),
        "t_end": float(t_end_s),
        "x": x_grid.tolist(),
        "u_final": u_curr.tolist(),
        "u_max": float(u_peak),
    }


def pde_heat_x_mm(res: Any) -> np.ndarray:
    """Extract spatial coordinate vector `x` [mm] from `pde_heat_1d` result."""
    if not isinstance(res, dict) or "x_mm" not in res:
        raise TypeError("pde_heat_x_mm expects a result dict from pde_heat_1d(...).")
    return np.asarray(res["x_mm"], dtype=float)


def pde_heat_T_final(res: Any) -> np.ndarray:
    """Extract final temperature profile `T(x, t_end)` from `pde_heat_1d` result."""
    if not isinstance(res, dict) or "T_final" not in res:
        raise TypeError("pde_heat_T_final expects a result dict from pde_heat_1d(...).")
    return np.asarray(res["T_final"], dtype=float)


def pde_heat_T_center(res: Any) -> float:
    """Extract final mid-slab temperature `T(L/2, t_end)` from `pde_heat_1d` result."""
    if not isinstance(res, dict) or "T_center_end" not in res:
        raise TypeError("pde_heat_T_center expects a result dict from pde_heat_1d(...).")
    return float(res["T_center_end"])


def make_pde_1d_solvers_builtins() -> dict[str, Any]:
    """Return 1D Crank-Nicolson heat and CFL-guarded wave PDE built-ins."""
    return {
        "pde_heat_1d": pde_heat_1d,
        "pde_wave_1d": pde_wave_1d,
        "pde_heat_x_mm": pde_heat_x_mm,
        "pde_heat_T_final": pde_heat_T_final,
        "pde_heat_T_center": pde_heat_T_center,
    }

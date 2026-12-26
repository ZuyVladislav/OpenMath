"""Direct Time-Integration Structural Dynamics (Newmark-beta method for SDOF and MDOF
systems) and Rayleigh Proportional Damping (C = alpha * M + beta * K).

Built strictly on NumPy and SciPy (`scipy.linalg.lu_factor`, `lu_solve`, BSD-3)
with Pint physical-unit support and zero GPL dependencies.

Functions:
- `rayleigh_damping(M, K, f1, f2, zeta1=0.05, zeta2=0.05)`
  — compute Rayleigh coefficients `alpha`, `beta` and damping matrix `C = alpha*M + beta*K`.
- `newmark_beta_sdof(m, c, k, force_vec, dt, u0=0, v0=0, beta=0.25, gamma=0.5)`
  — unconditional-stable Newmark-beta time integration for a 1-DOF oscillator;
    returns `t`, `u`, `v`, `a`, `u_max`, `v_max`, `a_max`.
- `newmark_beta_mdof(M, C, K, F_mat, dt, u0=None, v0=None, beta=0.25, gamma=0.5)`
  — multi-DOF Newmark-beta time integration with single LU factorization of K_eff;
    returns `t`, `u_hist`, `v_hist`, `a_hist`, `u_max_per_dof`, `u_max`.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pint
from scipy import linalg as sp_linalg

from openmath.engine.fem_structural import _as_si


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    if isinstance(val, np.ndarray) and val.size == 1:
        return float(val.ravel()[0])
    return float(val)


def _as_si_or_float(val: Any, unit_si: str) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.to(unit_si).magnitude)
    return _as_float(val)


def _as_1d_si(val: Any, unit_si: str | None, name: str) -> np.ndarray:
    if isinstance(val, pint.Quantity):
        raw = val.to(unit_si).magnitude if unit_si else val.magnitude
        arr = np.asarray(raw, dtype=float).ravel()
    else:
        obj = np.asarray(val, dtype=object).ravel()
        arr = np.asarray(
            [_as_si_or_float(v, unit_si) if unit_si else _as_float(v) for v in obj],
            dtype=float,
        )
    if arr.size == 0:
        raise ValueError(f"{name} must be non-empty.")
    return arr


def _as_2d_float(val: Any, name: str) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=object)
    if arr.ndim == 0:
        arr = arr.reshape(1, 1)
    elif arr.ndim == 1:
        arr = arr.reshape(-1, 1)
    if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError(f"{name} must be a non-empty 2D matrix.")
    return np.asarray([_as_float(v) for v in arr.ravel()], dtype=float).reshape(arr.shape)


def rayleigh_damping(
    M: Any,
    K: Any,
    f1: Any,
    f2: Any,
    zeta1: Any = 0.05,
    zeta2: Any = 0.05,
) -> dict[str, Any]:
    """Compute Rayleigh proportional damping C = alpha * M + beta * K from two target modes."""
    M_arr = _as_2d_float(M, "M")
    K_arr = _as_2d_float(K, "K")
    if M_arr.shape != K_arr.shape or M_arr.shape[0] != M_arr.shape[1]:
        raise ValueError(f"M {M_arr.shape} and K {K_arr.shape} must be square matrices of identical size.")

    f1_hz = _as_si_or_float(f1, "Hz")
    f2_hz = _as_si_or_float(f2, "Hz")
    z1 = _as_float(zeta1)
    z2 = _as_float(zeta2)
    if f1_hz <= 0.0 or f2_hz <= 0.0:
        raise ValueError("Target frequencies f1 and f2 must be strictly positive.")
    if abs(f2_hz - f1_hz) <= 1e-12:
        raise ValueError("Target frequencies f1 and f2 must be distinct.")

    w1 = 2.0 * math.pi * f1_hz
    w2 = 2.0 * math.pi * f2_hz
    denom = w2 * w2 - w1 * w1
    alpha = 2.0 * w1 * w2 * (z1 * w2 - z2 * w1) / denom
    beta = 2.0 * (z2 * w2 - z1 * w1) / denom
    C_mat = alpha * M_arr + beta * K_arr

    return {
        "kind": "rayleigh_damping_result",
        "alpha": float(alpha),
        "beta": float(beta),
        "C": C_mat.tolist(),
        "f1_hz": float(f1_hz),
        "f2_hz": float(f2_hz),
        "zeta1": float(z1),
        "zeta2": float(z2),
    }


def newmark_beta_sdof(
    m: Any,
    c: Any,
    k: Any,
    force_vec: Any,
    dt: Any,
    u0: Any = 0.0,
    v0: Any = 0.0,
    beta: Any = 0.25,
    gamma: Any = 0.5,
) -> dict[str, Any]:
    """Direct Newmark-beta time integration for an SDOF system m*u'' + c*u' + k*u = F(t).

    Default parameters (beta=0.25, gamma=0.5) correspond to the unconditionally stable
    constant average acceleration (trapezoidal) method.
    """
    m_si = _as_si(m, "kg")
    c_si = _as_si(c, "N * s / m")
    k_si = _as_si(k, "N / m")
    dt_si = _as_si(dt, "s")
    u0_si = _as_si(u0, "m")
    v0_si = _as_si(v0, "m / s")
    beta_f = _as_float(beta)
    gamma_f = _as_float(gamma)

    if m_si <= 0.0:
        raise ValueError("Mass m must be strictly positive.")
    if dt_si <= 0.0:
        raise ValueError("Time step dt must be strictly positive.")
    if beta_f <= 0.0 or gamma_f <= 0.0:
        raise ValueError("Newmark parameters beta and gamma must be positive.")

    F_arr = _as_1d_si(force_vec, "N", "force_vec")
    n_steps = F_arr.size
    t_arr = np.arange(n_steps, dtype=float) * dt_si

    u = np.zeros(n_steps, dtype=float)
    v = np.zeros(n_steps, dtype=float)
    a = np.zeros(n_steps, dtype=float)
    u[0] = u0_si
    v[0] = v0_si
    a[0] = (F_arr[0] - c_si * v0_si - k_si * u0_si) / m_si

    a0 = 1.0 / (beta_f * dt_si * dt_si)
    a1 = gamma_f / (beta_f * dt_si)
    a2 = 1.0 / (beta_f * dt_si)
    a3 = 1.0 / (2.0 * beta_f) - 1.0
    a4 = gamma_f / beta_f - 1.0
    a5 = 0.5 * dt_si * (gamma_f / beta_f - 2.0)
    a6 = dt_si * (1.0 - gamma_f)
    a7 = gamma_f * dt_si

    k_eff = k_si + a1 * c_si + a0 * m_si
    for n in range(n_steps - 1):
        f_eff = (
            F_arr[n + 1]
            + m_si * (a0 * u[n] + a2 * v[n] + a3 * a[n])
            + c_si * (a1 * u[n] + a4 * v[n] + a5 * a[n])
        )
        u_next = f_eff / k_eff
        a_next = a0 * (u_next - u[n]) - a2 * v[n] - a3 * a[n]
        v_next = v[n] + a6 * a[n] + a7 * a_next
        u[n + 1] = u_next
        v[n + 1] = v_next
        a[n + 1] = a_next

    return {
        "kind": "newmark_sdof_result",
        "n_steps": n_steps,
        "dt": float(dt_si),
        "beta": float(beta_f),
        "gamma": float(gamma_f),
        "t": t_arr.tolist(),
        "u": u.tolist(),
        "v": v.tolist(),
        "a": a.tolist(),
        "u_max": float(np.max(np.abs(u))),
        "v_max": float(np.max(np.abs(v))),
        "a_max": float(np.max(np.abs(a))),
    }


def newmark_beta_mdof(
    M: Any,
    C: Any,
    K: Any,
    F_mat: Any,
    dt: Any,
    u0: Any = None,
    v0: Any = None,
    beta: Any = 0.25,
    gamma: Any = 0.5,
) -> dict[str, Any]:
    """Direct Newmark-beta time integration for an MDOF system M*u'' + C*u' + K*u = F(t).

    Parameters
    ----------
    M, C, K : `(n_dof, n_dof)` mass, damping, and stiffness matrices (consistent SI units)
    F_mat : `(n_steps, n_dof)` force time-history matrix
    dt : time step (`s` or Pint time)
    u0, v0 : optional `(n_dof,)` initial displacement and velocity vectors (defaults to zeros)
    beta, gamma : Newmark integration parameters (default 0.25, 0.5)
    """
    M_m = _as_2d_float(M, "M")
    C_m = _as_2d_float(C, "C")
    K_m = _as_2d_float(K, "K")
    n_dof = M_m.shape[0]
    if M_m.shape != (n_dof, n_dof) or C_m.shape != (n_dof, n_dof) or K_m.shape != (n_dof, n_dof):
        raise ValueError("M, C, and K must be square matrices of matching dimensions.")

    F_arr = _as_2d_float(F_mat, "F_mat")
    if F_arr.shape[1] != n_dof:
        if F_arr.shape[0] == n_dof and F_arr.shape[1] != n_dof:
            raise ValueError(f"F_mat must have shape (n_steps, {n_dof}), got {F_arr.shape}.")
        raise ValueError(f"F_mat columns ({F_arr.shape[1]}) must equal n_dof ({n_dof}).")

    dt_si = _as_si(dt, "s")
    beta_f = _as_float(beta)
    gamma_f = _as_float(gamma)
    if dt_si <= 0.0:
        raise ValueError("Time step dt must be strictly positive.")
    if beta_f <= 0.0 or gamma_f <= 0.0:
        raise ValueError("Newmark parameters beta and gamma must be positive.")

    n_steps = F_arr.shape[0]
    t_arr = np.arange(n_steps, dtype=float) * dt_si

    u_init = np.zeros(n_dof, dtype=float) if u0 is None else _as_1d_si(u0, "m", "u0")
    v_init = np.zeros(n_dof, dtype=float) if v0 is None else _as_1d_si(v0, "m / s", "v0")
    if u_init.size != n_dof or v_init.size != n_dof:
        raise ValueError(f"u0 and v0 must have length n_dof={n_dof}.")

    u_hist = np.zeros((n_steps, n_dof), dtype=float)
    v_hist = np.zeros((n_steps, n_dof), dtype=float)
    a_hist = np.zeros((n_steps, n_dof), dtype=float)
    u_hist[0] = u_init
    v_hist[0] = v_init
    a_hist[0] = np.linalg.solve(M_m, F_arr[0] - C_m @ v_init - K_m @ u_init)

    a0 = 1.0 / (beta_f * dt_si * dt_si)
    a1 = gamma_f / (beta_f * dt_si)
    a2 = 1.0 / (beta_f * dt_si)
    a3 = 1.0 / (2.0 * beta_f) - 1.0
    a4 = gamma_f / beta_f - 1.0
    a5 = 0.5 * dt_si * (gamma_f / beta_f - 2.0)
    a6 = dt_si * (1.0 - gamma_f)
    a7 = gamma_f * dt_si

    K_eff = K_m + a1 * C_m + a0 * M_m
    lu_piv = sp_linalg.lu_factor(K_eff)

    for n in range(n_steps - 1):
        rhs = (
            F_arr[n + 1]
            + M_m @ (a0 * u_hist[n] + a2 * v_hist[n] + a3 * a_hist[n])
            + C_m @ (a1 * u_hist[n] + a4 * v_hist[n] + a5 * a_hist[n])
        )
        u_next = sp_linalg.lu_solve(lu_piv, rhs)
        a_next = a0 * (u_next - u_hist[n]) - a2 * v_hist[n] - a3 * a_hist[n]
        v_next = v_hist[n] + a6 * a_hist[n] + a7 * a_next
        u_hist[n + 1] = u_next
        v_hist[n + 1] = v_next
        a_hist[n + 1] = a_next

    u_max_per_dof = [float(v) for v in np.max(np.abs(u_hist), axis=0)]
    return {
        "kind": "newmark_mdof_result",
        "n_dof": n_dof,
        "n_steps": n_steps,
        "dt": float(dt_si),
        "beta": float(beta_f),
        "gamma": float(gamma_f),
        "t": t_arr.tolist(),
        "u_hist": u_hist.tolist(),
        "v_hist": v_hist.tolist(),
        "a_hist": a_hist.tolist(),
        "u_max_per_dof": u_max_per_dof,
        "u_max": float(max(u_max_per_dof)) if u_max_per_dof else 0.0,
    }


def rayleigh_C(res: Any) -> np.ndarray:
    """Extract damping matrix C from `rayleigh_damping` result."""
    if not isinstance(res, dict) or "C" not in res:
        raise TypeError("rayleigh_C expects a result dict from rayleigh_damping(...).")
    return np.asarray(res["C"], dtype=float)


def newmark_u_max(res: Any) -> pint.Quantity:
    """Extract peak displacement `u_max` from Newmark SDOF/MDOF result (`mm`)."""
    from openmath.units import get_ureg

    if not isinstance(res, dict) or "u_max" not in res:
        raise TypeError("newmark_u_max expects a result dict from newmark_beta_sdof/mdof.")
    return get_ureg().Quantity(float(res["u_max"]) * 1000.0, "mm")


def newmark_time_vec(res: Any) -> np.ndarray:
    """Extract time vector `t` [s] from Newmark SDOF/MDOF result."""
    if not isinstance(res, dict) or "t" not in res:
        raise TypeError("newmark_time_vec expects a result dict from newmark_beta_sdof/mdof.")
    return np.asarray(res["t"], dtype=float)


def newmark_dof_disp(res: Any, dof_idx: Any = 0) -> np.ndarray:
    """Extract displacement time-history [mm] for a single DOF from Newmark SDOF/MDOF result."""
    if not isinstance(res, dict):
        raise TypeError("newmark_dof_disp expects a result dict from newmark_beta_sdof/mdof.")
    if "u" in res:
        return np.asarray(res["u"], dtype=float) * 1000.0
    if "u_hist" in res:
        idx = int(round(_as_float(dof_idx)))
        mat = np.asarray(res["u_hist"], dtype=float)
        return mat[:, idx] * 1000.0
    raise TypeError("Expected Newmark result dict with 'u' or 'u_hist'.")


def newmark_max_drift(res: Any, story_height: Any) -> float:
    """Compute peak inter-story drift ratio max(|u_i - u_{i-1}|) / H_story from MDOF result."""
    if not isinstance(res, dict) or "u_hist" not in res:
        raise TypeError("newmark_max_drift expects a result dict from newmark_beta_mdof.")
    h_m = _as_si(story_height, "m")
    if h_m <= 0.0:
        raise ValueError("story_height must be strictly positive.")
    mat = np.asarray(res["u_hist"], dtype=float)
    drifts = [float(np.max(np.abs(mat[:, 0]))) / h_m]
    for i in range(1, mat.shape[1]):
        drifts.append(float(np.max(np.abs(mat[:, i] - mat[:, i - 1]))) / h_m)
    return float(max(drifts))


def make_fem_dynamics_newmark_builtins() -> dict[str, Any]:
    """Return Rayleigh damping and Newmark-beta structural dynamics built-ins."""
    return {
        "rayleigh_damping": rayleigh_damping,
        "rayleigh_C": rayleigh_C,
        "newmark_beta_sdof": newmark_beta_sdof,
        "newmark_beta_mdof": newmark_beta_mdof,
        "newmark_u_max": newmark_u_max,
        "newmark_time_vec": newmark_time_vec,
        "newmark_dof_disp": newmark_dof_disp,
        "newmark_max_drift": newmark_max_drift,
    }

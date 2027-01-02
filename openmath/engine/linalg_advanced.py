"""Advanced linear algebra decompositions, 2D grid & scattered interpolation,
2D numerical quadrature, and signal peak detection.

Built strictly on NumPy and SciPy (`scipy.linalg`, `scipy.interpolate`,
`scipy.integrate`, `scipy.signal`, BSD-3) with Pint physical-unit support and zero GPL.

Functions:
- `cholesky(A)` — lower-triangular Cholesky factor L (`A = L @ L.T`)
- `svd_decomp(A)` — singular value decomposition `[U, s, Vt]` (`A = U @ diag(s) @ Vt`)
- `pinv(A)` — Moore-Penrose pseudoinverse (Pint-aware: units inverted)
- `nullspace(A, tol=None)` — orthonormal basis columns for kernel `A x = 0`
- `rank_mat(A, tol=None)` — numerical matrix rank
- `cond_num(A, p=2)` — matrix condition number
- `expm_mat(A)` — matrix exponential `exp(A)` for linear ODE systems
- `interp2d_grid(vx, vy, Z, xq, yq, method="cubic")` — 2D regular grid interpolation (Pint-aware)
- `interp2d_scattered(pts_xy, vals, xq, yq, kernel="thin_plate_spline")` — 2D RBF scattered interpolation
- `dblquad_num(fn, x1, x2, y1, y2)` — 2D numerical quadrature `iint fn(x, y) dy dx` (Pint-aware)
- `find_peaks_sig(v, min_height=None, min_dist=1)` — `[index, value]` peak table via `scipy.signal.find_peaks`
"""

from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
import pint
from scipy import integrate as sp_integrate
from scipy import interpolate as sp_interp
from scipy import linalg as sp_linalg
from scipy import signal as sp_signal

from openmath.engine import num_rust as _num_rust
from openmath.units import get_ureg, simplify_quantity


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _as_2d_float(A: Any) -> tuple[np.ndarray, pint.Unit | None]:
    if isinstance(A, pint.Quantity):
        arr = np.asarray(A.magnitude, dtype=float)
        u = A.units
    else:
        arr = np.asarray(A, dtype=float)
        u = None
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.ndim != 2 or arr.size == 0:
        raise ValueError("Expected a non-empty 2D numeric matrix.")
    return arr, u


def _as_1d_with_unit(v: Any, target_unit: pint.Unit | None = None) -> tuple[np.ndarray, pint.Unit | None]:
    if isinstance(v, pint.Quantity):
        if target_unit is not None:
            return np.asarray(v.to(target_unit).magnitude, dtype=float).ravel(), target_unit
        return np.asarray(v.magnitude, dtype=float).ravel(), v.units
    raw = np.asarray(v, dtype=object).ravel()
    if raw.size > 0 and isinstance(raw[0], pint.Quantity):
        u0 = target_unit if target_unit is not None else raw[0].units
        return np.array([float(x.to(u0).magnitude) for x in raw], dtype=float), u0
    return np.asarray(v, dtype=float).ravel(), target_unit


def _is_scalar_query(q: Any) -> bool:
    if isinstance(q, pint.Quantity):
        return not isinstance(q.magnitude, np.ndarray) or q.magnitude.ndim == 0
    return isinstance(q, (int, float, np.number)) and not isinstance(q, bool)


# ----------------------------------------------------------------------
# 1. Advanced Linear Algebra & Matrix Exponential
# ----------------------------------------------------------------------


def cholesky(A: Any) -> np.ndarray:
    """Compute lower-triangular Cholesky factor `L` such that `A = L @ L.T`."""
    arr, _ = _as_2d_float(A)
    if arr.shape[0] != arr.shape[1]:
        raise ValueError(f"cholesky requires a square matrix, got shape {arr.shape}.")
    if _num_rust.should_use_rust_num("auto"):
        return _num_rust.cholesky(arr, backend="rust")
    return np.asarray(sp_linalg.cholesky(arr, lower=True), dtype=float)


def svd_decomp(A: Any) -> list[np.ndarray]:
    """Compute full/economy Singular Value Decomposition returning `[U, s, Vt]` (`A = U @ diag(s) @ Vt`)."""
    arr, _ = _as_2d_float(A)
    if _num_rust.should_use_rust_num("auto"):
        U, s, Vt = _num_rust.svd(arr, full_matrices=False, backend="rust")
        return [U, s, Vt]
    U, s, Vt = sp_linalg.svd(arr, full_matrices=False)
    return [np.asarray(U, dtype=float), np.asarray(s, dtype=float), np.asarray(Vt, dtype=float)]


def pinv(A: Any) -> Any:
    """Compute Moore-Penrose pseudoinverse `A+` (inverts Pint units if present)."""
    arr, u = _as_2d_float(A)
    if _num_rust.should_use_rust_num("auto"):
        res = _num_rust.pinv(arr, backend="rust")
    else:
        res = np.asarray(sp_linalg.pinv(arr), dtype=float)
    if u is not None:
        return simplify_quantity(get_ureg().Quantity(res, 1 / u))
    return res


def nullspace(A: Any, tol: Any = None) -> np.ndarray:
    """Compute orthonormal basis matrix whose columns span the null space `A x = 0`."""
    arr, _ = _as_2d_float(A)
    if tol is None:
        ns = sp_linalg.null_space(arr)
    else:
        ns = sp_linalg.null_space(arr, rcond=float(_as_float(tol)))
    return np.asarray(ns, dtype=float)


def rank_mat(A: Any, tol: Any = None) -> int:
    """Compute numerical rank of matrix `A`."""
    arr, _ = _as_2d_float(A)
    tol_f = None if tol is None else float(_as_float(tol))
    if _num_rust.should_use_rust_num("auto"):
        return _num_rust.rank(arr, tol=tol_f, backend="rust")
    if tol_f is None:
        return int(np.linalg.matrix_rank(arr))
    return int(np.linalg.matrix_rank(arr, tol=tol_f))


def cond_num(A: Any, p: Any = 2) -> float:
    """Compute condition number of matrix `A` (default 2-norm)."""
    arr, _ = _as_2d_float(A)
    p_arg: Any = p
    if isinstance(p, str):
        p_l = p.strip().lower()
        p_arg = np.inf if p_l in ("inf", "infinity") else p_l
    elif isinstance(p, pint.Quantity):
        p_arg = _as_float(p)
    if _num_rust.should_use_rust_num("auto"):
        rust_kind = {2: "2", 1: "1", "fro": "fro", np.inf: "inf"}.get(p_arg)
        if rust_kind is not None:
            return _num_rust.cond(arr, kind=rust_kind, backend="rust")
    return float(np.linalg.cond(arr, p=p_arg))


def expm_mat(A: Any) -> np.ndarray:
    """Compute matrix exponential `exp(A)` via Pade approximation (`scipy.linalg.expm`)."""
    arr, _ = _as_2d_float(A)
    if arr.shape[0] != arr.shape[1]:
        raise ValueError(f"expm_mat requires a square matrix, got shape {arr.shape}.")
    return np.asarray(sp_linalg.expm(arr), dtype=float)


# ----------------------------------------------------------------------
# 2. 2D Surface / Map Interpolation (Pint-aware)
# ----------------------------------------------------------------------


def interp2d_grid(
    vx: Any,
    vy: Any,
    Z: Any,
    xq: Any,
    yq: Any,
    method: str = "cubic",
) -> Any:
    """2D interpolation on a rectilinear grid `(vx, vy, Z)` at query `(xq, yq)` with Pint units."""
    x_arr, x_u = _as_1d_with_unit(vx)
    y_arr, y_u = _as_1d_with_unit(vy)
    z_arr, z_u = _as_2d_float(Z)

    nx, ny = x_arr.size, y_arr.size
    if z_arr.shape == (ny, nx) and nx != ny:
        z_grid = z_arr.T
    elif z_arr.shape == (nx, ny):
        z_grid = z_arr
    else:
        raise ValueError(f"Z shape {z_arr.shape} is incompatible with grid sizes ({nx}, {ny}).")

    # Ensure strictly ascending axes for RegularGridInterpolator
    if nx > 1 and x_arr[0] > x_arr[-1]:
        x_arr = x_arr[::-1]
        z_grid = z_grid[::-1, :]
    if ny > 1 and y_arr[0] > y_arr[-1]:
        y_arr = y_arr[::-1]
        z_grid = z_grid[:, ::-1]

    meth = str(method or "cubic").strip().lower()
    if meth == "cubic" and (nx < 4 or ny < 4):
        meth = "linear"
    if meth not in ("linear", "nearest", "slinear", "cubic", "quintic"):
        raise ValueError(f"Unsupported interp2d_grid method: {method!r}")

    rgi = sp_interp.RegularGridInterpolator((x_arr, y_arr), z_grid, method=meth, bounds_error=False, fill_value=None)

    scalar_q = _is_scalar_query(xq) and _is_scalar_query(yq)
    xq_arr, _ = _as_1d_with_unit(xq, target_unit=x_u)
    yq_arr, _ = _as_1d_with_unit(yq, target_unit=y_u)
    if xq_arr.size != yq_arr.size:
        raise ValueError(f"Query lengths mismatch: len(xq)={xq_arr.size} vs len(yq)={yq_arr.size}.")

    pts = np.column_stack([xq_arr, yq_arr])
    res = np.asarray(rgi(pts), dtype=float)
    ureg = get_ureg()
    if scalar_q:
        val = float(res[0])
        return ureg.Quantity(val, z_u) if z_u is not None else val
    return ureg.Quantity(res, z_u) if z_u is not None else res


def interp2d_scattered(
    pts_xy: Any,
    vals: Any,
    xq: Any,
    yq: Any,
    kernel: str = "thin_plate_spline",
) -> Any:
    """2D scattered-point interpolation via `scipy.interpolate.RBFInterpolator` (Pint-aware)."""
    pts_arr, xy_u = _as_2d_float(pts_xy)
    if pts_arr.shape[1] != 2:
        raise ValueError(f"interp2d_scattered expects (N, 2) points matrix, got shape {pts_arr.shape}.")
    v_arr, v_u = _as_1d_with_unit(vals)
    if v_arr.size != pts_arr.shape[0]:
        raise ValueError(f"Point count {pts_arr.shape[0]} does not match values length {v_arr.size}.")

    rbf = sp_interp.RBFInterpolator(pts_arr, v_arr, kernel=str(kernel or "thin_plate_spline").strip().lower())

    scalar_q = _is_scalar_query(xq) and _is_scalar_query(yq)
    xq_arr, _ = _as_1d_with_unit(xq, target_unit=xy_u)
    yq_arr, _ = _as_1d_with_unit(yq, target_unit=xy_u)
    if xq_arr.size != yq_arr.size:
        raise ValueError(f"Query lengths mismatch: len(xq)={xq_arr.size} vs len(yq)={yq_arr.size}.")

    q_pts = np.column_stack([xq_arr, yq_arr])
    res = np.asarray(rbf(q_pts), dtype=float)
    ureg = get_ureg()
    if scalar_q:
        val = float(res[0])
        return ureg.Quantity(val, v_u) if v_u is not None else val
    return ureg.Quantity(res, v_u) if v_u is not None else res


# ----------------------------------------------------------------------
# 3. 2D Numerical Integration (`dblquad_num`, Pint-aware)
# ----------------------------------------------------------------------


def dblquad_num(
    fn: Callable[[Any, Any], Any],
    x1: Any,
    x2: Any,
    y1: Any,
    y2: Any,
) -> Any:
    """Compute 2D double integral `iint_{x1..x2, y1..y2} fn(x, y) dy dx` via `scipy.integrate.dblquad`."""
    if not callable(fn):
        raise TypeError("dblquad_num expects a callable function `fn(x, y)`.")
    ureg = get_ureg()

    x_u = x1.units if isinstance(x1, pint.Quantity) else (x2.units if isinstance(x2, pint.Quantity) else None)
    y_u = y1.units if isinstance(y1, pint.Quantity) else (y2.units if isinstance(y2, pint.Quantity) else None)
    xa = float(x1.to(x_u).magnitude) if x_u is not None and isinstance(x1, pint.Quantity) else float(x1)
    xb = float(x2.to(x_u).magnitude) if x_u is not None and isinstance(x2, pint.Quantity) else float(x2)
    ya = float(y1.to(y_u).magnitude) if y_u is not None and isinstance(y1, pint.Quantity) else float(y1)
    yb = float(y2.to(y_u).magnitude) if y_u is not None and isinstance(y2, pint.Quantity) else float(y2)

    xm = 0.5 * (xa + xb)
    ym = 0.5 * (ya + yb)
    probe_x = ureg.Quantity(xm, x_u) if x_u is not None else xm
    probe_y = ureg.Quantity(ym, y_u) if y_u is not None else ym
    probe_z = fn(probe_x, probe_y)
    z_u = probe_z.units if isinstance(probe_z, pint.Quantity) else None

    def _integrand(yv: float, xv: float) -> float:
        ax = ureg.Quantity(xv, x_u) if x_u is not None else xv
        ay = ureg.Quantity(yv, y_u) if y_u is not None else yv
        zv = fn(ax, ay)
        if z_u is not None and isinstance(zv, pint.Quantity):
            return float(zv.to(z_u).magnitude)
        return _as_float(zv)

    val, _err = sp_integrate.dblquad(_integrand, xa, xb, ya, yb, epsabs=1e-7, epsrel=1e-6)

    comb_u = None
    for u_part in (z_u, x_u, y_u):
        if u_part is not None:
            comb_u = u_part if comb_u is None else (comb_u * u_part)
    if comb_u is not None:
        return simplify_quantity(ureg.Quantity(float(val), comb_u))
    return float(val)


# ----------------------------------------------------------------------
# 4. Signal / Spectrum Peak Detector (`find_peaks_sig`)
# ----------------------------------------------------------------------


def find_peaks_sig(
    v: Any,
    min_height: Any = None,
    min_dist: Any = 1,
) -> np.ndarray:
    """Detect local maxima in 1D signal `v` via `scipy.signal.find_peaks`.

    Returns `(n_peaks, 2)` float64 matrix `[index, peak_value]` in the units of `v`.
    """
    arr, v_u = _as_1d_with_unit(v)
    if arr.size < 3:
        return np.zeros((0, 2), dtype=float)

    kwargs: dict[str, Any] = {}
    if min_height is not None:
        if isinstance(min_height, pint.Quantity) and v_u is not None:
            kwargs["height"] = float(min_height.to(v_u).magnitude)
        else:
            kwargs["height"] = _as_float(min_height)
    dist = max(1, int(round(_as_float(min_dist))))
    kwargs["distance"] = dist

    idxs, _props = sp_signal.find_peaks(arr, **kwargs)
    if idxs.size == 0:
        return np.zeros((0, 2), dtype=float)
    return np.column_stack([idxs.astype(float), arr[idxs].astype(float)])


def make_linalg_advanced_builtins() -> dict[str, Any]:
    """Return advanced linear algebra, 2D interpolation, 2D quadrature, and peak-finding built-ins."""
    return {
        "cholesky": cholesky,
        "svd_decomp": svd_decomp,
        "pinv": pinv,
        "nullspace": nullspace,
        "rank_mat": rank_mat,
        "cond_num": cond_num,
        "expm_mat": expm_mat,
        "interp2d_grid": interp2d_grid,
        "interp2d_scattered": interp2d_scattered,
        "dblquad_num": dblquad_num,
        "find_peaks_sig": find_peaks_sig,
    }

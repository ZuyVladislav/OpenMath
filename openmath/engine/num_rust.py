"""Native Rust/PyO3 engineering numerical core (`openmath_num`, Apache-2.0, `#![forbid(unsafe_code)]`)
with transparent SciPy/NumPy fallback.

Environment controls:
- `OPENMATH_NUM_BACKEND`: `"auto"` (default), `"rust"`, or `"scipy"`
- `OPENMATH_REQUIRE_RUST_NUM`: `"1"` to fail closed if the native `openmath_num` extension is unavailable
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from scipy import fft as sp_fft
from scipy import integrate as sp_integrate
from scipy import interpolate as sp_interp
from scipy import linalg as sp_linalg
from scipy import optimize as sp_optimize
from scipy import signal as sp_signal
from scipy import special as sp_special
from scipy import stats as sp_stats

try:
    import openmath_num as _rust_num  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional native wheel fallback
    _rust_num = None


def is_rust_num_available() -> bool:
    """Return True when the native Rust `openmath_num` PyO3 extension is loaded."""
    return _rust_num is not None


def _require_rust_env() -> bool:
    return os.environ.get("OPENMATH_REQUIRE_RUST_NUM", "").strip() == "1"


def should_use_rust_num(backend: str = "auto") -> bool:
    """Decide whether to route numerical computation through native Rust `openmath_num`."""
    req = (backend or "auto").strip().lower()
    if req in ("scipy", "python", "numpy"):
        return False
    if req in ("rust", "rust_num", "native"):
        if _rust_num is None:
            raise RuntimeError("Native Rust openmath_num backend requested but not installed.")
        return True
    if req != "auto":
        raise ValueError(
            f"Unknown numerical backend {backend!r} (expected 'auto', 'rust', or 'scipy')."
        )
    env_override = os.environ.get("OPENMATH_NUM_BACKEND", "auto").strip().lower()
    if env_override in ("scipy", "python", "numpy"):
        if _require_rust_env():
            raise RuntimeError(
                "OPENMATH_REQUIRE_RUST_NUM=1 conflicts with OPENMATH_NUM_BACKEND=scipy."
            )
        return False
    if env_override in ("rust", "rust_num", "native") or _require_rust_env():
        if _rust_num is None:
            raise RuntimeError("Native Rust openmath_num backend is required but not installed.")
        return True
    return _rust_num is not None


def num_backend_info() -> dict[str, Any]:
    """Return metadata about the active numerical backend."""
    env_override = os.environ.get("OPENMATH_NUM_BACKEND", "auto").strip().lower()
    require_rust = _require_rust_env()
    if _rust_num is not None and env_override not in ("scipy", "python", "numpy"):
        try:
            info = json.loads(_rust_num.engine_info_json())
        except (ValueError, TypeError, RuntimeError):
            info = {"name": "openmath_num", "license": "Apache-2.0", "unsafe_code": "forbidden"}
        return {
            "backend": "rust_num",
            "available": True,
            "require_rust": require_rust,
            "info": info,
        }
    return {
        "backend": "scipy",
        "available": _rust_num is not None,
        "require_rust": require_rust,
        "info": {
            "name": "openmath_scipy_fallback",
            "license": "Apache-2.0",
            "modules": [
                "linalg",
                "ode",
                "roots",
                "optimize",
                "integrate",
                "interp",
                "fft",
                "special",
                "stats",
            ],
        },
    }


def _pack_f64(arr: Any) -> bytes:
    return np.ascontiguousarray(arr, dtype="<f8").tobytes()


def _pack_c64(arr: Any) -> bytes:
    return np.ascontiguousarray(arr, dtype="<c16").tobytes()


def _unpack_f64(raw: bytes, shape: tuple[int, ...] | None = None) -> np.ndarray:
    arr = np.frombuffer(raw, dtype="<f8").copy()
    return arr.reshape(shape) if shape is not None else arr


def _unpack_c64(raw: bytes, shape: tuple[int, ...] | None = None) -> np.ndarray:
    arr = np.frombuffer(raw, dtype="<c16").copy()
    return arr.reshape(shape) if shape is not None else arr


# ---------------------------------------------------------------------------
# 1. Linear Algebra
# ---------------------------------------------------------------------------


def solve(
    A: Any,
    b: Any,
    *,
    residual_tol: float = 1e-6,
    backend: str = "auto",
) -> np.ndarray:
    """Solve linear system `A x = b` (real or complex) with row-wise Re/Im residual checks."""
    arr_a = np.asarray(A)
    arr_b = np.asarray(b)
    is_cplx = np.iscomplexobj(arr_a) or np.iscomplexobj(arr_b)
    if should_use_rust_num(backend):
        if arr_a.ndim != 2 or arr_a.shape[0] != arr_a.shape[1]:
            raise ValueError(f"solve requires a square matrix, got shape {arr_a.shape}")
        n = int(arr_a.shape[0])
        if is_cplx:
            if arr_b.ndim == 1:
                raw = _rust_num.linalg_solve_complex_bytes(
                    _pack_c64(arr_a), n, _pack_c64(arr_b), float(residual_tol)
                )
                return _unpack_c64(raw, (n,))
            cols = [
                _unpack_c64(
                    _rust_num.linalg_solve_complex_bytes(
                        _pack_c64(arr_a), n, _pack_c64(arr_b[:, j]), float(residual_tol)
                    ),
                    (n,),
                )
                for j in range(arr_b.shape[1])
            ]
            return np.column_stack(cols)
        if arr_b.ndim == 1:
            raw = _rust_num.linalg_solve_bytes(
                _pack_f64(arr_a), n, _pack_f64(arr_b), float(residual_tol)
            )
            return _unpack_f64(raw, (n,))
        k = int(arr_b.shape[1])
        raw = _rust_num.linalg_solve_multi_bytes(
            _pack_f64(arr_a), n, _pack_f64(arr_b), k, float(residual_tol)
        )
        return _unpack_f64(raw, (n, k))
    return np.asarray(sp_linalg.solve(arr_a, arr_b))


def det(A: Any, *, backend: str = "auto") -> float | complex:
    arr = np.asarray(A)
    if should_use_rust_num(backend):
        n = int(arr.shape[0])
        if np.iscomplexobj(arr):
            re, im = _rust_num.linalg_det_complex_bytes(_pack_c64(arr), n)
            return complex(re, im)
        return float(_rust_num.linalg_det_bytes(_pack_f64(arr), n))
    val = sp_linalg.det(arr)
    return complex(val) if np.iscomplexobj(arr) else float(val)


def inv(A: Any, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        n = int(arr.shape[0])
        return _unpack_f64(_rust_num.linalg_inv_bytes(_pack_f64(arr), n), (n, n))
    return np.asarray(sp_linalg.inv(arr), dtype=float)


def cholesky(A: Any, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        n = int(arr.shape[0])
        return _unpack_f64(_rust_num.linalg_cholesky_bytes(_pack_f64(arr), n), (n, n))
    return np.asarray(sp_linalg.cholesky(arr, lower=True), dtype=float)


def qr(A: Any, *, reduced: bool = True, backend: str = "auto") -> tuple[np.ndarray, np.ndarray]:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        m, n = int(arr.shape[0]), int(arr.shape[1])
        res = _rust_num.linalg_qr_bytes(_pack_f64(arr), m, n, bool(reduced))
        q = _unpack_f64(res["q"], tuple(res["q_shape"]))
        r = _unpack_f64(res["r"], tuple(res["r_shape"]))
        return q, r
    q, r = sp_linalg.qr(arr, mode="economic" if reduced else "full")
    return np.asarray(q, dtype=float), np.asarray(r, dtype=float)


def svd(
    A: Any, *, full_matrices: bool = False, backend: str = "auto"
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        m, n = int(arr.shape[0]), int(arr.shape[1])
        res = _rust_num.linalg_svd_bytes(_pack_f64(arr), m, n, bool(full_matrices))
        u = _unpack_f64(res["u"], tuple(res["u_shape"]))
        s = _unpack_f64(res["s"])
        vt = _unpack_f64(res["vt"], tuple(res["vt_shape"]))
        return u, s, vt
    u, s, vt = sp_linalg.svd(arr, full_matrices=full_matrices)
    return np.asarray(u, dtype=float), np.asarray(s, dtype=float), np.asarray(vt, dtype=float)


def lstsq(
    A: Any,
    b: Any,
    *,
    rcond: float | None = None,
    require_consistent: bool = False,
    tol: float = 1e-6,
    backend: str = "auto",
) -> dict[str, Any]:
    arr_a = np.asarray(A, dtype=float)
    arr_b = np.asarray(b, dtype=float).ravel()
    if should_use_rust_num(backend):
        m, n = int(arr_a.shape[0]), int(arr_a.shape[1])
        res = _rust_num.linalg_lstsq_bytes(
            _pack_f64(arr_a), m, n, _pack_f64(arr_b), rcond, bool(require_consistent), float(tol)
        )
        return {
            "x": _unpack_f64(res["x"], (n,)),
            "residual_norm": float(res["residual_norm"]),
            "max_row_residual": float(res["max_row_residual"]),
            "rank": int(res["rank"]),
            "singular_values": _unpack_f64(res["singular_values"]),
        }
    x, _, rank_v, s = sp_linalg.lstsq(arr_a, arr_b, cond=rcond)
    r = arr_a @ x - arr_b
    return {
        "x": np.asarray(x, dtype=float),
        "residual_norm": float(np.linalg.norm(r)),
        "max_row_residual": float(np.max(np.abs(r))) if r.size else 0.0,
        "rank": int(rank_v),
        "singular_values": np.asarray(s, dtype=float),
    }


def eigh(A: Any, *, backend: str = "auto") -> tuple[np.ndarray, np.ndarray]:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        n = int(arr.shape[0])
        res = _rust_num.linalg_eigh_bytes(_pack_f64(arr), n)
        return _unpack_f64(res["values"], (n,)), _unpack_f64(res["vectors"], (n, n))
    vals, vecs = sp_linalg.eigh(arr)
    return np.asarray(vals, dtype=float), np.asarray(vecs, dtype=float)


def eig(A: Any, *, backend: str = "auto") -> tuple[np.ndarray, np.ndarray]:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        n = int(arr.shape[0])
        res = _rust_num.linalg_eig_bytes(_pack_f64(arr), n)
        return _unpack_c64(res["values"], (n,)), _unpack_c64(res["vectors"], (n, n))
    vals, vecs = sp_linalg.eig(arr)
    return np.asarray(vals, dtype=complex), np.asarray(vecs, dtype=complex)


def cond(A: Any, kind: str = "2", *, backend: str = "auto") -> float:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        m, n = int(arr.shape[0]), int(arr.shape[1])
        return float(_rust_num.linalg_cond_bytes(_pack_f64(arr), m, n, str(kind)))
    p_map: dict[str, Any] = {"2": 2, "1": 1, "inf": np.inf, "fro": "fro"}
    return float(np.linalg.cond(arr, p=p_map.get(str(kind).lower(), 2)))


def rank(A: Any, tol: float | None = None, *, backend: str = "auto") -> int:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        m, n = int(arr.shape[0]), int(arr.shape[1])
        return int(_rust_num.linalg_rank_bytes(_pack_f64(arr), m, n, tol))
    return int(np.linalg.matrix_rank(arr, tol=tol))


def pinv(A: Any, rcond: float | None = None, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        m, n = int(arr.shape[0]), int(arr.shape[1])
        return _unpack_f64(_rust_num.linalg_pinv_bytes(_pack_f64(arr), m, n, rcond), (n, m))
    if rcond is None:
        return np.asarray(sp_linalg.pinv(arr), dtype=float)
    return np.asarray(sp_linalg.pinv(arr, rtol=rcond), dtype=float)


def norm(A: Any, kind: str = "fro", *, backend: str = "auto") -> float:
    arr = np.asarray(A, dtype=float)
    if should_use_rust_num(backend):
        m, n = int(arr.shape[0]), int(arr.shape[1])
        return float(_rust_num.linalg_norm_bytes(_pack_f64(arr), m, n, str(kind)))
    k = str(kind).lower()
    if k == "max":
        return float(np.max(np.abs(arr)))
    p_map: dict[str, Any] = {"fro": "fro", "1": 1, "2": 2, "inf": np.inf, "nuc": "nuc"}
    return float(np.linalg.norm(arr, ord=p_map.get(k, "fro")))


# ---------------------------------------------------------------------------
# 2. ODE Solvers (RK45, DOP853, Radau, BDF)
# ---------------------------------------------------------------------------


def solve_ivp(
    fun: Callable[[float, Any], Any] | Sequence[str],
    t_span: tuple[float, float],
    y0: Sequence[float],
    *,
    method: str = "RK45",
    rtol: float = 1e-6,
    atol: float | Sequence[float] = 1e-9,
    max_step: float = math.inf,
    first_step: float | None = None,
    t_eval: Sequence[float] | None = None,
    max_steps: int = 200_000,
    jac: Callable[[float, Any], Any] | None = None,
    events: Sequence[Any] | None = None,
    var_names: Sequence[str] | None = None,
    backend: str = "auto",
) -> dict[str, Any]:
    """Solve ODE IVP `dy/dt = fun(t, y)` via native Rust (`RK45`, `DOP853`, `Radau`, `BDF`)
    or SciPy fallback.

    Pass `fun` as a list of expression strings (e.g. `["y1", "1000*(1-y0^2)*y1 - y0"]`) to
    execute the entire adaptive integrator natively in Rust with the GIL released.
    """
    y0_list = [float(v) for v in y0]
    atol_list = [float(atol)] if isinstance(atol, (int, float)) else [float(v) for v in atol]
    t_eval_list = [float(v) for v in t_eval] if t_eval is not None else None
    t0, t1 = float(t_span[0]), float(t_span[1])

    is_expr = isinstance(fun, (list, tuple)) and all(isinstance(s, str) for s in fun)
    if should_use_rust_num(backend):
        if is_expr:
            ev_specs = None
            if events is not None:
                ev_specs = [(str(e[0]), bool(e[1]), float(e[2])) for e in events]
            raw = _rust_num.ode_solve_expr(
                list(fun),
                t0,
                t1,
                y0_list,
                method=method,
                rtol=float(rtol),
                atol=atol_list,
                max_step=float(max_step),
                first_step=first_step,
                t_eval=t_eval_list,
                max_steps=int(max_steps),
                events=ev_specs,
                var_names=list(var_names) if var_names is not None else None,
            )
        else:
            ev_py = None
            if events is not None:
                ev_py = []
                for ev in events:
                    if isinstance(ev, tuple):
                        ev_py.append((ev[0], bool(ev[1]), float(ev[2])))
                    else:
                        ev_py.append(
                            (
                                ev,
                                bool(getattr(ev, "terminal", False)),
                                float(getattr(ev, "direction", 0.0)),
                            )
                        )
            raw = _rust_num.ode_solve_py(
                fun,
                t0,
                t1,
                y0_list,
                method=method,
                rtol=float(rtol),
                atol=atol_list,
                max_step=float(max_step),
                first_step=first_step,
                t_eval=t_eval_list,
                max_steps=int(max_steps),
                jac_fn=jac,
                events=ev_py,
            )
        n_pts = int(raw["n_points"])
        dim = int(raw["dim"])
        t_arr = _unpack_f64(raw["t"], (n_pts,))
        # Match SciPy convention: y has shape (dim, n_points)
        y_arr = _unpack_f64(raw["y"], (n_pts, dim)).T
        return {
            "backend": "rust_num",
            "method": str(raw["method"]),
            "t": t_arr,
            "y": y_arr,
            "t_events": [np.asarray(te, dtype=float) for te in raw["t_events"]],
            "y_events": [np.asarray(ye, dtype=float) for ye in raw["y_events"]],
            "nfev": int(raw["nfev"]),
            "njev": int(raw["njev"]),
            "nlu": int(raw["nlu"]),
            "nsteps": int(raw["nsteps"]),
            "status": int(raw["status"]),
            "success": bool(raw["success"]),
            "message": str(raw["message"]),
        }

    if is_expr:
        raise ValueError("Expression-based ODE requires the native Rust openmath_num backend.")
    kwargs: dict[str, Any] = {
        "method": method,
        "rtol": rtol,
        "atol": atol,
        "max_step": max_step,
        "t_eval": t_eval_list,
    }
    if first_step is not None:
        kwargs["first_step"] = first_step
    if jac is not None:
        kwargs["jac"] = jac
    if events is not None:
        kwargs["events"] = events
    sol = sp_integrate.solve_ivp(fun, (t0, t1), y0_list, **kwargs)
    return {
        "backend": "scipy",
        "method": method,
        "t": np.asarray(sol.t, dtype=float),
        "y": np.asarray(sol.y, dtype=float),
        "t_events": list(sol.t_events) if sol.t_events is not None else [],
        "y_events": list(sol.y_events) if sol.y_events is not None else [],
        "nfev": int(sol.nfev),
        "njev": int(sol.njev),
        "nlu": int(sol.nlu),
        "nsteps": int(len(sol.t) - 1),
        "status": int(sol.status),
        "success": bool(sol.success),
        "message": str(sol.message),
    }


# ---------------------------------------------------------------------------
# 3. Roots & Nonlinear Systems
# ---------------------------------------------------------------------------


def brentq(
    f: Callable[[float], float] | str,
    a: float,
    b: float,
    *,
    var: str = "x",
    xtol: float = 1e-12,
    rtol: float = 1e-12,
    maxiter: int = 200,
    backend: str = "auto",
) -> float:
    if should_use_rust_num(backend):
        if isinstance(f, str):
            res = _rust_num.brentq_expr(f, var, float(a), float(b), float(xtol), float(rtol), int(maxiter))
        else:
            res = _rust_num.brentq_py(f, float(a), float(b), float(xtol), float(rtol), int(maxiter))
        return float(res["root"])
    if isinstance(f, str):
        raise TypeError("Expression-based brentq requires native Rust openmath_num.")
    return float(sp_optimize.brentq(f, a, b, xtol=xtol, rtol=rtol, maxiter=maxiter))


def bisect(
    f: Callable[[float], float],
    a: float,
    b: float,
    *,
    xtol: float = 1e-12,
    rtol: float = 1e-12,
    maxiter: int = 200,
    backend: str = "auto",
) -> float:
    if should_use_rust_num(backend):
        res = _rust_num.bisect_py(f, float(a), float(b), float(xtol), float(rtol), int(maxiter))
        return float(res["root"])
    return float(sp_optimize.bisect(f, a, b, xtol=xtol, rtol=rtol, maxiter=maxiter))


def newton(
    f: Callable[[float], float],
    x0: float,
    *,
    fprime: Callable[[float], float] | None = None,
    fprime2: Callable[[float], float] | None = None,
    tol: float = 1e-12,
    maxiter: int = 100,
    backend: str = "auto",
) -> float:
    if should_use_rust_num(backend):
        if fprime2 is not None:
            res = _rust_num.halley_py(f, float(x0), fprime, fprime2, float(tol), int(maxiter))
        else:
            res = _rust_num.newton_py(f, float(x0), fprime, float(tol), int(maxiter))
        return float(res["root"])
    return float(sp_optimize.newton(f, x0, fprime=fprime, fprime2=fprime2, tol=tol, maxiter=maxiter))


def poly_roots(coeffs: Sequence[float], *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(coeffs, dtype=float).ravel()
    if should_use_rust_num(backend):
        return _unpack_c64(_rust_num.poly_roots_bytes(_pack_f64(arr)))
    return np.asarray(np.roots(arr), dtype=complex)


def hybr(
    fun: Callable[[Any], Any] | Sequence[str],
    x0: Sequence[float],
    *,
    vars: Sequence[str] | None = None,
    tol: float = 1e-10,
    maxiter: int = 500,
    backend: str = "auto",
) -> dict[str, Any]:
    x0_list = [float(v) for v in x0]
    if should_use_rust_num(backend):
        if isinstance(fun, (list, tuple)) and all(isinstance(s, str) for s in fun):
            vnames = list(vars) if vars is not None else [f"x{i}" for i in range(len(x0_list))]
            return dict(_rust_num.hybr_expr(list(fun), vnames, x0_list, float(tol), int(maxiter)))
        return dict(_rust_num.hybr_py(fun, x0_list, float(tol), int(maxiter)))
    res = sp_optimize.root(fun, x0_list, method="hybr", tol=tol)
    return {
        "x": list(res.x),
        "residual": list(res.fun),
        "max_abs_residual": float(np.max(np.abs(res.fun))),
        "converged": bool(res.success),
    }


def least_squares(
    fun: Callable[[Any], Any] | Sequence[str],
    x0: Sequence[float],
    *,
    vars: Sequence[str] | None = None,
    ftol: float = 1e-10,
    xtol: float = 1e-10,
    gtol: float = 1e-10,
    maxiter: int = 500,
    backend: str = "auto",
) -> dict[str, Any]:
    x0_list = [float(v) for v in x0]
    if should_use_rust_num(backend):
        if isinstance(fun, (list, tuple)) and all(isinstance(s, str) for s in fun):
            vnames = list(vars) if vars is not None else [f"x{i}" for i in range(len(x0_list))]
            return dict(
                _rust_num.lm_expr(
                    list(fun), vnames, x0_list, float(ftol), float(xtol), float(gtol), int(maxiter)
                )
            )
        return dict(
            _rust_num.lm_py(fun, x0_list, float(ftol), float(xtol), float(gtol), int(maxiter))
        )
    res = sp_optimize.least_squares(fun, x0_list, method="lm", ftol=ftol, xtol=xtol, gtol=gtol)
    return {
        "x": list(res.x),
        "residual": list(res.fun),
        "cost": float(res.cost),
        "converged": bool(res.success),
    }


# ---------------------------------------------------------------------------
# 4. Optimization (Nelder-Mead, L-BFGS-B, SLSQP)
# ---------------------------------------------------------------------------


def minimize(
    fun: Callable[[Any], float] | str,
    x0: Sequence[float],
    *,
    method: str = "L-BFGS-B",
    vars: Sequence[str] | None = None,
    bounds: Sequence[tuple[float | None, float | None]] | None = None,
    eq: Callable[[Any], Sequence[float]] | Sequence[str] | None = None,
    ineq: Callable[[Any], Sequence[float]] | Sequence[str] | None = None,
    ftol: float = 1e-11,
    xtol: float = 1e-10,
    gtol: float = 1e-9,
    constraint_tol: float = 1e-7,
    maxiter: int = 1_000,
    backend: str = "auto",
) -> dict[str, Any]:
    x0_list = [float(v) for v in x0]
    norm_bounds = None
    if bounds is not None:
        norm_bounds = [
            (
                -math.inf if lo is None else float(lo),
                math.inf if hi is None else float(hi),
            )
            for lo, hi in bounds
        ]
    if should_use_rust_num(backend):
        if isinstance(fun, str):
            vnames = list(vars) if vars is not None else [f"x{i}" for i in range(len(x0_list))]
            return dict(
                _rust_num.minimize_expr(
                    fun,
                    vnames,
                    x0_list,
                    method=method,
                    bounds=norm_bounds,
                    eq_exprs=list(eq) if isinstance(eq, (list, tuple)) else None,
                    ineq_exprs=list(ineq) if isinstance(ineq, (list, tuple)) else None,
                    ftol=float(ftol),
                    xtol=float(xtol),
                    gtol=float(gtol),
                    constraint_tol=float(constraint_tol),
                    maxiter=int(maxiter),
                )
            )
        return dict(
            _rust_num.minimize_py(
                fun,
                x0_list,
                method=method,
                bounds=norm_bounds,
                eq_fn=eq if callable(eq) else None,
                ineq_fn=ineq if callable(ineq) else None,
                ftol=float(ftol),
                xtol=float(xtol),
                gtol=float(gtol),
                constraint_tol=float(constraint_tol),
                maxiter=int(maxiter),
            )
        )

    cons = []
    if callable(eq):
        cons.append({"type": "eq", "fun": eq})
    if callable(ineq):
        cons.append({"type": "ineq", "fun": ineq})
    res = sp_optimize.minimize(
        fun,
        x0_list,
        method=method,
        bounds=bounds,
        constraints=cons if cons else (),
        options={"maxiter": maxiter},
    )
    return {
        "x": list(res.x),
        "fun": float(res.fun),
        "converged": bool(res.success),
        "message": str(res.message),
    }


# ---------------------------------------------------------------------------
# 5. Quadrature & Integration
# ---------------------------------------------------------------------------


def quad(
    f: Callable[[float], float] | str,
    a: float,
    b: float,
    *,
    var: str = "x",
    epsabs: float = 1.49e-8,
    epsrel: float = 1.49e-8,
    limit: int = 200,
    rule: str = "g10k21",
    points: Sequence[float] | None = None,
    backend: str = "auto",
) -> tuple[float, float]:
    pts = [float(p) for p in points] if points is not None else None
    if should_use_rust_num(backend):
        if isinstance(f, str):
            res = _rust_num.quad_expr(
                f, var, float(a), float(b), float(epsabs), float(epsrel), int(limit), rule, pts
            )
        else:
            res = _rust_num.quad_py(
                f, float(a), float(b), float(epsabs), float(epsrel), int(limit), rule, pts
            )
        return float(res["value"]), float(res["abserr"])
    val, err = sp_integrate.quad(f, a, b, epsabs=epsabs, epsrel=epsrel, limit=limit, points=pts)
    return float(val), float(err)


def dblquad(
    f: Callable[[float, float], float] | str,
    a: float,
    b: float,
    y_low: Callable[[float], float] | str,
    y_high: Callable[[float], float] | str,
    *,
    x_var: str = "x",
    y_var: str = "y",
    epsabs: float = 1.49e-8,
    epsrel: float = 1.49e-8,
    limit: int = 100,
    backend: str = "auto",
) -> tuple[float, float]:
    if should_use_rust_num(backend) and isinstance(f, str):
        res = _rust_num.dblquad_expr(
            f,
            x_var,
            y_var,
            float(a),
            float(b),
            str(y_low),
            str(y_high),
            float(epsabs),
            float(epsrel),
            int(limit),
        )
        return float(res["value"]), float(res["abserr"])
    val, err = sp_integrate.dblquad(
        lambda y, x: f(x, y), a, b, y_low, y_high, epsabs=epsabs, epsrel=epsrel
    )
    return float(val), float(err)


def trapezoid(y: Any, x: Any = None, dx: float = 1.0, *, backend: str = "auto") -> float:
    ya = np.asarray(y, dtype=float).ravel()
    if should_use_rust_num(backend):
        xb = _pack_f64(np.asarray(x, dtype=float).ravel()) if x is not None else None
        return float(_rust_num.trapezoid_bytes(_pack_f64(ya), xb, float(dx)))
    return float(sp_integrate.trapezoid(ya, x=x, dx=dx))


def simpson(y: Any, x: Any = None, dx: float = 1.0, *, backend: str = "auto") -> float:
    ya = np.asarray(y, dtype=float).ravel()
    if should_use_rust_num(backend):
        xb = _pack_f64(np.asarray(x, dtype=float).ravel()) if x is not None else None
        return float(_rust_num.simpson_bytes(_pack_f64(ya), xb, float(dx)))
    return float(sp_integrate.simpson(ya, x=x, dx=dx))


# ---------------------------------------------------------------------------
# 6. Interpolation (1D & 2D)
# ---------------------------------------------------------------------------


def interp1d(
    x: Any,
    y: Any,
    xq: Any,
    *,
    kind: str = "cubic",
    bc: str = "not-a-knot",
    bc_left: float = 0.0,
    bc_right: float = 0.0,
    deriv: int = 0,
    extrapolate: bool = True,
    backend: str = "auto",
) -> np.ndarray:
    xa = np.asarray(x, dtype=float).ravel()
    ya = np.asarray(y, dtype=float).ravel()
    xqa = np.asarray(xq, dtype=float).ravel()
    if should_use_rust_num(backend):
        raw = _rust_num.interp1d_bytes(
            kind,
            _pack_f64(xa),
            _pack_f64(ya),
            _pack_f64(xqa),
            bc,
            float(bc_left),
            float(bc_right),
            int(deriv),
            bool(extrapolate),
        )
        return _unpack_f64(raw, xqa.shape)
    k = kind.lower()
    if k == "linear":
        fn = sp_interp.interp1d(xa, ya, kind="linear", fill_value="extrapolate" if extrapolate else (ya[0], ya[-1]), bounds_error=False)
        return np.asarray(fn(xqa), dtype=float)
    if k == "pchip":
        sp = sp_interp.PchipInterpolator(xa, ya)
        return np.asarray(sp(xqa, deriv) if deriv else sp(xqa), dtype=float)
    if k in ("akima", "makima"):
        sp = sp_interp.Akima1DInterpolator(xa, ya, method="makima" if k == "makima" else "akima")
        return np.asarray(sp(xqa, deriv) if deriv else sp(xqa), dtype=float)
    bc_arg: Any = bc
    if bc == "clamped":
        bc_arg = ((1, bc_left), (1, bc_right))
    sp = sp_interp.CubicSpline(xa, ya, bc_type=bc_arg)
    return np.asarray(sp(xqa, deriv) if deriv else sp(xqa), dtype=float)


def spline_integrate(
    x: Any,
    y: Any,
    a: float,
    b: float,
    *,
    bc: str = "not-a-knot",
    bc_left: float = 0.0,
    bc_right: float = 0.0,
    backend: str = "auto",
) -> float:
    xa = np.asarray(x, dtype=float).ravel()
    ya = np.asarray(y, dtype=float).ravel()
    if should_use_rust_num(backend):
        return float(
            _rust_num.spline_integrate_bytes(
                _pack_f64(xa), _pack_f64(ya), float(a), float(b), bc, float(bc_left), float(bc_right)
            )
        )
    bc_arg: Any = ((1, bc_left), (1, bc_right)) if bc == "clamped" else bc
    return float(sp_interp.CubicSpline(xa, ya, bc_type=bc_arg).integrate(a, b))


def interp2d(
    xs: Any,
    ys: Any,
    Z: Any,
    xq: Any,
    yq: Any,
    *,
    kind: str = "bicubic",
    backend: str = "auto",
) -> np.ndarray:
    xsa = np.asarray(xs, dtype=float).ravel()
    ysa = np.asarray(ys, dtype=float).ravel()
    za = np.asarray(Z, dtype=float)
    xqa = np.asarray(xq, dtype=float).ravel()
    yqa = np.asarray(yq, dtype=float).ravel()
    if should_use_rust_num(backend):
        raw = _rust_num.interp2d_bytes(
            kind, _pack_f64(xsa), _pack_f64(ysa), _pack_f64(za), _pack_f64(xqa), _pack_f64(yqa)
        )
        return _unpack_f64(raw, xqa.shape)
    deg = 1 if kind.lower() in ("bilinear", "linear") else 3
    sp = sp_interp.RectBivariateSpline(xsa, ysa, za, kx=deg, ky=deg)
    return np.asarray(sp.ev(xqa, yqa), dtype=float)


# ---------------------------------------------------------------------------
# 7. FFT & Signal Processing
# ---------------------------------------------------------------------------


def fft(x: Any, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(x, dtype=complex).ravel()
    if should_use_rust_num(backend):
        return _unpack_c64(_rust_num.fft_bytes(_pack_c64(arr)), arr.shape)
    return np.asarray(sp_fft.fft(arr), dtype=complex)


def ifft(x: Any, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(x, dtype=complex).ravel()
    if should_use_rust_num(backend):
        return _unpack_c64(_rust_num.ifft_bytes(_pack_c64(arr)), arr.shape)
    return np.asarray(sp_fft.ifft(arr), dtype=complex)


def rfft(x: Any, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(x, dtype=float).ravel()
    if should_use_rust_num(backend):
        return _unpack_c64(_rust_num.rfft_bytes(_pack_f64(arr)))
    return np.asarray(sp_fft.rfft(arr), dtype=complex)


def irfft(x: Any, n: int | None = None, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(x, dtype=complex).ravel()
    if should_use_rust_num(backend):
        return _unpack_f64(_rust_num.irfft_bytes(_pack_c64(arr), n))
    return np.asarray(sp_fft.irfft(arr, n=n), dtype=float)


def fft2(Z: Any, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(Z, dtype=complex)
    if should_use_rust_num(backend):
        r, c = int(arr.shape[0]), int(arr.shape[1])
        return _unpack_c64(_rust_num.fft2_bytes(_pack_c64(arr), r, c), (r, c))
    return np.asarray(sp_fft.fft2(arr), dtype=complex)


def ifft2(Z: Any, *, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(Z, dtype=complex)
    if should_use_rust_num(backend):
        r, c = int(arr.shape[0]), int(arr.shape[1])
        return _unpack_c64(_rust_num.ifft2_bytes(_pack_c64(arr), r, c), (r, c))
    return np.asarray(sp_fft.ifft2(arr), dtype=complex)


def dct(x: Any, *, ortho: bool = False, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(x, dtype=float).ravel()
    if should_use_rust_num(backend):
        return _unpack_f64(_rust_num.dct_bytes(_pack_f64(arr), bool(ortho)), arr.shape)
    return np.asarray(sp_fft.dct(arr, type=2, norm="ortho" if ortho else None), dtype=float)


def idct(x: Any, *, ortho: bool = False, backend: str = "auto") -> np.ndarray:
    arr = np.asarray(x, dtype=float).ravel()
    if should_use_rust_num(backend):
        return _unpack_f64(_rust_num.idct_bytes(_pack_f64(arr), bool(ortho)), arr.shape)
    return np.asarray(sp_fft.idct(arr, type=2, norm="ortho" if ortho else None), dtype=float)


def convolve(a: Any, b: Any, mode: str = "full", *, backend: str = "auto") -> np.ndarray:
    aa = np.asarray(a, dtype=float).ravel()
    ba = np.asarray(b, dtype=float).ravel()
    if should_use_rust_num(backend):
        return _unpack_f64(_rust_num.convolve_bytes(_pack_f64(aa), _pack_f64(ba), mode))
    return np.asarray(sp_signal.convolve(aa, ba, mode=mode), dtype=float)


# ---------------------------------------------------------------------------
# 8. Special Functions
# ---------------------------------------------------------------------------


def special_eval(
    name: str,
    x: Any,
    param: float = 0.0,
    param2: float = 0.0,
    *,
    backend: str = "auto",
) -> float | np.ndarray:
    is_scalar = np.ndim(x) == 0
    if should_use_rust_num(backend):
        if is_scalar:
            return float(_rust_num.special_scalar(name, float(x), float(param), float(param2)))
        arr = np.asarray(x, dtype=float)
        raw = _rust_num.special_array_bytes(name, _pack_f64(arr.ravel()), float(param), float(param2))
        return _unpack_f64(raw, arr.shape)

    xa = float(x) if is_scalar else np.asarray(x, dtype=float)
    fn_map: dict[str, Callable[..., Any]] = {
        "gamma": lambda v: sp_special.gamma(v),
        "lgamma": lambda v: sp_special.gammaln(v),
        "digamma": lambda v: sp_special.digamma(v),
        "beta": lambda v: sp_special.beta(v, param),
        "betainc": lambda v: sp_special.betainc(param, param2, v),
        "gammainc": lambda v: sp_special.gammainc(param, v),
        "gammaincc": lambda v: sp_special.gammaincc(param, v),
        "erf": lambda v: sp_special.erf(v),
        "erfc": lambda v: sp_special.erfc(v),
        "erfinv": lambda v: sp_special.erfinv(v),
        "erfcinv": lambda v: sp_special.erfcinv(v),
        "j0": lambda v: sp_special.j0(v),
        "j1": lambda v: sp_special.j1(v),
        "jn": lambda v: sp_special.jn(round(param), v),
        "jv": lambda v: sp_special.jv(param, v),
        "y0": lambda v: sp_special.y0(v),
        "y1": lambda v: sp_special.y1(v),
        "yn": lambda v: sp_special.yn(round(param), v),
        "yv": lambda v: sp_special.yv(param, v),
        "i0": lambda v: sp_special.i0(v),
        "i1": lambda v: sp_special.i1(v),
        "iv": lambda v: sp_special.iv(param, v),
        "k0": lambda v: sp_special.k0(v),
        "k1": lambda v: sp_special.k1(v),
        "kv": lambda v: sp_special.kv(param, v),
        "ai": lambda v: sp_special.airy(v)[0],
        "aip": lambda v: sp_special.airy(v)[1],
        "bi": lambda v: sp_special.airy(v)[2],
        "bip": lambda v: sp_special.airy(v)[3],
        "legendre_p": lambda v: sp_special.eval_legendre(round(param), v),
        "chebyshev_t": lambda v: sp_special.eval_chebyt(round(param), v),
        "chebyshev_u": lambda v: sp_special.eval_chebyu(round(param), v),
        "hermite_h": lambda v: sp_special.eval_hermite(round(param), v),
        "hermite_he": lambda v: sp_special.eval_hermitenorm(round(param), v),
        "laguerre_l": lambda v: sp_special.eval_laguerre(round(param), v),
    }
    if name not in fn_map:
        raise ValueError(f"Unknown special function {name!r}")
    res = fn_map[name](xa)
    return float(res) if is_scalar else np.asarray(res, dtype=float)


def airy(x: float, *, backend: str = "auto") -> tuple[float, float, float, float]:
    if should_use_rust_num(backend):
        a, ap, b, bp = _rust_num.airy_scalar(float(x))
        return float(a), float(ap), float(b), float(bp)
    a, ap, b, bp = sp_special.airy(float(x))
    return float(a), float(ap), float(b), float(bp)


# ---------------------------------------------------------------------------
# 9. Probability Distributions & Statistics
# ---------------------------------------------------------------------------


def _scipy_dist(kind: str, params: dict[str, Any]) -> Any:
    k = kind.lower()
    if k == "normal":
        return sp_stats.norm(loc=params["mu"], scale=params["sigma"])
    if k == "student_t":
        return sp_stats.t(df=params["df"])
    if k == "chi2":
        return sp_stats.chi2(df=params["df"])
    if k == "f":
        return sp_stats.f(dfn=params["d1"], dfd=params["d2"])
    if k == "weibull":
        return sp_stats.weibull_min(c=params["k"], scale=params["scale"])
    if k == "log_normal":
        return sp_stats.lognorm(s=params["sigma"], scale=math.exp(params["mu"]))
    if k == "exponential":
        return sp_stats.expon(scale=params["scale"])
    if k == "uniform":
        return sp_stats.uniform(loc=params["a"], scale=params["b"] - params["a"])
    if k == "gamma":
        return sp_stats.gamma(a=params["alpha"], scale=params["scale"])
    if k == "beta":
        return sp_stats.beta(a=params["a"], b=params["b"])
    if k == "poisson":
        return sp_stats.poisson(mu=params["lambda"])
    if k == "binomial":
        return sp_stats.binom(n=int(params["n"]), p=params["p"])
    raise ValueError(f"Unknown distribution {kind!r}")


def dist_eval(
    kind: str,
    params: dict[str, Any],
    op: str,
    x: Any = 0.0,
    *,
    backend: str = "auto",
) -> float | np.ndarray:
    payload = {"kind": kind.lower(), **params}
    is_scalar = op in ("mean", "var") or np.ndim(x) == 0
    if should_use_rust_num(backend):
        dj = json.dumps(payload)
        if is_scalar:
            return float(_rust_num.dist_scalar(dj, op, float(x)))
        arr = np.asarray(x, dtype=float)
        raw = _rust_num.dist_array_bytes(dj, op, _pack_f64(arr.ravel()))
        return _unpack_f64(raw, arr.shape)
    rv = _scipy_dist(kind, params)
    if op == "mean":
        return float(rv.mean())
    if op == "var":
        return float(rv.var())
    method = "pmf" if (op in ("pdf", "pmf") and hasattr(rv, "pmf")) else op
    res = getattr(rv, method)(float(x) if is_scalar else np.asarray(x, dtype=float))
    return float(res) if is_scalar else np.asarray(res, dtype=float)


def describe(x: Any, ddof: int = 1, *, backend: str = "auto") -> dict[str, float]:
    arr = np.asarray(x, dtype=float).ravel()
    if should_use_rust_num(backend):
        return {k: float(v) for k, v in _rust_num.stats_describe_bytes(_pack_f64(arr), int(ddof)).items()}
    return {
        "mean": float(np.mean(arr)),
        "var": float(np.var(arr, ddof=ddof)),
        "std": float(np.std(arr, ddof=ddof)),
        "median": float(np.median(arr)),
    }


def quantile(x: Any, q: float, *, backend: str = "auto") -> float:
    arr = np.asarray(x, dtype=float).ravel()
    if should_use_rust_num(backend):
        return float(_rust_num.stats_quantile_bytes(_pack_f64(arr), float(q)))
    return float(np.quantile(arr, q))


def pearsonr(x: Any, y: Any, *, backend: str = "auto") -> tuple[float, float]:
    xa = np.asarray(x, dtype=float).ravel()
    ya = np.asarray(y, dtype=float).ravel()
    if should_use_rust_num(backend):
        r, p = _rust_num.stats_pearsonr_bytes(_pack_f64(xa), _pack_f64(ya))
        return float(r), float(p)
    res = sp_stats.pearsonr(xa, ya)
    return float(res.statistic), float(res.pvalue)


def linregress(x: Any, y: Any, *, backend: str = "auto") -> dict[str, float]:
    xa = np.asarray(x, dtype=float).ravel()
    ya = np.asarray(y, dtype=float).ravel()
    if should_use_rust_num(backend):
        return {
            k: float(v)
            for k, v in _rust_num.stats_linregress_bytes(_pack_f64(xa), _pack_f64(ya)).items()
        }
    r = sp_stats.linregress(xa, ya)
    return {
        "slope": float(r.slope),
        "intercept": float(r.intercept),
        "r_value": float(r.rvalue),
        "p_value": float(r.pvalue),
        "std_err": float(r.stderr),
        "intercept_stderr": float(r.intercept_stderr),
    }


def polyfit(x: Any, y: Any, deg: int, *, backend: str = "auto") -> np.ndarray:
    xa = np.asarray(x, dtype=float).ravel()
    ya = np.asarray(y, dtype=float).ravel()
    if should_use_rust_num(backend):
        return _unpack_f64(_rust_num.stats_polyfit_bytes(_pack_f64(xa), _pack_f64(ya), int(deg)))
    return np.asarray(np.polyfit(xa, ya, deg), dtype=float)

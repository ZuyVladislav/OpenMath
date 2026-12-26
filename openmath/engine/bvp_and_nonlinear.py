"""Boundary-value ODE solver (BVP), nonlinear algebraic system solver,
matrix functions (sqrtm / logm), and continuous Lyapunov equation solver.

Built strictly on NumPy and SciPy (`scipy.integrate.solve_bvp`, `scipy.optimize.root`,
`scipy.linalg.sqrtm`, `scipy.linalg.logm`, `scipy.linalg.solve_continuous_lyapunov`, BSD-3)
with zero GPL dependencies.

Functions:
- `bvp_solve_2nd(rhs_fn, a, b, ya, yb, n_pts=50)`
  — solve 2nd-order BVP ``y'' = rhs_fn(x, y, y')`` (or ``rhs_fn(x, y)``) on ``[a, b]``
    with Dirichlet boundary conditions ``y(a) = ya``, ``y(b) = yb``;
    returns ``(n_pts, 3)`` matrix with columns ``[x, y, y']``.
- `nonlinear_system_solve(funcs, x0)`
  — solve nonlinear system ``F(x) = 0`` from initial guess ``x0`` via `scipy.optimize.root`;
    returns dict ``{"kind": "nonlinear_system_result", "x", "residual_norm", "success", ...}``.
- `nls_x(res)`
  — extract solution vector ``x`` as 1D NumPy array from `nonlinear_system_solve` result.
- `matrix_sqrt(M)` — principal matrix square root ``S`` such that ``S @ S = M``.
- `matrix_log(M)` — principal matrix logarithm ``L`` such that ``expm(L) = M``.
- `lyapunov_solve(A, Q)` — solve continuous Lyapunov equation ``A @ X + X @ A.T = Q``.
"""

from __future__ import annotations

import inspect
from typing import Any, Callable

import numpy as np
import pint
from scipy import integrate as sp_integrate
from scipy import linalg as sp_linalg
from scipy import optimize as sp_opt

from openmath.units import get_ureg


def _as_float(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        return float(val.magnitude)
    if isinstance(val, np.ndarray):
        if val.size == 1:
            return float(val.ravel()[0])
    return float(val)


def _as_2d_matrix(val: Any, name: str) -> tuple[np.ndarray, pint.Unit | None]:
    unit: pint.Unit | None = None
    raw = val
    if isinstance(val, pint.Quantity):
        unit = val.units
        raw = val.magnitude
    arr = np.asarray(raw)
    if arr.dtype == object:
        # Unwrap nested Pint Quantities if any
        flat_vals = [_as_float(el) for el in arr.ravel()]
        arr = np.asarray(flat_vals, dtype=float).reshape(arr.shape)
    else:
        arr = np.asarray(arr, dtype=complex if np.iscomplexobj(arr) else float)
    if arr.ndim != 2 or arr.shape[0] != arr.shape[1] or arr.shape[0] == 0:
        raise ValueError(f"{name} requires a non-empty square 2D matrix.")
    return arr, unit


def _as_1d_float(val: Any) -> np.ndarray:
    raw = val.magnitude if isinstance(val, pint.Quantity) else val
    arr = np.asarray(raw, dtype=object).ravel()
    return np.asarray([_as_float(el) for el in arr], dtype=float)


def _clean_real_if_close(arr: np.ndarray, tol: float = 1e-10) -> np.ndarray:
    if np.iscomplexobj(arr):
        scale = max(1.0, float(np.max(np.abs(arr)))) if arr.size else 1.0
        if float(np.max(np.abs(np.imag(arr)))) <= tol * scale:
            return np.real(arr).astype(float)
    return arr


def _make_bvp_and_nonlinear_builtins() -> dict[str, Any]:
    ureg = get_ureg()

    def bvp_solve_2nd(
        rhs_fn: Callable[..., Any],
        a: Any,
        b: Any,
        ya: Any,
        yb: Any,
        n_pts: Any = 50,
    ) -> np.ndarray:
        """Solve 2nd-order boundary value problem y'' = rhs_fn(x, y, y') on [a, b].

        Supports both 3-argument ``rhs_fn(x, y, dy)`` and 2-argument ``rhs_fn(x, y)``.
        Returns an ``(n_pts, 3)`` matrix whose columns are ``[x, y, y']``.
        """
        if not callable(rhs_fn):
            raise TypeError("bvp_solve_2nd expects a callable rhs_fn(x, y, dy) or rhs_fn(x, y).")

        a_f = _as_float(a)
        b_f = _as_float(b)
        ya_f = _as_float(ya)
        yb_f = _as_float(yb)
        n_out = max(3, min(int(round(_as_float(n_pts))), 5000))
        if abs(b_f - a_f) <= 1e-15:
            raise ValueError("bvp_solve_2nd requires distinct endpoints a != b.")

        # Detect whether rhs_fn expects 2 or 3 positional parameters
        n_args = 3
        try:
            sig = inspect.signature(rhs_fn)
            params = [
                p
                for p in sig.parameters.values()
                if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            ]
            has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
            if not has_varargs and len(params) == 2:
                n_args = 2
        except (TypeError, ValueError):
            n_args = 3

        def _eval_rhs_point(xv: float, yv: float, dyv: float) -> float:
            if n_args == 2:
                return _as_float(rhs_fn(xv, yv))
            try:
                return _as_float(rhs_fn(xv, yv, dyv))
            except TypeError:
                return _as_float(rhs_fn(xv, yv))

        def _ode_sys(x_arr: np.ndarray, y_mat: np.ndarray) -> np.ndarray:
            # Try vectorized evaluation first when safe; fall back to pointwise
            y0 = y_mat[0]
            y1 = y_mat[1]
            dd = np.empty_like(x_arr, dtype=float)
            for idx in range(x_arr.size):
                dd[idx] = _eval_rhs_point(float(x_arr[idx]), float(y0[idx]), float(y1[idx]))
            return np.vstack([y1, dd])

        def _bc(ya_vec: np.ndarray, yb_vec: np.ndarray) -> np.ndarray:
            return np.array([ya_vec[0] - ya_f, yb_vec[0] - yb_f], dtype=float)

        sol = None
        for n_init in (max(15, min(n_out, 61)), 121):
            x_init = np.linspace(a_f, b_f, n_init)
            slope = (yb_f - ya_f) / (b_f - a_f)
            y_init = np.vstack([
                np.linspace(ya_f, yb_f, n_init),
                np.full(n_init, slope, dtype=float),
            ])
            cand = sp_integrate.solve_bvp(_ode_sys, _bc, x_init, y_init, tol=1e-6, max_nodes=4000)
            sol = cand
            if cand.success:
                break

        if sol is None or not sol.success:
            msg = sol.message if sol is not None else "no solution"
            raise ValueError(f"bvp_solve_2nd failed to converge: {msg}")

        x_out = np.linspace(a_f, b_f, n_out)
        y_out = sol.sol(x_out)
        return np.column_stack([x_out, y_out[0], y_out[1]])

    def nonlinear_system_solve(funcs: Any, x0: Any) -> dict[str, Any]:
        """Solve a nonlinear algebraic system F(x) = 0 from initial guess x0.

        `funcs` can be:
        - a list/tuple/array of scalar functions ``[f1, f2, ...]`` where each ``f_i`` accepts
          either unpacked coordinates ``f_i(x0, x1, ...)`` or a single vector ``f_i(x)``;
        - a single vector-valued callable ``F(x)`` returning an array/list of residuals.
        """
        x0_arr = _as_1d_float(x0)
        n_dim = x0_arr.size
        if n_dim == 0:
            raise ValueError("nonlinear_system_solve requires a non-empty initial guess x0.")

        if callable(funcs):
            def _eval_vec(x_vec: np.ndarray) -> np.ndarray:
                try:
                    out = funcs(x_vec)
                except TypeError:
                    out = funcs(*[float(v) for v in x_vec])
                return _as_1d_float(out)
        else:
            fn_list = list(funcs) if isinstance(funcs, (list, tuple)) else list(np.asarray(funcs, dtype=object).ravel())
            if not fn_list or not all(callable(f) for f in fn_list):
                raise TypeError("nonlinear_system_solve expects a callable or a list of callables.")
            # Pre-detect calling convention for each function
            call_modes: list[str] = []
            for f in fn_list:
                mode = "unpacked"
                try:
                    sig = inspect.signature(f)
                    params = [
                        p
                        for p in sig.parameters.values()
                        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
                    ]
                    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
                    if not has_varargs and len(params) == 1 and n_dim > 1:
                        mode = "vector"
                except (TypeError, ValueError):
                    mode = "unpacked"
                call_modes.append(mode)

            def _eval_vec(x_vec: np.ndarray) -> np.ndarray:
                res_vals = np.empty(len(fn_list), dtype=float)
                xs_py = [float(v) for v in x_vec]
                for i, (f, mode) in enumerate(zip(fn_list, call_modes)):
                    if mode == "vector":
                        val = f(x_vec)
                    else:
                        try:
                            val = f(*xs_py)
                        except TypeError:
                            val = f(x_vec)
                    res_vals[i] = _as_float(val)
                return res_vals

        best_res = None
        best_norm = float("inf")
        methods = ("hybr", "lm") if len(_eval_vec(x0_arr)) == n_dim else ("lm",)
        for method in methods:
            try:
                cand = sp_opt.root(_eval_vec, x0_arr, method=method, tol=1e-11)
                r_vec = _eval_vec(cand.x)
                r_norm = float(np.linalg.norm(r_vec))
                if r_norm < best_norm:
                    best_res = cand
                    best_norm = r_norm
                if cand.success and r_norm <= 1e-9:
                    break
            except Exception:
                continue

        if best_res is None:
            raise ValueError("nonlinear_system_solve failed to evaluate system.")

        ok = bool(best_res.success or best_norm <= 1e-8)
        n_fev = int(getattr(best_res, "nfev", 0))
        return {
            "kind": "nonlinear_system_result",
            "x": [float(v) for v in best_res.x],
            "residual_norm": float(best_norm),
            "success": ok,
            "nfev": n_fev,
            "message": str(getattr(best_res, "message", "")),
        }

    def nls_x(res: Any) -> np.ndarray:
        """Extract solution vector `x` from `nonlinear_system_solve` result."""
        if not isinstance(res, dict) or "x" not in res:
            raise TypeError("nls_x expects a result dict from nonlinear_system_solve(...).")
        return np.asarray(res["x"], dtype=float)

    def matrix_sqrt(M: Any) -> Any:
        """Principal matrix square root S satisfying S @ S = M (`scipy.linalg.sqrtm`)."""
        arr, unit = _as_2d_matrix(M, "matrix_sqrt")
        res = sp_linalg.sqrtm(arr)
        if isinstance(res, tuple):
            res = res[0]
        res = _clean_real_if_close(np.asarray(res))
        if unit is not None:
            return ureg.Quantity(res, unit ** 0.5)
        return res

    def matrix_log(M: Any) -> np.ndarray:
        """Principal matrix logarithm L satisfying expm(L) = M (`scipy.linalg.logm`)."""
        arr, _unit = _as_2d_matrix(M, "matrix_log")
        res = sp_linalg.logm(arr)
        if isinstance(res, tuple):
            res = res[0]
        return _clean_real_if_close(np.asarray(res))

    def lyapunov_solve(A: Any, Q: Any) -> np.ndarray:
        """Solve continuous Lyapunov equation A @ X + X @ A.T = Q."""
        a_arr, _ = _as_2d_matrix(A, "lyapunov_solve(A, Q)")
        q_arr, _ = _as_2d_matrix(Q, "lyapunov_solve(A, Q)")
        if a_arr.shape != q_arr.shape:
            raise ValueError(
                f"lyapunov_solve requires matching square shapes for A {a_arr.shape} and Q {q_arr.shape}."
            )
        x_sol = sp_linalg.solve_continuous_lyapunov(a_arr, q_arr)
        return _clean_real_if_close(np.asarray(x_sol))

    return {
        "bvp_solve_2nd": bvp_solve_2nd,
        "nonlinear_system_solve": nonlinear_system_solve,
        "nls_x": nls_x,
        "matrix_sqrt": matrix_sqrt,
        "matrix_log": matrix_log,
        "lyapunov_solve": lyapunov_solve,
    }


def make_bvp_and_nonlinear_builtins() -> dict[str, Any]:
    """Return BVP, nonlinear system, matrix function, and Lyapunov built-ins."""
    return _make_bvp_and_nonlinear_builtins()

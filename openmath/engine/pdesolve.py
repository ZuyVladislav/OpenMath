"""1D Partial Differential Equation solver (`Pdesolve`) via Method of Lines + SciPy `solve_ivp`.

Clean-room Apache/BSD implementation (NumPy + SciPy + Pint) supporting:
- 1D parabolic PDEs:  u_t  = F(x, t, u, u_x, u_xx)   (heat conduction, diffusion, reaction-diffusion)
- 1D hyperbolic PDEs: u_tt = F(x, t, u, u_t, u_x, u_xx) (wave equation, vibrating beam/string)
- Dirichlet (`("dirichlet", val_or_fn)`) and Neumann (`("neumann", flux_or_fn)`) boundary conditions
- Full Pint physical units on space `x`, time `t`, and field `u`
- Returns a callable, smoothly interpolated solution `U(x, t)` accepting scalars, arrays, or Quantities.
"""

from __future__ import annotations

from typing import Any, Callable

import numpy as np
import pint
from scipy import integrate as sp_integrate
from scipy import interpolate as sp_interp

from openmath.units import get_ureg


def _mag(val: Any) -> Any:
    return val.magnitude if isinstance(val, pint.Quantity) else val


def _unit_of(val: Any) -> pint.Unit | None:
    return val.units if isinstance(val, pint.Quantity) else None


def _to_float_in(val: Any, unit: pint.Unit | None) -> float:
    if unit is not None and isinstance(val, pint.Quantity):
        return float(val.to(unit).magnitude)
    return float(_mag(val))


def _parse_domain(dom: Any) -> tuple[float, float, pint.Unit | None]:
    """Parse domain `[a, b]` or `(a, b)` or scalar `L` (meaning `[0, L]`) preserving Pint units."""
    if isinstance(dom, pint.Quantity):
        if isinstance(dom.magnitude, np.ndarray):
            arr = dom.magnitude.ravel()
            return float(arr[0]), float(arr[-1]), dom.units
        return 0.0, float(dom.magnitude), dom.units
    if isinstance(dom, (list, tuple, np.ndarray)):
        items = list(dom.ravel()) if isinstance(dom, np.ndarray) else list(dom)
        if len(items) == 1:
            u = _unit_of(items[0])
            return 0.0, float(_mag(items[0])), u
        u = _unit_of(items[0]) or _unit_of(items[-1])
        a = _to_float_in(items[0], u)
        b = _to_float_in(items[-1], u)
        return a, b, u
    return 0.0, float(dom), None


def _parse_bc(bc: Any, u_unit: pint.Unit | None, x_unit: pint.Unit | None) -> tuple[str, Callable[[float], float]]:
    """Parse boundary condition specification into (kind, fn(t_mag) -> float)."""
    kind = "dirichlet"
    spec = bc
    if isinstance(bc, (tuple, list)) and len(bc) == 2 and isinstance(bc[0], str):
        kind = bc[0].strip().lower()
        spec = bc[1]
    if kind not in ("dirichlet", "neumann"):
        raise ValueError(f"Unsupported boundary condition kind: '{kind}' (expected 'dirichlet' or 'neumann')")

    target_u = u_unit if kind == "dirichlet" else (
        (u_unit / x_unit) if (u_unit is not None and x_unit is not None) else u_unit
    )

    if callable(spec):
        def _bc_call(t_val: float, t_u: pint.Unit | None = None) -> float:
            arg = get_ureg().Quantity(t_val, t_u) if t_u is not None else t_val
            out = spec(arg)
            return _to_float_in(out, target_u)
        return kind, _bc_call

    const_val = _to_float_in(spec, target_u)
    return kind, (lambda _t, _tu=None, c=const_val: c)


def _eval_initial_field(
    init_spec: Any,
    x_grid: np.ndarray,
    x_unit: pint.Unit | None,
    expected_unit: pint.Unit | None = None,
) -> tuple[np.ndarray, pint.Unit | None]:
    """Evaluate initial profile u0(x) or v0(x) on x_grid and infer its Pint unit."""
    ureg = get_ureg()
    if callable(init_spec):
        vals = []
        inferred_u = expected_unit
        for xv in x_grid:
            arg = ureg.Quantity(float(xv), x_unit) if x_unit is not None else float(xv)
            yv = init_spec(arg)
            if isinstance(yv, pint.Quantity):
                if inferred_u is None:
                    inferred_u = yv.units
                vals.append(float(yv.to(inferred_u).magnitude))
            else:
                vals.append(float(yv))
        return np.array(vals, dtype=float), inferred_u

    if isinstance(init_spec, pint.Quantity):
        u = expected_unit or init_spec.units
        mag = init_spec.to(u).magnitude
        if isinstance(mag, np.ndarray):
            return np.asarray(mag, dtype=float).ravel(), u
        return np.full_like(x_grid, float(mag), dtype=float), u

    if isinstance(init_spec, (list, tuple, np.ndarray)):
        arr = np.asarray(init_spec, dtype=float).ravel()
        return arr, expected_unit

    return np.full_like(x_grid, float(init_spec), dtype=float), expected_unit


def _spatial_derivatives(
    u: np.ndarray,
    dx: float,
    t_val: float,
    t_unit: pint.Unit | None,
    bc_left: tuple[str, Callable[..., float]],
    bc_right: tuple[str, Callable[..., float]],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute central finite-difference u_x and u_xx with ghost-point Neumann or exact Dirichlet BCs."""
    u_eff = u.copy()
    kind_l, fn_l = bc_left
    kind_r, fn_r = bc_right
    val_l = fn_l(t_val, t_unit)
    val_r = fn_r(t_val, t_unit)

    if kind_l == "dirichlet":
        u_eff[0] = val_l
    if kind_r == "dirichlet":
        u_eff[-1] = val_r

    ux = np.zeros_like(u_eff)
    uxx = np.zeros_like(u_eff)

    # Interior 2nd-order central differences
    ux[1:-1] = (u_eff[2:] - u_eff[:-2]) / (2.0 * dx)
    uxx[1:-1] = (u_eff[2:] - 2.0 * u_eff[1:-1] + u_eff[:-2]) / (dx * dx)

    # Left boundary (ghost node u[-1] = u[1] - 2*dx*val_l for Neumann u_x(a)=val_l)
    if kind_l == "neumann":
        ux[0] = val_l
        u_ghost_l = u_eff[1] - 2.0 * dx * val_l
        uxx[0] = (u_eff[1] - 2.0 * u_eff[0] + u_ghost_l) / (dx * dx)
    else:
        ux[0] = (u_eff[1] - u_eff[0]) / dx
        uxx[0] = 0.0

    # Right boundary (ghost node u[N] = u[N-2] + 2*dx*val_r for Neumann u_x(b)=val_r)
    if kind_r == "neumann":
        ux[-1] = val_r
        u_ghost_r = u_eff[-2] + 2.0 * dx * val_r
        uxx[-1] = (u_ghost_r - 2.0 * u_eff[-1] + u_eff[-2]) / (dx * dx)
    else:
        ux[-1] = (u_eff[-1] - u_eff[-2]) / dx
        uxx[-1] = 0.0

    return u_eff, ux, uxx


def _make_solution_callable(
    x_grid: np.ndarray,
    t_grid: np.ndarray,
    U_grid: np.ndarray,
    x_unit: pint.Unit | None,
    t_unit: pint.Unit | None,
    u_unit: pint.Unit | None,
) -> Callable[[Any, Any], Any]:
    """Wrap the (nt, nx) solution grid as a Pint-aware callable U(x, t)."""
    interp_2d = sp_interp.RegularGridInterpolator(
        (t_grid, x_grid),
        U_grid,
        method="linear",
        bounds_error=False,
        fill_value=None,
    )
    ureg = get_ureg()

    def _u_eval(xq: Any, tq: Any) -> Any:
        x_is_arr = isinstance(_mag(xq), np.ndarray)
        t_is_arr = isinstance(_mag(tq), np.ndarray)
        xv = xq.to(x_unit).magnitude if (x_unit is not None and isinstance(xq, pint.Quantity)) else _mag(xq)
        tv = tq.to(t_unit).magnitude if (t_unit is not None and isinstance(tq, pint.Quantity)) else _mag(tq)

        if not x_is_arr and not t_is_arr:
            res = float(interp_2d(np.array([[float(tv), float(xv)]]))[0])
            return ureg.Quantity(res, u_unit) if u_unit is not None else res

        xa = np.asarray(xv, dtype=float)
        ta = np.asarray(tv, dtype=float)
        xb, tb = np.broadcast_arrays(xa, ta)
        pts = np.column_stack([tb.ravel(), xb.ravel()])
        vals = interp_2d(pts).reshape(xb.shape)
        return ureg.Quantity(vals, u_unit) if u_unit is not None else vals

    _u_eval.x_grid = ureg.Quantity(x_grid, x_unit) if x_unit is not None else x_grid  # type: ignore[attr-defined]
    _u_eval.t_grid = ureg.Quantity(t_grid, t_unit) if t_unit is not None else t_grid  # type: ignore[attr-defined]
    _u_eval.values = ureg.Quantity(U_grid, u_unit) if u_unit is not None else U_grid  # type: ignore[attr-defined]
    return _u_eval


def pdesolve_fn(
    rhs_fn: Callable[..., Any],
    x_domain: Any,
    t_domain: Any,
    u0: Any,
    bc_left: Any = 0.0,
    bc_right: Any = 0.0,
    nx: Any = 41,
    nt: Any = 81,
    order: Any = 1,
    v0: Any = None,
    method: str = "BDF",
) -> Callable[[Any, Any], Any]:
    """Solve a 1D parabolic (order=1) or hyperbolic (order=2) PDE via Method of Lines.

    Parameters:
        rhs_fn:
            - order=1 (parabolic):  rhs_fn(x, t, u, u_x, u_xx) -> u_t
            - order=2 (hyperbolic): rhs_fn(x, t, u, u_t, u_x, u_xx) -> u_tt
        x_domain: `[x0, x1]` or length `L` (optionally with Pint length unit).
        t_domain: `[t0, t1]` or end time `T` (optionally with Pint time unit).
        u0: initial profile `u(x, t0)` (callable, scalar, or array; Pint unit optional).
        bc_left / bc_right: scalar, callable `g(t)`, or `("dirichlet"|"neumann", val_or_fn)`.
        nx / nt: spatial and temporal output grid counts.
        order: `1` for parabolic PDE (`u_t = ...`), `2` for hyperbolic PDE (`u_tt = ...`).
        v0: initial velocity `u_t(x, t0)` for `order=2` (defaults to 0).
        method: SciPy `solve_ivp` integrator (`"BDF"` default for stiff parabolic, `"RK45"` for hyperbolic).
    """
    ureg = get_ureg()
    x0, x1, x_unit = _parse_domain(x_domain)
    t0, t1, t_unit = _parse_domain(t_domain)
    nx_i = max(5, min(int(round(float(_mag(nx)))), 401))
    nt_i = max(5, min(int(round(float(_mag(nt)))), 1001))
    ord_i = int(round(float(_mag(order))))

    x_grid = np.linspace(x0, x1, nx_i)
    dx = float(x_grid[1] - x_grid[0])
    t_grid = np.linspace(t0, t1, nt_i)

    u_init, u_unit = _eval_initial_field(u0, x_grid, x_unit)
    bc_l = _parse_bc(bc_left, u_unit, x_unit)
    bc_r = _parse_bc(bc_right, u_unit, x_unit)

    if bc_l[0] == "dirichlet":
        u_init[0] = bc_l[1](t0, t_unit)
    if bc_r[0] == "dirichlet":
        u_init[-1] = bc_r[1](t0, t_unit)

    x_arg = ureg.Quantity(x_grid, x_unit) if x_unit is not None else x_grid
    ux_unit = (u_unit / x_unit) if (u_unit is not None and x_unit is not None) else (u_unit if x_unit is None else (1 / x_unit))
    uxx_unit = (u_unit / (x_unit ** 2)) if (u_unit is not None and x_unit is not None) else (u_unit if x_unit is None else (1 / (x_unit ** 2)))
    ut_unit = (u_unit / t_unit) if (u_unit is not None and t_unit is not None) else (u_unit if t_unit is None else (1 / t_unit))
    utt_unit = (u_unit / (t_unit ** 2)) if (u_unit is not None and t_unit is not None) else (u_unit if t_unit is None else (1 / (t_unit ** 2)))

    if ord_i == 1:
        def _ode_rhs(t_val: float, y: np.ndarray) -> np.ndarray:
            u_eff, ux, uxx = _spatial_derivatives(y, dx, t_val, t_unit, bc_l, bc_r)
            t_arg = ureg.Quantity(t_val, t_unit) if t_unit is not None else t_val
            u_arg = ureg.Quantity(u_eff, u_unit) if u_unit is not None else u_eff
            ux_arg = ureg.Quantity(ux, ux_unit) if (u_unit is not None or x_unit is not None) else ux
            uxx_arg = ureg.Quantity(uxx, uxx_unit) if (u_unit is not None or x_unit is not None) else uxx
            raw_dt = rhs_fn(x_arg, t_arg, u_arg, ux_arg, uxx_arg)
            if isinstance(raw_dt, pint.Quantity):
                du_dt = np.asarray(raw_dt.to(ut_unit).magnitude, dtype=float)
            else:
                du_dt = np.asarray(raw_dt, dtype=float)
            if du_dt.ndim == 0:
                du_dt = np.full(nx_i, float(du_dt), dtype=float)
            else:
                du_dt = du_dt.ravel().copy()
            if bc_l[0] == "dirichlet":
                du_dt[0] = 0.0
            if bc_r[0] == "dirichlet":
                du_dt[-1] = 0.0
            return du_dt

        sol = sp_integrate.solve_ivp(_ode_rhs, (t0, t1), u_init, t_eval=t_grid, method=method, rtol=1e-5, atol=1e-7)
        if not sol.success:
            raise RuntimeError(f"Pdesolve failed to integrate: {sol.message}")
        U_grid = sol.y.T  # shape (nt, nx)
        return _make_solution_callable(x_grid, sol.t, U_grid, x_unit, t_unit, u_unit)

    if ord_i == 2:
        v_init, _ = _eval_initial_field(0.0 if v0 is None else v0, x_grid, x_unit, expected_unit=ut_unit)
        if bc_l[0] == "dirichlet":
            v_init[0] = 0.0
        if bc_r[0] == "dirichlet":
            v_init[-1] = 0.0
        y0 = np.concatenate([u_init, v_init])
        ivp_method = "RK45" if method == "BDF" else method

        def _wave_rhs(t_val: float, y: np.ndarray) -> np.ndarray:
            u_cur = y[:nx_i]
            v_cur = y[nx_i:]
            u_eff, ux, uxx = _spatial_derivatives(u_cur, dx, t_val, t_unit, bc_l, bc_r)
            t_arg = ureg.Quantity(t_val, t_unit) if t_unit is not None else t_val
            u_arg = ureg.Quantity(u_eff, u_unit) if u_unit is not None else u_eff
            v_arg = ureg.Quantity(v_cur, ut_unit) if (u_unit is not None or t_unit is not None) else v_cur
            ux_arg = ureg.Quantity(ux, ux_unit) if (u_unit is not None or x_unit is not None) else ux
            uxx_arg = ureg.Quantity(uxx, uxx_unit) if (u_unit is not None or x_unit is not None) else uxx
            raw_tt = rhs_fn(x_arg, t_arg, u_arg, v_arg, ux_arg, uxx_arg)
            if isinstance(raw_tt, pint.Quantity):
                dv_dt = np.asarray(raw_tt.to(utt_unit).magnitude, dtype=float)
            else:
                dv_dt = np.asarray(raw_tt, dtype=float)
            if dv_dt.ndim == 0:
                dv_dt = np.full(nx_i, float(dv_dt), dtype=float)
            else:
                dv_dt = dv_dt.ravel().copy()
            du_dt = v_cur.copy()
            if bc_l[0] == "dirichlet":
                du_dt[0] = 0.0
                dv_dt[0] = 0.0
            if bc_r[0] == "dirichlet":
                du_dt[-1] = 0.0
                dv_dt[-1] = 0.0
            return np.concatenate([du_dt, dv_dt])

        sol = sp_integrate.solve_ivp(_wave_rhs, (t0, t1), y0, t_eval=t_grid, method=ivp_method, rtol=1e-5, atol=1e-7)
        if not sol.success:
            raise RuntimeError(f"Pdesolve (hyperbolic) failed to integrate: {sol.message}")
        U_grid = sol.y[:nx_i, :].T  # shape (nt, nx)
        return _make_solution_callable(x_grid, sol.t, U_grid, x_unit, t_unit, u_unit)

    raise ValueError(f"Pdesolve supports order=1 (parabolic) or order=2 (hyperbolic), got {ord_i}")


def pdesolve_heat(
    alpha: Any,
    x_domain: Any,
    t_domain: Any,
    u0: Any,
    bc_left: Any = 0.0,
    bc_right: Any = 0.0,
    nx: Any = 41,
    nt: Any = 81,
) -> Callable[[Any, Any], Any]:
    """Convenience 1D heat/diffusion equation solver: u_t = alpha * u_xx (Pint unit-aware)."""
    return pdesolve_fn(
        lambda x, t, u, ux, uxx: alpha * uxx,
        x_domain=x_domain,
        t_domain=t_domain,
        u0=u0,
        bc_left=bc_left,
        bc_right=bc_right,
        nx=nx,
        nt=nt,
        order=1,
        method="BDF",
    )


def pdesolve_wave(
    c: Any,
    x_domain: Any,
    t_domain: Any,
    u0: Any,
    v0: Any = 0.0,
    bc_left: Any = 0.0,
    bc_right: Any = 0.0,
    nx: Any = 41,
    nt: Any = 81,
) -> Callable[[Any, Any], Any]:
    """Convenience 1D wave equation solver: u_tt = c^2 * u_xx (Pint unit-aware)."""
    c2 = c * c
    return pdesolve_fn(
        lambda x, t, u, ut, ux, uxx: c2 * uxx,
        x_domain=x_domain,
        t_domain=t_domain,
        u0=u0,
        v0=v0,
        bc_left=bc_left,
        bc_right=bc_right,
        nx=nx,
        nt=nt,
        order=2,
        method="RK45",
    )

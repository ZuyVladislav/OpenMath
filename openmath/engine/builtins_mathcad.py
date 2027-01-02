"""PTC Mathcad Prime built-in engineering functions library (1-to-1 parity).

Implements Mathcad range variables, ORIGIN-aware matrix/lookup functions, ODE solvers
(rkadapt), root finders (polyroots, root, lsolve), splines (lspline/pspline/cspline/interp),
statistics & distributions (dnorm/pnorm/qnorm/rnorm/median/var/corr), complex numbers,
and signal transforms (fft/ifft/cfft/icfft), all preserving Pint physical units where applicable.
"""

from __future__ import annotations

import cmath
import math
import time
from typing import Any, Callable

import numpy as np
import pint
from scipy import integrate as sp_integrate
from scipy import interpolate as sp_interp
from scipy import optimize as sp_opt
from scipy import special as sp_special
from scipy import stats as sp_stats

from openmath.engine.bvp_and_nonlinear import make_bvp_and_nonlinear_builtins
from openmath.engine.contact_fracture_pro import make_contact_fracture_pro_builtins
from openmath.engine.control_dsp import make_control_dsp_builtins
from openmath.engine.doe_rsm import make_doe_rsm_builtins
from openmath.engine.dsp_graphs_pro import make_dsp_graphs_pro_builtins
from openmath.engine.engineering_econ import make_engineering_econ_builtins
from openmath.engine.excel_io import make_excel_builtins
from openmath.engine.extensions_compat import build_extensions_compat_builtins
from openmath.engine.fatigue_fracture import make_fatigue_fracture_builtins
from openmath.engine.fem_buckling_2d import make_fem_buckling_2d_builtins
from openmath.engine.fem_dynamics_newmark import make_fem_dynamics_newmark_builtins
from openmath.engine.fem_frame_3d import make_fem_frame_3d_builtins
from openmath.engine.fem_frame_modal import make_fem_frame_modal_builtins
from openmath.engine.fem_modal_2d import make_fem_modal_2d_builtins
from openmath.engine.fem_plate_2d import make_fem_plate_2d_builtins
from openmath.engine.fem_rust import make_fem_rust_builtins
from openmath.engine.fem_structural import make_fem_builtins
from openmath.engine.fem_thermal_2d import make_fem_thermal_2d_builtins
from openmath.engine.fem_truss_3d import make_fem_truss_3d_builtins
from openmath.engine.fem_winkler_beam import make_fem_winkler_beam_builtins
from openmath.engine.geometry_tensors import make_geometry_tensors_builtins
from openmath.engine.gost_catalog import make_gost_builtins
from openmath.engine.image_processing import make_image_processing_builtins, median2d
from openmath.engine.kalman_nd_wavelets import make_kalman_nd_wavelets_builtins
from openmath.engine.linalg_advanced import make_linalg_advanced_builtins
from openmath.engine.mathcad_interp import make_interp_builtins
from openmath.engine.numerical_pro import make_numerical_pro_builtins
from openmath.engine.ode_signals_pro import make_ode_signals_pro_builtins
from openmath.engine.optimization import (
    make_optimization_builtins,
    verify_real_root_1d,
    verify_unconstrained_local_minimum,
)
from openmath.engine.pde_1d_solvers import make_pde_1d_solvers_builtins
from openmath.engine.pdesolve import (
    pdesolve_fn,
    pdesolve_heat,
    pdesolve_heat_2d,
    pdesolve_poisson_2d,
    pdesolve_wave,
)
from openmath.engine.plasticity_shells import make_plasticity_shells_builtins
from openmath.engine.state_space_kalman import make_state_space_kalman_builtins
from openmath.engine.user_efi import make_user_efi_builtins
from openmath.engine.wavelets_dsp import make_wavelets_dsp_builtins
from openmath.engine.stats_advanced import make_stats_advanced_builtins
from openmath.engine.surrogate_kriging import make_surrogate_kriging_builtins
from openmath.engine.symbolic_advanced import make_symbolic_advanced_builtins
from openmath.engine.symbolic_transforms import make_symbolic_transforms_builtins
from openmath.engine.thermo_fluids import make_thermo_fluids_builtins
from openmath.engine.uncertainty import make_uncertainty_builtins
from openmath.units import get_ureg


def _mag(val: Any) -> Any:
    return val.magnitude if isinstance(val, pint.Quantity) else val


def _unit_of(val: Any) -> pint.Unit | None:
    return val.units if isinstance(val, pint.Quantity) else None


def _strip_dimless_any(val: Any) -> Any:
    """Strip dimensionless Pint wrapper while preserving complex scalars and ndarrays."""
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return val.to(get_ureg().dimensionless).magnitude
        return val.magnitude
    return val


def _strip_dimless(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def make_mathcad_builtins(origin: int = 0) -> dict[str, Any]:
    """Return a dictionary of Mathcad Prime built-in functions configured for `ORIGIN`."""
    ureg = get_ureg()

    def mrange(start: Any, end: Any, second: Any = None) -> Any:
        """Mathcad range variable: `start..end` or `start, second..end`, unit-aware."""
        u = _unit_of(start) or _unit_of(end) or _unit_of(second)
        s_val = float(start.to(u).magnitude) if (u and isinstance(start, pint.Quantity)) else float(start)
        e_val = float(end.to(u).magnitude) if (u and isinstance(end, pint.Quantity)) else float(end)
        if second is not None:
            sec_val = float(second.to(u).magnitude) if (u and isinstance(second, pint.Quantity)) else float(second)
            step = sec_val - s_val
        else:
            step = 1.0 if e_val >= s_val else -1.0
        scale_ref = max(abs(s_val), abs(e_val), 1e-300)
        if step == 0.0 or (abs(e_val - s_val) > 0.0 and abs(step) < 1e-15 * scale_ref):
            arr = np.array([s_val], dtype=float)
        else:
            n_steps = int(math.floor((e_val - s_val) / step + 1e-9)) + 1
            n_steps = max(1, min(n_steps, 200_000))
            arr = s_val + step * np.arange(n_steps, dtype=float)
        return ureg.Quantity(arr, u) if u is not None else arr

    # --- Complex numbers ---
    def Re(z: Any) -> Any:
        if isinstance(z, pint.Quantity):
            return ureg.Quantity(np.real(z.magnitude), z.units)
        return float(np.real(z)) if np.isscalar(z) else np.real(z)

    def Im(z: Any) -> Any:
        if isinstance(z, pint.Quantity):
            return ureg.Quantity(np.imag(z.magnitude), z.units)
        return float(np.imag(z)) if np.isscalar(z) else np.imag(z)

    def arg(z: Any) -> pint.Quantity:
        val = complex(_mag(z))
        return ureg.Quantity(cmath.phase(val), "rad")

    def conj(z: Any) -> Any:
        if isinstance(z, pint.Quantity):
            return ureg.Quantity(np.conj(z.magnitude), z.units)
        return np.conj(z)

    def polar_fn(r: Any, theta: Any) -> Any:
        """Polar complex form r ∠ theta (preserving Pint physical units on r, deg/rad on theta)."""
        ang = _trig_rad(theta)
        c_unit = complex(math.cos(ang), math.sin(ang))
        if isinstance(r, pint.Quantity):
            return ureg.Quantity(complex(r.magnitude) * c_unit, r.units)
        return complex(float(r)) * c_unit

    def mag_fn(z: Any) -> Any:
        if isinstance(z, pint.Quantity):
            return ureg.Quantity(float(abs(complex(z.magnitude))), z.units)
        return float(abs(complex(z)))

    def phase_deg_fn(z: Any) -> pint.Quantity:
        return ureg.Quantity(math.degrees(cmath.phase(complex(_mag(z)))), "deg")

    # --- Algebra, roots & linear systems ---
    def polyroots(coeffs: Any) -> np.ndarray:
        """Mathcad polyroots(v): v[0] + v[1]*x + ... + v[n]*x^n = 0 (ascending order)."""
        raw = np.asarray(_mag(coeffs)).ravel()
        is_cplx = np.iscomplexobj(raw) or any(isinstance(x, complex) for x in raw.tolist())
        arr = np.asarray(raw, dtype=complex if is_cplx else float)
        # np.roots expects descending powers
        roots = np.roots(arr[::-1])
        # Return real array if all imaginary parts negligible
        if np.all(np.abs(np.imag(roots)) < 1e-10):
            return np.sort(np.real(roots))
        # Clean tiny numerical imaginary noise on real roots while preserving complex conjugates
        cleaned = np.array(
            [
                complex(float(r.real), 0.0)
                if abs(float(r.imag)) < 1e-10 * max(1.0, abs(float(r.real)))
                else r
                for r in roots
            ],
            dtype=complex,
        )
        # Canonical deterministic order matching Mathcad (ascending real part, then imaginary)
        order = sorted(range(len(cleaned)), key=lambda i: (round(float(cleaned[i].real), 9), float(cleaned[i].imag)))
        return cleaned[order]

    def _is_negligible_imag_arr(arr_c: np.ndarray) -> bool:
        """Return True ONLY when every imaginary entry is identically zero (never drop significant imag)."""
        if not np.all(np.isfinite(arr_c)):
            return False
        return bool(np.all(np.imag(arr_c) == 0.0))

    def _verify_real_root_scalar(
        f_fn: Callable[[float], float],
        r_sol: float,
        *,
        bracket: tuple[float, float] | None = None,
    ) -> bool:
        return verify_real_root_1d(f_fn, r_sol, bracket=bracket)

    def _origin_idx(raw_k: Any, upper: int | None = None) -> int:
        fv = float(_strip_dimless(raw_k))
        if not math.isfinite(fv) or abs(fv - round(fv)) > 1e-9:
            raise IndexError(f"Array index {fv:g} must be an integer (ORIGIN={origin}).")
        k_val = int(round(fv))
        idx = k_val - origin
        if idx < 0:
            raise IndexError(f"Array index {k_val} is below ORIGIN ({origin}).")
        if upper is not None and idx >= upper:
            raise IndexError(f"Array index {k_val} is out of bounds for size {upper} (ORIGIN={origin}).")
        return idx

    def root(fn: Callable[[Any], Any], x_or_a: Any, b: Any = None) -> Any:
        """Mathcad root(f, guess) or bracketed root(f, a, b), preserving Pint units."""
        u = _unit_of(x_or_a) or _unit_of(b)
        if b is not None:
            a_f = float(x_or_a.to(u).magnitude) if (u and isinstance(x_or_a, pint.Quantity)) else float(x_or_a)
            b_f = float(b.to(u).magnitude) if (u and isinstance(b, pint.Quantity)) else float(b)

            def _wrapped(xv: float) -> float:
                res = fn(ureg.Quantity(xv, u) if u is not None else xv)
                return float(res.to_base_units().magnitude if isinstance(res, pint.Quantity) else res)

            sol = float(sp_opt.brentq(_wrapped, a_f, b_f, xtol=1e-12, rtol=1e-12))
            if not _verify_real_root_scalar(_wrapped, sol, bracket=(a_f, b_f)):
                f_res = abs(_wrapped(sol))
                raise ValueError(f"root() found no real root in [{a_f:g}, {b_f:g}] (residual={f_res:.3g})")
            return ureg.Quantity(sol, u) if u is not None else sol
        else:
            x0 = float(x_or_a.to(u).magnitude) if (u and isinstance(x_or_a, pint.Quantity)) else float(x_or_a)

            def _wrapped_s(xv: Any) -> float:
                xv_s = float(np.asarray(xv, dtype=float).ravel()[0])
                res = fn(ureg.Quantity(xv_s, u) if u is not None else xv_s)
                return float(res.to_base_units().magnitude if isinstance(res, pint.Quantity) else res)

            sol = float(np.asarray(sp_opt.fsolve(_wrapped_s, x0, xtol=1e-12), dtype=float).ravel()[0])
            if not _verify_real_root_scalar(lambda xv: _wrapped_s(xv), sol):
                f_res = abs(_wrapped_s(sol))
                raise ValueError(f"root() did not converge to a real root (residual={f_res:.3g})")
            return ureg.Quantity(sol, u) if u is not None else sol

    def lsolve(A: Any, b: Any) -> Any:
        """Solve linear system A*x = b preserving homogeneous or heterogeneous Pint units."""
        uA = _unit_of(A)
        ub = _unit_of(b)
        rawA = _mag(A)
        rawb = _mag(b)
        arrA_obj = np.asarray(rawA)
        arrb_obj = np.asarray(rawb)
        has_obj_q = (
            (arrA_obj.dtype == object and any(isinstance(el, pint.Quantity) for el in arrA_obj.ravel()))
            or (arrb_obj.dtype == object and any(isinstance(el, pint.Quantity) for el in arrb_obj.ravel()))
        )
        if has_obj_q:
            # Heterogeneous Quantity matrix/vector (e.g. structural stiffness matrices mixing N/m, N, N*m)
            def _to_scalar_float(val: Any) -> float:
                if isinstance(val, np.ndarray):
                    if val.size == 1:
                        return _to_scalar_float(val.item())
                    raise ValueError(f"Expected scalar in lsolve, got array with shape {val.shape}")
                if isinstance(val, pint.Quantity):
                    return _to_scalar_float(val.magnitude)
                if isinstance(val, complex):
                    return float(val.real) if abs(val.imag) < 1e-12 else float(val)
                return float(val)

            n = arrA_obj.shape[0]
            a_si = np.zeros((n, n), dtype=float)
            a_units: list[list[pint.Unit | None]] = [[None] * n for _ in range(n)]
            for r_i in range(n):
                for c_i in range(n):
                    el = arrA_obj[r_i, c_i]
                    if isinstance(el, pint.Quantity):
                        el_b = el.to_base_units()
                        a_si[r_i, c_i] = _to_scalar_float(el_b.magnitude)
                        a_units[r_i][c_i] = el_b.units
                    elif uA is not None:
                        q_b = ureg.Quantity(_to_scalar_float(el), uA).to_base_units()
                        a_si[r_i, c_i] = _to_scalar_float(q_b.magnitude)
                        a_units[r_i][c_i] = q_b.units
                    else:
                        a_si[r_i, c_i] = _to_scalar_float(el)
            b_flat = arrb_obj.ravel()
            b_si = np.zeros(n, dtype=float)
            b_units: list[pint.Unit | None] = [None] * n
            for r_i in range(n):
                el = b_flat[r_i]
                if isinstance(el, pint.Quantity):
                    el_b = el.to_base_units()
                    b_si[r_i] = _to_scalar_float(el_b.magnitude)
                    b_units[r_i] = el_b.units
                elif ub is not None:
                    q_b = ureg.Quantity(_to_scalar_float(el), ub).to_base_units()
                    b_si[r_i] = _to_scalar_float(q_b.magnitude)
                    b_units[r_i] = q_b.units
                else:
                    b_si[r_i] = _to_scalar_float(el)
            try:
                x_si = np.linalg.solve(a_si, b_si)
            except np.linalg.LinAlgError:
                x_cand, *_ = np.linalg.lstsq(a_si, b_si, rcond=None)
                res_norm = float(np.linalg.norm(a_si @ x_cand - b_si))
                if res_norm <= 1e-6 * max(1.0, float(np.linalg.norm(b_si))):
                    x_si = x_cand
                else:
                    raise
            # Infer each x[j] unit prioritizing the diagonal equation (r_i == c_i) first
            # (crucial for structural stiffness matrices where off-diagonals couple force/moment DOFs).
            x_units: list[pint.Unit | None] = [None] * n
            for c_i in range(n):
                row_order = [c_i] + [r_i for r_i in range(n) if r_i != c_i]
                for r_i in row_order:
                    if abs(a_si[r_i, c_i]) > 0.0 and a_units[r_i][c_i] is not None:
                        bu = b_units[r_i]
                        if bu is not None:
                            x_units[c_i] = bu / a_units[r_i][c_i]
                            break
                if x_units[c_i] is None:
                    # Fallback: infer from any row with known row-unit consistency
                    for r_i in row_order:
                        if a_units[r_i][c_i] is not None and b_units[r_i] is not None:
                            x_units[c_i] = b_units[r_i] / a_units[r_i][c_i]
                            break
            # Propagate row-consistent units when b[i] was zero without unit
            for _ in range(3):
                for r_i in range(n):
                    row_u = b_units[r_i]
                    if row_u is None:
                        for c_i in range(n):
                            if a_units[r_i][c_i] is not None and x_units[c_i] is not None:
                                row_u = a_units[r_i][c_i] * x_units[c_i]
                                break
                    if row_u is not None:
                        for c_i in range(n):
                            if x_units[c_i] is None and a_units[r_i][c_i] is not None and abs(a_si[r_i, c_i]) > 0.0:
                                x_units[c_i] = row_u / a_units[r_i][c_i]
            non_none = [u for u in x_units if u is not None]
            if not non_none:
                return x_si
            if len(non_none) == n and all(u == non_none[0] for u in non_none):
                return ureg.Quantity(x_si, non_none[0])
            out_obj = np.empty(n, dtype=object)
            for c_i in range(n):
                xu = x_units[c_i]
                if xu is not None:
                    q_x = ureg.Quantity(float(x_si[c_i]), xu)
                    out_obj[c_i] = float(q_x.to(ureg.dimensionless).magnitude) if q_x.dimensionless else q_x
                else:
                    out_obj[c_i] = float(x_si[c_i])
            return out_obj
        is_cplx_ab = (
            np.iscomplexobj(rawA)
            or np.iscomplexobj(rawb)
            or (arrA_obj.dtype == object and any(isinstance(el, (complex, np.complexfloating)) for el in arrA_obj.ravel()))
            or (arrb_obj.dtype == object and any(isinstance(el, (complex, np.complexfloating)) for el in arrb_obj.ravel()))
        )
        arrA = np.asarray(rawA, dtype=complex if is_cplx_ab else float)
        arrb = np.asarray(rawb, dtype=complex if is_cplx_ab else float)

        def _verify_rowwise_residual(a_mat: np.ndarray, x_sol: np.ndarray, b_rhs: np.ndarray, tol: float = 1e-6) -> None:
            """Verify A*x = b row-by-row (and Re/Im componentwise) so large rows never mask inconsistent rows."""
            if not np.all(np.isfinite(x_sol)):
                raise np.linalg.LinAlgError("Linear solve produced non-finite solution.")
            res_vec = a_mat @ x_sol - b_rhs
            if not np.all(np.isfinite(res_vec)):
                raise np.linalg.LinAlgError("Linear solve produced non-finite residual.")
            n_rows = a_mat.shape[0]
            b_2d = b_rhs[:, np.newaxis] if b_rhs.ndim == 1 else b_rhs
            x_2d = x_sol[:, np.newaxis] if x_sol.ndim == 1 else x_sol
            r_2d = res_vec[:, np.newaxis] if res_vec.ndim == 1 else res_vec
            is_c = np.iscomplexobj(a_mat) or np.iscomplexobj(b_rhs) or np.iscomplexobj(x_sol)
            a_re = np.real(a_mat)
            a_im = np.imag(a_mat) if is_c else None
            x_re = np.real(x_2d)
            x_im = np.imag(x_2d) if is_c else None
            a_abs = np.abs(a_mat)
            a_re_abs = np.abs(a_re)
            a_im_abs = np.abs(a_im) if a_im is not None else None
            for j_col in range(b_2d.shape[1]):
                x_col_abs = np.abs(x_2d[:, j_col])
                x_re_col_abs = np.abs(x_re[:, j_col])
                x_im_col_abs = np.abs(x_im[:, j_col]) if x_im is not None else None
                # Componentwise Skeel backward-error scaling `(|A| * |x|)_i + |b_i|`:
                # immune to huge unrelated solution components in rows where their coefficients are zero!
                ax_abs_col = a_abs @ x_col_abs
                if is_c:
                    re_ax_col = a_re_abs @ x_re_col_abs + (
                        a_im_abs @ x_im_col_abs if (a_im_abs is not None and x_im_col_abs is not None) else 0.0
                    )
                    im_ax_col = (
                        a_re_abs @ x_im_col_abs if x_im_col_abs is not None else 0.0
                    ) + (a_im_abs @ x_re_col_abs if a_im_abs is not None else 0.0)
                for i_row in range(n_rows):
                    row_norm = float(np.linalg.norm(a_mat[i_row, :]))
                    r_ij = r_2d[i_row, j_col]
                    b_ij = b_2d[i_row, j_col]
                    if row_norm == 0.0:
                        # Zero row 0*x = b_i is consistent ONLY when b_i == 0 (strictly zero, never masked by other rows)
                        if abs(complex(b_ij)) > 0.0 or abs(complex(r_ij)) > 0.0:
                            raise np.linalg.LinAlgError(
                                f"Inconsistent linear system at zero row {i_row}: 0 = {b_ij!r} (residual={r_ij!r})."
                            )
                        continue
                    row_scale = float(ax_abs_col[i_row]) + abs(complex(b_ij))
                    if abs(complex(r_ij)) > tol * row_scale and (row_scale > 0.0 or abs(complex(r_ij)) > 0.0):
                        raise np.linalg.LinAlgError(
                            f"Inconsistent linear system at row {i_row}: |residual|={abs(complex(r_ij)):.3g} > "
                            f"tol={tol * row_scale:.3g}."
                        )
                    if is_c:
                        re_scale = float(re_ax_col[i_row]) + abs(float(np.real(b_ij)))
                        im_scale = float(im_ax_col[i_row]) + abs(float(np.imag(b_ij)))
                        if abs(float(np.real(r_ij))) > tol * re_scale and (re_scale > 0.0 or abs(float(np.real(r_ij))) > 0.0):
                            raise np.linalg.LinAlgError(
                                f"Inconsistent complex linear system (real part) at row {i_row}: "
                                f"|Re(r)|={abs(float(np.real(r_ij))):.3g} > tol={tol * re_scale:.3g}."
                            )
                        if abs(float(np.imag(r_ij))) > tol * im_scale and (im_scale > 0.0 or abs(float(np.imag(r_ij))) > 0.0):
                            raise np.linalg.LinAlgError(
                                f"Inconsistent complex linear system (imag part) at row {i_row}: "
                                f"|Im(r)|={abs(float(np.imag(r_ij))):.3g} > tol={tol * im_scale:.3g}."
                            )

        def _verify_exact_rank_consistency(raw_a_src: Any, raw_b_src: Any) -> None:
            """Exact Rational Rouché–Capelli rank consistency check (`rank(A) == rank([A|B])`) for singular/rectangular systems.

            Immune to arbitrary scale disparities (e.g. `10^16` vs `10^16 + 1` or `10^25` vs `10^25 + 1`).
            """
            import sympy as _sp

            ao = np.asarray(raw_a_src, dtype=object)
            bo = np.asarray(raw_b_src, dtype=object)
            if ao.ndim != 2 or max(ao.shape) > 64:
                return
            if bo.ndim == 1:
                bo = bo[:, np.newaxis]
            elif bo.ndim != 2:
                return

            def _to_sp_exact(el: Any) -> _sp.Expr:
                if isinstance(el, np.generic):
                    el = el.item()
                if isinstance(el, bool):
                    return _sp.Integer(1 if el else 0)
                if isinstance(el, int):
                    return _sp.Integer(el)
                if isinstance(el, float):
                    if not math.isfinite(el):
                        raise np.linalg.LinAlgError("Linear system contains non-finite value.")
                    if el == 0.0:
                        return _sp.Integer(0)
                    p_num, q_den = el.as_integer_ratio()
                    return _sp.Rational(p_num, q_den)
                if isinstance(el, complex):
                    if not (math.isfinite(el.real) and math.isfinite(el.imag)):
                        raise np.linalg.LinAlgError("Linear system contains non-finite complex value.")
                    re_s = _sp.Integer(0) if el.real == 0.0 else _sp.Rational(*float(el.real).as_integer_ratio())
                    im_s = _sp.Integer(0) if el.imag == 0.0 else _sp.Rational(*float(el.imag).as_integer_ratio())
                    return re_s + _sp.I * im_s
                fv = float(el)
                if not math.isfinite(fv):
                    raise np.linalg.LinAlgError("Linear system contains non-finite value.")
                return _sp.Integer(0) if fv == 0.0 else _sp.Rational(*fv.as_integer_ratio())

            mat_a = _sp.Matrix([[_to_sp_exact(ao[r, c]) for c in range(ao.shape[1])] for r in range(ao.shape[0])])
            mat_b = _sp.Matrix([[_to_sp_exact(bo[r, c]) for c in range(bo.shape[1])] for r in range(bo.shape[0])])
            aug = mat_a.row_join(mat_b)
            rk_a = mat_a.rank()
            rk_aug = aug.rank()
            if rk_aug != rk_a:
                raise np.linalg.LinAlgError(
                    f"Inconsistent linear system (exact rank(A)={rk_a} < rank([A|B])={rk_aug})."
                )

        def _solve_component(
            a_mat: np.ndarray,
            b_rhs: np.ndarray,
            *,
            raw_a_exact: Any = None,
            raw_b_exact: Any = None,
        ) -> np.ndarray:
            if a_mat.ndim == 2 and a_mat.shape[0] != a_mat.shape[1]:
                if raw_a_exact is not None and raw_b_exact is not None:
                    _verify_exact_rank_consistency(raw_a_exact, raw_b_exact)
                x_out, *_ = np.linalg.lstsq(a_mat, b_rhs, rcond=None)
                _verify_rowwise_residual(a_mat, x_out, b_rhs, tol=1e-12)
                return x_out
            try:
                x_out = np.linalg.solve(a_mat, b_rhs)
                if np.all(np.isfinite(x_out)):
                    # One iterative refinement step when residual is non-zero to preserve small components
                    res0 = b_rhs - a_mat @ x_out
                    if np.any(res0 != 0):
                        try:
                            dx = np.linalg.solve(a_mat, res0)
                            if np.all(np.isfinite(dx)):
                                x_ref = x_out + dx
                                if float(np.max(np.abs(b_rhs - a_mat @ x_ref))) < float(np.max(np.abs(res0))):
                                    x_out = x_ref
                        except np.linalg.LinAlgError:
                            pass
                _verify_rowwise_residual(a_mat, x_out, b_rhs, tol=1e-6)
                return x_out
            except np.linalg.LinAlgError:
                if raw_a_exact is not None and raw_b_exact is not None:
                    _verify_exact_rank_consistency(raw_a_exact, raw_b_exact)
                else:
                    _verify_exact_rank_consistency(a_mat, b_rhs)
                x_cand, *_ = np.linalg.lstsq(a_mat, b_rhs, rcond=None)
                _verify_rowwise_residual(a_mat, x_cand, b_rhs, tol=1e-12)
                return x_cand

        if is_cplx_ab and not np.any(np.imag(arrA) != 0.0):
            # Real coefficient matrix A with complex RHS B: solve Re and Im independently
            # so large real entries (e.g. 1e14) never contaminate or cancel small imaginary entries (e.g. 1i).
            _verify_exact_rank_consistency(arrA_obj, arrb_obj) if arrA.ndim == 2 and (
                arrA.shape[0] != arrA.shape[1] or np.linalg.matrix_rank(np.real(arrA).astype(float)) < arrA.shape[0]
            ) else None
            a_re = np.real(arrA).astype(float)
            x_re = _solve_component(a_re, np.real(arrb).astype(float))
            x_im = _solve_component(a_re, np.imag(arrb).astype(float))
            x = x_re + 1j * x_im
        else:
            x = _solve_component(arrA, arrb, raw_a_exact=arrA_obj, raw_b_exact=arrb_obj)
            if is_cplx_ab and arrA.ndim == 2 and arrA.shape[0] == arrA.shape[1]:
                # Verify per-component complex residual on square complex systems
                r_chk = arrA @ x - arrb
                if not np.all(np.isfinite(x)) or not np.all(np.isfinite(r_chk)):
                    raise np.linalg.LinAlgError("Complex linear solve produced non-finite values.")
        if np.iscomplexobj(x) and _is_negligible_imag_arr(x):
            x = np.real(x)
        if ub is not None and uA is not None:
            return ureg.Quantity(x, ub / uA)
        if ub is not None:
            return ureg.Quantity(x, ub)
        if uA is not None:
            return ureg.Quantity(x, uA ** (-1))
        return x

    # --- ODE solver (Mathcad rkadapt) ---
    def rkadapt(y0: Any, t0: Any, t1: Any, n_points: Any, deriv_fn: Callable[[float, Any], Any]) -> np.ndarray:
        """Adaptive Runge-Kutta ODE solver matching Mathcad `rkadapt(y0, x1, x2, npoints, D)`."""
        t_start = float(_mag(t0))
        t_end = float(_mag(t1))
        n = max(2, int(round(float(_strip_dimless(n_points)))))
        y_init = np.atleast_1d(np.asarray(_mag(y0), dtype=float)).ravel()
        t_eval = np.linspace(t_start, t_end, n + 1)
        t0_wall = time.monotonic()

        def _rhs(t: float, y: np.ndarray) -> np.ndarray:
            if (time.monotonic() - t0_wall) > 4.0:
                raise RuntimeError("rkadapt exceeded 4.0s time budget")
            out = deriv_fn(t, y if len(y) > 1 else float(y[0]))
            return np.atleast_1d(np.asarray(_mag(out), dtype=float)).ravel()

        sol = sp_integrate.solve_ivp(_rhs, (t_start, t_end), y_init, t_eval=t_eval, method="RK45", rtol=1e-8, atol=1e-10)
        if not sol.success:
            raise RuntimeError(f"rkadapt failed: {sol.message}")
        return np.column_stack([sol.t, sol.y.T])

    def _unwrap_ivp_state(y0: Any) -> tuple[np.ndarray, list[Any], bool]:
        if isinstance(y0, pint.Quantity):
            mag = y0.magnitude
            if np.ndim(mag) == 0:
                return np.array([float(mag)], dtype=float), [y0.units], True
            arr = np.asarray(mag, dtype=float).ravel()
            return arr, [y0.units] * arr.size, False
        if isinstance(y0, (int, float, np.number)) and not isinstance(y0, bool):
            return np.array([float(y0)], dtype=float), [None], True
        arr = np.asarray(y0, dtype=object).ravel()
        mags = np.empty(arr.size, dtype=float)
        u_list: list[Any] = []
        for idx_i, el in enumerate(arr):
            if isinstance(el, pint.Quantity):
                mags[idx_i] = float(el.magnitude)
                u_list.append(el.units)
            else:
                mags[idx_i] = float(el)
                u_list.append(None)
        return mags, u_list, False

    def _pack_ivp_state(y_vec: np.ndarray, y_units: list[Any], is_scalar: bool) -> Any:
        if is_scalar:
            return ureg.Quantity(float(y_vec[0]), y_units[0]) if y_units[0] is not None else float(y_vec[0])
        if all(u is None for u in y_units):
            return y_vec
        if all(u == y_units[0] for u in y_units) and y_units[0] is not None:
            return ureg.Quantity(y_vec, y_units[0])
        out_o = np.empty(y_vec.size, dtype=object)
        for idx_i in range(y_vec.size):
            out_o[idx_i] = ureg.Quantity(float(y_vec[idx_i]), y_units[idx_i]) if y_units[idx_i] is not None else float(y_vec[idx_i])
        return out_o

    def _solve_ivp_table(y0: Any, t0: Any, t1: Any, n_points: Any, deriv_fn: Callable[[Any, Any], Any], method: str) -> np.ndarray:
        t_u = _unit_of(t0) or _unit_of(t1)
        t_start = float(t0.to(t_u).magnitude) if (t_u and isinstance(t0, pint.Quantity)) else float(t0)
        t_end = float(t1.to(t_u).magnitude) if (t_u and isinstance(t1, pint.Quantity)) else float(t1)
        n = max(2, int(round(float(_strip_dimless(n_points)))))
        y_init, y_units, is_scalar = _unwrap_ivp_state(y0)
        dim = y_init.size
        t_eval = np.linspace(t_start, t_end, n + 1)
        rate_units = [
            (yu / t_u) if (yu is not None and t_u is not None) else (yu if yu is not None else (t_u ** (-1) if t_u is not None else None))
            for yu in y_units
        ]

        def _rhs(t: float, y: np.ndarray) -> np.ndarray:
            t_arg = ureg.Quantity(t, t_u) if t_u is not None else t
            y_arg = _pack_ivp_state(y, y_units, is_scalar)
            out = deriv_fn(t_arg, y_arg)
            if isinstance(out, pint.Quantity):
                mag = np.atleast_1d(np.asarray(out.magnitude, dtype=float)).ravel()
                res = np.empty(dim, dtype=float)
                for idx_i in range(dim):
                    ru = rate_units[idx_i]
                    res[idx_i] = float(ureg.Quantity(float(mag[idx_i]), out.units).to(ru).magnitude) if ru is not None else float(mag[idx_i])
                return res
            raw_arr = np.atleast_1d(np.asarray(out, dtype=object)).ravel()
            res = np.empty(dim, dtype=float)
            for idx_i in range(dim):
                el = raw_arr[idx_i]
                ru = rate_units[idx_i]
                if isinstance(el, pint.Quantity):
                    res[idx_i] = float(el.to(ru).magnitude) if ru is not None else float(el.magnitude)
                else:
                    res[idx_i] = float(el)
            return res

        sol = sp_integrate.solve_ivp(_rhs, (t_start, t_end), y_init, t_eval=t_eval, method=method, rtol=1e-8, atol=1e-10)
        if not sol.success:
            raise RuntimeError(f"{method} ODE solver failed: {sol.message}")
        return np.column_stack([sol.t, sol.y.T])

    def radau_fn(y0: Any, t0: Any, t1: Any, n_points: Any, deriv_fn: Callable[[Any, Any], Any]) -> np.ndarray:
        """Stiff ODE solver (implicit Runge-Kutta Radau IIA) with homogeneous/heterogeneous Pint unit support."""
        return _solve_ivp_table(y0, t0, t1, n_points, deriv_fn, method="Radau")

    def bdf_fn(y0: Any, t0: Any, t1: Any, n_points: Any, deriv_fn: Callable[[Any, Any], Any]) -> np.ndarray:
        """Stiff ODE solver (Backward Differentiation Formula BDF) with homogeneous/heterogeneous Pint unit support."""
        return _solve_ivp_table(y0, t0, t1, n_points, deriv_fn, method="BDF")

    def odesolve_fn(
        deriv_fn: Callable[[Any, Any], Any],
        y0: Any,
        t0: Any,
        t1: Any,
        method: str = "RK45",
    ) -> Callable[[Any], Any]:
        """Mathcad-style Odesolve returning an interpolating callable y(t) preserving per-component Pint units."""
        t_u = _unit_of(t0) or _unit_of(t1)
        t_start = float(t0.to(t_u).magnitude) if (t_u and isinstance(t0, pint.Quantity)) else float(t0)
        t_end = float(t1.to(t_u).magnitude) if (t_u and isinstance(t1, pint.Quantity)) else float(t1)
        y_init, y_units, is_scalar = _unwrap_ivp_state(y0)
        dim = y_init.size
        rate_units = [
            (yu / t_u) if (yu is not None and t_u is not None) else (yu if yu is not None else (t_u ** (-1) if t_u is not None else None))
            for yu in y_units
        ]

        def _rhs(t: float, y: np.ndarray) -> np.ndarray:
            t_arg = ureg.Quantity(t, t_u) if t_u is not None else t
            y_arg = _pack_ivp_state(y, y_units, is_scalar)
            out = deriv_fn(t_arg, y_arg)
            if isinstance(out, pint.Quantity):
                mag = np.atleast_1d(np.asarray(out.magnitude, dtype=float)).ravel()
                res = np.empty(dim, dtype=float)
                for idx_i in range(dim):
                    ru = rate_units[idx_i]
                    res[idx_i] = float(ureg.Quantity(float(mag[idx_i]), out.units).to(ru).magnitude) if ru is not None else float(mag[idx_i])
                return res
            raw_arr = np.atleast_1d(np.asarray(out, dtype=object)).ravel()
            res = np.empty(dim, dtype=float)
            for idx_i in range(dim):
                el = raw_arr[idx_i]
                ru = rate_units[idx_i]
                if isinstance(el, pint.Quantity):
                    res[idx_i] = float(el.to(ru).magnitude) if ru is not None else float(el.magnitude)
                else:
                    res[idx_i] = float(el)
            return res

        sol = sp_integrate.solve_ivp(
            _rhs,
            (t_start, t_end),
            y_init,
            method=str(method),
            dense_output=True,
            rtol=1e-8,
            atol=1e-10,
        )
        if not sol.success or sol.sol is None:
            raise RuntimeError(f"Odesolve ({method}) failed: {sol.message}")

        t_lo = min(t_start, t_end)
        t_hi = max(t_start, t_end)
        t_eps = 1e-9 * max(1.0, abs(t_hi - t_lo))

        def _solution_callable(tq: Any) -> Any:
            if t_u is not None and isinstance(tq, pint.Quantity):
                tv = float(tq.to(t_u).magnitude)
            else:
                tv = float(_mag(tq))
            if not math.isfinite(tv) or tv < t_lo - t_eps or tv > t_hi + t_eps:
                raise ValueError(f"Odesolve evaluation point {tv:g} is outside integration interval [{t_lo:g}, {t_hi:g}].")
            tv_safe = min(t_hi, max(t_lo, tv))
            yv = np.atleast_1d(sol.sol(tv_safe)).ravel()
            return _pack_ivp_state(yv, y_units, is_scalar)

        return _solution_callable

    # --- Regression & Approximation: linfit, genfit, loess, expfit, logfit, pwrfit ---
    def linfit_fn(vx: Any, vy: Any, F: Any) -> np.ndarray:
        """Mathcad linfit(vx, vy, F): linear least-squares fit to basis functions F(x)."""
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        if callable(F):
            rows = [np.atleast_1d(np.asarray(_mag(F(float(x))), dtype=float)).ravel() for x in xs]
            A = np.vstack(rows)
        elif isinstance(F, (list, tuple)):
            cols = [np.array([float(_mag(fn(float(x)))) for x in xs], dtype=float) for fn in F]
            A = np.column_stack(cols)
        else:
            raise TypeError("linfit: F must be a function returning a basis vector or list of functions")
        coeffs, *_ = np.linalg.lstsq(A, ys, rcond=None)
        return np.asarray(coeffs, dtype=float)

    def least_squares_fit_fn(vx: Any, vy: Any, F: Callable[..., Any], guess: Any, acc: Any = 1e-7, *_extra: Any) -> np.ndarray:
        """Mathcad LeastSquaresFit(vx, vy, F, guess, [acc]): nonlinear least squares returning column vector of parameters."""
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        p0 = np.asarray(_mag(guess), dtype=float).ravel()
        tol = max(1e-12, float(_strip_dimless(acc))) if acc is not None else 1e-7

        def _residuals(params: np.ndarray) -> np.ndarray:
            preds = []
            p_vec = params.reshape(-1, 1) if (np.asarray(_mag(guess)).ndim == 2 and np.asarray(_mag(guess)).shape[1] == 1) else params
            for x in xs:
                try:
                    val = F(float(x), p_vec)
                except Exception:
                    try:
                        val = F(float(x), params)
                    except TypeError:
                        val = F(float(x), *params.tolist())
                preds.append(float(np.asarray(_mag(val)).ravel()[0]))
            return np.array(preds, dtype=float) - ys

        res = sp_opt.least_squares(
            _residuals,
            p0,
            method="lm" if len(xs) >= len(p0) else "trf",
            xtol=tol,
            ftol=tol,
            gtol=tol,
        )
        return np.asarray(res.x, dtype=float).reshape(-1, 1)

    def vec_fn(x: Any) -> np.ndarray:
        """Convert a range/1D sequence into a Mathcad column vector (n, 1)."""
        u = _unit_of(x)
        arr = np.asarray(_mag(x), dtype=float).reshape(-1, 1)
        return ureg.Quantity(arr, u) if u is not None else arr

    def genfit_fn(vx: Any, vy: Any, vg: Any, F: Callable[..., Any]) -> np.ndarray:
        """Mathcad genfit(vx, vy, vg, F): nonlinear Levenberg-Marquardt regression."""
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        p0 = np.asarray(_mag(vg), dtype=float).ravel()

        def _residuals(params: np.ndarray) -> np.ndarray:
            preds = []
            for x in xs:
                # Support both F(x, p0, p1, ...) and F(x, params_vec)
                try:
                    val = F(float(x), *params.tolist())
                except TypeError:
                    val = F(float(x), params)
                preds.append(float(_mag(val)))
            return np.array(preds, dtype=float) - ys

        res = sp_opt.least_squares(_residuals, p0, method="lm" if len(xs) >= len(p0) else "trf")
        if not res.success:
            raise RuntimeError(f"genfit failed to converge: {res.message}")
        return np.asarray(res.x, dtype=float)

    def loess_fn(vx: Any, vy: Any, span: Any = 0.75) -> dict[str, Any]:
        """Mathcad loess(vx, vy, span): locally weighted quadratic regression model for interp()."""
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        sp_val = max(0.15, min(1.0, float(_strip_dimless(span))))
        return {"kind": "loess", "x": xs, "y": ys, "span": sp_val}

    def expfit_fn(vx: Any, vy: Any, vg: Any = None) -> np.ndarray:
        """Fit y = a * exp(b * x) + c -> returns [a, b, c] (optional initial guess vg)."""
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        if vg is not None:
            p0 = np.asarray(_mag(vg), dtype=float).ravel()[:3]
            if len(p0) < 3:
                p0 = np.pad(p0, (0, 3 - len(p0)), constant_values=1.0)
        else:
            y_shift = min(0.0, float(np.min(ys)) - 1.0)
            b_init = float(np.polyfit(xs, np.log(np.maximum(ys - y_shift, 1e-9)), 1)[0])
            p0 = np.array([float(ys[0] - y_shift), b_init, y_shift], dtype=float)
        res = sp_opt.least_squares(lambda p: p[0] * np.exp(p[1] * xs) + p[2] - ys, p0)
        return np.asarray(res.x, dtype=float)

    def logfit_fn(vx: Any, vy: Any, vg: Any = None) -> np.ndarray:
        """Mathcad logfit(vx, vy, [vg]):
        - 3-arg Mathcad form (with guess vg): y = a * ln(x + b) + c -> returns [a, b, c]
        - 2-arg simplified form: y = a * ln(x) + b -> returns [a, b]
        """
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        if vg is not None:
            p0 = np.asarray(_mag(vg), dtype=float).ravel()[:3]
            if len(p0) < 3:
                p0 = np.pad(p0, (0, 3 - len(p0)), constant_values=0.0)
            min_x = float(np.min(xs))
            lb = [-np.inf, -min_x + 1e-9, -np.inf]
            ub = [np.inf, np.inf, np.inf]
            if p0[1] <= lb[1]:
                p0 = p0.copy()
                p0[1] = lb[1] + 0.1
            res = sp_opt.least_squares(lambda p: p[0] * np.log(xs + p[1]) + p[2] - ys, p0, bounds=(lb, ub))
            return np.asarray(res.x, dtype=float)
        a, b = np.polyfit(np.log(xs), ys, 1)
        return np.array([float(a), float(b)], dtype=float)

    def pwrfit_fn(vx: Any, vy: Any, vg: Any = None) -> np.ndarray:
        """Mathcad pwrfit(vx, vy, [vg]):
        - 3-arg Mathcad form (with guess vg): y = a * x^b + c -> returns [a, b, c]
        - 2-arg simplified form: y = a * x^b -> returns [a, b]
        """
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        if vg is not None:
            p0 = np.asarray(_mag(vg), dtype=float).ravel()[:3]
            if len(p0) < 3:
                p0 = np.pad(p0, (0, 3 - len(p0)), constant_values=1.0)
            res = sp_opt.least_squares(lambda p: p[0] * np.power(xs, p[1]) + p[2] - ys, p0)
            return np.asarray(res.x, dtype=float)
        b, ln_a = np.polyfit(np.log(xs), np.log(ys), 1)
        return np.array([float(math.exp(ln_a)), float(b)], dtype=float)

    def lgsfit_fn(vx: Any, vy: Any, vg: Any = None) -> np.ndarray:
        """Mathcad lgsfit(vx, vy, [vg]): logistic fit y = a / (1 + b * exp(-c * x)) -> [a, b, c]."""
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        if vg is not None:
            p0 = np.asarray(_mag(vg), dtype=float).ravel()[:3]
            if len(p0) < 3:
                p0 = np.pad(p0, (0, 3 - len(p0)), constant_values=1.0)
        else:
            p0 = np.array([float(np.max(ys)) if np.max(np.abs(ys)) > 0 else 1.0, 1.0, 1.0], dtype=float)
        res = sp_opt.least_squares(lambda p: p[0] / (1.0 + p[1] * np.exp(-p[2] * xs)) - ys, p0)
        return np.asarray(res.x, dtype=float)

    def sinfit_fn(vx: Any, vy: Any, vg: Any = None) -> np.ndarray:
        """Mathcad sinfit(vx, vy, [vg]): sinusoidal fit y = a * sin(x + b) + c -> [a, b, c]."""
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        if vg is not None:
            p0 = np.asarray(_mag(vg), dtype=float).ravel()[:3]
            if len(p0) < 3:
                p0 = np.pad(p0, (0, 3 - len(p0)), constant_values=0.0)
        else:
            p0 = np.array([0.5 * float(np.ptp(ys)) or 1.0, 0.0, float(np.mean(ys))], dtype=float)
        res = sp_opt.least_squares(lambda p: p[0] * np.sin(xs + p[1]) + p[2] - ys, p0)
        return np.asarray(res.x, dtype=float)

    # --- Matrix, Vector & Lookup (ORIGIN-aware) ---
    def submatrix(M: Any, r1: Any, r2: Any, c1: Any, c2: Any) -> Any:
        u = _unit_of(M)
        arr = np.asarray(_mag(M))
        was_1d = arr.ndim == 1
        if was_1d:
            arr = arr.reshape(-1, 1)
        ir1 = _origin_idx(r1, arr.shape[0])
        ir2_idx = _origin_idx(r2, arr.shape[0])
        ic1 = _origin_idx(c1, arr.shape[1])
        ic2_idx = _origin_idx(c2, arr.shape[1])
        if ir1 > ir2_idx or ic1 > ic2_idx:
            raise IndexError("submatrix start index exceeds end index.")
        sub = arr[ir1 : ir2_idx + 1, ic1 : ic2_idx + 1]
        if was_1d and sub.ndim == 2 and sub.shape[1] == 1:
            sub = sub.ravel()
        return ureg.Quantity(sub, u) if u is not None else sub

    def identity(n: Any) -> np.ndarray:
        return np.eye(int(_strip_dimless(n)), dtype=float)

    def eigenvals(M: Any) -> Any:
        u = M.units if isinstance(M, pint.Quantity) else None
        raw = _mag(M)
        if isinstance(raw, np.ndarray) and raw.dtype == object:
            # Extract homogeneous Pint unit from an object matrix of Quantities
            flat_items = list(raw.ravel())
            first_q = next((it for it in flat_items if isinstance(it, pint.Quantity)), None)
            if first_q is not None and u is None:
                u = first_q.units
                conv = []
                for it in flat_items:
                    if isinstance(it, pint.Quantity):
                        conv.append(float(it.to(u).magnitude))
                    else:
                        conv.append(float(it))
                arr = np.asarray(conv, dtype=float).reshape(raw.shape)
            else:
                arr = np.asarray([float(_mag(it)) for it in flat_items], dtype=float).reshape(raw.shape)
        else:
            arr = np.asarray(raw, dtype=float)
        vals = np.linalg.eigvals(arr)
        order = np.lexsort((-np.abs(vals), -np.real(vals)))
        vals = vals[order]
        if np.all(np.abs(np.imag(vals)) < 1e-10):
            vals = np.real(vals)
        return ureg.Quantity(vals, u) if u is not None else vals

    def eigenvecs(M: Any, side: str = "R") -> np.ndarray:
        arr = np.asarray(_mag(M), dtype=float)
        if str(side).strip().upper() == "L":
            vals, vecs = np.linalg.eig(arr.T)
        else:
            vals, vecs = np.linalg.eig(arr)
        order = np.lexsort((-np.abs(vals), -np.real(vals)))
        vecs = vecs[:, order]
        # Canonical sign: largest-magnitude component positive (matches LAPACK/Mathcad Prime)
        for c in range(vecs.shape[1]):
            col = vecs[:, c]
            idx_m = int(np.argmax(np.abs(col)))
            if np.real(col[idx_m]) < 0:
                vecs[:, c] = -col
        if np.all(np.abs(np.imag(vecs)) < 1e-10):
            return np.real(vecs)
        return vecs

    def genvals_fn(M: Any, N: Any) -> np.ndarray:
        from scipy import linalg as sp_linalg
        vals = sp_linalg.eigvals(np.asarray(_mag(M), dtype=float), np.asarray(_mag(N), dtype=float))
        if np.all(np.abs(np.imag(vals)) < 1e-10):
            return np.real(vals)
        return vals

    def genvecs_fn(M: Any, N: Any, side: str = "R") -> np.ndarray:
        from scipy import linalg as sp_linalg
        aM = np.asarray(_mag(M), dtype=float)
        aN = np.asarray(_mag(N), dtype=float)
        if str(side).strip().upper() == "L":
            vals, vecs = sp_linalg.eig(aM.T, aN.T)
        else:
            vals, vecs = sp_linalg.eig(aM, aN)
        order = np.argsort(-np.abs(vals))
        vecs = vecs[:, order]
        # Mathcad normalizes each generalized eigenvector so max-abs component is 1.0
        for c in range(vecs.shape[1]):
            col = vecs[:, c]
            idx_m = int(np.argmax(np.abs(col)))
            if abs(col[idx_m]) > 1e-12:
                vecs[:, c] = col / col[idx_m]
        if np.all(np.abs(np.imag(vecs)) < 1e-10):
            return np.real(vecs)
        return vecs

    def svds_fn(M: Any) -> np.ndarray:
        return np.linalg.svd(np.asarray(_mag(M), dtype=float), compute_uv=False)

    def is_scalar_fn(x: Any) -> int:
        v = _mag(x)
        return 0 if isinstance(v, (np.ndarray, list, tuple)) else 1

    def is_array_fn(x: Any) -> int:
        v = _mag(x)
        return 1 if isinstance(v, (np.ndarray, list, tuple)) else 0

    def is_string_fn(x: Any) -> int:
        return 1 if isinstance(x, str) else 0

    def matcol(M: Any, col: Any) -> Any:
        u = _unit_of(M)
        raw = np.asarray(_mag(M))
        arr = raw.reshape(-1, 1) if raw.ndim == 1 else np.atleast_2d(raw)
        j = _origin_idx(col, arr.shape[1])
        res = arr[:, j]
        return ureg.Quantity(res, u) if u is not None else res

    def matrow(M: Any, row: Any) -> Any:
        u = _unit_of(M)
        raw = np.asarray(_mag(M))
        arr = raw.reshape(-1, 1) if raw.ndim == 1 else np.atleast_2d(raw)
        i = _origin_idx(row, arr.shape[0])
        res = arr[i : i + 1, :]
        return ureg.Quantity(res, u) if u is not None else res

    def length(v: Any) -> int:
        return int(np.asarray(_mag(v)).size)

    def last(v: Any) -> int:
        return int(np.asarray(_mag(v)).size) - 1 + origin

    def sort_fn(v: Any) -> Any:
        u = _unit_of(v)
        arr = np.asarray(_mag(v)).ravel()
        if arr.dtype == object:
            # Handle object arrays containing Pint Quantities (possibly mixed with bare 0.0)
            q_unit = next((x.units for x in arr if isinstance(x, pint.Quantity)), None)
            if q_unit is not None:
                vals_q: list[float] = []
                all_compat = True
                for x in arr:
                    if isinstance(x, pint.Quantity):
                        try:
                            vals_q.append(float(x.to(q_unit).magnitude))
                        except Exception:
                            all_compat = False
                            break
                    elif isinstance(x, (int, float, np.number)) and float(x) == 0.0:
                        vals_q.append(0.0)
                    else:
                        all_compat = False
                        break
                if all_compat:
                    return ureg.Quantity(np.sort(np.asarray(vals_q, dtype=float)), q_unit)
            order = np.argsort([
                float(x.to_base_units().magnitude) if isinstance(x, pint.Quantity) else float(x)
                for x in arr
            ])
            return arr[order]
        res = np.sort(np.asarray(arr, dtype=float))
        return ureg.Quantity(res, u) if u is not None else res

    def reverse_fn(v: Any) -> Any:
        u = _unit_of(v)
        res = np.asarray(_mag(v))[::-1]
        return ureg.Quantity(res, u) if u is not None else res

    def csort(M: Any, col: Any) -> Any:
        u = _unit_of(M)
        raw = np.asarray(_mag(M))
        arr = raw.reshape(-1, 1) if raw.ndim == 1 else np.atleast_2d(raw)
        j = _origin_idx(col, arr.shape[1])
        if arr.dtype == object:
            def _key(x: Any) -> float:
                if isinstance(x, pint.Quantity):
                    try:
                        return float(x.to_base_units().magnitude)
                    except Exception:
                        return float(x.magnitude)
                return float(x)
            order = np.argsort([_key(x) for x in arr[:, j]])
            res = arr[order]
            return ureg.Quantity(res, u) if u is not None else res
        arr_f = np.asarray(arr, dtype=float)
        order = np.argsort(arr_f[:, j])
        res = arr_f[order]
        return ureg.Quantity(res, u) if u is not None else res

    def rsort(M: Any, row: Any) -> Any:
        u = _unit_of(M)
        arr = np.atleast_2d(np.asarray(_mag(M)))
        i = _origin_idx(row, arr.shape[0])
        if arr.dtype == object:
            def _key(x: Any) -> float:
                if isinstance(x, pint.Quantity):
                    try:
                        return float(x.to_base_units().magnitude)
                    except Exception:
                        return float(x.magnitude)
                return float(x)
            order = np.argsort([_key(x) for x in arr[i, :]])
            res = arr[:, order]
            return ureg.Quantity(res, u) if u is not None else res
        arr_f = np.asarray(arr, dtype=float)
        order = np.argsort(arr_f[i, :])
        res = arr_f[:, order]
        return ureg.Quantity(res, u) if u is not None else res

    def match_fn(z: Any, A: Any) -> Any:
        arr = np.asarray(_mag(A))
        target = _mag(z)
        def _eq(v: Any) -> bool:
            if isinstance(z, pint.Quantity) and isinstance(v, pint.Quantity):
                try:
                    return abs(float(v.to(z.units).magnitude) - float(z.magnitude)) < 1e-9
                except Exception:
                    return False
            if isinstance(z, pint.Quantity) and isinstance(v, (int, float, np.number)):
                return False
            if isinstance(v, pint.Quantity) and isinstance(target, (int, float)):
                return False
            if isinstance(target, (int, float)) and isinstance(v, (int, float, np.number)):
                return abs(float(v) - float(target)) < 1e-9
            try:
                return bool(v == target)
            except Exception:
                return False

        # Mathcad: 1D vector or column vector (N, 1) -> vector of row indices
        if arr.ndim == 1 or (arr.ndim == 2 and arr.shape[1] == 1):
            hits = [int(i) + origin for i, v in enumerate(arr.ravel()) if _eq(v)]
            return np.array(hits, dtype=float)
        # 2D matrix (including row vector 1xN): column-major scan returning [row, col] index pairs
        pairs = []
        for c in range(arr.shape[1]):
            for r in range(arr.shape[0]):
                if _eq(arr[r, c]):
                    pairs.append(np.array([r + origin, c + origin], dtype=float))
        if len(pairs) == 1:
            return pairs[0]
        return np.array(pairs, dtype=float) if pairs else np.array([], dtype=float)

    def vhlookup_fn(row_key: Any, col_key: Any, M: Any) -> Any:
        arr = np.asarray(_mag(M), dtype=object)
        r_hits = [r for r in range(arr.shape[0]) if arr[r, 0] == row_key]
        c_hits = [c for c in range(arr.shape[1]) if arr[0, c] == col_key]
        if not r_hits or not c_hits:
            raise ValueError(f"vhlookup: ({row_key!r}, {col_key!r}) not found")
        val = arr[r_hits[0], c_hits[0]]
        try:
            return float(val)
        except Exception:
            return val

    def lookup(z: Any, A: Any, B: Any) -> Any:
        uB = _unit_of(B)
        arrA = np.asarray(_mag(A)).ravel()
        arrB = np.asarray(_mag(B)).ravel()
        target = _mag(z)
        out = [arrB[i] for i, v in enumerate(arrA) if (abs(float(v) - float(target)) < 1e-9 if isinstance(target, (int, float)) else v == target)]
        if not out:
            raise ValueError(f"lookup: value {z} not found")
        res = float(out[0]) if len(out) == 1 else np.array(out)
        return ureg.Quantity(res, uB) if uB is not None else res

    def vlookup(z: Any, M: Any, col: Any) -> Any:
        uM = _unit_of(M)
        arr = np.atleast_2d(np.asarray(_mag(M)))
        j = _origin_idx(col, arr.shape[1])
        res = lookup(z, arr[:, 0], arr[:, j])
        return ureg.Quantity(res, uM) if uM is not None else res

    # --- Splines & Regression ---
    def _ppoly_from_second_derivs(x_arr: np.ndarray, y_arr: np.ndarray, m_arr: np.ndarray) -> sp_interp.PPoly:
        """Reconstruct a piecewise cubic spline PPoly from knots (x, y) and nodal second derivatives M = S''(x)."""
        h = np.diff(x_arr)
        c3 = (m_arr[1:] - m_arr[:-1]) / (6.0 * h)
        c2 = m_arr[:-1] / 2.0
        c1 = (y_arr[1:] - y_arr[:-1]) / h - h * (2.0 * m_arr[:-1] + m_arr[1:]) / 6.0
        c0 = y_arr[:-1]
        return sp_interp.PPoly(np.vstack([c3, c2, c1, c0]), x_arr)

    def _spline_vector(xs: Any, ys: Any, mode_code: int) -> Any:
        """Return Mathcad-compatible cubic spline vector `[type_code, 3, 1, S''(x_0), ..., S''(x_{n-1})]`
        or a 2D bivariate tensor-product cubic spline descriptor when `ys` is a 2D grid matrix and `xs` has 2 columns.
        """
        x_raw = np.asarray(_mag(xs), dtype=float)
        y_raw = np.asarray(_mag(ys), dtype=float)
        if y_raw.ndim == 2 and y_raw.shape[0] > 1 and y_raw.shape[1] > 1 and x_raw.ndim == 2 and x_raw.shape[1] == 2:
            x_grid = x_raw[: y_raw.shape[0], 0].astype(float)
            y_grid = x_raw[: y_raw.shape[1], 1].astype(float)
            kx = min(3, len(x_grid) - 1)
            ky = min(3, len(y_grid) - 1)
            rbs = sp_interp.RectBivariateSpline(x_grid, y_grid, y_raw, kx=kx, ky=ky)
            return {
                "kind": "spline2d",
                "mode": mode_code,
                "spline2d": rbs,
                "x_unit": _unit_of(xs),
                "y_unit": _unit_of(ys),
            }
        x_arr = x_raw.ravel()
        y_arr = y_raw.ravel()
        n = len(x_arr)
        if mode_code == 2 and n >= 4:
            # Parabolic boundary conditions: S''(x_0) = S''(x_1) and S''(x_{n-1}) = S''(x_{n-2})
            h = np.diff(x_arr)
            A = np.zeros((n, n), dtype=float)
            rhs = np.zeros(n, dtype=float)
            A[0, 0], A[0, 1] = 1.0, -1.0
            A[n - 1, n - 2], A[n - 1, n - 1] = -1.0, 1.0
            for i in range(1, n - 1):
                A[i, i - 1] = h[i - 1] / 6.0
                A[i, i] = (h[i - 1] + h[i]) / 3.0
                A[i, i + 1] = h[i] / 6.0
                rhs[i] = (y_arr[i + 1] - y_arr[i]) / h[i] - (y_arr[i] - y_arr[i - 1]) / h[i - 1]
            m_vals = np.linalg.solve(A, rhs)
        else:
            bc = "natural" if mode_code == 1 else "not-a-knot"
            cs = sp_interp.CubicSpline(x_arr, y_arr, bc_type=bc)
            m_vals = np.asarray(cs(x_arr, 2), dtype=float).ravel()
        return np.concatenate(([float(mode_code), 3.0, 1.0], m_vals))

    def cspline_coeffs(xs: Any, ys: Any, xq: Any = None) -> Any:
        """Supports both 3-arg direct evaluation cspline(vx, vy, x) and Mathcad 2-arg cspline(vx, vy) + interp."""
        vec = _spline_vector(xs, ys, 0)
        if xq is not None:
            return interp(vec, xs, ys, xq)
        return vec

    def lspline(xs: Any, ys: Any) -> np.ndarray:
        return _spline_vector(xs, ys, 1)

    def pspline(xs: Any, ys: Any) -> np.ndarray:
        """Mathcad parabolic cubic spline: S''(x_0) = S''(x_1) and S''(x_{n-1}) = S''(x_n)."""
        return _spline_vector(xs, ys, 2)

    def interp(vs: Any, vx: Any, vy: Any, xq: Any) -> Any:
        vs_arr = np.asarray(_mag(vs), dtype=float).ravel() if isinstance(vs, (np.ndarray, list, tuple)) else None
        if vs_arr is not None and len(vs_arr) >= 4 and vs_arr[0] == 3.0 and vs_arr[1] == 3.0:
            # Polynomial regression descriptor produced by regress(vx, vy, k)
            deg_k = int(round(float(vs_arr[2])))
            coeffs_asc = vs_arr[3 : 3 + deg_k + 1]
            xv = float(_mag(xq))
            val = float(sum(float(c) * (xv ** p) for p, c in enumerate(coeffs_asc)))
            yu = _unit_of(vy)
            return ureg.Quantity(val, yu) if yu is not None else val
        if isinstance(vs, dict) and vs.get("kind") == "loess":
            xs = vs["x"]
            ys = vs["y"]
            span = vs["span"]
            xv = float(_mag(xq))
            k = max(3, int(math.ceil(span * len(xs))))
            dists = np.abs(xs - xv)
            order = np.argsort(dists)[:k]
            xk, yk, dk = xs[order], ys[order], dists[order]
            dmax = max(float(dk[-1]), 1e-12)
            u = np.clip(dk / dmax, 0.0, 1.0)
            w = (1.0 - u ** 3) ** 3
            deg = 2 if len(xk) >= 3 else 1
            X = np.vstack([xk ** p for p in range(deg + 1)]).T
            W = w[:, None]
            beta, *_ = np.linalg.lstsq(X * np.sqrt(W), yk * np.sqrt(w), rcond=None)
            return float(sum(beta[p] * (xv ** p) for p in range(deg + 1)))
        if isinstance(vs, dict) and vs.get("kind") == "spline2d":
            rbs = vs["spline2d"]
            xu, yu = vs.get("x_unit"), vs.get("y_unit")
            pt_raw = xq.to(xu).magnitude if (xu is not None and isinstance(xq, pint.Quantity)) else _mag(xq)
            pt = np.asarray(pt_raw, dtype=float).ravel()
            if pt.size < 2:
                raise ValueError("2D spline interp requires a 2-element query vector [x, y]")
            val2 = float(rbs.ev(float(pt[0]), float(pt[1])))
            return ureg.Quantity(val2, yu) if yu is not None else val2
        if isinstance(vs, dict) and "spline" in vs:
            cs = vs["spline"]
            xu, yu = vs["x_unit"], vs["y_unit"]
        elif vs_arr is not None and len(vs_arr) >= 5 and vs_arr[0] in (0.0, 1.0, 2.0) and vs_arr[1] == 3.0 and vs_arr[2] == 1.0:
            x_arr = np.asarray(_mag(vx), dtype=float).ravel()
            y_arr = np.asarray(_mag(vy), dtype=float).ravel()
            m_arr = vs_arr[3 : 3 + len(x_arr)]
            if len(m_arr) == len(x_arr):
                cs = _ppoly_from_second_derivs(x_arr, y_arr, m_arr)
            else:
                cs = sp_interp.CubicSpline(x_arr, y_arr)
            xu, yu = _unit_of(vx), _unit_of(vy)
        else:
            cs = sp_interp.CubicSpline(np.asarray(_mag(vx), dtype=float).ravel(), np.asarray(_mag(vy), dtype=float).ravel())
            xu, yu = _unit_of(vx), _unit_of(vy)
        xq_mag = xq.magnitude if isinstance(xq, pint.Quantity) else xq
        if isinstance(xq_mag, (np.ndarray, list, tuple)):
            q_arr = xq.to(xu).magnitude if (xu and isinstance(xq, pint.Quantity)) else xq_mag
            q_arr = np.asarray(q_arr, dtype=float)
            res_arr = np.asarray(cs(q_arr), dtype=float)
            return ureg.Quantity(res_arr, yu) if yu is not None else res_arr
        xv = float(xq.to(xu).magnitude) if (xu and isinstance(xq, pint.Quantity)) else float(_mag(xq))
        res = float(cs(xv))
        return ureg.Quantity(res, yu) if yu is not None else res

    def slope(vx: Any, vy: Any) -> float:
        x = np.asarray(_mag(vx), dtype=float).ravel()
        y = np.asarray(_mag(vy), dtype=float).ravel()
        return float(np.polyfit(x, y, 1)[0])

    def intercept(vx: Any, vy: Any) -> float:
        x = np.asarray(_mag(vx), dtype=float).ravel()
        y = np.asarray(_mag(vy), dtype=float).ravel()
        return float(np.polyfit(x, y, 1)[1])

    def line(vx: Any, vy: Any) -> np.ndarray:
        x = np.asarray(_mag(vx), dtype=float).ravel()
        y = np.asarray(_mag(vy), dtype=float).ravel()
        m, b = np.polyfit(x, y, 1)
        return np.array([b, m], dtype=float)

    def polyfit(vx: Any, vy: Any, deg: Any) -> np.ndarray:
        x = np.asarray(_mag(vx), dtype=float).ravel()
        y = np.asarray(_mag(vy), dtype=float).ravel()
        return np.polyfit(x, y, int(_strip_dimless(deg)))[::-1]

    # --- Statistics & Probability ---
    def median(v: Any, size: Any = None) -> Any:
        if size is not None:
            return median2d(v, size)
        u = _unit_of(v)
        val = float(np.median(np.asarray(_mag(v), dtype=float)))
        return ureg.Quantity(val, u) if u is not None else val

    def var_pop(v: Any) -> Any:
        u = _unit_of(v)
        val = float(np.var(np.asarray(_mag(v), dtype=float), ddof=0))
        return ureg.Quantity(val, u ** 2) if u is not None else val

    def var_sample(v: Any) -> Any:
        u = _unit_of(v)
        val = float(np.var(np.asarray(_mag(v), dtype=float), ddof=1))
        return ureg.Quantity(val, u ** 2) if u is not None else val

    def stdev_pop(v: Any) -> Any:
        u = _unit_of(v)
        val = float(np.std(np.asarray(_mag(v), dtype=float), ddof=0))
        return ureg.Quantity(val, u) if u is not None else val

    def corr(vx: Any, vy: Any) -> float:
        x = np.asarray(_mag(vx), dtype=float).ravel()
        y = np.asarray(_mag(vy), dtype=float).ravel()
        return float(np.corrcoef(x, y)[0, 1])

    def dnorm(x: Any, mu: Any = 0.0, sigma: Any = 1.0) -> float:
        return float(sp_stats.norm.pdf(float(_mag(x)), loc=float(_mag(mu)), scale=float(_mag(sigma))))

    def pnorm(x: Any, mu: Any = 0.0, sigma: Any = 1.0) -> float:
        return float(sp_stats.norm.cdf(float(_mag(x)), loc=float(_mag(mu)), scale=float(_mag(sigma))))

    def qnorm(p: Any, mu: Any = 0.0, sigma: Any = 1.0) -> float:
        return float(sp_stats.norm.ppf(float(_mag(p)), loc=float(_mag(mu)), scale=float(_mag(sigma))))

    _seed_state = [1]
    _rng_state = [np.random.default_rng(_seed_state[0])]

    def seed_fn(x: Any = 1) -> int:
        prev = _seed_state[0]
        try:
            _seed_state[0] = int(round(float(_strip_dimless(x))))
            _rng_state[0] = np.random.default_rng(abs(_seed_state[0]))
        except Exception:
            pass
        return prev

    def time_fn(x: Any = 0) -> float:
        import time as _tmod

        return float(_tmod.time())

    def rnd_fn(x: Any) -> Any:
        """Mathcad rnd(x): uniform random number in [0, x], preserving Pint units."""
        u = _unit_of(x)
        mag = float(_mag(x))
        val = float(_rng_state[0].uniform(0.0, mag))
        return ureg.Quantity(val, u) if u is not None else val

    _MAX_RNG_SAMPLES = 2_000_000

    def _rng_size(m: Any) -> int:
        sz = int(round(float(_strip_dimless(m))))
        if sz < 0 or sz > _MAX_RNG_SAMPLES:
            raise ValueError(f"Random sample size {sz} out of bounds [0, {_MAX_RNG_SAMPLES}]")
        return sz

    def runif_fn(m: Any, a: Any = 0.0, b: Any = 1.0) -> np.ndarray:
        return _rng_state[0].uniform(float(_strip_dimless(a)), float(_strip_dimless(b)), size=_rng_size(m))

    def rnorm(m: Any, mu: Any = 0.0, sigma: Any = 1.0) -> np.ndarray:
        return _rng_state[0].normal(loc=float(_mag(mu)), scale=float(_mag(sigma)), size=_rng_size(m))

    def rpois_fn(m: Any, lam: Any) -> np.ndarray:
        return _rng_state[0].poisson(lam=float(_strip_dimless(lam)), size=_rng_size(m)).astype(float)

    def rexp_fn(m: Any, r: Any) -> np.ndarray:
        rate = float(_strip_dimless(r))
        if not math.isfinite(rate) or rate <= 0.0:
            raise ValueError("rexp rate must be positive")
        return _rng_state[0].exponential(scale=1.0 / rate, size=_rng_size(m))

    # --- Additional Mathcad Prime probability distributions & outlier tests ---
    def _dist_eval(fn_call: Callable[..., Any], x_or_p: Any, *params: Any) -> Any:
        xv = _mag(x_or_p)
        if isinstance(xv, np.ndarray):
            return np.asarray(fn_call(np.asarray(xv, dtype=float), *params), dtype=float)
        return float(fn_call(float(xv), *params))

    def dbeta_fn(x: Any, s1: Any, s2: Any) -> Any:
        return _dist_eval(sp_stats.beta.pdf, x, float(_strip_dimless(s1)), float(_strip_dimless(s2)))

    def pbeta_fn(x: Any, s1: Any, s2: Any) -> Any:
        return _dist_eval(sp_stats.beta.cdf, x, float(_strip_dimless(s1)), float(_strip_dimless(s2)))

    def qbeta_fn(p: Any, s1: Any, s2: Any) -> Any:
        return _dist_eval(sp_stats.beta.ppf, p, float(_strip_dimless(s1)), float(_strip_dimless(s2)))

    def rbeta_fn(m: Any, s1: Any, s2: Any) -> np.ndarray:
        return _rng_state[0].beta(float(_strip_dimless(s1)), float(_strip_dimless(s2)), size=_rng_size(m))

    def dgamma_fn(x: Any, s: Any, scale: Any = 1.0) -> Any:
        return _dist_eval(lambda v, a, sc: sp_stats.gamma.pdf(v, a, scale=sc), x, float(_strip_dimless(s)), float(_strip_dimless(scale)))

    def pgamma_fn(x: Any, s: Any, scale: Any = 1.0) -> Any:
        return _dist_eval(lambda v, a, sc: sp_stats.gamma.cdf(v, a, scale=sc), x, float(_strip_dimless(s)), float(_strip_dimless(scale)))

    def qgamma_fn(p: Any, s: Any, scale: Any = 1.0) -> Any:
        return _dist_eval(lambda v, a, sc: sp_stats.gamma.ppf(v, a, scale=sc), p, float(_strip_dimless(s)), float(_strip_dimless(scale)))

    def rgamma_fn(m: Any, s: Any, scale: Any = 1.0) -> np.ndarray:
        return _rng_state[0].gamma(float(_strip_dimless(s)), scale=float(_strip_dimless(scale)), size=_rng_size(m))

    def dlogis_fn(x: Any, l: Any, s: Any) -> Any:
        return _dist_eval(lambda v, loc, sc: sp_stats.logistic.pdf(v, loc=loc, scale=sc), x, float(_strip_dimless(l)), float(_strip_dimless(s)))

    def plogis_fn(x: Any, l: Any, s: Any) -> Any:
        return _dist_eval(lambda v, loc, sc: sp_stats.logistic.cdf(v, loc=loc, scale=sc), x, float(_strip_dimless(l)), float(_strip_dimless(s)))

    def qlogis_fn(p: Any, l: Any, s: Any) -> Any:
        return _dist_eval(lambda v, loc, sc: sp_stats.logistic.ppf(v, loc=loc, scale=sc), p, float(_strip_dimless(l)), float(_strip_dimless(s)))

    def rlogis_fn(m: Any, l: Any, s: Any) -> np.ndarray:
        return _rng_state[0].logistic(loc=float(_strip_dimless(l)), scale=float(_strip_dimless(s)), size=_rng_size(m))

    def dgeom_fn(k: Any, p: Any) -> Any:
        # Mathcad Prime geometric distribution is 0-based: P(X=k) = p*(1-p)^k, k=0,1,2,...
        return _dist_eval(lambda v, pr: sp_stats.geom.pmf(v, pr, loc=-1), k, float(_strip_dimless(p)))

    def pgeom_fn(k: Any, p: Any) -> Any:
        return _dist_eval(lambda v, pr: sp_stats.geom.cdf(v, pr, loc=-1), k, float(_strip_dimless(p)))

    def qgeom_fn(q: Any, p: Any) -> Any:
        return _dist_eval(lambda v, pr: sp_stats.geom.ppf(v, pr, loc=-1), q, float(_strip_dimless(p)))

    def rgeom_fn(m: Any, p: Any) -> np.ndarray:
        return (_rng_state[0].geometric(float(_strip_dimless(p)), size=_rng_size(m)) - 1).astype(float)

    def dnbinom_fn(k: Any, size: Any, p: Any) -> Any:
        return _dist_eval(sp_stats.nbinom.pmf, k, float(_strip_dimless(size)), float(_strip_dimless(p)))

    def pnbinom_fn(k: Any, size: Any, p: Any) -> Any:
        return _dist_eval(sp_stats.nbinom.cdf, k, float(_strip_dimless(size)), float(_strip_dimless(p)))

    def qnbinom_fn(q: Any, size: Any, p: Any) -> Any:
        return _dist_eval(sp_stats.nbinom.ppf, q, float(_strip_dimless(size)), float(_strip_dimless(p)))

    def rnbinom_fn(m: Any, size: Any, p: Any) -> np.ndarray:
        return _rng_state[0].negative_binomial(float(_strip_dimless(size)), float(_strip_dimless(p)), size=_rng_size(m)).astype(float)

    def dhypergeom_fn(m_k: Any, a: Any, b: Any, n: Any) -> Any:
        aa, bb, nn = int(round(float(_strip_dimless(a)))), int(round(float(_strip_dimless(b)))), int(round(float(_strip_dimless(n))))
        return _dist_eval(lambda v: sp_stats.hypergeom.pmf(v, aa + bb, aa, nn), m_k)

    def phypergeom_fn(m_k: Any, a: Any, b: Any, n: Any) -> Any:
        aa, bb, nn = int(round(float(_strip_dimless(a)))), int(round(float(_strip_dimless(b)))), int(round(float(_strip_dimless(n))))
        return _dist_eval(lambda v: sp_stats.hypergeom.cdf(v, aa + bb, aa, nn), m_k)

    def qhypergeom_fn(p: Any, a: Any, b: Any, n: Any) -> Any:
        aa, bb, nn = int(round(float(_strip_dimless(a)))), int(round(float(_strip_dimless(b)))), int(round(float(_strip_dimless(n))))
        return _dist_eval(lambda v: sp_stats.hypergeom.ppf(v, aa + bb, aa, nn), p)

    def rhypergeom_fn(m: Any, a: Any, b: Any, n: Any) -> np.ndarray:
        aa, bb, nn = int(round(float(_strip_dimless(a)))), int(round(float(_strip_dimless(b)))), int(round(float(_strip_dimless(n))))
        return _rng_state[0].hypergeometric(aa, bb, nn, size=_rng_size(m)).astype(float)

    def dcauchy_fn(x: Any, l: Any, s: Any) -> Any:
        return _dist_eval(lambda v, loc, sc: sp_stats.cauchy.pdf(v, loc=loc, scale=sc), x, float(_strip_dimless(l)), float(_strip_dimless(s)))

    def pcauchy_fn(x: Any, l: Any, s: Any) -> Any:
        return _dist_eval(lambda v, loc, sc: sp_stats.cauchy.cdf(v, loc=loc, scale=sc), x, float(_strip_dimless(l)), float(_strip_dimless(s)))

    def qcauchy_fn(p: Any, l: Any, s: Any) -> Any:
        return _dist_eval(lambda v, loc, sc: sp_stats.cauchy.ppf(v, loc=loc, scale=sc), p, float(_strip_dimless(l)), float(_strip_dimless(s)))

    def rcauchy_fn(m: Any, l: Any, s: Any) -> np.ndarray:
        return sp_stats.cauchy.rvs(loc=float(_strip_dimless(l)), scale=float(_strip_dimless(s)), size=_rng_size(m), random_state=_rng_state[0])

    def dlnorm_fn(x: Any, mu: Any, sigma: Any) -> Any:
        return _dist_eval(lambda v, s, sc: sp_stats.lognorm.pdf(v, s, scale=sc), x, float(_strip_dimless(sigma)), math.exp(float(_strip_dimless(mu))))

    def plnorm_fn(x: Any, mu: Any, sigma: Any) -> Any:
        return _dist_eval(lambda v, s, sc: sp_stats.lognorm.cdf(v, s, scale=sc), x, float(_strip_dimless(sigma)), math.exp(float(_strip_dimless(mu))))

    def qlnorm_fn(p: Any, mu: Any, sigma: Any) -> Any:
        return _dist_eval(lambda v, s, sc: sp_stats.lognorm.ppf(v, s, scale=sc), p, float(_strip_dimless(sigma)), math.exp(float(_strip_dimless(mu))))

    def rlnorm_fn(m: Any, mu: Any, sigma: Any) -> np.ndarray:
        return _rng_state[0].lognormal(mean=float(_strip_dimless(mu)), sigma=float(_strip_dimless(sigma)), size=_rng_size(m))

    def grubbs_fn(v: Any, p: Any = 0.95) -> Any:
        """Mathcad Grubbs(v, p): return [[idx, z_score, g_crit - g_stat]] using population stdev (ddof=0).

        For a 2D matrix with >= 2 columns, searches across the whole matrix and returns a 2-element
        column vector [[row + origin], [col + origin]] as the outlier index.
        """
        raw = np.asarray(_mag(v), dtype=float)
        is_2d = raw.ndim == 2 and raw.shape[1] > 1 and raw.shape[0] > 1
        flat = raw.ravel()
        n = len(flat)
        if n < 3:
            return float("nan")
        mean_v = float(np.mean(flat))
        sd_v = float(np.std(flat, ddof=0))
        if sd_v <= 0.0:
            return float("nan")
        devs = np.abs(flat - mean_v)
        pos = int(np.argmax(devs))
        g_stat = float(devs[pos] / sd_v)
        pv = float(_strip_dimless(p))
        alpha = max(1e-12, min(1.0 - 1e-12, 1.0 - pv))
        t_crit = float(sp_stats.t.ppf(1.0 - alpha / (2.0 * n), df=n - 2))
        g_crit = ((n - 1.0) / math.sqrt(n)) * math.sqrt((t_crit ** 2) / (n - 2.0 + t_crit ** 2))
        diff = float(g_crit - g_stat)
        if is_2d:
            r_i, c_i = divmod(pos, raw.shape[1])
            idx_obj: Any = np.array([[float(r_i + origin)], [float(c_i + origin)]], dtype=float)
            out = np.empty((1, 3), dtype=object)
            out[0, 0] = idx_obj
            out[0, 1] = g_stat
            out[0, 2] = diff
            return out
        return np.array([[float(pos + origin), g_stat, diff]], dtype=float)

    def three_sigma_fn(v: Any) -> Any:
        """Mathcad ThreeSigma(v): return [[idx, z_score]] of the most extreme element (ddof=0)."""
        raw = np.asarray(_mag(v), dtype=float)
        a_np = raw.ravel()
        if len(a_np) < 2:
            return float("nan")
        mean_v = float(np.mean(a_np))
        sd_v = float(np.std(a_np, ddof=0))
        if sd_v <= 0.0:
            return float("nan")
        devs = np.abs(a_np - mean_v)
        pos = int(np.argmax(devs))
        z_max = float(devs[pos] / sd_v)
        return np.array([[float(pos + origin), z_max]], dtype=float)

    # --- Signal processing (FFT) ---
    # Mathcad conventions:
    # - cfft/icfft (lowercase): 1/sqrt(N) unitary scaling
    # - CFFT/ICFFT (uppercase): 1/N signal-processing scaling
    # - fft/ifft (lowercase): real 1/sqrt(N), FFT/IFFT (uppercase): real 1/N
    def cfft(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=complex).ravel()
        return np.fft.fft(arr) / math.sqrt(max(1, arr.size))

    def icfft(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=complex).ravel()
        return np.fft.ifft(arr) * math.sqrt(max(1, arr.size))

    def CFFT_fn(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=complex).ravel()
        return np.fft.fft(arr) / max(1, arr.size)

    def ICFFT_fn(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=complex).ravel()
        return np.fft.ifft(arr) * max(1, arr.size)

    def fft_fn(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=float).ravel()
        return np.fft.rfft(arr) / math.sqrt(max(1, arr.size))

    def ifft_fn(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=complex).ravel()
        n_out = max(1, 2 * (arr.size - 1))
        return np.fft.irfft(arr) * math.sqrt(n_out)

    def FFT_fn(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=float).ravel()
        return np.fft.rfft(arr) / max(1, arr.size)

    def IFFT_fn(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=complex).ravel()
        n_out = max(1, 2 * (arr.size - 1))
        return np.fft.irfft(arr) * n_out

    def factorial(n: Any) -> int:
        return math.factorial(int(round(float(_strip_dimless(n)))))

    def mod_fn(x: Any, y: Any) -> Any:
        if isinstance(x, pint.Quantity) and isinstance(y, pint.Quantity):
            yv = y.to(x.units).magnitude
            return ureg.Quantity(np.remainder(x.magnitude, yv), x.units)
        return np.remainder(_mag(x), _mag(y))

    def diag_fn(v_or_m: Any) -> Any:
        u = _unit_of(v_or_m)
        arr = np.asarray(_mag(v_or_m))
        res = np.diag(arr.ravel()) if arr.ndim == 1 or (arr.ndim == 2 and 1 in arr.shape) else np.diag(arr)
        return ureg.Quantity(res, u) if u is not None else res

    def tr_fn(M: Any) -> Any:
        u = _unit_of(M)
        val = float(np.trace(np.asarray(_mag(M), dtype=float)))
        return ureg.Quantity(val, u) if u is not None else val

    def sum_vec(v: Any) -> Any:
        u = _unit_of(v)
        val = float(np.sum(np.asarray(_mag(v), dtype=float)))
        return ureg.Quantity(val, u) if u is not None else val

    def xor_fn(a: Any, b: Any) -> int:
        return 1 if (bool(a) != bool(b)) else 0

    def element_of(val: Any, num_set: str) -> int:
        v = _mag(val)
        if num_set == "Z":
            if isinstance(v, complex) and abs(v.imag) > 1e-12:
                return 0
            rv = float(v.real if isinstance(v, complex) else v)
            return 1 if math.isfinite(rv) and abs(rv - round(rv)) < 1e-12 else 0
        if num_set == "R":
            if isinstance(v, complex) and abs(v.imag) > 1e-12:
                return 0
            return 1
        if num_set == "C":
            return 1
        if num_set == "Q":
            if isinstance(v, complex) and abs(v.imag) > 1e-12:
                return 0
            return 1
        return 0

    def ln0_fn(x: Any) -> float:
        xv = float(_strip_dimless(x))
        return -1e307 if xv == 0 else math.log(xv)

    def log0_fn(x: Any, base: Any = 10.0) -> float:
        xv = float(_strip_dimless(x))
        return -1e307 if xv == 0 else math.log(xv, float(_strip_dimless(base)))

    def _trig_rad(x: Any) -> Any:
        if isinstance(x, pint.Quantity):
            try:
                return x.to("rad").magnitude
            except Exception:
                return x.to(ureg.dimensionless).magnitude
        return x

    def _trig_recip_fn(x: Any, kind: str) -> Any:
        import cmath

        xv = _trig_rad(x)
        if isinstance(xv, np.ndarray):
            arr = np.asarray(xv, dtype=complex if np.iscomplexobj(xv) else float)
            if kind == "cot":
                return 1.0 / np.tan(arr)
            if kind == "sec":
                return 1.0 / np.cos(arr)
            return 1.0 / np.sin(arr)
        if isinstance(xv, (complex, np.complexfloating)):
            z = complex(xv)
            if kind == "cot":
                return 1.0 / cmath.tan(z)
            if kind == "sec":
                return 1.0 / cmath.cos(z)
            return 1.0 / cmath.sin(z)
        xf = float(xv)
        if kind == "cot":
            return 1.0 / math.tan(xf)
        if kind == "sec":
            return 1.0 / math.cos(xf)
        return 1.0 / math.sin(xf)

    def _inv_trig_rad_fn(x: Any, kind: str) -> Any:
        import cmath

        xv = _strip_dimless_any(x)
        if isinstance(xv, np.ndarray):
            arr = np.asarray(xv, dtype=complex if np.iscomplexobj(xv) else float)
            if kind == "acot":
                return ureg.Quantity(np.pi / 2.0 - np.arctan(arr), "rad")
            need_c = np.iscomplexobj(arr) or np.any(np.abs(arr) < 1.0)
            a_c = arr.astype(complex if need_c else float)
            res = np.arccos(1.0 / a_c) if kind == "asec" else np.arcsin(1.0 / a_c)
            return ureg.Quantity(res, "rad")
        if isinstance(xv, (complex, np.complexfloating)):
            z = complex(xv)
            if kind == "acot":
                return ureg.Quantity(math.pi / 2.0 - cmath.atan(z), "rad")
            if kind == "asec":
                return ureg.Quantity(cmath.acos(1.0 / z), "rad")
            return ureg.Quantity(cmath.asin(1.0 / z), "rad")
        xf = float(xv)
        if kind == "acot":
            return ureg.Quantity(math.pi / 2.0 - math.atan(xf), "rad")
        if abs(xf) < 1.0:
            val = cmath.acos(1.0 / xf) if kind == "asec" else cmath.asin(1.0 / xf)
            return ureg.Quantity(val, "rad")
        val_r = math.acos(1.0 / xf) if kind == "asec" else math.asin(1.0 / xf)
        return ureg.Quantity(val_r, "rad")

    def _hyp_complex_fn(x: Any, kind: str) -> Any:
        import cmath

        xv = _strip_dimless_any(x)
        if isinstance(xv, np.ndarray):
            arr = np.asarray(xv)
            is_c = np.iscomplexobj(arr)
            if kind == "coth":
                return 1.0 / np.tanh(arr.astype(complex if is_c else float))
            if kind == "sech":
                return 1.0 / np.cosh(arr.astype(complex if is_c else float))
            if kind == "csch":
                return 1.0 / np.sinh(arr.astype(complex if is_c else float))
            if kind == "asinh":
                return np.arcsinh(arr.astype(complex if is_c else float))
            if kind == "acosh":
                need_c = is_c or np.any(arr < 1.0)
                return np.arccosh(arr.astype(complex if need_c else float))
            if kind == "atanh":
                need_c = is_c or np.any(np.abs(arr) >= 1.0)
                return np.arctanh(arr.astype(complex if need_c else float))
            if kind == "acoth":
                need_c = is_c or np.any(np.abs(arr) <= 1.0)
                return np.arctanh(1.0 / arr.astype(complex if need_c else float))
            if kind == "asech":
                need_c = is_c or np.any((arr <= 0.0) | (arr > 1.0))
                return np.arccosh(1.0 / arr.astype(complex if need_c else float))
            return np.arcsinh(1.0 / arr.astype(complex if is_c else float))
        if isinstance(xv, (complex, np.complexfloating)):
            z = complex(xv)
            if kind == "coth":
                return 1.0 / cmath.tanh(z)
            if kind == "sech":
                return 1.0 / cmath.cosh(z)
            if kind == "csch":
                return 1.0 / cmath.sinh(z)
            if kind == "asinh":
                return cmath.asinh(z)
            if kind == "acosh":
                return cmath.acosh(z)
            if kind == "atanh":
                return cmath.atanh(z)
            if kind == "acoth":
                return cmath.atanh(1.0 / z)
            if kind == "asech":
                return cmath.acosh(1.0 / z)
            return cmath.asinh(1.0 / z)
        xf = float(xv)
        if kind == "coth":
            if abs(xf) > 25.0:
                return math.copysign(1.0, xf)
            return 1.0 / math.tanh(xf)
        if kind == "sech":
            ax = abs(xf)
            if ax > 745.0:
                return 0.0
            if ax > 20.0:
                em = math.exp(-ax)
                return (2.0 * em) / (1.0 + em * em)
            return 1.0 / math.cosh(xf)
        if kind == "csch":
            ax = abs(xf)
            if ax > 745.0:
                return 0.0
            if ax > 20.0:
                em = math.exp(-ax)
                return math.copysign((2.0 * em) / (1.0 - em * em), xf)
            return 1.0 / math.sinh(xf)
        if kind == "asinh":
            return math.asinh(xf)
        if kind == "acosh":
            return cmath.acosh(xf) if xf < 1.0 else math.acosh(xf)
        if kind == "atanh":
            return cmath.atanh(xf) if abs(xf) >= 1.0 else math.atanh(xf)
        if kind == "acoth":
            return cmath.atanh(1.0 / xf) if abs(xf) <= 1.0 else math.atanh(1.0 / xf)
        if kind == "asech":
            return cmath.acosh(1.0 / xf) if (xf <= 0.0 or xf > 1.0) else math.acosh(1.0 / xf)
        return math.asinh(1.0 / xf)

    def logspace_fn(a: Any, b: Any, n: Any) -> np.ndarray:
        av = float(_strip_dimless(a))
        bv = float(_strip_dimless(b))
        nv = max(2, int(round(float(_strip_dimless(n)))))
        return np.logspace(math.log10(av), math.log10(bv), nv)

    def angle_fn(x: Any, y: Any) -> pint.Quantity:
        """Mathcad `angle(x, y)` in [0, 2*pi) with strict physical dimension alignment."""
        x_is_q = isinstance(x, pint.Quantity)
        y_is_q = isinstance(y, pint.Quantity)
        if x_is_q and y_is_q:
            y_conv = y.to(x.units)
            xv = float(x.magnitude)
            yv = float(y_conv.magnitude)
        elif x_is_q and not y_is_q:
            if x.dimensionless:
                xv = float(x.to(ureg.dimensionless).magnitude)
                yv = float(y)
            elif float(y) == 0.0:
                xv = float(x.magnitude)
                yv = 0.0
            else:
                raise pint.DimensionalityError(x.units, ureg.dimensionless)
        elif y_is_q and not x_is_q:
            if y.dimensionless:
                xv = float(x)
                yv = float(y.to(ureg.dimensionless).magnitude)
            elif float(x) == 0.0:
                xv = 0.0
                yv = float(y.magnitude)
            else:
                raise pint.DimensionalityError(ureg.dimensionless, y.units)
        else:
            xv = float(x)
            yv = float(y)
        ang = math.atan2(yv, xv)
        if ang < 0:
            ang += 2.0 * math.pi
        return ureg.Quantity(ang, "rad")

    def sinc_fn(x: Any) -> float:
        xv = _trig_rad(x)
        return 1.0 if abs(xv) < 1e-12 else math.sin(xv) / xv

    def eigenvec_fn(M: Any, eigval: Any) -> np.ndarray:
        vals, vecs = np.linalg.eig(np.asarray(_mag(M), dtype=float))
        idx = int(np.argmin(np.abs(vals - complex(_mag(eigval)))))
        vec = vecs[:, idx]
        idx_m = int(np.argmax(np.abs(vec)))
        if np.real(vec[idx_m]) < 0:
            vec = -vec
        return np.real(vec) if np.all(np.abs(np.imag(vec)) < 1e-10) else vec

    # --- Matrix norms, condition numbers, decompositions ---
    def _as_num_mat(M: Any) -> np.ndarray:
        raw = np.asarray(_mag(M))
        if raw.dtype == object:
            has_c = any(isinstance(el, (complex, np.complexfloating)) for el in raw.ravel())
            return np.asarray(raw, dtype=complex if has_c else float)
        return np.asarray(raw, dtype=complex if np.iscomplexobj(raw) else float)

    def norm_fn(M: Any) -> float:
        return float(np.linalg.norm(_as_num_mat(M)))

    def norm1_fn(M: Any) -> float:
        return float(np.linalg.norm(_as_num_mat(M), ord=1))

    def norm2_fn(M: Any) -> float:
        return float(np.linalg.norm(_as_num_mat(M), ord=2))

    def norme_fn(M: Any) -> float:
        return float(np.linalg.norm(_as_num_mat(M), ord="fro"))

    def normi_fn(M: Any) -> float:
        return float(np.linalg.norm(_as_num_mat(M), ord=np.inf))

    def cond1_fn(M: Any) -> float:
        return float(np.linalg.cond(_as_num_mat(M), p=1))

    def cond2_fn(M: Any) -> float:
        return float(np.linalg.cond(_as_num_mat(M), p=2))

    def conde_fn(M: Any) -> float:
        return float(np.linalg.cond(_as_num_mat(M), p="fro"))

    def condi_fn(M: Any) -> float:
        return float(np.linalg.cond(_as_num_mat(M), p=np.inf))

    def rank_fn(M: Any) -> int:
        return int(np.linalg.matrix_rank(_as_num_mat(M)))

    def cholesky_fn(M: Any, pivot: Any = None, upper: Any = None) -> np.ndarray:
        arr = np.asarray(_mag(M), dtype=float)
        if pivot is not None or upper is not None:
            p_flag = int(round(float(_strip_dimless(pivot)))) if pivot is not None else 0
            u_flag = int(round(float(_strip_dimless(upper)))) if upper is not None else 0
            if p_flag == 0:
                chol = np.linalg.cholesky(arr)
                return chol if u_flag == 0 else chol.T
            # Pivoted Cholesky via eigendecomposition fallback
            vals, vecs = np.linalg.eigh(arr)
            order = np.argsort(vals)[::-1]
            vals = np.maximum(vals[order], 0.0)
            vecs = vecs[:, order]
            fac = vecs * np.sqrt(vals)
            return fac if u_flag == 0 else fac.T
        return np.linalg.cholesky(arr)

    def si_units_of_fn(x: Any) -> Any:
        if isinstance(x, pint.Quantity):
            return ureg.Quantity(1.0, x.to_base_units().units)
        return 1.0

    def sign_fn(x: Any) -> Any:
        raw = _mag(x)
        if isinstance(raw, np.ndarray):
            return np.sign(np.asarray(raw, dtype=float))
        v = float(raw)
        return 1.0 if v > 0 else (-1.0 if v < 0 else 0.0)

    def stderr_fn(v: Any, vy: Any = None) -> Any:
        if vy is not None:
            # Mathcad 2-arg stderr(vx, vy): standard error of linear regression y = a + b*x
            ux = _unit_of(v)
            uy = _unit_of(vy)
            xa = np.asarray(_mag(v), dtype=float).ravel()
            ya = np.asarray(_mag(vy), dtype=float).ravel()
            n = min(xa.size, ya.size)
            if n <= 2:
                return ureg.Quantity(0.0, uy) if uy is not None else 0.0
            xa, ya = xa[:n], ya[:n]
            xm, ym = float(np.mean(xa)), float(np.mean(ya))
            sxx = float(np.sum((xa - xm) ** 2))
            b_sl = float(np.sum((xa - xm) * (ya - ym)) / sxx) if sxx > 0.0 else 0.0
            a_ic = ym - b_sl * xm
            resid = ya - (a_ic + b_sl * xa)
            val = float(math.sqrt(float(np.sum(resid ** 2)) / (n - 2)))
            return ureg.Quantity(val, uy) if uy is not None else val
        u = _unit_of(v)
        arr = np.asarray(_mag(v), dtype=float).ravel()
        if arr.size <= 1:
            return ureg.Quantity(0.0, u) if u is not None else 0.0
        val = float(np.std(arr, ddof=1) / math.sqrt(arr.size))
        return ureg.Quantity(val, u) if u is not None else val

    def _round_step_fn(x: Any, y: Any, fn: Callable[[float], int]) -> Any:
        if y is None:
            if isinstance(x, pint.Quantity):
                return ureg.Quantity(float(fn(float(x.magnitude))), x.units)
            return float(fn(float(_strip_dimless(x))))
        if isinstance(x, pint.Quantity) and isinstance(y, pint.Quantity):
            xv = float(x.to(y.units).magnitude)
            yv = float(y.magnitude)
            return ureg.Quantity(float(fn(xv / yv)) * yv, y.units)
        xv = float(_strip_dimless(x))
        yv = float(_strip_dimless(y))
        return float(fn(xv / yv)) * yv

    def str2vec_fn(s: Any) -> np.ndarray:
        """Mathcad Prime str2vec(s): convert string into column vector of Unicode code points."""
        txt = str(s)
        if not txt:
            return np.zeros((0, 1), dtype=float)
        return np.array([[float(ord(ch))] for ch in txt], dtype=float)

    def vec2str_fn(v: Any) -> str:
        """Mathcad Prime vec2str(v): convert vector of Unicode code points into a string."""
        arr = np.asarray(_mag(v), dtype=float).ravel()
        return "".join(chr(int(round(c))) for c in arr)

    def polyfitc_fn(vx: Any, vy: Any, deg: Any) -> np.ndarray:
        """Mathcad Prime polyfitc(vx, vy, deg): returns (deg+2, 3) headered table with a_k at [k+1, 1]."""
        x_q = vx.to("K") if isinstance(vx, pint.Quantity) and str(vx.units) in ("degree_Celsius", "degree_Fahrenheit") else vx
        x_u = x_q.units if isinstance(x_q, pint.Quantity) else None
        y_u = vy.units if isinstance(vy, pint.Quantity) else None
        x_arr = np.asarray(_mag(x_q), dtype=float).ravel()
        y_arr = np.asarray(_mag(vy), dtype=float).ravel()
        k = int(round(float(_strip_dimless(deg))))
        coeffs_hi, cov = np.polyfit(x_arr, y_arr, k, cov=True)
        se_hi = np.sqrt(np.maximum(np.diag(cov), 0.0)) if cov is not None else np.zeros_like(coeffs_hi)
        coeffs_lo = coeffs_hi[::-1]
        se_lo = se_hi[::-1]
        out = np.empty((k + 2, 3), dtype=object)
        out[0, 0] = "Term"
        out[0, 1] = "Value"
        out[0, 2] = "Std. Error"
        for idx_c in range(k + 1):
            out[idx_c + 1, 0] = f"c{idx_c}"
            c_val: Any = float(coeffs_lo[idx_c])
            se_val: Any = float(se_lo[idx_c])
            if y_u is not None or x_u is not None:
                c_unit = (y_u if y_u is not None else ureg.dimensionless) / ((x_u ** idx_c) if x_u is not None else 1)
                c_val = ureg.Quantity(c_val, c_unit)
                se_val = ureg.Quantity(se_val, c_unit)
            out[idx_c + 1, 1] = c_val
            out[idx_c + 1, 2] = se_val
        return out

    def geninv_fn(M: Any) -> np.ndarray:
        return np.linalg.pinv(np.asarray(_mag(M), dtype=float))

    def rref_fn(M: Any) -> np.ndarray:
        import sympy as _sp
        mat = _sp.Matrix(np.asarray(_mag(M), dtype=float).tolist())
        red, _ = mat.rref()
        return np.array(red.tolist(), dtype=float)

    def hlookup_fn(z: Any, M: Any, r_idx: Any) -> np.ndarray:
        arr = np.asarray(_mag(M), dtype=object)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        row_out = _origin_idx(r_idx, arr.shape[0])
        matches = []
        for c in range(arr.shape[1]):
            cell = arr[0, c]
            if cell == z or (isinstance(cell, (int, float)) and isinstance(z, (int, float)) and abs(cell - z) < 1e-9):
                matches.append(arr[row_out, c])
        if not matches:
            raise ValueError(f"hlookup: value {z!r} not found in first row")
        try:
            return np.array(matches, dtype=float)
        except Exception:
            return np.array(matches, dtype=object)

    # --- Extended statistics & distributions ---
    def gmean_fn(v: Any) -> float:
        arr = np.asarray(_mag(v), dtype=float).ravel()
        return float(sp_stats.gmean(arr))

    def hmean_fn(v: Any) -> float:
        arr = np.asarray(_mag(v), dtype=float).ravel()
        return float(sp_stats.hmean(arr))

    def mode_fn(v: Any) -> float:
        arr = np.asarray(_mag(v), dtype=float).ravel()
        res = sp_stats.mode(arr, keepdims=True)
        return float(res.mode[0])

    def skew_fn(v: Any) -> float:
        return float(sp_stats.skew(np.asarray(_mag(v), dtype=float).ravel()))

    def kurt_fn(v: Any) -> float:
        return float(sp_stats.kurtosis(np.asarray(_mag(v), dtype=float).ravel()))

    def percentile_fn(v: Any, p: Any) -> float:
        # Mathcad Prime percentile uses Weibull plotting position (n + 1) * p
        arr = np.sort(np.asarray(_mag(v), dtype=float).ravel())
        pv = float(_strip_dimless(p))
        n = len(arr)
        if n == 0:
            return 0.0
        pos = pv * (n + 1) - 1.0
        if pos <= 0:
            return float(arr[0])
        if pos >= n - 1:
            return float(arr[-1])
        lo = int(math.floor(pos))
        frac = pos - lo
        return float(arr[lo] + frac * (arr[lo + 1] - arr[lo]))

    def cvar_fn(vx: Any, vy: Any) -> float:
        x = np.asarray(_mag(vx), dtype=float).ravel()
        y = np.asarray(_mag(vy), dtype=float).ravel()
        return float(np.mean((x - np.mean(x)) * (y - np.mean(y))))

    def rank_stat_fn(v: Any) -> np.ndarray:
        arr = np.asarray(_mag(v), dtype=float).ravel()
        return sp_stats.rankdata(arr, method="average")

    def spear_fn(vx: Any, vy: Any) -> np.ndarray:
        x = np.asarray(_mag(vx), dtype=float).ravel()
        y = np.asarray(_mag(vy), dtype=float).ravel()
        rho, pval = sp_stats.spearmanr(x, y)
        rx = sp_stats.rankdata(x)
        ry = sp_stats.rankdata(y)
        d2 = float(np.sum((rx - ry) ** 2))
        return np.array([d2, float(rho), float(pval)], dtype=float)

    def kendltau_fn(vx: Any, vy: Any) -> np.ndarray:
        x = np.asarray(_mag(vx), dtype=float).ravel()
        y = np.asarray(_mag(vy), dtype=float).ravel()
        tau, pval = sp_stats.kendalltau(x, y)
        return np.array([float(tau), float(pval)], dtype=float)

    def kendltau2_fn(M: Any) -> np.ndarray:
        arr = np.asarray(_mag(M), dtype=float)
        xs, ys = [], []
        for r in range(arr.shape[0]):
            for c in range(arr.shape[1]):
                cnt = int(round(arr[r, c]))
                if cnt > 0:
                    xs.extend([r] * cnt)
                    ys.extend([c] * cnt)
        tau, pval = sp_stats.kendalltau(xs, ys)
        return np.array([float(tau), float(pval)], dtype=float)

    def contingtbl_fn(M: Any) -> np.ndarray:
        arr = np.asarray(_mag(M), dtype=float)
        chi2, pval, dof, _ = sp_stats.chi2_contingency(arr, correction=False)
        return np.array([float(chi2), float(dof), float(pval)], dtype=float)

    def ftest_fn(v1: Any, v2: Any) -> np.ndarray:
        a1 = np.asarray(_mag(v1), dtype=float).ravel()
        a2 = np.asarray(_mag(v2), dtype=float).ravel()
        var1 = float(np.var(a1, ddof=1))
        var2 = float(np.var(a2, ddof=1))
        f_val = var1 / var2
        df1, df2 = len(a1) - 1, len(a2) - 1
        p_val = 2.0 * min(sp_stats.f.cdf(f_val, df1, df2), 1.0 - sp_stats.f.cdf(f_val, df1, df2))
        return np.array([f_val, p_val], dtype=float)

    def rweibull_fn(m: Any, s: Any) -> np.ndarray:
        return _rng_state[0].weibull(float(_strip_dimless(s)), size=_rng_size(m))

    def rt_fn(m: Any, df: Any) -> np.ndarray:
        return _rng_state[0].standard_t(float(_strip_dimless(df)), size=_rng_size(m))

    def hist_fn(intvls: Any, data: Any) -> np.ndarray:
        """Mathcad hist(intvls, data): returns a 1-column vector of bin counts."""
        arr = np.asarray(_mag(data), dtype=float).ravel()
        bins = int(_strip_dimless(intvls)) if np.isscalar(_mag(intvls)) else np.asarray(_mag(intvls), dtype=float).ravel()
        counts, _edges = np.histogram(arr, bins=bins)
        return counts.astype(float).reshape(-1, 1)

    def histogram_fn(intvls: Any, data: Any) -> np.ndarray:
        arr = np.asarray(_mag(data), dtype=float).ravel()
        bins = int(_strip_dimless(intvls)) if np.isscalar(_mag(intvls)) else np.asarray(_mag(intvls), dtype=float).ravel()
        counts, edges = np.histogram(arr, bins=bins)
        mids = 0.5 * (edges[:-1] + edges[1:])
        return np.column_stack([mids, counts.astype(float)])

    def combin_fn(n: Any, k: Any) -> int:
        return math.comb(int(round(float(_strip_dimless(n)))), int(round(float(_strip_dimless(k)))))

    def permut_fn(n: Any, k: Any) -> int:
        return math.perm(int(round(float(_strip_dimless(n)))), int(round(float(_strip_dimless(k)))))

    def qr_fn(M: Any, mode: Any = None) -> Any:
        """Mathcad qr(M): returns [Q | R] for 1-arg call or [Q, R] pair when 2-arg mode is passed."""
        arr = np.asarray(_mag(M), dtype=float)
        Q_mat, R_mat = np.linalg.qr(arr)
        if mode is not None:
            out = np.empty(2, dtype=object)
            out[0] = Q_mat
            out[1] = R_mat
            return out
        return np.hstack([Q_mat, R_mat])

    def qr_tuple_fn(M: Any, mode: Any = None) -> np.ndarray:
        """Mathcad Prime QR(M): returns [P, Q, R] for 1-arg call or [Q, R] when 2-arg mode is passed."""
        if mode is not None:
            return qr_fn(M, mode)
        from scipy import linalg as sp_linalg

        arr = np.asarray(_mag(M), dtype=float)
        Q_mat, R_mat, piv = sp_linalg.qr(arr, pivoting=True)
        n_cols = arr.shape[1]
        P_mat = np.zeros((n_cols, n_cols), dtype=float)
        for j_c, p_idx in enumerate(piv):
            P_mat[p_idx, j_c] = 1.0
        out = np.empty(3, dtype=object)
        out[0] = P_mat
        out[1] = Q_mat
        out[2] = R_mat
        return out

    def lu_fn(M: Any) -> np.ndarray:
        """Mathcad lu(M): LU decomposition returning [P | L | U] with P @ M = L @ U."""
        from scipy import linalg as sp_linalg

        arr = np.asarray(_mag(M), dtype=float)
        P_mat, L_mat, U_mat = sp_linalg.lu(arr)
        return np.hstack([P_mat.T, L_mat, U_mat])

    def lu_tuple_fn(M: Any) -> np.ndarray:
        """Mathcad Prime LU(M): return 3-element vector of matrices [P, L, U]."""
        from scipy import linalg as sp_linalg

        arr = np.asarray(_mag(M), dtype=float)
        P_mat, L_mat, U_mat = sp_linalg.lu(arr)
        out = np.empty(3, dtype=object)
        out[0] = P_mat.T
        out[1] = L_mat
        out[2] = U_mat
        return out

    def _opt_direct(fn: Callable[..., Any], *guesses: Any, maximize: bool = False) -> Any:
        """Direct Mathcad Minimize(f, x1, ...) / Maximize(f, x1, ...) outside Solve Block."""
        from openmath.engine.program import get_active_deadline

        sign = -1.0 if maximize else 1.0

        def _to_scalar_obj(val: Any) -> float:
            dl = get_active_deadline()
            if dl is not None and time.monotonic() > dl:
                raise RuntimeError("Optimization exceeded time budget")
            mag_v = val.to_base_units().magnitude if isinstance(val, pint.Quantity) else val
            if isinstance(mag_v, np.ndarray):
                if mag_v.size != 1:
                    raise ValueError("Objective function must return a scalar value")
                mag_v = mag_v.ravel()[0]
            return sign * float(mag_v)

        # Handle single 1D/2D matrix guess (e.g. Maximize(f, X) where X is a matrix)
        if len(guesses) == 1:
            g0 = guesses[0]
            g0_raw = _mag(g0)
            if isinstance(g0_raw, np.ndarray) and g0_raw.size >= 1:
                if g0_raw.size > 400:
                    raise ValueError(f"Direct matrix optimization size {g0_raw.size} exceeds 400-variable limit")
                g0_u = _unit_of(g0)
                shape0 = g0_raw.shape
                if g0_u is None and g0_raw.dtype == object:
                    first_q = next((el for el in g0_raw.flat if isinstance(el, pint.Quantity)), None)
                    if first_q is not None:
                        g0_u = first_q.units
                        x0_vec = np.array(
                            [float(el.to(g0_u).magnitude) if isinstance(el, pint.Quantity) else float(el) for el in g0_raw.flat],
                            dtype=float,
                        )
                    else:
                        x0_vec = np.asarray(g0_raw, dtype=float).ravel().copy()
                else:
                    x0_vec = np.asarray(g0_raw, dtype=float).ravel().copy()

                def _obj_mat(xv: np.ndarray) -> float:
                    mat = xv.reshape(shape0)
                    arg = ureg.Quantity(mat, g0_u) if g0_u is not None else mat
                    return _to_scalar_obj(fn(arg))

                res_m = sp_opt.minimize(_obj_mat, x0_vec, method="L-BFGS-B", options={"maxiter": 500})
                if not res_m.success or not np.all(np.isfinite(res_m.x)):
                    res_nm = sp_opt.minimize(_obj_mat, x0_vec, method="Nelder-Mead", options={"maxiter": 2000})
                    if np.all(np.isfinite(res_nm.x)) and (not np.all(np.isfinite(res_m.x)) or res_nm.fun < res_m.fun):
                        res_m = res_nm
                verify_unconstrained_local_minimum(
                    _obj_mat,
                    np.asarray(res_m.x, dtype=float),
                    x0_vec,
                    converged=bool(res_m.success),
                    message=str(res_m.message),
                )
                out_m = np.asarray(res_m.x, dtype=float).reshape(shape0)
                return ureg.Quantity(out_m, g0_u) if g0_u is not None else out_m
        g_units = [_unit_of(g) for g in guesses]
        x0_all = np.array([float(_mag(g)) for g in guesses], dtype=float)

        # Mathcad allows extra trailing arguments in Minimize(f, x, extra1, ...) beyond f's arity:
        # optimize only the leading arguments consumed by `fn` and keep trailing guesses unchanged.
        eff_n = len(guesses)
        try:
            probe_all = [
                ureg.Quantity(float(x0_all[i]), g_units[i]) if g_units[i] is not None else float(x0_all[i])
                for i in range(len(guesses))
            ]
            fn(*probe_all)
        except TypeError:
            for cand_n in range(len(guesses) - 1, 0, -1):
                try:
                    probe_sub = [
                        ureg.Quantity(float(x0_all[i]), g_units[i]) if g_units[i] is not None else float(x0_all[i])
                        for i in range(cand_n)
                    ]
                    fn(*probe_sub)
                    eff_n = cand_n
                    break
                except TypeError:
                    continue
                except Exception:
                    eff_n = cand_n
                    break
        except Exception:
            pass

        x0 = x0_all[:eff_n]

        def _obj(xv: np.ndarray) -> float:
            call_args = [
                ureg.Quantity(float(xv[i]), g_units[i]) if g_units[i] is not None else float(xv[i])
                for i in range(eff_n)
            ]
            return _to_scalar_obj(fn(*call_args))

        res = sp_opt.minimize(_obj, x0, method="Nelder-Mead", options={"xatol": 1e-8, "fatol": 1e-8, "maxiter": 2000})
        if not res.success or not np.all(np.isfinite(res.x)):
            res_bfgs = sp_opt.minimize(_obj, x0, method="BFGS")
            if np.all(np.isfinite(res_bfgs.x)) and (
                not np.all(np.isfinite(res.x)) or res_bfgs.success or res_bfgs.fun < res.fun
            ):
                res = res_bfgs
        verify_unconstrained_local_minimum(
            _obj,
            np.asarray(res.x, dtype=float),
            x0,
            converged=bool(res.success),
            message=str(res.message),
        )
        xs_opt = np.asarray(res.x, dtype=float).ravel()
        xs = np.concatenate([xs_opt, x0_all[eff_n:]]) if eff_n < len(guesses) else xs_opt
        if len(guesses) == 1:
            return ureg.Quantity(float(xs[0]), g_units[0]) if g_units[0] is not None else float(xs[0])
        if all(u == g_units[0] for u in g_units) and g_units[0] is not None:
            return ureg.Quantity(np.array(xs, dtype=float), g_units[0])
        return np.array(xs, dtype=float)

    def regress_fn(vx: Any, vy: Any, deg: Any) -> np.ndarray:
        """Mathcad regress(vx, vy, k): polynomial least-squares regression descriptor for interp()."""
        xs = np.asarray(_mag(vx), dtype=float).ravel()
        ys = np.asarray(_mag(vy), dtype=float).ravel()
        k = int(round(float(_strip_dimless(deg))))
        coeffs_desc = np.polyfit(xs, ys, k)
        coeffs_asc = coeffs_desc[::-1]
        # Mathcad regress header [3, 3, degree, c0, c1, ..., ck]
        return np.concatenate([np.array([3.0, 3.0, float(k)], dtype=float), coeffs_asc])

    def rkfixed_fn(y0: Any, x1: Any, x2: Any, npoints: Any, deriv_fn: Callable[[Any, Any], Any]) -> np.ndarray:
        """Mathcad rkfixed(ic, x1, x2, npoints, D): fixed-step 4th-order Runge-Kutta ODE solver."""
        y_init = np.atleast_1d(np.asarray(_mag(y0), dtype=float)).ravel()
        t_start = float(_mag(x1))
        t_end = float(_mag(x2))
        n_steps = max(1, min(int(round(float(_strip_dimless(npoints)))), 50_000))
        h = (t_end - t_start) / n_steps
        dim = len(y_init)
        out = np.zeros((n_steps + 1, dim + 1), dtype=float)
        t = t_start
        y = y_init.copy()
        out[0, 0] = t
        out[0, 1:] = y

        def _d(tv: float, yv: np.ndarray) -> np.ndarray:
            yv_in = float(yv[0]) if (dim == 1 and np.isscalar(_mag(y0))) else yv
            return np.atleast_1d(np.asarray(_mag(deriv_fn(tv, yv_in)), dtype=float)).ravel()

        for k in range(1, n_steps + 1):
            k1 = _d(t, y)
            k2 = _d(t + 0.5 * h, y + 0.5 * h * k1)
            k3 = _d(t + 0.5 * h, y + 0.5 * h * k2)
            k4 = _d(t + h, y + h * k3)
            y = y + (h / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
            t = t_start + k * h
            out[k, 0] = t
            out[k, 1:] = y
        return out

    def create_mesh_fn(fn: Callable[..., Any], u0: Any = -5.0, u1: Any = 5.0, v0: Any = -5.0, v1: Any = 5.0, nu: Any = 20, nv: Any = 20) -> Any:
        """Mathcad CreateMesh(f, u0, u1, v0, v1, nu, nv): evaluate scalar surface z = f(u, v) on grid."""
        import time as _time
        from openmath.engine.program import get_active_deadline

        t0 = _time.monotonic()
        dl = get_active_deadline()
        local_dl = min(t0 + 4.0, dl) if dl is not None else (t0 + 4.0)
        u_arr = np.linspace(float(_mag(u0)), float(_mag(u1)), max(2, int(round(float(_strip_dimless(nu)))) + 1))
        v_arr = np.linspace(float(_mag(v0)), float(_mag(v1)), max(2, int(round(float(_strip_dimless(nv)))) + 1))
        X, Y = np.meshgrid(u_arr, v_arr, indexing="ij")
        Z = np.zeros_like(X)
        for i in range(X.shape[0]):
            for j in range(X.shape[1]):
                if _time.monotonic() > local_dl:
                    raise RuntimeError("CreateMesh exceeded time budget")
                val = fn(float(X[i, j]), float(Y[i, j]))
                Z[i, j] = float(_mag(val))
        out = np.empty(3, dtype=object)
        out[0], out[1], out[2] = X, Y, Z
        return out

    def _deg_c_fn(x: Any) -> Any:
        return ureg.Quantity(float(_mag(x)) + 273.15, "K")

    def _deg_f_fn(x: Any) -> Any:
        return ureg.Quantity((float(_mag(x)) - 32.0) * 5.0 / 9.0 + 273.15, "K")

    def is_nan_fn(x: Any) -> int:
        raw = _mag(x)
        if isinstance(raw, (int, float, np.floating)):
            return 1 if math.isnan(float(raw)) else 0
        if isinstance(raw, (complex, np.complexfloating)):
            return 1 if (math.isnan(float(raw.real)) or math.isnan(float(raw.imag))) else 0
        return 0

    def is_scalar_fn(x: Any) -> int:
        raw = _mag(x)
        return 1 if isinstance(raw, (int, float, complex, np.number)) and not isinstance(raw, bool) else 0

    def is_array_fn(x: Any) -> int:
        raw = _mag(x)
        return 1 if isinstance(raw, (np.ndarray, list, tuple)) else 0

    def is_string_fn(x: Any) -> int:
        return 1 if isinstance(x, str) else 0

    def minimize_fn(fn: Callable[..., Any], *guesses: Any) -> Any:
        return _opt_direct(fn, *guesses, maximize=False)

    def maximize_fn(fn: Callable[..., Any], *guesses: Any) -> Any:
        return _opt_direct(fn, *guesses, maximize=True)

    return {
        "ORIGIN": origin,
        "mrange": mrange,
        "mod": mod_fn,
        "diag": diag_fn,
        "tr": tr_fn,
        "trace": tr_fn,
        "IsNaN": is_nan_fn,
        "IsScalar": is_scalar_fn,
        "IsArray": is_array_fn,
        "IsString": is_string_fn,
        "sum_vec": sum_vec,
        "vectorSum": sum_vec,
        "xor": xor_fn,
        "elementOf": element_of,
        "logspace": logspace_fn,
        "angle": angle_fn,
        "sinc": sinc_fn,
        "eigenvec": eigenvec_fn,
        "norm": norm_fn,
        "norm1": norm1_fn,
        "norm2": norm2_fn,
        "norme": norme_fn,
        "normi": normi_fn,
        "cond1": cond1_fn,
        "cond2": cond2_fn,
        "conde": conde_fn,
        "condi": condi_fn,
        "rank": rank_fn,
        "cholesky": cholesky_fn,
        "Cholesky": cholesky_fn,
        "SIUnitsOf": si_units_of_fn,
        "sign": sign_fn,
        "stderr": stderr_fn,
        "str2vec": str2vec_fn,
        "vec2str": vec2str_fn,
        "polyfitc": polyfitc_fn,
        "Floor": lambda x, y=None: _round_step_fn(x, y, math.floor),
        "Ceil": lambda x, y=None: _round_step_fn(x, y, math.ceil),
        "trunc": lambda x, y=None: _round_step_fn(x, y, math.trunc),
        "Trunc": lambda x, y=None: _round_step_fn(x, y, math.trunc),
        "geninv": geninv_fn,
        "rref": rref_fn,
        "hlookup": hlookup_fn,
        "gmean": gmean_fn,
        "hmean": hmean_fn,
        "mode": mode_fn,
        "skew": skew_fn,
        "kurt": kurt_fn,
        "percentile": percentile_fn,
        "combin": combin_fn,
        "permut": permut_fn,
        "Gamma": lambda x: math.gamma(float(_strip_dimless(x))),
        "erf": lambda x: math.erf(float(_strip_dimless(x))),
        "erfc": lambda x: math.erfc(float(_strip_dimless(x))),
        "dbinom": lambda k, n, p: float(sp_stats.binom.pmf(int(_strip_dimless(k)), int(_strip_dimless(n)), float(_strip_dimless(p)))),
        "pbinom": lambda k, n, p: float(sp_stats.binom.cdf(int(_strip_dimless(k)), int(_strip_dimless(n)), float(_strip_dimless(p)))),
        "qbinom": lambda q, n, p: float(sp_stats.binom.ppf(float(_strip_dimless(q)), int(_strip_dimless(n)), float(_strip_dimless(p)))),
        "dpois": lambda k, lam: float(sp_stats.poisson.pmf(int(_strip_dimless(k)), float(_strip_dimless(lam)))),
        "ppois": lambda k, lam: float(sp_stats.poisson.cdf(int(_strip_dimless(k)), float(_strip_dimless(lam)))),
        "qpois": lambda q, lam: float(sp_stats.poisson.ppf(float(_strip_dimless(q)), float(_strip_dimless(lam)))),
        "dexp": lambda x, r: float(sp_stats.expon.pdf(float(_strip_dimless(x)), scale=1.0 / float(_strip_dimless(r)))),
        "pexp": lambda x, r: float(sp_stats.expon.cdf(float(_strip_dimless(x)), scale=1.0 / float(_strip_dimless(r)))),
        "qexp": lambda q, r: float(sp_stats.expon.ppf(float(_strip_dimless(q)), scale=1.0 / float(_strip_dimless(r)))),
        "dt": lambda x, d: float(sp_stats.t.pdf(float(_strip_dimless(x)), df=float(_strip_dimless(d)))),
        "pt": lambda x, d: float(sp_stats.t.cdf(float(_strip_dimless(x)), df=float(_strip_dimless(d)))),
        "qt": lambda q, d: float(sp_stats.t.ppf(float(_strip_dimless(q)), df=float(_strip_dimless(d)))),
        "dchisq": lambda x, d: float(sp_stats.chi2.pdf(float(_strip_dimless(x)), df=float(_strip_dimless(d)))),
        "pchisq": lambda x, d: float(sp_stats.chi2.cdf(float(_strip_dimless(x)), df=float(_strip_dimless(d)))),
        "qchisq": lambda q, d: float(sp_stats.chi2.ppf(float(_strip_dimless(q)), df=float(_strip_dimless(d)))),
        "dF": lambda x, d1, d2: float(sp_stats.f.pdf(float(_strip_dimless(x)), float(_strip_dimless(d1)), float(_strip_dimless(d2)))),
        "pf": lambda x, d1, d2: float(sp_stats.f.cdf(float(_strip_dimless(x)), float(_strip_dimless(d1)), float(_strip_dimless(d2)))),
        "pF": lambda x, d1, d2: float(sp_stats.f.cdf(float(_strip_dimless(x)), float(_strip_dimless(d1)), float(_strip_dimless(d2)))),
        "qF": lambda q, d1, d2: float(sp_stats.f.ppf(float(_strip_dimless(q)), float(_strip_dimless(d1)), float(_strip_dimless(d2)))),
        "dunif": lambda x, a, b: float(sp_stats.uniform.pdf(float(_strip_dimless(x)), loc=float(_strip_dimless(a)), scale=float(_strip_dimless(b)) - float(_strip_dimless(a)))),
        "punif": lambda x, a, b: float(sp_stats.uniform.cdf(float(_strip_dimless(x)), loc=float(_strip_dimless(a)), scale=float(_strip_dimless(b)) - float(_strip_dimless(a)))),
        "qunif": lambda q, a, b: float(sp_stats.uniform.ppf(float(_strip_dimless(q)), loc=float(_strip_dimless(a)), scale=float(_strip_dimless(b)) - float(_strip_dimless(a)))),
        "R_inf": ureg.Quantity(10973731.568160, "1 / m"),
        "euler_gamma": 0.5772156649015329,
        "Z_set": "Z",
        "R_set": "R",
        "C_set": "C",
        "Q_set": "Q",
        "ln0": ln0_fn,
        "log0": log0_fn,
        "cot": lambda x: _trig_recip_fn(x, "cot"),
        "sec": lambda x: _trig_recip_fn(x, "sec"),
        "csc": lambda x: _trig_recip_fn(x, "csc"),
        "acot": lambda x: _inv_trig_rad_fn(x, "acot"),
        "asec": lambda x: _inv_trig_rad_fn(x, "asec"),
        "acsc": lambda x: _inv_trig_rad_fn(x, "acsc"),
        "coth": lambda x: _hyp_complex_fn(x, "coth"),
        "sech": lambda x: _hyp_complex_fn(x, "sech"),
        "csch": lambda x: _hyp_complex_fn(x, "csch"),
        "asinh": lambda x: _hyp_complex_fn(x, "asinh"),
        "acosh": lambda x: _hyp_complex_fn(x, "acosh"),
        "atanh": lambda x: _hyp_complex_fn(x, "atanh"),
        "acoth": lambda x: _hyp_complex_fn(x, "acoth"),
        "asech": lambda x: _hyp_complex_fn(x, "asech"),
        "acsch": lambda x: _hyp_complex_fn(x, "acsch"),
        "inf": math.inf,
        "i": 1j,
        "j": 1j,
        "Re": Re,
        "Im": Im,
        "arg": arg,
        "conj": conj,
        "conjugate": conj,
        "hist": hist_fn,
        "time": time_fn,
        "rnd": rnd_fn,
        "Seed": seed_fn,
        "seed": seed_fn,
        "Grubbs": grubbs_fn,
        "ThreeSigma": three_sigma_fn,
        "dbeta": dbeta_fn,
        "pbeta": pbeta_fn,
        "qbeta": qbeta_fn,
        "rbeta": rbeta_fn,
        "dgamma": dgamma_fn,
        "pgamma": pgamma_fn,
        "qgamma": qgamma_fn,
        "rgamma": rgamma_fn,
        "rgam": rgamma_fn,
        "dlogis": dlogis_fn,
        "plogis": plogis_fn,
        "qlogis": qlogis_fn,
        "rlogis": rlogis_fn,
        "dgeom": dgeom_fn,
        "pgeom": pgeom_fn,
        "qgeom": qgeom_fn,
        "rgeom": rgeom_fn,
        "dnbinom": dnbinom_fn,
        "pnbinom": pnbinom_fn,
        "qnbinom": qnbinom_fn,
        "rnbinom": rnbinom_fn,
        "dhypergeom": dhypergeom_fn,
        "phypergeom": phypergeom_fn,
        "qhypergeom": qhypergeom_fn,
        "rhypergeom": rhypergeom_fn,
        "dcauchy": dcauchy_fn,
        "pcauchy": pcauchy_fn,
        "qcauchy": qcauchy_fn,
        "rcauchy": rcauchy_fn,
        "dlnorm": dlnorm_fn,
        "plnorm": plnorm_fn,
        "qlnorm": qlnorm_fn,
        "rlnorm": rlnorm_fn,
        "polar": polar_fn,
        "mag": mag_fn,
        "phase_deg": phase_deg_fn,
        "polyroots": polyroots,
        "root": root,
        "lsolve": lsolve,
        "rkadapt": rkadapt,
        "Rkadapt": rkadapt,
        "rkfixed": rkfixed_fn,
        "radau": radau_fn,
        "Radau": radau_fn,
        "stiffr": radau_fn,
        "Stiffr": radau_fn,
        "bdf": bdf_fn,
        "stiffb": bdf_fn,
        "Stiffb": bdf_fn,
        "odesolve": odesolve_fn,
        "Odesolve": odesolve_fn,
        "pdesolve": pdesolve_fn,
        "Pdesolve": pdesolve_fn,
        "pdesolve_heat": pdesolve_heat,
        "pdesolve_wave": pdesolve_wave,
        "pdesolve_poisson_2d": pdesolve_poisson_2d,
        "pdesolve_heat_2d": pdesolve_heat_2d,
        "pdesolve_2d": pdesolve_poisson_2d,
        "linfit": linfit_fn,
        "genfit": genfit_fn,
        "LeastSquaresFit": least_squares_fit_fn,
        "leastSquaresFit": least_squares_fit_fn,
        "vec": vec_fn,
        "loess": loess_fn,
        "expfit": expfit_fn,
        "logfit": logfit_fn,
        "pwrfit": pwrfit_fn,
        "lgsfit": lgsfit_fn,
        "sinfit": sinfit_fn,
        "submatrix": submatrix,
        "identity": identity,
        "eigenvals": eigenvals,
        "eigenvecs": eigenvecs,
        "genvals": genvals_fn,
        "genvecs": genvecs_fn,
        "svds": svds_fn,
        "IsScalar": is_scalar_fn,
        "IsArray": is_array_fn,
        "IsString": is_string_fn,
        "isstring": is_string_fn,
        "search": lambda s, sub, pos=origin: (
            (lambda idx: (idx + origin) if idx >= 0 else -1)(
                str(s).find(str(sub), max(0, int(round(float(_strip_dimless(pos)))) - origin))
            )
        ),
        "substr": lambda s, pos, length_n: str(s)[
            max(0, int(round(float(_strip_dimless(pos)))) - origin) : max(0, int(round(float(_strip_dimless(pos)))) - origin) + max(0, int(round(float(_strip_dimless(length_n)))))
        ],
        "strlen": lambda s: len(str(s)),
        "concat": lambda *args: "".join(
            a if isinstance(a, str) else (str(int(v)) if isinstance((v := _strip_dimless(a)), float) and v.is_integer() else str(v))
            for a in args
        ),
        "kronecker": lambda i, j: 1.0 if float(_strip_dimless(i)) == float(_strip_dimless(j)) else 0.0,
        "num2str": lambda x: str(_strip_dimless(x)),
        "str2num": lambda s: float(str(s).strip().replace(",", ".")),
        "vhlookup": vhlookup_fn,
        "cvar": cvar_fn,
        "Rank": rank_stat_fn,
        "Spear": spear_fn,
        "kendltau": kendltau_fn,
        "kendltau2": kendltau2_fn,
        "contingtbl": contingtbl_fn,
        "Ftest": ftest_fn,
        "rweibull": rweibull_fn,
        "dweibull": lambda x, s: float(sp_stats.weibull_min.pdf(float(_strip_dimless(x)), float(_strip_dimless(s)))),
        "pweibull": lambda x, s: float(sp_stats.weibull_min.cdf(float(_strip_dimless(x)), float(_strip_dimless(s)))),
        "qweibull": lambda q, s: float(sp_stats.weibull_min.ppf(float(_strip_dimless(q)), float(_strip_dimless(s)))),
        "runif": runif_fn,
        "rpois": rpois_fn,
        "rexp": rexp_fn,
        "rbinom": lambda m, n, p: _rng_state[0].binomial(int(round(float(_strip_dimless(n)))), float(_strip_dimless(p)), size=_rng_size(m)).astype(float),
        "rF": lambda m, d1, d2: _rng_state[0].f(float(_strip_dimless(d1)), float(_strip_dimless(d2)), size=_rng_size(m)),
        "rchisq": lambda m, d: _rng_state[0].chisquare(float(_strip_dimless(d)), size=_rng_size(m)),
        "g_0": ureg.Quantity(9.80665, "m / s**2"),
        "rt": rt_fn,
        "histogram": histogram_fn,
        "variance": var_pop,
        "Variance": var_sample,
        "kurtosis": kurt_fn,
        "m_u": ureg.Quantity(1.66053906892e-27, "kg"),
        "matcol": matcol,
        "matrow": matrow,
        "length": length,
        "last": last,
        "sort": sort_fn,
        "reverse": reverse_fn,
        "csort": csort,
        "rsort": rsort,
        "match": match_fn,
        "lookup": lookup,
        "vlookup": vlookup,
        "cspline": cspline_coeffs,
        "lspline": lspline,
        "pspline": pspline,
        "interp": interp,
        "slope": slope,
        "intercept": intercept,
        "line": line,
        "polyfit": polyfit,
        "regress": regress_fn,
        "CreateMesh": create_mesh_fn,
        "_deg_C": _deg_c_fn,
        "_deg_F": _deg_f_fn,
        "median": median,
        "var": var_pop,
        "Var": var_sample,
        "corr": corr,
        "dnorm": dnorm,
        "pnorm": pnorm,
        "qnorm": qnorm,
        "rnorm": rnorm,
        "fft": fft_fn,
        "FFT": FFT_fn,
        "ifft": ifft_fn,
        "IFFT": IFFT_fn,
        "cfft": cfft,
        "CFFT": CFFT_fn,
        "icfft": icfft,
        "ICFFT": ICFFT_fn,
        "qr": qr_fn,
        "QR": qr_tuple_fn,
        "lu": lu_fn,
        "LU": lu_tuple_fn,
        "Minimize": minimize_fn,
        "minimize": minimize_fn,
        "Maximize": maximize_fn,
        "maximize": maximize_fn,
        "factorial": factorial,
        # Bessel & Airy special functions (Mathcad Prime built-ins, scipy.special BSD-3)
        "J0": lambda x: float(sp_special.jv(0, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.jv(0, np.asarray(_mag(x), dtype=float)),
        "J1": lambda x: float(sp_special.jv(1, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.jv(1, np.asarray(_mag(x), dtype=float)),
        "Jn": lambda n, x: float(sp_special.jv(float(_strip_dimless(n)), float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.jv(float(_strip_dimless(n)), np.asarray(_mag(x), dtype=float)),
        "Y0": lambda x: float(sp_special.yv(0, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.yv(0, np.asarray(_mag(x), dtype=float)),
        "Y1": lambda x: float(sp_special.yv(1, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.yv(1, np.asarray(_mag(x), dtype=float)),
        "Yn": lambda n, x: float(sp_special.yv(float(_strip_dimless(n)), float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.yv(float(_strip_dimless(n)), np.asarray(_mag(x), dtype=float)),
        "I0": lambda x: float(sp_special.iv(0, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.iv(0, np.asarray(_mag(x), dtype=float)),
        "I1": lambda x: float(sp_special.iv(1, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.iv(1, np.asarray(_mag(x), dtype=float)),
        "In": lambda n, x: float(sp_special.iv(float(_strip_dimless(n)), float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.iv(float(_strip_dimless(n)), np.asarray(_mag(x), dtype=float)),
        "K0": lambda x: float(sp_special.kv(0, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.kv(0, np.asarray(_mag(x), dtype=float)),
        "K1": lambda x: float(sp_special.kv(1, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.kv(1, np.asarray(_mag(x), dtype=float)),
        "Kn": lambda n, x: float(sp_special.kv(float(_strip_dimless(n)), float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.kv(float(_strip_dimless(n)), np.asarray(_mag(x), dtype=float)),
        "j0": lambda x: float(sp_special.jv(0, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.jv(0, np.asarray(_mag(x), dtype=float)),
        "j1": lambda x: float(sp_special.jv(1, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.jv(1, np.asarray(_mag(x), dtype=float)),
        "y0": lambda x: float(sp_special.yv(0, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.yv(0, np.asarray(_mag(x), dtype=float)),
        "y1": lambda x: float(sp_special.yv(1, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.yv(1, np.asarray(_mag(x), dtype=float)),
        "i0": lambda x: float(sp_special.iv(0, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.iv(0, np.asarray(_mag(x), dtype=float)),
        "i1": lambda x: float(sp_special.iv(1, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.iv(1, np.asarray(_mag(x), dtype=float)),
        "k0": lambda x: float(sp_special.kv(0, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.kv(0, np.asarray(_mag(x), dtype=float)),
        "k1": lambda x: float(sp_special.kv(1, float(_strip_dimless(x)))) if np.ndim(_mag(x)) == 0 else sp_special.kv(1, np.asarray(_mag(x), dtype=float)),
        "Ai": lambda x: float(sp_special.airy(float(_strip_dimless(x)))[0]),
        "Bi": lambda x: float(sp_special.airy(float(_strip_dimless(x)))[2]),
        # Physical constants (Mathcad Prime built-ins)
        "c_0": ureg.Quantity(299792458.0, "m / s"),
        "h_planck": ureg.Quantity(6.62607015e-34, "J * s"),
        "hbar": ureg.Quantity(1.054571817e-34, "J * s"),
        "k_B": ureg.Quantity(1.380649e-23, "J / K"),
        "R_gas": ureg.Quantity(8.314462618, "J / (mol * K)"),
        "N_A": ureg.Quantity(6.02214076e23, "1 / mol"),
        "e_charge": ureg.Quantity(1.602176634e-19, "C"),
        "m_e": ureg.Quantity(9.1093837015e-31, "kg"),
        "m_p": ureg.Quantity(1.67262192369e-27, "kg"),
        "eps_0": ureg.Quantity(8.8541878128e-12, "F / m"),
        "mu_0": ureg.Quantity(1.25663706212e-6, "H / m"),
        "G_grav": ureg.Quantity(6.67430e-11, "m**3 / (kg * s**2)"),
        "sigma_sb": ureg.Quantity(5.670374419e-8, "W / (m**2 * K**4)"),
        "Phi_0": ureg.Quantity(2.067833848e-15, "Wb"),
        **make_gost_builtins(),
        **make_excel_builtins(),
        **make_interp_builtins(),
        **make_fem_builtins(origin=origin),
        **make_fem_frame_modal_builtins(origin=origin),
        **make_fem_plate_2d_builtins(origin=origin),
        **make_fem_rust_builtins(origin=origin),
        **make_fem_thermal_2d_builtins(origin=origin),
        **make_fem_truss_3d_builtins(origin=origin),
        **make_fem_frame_3d_builtins(origin=origin),
        **make_fem_modal_2d_builtins(origin=origin),
        **make_fem_buckling_2d_builtins(origin=origin),
        **make_fem_dynamics_newmark_builtins(),
        **make_geometry_tensors_builtins(),
        **make_plasticity_shells_builtins(),
        **make_contact_fracture_pro_builtins(),
        **make_pde_1d_solvers_builtins(),
        **make_fem_winkler_beam_builtins(),
        **make_dsp_graphs_pro_builtins(),
        **make_ode_signals_pro_builtins(),
        **make_bvp_and_nonlinear_builtins(),
        **make_doe_rsm_builtins(),
        **make_surrogate_kriging_builtins(),
        **make_kalman_nd_wavelets_builtins(),
        **make_state_space_kalman_builtins(),
        **make_numerical_pro_builtins(),
        **make_control_dsp_builtins(),
        **make_uncertainty_builtins(),
        **make_symbolic_advanced_builtins(),
        **make_symbolic_transforms_builtins(),
        **make_fatigue_fracture_builtins(),
        **make_thermo_fluids_builtins(),
        **make_optimization_builtins(),
        **make_linalg_advanced_builtins(),
        **make_engineering_econ_builtins(),
        **make_stats_advanced_builtins(),
        **make_image_processing_builtins(),
        **make_wavelets_dsp_builtins(),
        **make_user_efi_builtins(),
        **build_extensions_compat_builtins(),
    }

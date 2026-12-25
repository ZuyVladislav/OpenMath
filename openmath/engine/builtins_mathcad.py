"""PTC Mathcad Prime built-in engineering functions library (1-to-1 parity).

Implements Mathcad range variables, ORIGIN-aware matrix/lookup functions, ODE solvers
(rkadapt), root finders (polyroots, root, lsolve), splines (lspline/pspline/cspline/interp),
statistics & distributions (dnorm/pnorm/qnorm/rnorm/median/var/corr), complex numbers,
and signal transforms (fft/ifft/cfft/icfft), all preserving Pint physical units where applicable.
"""

from __future__ import annotations

import cmath
import math
from typing import Any, Callable

import numpy as np
import pint
from scipy import integrate as sp_integrate
from scipy import interpolate as sp_interp
from scipy import optimize as sp_opt
from scipy import stats as sp_stats

from openmath.units import get_ureg


def _mag(val: Any) -> Any:
    return val.magnitude if isinstance(val, pint.Quantity) else val


def _unit_of(val: Any) -> pint.Unit | None:
    return val.units if isinstance(val, pint.Quantity) else None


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
        if abs(step) < 1e-15:
            arr = np.array([s_val], dtype=float)
        else:
            n_steps = int(math.floor((e_val - s_val) / step + 1e-9)) + 1
            n_steps = max(1, min(n_steps, 100_000))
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

    # --- Algebra, roots & linear systems ---
    def polyroots(coeffs: Any) -> np.ndarray:
        """Mathcad polyroots(v): v[0] + v[1]*x + ... + v[n]*x^n = 0 (ascending order)."""
        arr = np.asarray(_mag(coeffs), dtype=float).ravel()
        # np.roots expects descending powers
        roots = np.roots(arr[::-1])
        # Return real array if all imaginary parts negligible
        if np.all(np.abs(np.imag(roots)) < 1e-10):
            return np.sort(np.real(roots))
        return roots

    def root(fn: Callable[[Any], Any], x_or_a: Any, b: Any = None) -> Any:
        """Mathcad root(f, guess) or bracketed root(f, a, b), preserving Pint units."""
        u = _unit_of(x_or_a) or _unit_of(b)
        if b is not None:
            a_f = float(x_or_a.to(u).magnitude) if (u and isinstance(x_or_a, pint.Quantity)) else float(x_or_a)
            b_f = float(b.to(u).magnitude) if (u and isinstance(b, pint.Quantity)) else float(b)

            def _wrapped(xv: float) -> float:
                res = fn(ureg.Quantity(xv, u) if u is not None else xv)
                return float(res.to_base_units().magnitude if isinstance(res, pint.Quantity) else res)

            sol = sp_opt.brentq(_wrapped, a_f, b_f, xtol=1e-10)
            return ureg.Quantity(float(sol), u) if u is not None else float(sol)
        else:
            x0 = float(x_or_a.to(u).magnitude) if (u and isinstance(x_or_a, pint.Quantity)) else float(x_or_a)

            def _wrapped_s(xv: float) -> float:
                res = fn(ureg.Quantity(xv, u) if u is not None else xv)
                return float(res.to_base_units().magnitude if isinstance(res, pint.Quantity) else res)

            sol = float(sp_opt.fsolve(_wrapped_s, x0, xtol=1e-10)[0])
            return ureg.Quantity(sol, u) if u is not None else sol

    def lsolve(A: Any, b: Any) -> Any:
        """Solve linear system A*x = b preserving units."""
        uA = _unit_of(A)
        ub = _unit_of(b)
        arrA = np.asarray(_mag(A), dtype=float)
        arrb = np.asarray(_mag(b), dtype=float)
        x = np.linalg.solve(arrA, arrb)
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

        def _rhs(t: float, y: np.ndarray) -> np.ndarray:
            out = deriv_fn(t, y if len(y) > 1 else float(y[0]))
            return np.atleast_1d(np.asarray(_mag(out), dtype=float)).ravel()

        sol = sp_integrate.solve_ivp(_rhs, (t_start, t_end), y_init, t_eval=t_eval, method="RK45", rtol=1e-8, atol=1e-10)
        if not sol.success:
            raise RuntimeError(f"rkadapt failed: {sol.message}")
        return np.column_stack([sol.t, sol.y.T])

    # --- Matrix, Vector & Lookup (ORIGIN-aware) ---
    def submatrix(M: Any, r1: Any, r2: Any, c1: Any, c2: Any) -> Any:
        u = _unit_of(M)
        arr = np.asarray(_mag(M))
        ir1 = int(_strip_dimless(r1)) - origin
        ir2 = int(_strip_dimless(r2)) - origin + 1
        ic1 = int(_strip_dimless(c1)) - origin
        ic2 = int(_strip_dimless(c2)) - origin + 1
        sub = arr[ir1:ir2, ic1:ic2]
        return ureg.Quantity(sub, u) if u is not None else sub

    def identity(n: Any) -> np.ndarray:
        return np.eye(int(_strip_dimless(n)), dtype=float)

    def eigenvals(M: Any) -> np.ndarray:
        vals = np.linalg.eigvals(np.asarray(_mag(M), dtype=float))
        if np.all(np.abs(np.imag(vals)) < 1e-10):
            return np.real(vals)
        return vals

    def eigenvecs(M: Any) -> np.ndarray:
        _, vecs = np.linalg.eig(np.asarray(_mag(M), dtype=float))
        if np.all(np.abs(np.imag(vecs)) < 1e-10):
            return np.real(vecs)
        return vecs

    def matcol(M: Any, col: Any) -> Any:
        u = _unit_of(M)
        arr = np.asarray(_mag(M))
        j = int(_strip_dimless(col)) - origin
        res = arr[:, j]
        return ureg.Quantity(res, u) if u is not None else res

    def matrow(M: Any, row: Any) -> Any:
        u = _unit_of(M)
        arr = np.asarray(_mag(M))
        i = int(_strip_dimless(row)) - origin
        res = arr[i, :]
        return ureg.Quantity(res, u) if u is not None else res

    def length(v: Any) -> int:
        return int(np.asarray(_mag(v)).size)

    def last(v: Any) -> int:
        return int(np.asarray(_mag(v)).size) - 1 + origin

    def sort_fn(v: Any) -> Any:
        u = _unit_of(v)
        res = np.sort(np.asarray(_mag(v), dtype=float).ravel())
        return ureg.Quantity(res, u) if u is not None else res

    def reverse_fn(v: Any) -> Any:
        u = _unit_of(v)
        res = np.asarray(_mag(v))[::-1]
        return ureg.Quantity(res, u) if u is not None else res

    def csort(M: Any, col: Any) -> Any:
        u = _unit_of(M)
        arr = np.asarray(_mag(M), dtype=float)
        j = int(_strip_dimless(col)) - origin
        order = np.argsort(arr[:, j])
        res = arr[order]
        return ureg.Quantity(res, u) if u is not None else res

    def rsort(M: Any, row: Any) -> Any:
        u = _unit_of(M)
        arr = np.asarray(_mag(M), dtype=float)
        i = int(_strip_dimless(row)) - origin
        order = np.argsort(arr[i, :])
        res = arr[:, order]
        return ureg.Quantity(res, u) if u is not None else res

    def match_fn(z: Any, A: Any) -> list[int]:
        arr = np.asarray(_mag(A)).ravel()
        target = _mag(z)
        hits = [int(i) + origin for i, v in enumerate(arr) if (abs(float(v) - float(target)) < 1e-9 if isinstance(target, (int, float)) else v == target)]
        return hits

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
        arr = np.asarray(_mag(M))
        j = int(_strip_dimless(col)) - origin
        res = lookup(z, arr[:, 0], arr[:, j])
        return ureg.Quantity(res, uM) if uM is not None else res

    # --- Splines & Regression ---
    def _spline_coeffs(xs: Any, ys: Any, bc_type: str) -> dict[str, Any]:
        x_arr = np.asarray(_mag(xs), dtype=float).ravel()
        y_arr = np.asarray(_mag(ys), dtype=float).ravel()
        cs = sp_interp.CubicSpline(x_arr, y_arr, bc_type=bc_type)
        return {"spline": cs, "x_unit": _unit_of(xs), "y_unit": _unit_of(ys)}

    def cspline_coeffs(xs: Any, ys: Any, xq: Any = None) -> Any:
        """Supports both 3-arg direct evaluation cspline(vx, vy, x) and Mathcad 2-arg cspline(vx, vy) + interp."""
        model = _spline_coeffs(xs, ys, "not-a-knot")
        if xq is not None:
            return interp(model, xs, ys, xq)
        return model

    def lspline(xs: Any, ys: Any) -> dict[str, Any]:
        return _spline_coeffs(xs, ys, "natural")

    def pspline(xs: Any, ys: Any) -> dict[str, Any]:
        return _spline_coeffs(xs, ys, "clamped")

    def interp(vs: Any, vx: Any, vy: Any, xq: Any) -> Any:
        if isinstance(vs, dict) and "spline" in vs:
            cs = vs["spline"]
            xu, yu = vs["x_unit"], vs["y_unit"]
        else:
            cs = sp_interp.CubicSpline(np.asarray(_mag(vx), dtype=float).ravel(), np.asarray(_mag(vy), dtype=float).ravel())
            xu, yu = _unit_of(vx), _unit_of(vy)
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
    def median(v: Any) -> Any:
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

    def rnorm(m: Any, mu: Any = 0.0, sigma: Any = 1.0) -> np.ndarray:
        rng = np.random.default_rng(42)
        return rng.normal(loc=float(_mag(mu)), scale=float(_mag(sigma)), size=int(_strip_dimless(m)))

    # --- Signal processing (FFT) ---
    def cfft(v: Any) -> np.ndarray:
        return np.fft.fft(np.asarray(_mag(v), dtype=complex))

    def icfft(v: Any) -> np.ndarray:
        return np.fft.ifft(np.asarray(_mag(v), dtype=complex))

    def fft_fn(v: Any) -> np.ndarray:
        return np.fft.rfft(np.asarray(_mag(v), dtype=float))

    def ifft_fn(v: Any) -> np.ndarray:
        return np.fft.irfft(np.asarray(_mag(v), dtype=complex))

    def factorial(n: Any) -> int:
        return math.factorial(int(round(float(_strip_dimless(n)))))

    return {
        "ORIGIN": origin,
        "mrange": mrange,
        "i": 1j,
        "j": 1j,
        "Re": Re,
        "Im": Im,
        "arg": arg,
        "conj": conj,
        "polyroots": polyroots,
        "root": root,
        "lsolve": lsolve,
        "rkadapt": rkadapt,
        "submatrix": submatrix,
        "identity": identity,
        "eigenvals": eigenvals,
        "eigenvecs": eigenvecs,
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
        "median": median,
        "var": var_pop,
        "Var": var_sample,
        "Stdev": stdev_pop,
        "corr": corr,
        "dnorm": dnorm,
        "pnorm": pnorm,
        "qnorm": qnorm,
        "rnorm": rnorm,
        "fft": fft_fn,
        "ifft": ifft_fn,
        "cfft": cfft,
        "icfft": icfft,
        "factorial": factorial,
        # Physical constants (Mathcad Prime built-ins)
        "c_0": ureg.Quantity(299792458.0, "m / s"),
        "h_planck": ureg.Quantity(6.62607015e-34, "J * s"),
        "k_B": ureg.Quantity(1.380649e-23, "J / K"),
        "R_gas": ureg.Quantity(8.314462618, "J / (mol * K)"),
        "N_A": ureg.Quantity(6.02214076e23, "1 / mol"),
    }

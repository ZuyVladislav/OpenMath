"""Full Symbolic CAS Transforms & Matrix Operations (Laplace, Fourier, Z-Transform, Partial Fractions, Rewrite, Symbolic Matrices).

Built strictly on SymPy (BSD-3) with zero GPL dependencies.

Functions:
- `laplace_transform(expr, t_var="t", s_var="s")` — unilateral Laplace transform `L{f(t)}(s)`
- `inv_laplace_transform(expr, s_var="s", t_var="t")` — inverse Laplace transform `L^-1{F(s)}(t)`
- `fourier_transform(expr, t_var="t", w_var="w")` — angular-frequency Fourier transform `F{f(t)}(w) = int f(t) exp(-i w t) dt`
- `inv_fourier_transform(expr, w_var="w", t_var="t")` — inverse Fourier transform `F^-1{F(w)}(t) = 1/(2*pi) int F(w) exp(i w t) dw`
- `z_transform(expr, n_var="n", z_var="z")` — unilateral Z-transform `Z{x[n]}(z) = sum_{n=0..oo} x[n] z^(-n)`
- `inv_z_transform(expr, z_var="z", n_var="n")` — inverse Z-transform `Z^-1{X(z)}(n)` for `n >= 0`
- `partial_fractions(expr, var="s")` — partial fraction decomposition (`sympy.apart`)
- `rewrite_symbolic(expr, target="exp")` — symbolic rewrite into `exp`, `sin`, `cos`, `tan`, `ln`, `sinh`, `cosh`, `sincos`
- `solve_symbolic(expr, var="x")` — closed-form symbolic solutions (`sympy.solve`)
- `sym_det(mat)`, `sym_inv(mat)`, `sym_eigenvals(mat)` — symbolic matrix algebra with parameters and physical units
"""

from __future__ import annotations

import math
import re
from typing import Any

import numpy as np
import pint
import sympy as sp

from openmath.engine.symbolic_advanced import _sym_parse, safe_sympify


def _make_sym_locals(names: tuple[str, ...]) -> dict[str, Any]:
    loc: dict[str, Any] = {
        "Heaviside": sp.Heaviside,
        "DiracDelta": sp.DiracDelta,
        "KroneckerDelta": sp.KroneckerDelta,
        "u": sp.Heaviside,
        "delta": sp.DiracDelta,
        "I": sp.I,
        "j": sp.I,
        "i": sp.I,
        "factorial": sp.factorial,
        "binomial": sp.binomial,
        "gamma": sp.gamma,
        "Abs": sp.Abs,
        "abs": sp.Abs,
    }
    for nm in names:
        clean = str(nm).strip()
        if clean:
            loc[clean] = sp.Symbol(clean, real=True) if clean in ("t", "w", "omega", "tau") else sp.Symbol(clean)
    return loc


def _preserve_abs_symbols(expr: sp.Expr) -> set[str]:
    """Return symbol names appearing inside `Abs(...)` or `sign(...)` that must NEVER receive positive assumptions."""
    protected: set[str] = set()
    for node in sp.preorder_traversal(expr):
        if isinstance(node, (sp.Abs, sp.sign)):
            for fs in node.free_symbols:
                protected.add(str(fs))
    return protected


def _with_real_params(
    expr: sp.Expr,
    exclude: tuple[sp.Symbol, ...],
) -> tuple[sp.Expr, dict[sp.Symbol, sp.Symbol]]:
    """Attach strictly real (NOT positive!) assumptions only where needed, preserving `Abs(a)` intact."""
    repl: dict[sp.Symbol, sp.Symbol] = {}
    excl_names = {str(s) for s in exclude} | _preserve_abs_symbols(expr)
    for fs in expr.free_symbols:
        if str(fs) not in excl_names and fs.is_real is None and fs.is_integer is None:
            repl[fs] = sp.Symbol(str(fs), real=True)
    return (expr.subs(repl) if repl else expr), repl


def _restore_symbols(expr: sp.Expr, repl: dict[sp.Symbol, sp.Symbol], extra_back: dict[sp.Symbol, sp.Symbol]) -> sp.Expr:
    back = {v: sp.Symbol(str(k)) for k, v in repl.items()}
    back.update(extra_back)
    return expr.subs(back) if back else expr


def _extract_unit_symbol(unit_obj: Any) -> sp.Expr:
    """Convert a Pint unit into a positive symbolic expression (e.g. `kN / m` -> `kN / m`)."""
    raw = f"{unit_obj:~}".replace(" ", "")
    if not raw or raw == "dimensionless":
        return sp.Integer(1)
    s = raw.replace("**", "^").replace("^", "**")
    tokens = sorted(set(re.findall(r"[A-Za-z_Α-Ωα-ωµμ][A-Za-z0-9_Α-Ωα-ωµμ]*", s)), key=len, reverse=True)
    loc = {tok: sp.Symbol(tok, positive=True) for tok in tokens}
    try:
        return safe_sympify(s, locals=loc)
    except Exception:
        return sp.Symbol(raw, positive=True)


def _to_sympy_matrix(mat: Any) -> sp.Matrix:
    """Convert a SymPy matrix, list-of-lists, ndarray, or Pint Quantity matrix into a SymPy Matrix preserving units."""
    if isinstance(mat, sp.MatrixBase):
        return sp.Matrix(mat)
    if isinstance(mat, pint.Quantity):
        u_sym = _extract_unit_symbol(mat.units)
        raw = mat.magnitude
        if isinstance(raw, np.ndarray):
            arr = raw
        elif isinstance(raw, (list, tuple)):
            arr = np.asarray(raw, dtype=object)
        else:
            return sp.Matrix([[_to_sym_scalar(raw) * u_sym]])
        if arr.ndim == 1:
            arr = arr.reshape(-1, 1)
        rows = []
        for r_i in range(arr.shape[0]):
            row = []
            for c_i in range(arr.shape[1]):
                el = arr[r_i, c_i]
                row.append(_to_sym_scalar(el) * u_sym)
            rows.append(row)
        return sp.Matrix(rows)
    if isinstance(mat, str):
        parsed = _sym_parse(mat, extra_locals={"matrix": sp.Matrix, "Matrix": sp.Matrix})
        if isinstance(parsed, sp.MatrixBase):
            return sp.Matrix(parsed)
        raise TypeError("Expected a matrix expression.")
    if isinstance(mat, np.ndarray):
        arr = mat if mat.ndim == 2 else mat.reshape(-1, 1)
        return sp.Matrix([[_to_sym_scalar(arr[r, c]) for c in range(arr.shape[1])] for r in range(arr.shape[0])])
    if isinstance(mat, (list, tuple)):
        if mat and not isinstance(mat[0], (list, tuple, np.ndarray)):
            return sp.Matrix([[_to_sym_scalar(el)] for el in mat])
        return sp.Matrix([[_to_sym_scalar(el) for el in row] for row in mat])
    raise TypeError(f"Cannot convert {type(mat).__name__} to symbolic matrix.")


def _to_sym_scalar(val: Any) -> sp.Expr:
    if isinstance(val, sp.Basic):
        return sp.sympify(val)
    if isinstance(val, pint.Quantity):
        u_sym = _extract_unit_symbol(val.units)
        return _to_sym_scalar(val.magnitude) * u_sym
    if isinstance(val, (int, np.integer)) and not isinstance(val, bool):
        return sp.Integer(int(val))
    if isinstance(val, (float, np.floating)):
        fv = float(val)
        return sp.Integer(int(fv)) if fv.is_integer() else sp.nsimplify(fv, rational=False)
    if isinstance(val, (complex, np.complexfloating)):
        return _to_sym_scalar(val.real) + sp.I * _to_sym_scalar(val.imag)
    return _sym_parse(val)


# --- 1. Laplace Transform ---


def laplace_transform(
    expr: Any,
    t_var: str = "t",
    s_var: str = "s",
) -> sp.Expr:
    """Compute the unilateral symbolic Laplace transform `L{expr(t_var)}(s_var)`."""
    t_name = str(t_var or "t").strip()
    s_name = str(s_var or "s").strip()
    t_sym = sp.Symbol(t_name, real=True, positive=True)
    s_sym = sp.Symbol(s_name)

    if isinstance(expr, sp.Basic):
        parsed = expr.subs({sp.Symbol(t_name): t_sym, sp.Symbol(s_name): s_sym})
    else:
        extra = _make_sym_locals((t_name, s_name))
        extra[t_name] = t_sym
        extra[s_name] = s_sym
        parsed = _sym_parse(expr, extra_locals=extra)

    work, repl = _with_real_params(parsed, (t_sym, s_sym))
    terms = sp.Add.make_args(sp.expand(work))
    parts: list[sp.Expr] = []
    for term in terms:
        coeff, dep = term.as_independent(t_sym, as_Add=False)
        lt_dep = sp.laplace_transform(dep, t_sym, s_sym, noconds=True)
        parts.append(coeff * lt_dep)
    res = sp.Add(*parts) if parts else sp.Integer(0)
    res = _restore_symbols(res, repl, {t_sym: sp.Symbol(t_name)})
    return sp.simplify(res)


def _simplify_even_abs_identities(expr: sp.Expr, protected_abs: set[str]) -> sp.Expr:
    """Apply strictly valid real identities `cos(c*|x|) == cos(c*x)` and `sin(c*|x|)/|x| == sin(c*x)/x`
    ONLY for symbols `x` that did NOT appear inside `Abs(...)` in the original input."""
    abs_nodes = [
        n for n in expr.atoms(sp.Abs)
        if isinstance(n.args[0], sp.Symbol) and str(n.args[0]) not in protected_abs
    ]
    if not abs_nodes:
        return expr
    cur = expr
    for abs_node in abs_nodes:
        sym = abs_node.args[0]
        # Replace cos(k*Abs(sym)) -> cos(k*sym) and cosh(k*Abs(sym)) -> cosh(k*sym)
        for fn_cls in (sp.cos, sp.cosh):
            cur = cur.replace(
                lambda e, _fn=fn_cls, _a=abs_node: isinstance(e, _fn) and e.args[0].has(_a),
                lambda e, _fn=fn_cls, _a=abs_node, _s=sym: _fn(e.args[0].subs(_a, _s)),
            )
        # Replace sin(k*Abs(sym))/Abs(sym) -> sin(k*sym)/sym (and sinh)
        for fn_cls in (sp.sin, sp.sinh):
            # Test if substituting Abs(sym) -> sym leaves the expression invariant for sym = -1 vs +1
            if cur.has(fn_cls) and cur.has(abs_node):
                cand = cur.subs(abs_node, sym)
                # Verify algebraic evenness in sym around Abs: if swapping sym -> -sym in cand
                # equals cur.subs(abs_node, -sym) for negative sym, the substitution is exact for all real sym != 0
                try:
                    pos_side = sp.simplify(cur.subs(abs_node, sym) - cand)
                    neg_side = sp.simplify(cur.subs(abs_node, -sym) - cand)
                    if pos_side == 0 and neg_side == 0:
                        cur = cand
                except Exception:
                    pass
    return cur


def inv_laplace_transform(
    expr: Any,
    s_var: str = "s",
    t_var: str = "t",
) -> sp.Expr:
    """Compute the inverse Laplace transform `L^-1{expr(s_var)}(t_var)` for `t >= 0`."""
    s_name = str(s_var or "s").strip()
    t_name = str(t_var or "t").strip()
    s_sym = sp.Symbol(s_name)
    t_sym = sp.Symbol(t_name, real=True, positive=True)

    if isinstance(expr, sp.Basic):
        parsed = expr.subs({sp.Symbol(s_name): s_sym, sp.Symbol(t_name): t_sym})
    else:
        extra = _make_sym_locals((s_name, t_name))
        extra[s_name] = s_sym
        extra[t_name] = t_sym
        parsed = _sym_parse(expr, extra_locals=extra)

    orig_abs = _preserve_abs_symbols(parsed)
    work, repl = _with_real_params(parsed, (s_sym, t_sym))
    terms = sp.Add.make_args(work)
    parts: list[sp.Expr] = []
    for term in terms:
        coeff, dep = term.as_independent(s_sym, as_Add=False)
        ilt_dep = sp.inverse_laplace_transform(dep, s_sym, t_sym)
        if ilt_dep.has(sp.InverseLaplaceTransform):
            # Only for convergence of unexpanded rational poles in `dep` (never touching `coeff` or `Abs` symbols)
            prot = _preserve_abs_symbols(dep)
            pos_map = {
                fs: sp.Symbol(str(fs), real=True, positive=True)
                for fs in dep.free_symbols
                if str(fs) not in (s_name, t_name) and str(fs) not in prot and fs.is_positive is None and fs.is_negative is None
            }
            if pos_map:
                cand = sp.inverse_laplace_transform(dep.subs(pos_map), s_sym, t_sym)
                if not cand.has(sp.InverseLaplaceTransform):
                    ilt_dep = cand.subs({v: k for k, v in pos_map.items()})
        parts.append(coeff * ilt_dep)
    res = sp.Add(*parts) if parts else sp.Integer(0)
    res = res.subs(sp.Heaviside(t_sym), sp.Integer(1))
    res = _restore_symbols(res, repl, {t_sym: sp.Symbol(t_name)})
    res = _simplify_even_abs_identities(res, orig_abs)
    return sp.simplify(res)


# --- 2. Fourier Transform (Angular frequency convention: F(w) = int f(t) exp(-i*w*t) dt) ---


def _fourier_single_term(term: sp.Expr, t_sym: sp.Symbol, w_sym: sp.Symbol) -> sp.Expr | None:
    """Fast exact rules for canonical engineering Fourier transform pairs."""
    coeff, dep = term.as_independent(t_sym, as_Add=False)
    if dep == 1:
        return coeff * 2 * sp.pi * sp.DiracDelta(w_sym)

    # DiracDelta(t) or DiracDelta(t - t0)
    if isinstance(dep, sp.DiracDelta) and len(dep.args) == 1:
        arg = sp.expand(dep.args[0])
        a_c = sp.simplify(sp.diff(arg, t_sym))
        if a_c != 0 and not a_c.has(t_sym):
            t0 = sp.simplify(-arg.subs(t_sym, 0) / a_c)
            return coeff * sp.exp(-sp.I * w_sym * t0) / sp.Abs(a_c)

    # exp(-a * Abs(t)) -> 2*a / (a^2 + w^2)
    if isinstance(dep, sp.exp):
        arg = dep.args[0]
        # Gaussian: exp(-a * t^2) -> sqrt(pi/a) * exp(-w^2 / (4*a)) (converges ONLY for Re(a) > 0)
        poly_t = sp.Poly(arg, t_sym) if arg.is_polynomial(t_sym) else None
        if poly_t is not None and poly_t.degree() == 2:
            a2, a1, a0 = poly_t.all_coeffs()
            alpha = sp.simplify(-a2)
            if alpha.is_negative is True or (alpha.is_number and complex(alpha.evalf()).real <= 0):
                raise ValueError(f"Fourier transform of '{dep}' diverges as |t| -> oo.")
            is_valid_decay = (
                alpha.is_positive is True
                or (alpha.is_number and complex(alpha.evalf()).real > 0)
                or (not alpha.is_number and alpha.is_negative is not True and not alpha.has(sp.Abs))
            )
            if is_valid_decay:
                return coeff * sp.exp(a0) * sp.sqrt(sp.pi / alpha) * sp.exp((a1 - sp.I * w_sym) ** 2 / (4 * alpha))
        if poly_t is not None and poly_t.degree() == 1:
            a1, a0 = poly_t.all_coeffs()
            if a1.is_number and abs(complex(a1.evalf()).real) > 1e-12:
                raise ValueError(f"Fourier transform of '{dep}' diverges as t -> +/-oo.")
        # Double-sided exponential: exp(-a * Abs(t)) (converges ONLY for Re(a) > 0)
        if arg.has(sp.Abs(t_sym)):
            alpha = sp.simplify(-arg / sp.Abs(t_sym))
            if not alpha.has(t_sym):
                if alpha.is_negative is True or (alpha.is_number and complex(alpha.evalf()).real <= 0):
                    raise ValueError(f"Fourier transform of '{dep}' diverges (non-decaying exponential at infinity).")
                is_valid_decay = (
                    alpha.is_positive is True
                    or (alpha.is_number and complex(alpha.evalf()).real > 0)
                    or (not alpha.is_number and alpha.is_negative is not True and not alpha.has(sp.Abs))
                )
                if is_valid_decay:
                    return coeff * (2 * alpha) / (alpha**2 + w_sym**2)

    # Lorentzian / general positive-definite quadratic rational: (p1*t + p0) / (c2*t^2 + c1*t + c0)
    num_r, den_r = sp.fraction(sp.together(dep))
    if num_r.is_polynomial(t_sym) and den_r.is_polynomial(t_sym):
        p_num = sp.Poly(num_r, t_sym)
        p_den = sp.Poly(den_r, t_sym)
        if p_den.degree() == 2 and p_num.degree() <= 1:
            c2, c1, c0 = p_den.all_coeffs()
            if c2 != 0:
                t0_shift = sp.simplify(-c1 / (2 * c2))
                a_sq = sp.simplify(c0 / c2 - (c1**2) / (4 * c2**2))
                is_pos_asq = (
                    a_sq.is_positive is True
                    or (a_sq.is_number and complex(a_sq.evalf()).real > 0 and abs(complex(a_sq.evalf()).imag) < 1e-12)
                )
                if is_pos_asq:
                    a_root = sp.simplify(sp.sqrt(a_sq))
                    if p_num.degree() == 1:
                        p1_c, p0_c = p_num.all_coeffs()
                    else:
                        p1_c, p0_c = sp.Integer(0), num_r
                    const_part = sp.simplify(p1_c * t0_shift + p0_c)
                    bracket_ft = const_part * (sp.pi / a_root) - sp.I * sp.pi * p1_c * sp.sign(w_sym)
                    phase_ft = sp.exp(-sp.I * w_sym * t0_shift) if t0_shift != 0 else sp.Integer(1)
                    return sp.simplify(coeff * (phase_ft / c2) * sp.exp(-a_root * sp.Abs(w_sym)) * bracket_ft)

    # Causal exponential: exp(-a*t) * Heaviside(t) -> 1 / (a + I*w)
    if dep.has(sp.Heaviside(t_sym)):
        rest = sp.simplify(dep / sp.Heaviside(t_sym))
        if not rest.has(sp.Heaviside):
            s_tmp = sp.Symbol("_om_fourier_s")
            try:
                lt = sp.laplace_transform(rest, t_sym, s_tmp, noconds=True)
                if not lt.has(sp.LaplaceTransform):
                    return coeff * lt.subs(s_tmp, sp.I * w_sym)
            except Exception:
                pass

    return None


def _check_fourier_exponential_divergence(work: sp.Expr, t_sym: sp.Symbol) -> None:
    """Reject exponentially growing functions at +/-oo whose Fourier transform does not exist even as a distribution."""
    if work.has(sp.DiracDelta, sp.Heaviside):
        return
    if work.free_symbols - {t_sym}:
        return
    try:
        f_num = sp.lambdify(t_sym, work, "math")
        for sign_t in (1.0, -1.0):
            v10 = abs(complex(f_num(sign_t * 10.0)))
            v60 = abs(complex(f_num(sign_t * 60.0)))
            if math.isfinite(v10) and (not math.isfinite(v60) or v60 > 1e12 * max(1.0, v10)):
                raise ValueError("Fourier transform integral diverges (exponential growth at infinity).")
    except OverflowError as exc:
        raise ValueError("Fourier transform integral diverges (exponential growth at infinity).") from exc
    except ValueError:
        raise
    except Exception:
        pass


def fourier_transform(
    expr: Any,
    t_var: str = "t",
    w_var: str = "w",
) -> sp.Expr:
    """Compute the angular-frequency Fourier transform `F{f(t)}(w) = int_{-oo}^{oo} f(t) exp(-i w t) dt`."""
    t_name = str(t_var or "t").strip()
    w_name = str(w_var or "w").strip()
    t_sym = sp.Symbol(t_name, real=True)
    w_sym = sp.Symbol(w_name, real=True)

    if isinstance(expr, sp.Basic):
        parsed = expr.subs({sp.Symbol(t_name): t_sym, sp.Symbol(w_name): w_sym})
    else:
        extra = _make_sym_locals((t_name, w_name))
        extra[t_name] = t_sym
        extra[w_name] = w_sym
        parsed = _sym_parse(expr, extra_locals=extra)

    work, repl = _with_real_params(parsed, (t_sym, w_sym))
    _check_fourier_exponential_divergence(work, t_sym)

    # Try linearity over Add with fast exact rules
    terms = sp.Add.make_args(sp.expand(work))
    fast_parts: list[sp.Expr] = []
    all_fast = True
    for term in terms:
        ft = _fourier_single_term(term, t_sym, w_sym)
        if ft is None:
            all_fast = False
            break
        fast_parts.append(ft)

    if all_fast and fast_parts:
        res = sp.simplify(sp.Add(*fast_parts))
    else:
        # SymPy uses F_sympy(k) = int f(t) exp(-2*pi*I*k*t) dt -> substitute k = w / (2*pi)
        k_sym = sp.Symbol("_om_fk", real=True)
        res_ft = sp.fourier_transform(work, t_sym, k_sym, noconds=True)
        if not res_ft.has(sp.FourierTransform):
            res = sp.simplify(res_ft.subs(k_sym, w_sym / (2 * sp.pi)))
        else:
            # Direct integral fallback
            res = sp.integrate(work * sp.exp(-sp.I * w_sym * t_sym), (t_sym, -sp.oo, sp.oo))
            if isinstance(res, sp.Piecewise):
                res = res.args[0][0]
            res = sp.simplify(res)

        # Enforce parity consistency for even (`f(-t) == f(t)`) and odd (`f(-t) == -f(t)`) functions:
        # SymPy's `fourier_transform` occasionally returns the `w > 0` branch missing `Abs(w)` / `sign(w)`.
        try:
            if res.has(w_sym):
                is_even_t = sp.simplify(work.subs(t_sym, -t_sym) - work) == 0
                if is_even_t:
                    if sp.simplify(res.subs(w_sym, -w_sym) - res) != 0:
                        w_pos = sp.Symbol("_om_wpos", positive=True)
                        res_even = sp.simplify(res.subs(w_sym, w_pos)).subs(w_pos, sp.Abs(w_sym))
                        if sp.simplify(res_even.subs(w_sym, -w_sym) - res_even) == 0:
                            res = res_even
                else:
                    is_odd_t = sp.simplify(work.subs(t_sym, -t_sym) + work) == 0
                    if is_odd_t and sp.simplify(res.subs(w_sym, -w_sym) + res) != 0:
                        w_pos = sp.Symbol("_om_wpos", positive=True)
                        res_odd = sp.sign(w_sym) * sp.simplify(res.subs(w_sym, w_pos)).subs(w_pos, sp.Abs(w_sym))
                        if sp.simplify(res_odd.subs(w_sym, -w_sym) + res_odd) == 0:
                            res = res_odd
        except Exception:
            pass

    res = _restore_symbols(res, repl, {t_sym: sp.Symbol(t_name), w_sym: sp.Symbol(w_name)})
    return sp.simplify(res)


def _inv_fourier_single_term(term: sp.Expr, w_sym: sp.Symbol, t_sym: sp.Symbol) -> sp.Expr | None:
    """Fast exact rules for canonical engineering inverse Fourier transform pairs."""
    coeff, dep = term.as_independent(w_sym, as_Add=False)
    if dep == 1:
        return coeff * sp.DiracDelta(t_sym)

    # DiracDelta(w - w0) -> exp(I*w0*t) / (2*pi)
    if isinstance(dep, sp.DiracDelta) and len(dep.args) == 1:
        arg = sp.expand(dep.args[0])
        a_c = sp.simplify(sp.diff(arg, w_sym))
        if a_c != 0 and not a_c.has(w_sym):
            w0 = sp.simplify(-arg.subs(w_sym, 0) / a_c)
            return coeff * sp.exp(sp.I * w0 * t_sym) / (2 * sp.pi * sp.Abs(a_c))

    # exp(-I*w*t0) -> DiracDelta(t - t0)
    if isinstance(dep, sp.exp):
        arg = sp.expand(dep.args[0])
        poly_w = sp.Poly(arg, w_sym) if arg.is_polynomial(w_sym) else None
        if poly_w is not None and poly_w.degree() == 1:
            a1, a0 = poly_w.all_coeffs()
            t0 = sp.simplify(-a1 / sp.I)
            if not t0.has(sp.I):
                return coeff * sp.exp(a0) * sp.DiracDelta(t_sym - t0)
        if poly_w is not None and poly_w.degree() == 2:
            a2, a1, a0 = poly_w.all_coeffs()
            alpha = sp.simplify(-a2)
            if alpha.is_positive is True or (alpha.is_number and complex(alpha.evalf()).real > 0):
                return (
                    coeff
                    * sp.exp(a0)
                    * sp.exp((a1 + sp.I * t_sym) ** 2 / (4 * alpha))
                    / (2 * sp.sqrt(sp.pi * alpha))
                )

    # Rational in w: 1/(a + I*w) -> exp(-a*t)*Heaviside(t); 1/(a^2 + w^2) -> exp(-a*|t|)/(2*a)
    num, den = sp.fraction(sp.together(dep))
    if num.is_polynomial(w_sym) and den.is_polynomial(w_sym):
        p_num = sp.Poly(num, w_sym)
        p_den = sp.Poly(den, w_sym)
        if p_num.degree() == 0 and p_den.degree() == 1:
            c1, c0 = p_den.all_coeffs()
            # num / (c1*w + c0) = (num / (c1/I)) / (I*w + I*c0/c1)
            a_val = sp.simplify(sp.I * c0 / c1)
            scale = sp.simplify(num * sp.I / c1)
            if a_val.is_positive is True or (a_val.is_number and complex(a_val.evalf()).real > 0) or (not a_val.is_number and a_val.is_negative is not True and not a_val.has(sp.Abs)):
                return coeff * scale * sp.exp(-a_val * t_sym) * sp.Heaviside(t_sym)
            if a_val.is_negative is True or (a_val.is_number and complex(a_val.evalf()).real < 0):
                return -coeff * scale * sp.exp(-a_val * t_sym) * sp.Heaviside(-t_sym)
        if p_num.degree() == 0 and p_den.degree() == 2:
            c2, c1, c0 = p_den.all_coeffs()
            if sp.simplify(c1) == 0:
                a2 = sp.simplify(c0 / c2)
                a_root = sp.simplify(sp.sqrt(a2))
                if a_root.is_positive is True or (a_root.is_number and complex(a_root.evalf()).real > 0) or (not a_root.is_number and a_root.is_negative is not True):
                    # Normalize sqrt(a^2) to a when a is a free decay parameter (not under Abs)
                    if isinstance(a2, sp.Pow) and a2.exp == 2 and isinstance(a2.base, sp.Symbol) and not a2.base.is_negative:
                        a_root = a2.base
                    return coeff * (num / c2) * sp.exp(-a_root * sp.Abs(t_sym)) / (2 * a_root)

    return None


def inv_fourier_transform(
    expr: Any,
    w_var: str = "w",
    t_var: str = "t",
) -> sp.Expr:
    """Compute the inverse angular-frequency Fourier transform `1/(2*pi) int F(w) exp(i w t) dw`."""
    w_name = str(w_var or "w").strip()
    t_name = str(t_var or "t").strip()
    w_sym = sp.Symbol(w_name, real=True)
    t_sym = sp.Symbol(t_name, real=True)

    if isinstance(expr, sp.Basic):
        parsed = expr.subs({sp.Symbol(w_name): w_sym, sp.Symbol(t_name): t_sym})
    else:
        extra = _make_sym_locals((w_name, t_name))
        extra[w_name] = w_sym
        extra[t_name] = t_sym
        parsed = _sym_parse(expr, extra_locals=extra)

    work, repl = _with_real_params(parsed, (w_sym, t_sym))

    terms = sp.Add.make_args(work)
    fast_parts: list[sp.Expr] = []
    all_fast = True
    for term in terms:
        ift = _inv_fourier_single_term(term, w_sym, t_sym)
        if ift is None:
            all_fast = False
            break
        fast_parts.append(ift)

    if all_fast and fast_parts:
        res = sp.simplify(sp.Add(*fast_parts))
    else:
        k_sym = sp.Symbol("_om_fk", real=True)
        work_k = work.subs(w_sym, 2 * sp.pi * k_sym)
        res_ift = sp.inverse_fourier_transform(work_k, k_sym, t_sym, noconds=True)
        if not res_ift.has(sp.InverseFourierTransform):
            res = sp.simplify(res_ift)
        else:
            res = sp.integrate(work * sp.exp(sp.I * w_sym * t_sym), (w_sym, -sp.oo, sp.oo)) / (2 * sp.pi)
            if isinstance(res, sp.Piecewise):
                res = res.args[0][0]
            res = sp.simplify(res)

    res = _restore_symbols(res, repl, {w_sym: sp.Symbol(w_name), t_sym: sp.Symbol(t_name)})
    return sp.simplify(res)


# --- 3. Unilateral Z-Transform & Inverse Z-Transform ---


def _z_transform_single_term(term: sp.Expr, n_sym: sp.Symbol, z_sym: sp.Symbol) -> sp.Expr | None:
    """Exact rules for canonical unilateral Z-transform pairs `sum_{n=0..oo} x[n] z^(-n)`."""
    coeff, dep = term.as_independent(n_sym, as_Add=False)
    if dep == 1:
        return coeff * z_sym / (z_sym - 1)

    # KroneckerDelta(n, k) or KroneckerDelta(n - k, 0)
    if isinstance(dep, sp.KroneckerDelta):
        a0, a1 = dep.args
        diff_arg = sp.expand(a0 - a1)
        if diff_arg.is_polynomial(n_sym) and sp.Poly(diff_arg, n_sym).degree() == 1:
            c1, c0 = sp.Poly(diff_arg, n_sym).all_coeffs()
            k_val = sp.simplify(-c0 / c1)
            return coeff * z_sym ** (-k_val)

    # Direct exponential / power: a^n, exp(c*n)
    # Check general form: n^p * base^n
    p_pow = sp.Integer(0)
    base_val = sp.Integer(1)
    trig_part: sp.Expr | None = None
    factors = sp.Mul.make_args(dep)
    handled = True
    for fac in factors:
        if fac == n_sym:
            p_pow += 1
        elif isinstance(fac, sp.Pow) and fac.base == n_sym and fac.exp.is_integer and int(fac.exp) >= 1:
            p_pow += int(fac.exp)
        elif isinstance(fac, sp.Pow) and not fac.base.has(n_sym) and fac.exp == n_sym:
            base_val *= fac.base
        elif isinstance(fac, sp.Pow) and not fac.base.has(n_sym) and fac.exp.is_polynomial(n_sym) and sp.Poly(fac.exp, n_sym).degree() == 1:
            c1, c0 = sp.Poly(fac.exp, n_sym).all_coeffs()
            coeff *= fac.base**c0
            base_val *= fac.base**c1
        elif isinstance(fac, sp.exp) and fac.args[0].is_polynomial(n_sym) and sp.Poly(fac.args[0], n_sym).degree() == 1:
            c1, c0 = sp.Poly(fac.args[0], n_sym).all_coeffs()
            coeff *= sp.exp(c0)
            base_val *= sp.exp(c1)
        elif isinstance(fac, (sp.sin, sp.cos)) and trig_part is None:
            arg = fac.args[0]
            if arg.is_polynomial(n_sym) and sp.Poly(arg, n_sym).degree() == 1:
                trig_part = fac
            else:
                handled = False
                break
        elif isinstance(fac, sp.Pow) and fac.exp == -1 and isinstance(fac.base, sp.factorial) and fac.base.args[0] == n_sym:
            # 1 / n!
            if len(factors) == 1:
                return coeff * sp.exp(1 / z_sym)
            handled = False
            break
        else:
            handled = False
            break

    if handled:
        if trig_part is None:
            # Z{base^n} = z / (z - base), and Z{n^p * x[n]} = (-z * d/dz)^p Z{x[n]}
            cur = z_sym / (z_sym - base_val)
            for _ in range(int(p_pow)):
                cur = sp.simplify(-z_sym * sp.diff(cur, z_sym))
            return coeff * cur
        else:
            # sin(w*n + phi) or cos(w*n + phi) multiplied by base^n * n^p
            arg = trig_part.args[0]
            w_c, phi_c = sp.Poly(arg, n_sym).all_coeffs()
            if isinstance(trig_part, sp.sin):
                if phi_c == 0:
                    cur = (base_val * z_sym * sp.sin(w_c)) / (z_sym**2 - 2 * base_val * z_sym * sp.cos(w_c) + base_val**2)
                else:
                    cur = (
                        z_sym * (z_sym * sp.sin(phi_c) + base_val * sp.sin(w_c - phi_c))
                        / (z_sym**2 - 2 * base_val * z_sym * sp.cos(w_c) + base_val**2)
                    )
            else:
                if phi_c == 0:
                    cur = (z_sym * (z_sym - base_val * sp.cos(w_c))) / (
                        z_sym**2 - 2 * base_val * z_sym * sp.cos(w_c) + base_val**2
                    )
                else:
                    cur = (
                        z_sym * (z_sym * sp.cos(phi_c) - base_val * sp.cos(w_c - phi_c))
                        / (z_sym**2 - 2 * base_val * z_sym * sp.cos(w_c) + base_val**2)
                    )
            for _ in range(int(p_pow)):
                cur = sp.simplify(-z_sym * sp.diff(cur, z_sym))
            return coeff * cur

    return None


def z_transform(
    expr: Any,
    n_var: str = "n",
    z_var: str = "z",
) -> sp.Expr:
    """Compute the unilateral symbolic Z-transform `Z{x[n]}(z) = sum_{n=0}^{oo} x[n] z^(-n)`."""
    n_name = str(n_var or "n").strip()
    z_name = str(z_var or "z").strip()
    n_sym = sp.Symbol(n_name, integer=True, nonnegative=True)
    z_sym = sp.Symbol(z_name)

    if isinstance(expr, sp.Basic):
        parsed = expr.subs({sp.Symbol(n_name): n_sym, sp.Symbol(z_name): z_sym})
    else:
        extra = _make_sym_locals((n_name, z_name))
        extra[n_name] = n_sym
        extra[z_name] = z_sym
        parsed = _sym_parse(expr, extra_locals=extra)

    work, repl = _with_real_params(parsed, (n_sym, z_sym))

    terms = sp.Add.make_args(sp.expand(work))
    parts: list[sp.Expr] = []
    all_fast = True
    for term in terms:
        zt = _z_transform_single_term(term, n_sym, z_sym)
        if zt is None:
            all_fast = False
            break
        parts.append(zt)

    if all_fast and parts:
        res = sp.simplify(sp.Add(*parts))
    else:
        # Symbolic summation fallback
        s_res = sp.summation(work * z_sym ** (-n_sym), (n_sym, 0, sp.oo))
        if isinstance(s_res, sp.Piecewise):
            s_res = s_res.args[0][0]
        res = sp.simplify(s_res)

    res = _restore_symbols(res, repl, {n_sym: sp.Symbol(n_name), z_sym: sp.Symbol(z_name)})
    return sp.simplify(res)


def _inv_z_partial_term(term: sp.Expr, z_sym: sp.Symbol, n_sym: sp.Symbol) -> sp.Expr | None:
    """Invert a single partial-fraction term of `X(z) / z` (after multiplying back by `z`)."""
    # `term` is a summand of `X(z) / z`, so the corresponding X(z) term is `term * z`.
    full_term = sp.cancel(term * z_sym)
    # Pure power of z: c * z^(-k) -> c * KroneckerDelta(n, k)
    coeff, dep = full_term.as_independent(z_sym, as_Add=False)
    if dep == 1:
        return coeff * sp.KroneckerDelta(n_sym, 0)
    if isinstance(dep, sp.Pow) and dep.base == z_sym and dep.exp.is_integer and int(dep.exp) <= 0:
        return coeff * sp.KroneckerDelta(n_sym, -int(dep.exp))

    num, den = sp.fraction(sp.together(term))
    if not (num.is_polynomial(z_sym) and den.is_polynomial(z_sym)):
        return None
    p_num = sp.Poly(num, z_sym)
    p_den = sp.Poly(den, z_sym)

    # Check denominator of form c * (z - a)^m
    if p_den.degree() == 1 and p_num.degree() == 0:
        c1, c0 = p_den.all_coeffs()
        pole = sp.simplify(-c0 / c1)
        scale = sp.simplify(num / c1)
        if pole == 0:
            return scale * sp.KroneckerDelta(n_sym, 0)
        return scale * pole**n_sym

    # Check repeated linear pole: (z - a)^m
    if isinstance(den, sp.Pow) and den.exp.is_integer and int(den.exp) >= 2:
        base_d = den.base
        m_ord = int(den.exp)
        if base_d.is_polynomial(z_sym) and sp.Poly(base_d, z_sym).degree() == 1 and p_num.degree() == 0:
            c1, c0 = sp.Poly(base_d, z_sym).all_coeffs()
            pole = sp.simplify(-c0 / c1)
            scale = sp.simplify(num / (c1**m_ord))
            if pole == 0:
                return scale * sp.KroneckerDelta(n_sym, m_ord - 1)
            # Z^-1{ z / (z - a)^m } = C(n, m-1) * a^(n - m + 1)
            if m_ord == 2:
                return scale * n_sym * pole ** (n_sym - 1)
            return scale * sp.binomial(n_sym, m_ord - 1) * pole ** (n_sym - m_ord + 1)

    # Quadratic denominator: (A*z + B) / (c2*z^2 + c1*z + c0)
    if p_den.degree() == 2 and p_num.degree() <= 1:
        c2, c1, c0 = p_den.all_coeffs()
        # Normalize c2 = 1: z^2 - 2*r*cos(w)*z + r^2
        b1 = sp.simplify(c1 / c2)
        b0 = sp.simplify(c0 / c2)
        a_num = sp.simplify(p_num.nth(1) / c2)
        b_num = sp.simplify(p_num.nth(0) / c2)
        disc = sp.simplify(b1**2 - 4 * b0)
        # Try closed-form r & theta when b0 > 0 and disc < 0 (or symbolic trig)
        # Special symbolic form: z^2 - 2*a*cos(w)*z + a^2
        r_val = sp.simplify(sp.sqrt(b0))
        cos_w = sp.simplify(-b1 / (2 * r_val))
        # Recognise direct cos(w) symbolically
        if isinstance(cos_w, sp.cos) and len(cos_w.args) == 1:
            w_ang = cos_w.args[0]
            sin_w = sp.sin(w_ang)
            # X(z) = z * (a_num*z + b_num) / (z^2 - 2*r*cos(w)*z + r^2)
            # = a_num * z*(z - r*cos(w))/D + ((b_num + a_num*r*cos(w)) / (r*sin(w))) * r*z*sin(w)/D
            c_cos = a_num
            c_sin = sp.simplify((b_num + a_num * r_val * cos_w) / (r_val * sin_w))
            return sp.simplify(r_val**n_sym * (c_cos * sp.cos(w_ang * n_sym) + c_sin * sp.sin(w_ang * n_sym)))
        # General quadratic via complex roots
        roots = sp.solve(z_sym**2 + b1 * z_sym + b0, z_sym)
        if len(roots) == 2 and roots[0] != roots[1]:
            p1, p2 = roots[0], roots[1]
            # Residue of z^n * (a_num*z + b_num) / ((z - p1)*(z - p2))
            r1 = sp.simplify((a_num * p1 + b_num) / (p1 - p2))
            r2 = sp.simplify((a_num * p2 + b_num) / (p2 - p1))
            expr_out = r1 * p1**n_sym + r2 * p2**n_sym
            return sp.simplify(sp.rewrite(expr_out, sp.cos) if expr_out.has(sp.I) else expr_out)

    return None


def inv_z_transform(
    expr: Any,
    z_var: str = "z",
    n_var: str = "n",
) -> sp.Expr:
    """Compute the inverse unilateral Z-transform `Z^-1{X(z)}(n)` for `n >= 0`."""
    z_name = str(z_var or "z").strip()
    n_name = str(n_var or "n").strip()
    z_sym = sp.Symbol(z_name)
    n_sym = sp.Symbol(n_name, integer=True, nonnegative=True)

    if isinstance(expr, sp.Basic):
        parsed = expr.subs({sp.Symbol(z_name): z_sym, sp.Symbol(n_name): n_sym})
    else:
        extra = _make_sym_locals((z_name, n_name))
        extra[z_name] = z_sym
        extra[n_name] = n_sym
        parsed = _sym_parse(expr, extra_locals=extra)

    work, repl = _with_real_params(parsed, (z_sym, n_sym))

    # Special case: exp(a / z) -> a^n / n!
    if isinstance(work, sp.exp):
        arg_e = sp.simplify(work.args[0] * z_sym)
        if not arg_e.has(z_sym):
            res = arg_e**n_sym / sp.factorial(n_sym)
            res = _restore_symbols(res, repl, {z_sym: sp.Symbol(z_name), n_sym: sp.Symbol(n_name)})
            return sp.simplify(res)

    # Standard partial-fraction inversion of X(z) / z
    xz_over_z = sp.together(work / z_sym)
    try:
        decomposed = sp.apart(xz_over_z, z_sym)
    except Exception:
        decomposed = xz_over_z

    terms = sp.Add.make_args(decomposed)
    inv_parts: list[sp.Expr] = []
    all_ok = True
    for term in terms:
        piece = _inv_z_partial_term(term, z_sym, n_sym)
        if piece is None:
            all_ok = False
            break
        inv_parts.append(piece)

    if all_ok and inv_parts:
        res = sp.simplify(sp.Add(*inv_parts))
    else:
        # Residue theorem fallback: sum_{poles} Res(X(z) * z^(n-1), z = pole)
        _, den = sp.fraction(sp.together(work))
        poles = sp.solve(den, z_sym)
        integrand = work * z_sym ** (n_sym - 1)
        res_sum = sp.Integer(0)
        for p in poles:
            res_sum += sp.residue(integrand, z_sym, p)
        res = sp.simplify(res_sum)

    res = _restore_symbols(res, repl, {z_sym: sp.Symbol(z_name), n_sym: sp.Symbol(n_name)})
    return sp.simplify(res)


# --- 4. Partial Fractions, Rewrite & Symbolic Algebraic Solver ---


def partial_fractions(expr: Any, var: str = "s") -> sp.Expr:
    """Compute the partial fraction decomposition of a rational expression with respect to `var`."""
    v_name = str(var or "s").strip()
    v_sym = sp.Symbol(v_name)
    if isinstance(expr, sp.Basic):
        parsed = expr.subs(sp.Symbol(v_name), v_sym)
    else:
        extra = _make_sym_locals((v_name,))
        extra[v_name] = v_sym
        parsed = _sym_parse(expr, extra_locals=extra)
    if isinstance(parsed, sp.MatrixBase):
        return parsed.applyfunc(lambda el: sp.apart(el, v_sym))
    return sp.apart(parsed, v_sym)


def rewrite_symbolic(expr: Any, target: str = "exp") -> sp.Expr:
    """Rewrite a symbolic expression in terms of `exp`, `sin`, `cos`, `tan`, `ln`/`log`, `sinh`, `cosh`, or `sincos`."""
    tgt = str(target or "exp").strip().lower()
    if isinstance(expr, sp.Basic):
        parsed = expr
    else:
        parsed = _sym_parse(expr, extra_locals=_make_sym_locals(()))

    def _apply_one(e: sp.Expr) -> sp.Expr:
        if tgt == "exp":
            return e.rewrite(sp.exp)
        if tgt == "sin":
            return e.rewrite(sp.sin)
        if tgt == "cos":
            return e.rewrite(sp.cos)
        if tgt == "tan":
            return e.rewrite(sp.tan)
        if tgt in ("ln", "log"):
            return e.rewrite(sp.log)
        if tgt == "sinh":
            return e.rewrite(sp.sinh)
        if tgt == "cosh":
            return e.rewrite(sp.cosh)
        if tgt in ("sincos", "trig"):
            return sp.expand_complex(e.rewrite(sp.cos))
        raise ValueError(f"Unsupported rewrite target: '{target}'. Use exp, sin, cos, tan, ln, sinh, cosh, or sincos.")

    if isinstance(parsed, sp.MatrixBase):
        return parsed.applyfunc(_apply_one)
    return _apply_one(parsed)


def solve_symbolic(expr: Any, var: str = "x") -> list[sp.Expr]:
    """Symbolically solve an algebraic equation or expression `expr = 0` for `var`."""
    v_name = str(var or "x").strip()
    v_sym = sp.Symbol(v_name)
    extra = _make_sym_locals((v_name,))
    extra[v_name] = v_sym

    if isinstance(expr, sp.Equality):
        eq_obj: sp.Basic = expr
    else:
        s = str(expr).strip()
        if "==" in s:
            lhs_s, rhs_s = s.split("==", 1)
            eq_obj = sp.Eq(_sym_parse(lhs_s, extra_locals=extra), _sym_parse(rhs_s, extra_locals=extra))
        elif "=" in s and ":=" not in s and "<=" not in s and ">=" not in s:
            lhs_s, rhs_s = s.split("=", 1)
            eq_obj = sp.Eq(_sym_parse(lhs_s, extra_locals=extra), _sym_parse(rhs_s, extra_locals=extra))
        else:
            eq_obj = _sym_parse(s, extra_locals=extra)

    sols = sp.solve(eq_obj, v_sym)
    return [sp.simplify(item) for item in sols]


# --- 5. Symbolic Matrix Algebra with Parameters & Physical Units ---


def sym_det(mat: Any) -> sp.Expr:
    """Compute the symbolic determinant of a matrix with parameters and/or Pint physical units."""
    m = _to_sympy_matrix(mat)
    if m.rows != m.cols:
        raise ValueError(f"sym_det requires a square matrix, got {m.rows}x{m.cols}.")
    return sp.simplify(m.det())


def sym_inv(mat: Any) -> sp.ImmutableDenseMatrix:
    """Compute the symbolic inverse of a square matrix with parameters and/or Pint physical units."""
    m = _to_sympy_matrix(mat)
    if m.rows != m.cols:
        raise ValueError(f"sym_inv requires a square matrix, got {m.rows}x{m.cols}.")
    inv_m = m.inv()
    return sp.ImmutableDenseMatrix(inv_m.applyfunc(sp.simplify))


def sym_eigenvals(mat: Any) -> sp.ImmutableDenseMatrix:
    """Compute the symbolic eigenvalues (as a column vector repeated by algebraic multiplicity) with parameters/units."""
    m = _to_sympy_matrix(mat)
    if m.rows != m.cols:
        raise ValueError(f"sym_eigenvals requires a square matrix, got {m.rows}x{m.cols}.")
    ev_dict = m.eigenvals()
    vals: list[sp.Expr] = []
    for ev, mult in ev_dict.items():
        ev_s = sp.simplify(ev)
        for _ in range(int(mult)):
            vals.append(ev_s)
    return sp.ImmutableDenseMatrix([[v] for v in vals])


def make_symbolic_transforms_builtins() -> dict[str, Any]:
    """Return symbolic Laplace, Fourier, Z-transform, rewrite, and symbolic matrix built-in functions."""
    return {
        "laplace_transform": laplace_transform,
        "inv_laplace_transform": inv_laplace_transform,
        "fourier_transform": fourier_transform,
        "inv_fourier_transform": inv_fourier_transform,
        "z_transform": z_transform,
        "inv_z_transform": inv_z_transform,
        "partial_fractions": partial_fractions,
        "rewrite_symbolic": rewrite_symbolic,
        "solve_symbolic": solve_symbolic,
        "sym_det": sym_det,
        "sym_inv": sym_inv,
        "sym_eigenvals": sym_eigenvals,
    }

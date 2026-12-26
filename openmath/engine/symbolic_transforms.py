"""Symbolic Laplace Transforms, Partial Fractions, and Closed-Form Algebraic Equation Solver.

Built strictly on SymPy (BSD-3) with zero GPL dependencies.

Functions:
- `laplace_transform(expr, t_var="t", s_var="s")` — unilateral Laplace transform `L{f(t)}(s)`
- `inv_laplace_transform(expr, s_var="s", t_var="t")` — inverse Laplace transform `L^-1{F(s)}(t)`
- `partial_fractions(expr, var="s")` — partial fraction decomposition (`sympy.apart`)
- `solve_symbolic(expr, var="x")` — closed-form symbolic solutions (`sympy.solve`)
"""

from __future__ import annotations

from typing import Any

import sympy as sp

from openmath.engine.symbolic_advanced import _sym_parse


def _make_sym_locals(names: tuple[str, ...]) -> dict[str, Any]:
    loc: dict[str, Any] = {
        "Heaviside": sp.Heaviside,
        "DiracDelta": sp.DiracDelta,
        "u": sp.Heaviside,
        "delta": sp.DiracDelta,
        "I": sp.I,
        "j": sp.I,
    }
    for nm in names:
        clean = str(nm).strip()
        if clean:
            loc[clean] = sp.Symbol(clean, real=True, positive=True) if clean in ("t", "a", "w", "omega", "tau", "k") else sp.Symbol(clean)
    return loc


def laplace_transform(
    expr: Any,
    t_var: str = "t",
    s_var: str = "s",
) -> sp.Expr:
    """Compute the unilateral symbolic Laplace transform `L{expr(t_var)}(s_var)`.

    Examples:
    - `laplace_transform("exp(-a*t)", "t", "s")` -> `1 / (a + s)`
    - `laplace_transform("sin(w*t)", "t", "s")` -> `w / (s**2 + w**2)`
    - `laplace_transform("t^2", "t", "s")` -> `2 / s**3`
    """
    t_name = str(t_var or "t").strip()
    s_name = str(s_var or "s").strip()
    t_sym = sp.Symbol(t_name, real=True, positive=True)
    s_sym = sp.Symbol(s_name)

    extra = _make_sym_locals((t_name, s_name))
    extra[t_name] = t_sym
    extra[s_name] = s_sym
    # Parse with positive real assumptions for common engineering parameters
    parsed = _sym_parse(expr, extra_locals=extra)
    # Attach positive real assumptions to free parameters (other than t, s) to avoid Piecewise convergence guards
    repl: dict[sp.Symbol, sp.Symbol] = {}
    for fs in parsed.free_symbols:
        if fs not in (t_sym, s_sym) and fs.is_positive is None:
            repl[fs] = sp.Symbol(str(fs), real=True, positive=True)
    work = parsed.subs(repl) if repl else parsed

    res = sp.laplace_transform(work, t_sym, s_sym, noconds=True)
    back = {v: sp.Symbol(str(k)) for k, v in repl.items()}
    back[t_sym] = sp.Symbol(t_name)
    res = res.subs(back)
    return sp.simplify(res)


def inv_laplace_transform(
    expr: Any,
    s_var: str = "s",
    t_var: str = "t",
) -> sp.Expr:
    """Compute the inverse Laplace transform `L^-1{expr(s_var)}(t_var)` for `t >= 0`.

    Examples:
    - `inv_laplace_transform("1 / (s + a)", "s", "t")` -> `exp(-a*t)`
    - `inv_laplace_transform("w / (s^2 + w^2)", "s", "t")` -> `sin(w*t)`
    - `inv_laplace_transform("1 / (s * (s + 2))", "s", "t")` -> `1/2 - exp(-2*t)/2`
    """
    s_name = str(s_var or "s").strip()
    t_name = str(t_var or "t").strip()
    s_sym = sp.Symbol(s_name)
    t_sym = sp.Symbol(t_name, real=True, positive=True)

    extra = _make_sym_locals((s_name, t_name))
    extra[s_name] = s_sym
    extra[t_name] = t_sym
    parsed = _sym_parse(expr, extra_locals=extra)

    repl: dict[sp.Symbol, sp.Symbol] = {}
    for fs in parsed.free_symbols:
        if fs not in (s_sym, t_sym) and fs.is_positive is None:
            repl[fs] = sp.Symbol(str(fs), real=True, positive=True)
    work = parsed.subs(repl) if repl else parsed

    res = sp.inverse_laplace_transform(work, s_sym, t_sym)
    # Since t > 0 for unilateral inverse Laplace, Heaviside(t) simplifies to 1
    res = res.subs(sp.Heaviside(t_sym), sp.Integer(1))
    back = {v: sp.Symbol(str(k)) for k, v in repl.items()}
    back[t_sym] = sp.Symbol(t_name)
    res = res.subs(back)
    return sp.simplify(res)


def partial_fractions(expr: Any, var: str = "s") -> sp.Expr:
    """Compute the partial fraction decomposition of a rational expression with respect to `var`."""
    v_name = str(var or "s").strip()
    v_sym = sp.Symbol(v_name)
    extra = _make_sym_locals((v_name,))
    extra[v_name] = v_sym
    parsed = _sym_parse(expr, extra_locals=extra)
    return sp.apart(parsed, v_sym)


def solve_symbolic(expr: Any, var: str = "x") -> list[sp.Expr]:
    """Symbolically solve an algebraic equation or expression `expr = 0` for `var`.

    Accepts equations (`"x^2 - 5*x + 6 = 0"`, `"a*x + b == 0"`) or expressions (`"x^2 - 9"`).
    Returns a list of closed-form SymPy solutions.
    """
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


def make_symbolic_transforms_builtins() -> dict[str, Any]:
    """Return symbolic Laplace/algebra built-in functions for OpenMath worksheets."""
    return {
        "laplace_transform": laplace_transform,
        "inv_laplace_transform": inv_laplace_transform,
        "partial_fractions": partial_fractions,
        "solve_symbolic": solve_symbolic,
    }

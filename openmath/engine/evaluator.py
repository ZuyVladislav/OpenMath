"""Reactive top-to-bottom, left-to-right engineering calculation engine.

Supports:
- Physical dimensions and automatic conversion via Pint (SI + Russian GOST units)
- Symbolic algebra, differentiation, integration, and solving via SymPy (`->` operator)
- Matrices & vectors via NumPy / SymPy
- Numerical integration (SciPy quad), differentiation, summation, and interpolation
- Handcalcs-style step-by-step numeric substitution in LaTeX
- Solve blocks (`Given / Find / Minimize`) and Mathcad/Python program blocks
"""

from __future__ import annotations

import ast
import copy
import math
import re
import unicodedata
from typing import Any

import numpy as np
import pint
import sympy as sp
from scipy import integrate as sp_integrate
from scipy import interpolate as sp_interp

from openmath.engine.builtins_mathcad import make_mathcad_builtins
from openmath.engine.latex_parser import expr_to_latex, identifier_to_latex, latex_to_expr
from openmath.engine.plotting import evaluate_plot_region
from openmath.engine.program import execute_program_block
from openmath.engine.solver import execute_solve_block
from openmath.models import EvalResult, Region, Worksheet
from openmath.units import (
    KNOWN_UNIT_SYMBOLS,
    UNIT_ALIASES,
    format_unit_short,
    get_ureg,
    make_quantity,
    parse_unit,
    simplify_quantity,
    unit_to_latex,
)

# Builtin mathematical & engineering constants
_CONSTANTS = {
    "pi": math.pi,
    "π": math.pi,
    "e": math.e,
    "g_0": lambda: get_ureg().Quantity(9.80665, "m / s**2"),
    "g_n": lambda: get_ureg().Quantity(9.80665, "m / s**2"),
}


def _strip_if_dimensionless(val: Any) -> Any:
    if isinstance(val, pint.Quantity) and val.dimensionless:
        return val.to(get_ureg().dimensionless).magnitude
    return val


def _math_unary(fn, x):
    if isinstance(x, pint.Quantity):
        if fn in (math.sin, math.cos, math.tan):
            return float(fn(float(x.to("rad").magnitude)))
        if x.dimensionless:
            return float(fn(float(x.to(get_ureg().dimensionless).magnitude)))
        raise pint.DimensionalityError(x.units, "dimensionless")
    if isinstance(x, np.ndarray):
        return getattr(np, fn.__name__)(x)
    return float(fn(float(x)))


def _sqrt_fn(x):
    if isinstance(x, pint.Quantity):
        return x ** 0.5
    if isinstance(x, np.ndarray):
        return np.sqrt(x)
    return math.sqrt(float(x))


def _abs_fn(x):
    if isinstance(x, pint.Quantity):
        return abs(x)
    if isinstance(x, np.ndarray):
        return np.abs(x)
    return abs(x)


def _matrix_fn(*args):
    """Supports both matrix([[...]]) and Mathcad 3-arg constructor matrix(rows, cols, f)."""
    if len(args) == 3 and callable(args[2]):
        r_cnt = int(round(float(_strip_if_dimensionless(args[0]))))
        c_cnt = int(round(float(_strip_if_dimensionless(args[1]))))
        fn = args[2]
        rows = [[float(_strip_if_dimensionless(fn(r, c))) for c in range(c_cnt)] for r in range(r_cnt)]
        return np.array(rows, dtype=float)
    data = args[0]
    try:
        return np.array(data, dtype=float)
    except (ValueError, TypeError):
        return np.array(data, dtype=object)


def _mc_ln(x):
    if isinstance(x, pint.Quantity):
        if not x.dimensionless:
            raise pint.DimensionalityError(x.units, "dimensionless")
        x = float(x.to(get_ureg().dimensionless).magnitude)
    if isinstance(x, (int, float)) and x < 0:
        import cmath
        return cmath.log(x)
    return _math_unary(math.log, x)


def _mc_min(*args):
    if len(args) == 1:
        a = args[0]
        if isinstance(a, pint.Quantity):
            return get_ureg().Quantity(float(np.min(a.magnitude)), a.units)
        return float(np.min(np.asarray(a, dtype=float)))
    return min(args)


def _mc_max(*args):
    if len(args) == 1:
        a = args[0]
        if isinstance(a, pint.Quantity):
            return get_ureg().Quantity(float(np.max(a.magnitude)), a.units)
        return float(np.max(np.asarray(a, dtype=float)))
    return max(args)


def _mc_log(x, base=None):
    xv = float(_strip_if_dimensionless(x))
    if base is None:
        return math.log10(xv)
    return math.log(xv, float(_strip_if_dimensionless(base)))


def _det_fn(m):
    arr = m.magnitude if isinstance(m, pint.Quantity) else np.asarray(m, dtype=float)
    # In Mathcad Prime, vertical bars |v| on a vector compute the Euclidean norm; on a square matrix, determinant
    if arr.ndim == 1 or (arr.ndim == 2 and arr.shape[0] != arr.shape[1]):
        val = float(np.linalg.norm(arr))
        return get_ureg().Quantity(val, m.units) if isinstance(m, pint.Quantity) else val
    val = float(np.linalg.det(arr))
    if isinstance(m, pint.Quantity):
        return get_ureg().Quantity(val, m.units ** arr.shape[0])
    return val


def _cross_fn(a, b):
    ua = a.units if isinstance(a, pint.Quantity) else None
    ub = b.units if isinstance(b, pint.Quantity) else None
    aa = np.asarray(a.magnitude if isinstance(a, pint.Quantity) else a, dtype=float)
    bb = np.asarray(b.magnitude if isinstance(b, pint.Quantity) else b, dtype=float)
    was_col = aa.ndim == 2 and aa.shape[1] == 1
    res = np.cross(aa.ravel(), bb.ravel())
    if was_col:
        res = res.reshape(-1, 1)
    if ua is not None and ub is not None:
        return get_ureg().Quantity(res, ua * ub)
    if ua is not None:
        return get_ureg().Quantity(res, ua)
    if ub is not None:
        return get_ureg().Quantity(res, ub)
    return res


def _inv_fn(m):
    arr = m.magnitude if isinstance(m, pint.Quantity) else np.asarray(m, dtype=float)
    inv = np.linalg.inv(arr)
    if isinstance(m, pint.Quantity):
        return get_ureg().Quantity(inv, m.units ** (-1))
    return inv


def _transpose_fn(m):
    if isinstance(m, pint.Quantity):
        return get_ureg().Quantity(np.transpose(m.magnitude), m.units)
    return np.transpose(np.asarray(m))


def _stack_fn(*args):
    arrs = []
    for a in args:
        v = np.asarray(a.magnitude if isinstance(a, pint.Quantity) else a)
        if v.ndim == 0:
            v = v.reshape(1, 1)
        elif v.ndim == 1:
            v = v.reshape(-1, 1)
        arrs.append(v)
    return np.vstack(arrs)


def _augment_fn(*args):
    arrs = []
    for a in args:
        v = np.asarray(a.magnitude if isinstance(a, pint.Quantity) else a)
        if v.ndim == 0:
            v = v.reshape(1, 1)
        elif v.ndim == 1:
            v = v.reshape(-1, 1)
        arrs.append(v)
    return np.hstack(arrs)


def _linterp_fn(xs, ys, xq):
    x_arr = np.asarray(xs.magnitude if isinstance(xs, pint.Quantity) else xs, dtype=float)
    y_arr = np.asarray(ys.magnitude if isinstance(ys, pint.Quantity) else ys, dtype=float)
    x_u = xs.units if isinstance(xs, pint.Quantity) else None
    y_u = ys.units if isinstance(ys, pint.Quantity) else None
    if isinstance(xq, pint.Quantity) and x_u is not None:
        x_val = float(xq.to(x_u).magnitude)
    else:
        x_val = float(xq.magnitude if isinstance(xq, pint.Quantity) else xq)
    res = float(np.interp(x_val, x_arr, y_arr))
    return get_ureg().Quantity(res, y_u) if y_u is not None else res


def _cspline_fn(xs, ys, xq):
    x_arr = np.asarray(xs.magnitude if isinstance(xs, pint.Quantity) else xs, dtype=float)
    y_arr = np.asarray(ys.magnitude if isinstance(ys, pint.Quantity) else ys, dtype=float)
    x_u = xs.units if isinstance(xs, pint.Quantity) else None
    y_u = ys.units if isinstance(ys, pint.Quantity) else None
    if isinstance(xq, pint.Quantity) and x_u is not None:
        x_val = float(xq.to(x_u).magnitude)
    else:
        x_val = float(xq.magnitude if isinstance(xq, pint.Quantity) else xq)
    spline = sp_interp.CubicSpline(x_arr, y_arr)
    res = float(spline(x_val))
    return get_ureg().Quantity(res, y_u) if y_u is not None else res


def _make_base_env(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()
    env: dict[str, Any] = {
        "pi": math.pi,
        "π": math.pi,
        "e": math.e,
        "g_0": ureg.Quantity(9.80665, "m / s**2"),
        "g_n": ureg.Quantity(9.80665, "m / s**2"),
        # Math functions
        "sin": lambda x: _math_unary(math.sin, x),
        "cos": lambda x: _math_unary(math.cos, x),
        "tan": lambda x: _math_unary(math.tan, x),
        "asin": lambda x: ureg.Quantity(_math_unary(math.asin, x), "rad"),
        "acos": lambda x: ureg.Quantity(_math_unary(math.acos, x), "rad"),
        "atan": lambda x: ureg.Quantity(_math_unary(math.atan, x), "rad"),
        "atan2": lambda x, y: ureg.Quantity(
            math.atan2(
                float(y.to_base_units().magnitude if isinstance(y, pint.Quantity) else y),
                float(x.to_base_units().magnitude if isinstance(x, pint.Quantity) else x),
            ),
            "rad",
        ),
        "sinh": lambda x: _math_unary(math.sinh, x),
        "cosh": lambda x: _math_unary(math.cosh, x),
        "tanh": lambda x: _math_unary(math.tanh, x),
        "sqrt": _sqrt_fn,
        "abs": _abs_fn,
        "exp": lambda x: _math_unary(math.exp, x),
        "ln": _mc_ln,
        "log": _mc_log,
        "log10": lambda x: _math_unary(math.log10, x),
        "ceil": lambda x: math.ceil(float(_strip_if_dimensionless(x))),
        "floor": lambda x: math.floor(float(_strip_if_dimensionless(x))),
        "round": lambda x, n=0: round(float(_strip_if_dimensionless(x)), int(n)),
        "min": _mc_min,
        "max": _mc_max,
        "mean": lambda a: np.mean(a.magnitude) * a.units if isinstance(a, pint.Quantity) else float(np.mean(np.asarray(a, dtype=float))),
        "stdev": lambda a: np.std(a.magnitude, ddof=0) * a.units if isinstance(a, pint.Quantity) else float(np.std(np.asarray(a, dtype=float), ddof=0)),
        "Stdev": lambda a: np.std(a.magnitude, ddof=1) * a.units if isinstance(a, pint.Quantity) else float(np.std(np.asarray(a, dtype=float), ddof=1)),
        # Matrices & linear algebra
        "matrix": _matrix_fn,
        "vector": lambda *args: np.array(args, dtype=float),
        "det": _det_fn,
        "inv": _inv_fn,
        "transpose": _transpose_fn,
        "dot": lambda a, b: np.dot(np.asarray(a).ravel(), np.asarray(b).ravel()),
        "cross": _cross_fn,
        "stack": _stack_fn,
        "augment": _augment_fn,
        "rows": lambda a: np.asarray(a).shape[0],
        "cols": lambda a: np.asarray(a).shape[1] if np.asarray(a).ndim > 1 else 1,
        # Interpolation
        "linterp": _linterp_fn,
        "cspline": _cspline_fn,
        # Conditionals
        "if_cond": lambda cond, a, b: a if cond else b,
        "Q": make_quantity,
        "__om_unit__": lambda u: make_quantity(1.0, u),
    }
    env.update(make_mathcad_builtins(origin=origin))
    return env


def preprocess_expression(expr: str, defined_vars: set[str]) -> str:
    """Normalize engineering syntax (units juxtaposition, powers, Russian units, unicode) to Python."""
    s = expr.strip()
    if not s:
        return s

    # Preserve string literals verbatim (for READEXCEL/READCSV/gost_steel("09Г2С", "Ry"), etc.)
    str_literals: list[str] = []

    def _mask_str(m: re.Match[str]) -> str:
        idx = len(str_literals)
        str_literals.append(m.group(0))
        return f"__OMSTR_{idx}__"

    s = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', _mask_str, s)

    # Replace math set symbols BEFORE NFKC (since NFKC turns ℤ->Z, ℝ->R, ℂ->C)
    s = s.replace("ℤ", "Z_set").replace("ℝ", "R_set").replace("ℂ", "C_set").replace("ℚ", "Q_set")
    s = s.replace("∞", "inf")
    # Replace Unicode operators
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("·", "*").replace("⋅", "*").replace("×", "*")
    s = s.replace("−", "-").replace("–", "-")
    s = s.replace("≡", ":=")
    s = s.replace("²", "**2").replace("³", "**3").replace("⁴", "**4")
    s = s.replace("^", "**")

    # Mathcad range variable syntax: "start, second..end" or "start..end"
    if ".." in s and "mrange(" not in s:
        m_step = re.match(r"^([^,=]+),\s*([^.]+)\.\.(.+)$", s)
        if m_step:
            s = f"mrange({m_step.group(1).strip()}, {m_step.group(3).strip()}, {m_step.group(2).strip()})"
        else:
            m_simple = re.match(r"^([^.]+)\.\.(.+)$", s)
            if m_simple:
                s = f"mrange({m_simple.group(1).strip()}, {m_simple.group(2).strip()})"

    # Postfix factorial: "5!" or "n!" -> "factorial(5)"
    s = re.sub(r"(\b[A-Za-z0-9_]+)\s*!(?!=)", r"factorial(\1)", s)

    # Imaginary literal: "4i" -> "4j" (when not followed by letters)
    s = re.sub(r"(\d+(?:\.\d+)?)i\b", r"\1j", s)

    # Russian compound unit idioms
    s = re.sub(r"об\s*/\s*мин", "rpm", s)
    s = re.sub(r"чел\.\s*-?\s*ч", "man_hour", s)
    s = re.sub(r"чел\s*-\s*ч", "man_hour", s)
    s = re.sub(r"маш\.\s*-?\s*ч", "machine_hour", s)
    s = re.sub(r"маш\s*-\s*ч", "machine_hour", s)
    s = re.sub(r"тыс\.\s*руб\.?", "kRUB", s)
    s = re.sub(r"\bруб\.?", "RUB", s)

    # Mathcad functional if(cond, a, b) -> if_cond(cond, a, b)
    s = re.sub(r"\bif\s*\(", "if_cond(", s)

    # Complex polar syntax: "220 V ∠ 30 deg" or "10∠45°" -> "polar(220 V, 30 deg)"
    if "∠" in s:
        s = re.sub(
            r"([^,+\-=()]+?)\s*∠\s*([^,+\-=()]+)",
            lambda m: f"polar({m.group(1).strip()}, {m.group(2).strip()})",
            s,
        )

    # Insert explicit '*' between numeric literal and unit/variable identifier:
    # e.g. '15 kN' -> '15*kN', '250mm' -> '250*mm', '2.5 MPa' -> '2.5*MPa', '100 мм' -> '100*мм'
    # Avoid breaking scientific notation like 1.5e-6 or 2E+3
    def _num_unit_sub(m: re.Match[str]) -> str:
        num = m.group(1)
        space = m.group(2)
        ident = m.group(3)
        if not space and ident in ("e", "E", "j", "J"):
            return m.group(0)
        if ident in ("and", "or", "not", "in", "is", "if", "else", "for"):
            return m.group(0)
        return f"{num}*{ident}"

    s = re.sub(
        r"(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(\s*)([A-Za-zА-Яа-яЁёΑ-Ωα-ω°][A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_°]*)",
        _num_unit_sub,
        s,
    )

    # Insert '*' between closing ')' and unit identifier: '(10 + 5) MPa' -> '(10 + 5)*MPa'
    s = re.sub(
        r"\)\s+([A-Za-zА-Яа-яЁё°][A-Za-zА-Яа-яЁё0-9_°]*)",
        lambda m: f")*{m.group(1)}" if (m.group(1) in KNOWN_UNIT_SYMBOLS and m.group(1) not in defined_vars) else m.group(0),
        s,
    )

    # Normalize Russian unit tokens that are NOT defined user variables
    def _unit_alias_sub(m: re.Match[str]) -> str:
        tok = m.group(0)
        if tok in defined_vars:
            return tok
        if tok in UNIT_ALIASES:
            return UNIT_ALIASES[tok]
        return tok

    s = re.sub(r"[A-Za-zА-Яа-яЁёΑ-Ωα-ω°_][A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_°]*", _unit_alias_sub, s)
    for idx, lit in enumerate(str_literals):
        s = s.replace(f"__OMSTR_{idx}__", lit)
    return s


def _eval_calculus_calls(expr: str, env: dict[str, Any], defined_vars: set[str]) -> Any:
    """Handle special calculus primitives: integrate(expr, var, a, b), diff(expr, var, at), summation(expr, var, a, b)."""
    ureg = get_ureg()

    # Check top-level integrate(...)
    tree = ast.parse(expr, mode="eval")
    if isinstance(tree.body, ast.Call) and isinstance(tree.body.func, ast.Name):
        fname = tree.body.func.id
        if fname == "integrate" and len(tree.body.args) == 4:
            integrand_src = ast.unparse(tree.body.args[0])
            var_name = ast.unparse(tree.body.args[1]).strip()
            a_val = _eval_ast_expr(ast.unparse(tree.body.args[2]), env, defined_vars)
            b_val = _eval_ast_expr(ast.unparse(tree.body.args[3]), env, defined_vars)

            x_unit = a_val.units if isinstance(a_val, pint.Quantity) else (b_val.units if isinstance(b_val, pint.Quantity) else None)
            a_num = float(a_val.to(x_unit).magnitude) if x_unit is not None and isinstance(a_val, pint.Quantity) else float(a_val)
            b_num = float(b_val.to(x_unit).magnitude) if x_unit is not None and isinstance(b_val, pint.Quantity) else float(b_val)

            # Probe midpoint to discover integrand unit
            mid = 0.5 * (a_num + b_num)
            probe_env = dict(env)
            probe_env[var_name] = ureg.Quantity(mid, x_unit) if x_unit is not None else mid
            probe_y = _eval_ast_expr(integrand_src, probe_env, defined_vars | {var_name})
            y_unit = probe_y.units if isinstance(probe_y, pint.Quantity) else None

            def _f(xv: float) -> float:
                le = dict(env)
                le[var_name] = ureg.Quantity(xv, x_unit) if x_unit is not None else xv
                yv = _eval_ast_expr(integrand_src, le, defined_vars | {var_name})
                return float(yv.to(y_unit).magnitude) if y_unit is not None and isinstance(yv, pint.Quantity) else float(yv)

            val, _err = sp_integrate.quad(_f, a_num, b_num)
            if y_unit is not None and x_unit is not None:
                return simplify_quantity(ureg.Quantity(val, y_unit * x_unit))
            if y_unit is not None:
                return simplify_quantity(ureg.Quantity(val, y_unit))
            if x_unit is not None:
                return simplify_quantity(ureg.Quantity(val, x_unit))
            return float(val)

        if fname == "diff" and len(tree.body.args) in (2, 3, 4):
            body_src = ast.unparse(tree.body.args[0])
            var_name = ast.unparse(tree.body.args[1]).strip()
            if len(tree.body.args) in (3, 4):
                at_val = _eval_ast_expr(ast.unparse(tree.body.args[2]), env, defined_vars)
                order = int(round(float(_strip_if_dimensionless(_eval_ast_expr(ast.unparse(tree.body.args[3]), env, defined_vars))))) if len(tree.body.args) == 4 else 1
                x_unit = at_val.units if isinstance(at_val, pint.Quantity) else None
                x0 = float(at_val.magnitude) if isinstance(at_val, pint.Quantity) else float(at_val)
                if order == 2:
                    h = max(1e-4, abs(x0) * 1e-4)
                    le_p, le_0, le_m = dict(env), dict(env), dict(env)
                    le_p[var_name] = ureg.Quantity(x0 + h, x_unit) if x_unit is not None else (x0 + h)
                    le_0[var_name] = ureg.Quantity(x0, x_unit) if x_unit is not None else x0
                    le_m[var_name] = ureg.Quantity(x0 - h, x_unit) if x_unit is not None else (x0 - h)
                    yp = _eval_ast_expr(body_src, le_p, defined_vars | {var_name})
                    y0 = _eval_ast_expr(body_src, le_0, defined_vars | {var_name})
                    ym = _eval_ast_expr(body_src, le_m, defined_vars | {var_name})
                    denom = ureg.Quantity(h * h, x_unit ** 2) if x_unit is not None else (h * h)
                    res = (yp - 2.0 * y0 + ym) / denom
                    return simplify_quantity(res) if isinstance(res, pint.Quantity) else float(res)
                h = max(1e-6, abs(x0) * 1e-6)
                le_p = dict(env)
                le_m = dict(env)
                le_p[var_name] = ureg.Quantity(x0 + h, x_unit) if x_unit is not None else (x0 + h)
                le_m[var_name] = ureg.Quantity(x0 - h, x_unit) if x_unit is not None else (x0 - h)
                yp = _eval_ast_expr(body_src, le_p, defined_vars | {var_name})
                ym = _eval_ast_expr(body_src, le_m, defined_vars | {var_name})
                denom = ureg.Quantity(2.0 * h, x_unit) if x_unit is not None else (2.0 * h)
                res = (yp - ym) / denom
                return simplify_quantity(res) if isinstance(res, pint.Quantity) else float(res)
            else:
                sym_x = sp.Symbol(var_name)
                sym_expr = sp.sympify(body_src)
                return sp.diff(sym_expr, sym_x)

        if fname == "summation" and len(tree.body.args) in (2, 4):
            body_src = ast.unparse(tree.body.args[0])
            var_name = ast.unparse(tree.body.args[1]).strip()
            if len(tree.body.args) == 2:
                # Range-variable summation: iterate over already-defined range vector `var_name`
                seq = env.get(var_name)
                if seq is None:
                    raise NameError(f"Range variable '{var_name}' is not defined")
                it_vals = seq.magnitude if isinstance(seq, pint.Quantity) else seq
                acc = None
                for idx in it_vals:
                    le = dict(env)
                    le[var_name] = int(round(float(idx))) if float(idx).is_integer() else float(idx)
                    term = _eval_ast_expr(body_src, le, defined_vars | {var_name})
                    acc = term if acc is None else (acc + term)
                return acc if acc is not None else 0.0
            start = int(round(float(_strip_if_dimensionless(_eval_ast_expr(ast.unparse(tree.body.args[2]), env, defined_vars)))))
            end = int(round(float(_strip_if_dimensionless(_eval_ast_expr(ast.unparse(tree.body.args[3]), env, defined_vars)))))
            acc = None
            for idx in range(start, end + 1):
                le = dict(env)
                le[var_name] = idx
                term = _eval_ast_expr(body_src, le, defined_vars | {var_name})
                acc = term if acc is None else (acc + term)
            return acc if acc is not None else 0.0

    return None


def _eval_ast_expr(expr: str, env: dict[str, Any], defined_vars: set[str]) -> Any:
    """Safely evaluate a preprocessed OpenMath expression with Pint unit resolution."""
    calc_res = _eval_calculus_calls(expr, env, defined_vars)
    if calc_res is not None:
        return calc_res

    ureg = get_ureg()
    tree = ast.parse(expr, mode="eval")

    def _visit(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _visit(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            name = node.id
            if name in env:
                return env[name]
            # Check if it's a valid Pint unit symbol
            if name in KNOWN_UNIT_SYMBOLS or name in UNIT_ALIASES.values():
                return ureg.Quantity(1.0, parse_unit(name))
            try:
                return ureg.Quantity(1.0, ureg.parse_units(name))
            except Exception:
                raise NameError(f"Undefined variable or unit: '{name}'")
        if isinstance(node, ast.UnaryOp):
            operand = _visit(node.operand)
            if isinstance(node.op, ast.USub):
                return -operand
            if isinstance(node.op, ast.UAdd):
                return +operand
            if isinstance(node.op, ast.Not):
                return not operand
            raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                res = True
                for v in node.values:
                    if not bool(_visit(v)):
                        return False
                return res
            if isinstance(node.op, ast.Or):
                for v in node.values:
                    if bool(_visit(v)):
                        return True
                return False
            raise ValueError(f"Unsupported boolean operator: {type(node.op).__name__}")
        if isinstance(node, ast.BinOp):
            left = _visit(node.left)
            right = _visit(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                if (
                    not env.get("__vectorize_mode__")
                    and isinstance(left, np.ndarray)
                    and isinstance(right, np.ndarray)
                ):
                    if left.ndim == 2 and right.ndim == 2 and left.shape[1] == right.shape[0]:
                        return left @ right
                    if left.ndim == 2 and right.ndim == 1 and left.shape[1] == right.shape[0]:
                        return left @ right
                    if left.ndim == 1 and right.ndim == 2 and left.shape[0] == right.shape[0]:
                        return left @ right
                return left * right
            if isinstance(node.op, ast.MatMult):
                return left @ right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.FloorDiv):
                return left // right
            if isinstance(node.op, ast.Mod):
                return left % right
            if isinstance(node.op, ast.Pow):
                if isinstance(right, pint.Quantity):
                    if not right.dimensionless:
                        raise pint.DimensionalityError(right.units, "dimensionless")
                    right = float(right.to(ureg.dimensionless).magnitude)
                return left ** right
            raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
        if isinstance(node, ast.Compare):
            left = _visit(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = _visit(comp)
                ok = False
                if isinstance(op, ast.Lt):
                    ok = bool(left < right)
                elif isinstance(op, ast.LtE):
                    ok = bool(left <= right)
                elif isinstance(op, ast.Gt):
                    ok = bool(left > right)
                elif isinstance(op, ast.GtE):
                    ok = bool(left >= right)
                elif isinstance(op, ast.Eq):
                    ok = bool(left == right)
                elif isinstance(op, ast.NotEq):
                    ok = bool(left != right)
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return _visit(node.body) if _visit(node.test) else _visit(node.orelse)
        if isinstance(node, ast.List):
            items = [_visit(e) for e in node.elts]
            return items
        if isinstance(node, ast.Tuple):
            return tuple(_visit(e) for e in node.elts)
        if isinstance(node, ast.Subscript):
            target = _visit(node.value)
            idx = _visit(node.slice)
            orig = int(env.get("ORIGIN", 0))
            if isinstance(idx, tuple):
                idx = tuple(int(_strip_if_dimensionless(i)) - orig for i in idx)
                res = target[idx]
                return res.item() if isinstance(res, np.ndarray) and res.ndim == 0 else res
            i0 = int(_strip_if_dimensionless(idx)) - orig
            # Mathcad 1-index subscript on column (N,1) or row (1,N) vector returns scalar element
            if isinstance(target, pint.Quantity) and isinstance(target.magnitude, np.ndarray):
                arr = target.magnitude
                if arr.ndim == 2 and (arr.shape[1] == 1 or arr.shape[0] == 1):
                    el = arr.ravel()[i0]
                    return ureg.Quantity(el.item() if isinstance(el, np.generic) else el, target.units)
            if isinstance(target, np.ndarray) and target.ndim == 2 and (target.shape[1] == 1 or target.shape[0] == 1):
                el = target.ravel()[i0]
                return el.item() if isinstance(el, np.generic) else el
            res = target[i0]
            return res.item() if isinstance(res, np.ndarray) and res.ndim == 0 else res
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "vectorize" and len(node.args) == 1:
                vec_env = dict(env)
                vec_env["__vectorize_mode__"] = True
                inner_src = ast.unparse(node.args[0])
                return _eval_ast_expr(inner_src, vec_env, defined_vars)
            if isinstance(node.func, ast.Name) and node.func.id in ("summation", "integrate", "diff"):
                sub_res = _eval_calculus_calls(ast.unparse(node), env, defined_vars)
                if sub_res is not None:
                    return sub_res
            fn = _visit(node.func)
            args = [_visit(a) for a in node.args]
            kwargs = {kw.arg: _visit(kw.value) for kw in node.keywords if kw.arg}
            return fn(*args, **kwargs)
        raise ValueError(f"Unsupported expression syntax: {type(node).__name__}")

    return _visit(tree)


def _eval_symbolic(expr_str: str, env: dict[str, Any]) -> tuple[str, str]:
    """Run SymPy symbolic operations: 'expr -> simplify', 'expr -> expand', 'expr -> solve, x', etc."""
    if "->" in expr_str:
        lhs, rhs = expr_str.split("->", 1)
    else:
        lhs, rhs = expr_str, "simplify"

    lhs = lhs.strip().replace("^", "**")
    cmd_raw = rhs.strip() or "simplify"
    cmd_parts = [p.strip() for p in cmd_raw.split(",")]
    op = cmd_parts[0].lower()

    # Build symbolic locals for undefined symbols
    sym_expr = sp.sympify(lhs)
    if op in ("", "simplify"):
        res = sp.simplify(sym_expr)
    elif op == "expand":
        res = sp.expand(sym_expr)
    elif op == "factor":
        res = sp.factor(sym_expr)
    elif op == "solve":
        var = sp.Symbol(cmd_parts[1]) if len(cmd_parts) > 1 else sorted(sym_expr.free_symbols, key=str)[0]
        res = sp.solve(sym_expr, var)
    elif op == "diff":
        var = sp.Symbol(cmd_parts[1]) if len(cmd_parts) > 1 else sorted(sym_expr.free_symbols, key=str)[0]
        order = int(cmd_parts[2]) if len(cmd_parts) > 2 else 1
        res = sp.diff(sym_expr, var, order)
    elif op == "integrate":
        var = sp.Symbol(cmd_parts[1]) if len(cmd_parts) > 1 else sorted(sym_expr.free_symbols, key=str)[0]
        res = sp.integrate(sym_expr, var)
    elif op == "series":
        var = sp.Symbol(cmd_parts[1]) if len(cmd_parts) > 1 else sorted(sym_expr.free_symbols, key=str)[0]
        order = int(cmd_parts[2]) if len(cmd_parts) > 2 else 6
        res = sp.series(sym_expr, var, 0, order).removeO()
    else:
        res = sp.simplify(sym_expr)

    return str(res), sp.latex(res)


def _format_scalar(mag: float, precision: int) -> str:
    if not math.isfinite(mag):
        return str(mag)
    if abs(mag) == 0:
        return "0"
    if abs(mag) >= 1e7 or (0 < abs(mag) < 1e-4):
        return f"{mag:.{precision}e}"
    return f"{mag:.{precision}g}"


def _format_value(val: Any, target_unit: str, precision: int, env: dict[str, Any] | None = None) -> tuple[Any, str, str, str]:
    """Return (json_value, display_value, unit_short, result_latex)."""
    if isinstance(val, pint.Quantity):
        # Handle scaled Mathcad unitOverride like "(10)**(-34) * (kg * (m)**(2)) / (s)"
        if target_unit and any(ch in target_unit for ch in ("(", "**", "10^")):
            try:
                scale_q = _eval_ast_expr(preprocess_expression(target_unit, set()), env or {}, set())
                if isinstance(scale_q, pint.Quantity):
                    ratio = (val / scale_q).to(get_ureg().dimensionless).magnitude
                    fmag = float(ratio)
                    disp = _format_scalar(fmag, precision)
                    val_tex = _scalar_to_latex(fmag, precision)
                    jval = fmag if (not math.isfinite(fmag) or (0 < abs(fmag) < 1e-4)) else round(fmag, max(precision + 2, 6))
                    return jval, disp, target_unit, f"{val_tex}\\,{target_unit}"
            except Exception:
                pass
        q = simplify_quantity(val, target_unit)
        u_short = format_unit_short(q.units)
        u_tex = unit_to_latex(q.units)
        mag = q.magnitude
        if isinstance(mag, np.ndarray):
            arr_list = np.round(mag, precision).tolist() if np.issubdtype(mag.dtype, np.number) else mag.tolist()
            disp = _matrix_to_text(arr_list, precision)
            m_tex = _matrix_to_latex(arr_list, precision)
            full_tex = f"{m_tex}\\,{u_tex}" if u_tex else m_tex
            return arr_list, disp, u_short, full_tex
        if isinstance(mag, complex):
            re_s = _format_scalar(mag.real, precision)
            im_s = _format_scalar(abs(mag.imag), precision)
            sign = "+" if mag.imag >= 0 else "-"
            disp = f"{re_s} {sign} {im_s}i"
            full_tex = f"({disp})\\,{u_tex}" if u_tex else disp
            return {"real": mag.real, "imag": mag.imag}, disp, u_short, full_tex
        fmag = float(mag)
        disp = _format_scalar(fmag, precision)
        val_tex = _scalar_to_latex(fmag, precision)
        full_tex = f"{val_tex}\\,{u_tex}" if u_tex else val_tex
        jval = fmag if (not math.isfinite(fmag) or (0 < abs(fmag) < 1e-4)) else round(fmag, max(precision + 2, 6))
        return jval, disp, u_short, full_tex

    if isinstance(val, complex):
        re_s = _format_scalar(val.real, precision)
        im_s = _format_scalar(abs(val.imag), precision)
        sign = "+" if val.imag >= 0 else "-"
        disp = f"{re_s} {sign} {im_s}i"
        return {"real": val.real, "imag": val.imag}, disp, "", disp

    if isinstance(val, np.ndarray):
        if np.iscomplexobj(val):
            arr_list = [{"real": round(float(z.real), precision), "imag": round(float(z.imag), precision)} for z in val.ravel()]
            disp = "[" + ", ".join(f"{z['real']:g}{'+' if z['imag']>=0 else ''}{z['imag']:g}i" for z in arr_list[:8]) + ("]" if len(arr_list) <= 8 else ", ...]")
            return arr_list, disp, "", disp
        if np.issubdtype(val.dtype, np.number):
            arr_list = np.round(val, precision).tolist()
            return arr_list, _matrix_to_text(arr_list, precision), "", _matrix_to_latex(arr_list, precision)
        def _to_nested(x: Any) -> Any:
            if isinstance(x, np.ndarray):
                return [_to_nested(el) for el in x.tolist()]
            if isinstance(x, list):
                return [_to_nested(el) for el in x]
            if isinstance(x, np.generic):
                return x.item()
            return x
        arr_list = _to_nested(val)
        return arr_list, str(arr_list), "", str(arr_list)

    if isinstance(val, (list, tuple)):
        return list(val), str(val), "", str(val)

    if isinstance(val, bool):
        s = "true" if val else "false"
        return val, s, "", rf"\mathrm{{{s}}}"

    if isinstance(val, (int, float, np.number)):
        fval = float(val)
        disp = _format_scalar(fval, precision)
        jval = fval if (not math.isfinite(fval) or (0 < abs(fval) < 1e-4)) else round(fval, max(precision + 2, 6))
        return jval, disp, "", _scalar_to_latex(fval, precision)

    if isinstance(val, sp.Basic):
        return str(val), str(val), "", sp.latex(val)

    return str(val), str(val), "", rf"\mathrm{{{str(val)}}}"


def _scalar_to_latex(v: float, precision: int) -> str:
    s = _format_scalar(v, precision)
    if "e" in s or "E" in s:
        mant, exp = s.lower().split("e", 1)
        return rf"{mant} \cdot 10^{{{int(exp)}}}"
    return s


def _matrix_to_text(rows: Any, precision: int) -> str:
    if not isinstance(rows, list):
        return _format_scalar(float(rows), precision)
    if rows and not isinstance(rows[0], list):
        return "[" + ", ".join(_format_scalar(float(x), precision) for x in rows) + "]"
    return "[" + "; ".join(", ".join(_format_scalar(float(x), precision) for x in r) for r in rows) + "]"


def _matrix_to_latex(rows: Any, precision: int) -> str:
    if not isinstance(rows, list):
        return _scalar_to_latex(float(rows), precision)
    if rows and not isinstance(rows[0], list):
        inner = r" \\ ".join(_scalar_to_latex(float(x), precision) for x in rows)
        return rf"\begin{{bmatrix}} {inner} \end{{bmatrix}}"
    row_strs = [" & ".join(_scalar_to_latex(float(x), precision) for x in r) for r in rows]
    return r"\begin{bmatrix} " + r" \\ ".join(row_strs) + r" \end{bmatrix}"


def _build_substitution_latex(rhs_raw: str, env: dict[str, Any], defined_vars: set[str], precision: int) -> str:
    """Build handcalcs-style numeric substitution LaTeX showing variable values plugged into the formula."""
    try:
        pre = preprocess_expression(rhs_raw, defined_vars)
        tree = ast.parse(pre, mode="eval")
    except Exception:
        return ""

    # Only generate substitution when expression references at least one defined numeric/quantity variable
    used_vars = {
        n.id for n in ast.walk(tree)
        if isinstance(n, ast.Name) and n.id in defined_vars and n.id in env and not callable(env[n.id])
    }
    if not used_vars:
        return ""

    def _to_sub(node: ast.AST) -> str:
        if isinstance(node, ast.Expression):
            return _to_sub(node.body)
        if isinstance(node, ast.Constant):
            return str(node.value)
        if isinstance(node, ast.Name):
            if node.id in env and not callable(env[node.id]):
                val = env[node.id]
                if isinstance(val, pint.Quantity) and not isinstance(val.magnitude, np.ndarray):
                    s_tex = _scalar_to_latex(float(val.magnitude), precision)
                    u_tex = unit_to_latex(val.units)
                    return rf"\left({s_tex}\,{u_tex}\right)" if u_tex else s_tex
                if isinstance(val, (int, float, np.number)):
                    return _scalar_to_latex(float(val), precision)
            if node.id in KNOWN_UNIT_SYMBOLS:
                return unit_to_latex(node.id)
            return identifier_to_latex(node.id)
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.USub):
                return f"-{_to_sub(node.operand)}"
            return _to_sub(node.operand)
        if isinstance(node, ast.BinOp):
            l = _to_sub(node.left)
            r = _to_sub(node.right)
            if isinstance(node.op, ast.Add):
                return f"{l} + {r}"
            if isinstance(node.op, ast.Sub):
                return f"{l} - {r}"
            if isinstance(node.op, ast.Mult):
                return rf"{l} \cdot {r}"
            if isinstance(node.op, ast.Div):
                return rf"\frac{{{l}}}{{{r}}}"
            if isinstance(node.op, ast.Pow):
                return rf"\left({l}\right)^{{{r}}}" if isinstance(node.left, ast.BinOp) else rf"{l}^{{{r}}}"
        if isinstance(node, ast.Call):
            fn_name = ast.unparse(node.func)
            args_tex = ", ".join(_to_sub(a) for a in node.args)
            if fn_name == "sqrt" and len(node.args) == 1:
                return rf"\sqrt{{{args_tex}}}"
            return rf"\mathrm{{{fn_name}}}\left({args_tex}\right)"
        return ast.unparse(node)

    try:
        return _to_sub(tree)
    except Exception:
        return ""


def _parse_user_function(lhs: str) -> tuple[str, list[str]] | None:
    """Detect function definition like 'M(x)' or 'f(x, y)'."""
    m = re.match(r"^([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*)\s*\(([^)]+)\)$", lhs.strip())
    if not m:
        return None
    fn_name = m.group(1)
    params = [p.strip() for p in m.group(2).split(",") if p.strip()]
    if all(re.match(r"^[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*$", p) for p in params):
        return fn_name, params
    return None


def evaluate_worksheet(worksheet: Worksheet) -> Worksheet:
    """Evaluate all regions in Mathcad order (page, top-to-bottom, left-to-right).

    Returns a new Worksheet copy with `.result` populated on every region.
    """
    ws = copy.deepcopy(worksheet)
    precision = ws.page_settings.precision or 4
    origin = int(ws.page_settings.origin or 0)
    env = _make_base_env(origin=origin)
    defined_vars: set[str] = set()
    range_vars: set[str] = set()

    def _eval_helper(raw_expr: str, custom_env: dict[str, Any]) -> Any:
        pre = preprocess_expression(raw_expr, defined_vars | set(custom_env.keys()))
        return _eval_ast_expr(pre, custom_env, defined_vars | set(custom_env.keys()))

    # Evaluate in spatial order while keeping original region list reference
    ordered = sorted(
        ws.regions,
        key=lambda r: (r.page, round(r.y, 2), round(r.x, 2), r.id),
    )

    for region in ordered:
        if region.kind == "text":
            region.result = EvalResult(ok=True, display_value=region.text)
            continue

        if region.kind == "area":
            region.result = EvalResult(ok=True, display_value=region.area_title or "Area")
            continue

        if region.kind == "table":
            try:
                # Bind table columns and matrix to environment if table_name is given
                if region.table_name:
                    num_rows = []
                    for r in region.rows:
                        row_vals = []
                        for c_idx, cell in enumerate(r):
                            val = float(cell) if isinstance(cell, (int, float)) else _try_float(cell)
                            row_vals.append(val)
                        num_rows.append(row_vals)
                    # Bind named columns if headers exist
                    for c_idx, hdr in enumerate(region.headers):
                        col_id = re.sub(r"[^A-Za-zΑ-Ωα-ω0-9_]", "_", hdr.strip())
                        col_vals = [row[c_idx] for row in num_rows if c_idx < len(row)]
                        if col_vals and all(isinstance(v, (int, float)) for v in col_vals):
                            arr = np.array(col_vals, dtype=float)
                            u_str = region.column_units[c_idx] if c_idx < len(region.column_units) else ""
                            if u_str:
                                env[col_id] = make_quantity(arr, u_str)
                            else:
                                env[col_id] = arr
                            defined_vars.add(col_id)
                    if all(all(isinstance(v, (int, float)) for v in row) for row in num_rows) and num_rows:
                        env[region.table_name] = np.array(num_rows, dtype=float)
                        defined_vars.add(region.table_name)
                region.result = EvalResult(ok=True, display_value=f"{len(region.rows)} rows")
            except Exception as exc:
                region.result = EvalResult(ok=False, error=str(exc))
            continue

        if region.kind == "math":
            raw = (region.expression or "").strip()
            if not raw and region.latex:
                raw = latex_to_expr(region.latex)
                region.expression = raw
            if raw and not region.latex:
                region.latex = expr_to_latex(raw)
            if not raw:
                region.result = EvalResult(ok=True)
                continue

            try:
                # Symbolic region (`->`)
                if region.operator == "symbolic" or "->" in raw:
                    sym_str, sym_tex = _eval_symbolic(raw, env)
                    region.result = EvalResult(
                        ok=True,
                        value=sym_str,
                        display_value=sym_str,
                        symbolic_latex=sym_tex,
                        latex=region.latex or expr_to_latex(raw),
                    )
                    continue

                # Split definition vs evaluation
                if ":=" in raw:
                    lhs_raw, rhs_raw = raw.split(":=", 1)
                    lhs = unicodedata.normalize("NFKC", lhs_raw.strip())
                    rhs = rhs_raw.strip()
                    # Check trailing '=' in define_eval (e.g. "sigma := M / W =")
                    inline_eval = region.operator == "define_eval"
                    if rhs.endswith("=") and not rhs.endswith("==") and not rhs.endswith("<=") and not rhs.endswith(">="):
                        rhs = rhs[:-1].strip()
                        inline_eval = True

                    # Destructuring matrix assignment: matrix([[a1, a2], [b1, b2]]) := M
                    if lhs.startswith("matrix(") and lhs.endswith(")"):
                        pre_rhs = preprocess_expression(rhs, defined_vars)
                        rhs_val = _eval_ast_expr(pre_rhs, env, defined_vars)
                        rhs_u = rhs_val.units if isinstance(rhs_val, pint.Quantity) else None
                        rhs_arr = np.asarray(rhs_val.magnitude if isinstance(rhs_val, pint.Quantity) else rhs_val)
                        lhs_ast = ast.parse(lhs, mode="eval").body
                        if isinstance(lhs_ast, ast.Call) and lhs_ast.args and isinstance(lhs_ast.args[0], ast.List):
                            for r_i, row_node in enumerate(lhs_ast.args[0].elts):
                                if isinstance(row_node, ast.List):
                                    for c_i, cell_node in enumerate(row_node.elts):
                                        if isinstance(cell_node, ast.Name):
                                            vname = unicodedata.normalize("NFKC", cell_node.id)
                                            el = rhs_arr[r_i, c_i] if rhs_arr.ndim == 2 else rhs_arr[r_i]
                                            if isinstance(el, np.generic):
                                                el = el.item()
                                            env[vname] = get_ureg().Quantity(el, rhs_u) if rhs_u is not None else el
                                            defined_vars.add(vname)
                        jval, disp, u_short, res_tex = _format_value(rhs_val, region.result_unit, precision, env)
                        region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                        continue

                    # Indexed vector/matrix definition using range variables: X[i] := expr, Data[i + N] := expr, or M[i, j] := expr
                    idx_m = re.match(r"^([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*)\s*\[([^\]]+)\]$", lhs)
                    if idx_m:
                        arr_name = idx_m.group(1)
                        idx_exprs = [s.strip() for s in idx_m.group(2).split(",")]
                        orig = int(env.get("ORIGIN", 0))
                        if len(idx_exprs) == 1:
                            idx_expr = idx_exprs[0]
                            ivar = None
                            if idx_expr in env and isinstance(env[idx_expr], (np.ndarray, list, tuple)):
                                ivar = idx_expr
                            else:
                                for tok in re.findall(r"[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*", idx_expr):
                                    if tok in env and isinstance(env[tok], (np.ndarray, list, tuple)):
                                        ivar = tok
                                        break
                            if ivar is not None:
                                rng = env[ivar]
                                existing = env.get(arr_name)
                                buf: dict[int, Any] = {}
                                if isinstance(existing, pint.Quantity) and isinstance(existing.magnitude, np.ndarray):
                                    for k_i, v_i in enumerate(existing.magnitude.ravel()):
                                        buf[k_i] = get_ureg().Quantity(float(v_i), existing.units)
                                elif isinstance(existing, np.ndarray):
                                    for k_i, v_i in enumerate(existing.ravel()):
                                        buf[k_i] = v_i
                                common_u = None
                                has_str = False
                                has_nested = False
                                range_vals_list: list[Any] = []
                                for iv in rng:
                                    le = dict(env)
                                    le[ivar] = int(round(float(iv)))
                                    pos = int(round(float(_strip_if_dimensionless(_eval_ast_expr(preprocess_expression(idx_expr, defined_vars | {ivar}), le, defined_vars | {ivar}))))) - orig
                                    val_i = _eval_ast_expr(preprocess_expression(rhs, defined_vars | {ivar}), le, defined_vars | {ivar})
                                    if isinstance(val_i, pint.Quantity):
                                        if common_u is None:
                                            common_u = val_i.units
                                        val_i = val_i.to(common_u)
                                    elif isinstance(val_i, str):
                                        has_str = True
                                    elif isinstance(val_i, (np.ndarray, list)):
                                        has_nested = True
                                    buf[pos] = val_i
                                    range_vals_list.append(val_i)
                                max_pos = max(buf.keys()) if buf else -1
                                if has_nested or has_str:
                                    out_arr: Any = np.empty(max_pos + 1, dtype=object)
                                    for k in range(max_pos + 1):
                                        out_arr[k] = buf.get(k, "" if has_str else None)
                                elif common_u is not None:
                                    mags = [float(buf[k].to(common_u).magnitude) if k in buf and isinstance(buf[k], pint.Quantity) else float(buf.get(k, 0.0)) for k in range(max_pos + 1)]
                                    out_arr = get_ureg().Quantity(np.array(mags, dtype=float), common_u)
                                else:
                                    mags = [float(buf[k].magnitude if isinstance(buf[k], pint.Quantity) else buf[k]) if k in buf else 0.0 for k in range(max_pos + 1)]
                                    out_arr = np.array(mags, dtype=float)
                                env[arr_name] = out_arr
                                defined_vars.add(arr_name)
                                # Display values evaluated over the range (so 1..3 range doesn't prepend 0.0)
                                disp_target = out_arr
                                if not has_nested and not has_str and range_vals_list:
                                    if common_u is not None:
                                        disp_target = get_ureg().Quantity(np.array([float(v.to(common_u).magnitude) for v in range_vals_list], dtype=float), common_u)
                                    else:
                                        disp_target = np.array([float(v.magnitude if isinstance(v, pint.Quantity) else v) for v in range_vals_list], dtype=float)
                                jval, disp, u_short, res_tex = _format_value(disp_target, region.result_unit, precision, env)
                                region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                                continue
                            else:
                                pos = int(round(float(_strip_if_dimensionless(_eval_ast_expr(preprocess_expression(idx_expr, defined_vars), env, defined_vars))))) - orig
                                val_i = _eval_ast_expr(preprocess_expression(rhs, defined_vars), env, defined_vars)
                                existing = env.get(arr_name)
                                cur_list = list(existing.ravel()) if isinstance(existing, np.ndarray) else []
                                while len(cur_list) <= pos:
                                    cur_list.append(0.0)
                                cur_list[pos] = float(val_i.magnitude) if isinstance(val_i, pint.Quantity) else val_i
                                out_arr = np.array(cur_list, dtype=float if all(isinstance(x, (int, float)) for x in cur_list) else object)
                                env[arr_name] = out_arr
                                defined_vars.add(arr_name)
                                jval, disp, u_short, res_tex = _format_value(out_arr, region.result_unit, precision, env)
                                region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                                continue
                        elif len(idx_exprs) == 2:
                            iv1, iv2 = idx_exprs
                            r1, r2 = env.get(iv1), env.get(iv2)
                            if isinstance(r1, (np.ndarray, list, tuple)) and isinstance(r2, (np.ndarray, list, tuple)):
                                mat_rows = []
                                common_u = None
                                for v1 in r1:
                                    row_vals = []
                                    for v2 in r2:
                                        le = dict(env)
                                        le[iv1] = int(round(float(v1)))
                                        le[iv2] = int(round(float(v2)))
                                        val_ij = _eval_ast_expr(preprocess_expression(rhs, defined_vars | {iv1, iv2}), le, defined_vars | {iv1, iv2})
                                        if isinstance(val_ij, pint.Quantity):
                                            if common_u is None:
                                                common_u = val_ij.units
                                            row_vals.append(float(val_ij.to(common_u).magnitude))
                                        else:
                                            row_vals.append(float(val_ij))
                                    mat_rows.append(row_vals)
                                out_mat: Any = np.array(mat_rows, dtype=float)
                                if common_u is not None:
                                    out_mat = get_ureg().Quantity(out_mat, common_u)
                                env[arr_name] = out_mat
                                defined_vars.add(arr_name)
                                jval, disp, u_short, res_tex = _format_value(out_mat, region.result_unit, precision, env)
                                region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                                continue

                    # User-defined function f(x) := ...
                    fn_sig = _parse_user_function(lhs)
                    if fn_sig is not None:
                        fn_name, params = fn_sig
                        closure_env = dict(env)
                        closure_vars = set(defined_vars)

                        def _make_fn(body_str: str, pnames: list[str], base_env: dict[str, Any], base_vars: set[str]):
                            def _user_fn(*call_args):
                                if len(call_args) != len(pnames):
                                    raise TypeError(f"{fn_name}() expects {len(pnames)} arguments, got {len(call_args)}")
                                local_e = dict(base_env)
                                local_v = set(base_vars) | set(pnames)
                                for pname, aval in zip(pnames, call_args):
                                    local_e[pname] = aval
                                pre_b = preprocess_expression(body_str, local_v)
                                return _eval_ast_expr(pre_b, local_e, local_v)
                            return _user_fn

                        env[fn_name] = _make_fn(rhs, params, closure_env, closure_vars)
                        defined_vars.add(fn_name)
                        region.result = EvalResult(
                            ok=True,
                            display_value=f"{fn_name}({', '.join(params)}) defined",
                            latex=region.latex or expr_to_latex(raw),
                        )
                        continue

                    pre_rhs = preprocess_expression(rhs, defined_vars)
                    val = _eval_ast_expr(pre_rhs, env, defined_vars)
                    if isinstance(val, pint.Quantity) and region.result_unit:
                        val = simplify_quantity(val, region.result_unit)

                    env[lhs] = val
                    defined_vars.add(lhs)
                    if "mrange(" in pre_rhs:
                        range_vars.add(lhs)
                    else:
                        range_vars.discard(lhs)
                    jval, disp, u_short, res_tex = _format_value(val, region.result_unit, precision, env)
                    sub_tex = (
                        _build_substitution_latex(rhs, env, defined_vars - {lhs}, precision)
                        if region.show_substitution
                        else ""
                    )
                    region.result = EvalResult(
                        ok=True,
                        value=jval,
                        display_value=disp,
                        unit=u_short,
                        latex=res_tex,
                        substitution_latex=sub_tex if inline_eval or sub_tex else "",
                    )
                    continue

                # Pure evaluation region (`expr =` or bare `expr`)
                eval_expr_raw = raw[:-1].strip() if raw.endswith("=") and not raw.endswith("==") else raw
                pre = preprocess_expression(eval_expr_raw, defined_vars)
                # Mathcad range-variable auto-iteration on evaluation (e.g. `Asl[i] =`, `1 - k[i] =`)
                eval_tokens = set(re.findall(r"[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*", pre))
                used_rvar = None
                if pre.strip() not in range_vars:
                    for rv in eval_tokens & range_vars:
                        if f"[{rv}" in pre or f"({rv}" in pre:
                            used_rvar = rv
                            break
                if used_rvar is not None and isinstance(env.get(used_rvar), (np.ndarray, list, tuple)):
                    rvals = []
                    for iv in env[used_rvar]:
                        le = dict(env)
                        le[used_rvar] = int(round(float(iv))) if float(iv).is_integer() else float(iv)
                        rvals.append(_eval_ast_expr(pre, le, defined_vars))
                    if rvals and all(isinstance(v, pint.Quantity) for v in rvals):
                        cu = rvals[0].units
                        val = get_ureg().Quantity(np.array([float(v.to(cu).magnitude) for v in rvals], dtype=float), cu)
                    elif rvals and all(isinstance(v, (int, float, np.number)) for v in rvals):
                        val = np.array([float(v) for v in rvals], dtype=float)
                    else:
                        val = np.array(rvals, dtype=object)
                else:
                    val = _eval_ast_expr(pre, env, defined_vars)
                jval, disp, u_short, res_tex = _format_value(val, region.result_unit, precision, env)
                sub_tex = (
                    _build_substitution_latex(eval_expr_raw, env, defined_vars, precision)
                    if region.show_substitution
                    else ""
                )
                region.result = EvalResult(
                    ok=True,
                    value=jval,
                    display_value=disp,
                    unit=u_short,
                    latex=res_tex,
                    substitution_latex=sub_tex,
                )
            except pint.DimensionalityError as exc:
                region.result = EvalResult(
                    ok=False,
                    error=f"Dimensionality error: cannot convert {exc.units1} to {exc.units2}",
                )
            except Exception as exc:
                region.result = EvalResult(ok=False, error=str(exc))
            continue

        if region.kind == "solve":
            try:
                if region.solve_func_name and region.solve_func_params:
                    # Parametric Solve Block function: e.g., f(a, b) := Find(x)
                    sb_reg = region
                    sb_base_env = dict(env)
                    sb_params = list(region.solve_func_params)

                    def _make_solve_fn(reg_obj: Region, base_e: dict[str, Any], p_names: list[str]):
                        def _sb_fn(*call_args):
                            loc_e = dict(base_e)
                            for pn, av in zip(p_names, call_args):
                                loc_e[pn] = av
                            loc_vars = set(loc_e.keys())

                            def _loc_eval(expr_s: str, e_in: dict[str, Any]) -> Any:
                                return _eval_ast_expr(preprocess_expression(expr_s, set(e_in.keys()) | loc_vars), e_in, set(e_in.keys()) | loc_vars)

                            s_env, _sum = execute_solve_block(reg_obj, _loc_eval, loc_e, precision=precision)
                            vals = [s_env[t] for t in (reg_obj.targets or list(s_env.keys())) if t in s_env]
                            return vals[0] if len(vals) == 1 else np.array(vals)
                        return _sb_fn

                    env[region.solve_func_name] = _make_solve_fn(sb_reg, sb_base_env, sb_params)
                    defined_vars.add(region.solve_func_name)
                    region.result = EvalResult(
                        ok=True,
                        display_value=f"{region.solve_func_name}({', '.join(sb_params)}) defined",
                    )
                    continue

                solved_env, summary = execute_solve_block(region, _eval_helper, env, precision=precision)
                for k, v in solved_env.items():
                    env[k] = v
                    defined_vars.add(k)
                disp_parts = [
                    f"{k} = {info['display']} {info['unit']}".strip()
                    for k, info in summary.items()
                ]
                tex_parts = [
                    f"{identifier_to_latex(k)} = {info['display']}\\,{unit_to_latex(info['unit'])}"
                    if info["unit"]
                    else f"{identifier_to_latex(k)} = {info['display']}"
                    for k, info in summary.items()
                ]
                region.result = EvalResult(
                    ok=True,
                    value=summary,
                    display_value="; ".join(disp_parts),
                    latex=r", \quad ".join(tex_parts),
                    solved_variables=summary,
                )
            except Exception as exc:
                region.result = EvalResult(ok=False, error=str(exc))
            continue

        if region.kind == "program":
            try:
                val, stdout_txt = execute_program_block(region, env)
                target = (region.program_target or "").strip()
                if target:
                    fn_m = re.match(r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\(", target)
                    key_name = fn_m.group(1) if fn_m else target
                    env[key_name] = val
                    defined_vars.add(key_name)
                if callable(val):
                    region.result = EvalResult(
                        ok=True,
                        display_value=f"{target} defined",
                        stdout=stdout_txt or None,
                    )
                    continue
                jval, disp, u_short, res_tex = _format_value(val, region.program_result_unit, precision, env)
                region.result = EvalResult(
                    ok=True,
                    value=jval,
                    display_value=disp,
                    unit=u_short,
                    latex=res_tex,
                    stdout=stdout_txt or None,
                )
            except Exception as exc:
                region.result = EvalResult(ok=False, error=str(exc))
            continue

        if region.kind == "plot":
            try:
                series, svg, plot_grid = evaluate_plot_region(region, _eval_helper, env)
                disp = (
                    f"{region.plot_type} grid"
                    if plot_grid is not None
                    else f"{len(series)} curve(s)"
                )
                region.result = EvalResult(
                    ok=True,
                    display_value=disp,
                    plot_svg=svg,
                    plot_series=series or None,
                    plot_grid=plot_grid,
                )
            except Exception as exc:
                region.result = EvalResult(ok=False, error=str(exc))
            continue

    return ws


def _try_float(val: Any) -> Any:
    try:
        return float(str(val).replace(",", ".").strip())
    except Exception:
        return val

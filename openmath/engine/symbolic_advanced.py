"""Advanced symbolic calculus (ODEs, Jacobian, Hessian, Taylor), Fourier series,
HiGHS linear programming, and statistical nonlinear curve fitting.

Built strictly on SymPy (BSD-3), NumPy (BSD-3), and SciPy (BSD-3) with Pint
physical-unit support and zero GPL dependencies.

Functions:
- `dsolve_ode(eq_str, func_name="y", var_name="x", ics=None)` — symbolic 1st/2nd-order ODE solver
- `jacobian(exprs, vars_list, point=None)` — symbolic or numeric Jacobian matrix
- `hessian(expr, vars_list, point=None)` — symbolic or numeric Hessian matrix
- `taylor_series(expr, var="x", x0=0, order=6)` — truncated Taylor polynomial
- `fourier_coeffs(fn, T, n_harm=5)` — `[k, a_k, b_k, amp_k]` real Fourier series table (Pint-aware)
- `linprog_solve(c, A_ub, b_ub, bounds=None, A_eq=None, b_eq=None, maximize=False)` — HiGHS LP solver
- `linprog_x(res)`, `linprog_val(res)` — solution vector and objective value accessors
- `curve_fit_stats(fn, vx, vy, p0)` — `[params, std_errors, R2]` via `scipy.optimize.curve_fit`
"""

from __future__ import annotations

import ast
import builtins
import math
import re
from typing import Any, Callable

import numpy as np
import pint
import sympy as sp
from scipy import optimize as sp_opt

from openmath.units import get_ureg


def _strip_scalar(val: Any) -> float:
    if isinstance(val, pint.Quantity):
        if val.dimensionless:
            return float(val.to(get_ureg().dimensionless).magnitude)
        return float(val.magnitude)
    return float(val)


def _to_flat_list(val: Any) -> list[Any]:
    if isinstance(val, pint.Quantity):
        mag = val.magnitude
        if isinstance(mag, np.ndarray):
            return [get_ureg().Quantity(float(x), val.units) for x in mag.ravel()]
        return [val]
    if isinstance(val, np.ndarray):
        return [x.item() if isinstance(x, np.generic) else x for x in val.ravel()]
    if isinstance(val, (list, tuple)):
        out: list[Any] = []
        for item in val:
            if isinstance(item, (list, tuple)) and len(item) == 1:
                out.append(item[0])
            else:
                out.append(item)
        return out
    return [val]


_MAX_SYM_EXPR_CHARS = 16_384
_MAX_SYM_AST_NODES = 1_024
_MAX_SYM_CONST_EXP = 10_000
_ALLOWED_SYM_BUILTINS = frozenset(
    {"True", "False", "None", "abs", "min", "max", "round", "sum", "int", "float", "complex"}
)
_ALLOWED_SYM_AST_TYPES = (
    ast.Expression,
    ast.Load,
    ast.Constant,
    ast.Name,
    ast.BinOp,
    ast.UnaryOp,
    ast.Compare,
    ast.List,
    ast.Tuple,
    ast.Subscript,
    ast.Slice,
    ast.Call,
    ast.keyword,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.MatMult,
    ast.UAdd,
    ast.USub,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
)


def _validate_symbolic_ast(src: str, locals_map: dict[str, Any] | None = None) -> None:
    """Validate a symbolic expression AST before passing it to SymPy (blocks eval/RCE/DoS)."""
    if len(src) > _MAX_SYM_EXPR_CHARS:
        raise ValueError(f"Symbolic expression exceeds {_MAX_SYM_EXPR_CHARS} characters limit.")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Invalid symbolic expression syntax: {exc.msg}") from exc

    nodes = list(ast.walk(tree))
    if len(nodes) > _MAX_SYM_AST_NODES:
        raise ValueError(f"Symbolic expression too complex ({len(nodes)} > {_MAX_SYM_AST_NODES} AST nodes).")

    builtin_names = builtins.__dict__
    loc = locals_map or {}

    for node in nodes:
        # Python 3.8 compatibility should ast.Index appear (no-op on 3.11+)
        if not isinstance(node, _ALLOWED_SYM_AST_TYPES):
            raise ValueError(f"Disallowed construct '{type(node).__name__}' in symbolic CAS sandbox.")
        if isinstance(node, ast.Constant):
            val = node.value
            if isinstance(val, bool) or val is None:
                continue
            if isinstance(val, (int, float, complex)):
                continue
            if isinstance(val, str) and len(val) <= 64 and "__" not in val:
                continue
            raise ValueError(f"Disallowed literal in symbolic CAS sandbox: {type(val).__name__}")
        elif isinstance(node, ast.Name):
            ident = node.id
            if ident.startswith("_") and ident != "__om_sym_idx__":
                raise ValueError(f"Disallowed private identifier '{ident}' in symbolic CAS sandbox.")
            if ident in builtin_names and ident not in _ALLOWED_SYM_BUILTINS and ident not in loc:
                raise ValueError(f"Disallowed builtin identifier '{ident}' in symbolic CAS sandbox.")
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ValueError("Only direct mathematical function calls are allowed in symbolic CAS sandbox.")
            for kw in node.keywords:
                if kw.arg is None or kw.arg.startswith("_"):
                    raise ValueError("Disallowed keyword argument in symbolic CAS sandbox.")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            rhs = node.right
            exp_num: float | None = None
            if isinstance(rhs, ast.Constant) and isinstance(rhs.value, (int, float)) and not isinstance(rhs.value, bool):
                exp_num = abs(float(rhs.value))
            elif (
                isinstance(rhs, ast.UnaryOp)
                and isinstance(rhs.op, (ast.USub, ast.UAdd))
                and isinstance(rhs.operand, ast.Constant)
                and isinstance(rhs.operand.value, (int, float))
                and not isinstance(rhs.operand.value, bool)
            ):
                exp_num = abs(float(rhs.operand.value))
            if exp_num is not None and exp_num > _MAX_SYM_CONST_EXP:
                raise ValueError(f"Symbolic exponent magnitude exceeds sandbox limit ({_MAX_SYM_CONST_EXP}).")


def safe_sympify(expr: Any, locals: dict[str, Any] | None = None) -> Any:
    """Safely parse an expression into SymPy after strict AST whitelist validation."""
    if isinstance(expr, sp.Basic):
        return expr
    if isinstance(expr, (int, float, complex, np.number)) and not isinstance(expr, bool):
        return sp.sympify(expr)
    s = str(expr).strip()
    if not s:
        raise ValueError("Symbolic expression must not be empty.")
    s_norm = s.replace("^", "**").replace("π", "pi").replace("·", "*").replace("−", "-")
    _validate_symbolic_ast(s_norm, locals)
    return sp.sympify(s_norm, locals=locals)


def _sym_parse(expr: Any, extra_locals: dict[str, Any] | None = None) -> sp.Expr:
    if isinstance(expr, sp.Basic):
        return expr
    s = str(expr).strip()
    s = s.replace("^", "**").replace("π", "pi").replace("·", "*").replace("−", "-")
    loc: dict[str, Any] = {
        "pi": sp.pi,
        "e": sp.E,
        "e_const": sp.E,
        "E": sp.E,
        "sin": sp.sin,
        "cos": sp.cos,
        "tan": sp.tan,
        "asin": sp.asin,
        "acos": sp.acos,
        "atan": sp.atan,
        "sinh": sp.sinh,
        "cosh": sp.cosh,
        "tanh": sp.tanh,
        "exp": sp.exp,
        "ln": sp.log,
        "log": lambda x, b=10: sp.log(x, b),
        "sqrt": sp.sqrt,
        "abs": sp.Abs,
    }
    if extra_locals:
        loc.update(extra_locals)
    return safe_sympify(s, locals=loc)


def _substitute_point(mat: sp.Matrix, syms: list[sp.Symbol], point: Any) -> np.ndarray:
    subs: dict[sp.Symbol, float] = {}
    if isinstance(point, dict):
        for sym in syms:
            key = str(sym)
            if key in point:
                v = point[key]
                subs[sym] = float(v.to_base_units().magnitude if isinstance(v, pint.Quantity) else v)
    else:
        vals = _to_flat_list(point)
        if len(vals) != len(syms):
            raise ValueError(f"Point dimension {len(vals)} does not match {len(syms)} variables.")
        for sym, v in zip(syms, vals):
            subs[sym] = float(v.to_base_units().magnitude if isinstance(v, pint.Quantity) else v)
    eval_mat = mat.subs(subs).evalf()
    return np.array(eval_mat.tolist(), dtype=float)


# --- 1. Symbolic ODE Solver (`dsolve_ode`) ---


def dsolve_ode(
    eq_str: Any,
    func_name: str = "y",
    var_name: str = "x",
    ics: Any = None,
) -> sp.Basic:
    """Symbolically solve a 1st or 2nd order ODE via `sympy.dsolve`.

    Accepts intuitive notation such as:
    - `"y''(x) + 4*y(x) = 0"`
    - `"y' + 2*y == exp(-x)"`
    - `"d2y/dx2 + 3*dy/dx + 2*y = 0"`
    Optional initial conditions `ics`: dict `{"y(0)": 1, "y'(0)": 0}` or string `"y(0)=1, y'(0)=0"`.
    """
    fn_s = str(func_name).strip()
    var_s = str(var_name).strip()
    x = sp.Symbol(var_s)
    y = sp.Function(fn_s)

    s = str(eq_str).strip().replace("^", "**").replace("π", "pi").replace("−", "-")
    # Normalize derivatives: d2y/dx2, y''(x), y'', dy/dx, y'(x), y'
    s = re.sub(rf"\bd2{re.escape(fn_s)}\s*/\s*d{re.escape(var_s)}2\b", f"Derivative({fn_s}({var_s}), {var_s}, 2)", s)
    s = re.sub(rf"\bd{re.escape(fn_s)}\s*/\s*d{re.escape(var_s)}\b", f"Derivative({fn_s}({var_s}), {var_s})", s)
    s = re.sub(rf"\b{re.escape(fn_s)}''\s*\(\s*{re.escape(var_s)}\s*\)", f"Derivative({fn_s}({var_s}), {var_s}, 2)", s)
    s = re.sub(rf"\b{re.escape(fn_s)}''(?!\w)", f"Derivative({fn_s}({var_s}), {var_s}, 2)", s)
    s = re.sub(rf"\b{re.escape(fn_s)}'\s*\(\s*{re.escape(var_s)}\s*\)", f"Derivative({fn_s}({var_s}), {var_s})", s)
    s = re.sub(rf"\b{re.escape(fn_s)}'(?!\w)", f"Derivative({fn_s}({var_s}), {var_s})", s)
    # Replace bare `y` (not followed by `(`) with `y(x)`
    s = re.sub(rf"\b{re.escape(fn_s)}\b(?!\s*\()", f"{fn_s}({var_s})", s)

    extra = {var_s: x, fn_s: y, "Derivative": sp.Derivative}
    if "==" in s:
        lhs_s, rhs_s = s.split("==", 1)
        ode_eq = sp.Eq(_sym_parse(lhs_s, extra), _sym_parse(rhs_s, extra))
    elif "=" in s:
        lhs_s, rhs_s = s.split("=", 1)
        ode_eq = sp.Eq(_sym_parse(lhs_s, extra), _sym_parse(rhs_s, extra))
    else:
        ode_eq = sp.Eq(_sym_parse(s, extra), 0)

    sym_ics: dict[Any, Any] | None = None
    if ics is not None:
        sym_ics = {}
        pairs: list[tuple[str, Any]] = []
        if isinstance(ics, dict):
            pairs = list(ics.items())
        elif isinstance(ics, str):
            for part in ics.split(","):
                if "=" in part:
                    k_p, v_p = part.split("=", 1)
                    pairs.append((k_p.strip(), v_p.strip()))
        for k_str, v_val in pairs:
            ks = str(k_str).strip()
            m1 = re.match(rf"^{re.escape(fn_s)}'\s*\((.+)\)$", ks)
            m0 = re.match(rf"^{re.escape(fn_s)}\s*\((.+)\)$", ks)
            rhs_sym = _sym_parse(v_val, extra) if isinstance(v_val, str) else sp.sympify(v_val)
            if m1:
                x0 = _sym_parse(m1.group(1), extra)
                sym_ics[sp.Derivative(y(x), x).subs(x, x0)] = rhs_sym
            elif m0:
                x0 = _sym_parse(m0.group(1), extra)
                sym_ics[y(x0)] = rhs_sym

    sol = sp.dsolve(ode_eq, y(x), ics=sym_ics) if sym_ics else sp.dsolve(ode_eq, y(x))
    if isinstance(sol, list):
        sol = sol[0]
    return sol.rhs if isinstance(sol, sp.Equality) else sol


# --- 2. Jacobian & Hessian Matrices ---


def jacobian(exprs: Any, vars_list: Any, point: Any = None) -> Any:
    """Compute Jacobian matrix d(exprs)/d(vars), symbolically or evaluated at `point`."""
    e_list = _to_flat_list(exprs)
    v_list = [str(v).strip() for v in _to_flat_list(vars_list)]
    syms = [sp.Symbol(v) for v in v_list]
    extra = {v: s for v, s in zip(v_list, syms)}
    sym_exprs = [_sym_parse(e, extra) for e in e_list]
    j_mat = sp.Matrix(sym_exprs).jacobian(syms)
    if point is not None:
        return _substitute_point(j_mat, syms, point)
    return sp.ImmutableDenseMatrix(j_mat)


def hessian(expr: Any, vars_list: Any, point: Any = None) -> Any:
    """Compute Hessian matrix d^2(expr)/(d_i d_j), symbolically or evaluated at `point`."""
    v_list = [str(v).strip() for v in _to_flat_list(vars_list)]
    syms = [sp.Symbol(v) for v in v_list]
    extra = {v: s for v, s in zip(v_list, syms)}
    sym_f = _sym_parse(expr, extra)
    h_mat = sp.hessian(sym_f, syms)
    if point is not None:
        return _substitute_point(h_mat, syms, point)
    return sp.ImmutableDenseMatrix(h_mat)


# --- 3. Taylor Series Expansion ---


def taylor_series(expr: Any, var: str = "x", x0: Any = 0, order: Any = 6) -> sp.Basic:
    """Compute truncated Taylor series expansion of `expr` around `x0` up to `order` (exclusive O(x^order))."""
    var_s = str(var).strip()
    x = sp.Symbol(var_s)
    f = _sym_parse(expr, {var_s: x})
    x0_sym = _sym_parse(x0, {var_s: x}) if isinstance(x0, str) else sp.sympify(_strip_scalar(x0))
    n_ord = max(1, min(int(round(_strip_scalar(order))), 30))
    return sp.series(f, x, x0_sym, n=n_ord).removeO()


# --- 4. Numerical Fourier Series Coefficients ---


def fourier_coeffs(fn: Callable[[Any], Any], T: Any, n_harm: Any = 5) -> Any:
    """Compute real Fourier series coefficients `[k, a_k, b_k, amp_k]` for k = 0..n_harm on period `T`.

    Convention: f(t) ~ a_0/2 + sum_{k=1..n} (a_k cos(2*pi*k*t/T) + b_k sin(2*pi*k*t/T)),
    with `amp_0 = |a_0 / 2|` and `amp_k = sqrt(a_k^2 + b_k^2)` for k >= 1.
    Supports Pint physical units on both period `T` and signal output `fn(t)`.
    """
    if not callable(fn):
        raise TypeError("fourier_coeffs expects a callable function as its first argument.")
    ureg = get_ureg()
    t_unit = T.units if isinstance(T, pint.Quantity) else None
    t_mag = float(T.magnitude) if isinstance(T, pint.Quantity) else float(T)
    if t_mag <= 0.0:
        raise ValueError("fourier_coeffs requires period T > 0.")

    nh = max(0, min(int(round(_strip_scalar(n_harm))), 500))
    n_grid = max(2048, 32 * (nh + 1))
    # Uniform periodic grid [0, T) for spectral-accuracy trapezoidal / FFT integration
    t_arr = np.linspace(0.0, t_mag, n_grid, endpoint=False)
    t_in = ureg.Quantity(t_arr, t_unit) if t_unit is not None else t_arr

    out_unit: pint.Unit | None = None
    y_vals: np.ndarray | None = None
    try:
        raw_vec = fn(t_in)
        if isinstance(raw_vec, pint.Quantity):
            out_unit = raw_vec.units
            cand = np.asarray(raw_vec.magnitude, dtype=float)
        else:
            cand = np.asarray(raw_vec, dtype=float)
        if cand.ndim == 1 and cand.size == n_grid:
            y_vals = cand
    except Exception:
        y_vals = None

    if y_vals is None:
        buf = np.empty(n_grid, dtype=float)
        for idx, tv in enumerate(t_arr):
            arg = ureg.Quantity(float(tv), t_unit) if t_unit is not None else float(tv)
            val = fn(arg)
            if isinstance(val, pint.Quantity):
                if out_unit is None:
                    out_unit = val.units
                buf[idx] = float(val.to(out_unit).magnitude)
            else:
                buf[idx] = float(val)
        y_vals = buf

    # Real FFT gives exact periodic discrete Fourier coefficients in O(N log N)
    fft_c = np.fft.rfft(y_vals) / n_grid
    rows = np.zeros((nh + 1, 4), dtype=float)
    a0 = 2.0 * float(np.real(fft_c[0]))
    rows[0] = [0.0, a0, 0.0, abs(0.5 * a0)]
    for k in range(1, nh + 1):
        ak = 2.0 * float(np.real(fft_c[k]))
        bk = -2.0 * float(np.imag(fft_c[k]))
        amp = math.hypot(ak, bk)
        rows[k] = [float(k), ak, bk, amp]
    return rows


# --- 5. Linear Programming (SciPy HiGHS) ---


def linprog_solve(
    c: Any,
    A_ub: Any = None,
    b_ub: Any = None,
    bounds: Any = None,
    A_eq: Any = None,
    b_eq: Any = None,
    maximize: Any = False,
) -> dict[str, Any]:
    """Solve linear program min c^T x (or max if maximize=True) via SciPy HiGHS."""
    c_arr = np.asarray([_strip_scalar(v) for v in _to_flat_list(c)], dtype=float)
    is_max = bool(maximize)
    c_opt = -c_arr if is_max else c_arr

    def _mat_opt(m: Any) -> np.ndarray | None:
        if m is None:
            return None
        raw = m.magnitude if isinstance(m, pint.Quantity) else m
        arr = np.asarray(raw, dtype=object)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        out = np.zeros(arr.shape, dtype=float)
        for r_i in range(arr.shape[0]):
            for c_i in range(arr.shape[1]):
                out[r_i, c_i] = _strip_scalar(arr[r_i, c_i])
        return out

    def _vec_opt(v: Any) -> np.ndarray | None:
        if v is None:
            return None
        return np.asarray([_strip_scalar(x) for x in _to_flat_list(v)], dtype=float)

    a_ub_m = _mat_opt(A_ub)
    b_ub_v = _vec_opt(b_ub)
    a_eq_m = _mat_opt(A_eq)
    b_eq_v = _vec_opt(b_eq)

    parsed_bounds: Any = (0.0, None)
    if bounds is not None:
        if isinstance(bounds, (list, tuple)) and len(bounds) == 2 and not isinstance(bounds[0], (list, tuple, np.ndarray)):
            lo = None if bounds[0] is None else _strip_scalar(bounds[0])
            hi = None if bounds[1] is None else _strip_scalar(bounds[1])
            parsed_bounds = (lo, hi)
        else:
            b_list = []
            for row in bounds:
                lo = None if row[0] is None else _strip_scalar(row[0])
                hi = None if row[1] is None else _strip_scalar(row[1])
                b_list.append((lo, hi))
            parsed_bounds = b_list

    res = sp_opt.linprog(
        c_opt,
        A_ub=a_ub_m,
        b_ub=b_ub_v,
        A_eq=a_eq_m,
        b_eq=b_eq_v,
        bounds=parsed_bounds,
        method="highs",
    )
    if not res.success:
        raise RuntimeError(f"linprog_solve failed (status={res.status}): {res.message}")

    obj_val = float(-res.fun if is_max else res.fun)
    return {
        "kind": "linprog",
        "x": [float(v) for v in res.x],
        "fun": obj_val,
        "success": True,
        "status": int(res.status),
        "message": str(res.message),
    }


def linprog_x(res: Any) -> np.ndarray:
    if not isinstance(res, dict) or "x" not in res:
        raise TypeError("linprog_x expects a result returned by linprog_solve(...).")
    return np.asarray(res["x"], dtype=float)


def linprog_val(res: Any) -> float:
    if not isinstance(res, dict) or "fun" not in res:
        raise TypeError("linprog_val expects a result returned by linprog_solve(...).")
    return float(res["fun"])


# --- 6. Nonlinear Curve Fitting with Statistics (`curve_fit_stats`) ---


def curve_fit_stats(
    fn: Callable[..., Any],
    vx: Any,
    vy: Any,
    p0: Any,
) -> list[Any]:
    """Nonlinear least-squares fit via `scipy.optimize.curve_fit`.

    Returns JSON-serializable `[params, std_errors, R2]`.
    """
    if not callable(fn):
        raise TypeError("curve_fit_stats expects a callable model function `fn(x, p1, p2, ...)`.")
    x_arr = np.asarray(vx.magnitude if isinstance(vx, pint.Quantity) else vx, dtype=float).ravel()
    y_arr = np.asarray(vy.magnitude if isinstance(vy, pint.Quantity) else vy, dtype=float).ravel()
    p0_arr = np.asarray([_strip_scalar(p) for p in _to_flat_list(p0)], dtype=float)

    def _model(x_vec: np.ndarray, *params: float) -> np.ndarray:
        try:
            out = fn(x_vec, *params)
            arr = np.asarray(out.magnitude if isinstance(out, pint.Quantity) else out, dtype=float)
            if arr.shape == x_vec.shape:
                return arr
        except Exception:
            pass
        return np.array(
            [_strip_scalar(fn(float(xi), *params)) for xi in x_vec],
            dtype=float,
        )

    popt, pcov = sp_opt.curve_fit(_model, x_arr, y_arr, p0=p0_arr, maxfev=5000)
    perr = np.sqrt(np.maximum(np.diag(pcov), 0.0))
    y_pred = _model(x_arr, *popt)
    ss_res = float(np.sum((y_arr - y_pred) ** 2))
    ss_tot = float(np.sum((y_arr - np.mean(y_arr)) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-15 else 1.0
    return [[float(v) for v in popt], [float(v) for v in perr], float(r2)]


def make_symbolic_advanced_builtins() -> dict[str, Any]:
    """Return advanced symbolic calculus, Fourier, LP, and curve-fit built-ins."""
    return {
        "dsolve_ode": dsolve_ode,
        "jacobian": jacobian,
        "hessian": hessian,
        "taylor_series": taylor_series,
        "fourier_coeffs": fourier_coeffs,
        "linprog_solve": linprog_solve,
        "linprog_x": linprog_x,
        "linprog_val": linprog_val,
        "curve_fit_stats": curve_fit_stats,
    }

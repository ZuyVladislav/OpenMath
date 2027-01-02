"""High-precision symbolic reduction and adaptive-dps mpmath evaluation helpers.

Restores fundamental mathematical invariances across Solve Block (`Find`, `Minimize`,
`Maximize`, `Odesolve`) and `root()`:
- Shift invariance: algebraic cancellation of arbitrary constant shifts (`10^k`, `C - C`)
  via exact Rational SymPy parsing before numerical tolerance checks.
- Underflow/cancellation immunity: `mpmath` evaluation with adaptive `dps` so
  float64 underflow (`exp(-1000) == 0.0`) or cancellation (`(10^16 + x^2 + 1) - 10^16 == 0.0`)
  can never masquerade as a real root or zero residual.
- Localized-feature extraction for ODE right-hand sides (`exp(-((t - c)*w)^2)`, `abs(t - c)`,
  `Heaviside(t - c)`, piecewise/step transitions) to guide adaptive step refinement.

Zero GPL dependencies (SymPy BSD-3-Clause, mpmath BSD-3-Clause, Pint BSD-3-Clause).
"""

from __future__ import annotations

import ast
from decimal import Decimal, InvalidOperation
import io
import math
import re
import tokenize
from typing import Any

import mpmath
import numpy as np
import pint
import sympy as sp

from openmath.units import get_ureg

_UNICODE_OP_MAP = str.maketrans(
    {
        "−": "-",
        "–": "-",
        "—": "-",
        "·": "*",
        "×": "*",
        "÷": "/",
        "π": "pi",
        "²": "**2",
        "³": "**3",
    }
)

_DISALLOWED_SYMPY_CONSTRUCTS = (
    "{",
    "}",
    '"',
    "'",
    ":=",
    "if_expr",
    "if_cond",
    "matrix",
    "mrange",
    "summation",
    "mproduct",
    "integral",
    "deriv",
    "limit",
    "root",
    "lsolve",
    "PropsSI",
)

_NUM_EXP_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")


def _exact_rational_from_token(tok: str) -> sp.Rational:
    """Convert any decimal or scientific numeric literal string into an exact SymPy Rational."""
    s = tok.strip().replace("_", "")
    try:
        dec = Decimal(s)
        if not dec.is_finite():
            raise ValueError(f"Non-finite literal: {tok}")
        sign, digits, exp = dec.as_tuple()
        int_val = 0
        for d in digits:
            int_val = int_val * 10 + d
        if sign:
            int_val = -int_val
        if isinstance(exp, int):
            if exp >= 0:
                if exp > 2000:
                    raise ValueError("Exponent too large for exact integer expansion")
                return sp.Integer(int_val) * (sp.Integer(10) ** exp)
            if -exp > 2000:
                raise ValueError("Negative exponent too large for exact rational")
            return sp.Rational(int_val, 10 ** (-exp))
    except (InvalidOperation, ValueError):
        pass
    return sp.Rational(s)


def _float_to_exact_rational(val: float) -> sp.Rational:
    """Convert a finite IEEE-754 float to its exact Rational value."""
    if not math.isfinite(val):
        raise ValueError(f"Non-finite float: {val}")
    if val == 0.0:
        return sp.Integer(0)
    num, den = float(val).as_integer_ratio()
    return sp.Rational(num, den)


def _is_offset_unit(q: pint.Quantity) -> bool:
    u_str = str(q.units)
    return any(tok in u_str for tok in ("degree_Celsius", "degree_Fahrenheit", "degC", "degF"))


def _translate_to_exact_py_expr(expr_str: str) -> str | None:
    """Translate an OpenMath expression string to Python AST source with exact Rational literals."""
    s = (expr_str or "").strip()
    if not s or len(s) > 4000:
        return None
    for bad in _DISALLOWED_SYMPY_CONSTRUCTS:
        if bad in s:
            return None
    s = s.translate(_UNICODE_OP_MAP)
    s = s.replace("^", "**")
    # Tokenize and wrap every numeric literal in _R('...') so Python never parses floats into IEEE-754
    out_parts: list[str] = []
    try:
        tok_iter = tokenize.generate_tokens(io.StringIO(s).readline)
        for tok_type, tok_str, _, _, _ in tok_iter:
            if tok_type == tokenize.ENDMARKER:
                break
            if tok_type in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
                continue
            if tok_type == tokenize.NUMBER:
                low = tok_str.lower()
                if low.endswith(("j", "i")):
                    return None
                if _NUM_EXP_RE.match(tok_str):
                    out_parts.append(f"_R({tok_str!r})")
                else:
                    return None
            else:
                out_parts.append(tok_str)
    except (tokenize.TokenError, IndentationError):
        return None
    return " ".join(out_parts)


class _OmRound(sp.Function):
    """Exact symbolic wrapper for OpenMath/Python `round(x[, n])` preserving algebraic identities like `0*round(x) = 0`."""

    is_real = True

    @classmethod
    def eval(cls, *args: sp.Expr) -> sp.Expr | None:
        if len(args) not in (1, 2):
            raise ValueError("round() expects 1 or 2 arguments")
        if all(a.is_number and not a.free_symbols for a in args):
            try:
                x_val = args[0]
                n_dig = int(args[1]) if len(args) == 2 else 0
                if x_val.is_Rational:
                    scale = sp.Integer(10) ** n_dig if n_dig >= 0 else sp.Rational(1, 10 ** (-n_dig))
                    scaled = x_val * scale
                    # Python round-half-to-even on exact Rational
                    p, q = int(scaled.p), int(scaled.q)
                    quot, rem = divmod(abs(p), q)
                    twice_rem = 2 * rem
                    if twice_rem > q or (twice_rem == q and (quot % 2 == 1)):
                        quot += 1
                    res_int = -quot if p < 0 else quot
                    return sp.Integer(res_int) / scale
            except Exception:
                pass
        return None

    def _eval_evalf(self, prec: int) -> sp.Expr:
        x_f = self.args[0]._eval_evalf(prec)
        if x_f is None or not x_f.is_Number:
            return self
        n_dig = 0
        if len(self.args) == 2:
            n_f = self.args[1]._eval_evalf(prec)
            if n_f is None or not n_f.is_Number:
                return self
            n_dig = int(round(float(n_f)))
        dps = max(30, int(prec * 0.30103) + 10)
        with mpmath.workdps(dps):
            xm = mpmath.mpf(str(x_f))
            scale = mpmath.mpf(10) ** n_dig
            y = xm * scale
            # Round half to even in mpmath
            fl = mpmath.floor(y)
            frac = y - fl
            half = mpmath.mpf("0.5")
            if frac > half:
                ri = fl + 1
            elif frac < half:
                ri = fl
            else:
                ri = fl if (int(fl) % 2 == 0) else (fl + 1)
            res_m = ri / scale
            return sp.Float(mpmath.nstr(res_m, dps), dps)


class _OmTrunc(sp.Function):
    """Exact symbolic wrapper for `trunc(x)` preserving algebraic cancellation."""

    is_real = True

    @classmethod
    def eval(cls, x: sp.Expr) -> sp.Expr | None:
        if x.is_number and not x.free_symbols:
            try:
                if x.is_Rational:
                    p, q = int(x.p), int(x.q)
                    return sp.Integer(int(p / q))
            except Exception:
                pass
        return None

    def _eval_evalf(self, prec: int) -> sp.Expr:
        x_f = self.args[0]._eval_evalf(prec)
        if x_f is None or not x_f.is_Number:
            return self
        dps = max(30, int(prec * 0.30103) + 10)
        with mpmath.workdps(dps):
            xm = mpmath.mpf(str(x_f))
            tr = mpmath.floor(xm) if xm >= 0 else mpmath.ceil(xm)
            return sp.Float(mpmath.nstr(tr, dps), dps)


def _sympy_mean(*args: sp.Expr) -> sp.Expr:
    if not args:
        raise ValueError("mean() requires at least 1 argument")
    return sp.Add(*args) / sp.Integer(len(args))


def _build_sympy_funcs(allow_e_const: bool) -> dict[str, Any]:
    funcs: dict[str, Any] = {
        "_R": _exact_rational_from_token,
        "pi": sp.pi,
        "e_const": sp.E,
        "sin": sp.sin,
        "Sin": sp.sin,
        "cos": sp.cos,
        "Cos": sp.cos,
        "tan": sp.tan,
        "Tan": sp.tan,
        "sec": sp.sec,
        "csc": sp.csc,
        "cot": sp.cot,
        "asin": sp.asin,
        "acos": sp.acos,
        "atan": sp.atan,
        "asec": sp.asec,
        "acsc": sp.acsc,
        "acot": sp.acot,
        "atan2": sp.atan2,
        "sinh": sp.sinh,
        "cosh": sp.cosh,
        "tanh": sp.tanh,
        "sech": sp.sech,
        "csch": sp.csch,
        "coth": sp.coth,
        "asinh": sp.asinh,
        "acosh": sp.acosh,
        "atanh": sp.atanh,
        "exp": sp.exp,
        "Exp": sp.exp,
        "ln": sp.log,
        "Ln": sp.log,
        "log": lambda v: sp.log(v, 10),
        "Log": lambda v: sp.log(v, 10),
        "log10": lambda v: sp.log(v, 10),
        "log2": lambda v: sp.log(v, 2),
        "sqrt": sp.sqrt,
        "Sqrt": sp.sqrt,
        "cbrt": lambda v: sp.real_root(v, 3),
        "abs": sp.Abs,
        "Abs": sp.Abs,
        "min": sp.Min,
        "Min": sp.Min,
        "max": sp.Max,
        "Max": sp.Max,
        "Re": sp.re,
        "Im": sp.im,
        "sign": sp.sign,
        "floor": sp.floor,
        "Floor": sp.floor,
        "ceil": sp.ceiling,
        "Ceil": sp.ceiling,
        "round": _OmRound,
        "Round": _OmRound,
        "trunc": _OmTrunc,
        "Trunc": _OmTrunc,
        "mod": sp.Mod,
        "Mod": sp.Mod,
        "mean": _sympy_mean,
        "Mean": _sympy_mean,
        "sinc": sp.sinc,
        "Sinc": sp.sinc,
        "hypot": lambda a, b: sp.sqrt(a**2 + b**2),
        "Heaviside": sp.Heaviside,
        "Phi": sp.Heaviside,
        "erf": sp.erf,
        "erfc": sp.erfc,
        "gamma": sp.gamma,
    }
    if allow_e_const:
        funcs["e"] = sp.E
    return funcs


class _AstToSympy(ast.NodeVisitor):
    """Safe, zero-eval AST -> SymPy converter with exact Rational literals."""

    def __init__(
        self,
        funcs: dict[str, Any],
        symbols_map: dict[str, sp.Symbol],
        *,
        env: dict[str, Any] | None = None,
        call_depth: int = 0,
    ) -> None:
        self.funcs = funcs
        self.symbols_map = symbols_map
        self.env = env
        self.call_depth = call_depth

    def visit_Expression(self, node: ast.Expression) -> sp.Expr:
        return self.visit(node.body)

    def visit_BinOp(self, node: ast.BinOp) -> sp.Expr:
        left = self.visit(node.left)
        right = self.visit(node.right)
        op = node.op
        if isinstance(op, ast.Add):
            return left + right
        if isinstance(op, ast.Sub):
            return left - right
        if isinstance(op, ast.Mult):
            return left * right
        if isinstance(op, ast.Div):
            return left / right
        if isinstance(op, ast.Pow):
            # Guard against huge integer power expansion like 10**(10**9)
            if isinstance(right, sp.Integer) and abs(int(right)) > 1000:
                if isinstance(left, sp.Integer) and abs(int(left)) > 1:
                    raise ValueError("Exponent too large")
            return left**right
        raise ValueError(f"Unsupported binary op: {type(op).__name__}")

    def visit_UnaryOp(self, node: ast.UnaryOp) -> sp.Expr:
        val = self.visit(node.operand)
        if isinstance(node.op, ast.UAdd):
            return val
        if isinstance(node.op, ast.USub):
            return -val
        raise ValueError(f"Unsupported unary op: {type(node.op).__name__}")

    def visit_Call(self, node: ast.Call) -> sp.Expr:
        if node.keywords or not isinstance(node.func, ast.Name):
            raise ValueError("Unsupported function call")
        fname = node.func.id
        if fname == "_R":
            if len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                return _exact_rational_from_token(node.args[0].value)
            raise ValueError("Malformed _R literal")
        # User-defined worksheet functions ALWAYS take precedence over built-ins (e.g. `sin(z) := z + 3`).
        if self.env is not None and fname in self.env:
            user_fn = self.env[fname]
            meta = getattr(user_fn, "_om_fn_meta", None)
            if isinstance(meta, tuple) and len(meta) == 3:
                if self.call_depth >= 6:
                    raise ValueError(f"User function '{fname}' recursion depth exceeded")
                pnames, body_str, fn_env = meta
                if isinstance(pnames, list) and len(pnames) == len(node.args) and isinstance(body_str, str):
                    args = [self.visit(a) for a in node.args]
                    merged_env = dict(fn_env) if isinstance(fn_env, dict) else {}
                    for pname in pnames:
                        merged_env.pop(pname, None)
                    body_sym = parse_exact_sympy(
                        body_str,
                        var_names=set(pnames),
                        env=merged_env,
                        _call_depth=self.call_depth + 1,
                    )
                    if body_sym is not None:
                        sub_p: dict[sp.Symbol, sp.Expr] = {}
                        for sym_b in list(body_sym.free_symbols):
                            if sym_b.name in pnames:
                                sub_p[sym_b] = args[pnames.index(sym_b.name)]
                            else:
                                ev_b = _env_symbol_to_exact(sym_b.name, merged_env)
                                if ev_b is None:
                                    raise ValueError(f"Unresolved closure symbol '{sym_b.name}'")
                                sub_p[sym_b] = ev_b
                        return body_sym.xreplace(sub_p)
                # Never silently fall back to built-in when a user override exists!
                raise ValueError(f"User-defined function '{fname}' cannot be symbolically inlined")
            if callable(user_fn):
                fn_mod = getattr(user_fn, "__module__", "") or ""
                if (
                    fn_mod
                    and not fn_mod.startswith("openmath.")
                    and fn_mod not in ("math", "cmath", "builtins", "numpy", "scipy")
                ):
                    raise ValueError(f"Custom callable '{fname}' overrides built-in")
        fn = self.funcs.get(fname)
        if fn is not None and callable(fn):
            args = [self.visit(a) for a in node.args]
            res = fn(*args)
            if not isinstance(res, sp.Expr):
                raise ValueError("Function did not yield SymPy Expr")
            return res
        raise ValueError(f"Unknown function '{fname}' for symbolic high-precision path")

    def visit_Subscript(self, node: ast.Subscript) -> sp.Expr:
        """Resolve constant index lookups on known arrays/matrices in `self.env` (e.g. `v[0, 0]`)."""
        if self.env is None or not isinstance(node.value, ast.Name):
            raise ValueError("Unsupported dynamic subscript")
        arr_name = node.value.id
        if arr_name in self.symbols_map or arr_name not in self.env:
            raise ValueError("Subscript target is not a fixed environment array")
        arr_val = self.env[arr_name]
        u_scale = sp.Integer(1)
        if isinstance(arr_val, pint.Quantity):
            if _is_offset_unit(arr_val):
                raise ValueError("Offset unit array unsupported")
            q1 = get_ureg().Quantity(1.0, arr_val.units)
            u_scale = _float_to_exact_rational(float(q1.to_base_units().magnitude))
            arr_raw = np.asarray(arr_val.magnitude, dtype=object)
        elif isinstance(arr_val, (np.ndarray, list, tuple)):
            arr_raw = np.asarray(arr_val, dtype=object)
        else:
            raise ValueError("Subscript target is not an array")
        orig = int(self.env.get("ORIGIN", 0) or 0)
        sl = node.slice
        idx_nodes = list(sl.elts) if isinstance(sl, ast.Tuple) else [sl]
        idxs: list[int] = []
        for idx_n in idx_nodes:
            idx_expr = self.visit(idx_n)
            if idx_expr.free_symbols or not idx_expr.is_Integer:
                raise ValueError("Non-constant subscript index")
            idxs.append(int(idx_expr) - orig)
        if any(i < 0 for i in idxs):
            raise ValueError("Subscript below ORIGIN")
        el: Any = arr_raw[tuple(idxs)] if len(idxs) > 1 else arr_raw[idxs[0]]
        if isinstance(el, np.generic):
            el = el.item()
        if isinstance(el, pint.Quantity):
            if _is_offset_unit(el):
                raise ValueError("Offset unit element")
            mag_e = el.to_base_units().magnitude
            el_sym = sp.Integer(int(mag_e)) if isinstance(mag_e, (int, np.integer)) else _float_to_exact_rational(float(mag_e))
            return el_sym
        if isinstance(el, (int, np.integer)):
            return sp.Integer(int(el)) * u_scale
        if isinstance(el, (float, np.floating)):
            return _float_to_exact_rational(float(el)) * u_scale
        raise ValueError("Unsupported array element type")

    def visit_Name(self, node: ast.Name) -> sp.Expr:
        name = node.id
        sym = self.symbols_map.get(name)
        if sym is not None:
            return sym
        # User-defined constants/variables in `env` ALWAYS take precedence over built-in pi/e (e.g. `pi := 3`).
        if self.env is not None and name in self.env:
            ev = self.env[name]
            if name == "pi":
                if (
                    isinstance(ev, (int, float, np.number))
                    and not isinstance(ev, bool)
                    and abs(float(ev) - math.pi) <= 1e-14
                ):
                    return sp.pi
                sym = sp.Symbol(name, real=True)
                self.symbols_map[name] = sym
                return sym
            if name in ("e", "e_const"):
                if (
                    isinstance(ev, (int, float, np.number))
                    and not isinstance(ev, bool)
                    and abs(float(ev) - math.e) <= 1e-14
                ):
                    return sp.E
                sym = sp.Symbol(name, real=True)
                self.symbols_map[name] = sym
                return sym
            sym = sp.Symbol(name, real=True)
            self.symbols_map[name] = sym
            return sym
        if name in self.funcs and not callable(self.funcs[name]):
            return self.funcs[name]
        sym = sp.Symbol(name, real=True)
        self.symbols_map[name] = sym
        return sym

    def generic_visit(self, node: ast.AST) -> sp.Expr:
        raise ValueError(f"Unsupported AST node: {type(node).__name__}")


def _has_large_int_power(expr: sp.Expr, limit: int = 12) -> bool:
    for node in sp.preorder_traversal(expr):
        if isinstance(node, sp.Pow) and node.exp.is_Integer:
            if abs(int(node.exp)) > limit and node.base.free_symbols:
                return True
    return False


def safe_algebraic_reduce(expr: sp.Expr) -> sp.Expr:
    """Cancel shifted constants and redundant additive terms without exponential blowup."""
    if expr is sp.S.Zero or expr == 0:
        return sp.Integer(0)
    try:
        ops = sp.count_ops(expr)
    except Exception:
        ops = 999
    if ops <= 180 and not _has_large_int_power(expr, limit=12):
        try:
            exp_e = sp.expand(expr)
            if sp.count_ops(exp_e) <= max(240, 3 * ops + 20):
                expr = exp_e
        except Exception:
            pass
    elif ops <= 400:
        try:
            expr = sp.expand_mul(expr)
        except Exception:
            pass
    try:
        if expr.is_rational_function() and sp.count_ops(expr) <= 120:
            c_e = sp.cancel(expr)
            if sp.count_ops(c_e) <= sp.count_ops(expr) + 15:
                expr = c_e
    except Exception:
        pass
    # Rewrite negative powers of cosh/sinh into overflow-safe sech/csch (`1/cosh(u)^2 -> sech(u)^2`)
    try:
        expr = expr.replace(
            lambda n: isinstance(n, sp.Pow) and isinstance(n.base, sp.cosh) and n.exp.is_number and float(n.exp) < 0,
            lambda n: sp.sech(n.base.args[0]) ** (-n.exp),
        ).replace(
            lambda n: isinstance(n, sp.Pow) and isinstance(n.base, sp.sinh) and n.exp.is_number and float(n.exp) < 0,
            lambda n: sp.csch(n.base.args[0]) ** (-n.exp),
        )
    except Exception:
        pass
    return expr


def parse_exact_sympy(
    expr_str: str,
    *,
    var_names: set[str] | None = None,
    env: dict[str, Any] | None = None,
    _call_depth: int = 0,
) -> sp.Expr | None:
    """Parse an OpenMath expression into an exact SymPy expression (Rational literals, no float64 loss)."""
    py_src = _translate_to_exact_py_expr(expr_str)
    if py_src is None:
        return None
    try:
        tree = ast.parse(py_src, mode="eval")
    except SyntaxError:
        return None
    vset = set(var_names or ())
    allow_e = "e" not in vset
    if allow_e and env is not None and "e" in env:
        ev = env["e"]
        if not (isinstance(ev, (int, float)) and abs(float(ev) - math.e) < 1e-12):
            allow_e = False
    funcs = _build_sympy_funcs(allow_e)
    syms: dict[str, sp.Symbol] = {vn: sp.Symbol(vn, real=True) for vn in vset}
    try:
        return _AstToSympy(funcs, syms, env=env, call_depth=_call_depth).visit(tree)
    except Exception:
        return None


def _env_symbol_to_exact(
    sym_name: str,
    env: dict[str, Any],
    *,
    ref_unit: pint.Unit | None = None,
) -> sp.Expr | None:
    """Convert a scalar parameter or unit from `env` to an exact SymPy value in consistent base/ref units."""
    ureg = get_ureg()
    if sym_name in env:
        val = env[sym_name]
        if isinstance(val, bool) or callable(val):
            return None
        if isinstance(val, pint.Quantity):
            if _is_offset_unit(val):
                return None
            mag = val.to_base_units().magnitude
            if isinstance(mag, (int, np.integer)):
                return sp.Integer(int(mag))
            if isinstance(mag, (float, np.floating)):
                return _float_to_exact_rational(float(mag))
            return None
        if isinstance(val, (int, np.integer)):
            return sp.Integer(int(val))
        if isinstance(val, (float, np.floating)):
            return _float_to_exact_rational(float(val))
        if isinstance(val, pint.Unit):
            try:
                q1 = ureg.Quantity(1.0, val)
                if _is_offset_unit(q1):
                    return None
                return _float_to_exact_rational(float(q1.to_base_units().magnitude))
            except Exception:
                return None
        return None
    return None


def extract_domain_denominators(expr: sp.Expr) -> list[sp.Expr]:
    """Collect variable-dependent denominators from an UN-CANCELLED SymPy expression.

    Preserves removable singularities like `(x - 1)^2 / (x - 1)` and poles of
    `tan`/`cot`/`sec`/`csc`/`coth`/`csch` that `sp.cancel` or algebraic rewrites might hide.
    """
    denoms: list[sp.Expr] = []
    seen: set[sp.Expr] = set()

    def _add(d: sp.Expr) -> None:
        if d.free_symbols and d not in seen:
            seen.add(d)
            denoms.append(d)

    for node in sp.preorder_traversal(expr):
        if isinstance(node, sp.Pow) and node.exp.is_number:
            try:
                if float(node.exp.evalf()) < 0:
                    _add(node.base)
            except Exception:
                pass
        elif isinstance(node, (sp.tan, sp.sec)):
            _add(sp.cos(node.args[0]))
        elif isinstance(node, (sp.cot, sp.csc)):
            _add(sp.sin(node.args[0]))
        elif isinstance(node, (sp.coth, sp.csch)):
            _add(sp.sinh(node.args[0]))
    return denoms


def build_reduced_diff_sympy_with_domain(
    lhs_str: str,
    rhs_str: str | None,
    *,
    var_names: set[str],
    env: dict[str, Any],
    var_units: dict[str, pint.Unit | None] | None = None,
    ref_unit: pint.Unit | None = None,
) -> tuple[sp.Expr, dict[str, sp.Symbol], float, list[sp.Expr]] | None:
    """Build algebraically reduced `lhs - rhs` plus original domain denominators in base SI units."""
    lhs_sym = parse_exact_sympy(lhs_str, var_names=var_names, env=env)
    if lhs_sym is None:
        return None
    if rhs_str is not None:
        rhs_sym = parse_exact_sympy(rhs_str, var_names=var_names, env=env)
        if rhs_sym is None:
            return None
        raw_diff = lhs_sym - rhs_sym
    else:
        raw_diff = lhs_sym

    raw_denoms = extract_domain_denominators(raw_diff)

    # Step 1: pure symbolic cancellation BEFORE parameter substitution (cancels `C - C`, `10^15*m - 10^15*m`, etc.)
    diff_sym = safe_algebraic_reduce(raw_diff)

    # Step 2: substitute known scalar parameters / units from `env`
    target_syms: dict[str, sp.Symbol] = {}
    subs_map: dict[sp.Symbol, sp.Expr] = {}
    ureg = get_ureg()

    all_syms: set[sp.Symbol] = set(diff_sym.free_symbols)
    for d in raw_denoms:
        all_syms.update(d.free_symbols)

    # Scaling factor for target variables with non-base units (so target values in their own units map to base units)
    v_units = var_units or {}
    for sym in list(all_syms):
        sname = sym.name
        if sname in var_names:
            target_syms[sname] = sym
            u_var = v_units.get(sname)
            if u_var is not None:
                q_var = ureg.Quantity(1.0, u_var)
                if _is_offset_unit(q_var):
                    return None
                u_fac = _float_to_exact_rational(float(q_var.to_base_units().magnitude))
                if u_fac != 1:
                    subs_map[sym] = sym * u_fac
            continue
        exact_v = _env_symbol_to_exact(sname, env, ref_unit=ref_unit)
        if exact_v is None:
            if sym in diff_sym.free_symbols:
                return None
            continue
        subs_map[sym] = exact_v

    denoms_sub: list[sp.Expr] = []
    if subs_map:
        try:
            diff_sym = diff_sym.xreplace(subs_map)
            diff_sym = safe_algebraic_reduce(diff_sym)
            for d in raw_denoms:
                d_s = d.xreplace(subs_map)
                if d_s.free_symbols and all(s.name in var_names for s in d_s.free_symbols):
                    denoms_sub.append(d_s)
        except Exception:
            return None
    else:
        denoms_sub = [d for d in raw_denoms if d.free_symbols and all(s.name in var_names for s in d.free_symbols)]

    # Compute base-unit scale factor for ref_unit so callers can convert base residual to ref_unit
    ref_scale = 1.0
    if ref_unit is not None:
        try:
            q_ref = ureg.Quantity(1.0, ref_unit)
            if _is_offset_unit(q_ref):
                return None
            ref_scale = float(q_ref.to_base_units().magnitude)
            if not (math.isfinite(ref_scale) and ref_scale > 0.0):
                return None
        except Exception:
            return None

    return diff_sym, target_syms, ref_scale, denoms_sub


def build_reduced_diff_sympy(
    lhs_str: str,
    rhs_str: str | None,
    *,
    var_names: set[str],
    env: dict[str, Any],
    var_units: dict[str, pint.Unit | None] | None = None,
    ref_unit: pint.Unit | None = None,
) -> tuple[sp.Expr, dict[str, sp.Symbol], float] | None:
    """Build algebraically reduced `lhs - rhs` as an exact SymPy expression in base SI units.

    Returns `(reduced_expr, target_symbols, ref_unit_base_scale)` or `None` if the expression
    cannot be safely represented symbolically (e.g. matrices, user functions, offset temperatures).
    """
    res = build_reduced_diff_sympy_with_domain(
        lhs_str,
        rhs_str,
        var_names=var_names,
        env=env,
        var_units=var_units,
        ref_unit=ref_unit,
    )
    if res is None:
        return None
    return res[0], res[1], res[2]


def _estimate_expr_log10_scale(expr: sp.Expr, subs_floats: dict[str, float]) -> int:
    """Estimate maximum decimal exponent across constants and inputs for adaptive mpmath dps."""
    max_exp = 0
    for val in subs_floats.values():
        if math.isfinite(val) and val != 0.0:
            max_exp = max(max_exp, abs(int(math.floor(math.log10(abs(val))))))
    for atom in expr.atoms(sp.Number):
        try:
            if atom == 0:
                continue
            if isinstance(atom, sp.Integer):
                n_abs = abs(int(atom))
                if n_abs > 0:
                    max_exp = max(max_exp, int(math.log10(n_abs)) + 1)
            elif isinstance(atom, sp.Rational):
                p_abs = abs(int(atom.p))
                q_abs = abs(int(atom.q))
                if p_abs > 0:
                    max_exp = max(max_exp, int(math.log10(p_abs)) + 1)
                if q_abs > 0:
                    max_exp = max(max_exp, int(math.log10(q_abs)) + 1)
            else:
                fv = abs(float(atom))
                if math.isfinite(fv) and fv > 0.0:
                    max_exp = max(max_exp, abs(int(math.floor(math.log10(fv)))))
        except Exception:
            continue
    return max_exp


def _sympy_to_mp(
    expr: sp.Expr,
    subs_mp: dict[str, mpmath.mpf],
    dps: int,
) -> mpmath.mpf | None:
    """Evaluate a SymPy real expression directly into `mpmath.mpf` at precision `dps`."""
    try:
        with mpmath.workdps(dps):
            # Convert exact SymPy substitutions using exact mpmath values
            sp_subs: dict[sp.Symbol, sp.Expr] = {}
            for sym in expr.free_symbols:
                if sym.name not in subs_mp:
                    return None
                mv = subs_mp[sym.name]
                if not mpmath.isfinite(mv):
                    return None
                sp_subs[sym] = sp.Float(mpmath.nstr(mv, dps + 10), dps + 10)
            ev = expr.xreplace(sp_subs) if sp_subs else expr
            val = ev.evalf(n=dps)
            if val is sp.nan or val is sp.zoo or val is sp.oo or val is -sp.oo:
                return None
            # Reject genuinely complex values
            re_p, im_p = val.as_real_imag()
            re_mp = mpmath.mpf(str(re_p.evalf(n=dps)))
            im_mp = mpmath.mpf(str(im_p.evalf(n=dps)))
            if not (mpmath.isfinite(re_mp) and mpmath.isfinite(im_mp)):
                return None
            if abs(im_mp) > mpmath.mpf(10) ** (-(dps - 10)) * max(mpmath.mpf(1), abs(re_mp)):
                return None
            return re_mp
    except Exception:
        return None


def eval_reduced_mp(
    expr: sp.Expr,
    subs_vals: dict[str, float | mpmath.mpf],
    *,
    min_dps: int = 60,
) -> tuple[mpmath.mpf, mpmath.mpf, int] | None:
    """Evaluate reduced SymPy `expr` with adaptive `dps`.

    Returns `(value_mp, reduced_term_scale_mp, used_dps)` where `reduced_term_scale_mp` is the
    largest magnitude among the additive terms of the ALREADY-REDUCED expression (never inflated
    by cancelled shifts like `10^15`).
    """
    floats_est: dict[str, float] = {}
    for k, v in subs_vals.items():
        try:
            floats_est[k] = float(v)
        except Exception:
            floats_est[k] = 1.0
    max_exp = _estimate_expr_log10_scale(expr, floats_est)
    dps = min(260, max(min_dps, max_exp + 45))

    with mpmath.workdps(dps):
        subs_mp: dict[str, mpmath.mpf] = {}
        for k, v in subs_vals.items():
            if isinstance(v, mpmath.mpf):
                subs_mp[k] = +v
            else:
                fv = float(v)
                if not math.isfinite(fv):
                    return None
                # Use exact IEEE-754 rational value of float so mpmath matches exact float64 input
                num, den = fv.as_integer_ratio()
                subs_mp[k] = mpmath.mpf(num) / mpmath.mpf(den)

        val_mp = _sympy_to_mp(expr, subs_mp, dps)
        if val_mp is None:
            return None

        # Reduced additive term scale
        term_scale = abs(val_mp)
        if isinstance(expr, sp.Add):
            for arg in expr.args:
                tv = _sympy_to_mp(arg, subs_mp, dps)
                if tv is not None and abs(tv) > term_scale:
                    term_scale = abs(tv)
        return val_mp, term_scale, dps


def make_1d_mp_evaluator(
    expr_str: str,
    var_name: str,
    env: dict[str, Any],
    *,
    var_unit: pint.Unit | None = None,
) -> tuple[sp.Expr, Any, int] | None:
    """Build a reusable 1D arbitrary-precision evaluator `hp_fn(x_mp) -> mpf | None` for `root()`."""
    built = build_reduced_diff_sympy_with_domain(
        expr_str,
        None,
        var_names={var_name},
        env=env,
        var_units={var_name: var_unit} if var_unit is not None else None,
    )
    if built is None:
        return None
    red_expr, _, _, domain_denoms = built
    base_exp = _estimate_expr_log10_scale(red_expr, {})
    base_dps = min(260, max(64, base_exp + 45))

    def _eval_denoms(x_val: float | mpmath.mpf, dps_use: int = base_dps) -> list[mpmath.mpf] | None:
        if not domain_denoms:
            return []
        vals: list[mpmath.mpf] = []
        for d_expr in domain_denoms:
            res_d = eval_reduced_mp(d_expr, {var_name: x_val}, min_dps=dps_use)
            if res_d is None:
                return None
            vals.append(res_d[0])
        return vals

    def _eval_with_scale(
        x_val: float | mpmath.mpf,
        dps_override: int | None = None,
    ) -> tuple[mpmath.mpf, mpmath.mpf, int] | None:
        dps_u = max(base_dps, int(dps_override)) if dps_override is not None else base_dps
        if domain_denoms:
            dvals = _eval_denoms(x_val, dps_use=dps_u)
            if dvals is None or any(dv == 0 for dv in dvals):
                return None
        return eval_reduced_mp(red_expr, {var_name: x_val}, min_dps=dps_u)

    def _eval_mp(x_val: float | mpmath.mpf) -> mpmath.mpf | None:
        res = _eval_with_scale(x_val)
        if res is None:
            return None
        return res[0]

    _eval_mp._om_domain_denoms = domain_denoms  # type: ignore[attr-defined]
    _eval_mp._om_eval_denoms = _eval_denoms  # type: ignore[attr-defined]
    _eval_mp._om_eval_with_scale = _eval_with_scale  # type: ignore[attr-defined]
    _eval_mp._om_base_dps = base_dps  # type: ignore[attr-defined]

    return red_expr, _eval_mp, base_dps


def _flatten_additive_ast(node: ast.AST, sign: int = 1) -> list[tuple[int, ast.AST]]:
    """Flatten top-level `+` / `-` / unary `-` AST nodes into `(sign, term_node)` pairs."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _flatten_additive_ast(node.left, sign) + _flatten_additive_ast(node.right, sign)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
        return _flatten_additive_ast(node.left, sign) + _flatten_additive_ast(node.right, -sign)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return _flatten_additive_ast(node.operand, -sign)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
        return _flatten_additive_ast(node.operand, sign)
    return [(sign, node)]


def _ast_contains_any_name(node: ast.AST, names: set[str]) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in names:
            return True
    return False


def _reconstruct_additive_expr(terms: list[tuple[int, str]]) -> str:
    if not terms:
        return "0"
    parts: list[str] = []
    for idx, (sgn, s_term) in enumerate(terms):
        if idx == 0:
            parts.append(f"({s_term})" if sgn > 0 else f"-({s_term})")
        else:
            parts.append(f" + ({s_term})" if sgn > 0 else f" - ({s_term})")
    return "".join(parts)


def strip_constant_shift_from_objective(
    objective_str: str,
    var_names: set[str],
) -> str | None:
    """Drop target-independent top-level additive shifts from an optimization objective.

    Makes `Minimize`/`Maximize` invariant to arbitrary constant shifts (e.g. `10^25 + 1e-25*g(x)`)
    even when `g(x)` contains black-box/non-symbolic functions. Returns cleaned expression or None.
    """
    s = (objective_str or "").strip().translate(_UNICODE_OP_MAP).replace("^", "**")
    if not s or not var_names:
        return None
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError:
        return None
    terms = _flatten_additive_ast(tree.body, 1)
    var_terms: list[tuple[int, str]] = []
    dropped_const = False
    for sgn, tnode in terms:
        if _ast_contains_any_name(tnode, var_names):
            var_terms.append((sgn, ast.unparse(tnode)))
        else:
            dropped_const = True
    if not dropped_const or not var_terms:
        return None
    return _reconstruct_additive_expr(var_terms)


def cancel_constant_shift_in_equation(
    lhs_str: str,
    rhs_str: str,
    var_names: set[str],
    env: dict[str, Any],
) -> tuple[str, str] | None:
    """Cancel target-independent additive constant shifts across `lhs = rhs` even with opaque functions.

    For `10^25 + f_blackbox(x)^2 + 1 = 10^25`, separates constant terms (`10^25`, `1` vs `10^25`),
    computes their exact difference (`1`) in arbitrary precision, and returns `("f_blackbox(x)^2 + 1", "0")`
    (or cancels identical syntactic constant terms when non-symbolic).
    """
    s_l = (lhs_str or "").strip().translate(_UNICODE_OP_MAP).replace("^", "**")
    s_r = (rhs_str or "").strip().translate(_UNICODE_OP_MAP).replace("^", "**")
    if not s_l or not s_r or not var_names:
        return None
    try:
        tree_l = ast.parse(s_l, mode="eval")
        tree_r = ast.parse(s_r, mode="eval")
    except SyntaxError:
        return None

    terms_l = _flatten_additive_ast(tree_l.body, 1)
    terms_r = _flatten_additive_ast(tree_r.body, -1)
    all_terms = terms_l + terms_r

    var_terms: list[tuple[int, str]] = []
    const_terms: list[tuple[int, str]] = []
    for sgn, tnode in all_terms:
        src = ast.unparse(tnode)
        if _ast_contains_any_name(tnode, var_names):
            var_terms.append((sgn, src))
        else:
            const_terms.append((sgn, src))

    if len(const_terms) < 2:
        return None

    # Exact cancellation of identical syntactic constant terms with opposite signs
    rem_const: list[tuple[int, str]] = []
    cancelled_any = False
    for sgn, src in const_terms:
        matched_i = -1
        for i_r, (r_sgn, r_src) in enumerate(rem_const):
            if r_sgn == -sgn and r_src == src:
                matched_i = i_r
                break
        if matched_i >= 0:
            rem_const.pop(matched_i)
            cancelled_any = True
        else:
            rem_const.append((sgn, src))

    # Also attempt exact SymPy/mpmath reduction of all remaining constant terms combined
    if len(rem_const) >= 2:
        c_expr_str = _reconstruct_additive_expr(rem_const)
        built_c = build_reduced_diff_sympy(c_expr_str, None, var_names=set(), env=env)
        if built_c is not None:
            red_c, _, _ = built_c
            mp_c = eval_reduced_mp(red_c, {})
            if mp_c is not None:
                c_val_mp = mp_c[0]
                if c_val_mp == 0:
                    rem_const = []
                    cancelled_any = True
                else:
                    c_str = mpmath.nstr(c_val_mp, 35)
                    rem_const = [(1, c_str)]
                    cancelled_any = True

    if not cancelled_any:
        return None
    final_terms = var_terms + rem_const
    if not final_terms:
        return "0", "0"
    return _reconstruct_additive_expr(final_terms), "0"


def _solve_condition_roots_1d(
    cond_lhs_str: str,
    cond_rhs_str: str,
    t_var: str,
    t_sym: sp.Symbol,
    env: dict[str, Any],
    t_lo: float,
    t_hi: float,
) -> list[float]:
    """Find real roots of `cond_lhs(t) - cond_rhs(t) = 0` inside `[t_lo, t_hi]`."""
    p_l = parse_exact_sympy(cond_lhs_str, var_names={t_var}, env=env)
    p_r = parse_exact_sympy(cond_rhs_str, var_names={t_var}, env=env)
    if p_l is None or p_r is None:
        return []
    g = p_l - p_r
    subs_p: dict[sp.Symbol, sp.Expr] = {}
    for sym in list(g.free_symbols):
        if sym.name == t_var:
            continue
        ev = _env_symbol_to_exact(sym.name, env)
        if ev is None:
            return []
        subs_p[sym] = ev
    if subs_p:
        try:
            g = g.xreplace(subs_p)
        except Exception:
            return []
    if t_sym not in g.free_symbols:
        return []

    span = abs(t_hi - t_lo)
    margin = 0.05 * span
    roots_out: list[float] = []

    def _collect_root(r_expr: sp.Expr) -> None:
        try:
            rv = complex(r_expr.evalf(n=30))
            if abs(rv.imag) <= 1e-12 * max(1.0, abs(rv.real)):
                rf = float(rv.real)
                if math.isfinite(rf) and t_lo - margin <= rf <= t_hi + margin:
                    roots_out.append(rf)
        except Exception:
            pass

    # Handle expressions containing Abs(u) by branching on +u, -u, and u = 0
    abs_nodes = [n for n in sp.preorder_traversal(g) if isinstance(n, sp.Abs) and t_sym in n.args[0].free_symbols]
    candidates: list[sp.Expr] = []
    if abs_nodes and len(abs_nodes) <= 2:
        # Branch signs for up to 2 Abs nodes
        branch_list = [g]
        for an in abs_nodes:
            inner = an.args[0]
            candidates.append(inner)
            next_b: list[sp.Expr] = []
            for br in branch_list:
                next_b.append(br.xreplace({an: inner}))
                next_b.append(br.xreplace({an: -inner}))
            branch_list = next_b
        candidates.extend(branch_list)
    else:
        candidates.append(g)

    for cand in candidates:
        try:
            cand_exp = sp.expand(cand)
            if cand_exp.is_polynomial(t_sym):
                poly = sp.Poly(cand_exp, t_sym)
                deg = poly.degree()
                if 1 <= deg <= 8:
                    for rr in sp.real_roots(poly):
                        _collect_root(rr)
                    continue
            if sp.count_ops(cand) <= 80:
                sols = sp.solve(cand, t_sym)
                for rr in sols:
                    if isinstance(rr, sp.Expr) and not rr.free_symbols:
                        _collect_root(rr)
        except Exception:
            continue

    roots_out.sort()
    dedup: list[float] = []
    for rf in roots_out:
        if not dedup or abs(rf - dedup[-1]) > 1e-13 * max(1.0, span):
            dedup.append(rf)
    return dedup


def _inline_user_calls_in_source(raw_s: str, env: dict[str, Any], depth: int = 0) -> str:
    """Light AST expansion of pure 1-arg user-defined functions inside ODE strings so `if_cond` inside `p(t)` is visible."""
    if depth >= 3 or not env:
        return raw_s
    s = raw_s.translate(_UNICODE_OP_MAP).replace("^", "**")
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError:
        return raw_s

    changed = False

    class _Inliner(ast.NodeTransformer):
        def visit_Call(self, node: ast.Call) -> ast.AST:
            nonlocal changed
            self.generic_visit(node)
            if not node.keywords and isinstance(node.func, ast.Name):
                fn_obj = env.get(node.func.id)
                meta = getattr(fn_obj, "_om_fn_meta", None)
                if isinstance(meta, tuple) and len(meta) == 3:
                    pnames, body_str, _fn_env = meta
                    if isinstance(pnames, list) and len(pnames) == len(node.args) and isinstance(body_str, str):
                        b_src = body_str.translate(_UNICODE_OP_MAP).replace("^", "**")
                        try:
                            b_tree = ast.parse(b_src, mode="eval").body
                        except SyntaxError:
                            return node
                        arg_map = {pn: arg_n for pn, arg_n in zip(pnames, node.args)}

                        class _SubParam(ast.NodeTransformer):
                            def visit_Name(self, n_sub: ast.Name) -> ast.AST:
                                if n_sub.id in arg_map:
                                    return ast.copy_location(arg_map[n_sub.id], n_sub)
                                return n_sub

                        replaced = _SubParam().visit(b_tree)
                        changed = True
                        return ast.copy_location(replaced, node)
            return node

    new_tree = _Inliner().visit(tree)
    if not changed:
        return raw_s
    try:
        out_s = ast.unparse(new_tree)
        return _inline_user_calls_in_source(out_s, env, depth + 1)
    except Exception:
        return raw_s


def extract_ode_discontinuity_points(
    expr_strs: list[str],
    t_var: str,
    env: dict[str, Any],
    t_lo: float,
    t_hi: float,
) -> list[float]:
    """Extract exact piecewise/conditional switch points `t_k` inside `(t_lo, t_hi)` from ODE expressions.

    Solves arbitrary algebraic comparisons inside `if_cond(...)` (e.g. `(t - c)^2 < 1e-12`,
    `abs(t - c) < w`, polynomial inequalities, user-defined piecewise functions) so ODE solvers
    can place exact integration segment boundaries directly on every discontinuity.
    """
    span = abs(t_hi - t_lo)
    if not (math.isfinite(span) and span > 0.0):
        return []
    t_sym = sp.Symbol(t_var, real=True)
    pts: list[float] = []
    eps_edge = 1e-12 * max(1.0, span)

    for raw_s in expr_strs:
        expanded_s = _inline_user_calls_in_source(raw_s, env)
        s_py = expanded_s.translate(_UNICODE_OP_MAP).replace("^", "**")
        try:
            tree = ast.parse(s_py, mode="eval")
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare):
                left_node = node.left
                for comp_node in node.comparators:
                    l_src = ast.unparse(left_node)
                    r_src = ast.unparse(comp_node)
                    if t_var in l_src or t_var in r_src:
                        for rt in _solve_condition_roots_1d(l_src, r_src, t_var, t_sym, env, t_lo, t_hi):
                            if t_lo + eps_edge < rt < t_hi - eps_edge:
                                pts.append(rt)
                    left_node = comp_node

    pts.sort()
    dedup: list[float] = []
    for p in pts:
        if not dedup or abs(p - dedup[-1]) > 1e-13 * max(1.0, span):
            dedup.append(p)
    return dedup


def extract_localized_ode_features(
    expr_strs: list[str],
    t_var: str,
    env: dict[str, Any],
    t_lo: float,
    t_hi: float,
) -> list[tuple[float, float]]:
    """Extract candidate localized centers & widths `(t_center, char_width)` from ODE expressions.

    Detects shifted Gaussians/pulses (`exp(-((t-0.42)*10000)^2)`), Lorentzians (`1/(1+((t-c)/w)^2)`),
    step/kink transitions (`abs(t-c)`, `Heaviside(t-c)`, `sign(t-c)`, `tanh((t-c)/w)`), AND arbitrary
    algebraic conditional pulses (`if_cond((t-c)^2 < eps, A, 0)`, polynomial/abs comparisons).
    """
    span = abs(t_hi - t_lo)
    if not (math.isfinite(span) and span > 0.0):
        return []
    t_sym = sp.Symbol(t_var, real=True)
    features: list[tuple[float, float]] = []

    def _add_feat(center: float, width: float) -> None:
        if not (math.isfinite(center) and math.isfinite(width)):
            return
        if t_lo - 0.05 * span <= center <= t_hi + 0.05 * span:
            w_clamped = max(1e-12 * max(1.0, span), min(span * 0.25, abs(width)))
            features.append((center, w_clamped))

    def _solve_linear_center(arg_expr: sp.Expr) -> tuple[float, float] | None:
        """If `arg_expr` is linear in `t_sym` (`a*t + b`), return `(center=-b/a, slope=|a|)`."""
        try:
            poly = sp.Poly(sp.expand(arg_expr), t_sym)
            if poly.degree() == 1:
                a_c, b_c = poly.all_coeffs()
                if not a_c.free_symbols and not b_c.free_symbols:
                    a_f = float(a_c.evalf())
                    b_f = float(b_c.evalf())
                    if math.isfinite(a_f) and math.isfinite(b_f) and abs(a_f) > 1e-15:
                        return (-b_f / a_f, abs(a_f))
        except Exception:
            pass
        return None

    # Exact piecewise discontinuity points are handled directly as hard segment boundaries in Odesolve
    # (`extract_ode_discontinuity_points`), so only smooth localized pulses/kinks go into fine windows.
    for raw_s in expr_strs:
        # 0. Pre-scan conditional/comparison expressions (e.g. `if_cond(abs(t - 0.17) < 0.0005, 2000, 0)`)
        #    that are intentionally excluded from pure algebraic `parse_exact_sympy`.
        for m_abs_cmp in re.finditer(
            r"\babs\s*\(([^()]+)\)\s*(?:<=|>=|<|>)\s*([0-9.eE+-]+)",
            raw_s,
            re.IGNORECASE,
        ):
            inner_a, w_tok = m_abs_cmp.group(1), m_abs_cmp.group(2)
            p_in = parse_exact_sympy(inner_a, var_names={t_var}, env=env)
            if p_in is not None:
                lin_a = _solve_linear_center(p_in)
                if lin_a is not None:
                    try:
                        w_raw = float(w_tok) / lin_a[1]
                        _add_feat(lin_a[0], max(w_raw, 1e-9 * span))
                    except ValueError:
                        pass
        for m_lin_cmp in re.finditer(
            rf"\b{re.escape(t_var)}\s*([+-])\s*([0-9.eE+-]+)\s*(?:<=|>=|<|>)\s*0\b|\b{re.escape(t_var)}\s*(?:<=|>=|<|>)\s*([0-9.eE+-]+)",
            raw_s,
        ):
            try:
                if m_lin_cmp.group(3) is not None:
                    c_cmp = float(m_lin_cmp.group(3))
                else:
                    sgn = -1.0 if m_lin_cmp.group(1) == "+" else 1.0
                    c_cmp = sgn * float(m_lin_cmp.group(2))
                _add_feat(c_cmp, 1e-4 * span)
            except ValueError:
                pass

        # Substitute known scalar params except t_var and __om_ode_* placeholders
        ode_vars = {t_var} | set(re.findall(r"__om_ode_f\d+_d\d+__", raw_s))
        parsed = parse_exact_sympy(raw_s, var_names=ode_vars, env=env)
        if parsed is None:
            continue
        subs_p: dict[sp.Symbol, sp.Expr] = {}
        for sym in parsed.free_symbols:
            if sym.name in ode_vars:
                continue
            ev = _env_symbol_to_exact(sym.name, env)
            if ev is not None:
                subs_p[sym] = ev
        if subs_p:
            try:
                parsed = parsed.xreplace(subs_p)
            except Exception:
                pass

        for node in sp.preorder_traversal(parsed):
            if t_sym not in node.free_symbols:
                continue
            # 1. exp(u): Gaussian/super-Gaussian `-((t-c)*w)^2` or `-k*(t-c)^2` or `-|t-c|*w`
            if isinstance(node, sp.exp):
                arg = node.args[0]
                # Try quadratic polynomial in t inside exp(...)
                try:
                    p_exp = sp.Poly(sp.expand(arg), t_sym)
                    if p_exp.degree() == 2:
                        c2, c1, _c0 = p_exp.all_coeffs()
                        if not c2.free_symbols and not c1.free_symbols:
                            a_f = float(c2.evalf())
                            b_f = float(c1.evalf())
                            if math.isfinite(a_f) and math.isfinite(b_f) and abs(a_f) > 1e-12:
                                center = -b_f / (2.0 * a_f)
                                width = 1.0 / math.sqrt(abs(a_f))
                                _add_feat(center, width)
                                continue
                    elif p_exp.degree() == 1:
                        lin = _solve_linear_center(arg)
                        if lin is not None:
                            _add_feat(lin[0], 1.0 / lin[1])
                            continue
                except Exception:
                    pass
                # Also inspect inner Powers / Abs inside exp(...)
                for sub in sp.preorder_traversal(arg):
                    if isinstance(sub, sp.Pow) and sub.exp.is_number and t_sym in sub.base.free_symbols:
                        lin = _solve_linear_center(sub.base)
                        if lin is not None:
                            _add_feat(lin[0], 1.0 / lin[1])
                    elif isinstance(sub, sp.Abs) and t_sym in sub.args[0].free_symbols:
                        lin = _solve_linear_center(sub.args[0])
                        if lin is not None:
                            _add_feat(lin[0], 1.0 / lin[1])
            # 2. Step / kink / sigmoid / hyperbolic pulse functions: Abs(a*t+b), Heaviside, sign, tanh, cosh, sech, atan
            elif isinstance(
                node,
                (
                    sp.Abs,
                    sp.Heaviside,
                    sp.sign,
                    sp.tanh,
                    sp.cosh,
                    sp.sech,
                    sp.sinh,
                    sp.csch,
                    sp.coth,
                    sp.atan,
                    sp.floor,
                    sp.ceiling,
                ),
            ):
                lin = _solve_linear_center(node.args[0])
                if lin is not None:
                    _add_feat(lin[0], min(1.0 / lin[1], 1e-2 * span))
            # 3. Sharp denominators 1 / (a*(t-c)^2 + eps)
            elif isinstance(node, sp.Pow) and node.exp.is_number and float(node.exp.evalf()) < 0:
                try:
                    p_den = sp.Poly(sp.expand(node.base), t_sym)
                    if p_den.degree() == 2:
                        c2, c1, c0 = p_den.all_coeffs()
                        if not (c2.free_symbols or c1.free_symbols or c0.free_symbols):
                            a_f = float(c2.evalf())
                            b_f = float(c1.evalf())
                            d_f = float(c0.evalf())
                            if math.isfinite(a_f) and abs(a_f) > 1e-12:
                                center = -b_f / (2.0 * a_f)
                                disc_min = d_f - (b_f * b_f) / (4.0 * a_f)
                                w = math.sqrt(max(1e-24, abs(disc_min / a_f)))
                                _add_feat(center, w)
                except Exception:
                    pass

    # Deduplicate nearby centers while keeping the sharpest (smallest) width
    features.sort(key=lambda item: (item[0], item[1]))
    merged: list[tuple[float, float]] = []
    for c, w in features:
        if merged and abs(c - merged[-1][0]) <= max(1e-9 * span, 0.25 * min(w, merged[-1][1])):
            merged[-1] = (merged[-1][0], min(merged[-1][1], w))
        else:
            merged.append((c, w))
    return merged

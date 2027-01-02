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
import contextlib
import contextvars
import copy
import functools
import keyword
import math
import os
import re
import time
import unicodedata
from typing import Any, Callable

import numpy as np
import pint
import sympy as sp
from scipy import integrate as sp_integrate
from scipy import interpolate as sp_interp

from openmath.engine.builtins_mathcad import make_mathcad_builtins
from openmath.engine.latex_parser import expr_to_latex, identifier_to_latex, latex_to_expr
from openmath.engine.plotting import evaluate_plot_region
from openmath.engine.optimization import verify_real_root_1d
from openmath.engine.program import (
    ProgramLimitError,
    SecurityError,
    _om_prog_setcol,
    _om_prog_setitem,
    _om_prog_setrow,
    execute_program_block,
    get_active_deadline,
    get_program_call_count,
    worksheet_heavy_deadline_context,
)

_GL4_X, _GL4_W = np.polynomial.legendre.leggauss(4)
_GL8_X, _GL8_W = np.polynomial.legendre.leggauss(8)
_GL16_X, _GL16_W = np.polynomial.legendre.leggauss(16)
_GL32_X, _GL32_W = np.polynomial.legendre.leggauss(32)
_GL64_X, _GL64_W = np.polynomial.legendre.leggauss(64)
_VECTORIZE_MODE: contextvars.ContextVar[bool] = contextvars.ContextVar("openmath_vectorize_mode", default=False)
_IN_ROOT_OR_LOOP: contextvars.ContextVar[bool] = contextvars.ContextVar("openmath_in_root_or_loop", default=False)


@contextlib.contextmanager
def _vectorize_mode_context(enabled: bool = True):
    tok = _VECTORIZE_MODE.set(enabled)
    try:
        yield
    finally:
        _VECTORIZE_MODE.reset(tok)
from openmath.engine.solver import execute_solve_block
from openmath.models import EvalResult, Region, Worksheet
from openmath.units import (
    KNOWN_UNIT_SYMBOLS,
    UNIT_ALIASES,
    format_unit_short,
    get_ureg,
    make_quantity,
    normalize_unit_expr,
    parse_unit,
    simplify_quantity,
    unit_to_latex,
)

# Builtin mathematical & engineering constants
_CONSTANTS = {
    "pi": math.pi,
    "π": math.pi,
    "e": math.e,
    "e_const": math.e,
    "g_0": lambda: get_ureg().Quantity(9.80665, "m / s**2"),
    "g_n": lambda: get_ureg().Quantity(9.80665, "m / s**2"),
}


def _strip_if_dimensionless(val: Any) -> Any:
    if isinstance(val, pint.Quantity) and val.dimensionless:
        return val.to(get_ureg().dimensionless).magnitude
    return val


def _math_unary(fn, x):
    import cmath

    if isinstance(x, pint.Quantity):
        # Mathcad zero-magnitude Quantity absorption (e.g. cos(β*0) or exp(-β*0) when Z := 0 without unit)
        if np.isscalar(x.magnitude) and not isinstance(x.magnitude, bool) and x.magnitude == 0:
            return float(fn(0.0))
        if fn in (math.sin, math.cos, math.tan):
            mag = x.to("rad").magnitude
            if isinstance(mag, np.ndarray):
                return getattr(np, fn.__name__)(mag)
            if isinstance(mag, (complex, np.complexfloating)):
                cfn = getattr(cmath, fn.__name__, None)
                return cfn(complex(mag)) if cfn is not None else fn(float(mag.real))
            return float(fn(float(mag)))
        if x.dimensionless:
            mag = x.to(get_ureg().dimensionless).magnitude
            if isinstance(mag, np.ndarray):
                return getattr(np, fn.__name__)(mag)
            if isinstance(mag, (complex, np.complexfloating)):
                cfn = getattr(cmath, fn.__name__, None)
                return cfn(complex(mag)) if cfn is not None else fn(float(mag.real))
            mf = float(mag)
            try:
                return float(fn(mf))
            except OverflowError:
                if fn is math.cosh:
                    return math.inf
                if fn is math.sinh:
                    return math.copysign(math.inf, mf)
                if fn is math.exp:
                    return math.inf if mf > 0.0 else 0.0
                raise
        raise pint.DimensionalityError(x.units, "dimensionless")
    if isinstance(x, np.ndarray):
        return getattr(np, fn.__name__)(x)
    if isinstance(x, (complex, np.complexfloating)):
        cfn = getattr(cmath, fn.__name__, None)
        if cfn is not None:
            return cfn(complex(x))
        return fn(float(x.real))
    xf = float(x)
    if fn in (math.acos, math.asin) and abs(xf) > 1.0:
        if abs(xf) <= 1.0 + 1e-12:
            xf = 1.0 if xf > 0 else -1.0
        else:
            return getattr(cmath, fn.__name__)(xf)
    try:
        return float(fn(xf))
    except OverflowError:
        if fn is math.cosh:
            return math.inf
        if fn is math.sinh:
            return math.copysign(math.inf, xf)
        if fn is math.exp:
            return math.inf if xf > 0.0 else 0.0
        raise


def _sqrt_fn(x):
    if isinstance(x, pint.Quantity):
        return x ** 0.5
    if isinstance(x, np.ndarray):
        if x.dtype == object:
            out = np.empty(x.shape, dtype=object)
            for idx in np.ndindex(x.shape):
                out[idx] = _sqrt_fn(x[idx])
            return out
        return np.sqrt(x)
    if isinstance(x, (list, tuple)):
        return [_sqrt_fn(el) for el in x]
    if isinstance(x, complex):
        import cmath
        return cmath.sqrt(x)
    fx = float(x)
    if fx < 0:
        import cmath
        return cmath.sqrt(fx)
    return math.sqrt(fx)


class _OffsetUnitToken:
    """Marker for offset temperature units (`degC`, `degF`) so `61.9 * degC` creates Quantity(61.9, degC)."""

    __slots__ = ("unit_name",)

    def __init__(self, unit_name: str) -> None:
        self.unit_name = unit_name


@functools.lru_cache(maxsize=512)
def _make_unit_token(u_str: str) -> Any:
    norm = u_str.strip()
    if norm in ("degC", "°C"):
        return _OffsetUnitToken("degC")
    if norm in ("degF", "°F"):
        return _OffsetUnitToken("degF")
    return make_quantity(1.0, norm)


@functools.lru_cache(maxsize=4096)
def _parse_ast_cached(expr: str) -> ast.Expression:
    """Parse a preprocessed expression string to an AST with LRU caching."""
    return ast.parse(expr, mode="eval")


def _abs_fn(x, vectorize_mode: bool = False):
    if isinstance(x, pint.Quantity):
        mag = x.magnitude
        if (
            not vectorize_mode
            and isinstance(mag, np.ndarray)
            and (mag.ndim == 1 or (mag.ndim == 2 and (mag.shape[0] == 1 or mag.shape[1] == 1)))
            and mag.size > 1
        ):
            return get_ureg().Quantity(float(np.linalg.norm(mag)), x.units)
        return abs(x)
    if isinstance(x, np.ndarray):
        if (
            not vectorize_mode
            and (x.ndim == 1 or (x.ndim == 2 and (x.shape[0] == 1 or x.shape[1] == 1)))
            and x.size > 1
            and np.issubdtype(x.dtype, np.number)
        ):
            return float(np.linalg.norm(x))
        if (
            not vectorize_mode
            and x.ndim == 2
            and x.shape[0] == x.shape[1]
            and x.shape[0] >= 2
            and np.issubdtype(x.dtype, np.number)
        ):
            return float(np.linalg.det(x))
        return np.abs(x)
    return abs(x)


def _matrix_fn(*args):
    """Supports both matrix([[...]]) and Mathcad 3-arg constructor matrix(rows, cols, f)."""
    ureg = get_ureg()
    if len(args) == 3 and callable(args[2]):
        r_cnt = int(round(float(_strip_if_dimensionless(args[0]))))
        c_cnt = int(round(float(_strip_if_dimensionless(args[1]))))
        fn = args[2]
        t0_mat = time.monotonic()
        active_dl = get_active_deadline()
        mat_dl = min(t0_mat + 4.0, active_dl) if active_dl is not None else (t0_mat + 4.0)
        rows = []
        for r in range(r_cnt):
            row_vals = []
            for c in range(c_cnt):
                if time.monotonic() > mat_dl:
                    raise RuntimeError("matrix(rows, cols, fn) exceeded time budget")
                row_vals.append(float(_strip_if_dimensionless(fn(r, c))))
            rows.append(row_vals)
        return np.array(rows, dtype=float)
    data = args[0]
    if isinstance(data, list) and data and isinstance(data[0], list):
        r_cnt = len(data)
        c_cnt = max(len(row) for row in data)
        flat = [cell for row in data for cell in row]
        # Case 1: elements are scalar Pint Quantities (possibly mixed with exact 0) with compatible dimensionality
        qty_els = [el for el in flat if isinstance(el, pint.Quantity) and not isinstance(el.magnitude, np.ndarray)]
        if qty_els and all(
            (isinstance(el, pint.Quantity) and not isinstance(el.magnitude, np.ndarray))
            or (isinstance(el, (int, float, np.number)) and not isinstance(el, bool) and float(el) == 0.0)
            for el in flat
        ):
            u0 = qty_els[0].units
            try:
                conv_rows = [
                    [el.to(u0).magnitude if isinstance(el, pint.Quantity) else 0.0 for el in row]
                    for row in data
                ]
                has_c = any(
                    isinstance(m, (complex, np.complexfloating))
                    for row in conv_rows
                    for m in row
                )
                cast_fn = complex if has_c else float
                mags = [[cast_fn(m) for m in row] for row in conv_rows]
                return ureg.Quantity(np.array(mags, dtype=complex if has_c else float), u0)
            except Exception:
                pass
        # Case 2: all elements are plain numbers -> float ndarray (unless an integer exceeds float64 exact precision 2^53)
        if (
            flat
            and all(isinstance(el, (int, float, np.number)) and not isinstance(el, bool) for el in flat)
            and not any(isinstance(el, int) and abs(el) > 9007199254740992 for el in flat)
        ):
            return np.array(data, dtype=float)
        # Case 3: heterogeneous quantities, strings, or nested vectors/matrices -> safe object matrix
        out = np.empty((r_cnt, c_cnt), dtype=object)
        for r_i, row in enumerate(data):
            for c_i, cell in enumerate(row):
                out[r_i, c_i] = cell
        return out
    try:
        return np.array(data, dtype=float)
    except (ValueError, TypeError):
        arr = np.empty(len(data), dtype=object)
        for idx, item in enumerate(data):
            arr[idx] = item
        return arr


_UNICODE_IDENT_CANON_MAP = str.maketrans(
    {
        "µ": "μ",  # MICRO SIGN (U+00B5) -> GREEK SMALL LETTER MU (U+03BC)
        "ϕ": "φ",  # GREEK PHI SYMBOL (U+03D5) -> GREEK SMALL LETTER PHI (U+03C6)
        "ϖ": "π",  # GREEK PI SYMBOL (U+03D6) -> GREEK SMALL LETTER PI (U+03C0)
        "ϑ": "θ",  # GREEK THETA SYMBOL (U+03D1) -> GREEK SMALL LETTER THETA (U+03B8)
        "ϰ": "κ",  # GREEK KAPPA SYMBOL (U+03F0) -> GREEK SMALL LETTER KAPPA (U+03BA)
        "ϱ": "ρ",  # GREEK RHO SYMBOL (U+03F1) -> GREEK SMALL LETTER RHO (U+03C1)
        "ϵ": "ε",  # GREEK LUNATE EPSILON (U+03F5) -> GREEK SMALL LETTER EPSILON (U+03B5)
        "K": "K",  # KELVIN SIGN (U+212A) -> LATIN CAPITAL LETTER K
        "Ω": "Ω",  # OHM SIGN (U+2126) -> GREEK CAPITAL LETTER OMEGA
    }
)


def canonicalize_identifier(name: str) -> str:
    """Canonicalize an OpenMath identifier identically across evaluator & incremental dependency graph.

    Applies NFKC normalization plus canonical Greek/mathematical symbol folding (`µ/μ`, `ϕ/φ`,
    `ϖ/π`, `K/K`, fullwidth Latin/digits -> ASCII, `∞` -> `inf`).
    """
    s = (name or "").strip().replace("∞", "inf")
    return unicodedata.normalize("NFKC", s).translate(_UNICODE_IDENT_CANON_MAP)


def canonicalize_expression_unicode(expr: str) -> str:
    """Canonicalize Unicode identifiers inside an expression string while preserving string literals."""
    s = expr or ""
    str_lits: list[str] = []

    def _mask(m: re.Match[str]) -> str:
        idx = len(str_lits)
        str_lits.append(m.group(0))
        return f"__OMCANONSTR_{idx}__"

    s = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', _mask, s)
    s = s.replace("ℤ", "Z_set").replace("ℝ", "R_set").replace("ℂ", "C_set").replace("ℚ", "Q_set")
    s = s.replace("∞", "inf")
    s = unicodedata.normalize("NFKC", s).translate(_UNICODE_IDENT_CANON_MAP)
    for idx, lit in enumerate(str_lits):
        s = s.replace(f"__OMCANONSTR_{idx}__", lit)
    return s


def is_unicode_ident_start(ch: str) -> bool:
    """True iff `ch` is a valid Python/UAX-31 identifier start character."""
    return bool(ch) and ch.isidentifier()


def is_unicode_ident_continue(ch: str) -> bool:
    """True iff `ch` is a valid Python/UAX-31 identifier continuation (includes ALL Unicode Mn, Mc, Nd, Pc)."""
    return bool(ch) and ("a" + ch).isidentifier()


_ASCII_IDENT_SCAN_RE = re.compile(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|([A-Za-z_][A-Za-z0-9_]*)""")
_ASCII_VAR_DEF_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:=\s*(.+)$", re.DOTALL)
_ASCII_FN_DEF_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\(([^()]*)\)\s*:=\s*(.+)$", re.DOTALL)
_ASCII_IDX_DEF_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\[([^\[\]]*)\]\s*:=\s*(.+)$", re.DOTALL)


def extract_canonical_identifiers(expr: str) -> set[str]:
    """Extract all canonicalized PEP-3131/UAX-31 Unicode identifiers from an expression (outside string literals).

    Shared between evaluator and IncrementalEvaluator so every Unicode Mn/Mc/Pc/combining mark
    identifier has 100% identical parsing and dependency tracking.
    """
    if expr.isascii():
        return {m.group(1) for m in _ASCII_IDENT_SCAN_RE.finditer(expr) if m.group(1)}
    canon = canonicalize_expression_unicode(expr)
    out: set[str] = set()
    i = 0
    n = len(canon)
    while i < n:
        ch = canon[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n:
                if canon[i] == "\\":
                    i += 2
                    continue
                if canon[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if is_unicode_ident_start(ch):
            j = i + 1
            while j < n and is_unicode_ident_continue(canon[j]):
                j += 1
            out.add(canonicalize_identifier(canon[i:j]))
            i = j
            continue
        i += 1
    return out


def split_unicode_definition(canon_raw: str) -> tuple[str, str, str, str] | None:
    """Parse a top-level Unicode assignment `lhs := rhs`, `fn(params) := rhs`, or `arr[idx] := rhs`.

    Returns `(kind, name, extra, rhs)` where `kind` is `'var'`, `'func'`, or `'index'`,
    using exact PEP-3131/UAX-31 identifier rules (100% parity across all Unicode Mn/Mc/Pc characters).
    """
    s = (canon_raw or "").strip()
    if not s:
        return None
    if s.isascii():
        m = _ASCII_VAR_DEF_RE.match(s)
        if m:
            rhs = m.group(2).strip()
            return ("var", m.group(1), "", rhs) if rhs else None
        m = _ASCII_FN_DEF_RE.match(s)
        if m:
            rhs = m.group(3).strip()
            return ("func", m.group(1), m.group(2), rhs) if rhs else None
        m = _ASCII_IDX_DEF_RE.match(s)
        if m:
            rhs = m.group(3).strip()
            return ("index", m.group(1), m.group(2), rhs) if rhs else None
        return None
    if not is_unicode_ident_start(s[0]):
        return None
    n = len(s)
    j = 1
    while j < n and is_unicode_ident_continue(s[j]):
        j += 1
    name = s[:j]
    k = j
    while k < n and s[k].isspace():
        k += 1
    if k + 1 < n and s[k : k + 2] == ":=":
        rhs = s[k + 2 :].strip()
        if rhs:
            return ("var", name, "", rhs)
        return None
    if k < n and s[k] == "(":
        close = s.find(")", k + 1)
        if close != -1:
            m_pos = close + 1
            while m_pos < n and s[m_pos].isspace():
                m_pos += 1
            if m_pos + 1 < n and s[m_pos : m_pos + 2] == ":=":
                rhs = s[m_pos + 2 :].strip()
                if rhs:
                    return ("func", name, s[k + 1 : close], rhs)
        return None
    if k < n and s[k] == "[":
        close = s.find("]", k + 1)
        if close != -1:
            m_pos = close + 1
            while m_pos < n and s[m_pos].isspace():
                m_pos += 1
            if m_pos + 1 < n and s[m_pos : m_pos + 2] == ":=":
                rhs = s[m_pos + 2 :].strip()
                if rhs:
                    return ("index", name, s[k + 1 : close], rhs)
        return None
    return None


def _snap_zero_imag(val: Any) -> Any:
    """Convert complex values back to real float ONLY when the imaginary part is identically 0.0.

    Preserves arbitrarily small non-zero imaginary components (e.g. `0.9 + 1e-16*1i`) so downstream
    computations (`Im(util) * 10^16`) and normative Design Checks never silently lose complex parts.
    """
    if isinstance(val, (complex, np.complexfloating)):
        if math.isfinite(val.real) and math.isfinite(val.imag) and val.imag == 0.0:
            return float(val.real)
        return complex(val)
    if isinstance(val, pint.Quantity) and isinstance(val.magnitude, (complex, np.complexfloating)):
        mag = val.magnitude
        if math.isfinite(mag.real) and math.isfinite(mag.imag) and mag.imag == 0.0:
            return get_ureg().Quantity(float(mag.real), val.units)
    return val


def _strip_outer_parens(expr_s: str) -> str:
    """Strip balanced outermost parentheses wrapping an entire expression (e.g. '(expr -> mod)')."""
    s = expr_s.strip()
    while len(s) >= 2 and s[0] == "(" and s[-1] == ")":
        depth = 0
        wraps = True
        for idx, ch in enumerate(s):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and idx < len(s) - 1:
                    wraps = False
                    break
        if wraps and depth == 0:
            s = s[1:-1].strip()
        else:
            break
    return s


def _mc_ln(x):
    if isinstance(x, pint.Quantity):
        if not x.dimensionless:
            raise pint.DimensionalityError(x.units, "dimensionless")
        x = x.to(get_ureg().dimensionless).magnitude
    if isinstance(x, np.ndarray):
        arr = np.asarray(x)
        if np.iscomplexobj(arr) or (arr.dtype != object and np.any(arr < 0)):
            return np.log(arr.astype(complex))
        return np.log(arr.astype(float))
    if isinstance(x, (complex, np.complexfloating)):
        import cmath
        return cmath.log(complex(x))
    if isinstance(x, (int, float, np.number)) and float(x) < 0:
        import cmath
        return cmath.log(float(x))
    return _math_unary(math.log, x)


def _pack_homogeneous_object_array(arr: np.ndarray) -> Any:
    """Convert an object-dtype array of plain numbers or compatible Quantities into float ndarray / Quantity."""
    if arr.dtype != object or arr.size == 0:
        return arr
    flat = list(arr.ravel())
    if all(isinstance(x, (int, float, np.number, complex)) and not isinstance(x, bool) for x in flat):
        has_c = any(isinstance(x, (complex, np.complexfloating)) for x in flat)
        return arr.astype(complex if has_c else float)
    q_items = [x for x in flat if isinstance(x, pint.Quantity) and not isinstance(x.magnitude, np.ndarray)]
    if q_items and all(
        (isinstance(x, pint.Quantity) and not isinstance(x.magnitude, np.ndarray))
        or (isinstance(x, (int, float, np.integer, np.floating)) and not isinstance(x, bool) and float(x) == 0.0)
        for x in flat
    ):
        u0 = q_items[0].units
        try:
            conv_mags = [x.to(u0).magnitude if isinstance(x, pint.Quantity) else 0.0 for x in flat]
            has_qc = any(isinstance(m, (complex, np.complexfloating)) for m in conv_mags)
            mags = np.array(
                [complex(m) if has_qc else float(m) for m in conv_mags],
                dtype=complex if has_qc else float,
            ).reshape(arr.shape)
            return get_ureg().Quantity(mags, u0)
        except Exception:
            pass
    return arr


def _is_bare_zero(x: Any) -> bool:
    if isinstance(x, bool):
        return False
    if isinstance(x, (int, float, np.number)):
        return float(x) == 0.0
    if isinstance(x, np.ndarray) and x.dtype != object and x.size > 0:
        return bool(np.all(x == 0))
    return False


def _promote_zero_with_units(args: tuple[Any, ...]) -> tuple[Any, ...]:
    """In Mathcad, bare zero is dimensionally compatible with any Quantity in min/max (e.g. max(0, F))."""
    q0 = next((x for x in args if isinstance(x, pint.Quantity)), None)
    if q0 is None:
        return args
    ureg = get_ureg()
    u0 = q0.units
    out = []
    for x in args:
        if isinstance(x, pint.Quantity):
            out.append(x)
        elif _is_bare_zero(x):
            out.append(ureg.Quantity(np.zeros_like(x, dtype=float) if isinstance(x, np.ndarray) else 0.0, u0))
        else:
            return args
    return tuple(out)


def _flatten_to_scalars(obj: Any) -> list[Any]:
    """Recursively flatten nested ndarrays/lists (including object arrays of Quantities) into scalar items."""
    out: list[Any] = []
    stack: list[Any] = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, pint.Quantity):
            mag = cur.magnitude
            if isinstance(mag, np.ndarray) and mag.ndim > 0:
                u = cur.units
                for m in mag.ravel():
                    out.append(get_ureg().Quantity(float(m), u) if not isinstance(m, (pint.Quantity, np.ndarray)) else m)
            elif isinstance(mag, np.ndarray):
                out.append(get_ureg().Quantity(float(mag.item()), cur.units))
            else:
                out.append(cur)
        elif isinstance(cur, np.ndarray):
            if cur.ndim == 0:
                stack.append(cur.item())
            else:
                for item in reversed(list(cur.ravel())):
                    stack.append(item)
        elif isinstance(cur, (list, tuple)):
            for item in reversed(cur):
                stack.append(item)
        else:
            out.append(cur)
    return out


def _reduce_extrema(args: tuple[Any, ...], *, is_max: bool) -> Any:
    op_scalar = max if is_max else min
    op_np = np.max if is_max else np.min
    op_elem = np.maximum if is_max else np.minimum

    def _real_cmp_val(x: Any) -> Any:
        if isinstance(x, (complex, np.complexfloating)):
            return float(x.real)
        if isinstance(x, np.ndarray) and np.iscomplexobj(x):
            return np.real(x).astype(float)
        return x

    if len(args) == 1:
        a = _pack_homogeneous_object_array(args[0]) if isinstance(args[0], np.ndarray) else args[0]
        if isinstance(a, pint.Quantity):
            mag_a = _real_cmp_val(a.magnitude)
            return get_ureg().Quantity(float(op_np(mag_a)), a.units)
        arr = np.asarray(a) if not isinstance(a, (list, tuple)) else np.asarray(a, dtype=object)
        if arr.dtype == object:
            flat = _flatten_to_scalars(arr)
            if not flat:
                raise ValueError("Cannot compute min/max of empty array")
            q_items = [x for x in flat if isinstance(x, pint.Quantity)]
            if q_items and all(isinstance(x, pint.Quantity) or _is_bare_zero(x) for x in flat):
                u0 = q_items[0].units
                vals = [float(_real_cmp_val(x.to(u0).magnitude)) if isinstance(x, pint.Quantity) else 0.0 for x in flat]
                return get_ureg().Quantity(op_scalar(vals), u0)
            nums = [float(x.real if isinstance(x, (complex, np.complexfloating)) else x) for x in flat if isinstance(x, (int, float, np.number, complex))]
            if len(nums) == len(flat):
                return op_scalar(nums)
            return op_scalar(flat)
        if np.iscomplexobj(arr):
            return float(op_np(np.real(arr).astype(float)))
        return float(op_np(np.asarray(a, dtype=float)))
    norm_args = _promote_zero_with_units(
        tuple(_pack_homogeneous_object_array(x) if isinstance(x, np.ndarray) else x for x in args)
    )
    has_arr = any(isinstance(x.magnitude if isinstance(x, pint.Quantity) else x, np.ndarray) for x in norm_args)
    if has_arr:
        if all(isinstance(x, pint.Quantity) for x in norm_args):
            u0 = norm_args[0].units
            acc = _real_cmp_val(norm_args[0].magnitude)
            for x in norm_args[1:]:
                acc = op_elem(acc, _real_cmp_val(x.to(u0).magnitude))
            return get_ureg().Quantity(acc, u0)
        acc = _real_cmp_val(norm_args[0].magnitude if isinstance(norm_args[0], pint.Quantity) else norm_args[0])
        for x in norm_args[1:]:
            acc = op_elem(acc, _real_cmp_val(x.magnitude if isinstance(x, pint.Quantity) else x))
        return acc
    if all(isinstance(x, pint.Quantity) for x in norm_args):
        u0 = norm_args[0].units
        return get_ureg().Quantity(op_scalar(float(_real_cmp_val(x.to(u0).magnitude)) for x in norm_args), u0)
    if any(isinstance(x, (complex, np.complexfloating)) for x in norm_args):
        return op_scalar(_real_cmp_val(x) for x in norm_args)
    return op_scalar(norm_args)


def _mc_min(*args):
    return _reduce_extrema(args, is_max=False)


def _mc_max(*args):
    return _reduce_extrema(args, is_max=True)


def _mc_log(x, base=None):
    import cmath

    xv = _strip_if_dimensionless(x)
    bv = _strip_if_dimensionless(base) if base is not None else None
    if isinstance(xv, np.ndarray):
        arr = np.asarray(xv)
        need_c = np.iscomplexobj(arr) or (arr.dtype != object and np.any(arr < 0)) or isinstance(bv, (complex, np.complexfloating))
        a_num = arr.astype(complex if need_c else float)
        if bv is None:
            return np.log10(a_num)
        return np.log(a_num) / np.log(complex(bv) if need_c else float(bv))
    if isinstance(xv, (complex, np.complexfloating)) or isinstance(bv, (complex, np.complexfloating)):
        if bv is None:
            return cmath.log10(complex(xv))
        return cmath.log(complex(xv), complex(bv))
    xf = float(xv)
    if xf < 0:
        if bv is None:
            return cmath.log10(xf)
        return cmath.log(xf, float(bv))
    if bv is None:
        return math.log10(xf)
    bf = float(bv)
    if bf < 0:
        return cmath.log(xf, bf)
    return math.log(xf, bf)


def _mc_stat_reduce(args: tuple[Any, ...], *, kind: str) -> Any:
    """Mathcad variadic mean(A, B, ...) / stdev / Stdev supporting scalars, arrays, Quantities, and complex."""
    if not args:
        raise ValueError(f"{kind}() requires at least one argument")
    if len(args) == 1:
        a = args[0]
        if isinstance(a, pint.Quantity):
            mag = np.asarray(a.magnitude)
            val = np.mean(mag) if kind == "mean" else np.std(mag, ddof=0 if kind == "stdev" else 1)
            return get_ureg().Quantity(val.item() if isinstance(val, np.generic) else val, a.units)
        arr = np.asarray(a)
        if arr.dtype == object:
            flat = _flatten_to_scalars(arr)
        else:
            dt = complex if np.iscomplexobj(arr) else float
            a_num = np.asarray(arr, dtype=dt)
            val = np.mean(a_num) if kind == "mean" else np.std(a_num, ddof=0 if kind == "stdev" else 1)
            return _snap_zero_imag(complex(val)) if isinstance(val, (complex, np.complexfloating)) else float(val)
    else:
        flat = []
        for item in args:
            flat.extend(_flatten_to_scalars(item))
    if not flat:
        raise ValueError(f"{kind}() received empty input")
    q_items = [x for x in flat if isinstance(x, pint.Quantity)]
    if q_items and all(isinstance(x, pint.Quantity) or _is_bare_zero(x) for x in flat):
        u0 = q_items[0].units
        mags = [x.to(u0).magnitude if isinstance(x, pint.Quantity) else 0.0 for x in flat]
        is_c = any(isinstance(m, (complex, np.complexfloating)) for m in mags)
        arr_m = np.asarray(mags, dtype=complex if is_c else float)
        val = np.mean(arr_m) if kind == "mean" else np.std(arr_m, ddof=0 if kind == "stdev" else 1)
        val_s = _snap_zero_imag(complex(val)) if isinstance(val, (complex, np.complexfloating)) else float(val)
        return get_ureg().Quantity(val_s, u0)
    is_c = any(isinstance(x, (complex, np.complexfloating)) for x in flat)
    arr_f = np.asarray([complex(x) if is_c else float(x) for x in flat], dtype=complex if is_c else float)
    val = np.mean(arr_f) if kind == "mean" else np.std(arr_f, ddof=0 if kind == "stdev" else 1)
    return _snap_zero_imag(complex(val)) if isinstance(val, (complex, np.complexfloating)) else float(val)


def _rows_fn(a: Any) -> int:
    """Mathcad rows(M): returns 0 for scalars, N for 1D vectors, R for 2D matrices."""
    raw = a.magnitude if isinstance(a, pint.Quantity) else a
    if isinstance(raw, (str, bytes)):
        return 0
    arr = np.asarray(raw)
    return int(arr.shape[0]) if arr.ndim >= 1 else 0


def _cols_fn(a: Any) -> int:
    """Mathcad cols(M): returns 0 for scalars, 1 for 1D vectors, C for 2D matrices."""
    raw = a.magnitude if isinstance(a, pint.Quantity) else a
    if isinstance(raw, (str, bytes)):
        return 0
    arr = np.asarray(raw)
    if arr.ndim == 0:
        return 0
    return int(arr.shape[1]) if arr.ndim > 1 else 1


def _det_fn(m):
    raw_m = m.magnitude if isinstance(m, pint.Quantity) else m
    arr_raw = np.asarray(raw_m)
    is_cplx = np.iscomplexobj(arr_raw) or (
        arr_raw.dtype == object and any(isinstance(el, (complex, np.complexfloating)) for el in arr_raw.ravel())
    )
    arr = np.asarray(arr_raw, dtype=complex if is_cplx else float)
    # Scalar inside vertical bars |s| -> absolute value
    if arr.ndim == 0:
        return abs(m)
    # In Mathcad Prime, vertical bars |v| on a vector compute the Euclidean norm; on a square matrix, determinant
    if arr.ndim == 1 or (arr.ndim == 2 and arr.shape[0] != arr.shape[1]):
        val = float(np.linalg.norm(arr))
        return get_ureg().Quantity(val, m.units) if isinstance(m, pint.Quantity) else val
    det_v = np.linalg.det(arr)
    if isinstance(det_v, (complex, np.complexfloating)):
        val_out: Any = float(det_v.real) if abs(det_v.imag) < 1e-12 * max(1.0, abs(det_v.real)) else complex(det_v)
    else:
        val_out = float(det_v)
    if isinstance(m, pint.Quantity):
        return get_ureg().Quantity(val_out, m.units ** arr.shape[0])
    return val_out


def _safe_real_cosh(x: float) -> float:
    try:
        return math.cosh(x)
    except OverflowError:
        return math.inf


def _safe_real_sinh(x: float) -> float:
    try:
        return math.sinh(x)
    except OverflowError:
        return math.copysign(math.inf, x)


def _safe_real_exp(x: float) -> float:
    try:
        return math.exp(x)
    except OverflowError:
        return math.inf if x > 0.0 else 0.0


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
    ureg = get_ureg()
    if isinstance(m, pint.Quantity):
        raw_q = np.asarray(m.magnitude)
        arr = np.asarray(raw_q, dtype=complex if np.iscomplexobj(raw_q) else float)
        inv_a = np.linalg.inv(arr)
        if np.iscomplexobj(inv_a) and _is_negligible_complex_array(inv_a):
            inv_a = np.real(inv_a)
        return ureg.Quantity(inv_a, m.units ** (-1))
    arr = np.asarray(m)
    if arr.dtype == object and arr.ndim == 2 and arr.shape[0] == arr.shape[1]:
        has_q = any(isinstance(el, pint.Quantity) for el in arr.ravel())
        if not has_q:
            is_c = any(isinstance(el, (complex, np.complexfloating)) for el in arr.ravel())
            arr_f = np.asarray(arr, dtype=complex if is_c else float)
            inv_a = np.linalg.inv(arr_f)
            if np.iscomplexobj(inv_a) and _is_negligible_complex_array(inv_a):
                inv_a = np.real(inv_a)
            return inv_a
        # Heterogeneous Pint Quantity matrix (e.g. normal equations with mixed units per row/col)
        n = arr.shape[0]
        is_c = any(isinstance(el.magnitude if isinstance(el, pint.Quantity) else el, (complex, np.complexfloating)) for el in arr.ravel())
        mags = np.zeros((n, n), dtype=complex if is_c else float)
        units_grid: list[list[pint.Unit]] = []
        for i in range(n):
            u_row: list[pint.Unit] = []
            for j in range(n):
                el = arr[i, j]
                if isinstance(el, pint.Quantity):
                    eb = el.to_base_units()
                    mags[i, j] = complex(eb.magnitude) if is_c else float(eb.magnitude)
                    u_row.append(eb.units)
                else:
                    mags[i, j] = complex(el) if is_c else float(el)
                    u_row.append(ureg.dimensionless)
            units_grid.append(u_row)
        inv_mags = np.linalg.inv(mags)
        # Recover dimensional scaling: M[i,j] ~ row_u[i] * col_u[j] => inv[i,j] ~ 1 / (col_u[i] * row_u[j])
        col_u = [units_grid[0][j] for j in range(n)]
        row_u = [units_grid[i][0] / col_u[0] for i in range(n)]
        out = np.empty((n, n), dtype=object)
        for i in range(n):
            for j in range(n):
                u_ij = (col_u[i] * row_u[j]) ** (-1)
                v_ij = complex(inv_mags[i, j]) if is_c else float(inv_mags[i, j])
                if isinstance(v_ij, complex) and v_ij.imag == 0.0:
                    v_ij = float(v_ij.real)
                q_ij = ureg.Quantity(v_ij, u_ij).to_reduced_units()
                out[i, j] = (q_ij.magnitude if isinstance(q_ij.magnitude, complex) else float(q_ij.magnitude)) if q_ij.dimensionless else q_ij
        return out
    arr_f = np.asarray(arr, dtype=complex if np.iscomplexobj(arr) else float)
    inv_a = np.linalg.inv(arr_f)
    if np.iscomplexobj(inv_a) and _is_negligible_complex_array(inv_a):
        inv_a = np.real(inv_a)
    return inv_a


def _mc_product_step(left: Any, right: Any, vectorize_mode: bool = False) -> Any:
    """Multiply two factors using Mathcad semantics (vector dot / matrix product when not vectorized)."""
    if not vectorize_mode:
        l_is_arr = isinstance(left, np.ndarray) or (isinstance(left, pint.Quantity) and isinstance(left.magnitude, np.ndarray))
        r_is_arr = isinstance(right, np.ndarray) or (isinstance(right, pint.Quantity) and isinstance(right.magnitude, np.ndarray))
        if l_is_arr and r_is_arr:
            lu = left.units if isinstance(left, pint.Quantity) else None
            ru = right.units if isinstance(right, pint.Quantity) else None
            la = np.asarray(left.magnitude if isinstance(left, pint.Quantity) else left)
            ra = np.asarray(right.magnitude if isinstance(right, pint.Quantity) else right)
            l_col = la.ndim == 2 and la.shape[1] == 1
            r_col = ra.ndim == 2 and ra.shape[1] == 1
            # Dot-product only for genuine column vectors (n, 1); keep 1D range-broadcast slices elementwise.
            if l_col and r_col and la.shape[0] == ra.shape[0] and la.shape[0] > 1:
                dot_val = np.vdot(la.ravel(), ra.ravel())
                if isinstance(dot_val, np.generic):
                    dot_val = dot_val.item()
                ureg = get_ureg()
                if lu is not None and ru is not None:
                    return ureg.Quantity(dot_val, lu * ru)
                if lu is not None:
                    return ureg.Quantity(dot_val, lu)
                if ru is not None:
                    return ureg.Quantity(dot_val, ru)
                return dot_val
            if (
                (la.ndim == 2 and ra.ndim == 2 and la.shape[1] == ra.shape[0])
                or (la.ndim == 2 and ra.ndim == 1 and la.shape[1] == ra.shape[0])
                or (la.ndim == 1 and ra.ndim == 2 and la.shape[0] == ra.shape[0])
            ):
                return _matmul_any(left, right)
    return left * right


def _matmul_any(left: Any, right: Any) -> Any:
    """Matrix multiplication supporting plain ndarrays, Pint Quantities, and object-dtype Quantity matrices."""
    ureg = get_ureg()
    lu = left.units if isinstance(left, pint.Quantity) else None
    ru = right.units if isinstance(right, pint.Quantity) else None
    la = np.asarray(left.magnitude if isinstance(left, pint.Quantity) else left)
    ra = np.asarray(right.magnitude if isinstance(right, pint.Quantity) else right)

    if la.dtype == object or ra.dtype == object:
        # Promote to 2D for explicit elementwise sum-of-products preserving per-cell Pint units
        la2 = la.reshape(-1, 1) if la.ndim == 1 else la
        ra2 = ra.reshape(-1, 1) if ra.ndim == 1 else ra
        m, k = la2.shape
        k2, p = ra2.shape
        if k != k2:
            raise ValueError(f"Matrix shapes {la2.shape} and {ra2.shape} not aligned")
        out = np.empty((m, p), dtype=object)
        for i in range(m):
            for j in range(p):
                acc = None
                for t in range(k):
                    a_el = ureg.Quantity(la2[i, t], lu) if lu is not None else la2[i, t]
                    b_el = ureg.Quantity(ra2[t, j], ru) if ru is not None else ra2[t, j]
                    a_mag = a_el.magnitude if isinstance(a_el, pint.Quantity) else a_el
                    b_mag = b_el.magnitude if isinstance(b_el, pint.Quantity) else b_el
                    if (
                        isinstance(a_mag, (int, float, np.integer, np.floating))
                        and not isinstance(a_mag, bool)
                        and float(a_mag) == 0.0
                    ) or (
                        isinstance(b_mag, (int, float, np.integer, np.floating))
                        and not isinstance(b_mag, bool)
                        and float(b_mag) == 0.0
                    ):
                        continue
                    term = a_el * b_el
                    if isinstance(term, pint.Quantity):
                        term = term.to_base_units()
                    acc = term if acc is None else (acc + term)
                if acc is None:
                    acc = 0.0
                if isinstance(acc, pint.Quantity):
                    acc = acc.to_reduced_units()
                    if acc.dimensionless:
                        mag_acc = acc.magnitude
                        acc = _snap_zero_imag(complex(mag_acc)) if isinstance(mag_acc, (complex, np.complexfloating)) else float(mag_acc)
                out[i, j] = acc
        if p == 1 and ra.ndim == 1:
            return _pack_homogeneous_object_array(out.ravel())
        return _pack_homogeneous_object_array(out)

    res = la @ ra
    if lu is not None and ru is not None:
        return ureg.Quantity(res, lu * ru)
    if lu is not None:
        return ureg.Quantity(res, lu)
    if ru is not None:
        return ureg.Quantity(res, ru)
    return res


def _if_cond_fn(cond: Any, a: Any, b: Any) -> Any:
    """Scalar and elementwise NumPy/Pint conditional `if(cond, a, b)`."""
    if isinstance(cond, pint.Quantity):
        cond = cond.magnitude
    if isinstance(cond, np.ndarray):
        ureg = get_ureg()
        au = a.units if isinstance(a, pint.Quantity) else None
        bu = b.units if isinstance(b, pint.Quantity) else None
        am = a.magnitude if isinstance(a, pint.Quantity) else a
        bm = b.magnitude if isinstance(b, pint.Quantity) else b
        if au is not None and bu is not None:
            bm = b.to(au).magnitude
            return ureg.Quantity(np.where(cond, am, bm), au)
        if au is not None and isinstance(bm, (int, float, np.number)) and float(bm) == 0.0:
            return ureg.Quantity(np.where(cond, am, 0.0), au)
        if bu is not None and isinstance(am, (int, float, np.number)) and float(am) == 0.0:
            return ureg.Quantity(np.where(cond, 0.0, bm), bu)
        return np.where(cond, am, bm)
    return a if cond else b


def _vectorize_apply(fn: Any, args: list[Any], kwargs: dict[str, Any]) -> Any:
    """Elementwise fallback for Mathcad vectorize(f(v1, v2, ...)) when f uses scalar control flow."""
    ureg = get_ureg()
    arr_shapes = []
    for a in args:
        m = a.magnitude if isinstance(a, pint.Quantity) else a
        if isinstance(m, np.ndarray):
            arr_shapes.append(m.shape)
    if not arr_shapes:
        return fn(*args, **kwargs)
    target_shape = arr_shapes[0]
    n_elems = int(np.prod(target_shape))
    if n_elems > 50000:
        raise ValueError(f"Vectorized scalar fallback exceeded limit ({n_elems} elements)")
    prep_args: list[tuple[int, Any, Any]] = []
    for a in args:
        if isinstance(a, pint.Quantity) and isinstance(a.magnitude, np.ndarray):
            if not a._units:
                prep_args.append((1, a.magnitude.ravel().tolist(), None))
            elif a.dimensionless and "degree" not in a._units and "radian" not in a._units:
                a_base = a.to_base_units()
                if not a_base._units:
                    prep_args.append((1, np.asarray(a_base.magnitude).ravel().tolist(), None))
                else:
                    prep_args.append((2, a.magnitude.ravel().tolist(), a.units))
            else:
                prep_args.append((2, a.magnitude.ravel().tolist(), a.units))
        elif isinstance(a, np.ndarray):
            prep_args.append((1, a.ravel().tolist(), None))
        elif isinstance(a, pint.Quantity) and not a._units and not isinstance(a.magnitude, np.ndarray):
            prep_args.append((0, a.magnitude.item() if isinstance(a.magnitude, np.generic) else a.magnitude, None))
        else:
            prep_args.append((0, a, None))

    q_cls = ureg.Quantity
    results: list[Any] = []
    for idx in range(n_elems):
        el_args = [
            val[idx] if kind == 1 else (q_cls(val[idx], u_a) if kind == 2 else val)
            for kind, val, u_a in prep_args
        ]
        results.append(fn(*el_args, **kwargs))

    if results and all(isinstance(r, pint.Quantity) for r in results):
        u0 = results[0].units
        u0_raw = results[0]._units
        conv_mags = [r.magnitude if r._units == u0_raw else r.to(u0).magnitude for r in results]
        has_c = any(isinstance(m, (complex, np.complexfloating)) for m in conv_mags)
        cast_fn = complex if has_c else float
        mags = np.array([cast_fn(m) for m in conv_mags], dtype=complex if has_c else float).reshape(target_shape)
        return q_cls(mags, u0)
    if results and all(isinstance(r, (int, float, complex, np.number, bool)) for r in results):
        has_c = any(isinstance(r, (complex, np.complexfloating)) for r in results)
        cast_fn = complex if has_c else float
        return np.array([cast_fn(r) for r in results], dtype=complex if has_c else float).reshape(target_shape)
    out = np.empty(n_elems, dtype=object)
    for idx, r in enumerate(results):
        out[idx] = r
    return out.reshape(target_shape)


def _object_array_scale(arr: np.ndarray, scalar: Any, *, op: str = "mul", left_scalar: bool = False) -> np.ndarray:
    """Elementwise multiply/divide an object-dtype Quantity matrix by a scalar or Pint Quantity."""
    out = np.empty(arr.shape, dtype=object)
    for idx in np.ndindex(arr.shape):
        el = arr[idx]
        if op == "mul":
            val = (scalar * el) if left_scalar else (el * scalar)
        else:
            val = (scalar / el) if left_scalar else (el / scalar)
        out[idx] = val
    return out


def _fderiv_fn(fn: Any, order: Any = 1):
    """Return numeric derivative callable for Mathcad <ml:functionDerivative> (f'(x))."""
    ord_i = max(1, int(round(float(_strip_if_dimensionless(order)))))
    ureg = get_ureg()

    def _deriv(x: Any) -> Any:
        xu = x.units if isinstance(x, pint.Quantity) else None
        x0 = float(x.magnitude) if isinstance(x, pint.Quantity) else float(x)

        def _is_cpx(v_chk: Any) -> bool:
            raw_c = v_chk.magnitude if isinstance(v_chk, pint.Quantity) else v_chk
            return isinstance(raw_c, (complex, np.complexfloating)) and abs(float(raw_c.imag)) > 1e-12

        if ord_i == 2:
            h = max(1e-4, abs(x0) * 1e-4)
            xp = ureg.Quantity(x0 + h, xu) if xu is not None else (x0 + h)
            x_mid = ureg.Quantity(x0, xu) if xu is not None else x0
            xm = ureg.Quantity(x0 - h, xu) if xu is not None else (x0 - h)
            denom = ureg.Quantity(h * h, xu ** 2) if xu is not None else (h * h)
            return (fn(xp) - 2.0 * fn(x_mid) + fn(xm)) / denom
        h = max(1e-6, abs(x0) * 1e-6)
        xp = ureg.Quantity(x0 + h, xu) if xu is not None else (x0 + h)
        xm = ureg.Quantity(x0 - h, xu) if xu is not None else (x0 - h)
        denom = ureg.Quantity(2.0 * h, xu) if xu is not None else (2.0 * h)
        fp = fn(xp)
        fm = fn(xm)
        if _is_cpx(fm) and not _is_cpx(fp):
            x_mid = ureg.Quantity(x0, xu) if xu is not None else x0
            xp2 = ureg.Quantity(x0 + 2.0 * h, xu) if xu is not None else (x0 + 2.0 * h)
            return (-3.0 * fn(x_mid) + 4.0 * fp - fn(xp2)) / denom
        if _is_cpx(fp) and not _is_cpx(fm):
            x_mid = ureg.Quantity(x0, xu) if xu is not None else x0
            xm2 = ureg.Quantity(x0 - 2.0 * h, xu) if xu is not None else (x0 - 2.0 * h)
            return (3.0 * fn(x_mid) - 4.0 * fm + fn(xm2)) / denom
        return (fp - fm) / denom

    return _deriv


def _transpose_fn(m):
    if isinstance(m, pint.Quantity):
        arr = np.asarray(m.magnitude)
        if arr.ndim == 1:
            return get_ureg().Quantity(arr.reshape(1, -1), m.units)
        return get_ureg().Quantity(np.transpose(arr), m.units)
    arr = np.asarray(m)
    if arr.ndim == 1:
        return arr.reshape(1, -1)
    return np.transpose(arr)


def _stack_or_augment(args: tuple[Any, ...], axis: int) -> Any:
    """Pint-aware Mathcad stack (axis=0) / augment (axis=1).

    Preserves physical units when all arguments share compatible dimensionality
    (treating bare scalar/array zeros as zero in the target unit, matching Mathcad Prime).
    """
    ureg = get_ureg()
    first_q = next((a for a in args if isinstance(a, pint.Quantity)), None)
    if first_q is not None:
        u0 = first_q.units
        compat_arrs: list[np.ndarray] = []
        all_compat = True
        for a in args:
            if isinstance(a, pint.Quantity):
                try:
                    raw_m = np.asarray(a.to(u0).magnitude)
                    v = np.asarray(raw_m, dtype=complex if np.iscomplexobj(raw_m) else float)
                except Exception:
                    all_compat = False
                    break
            else:
                v_raw = np.asarray(a)
                if v_raw.dtype == object:
                    all_compat = False
                    break
                if np.all(v_raw == 0):
                    v = np.zeros_like(v_raw, dtype=float)
                elif u0 == ureg.dimensionless:
                    v = np.asarray(v_raw, dtype=float)
                else:
                    all_compat = False
                    break
            if v.ndim == 0:
                v = v.reshape(1, 1)
            elif v.ndim == 1:
                v = v.reshape(-1, 1)
            compat_arrs.append(v)
        if all_compat and compat_arrs:
            stacked = np.vstack(compat_arrs) if axis == 0 else np.hstack(compat_arrs)
            return ureg.Quantity(stacked, u0)

    if first_q is not None:
        # Mixed-unit stack/augment (e.g. augment(ones(n), Xs [m], Ys [m])):
        # preserve per-cell Pint Quantities in an object-dtype matrix (matching Mathcad Prime)
        # so downstream matrix multiplication with heterogeneous unit vectors stays dimensionally valid.
        obj_arrs: list[np.ndarray] = []
        for a in args:
            if isinstance(a, pint.Quantity):
                mag = np.asarray(a.magnitude)
                if mag.ndim == 0:
                    mag = mag.reshape(1, 1)
                elif mag.ndim == 1:
                    mag = mag.reshape(-1, 1)
                blk = np.empty(mag.shape, dtype=object)
                for idx_c, val_c in np.ndenumerate(mag):
                    blk[idx_c] = ureg.Quantity(val_c, a.units)
                obj_arrs.append(blk)
            else:
                v = np.asarray(a, dtype=object)
                if v.ndim == 0:
                    v = v.reshape(1, 1)
                elif v.ndim == 1:
                    v = v.reshape(-1, 1)
                obj_arrs.append(v)
        return np.vstack(obj_arrs) if axis == 0 else np.hstack(obj_arrs)

    arrs = []
    for a in args:
        v = np.asarray(a)
        if v.ndim == 0:
            v = v.reshape(1, 1)
        elif v.ndim == 1:
            v = v.reshape(-1, 1)
        arrs.append(v)
    return np.vstack(arrs) if axis == 0 else np.hstack(arrs)


def _stack_fn(*args):
    return _stack_or_augment(args, axis=0)


def _augment_fn(*args):
    return _stack_or_augment(args, axis=1)


def _flatten_1d_with_unit(arr: Any) -> tuple[np.ndarray, Any]:
    """Flatten a 1D or column (N, 1) vector (including Quantity or object arrays of Quantities) to 1D float64 + unit."""
    if isinstance(arr, pint.Quantity):
        return np.asarray(arr.magnitude, dtype=float).ravel(), arr.units
    raw = np.asarray(arr, dtype=object) if isinstance(arr, (list, tuple)) else np.asarray(arr)
    if raw.dtype == object:
        items = list(raw.ravel())
        # Unwrap nested 1-element lists/arrays if present
        flat: list[Any] = []
        for it in items:
            if isinstance(it, (list, tuple, np.ndarray)) and not isinstance(it, pint.Quantity):
                sub = np.asarray(it, dtype=object).ravel()
                flat.extend(list(sub))
            else:
                flat.append(it)
        first_q = next((it for it in flat if isinstance(it, pint.Quantity)), None)
        if first_q is not None:
            u = first_q.units
            vals = [
                float(it.to(u).magnitude) if isinstance(it, pint.Quantity) else float(it)
                for it in flat
            ]
            return np.asarray(vals, dtype=float), u
        return np.asarray([float(it) for it in flat], dtype=float), None
    return np.asarray(raw, dtype=float).ravel(), None


def _linterp_fn(xs, ys, xq):
    x_arr, x_u = _flatten_1d_with_unit(xs)
    y_arr, y_u = _flatten_1d_with_unit(ys)
    if x_arr.size > 1 and np.any(np.diff(x_arr) < 0):
        order = np.argsort(x_arr)
        x_arr = x_arr[order]
        y_arr = y_arr[order]
    xq_mag = xq.magnitude if isinstance(xq, pint.Quantity) else xq
    if isinstance(xq_mag, (np.ndarray, list, tuple)):
        q_arr = xq.to(x_u).magnitude if (isinstance(xq, pint.Quantity) and x_u is not None) else xq_mag
        q_arr = np.asarray(q_arr, dtype=float)
        res_arr = np.interp(q_arr, x_arr, y_arr)
        return get_ureg().Quantity(res_arr, y_u) if y_u is not None else res_arr
    if isinstance(xq, pint.Quantity) and x_u is not None:
        x_val = float(xq.to(x_u).magnitude)
    else:
        x_val = float(xq_mag)
    res = float(np.interp(x_val, x_arr, y_arr))
    return get_ureg().Quantity(res, y_u) if y_u is not None else res


def _cspline_fn(xs, ys, xq):
    x_arr, x_u = _flatten_1d_with_unit(xs)
    y_arr, y_u = _flatten_1d_with_unit(ys)
    if x_arr.size > 1 and np.any(np.diff(x_arr) < 0):
        order = np.argsort(x_arr)
        x_arr = x_arr[order]
        y_arr = y_arr[order]
    spline = sp_interp.CubicSpline(x_arr, y_arr)
    xq_mag = xq.magnitude if isinstance(xq, pint.Quantity) else xq
    if isinstance(xq_mag, (np.ndarray, list, tuple)):
        q_arr = xq.to(x_u).magnitude if (isinstance(xq, pint.Quantity) and x_u is not None) else xq_mag
        q_arr = np.asarray(q_arr, dtype=float)
        res_arr = np.asarray(spline(q_arr), dtype=float)
        return get_ureg().Quantity(res_arr, y_u) if y_u is not None else res_arr
    if isinstance(xq, pint.Quantity) and x_u is not None:
        x_val = float(xq.to(x_u).magnitude)
    else:
        x_val = float(xq_mag)
    res = float(spline(x_val))
    return get_ureg().Quantity(res, y_u) if y_u is not None else res


def _atan2_fn(x: Any, y: Any) -> pint.Quantity:
    """Mathcad `atan2(x, y)` in (-pi, pi] with strict physical dimension alignment."""
    ureg = get_ureg()
    x_is_q = isinstance(x, pint.Quantity)
    y_is_q = isinstance(y, pint.Quantity)
    if x_is_q and y_is_q:
        yv = float(y.to(x.units).magnitude)
        xv = float(x.magnitude)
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
    return ureg.Quantity(math.atan2(yv, xv), "rad")


def _make_base_env(origin: int = 0) -> dict[str, Any]:
    ureg = get_ureg()
    env: dict[str, Any] = {
        "pi": math.pi,
        "π": math.pi,
        "e": math.e,
        "e_const": math.e,
        "g_0": ureg.Quantity(9.80665, "m / s**2"),
        "g_n": ureg.Quantity(9.80665, "m / s**2"),
        "μ_0": ureg.Quantity(4e-7 * math.pi, "H / m"),
        "mu_0": ureg.Quantity(4e-7 * math.pi, "H / m"),
        "ε_0": ureg.Quantity(8.8541878128e-12, "F / m"),
        "c_0": ureg.Quantity(299792458.0, "m / s"),
        "alpha_fs": 7.2973525693e-3,
        "NaN": float("nan"),
        "nan": float("nan"),
        "Φ": lambda x: (np.where(np.asarray(x.magnitude if isinstance(x, pint.Quantity) else x) >= 0, 1.0, 0.0) if isinstance(x.magnitude if isinstance(x, pint.Quantity) else x, np.ndarray) else (1.0 if float(_strip_if_dimensionless(x)) >= 0.0 else 0.0)),
        "Heaviside": lambda x: (np.where(np.asarray(x.magnitude if isinstance(x, pint.Quantity) else x) >= 0, 1.0, 0.0) if isinstance(x.magnitude if isinstance(x, pint.Quantity) else x, np.ndarray) else (1.0 if float(_strip_if_dimensionless(x)) >= 0.0 else 0.0)),
        "Γ": lambda x: math.gamma(float(_strip_if_dimensionless(x))),
        # Orthogonal polynomials (Mathcad Prime builtins)
        "Leg": lambda n, x: float(sp.legendre(int(round(float(_strip_if_dimensionless(n)))), float(_strip_if_dimensionless(x)))),
        "Her": lambda n, x: float(sp.hermite(int(round(float(_strip_if_dimensionless(n)))), float(_strip_if_dimensionless(x)))),
        "Lag": lambda n, x: float(sp.laguerre(int(round(float(_strip_if_dimensionless(n)))), float(_strip_if_dimensionless(x)))),
        "Tcheb": lambda n, x: float(sp.chebyshevt(int(round(float(_strip_if_dimensionless(n)))), float(_strip_if_dimensionless(x)))),
        "Ucheb": lambda n, x: float(sp.chebyshevu(int(round(float(_strip_if_dimensionless(n)))), float(_strip_if_dimensionless(x)))),
        "Jac": lambda n, a, b, x: float(sp.jacobi(int(round(float(_strip_if_dimensionless(n)))), float(_strip_if_dimensionless(a)), float(_strip_if_dimensionless(b)), float(_strip_if_dimensionless(x)))),
        # Math functions
        "sin": lambda x: _math_unary(math.sin, x),
        "Sin": lambda x: _math_unary(math.sin, x),
        "cos": lambda x: _math_unary(math.cos, x),
        "Cos": lambda x: _math_unary(math.cos, x),
        "tan": lambda x: _math_unary(math.tan, x),
        "Tan": lambda x: _math_unary(math.tan, x),
        "asin": lambda x: ureg.Quantity(_math_unary(math.asin, x), "rad"),
        "acos": lambda x: ureg.Quantity(_math_unary(math.acos, x), "rad"),
        "atan": lambda x: ureg.Quantity(_math_unary(math.atan, x), "rad"),
        "atan2": _atan2_fn,
        "sinh": lambda x: _math_unary(math.sinh, x),
        "cosh": lambda x: _math_unary(math.cosh, x),
        "tanh": lambda x: _math_unary(math.tanh, x),
        "sqrt": _sqrt_fn,
        "Sqrt": _sqrt_fn,
        "abs": _abs_fn,
        "Abs": _abs_fn,
        "exp": lambda x: _math_unary(math.exp, x),
        "Exp": lambda x: _math_unary(math.exp, x),
        "ln": _mc_ln,
        "Ln": _mc_ln,
        "log": _mc_log,
        "Log": _mc_log,
        "log10": lambda x: _math_unary(math.log10, x),
        "ceil": lambda x: (
            np.ceil(np.asarray(_strip_if_dimensionless(x), dtype=float))
            if isinstance(_strip_if_dimensionless(x), np.ndarray)
            else math.ceil(float(_strip_if_dimensionless(x)))
        ),
        "floor": lambda x: (
            np.floor(np.asarray(_strip_if_dimensionless(x), dtype=float))
            if isinstance(_strip_if_dimensionless(x), np.ndarray)
            else math.floor(float(_strip_if_dimensionless(x)))
        ),
        "round": lambda x, n=0: round(float(_strip_if_dimensionless(x)), int(n)),
        "min": _mc_min,
        "Min": _mc_min,
        "max": _mc_max,
        "Max": _mc_max,
        "mean": lambda *a: _mc_stat_reduce(a, kind="mean"),
        "stdev": lambda *a: _mc_stat_reduce(a, kind="stdev"),
        "Stdev": lambda *a: _mc_stat_reduce(a, kind="Stdev"),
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
        "rows": _rows_fn,
        "cols": _cols_fn,
        "prod_vec": lambda a: (
            ureg.Quantity(float(np.prod(a.magnitude)), a.units ** int(np.asarray(a.magnitude).size))
            if isinstance(a, pint.Quantity)
            else float(np.prod(np.asarray(a, dtype=float)))
        ),
        "fderiv": _fderiv_fn,
        "clear": lambda *args: True,
        "runif": lambda m, a=0.0, b=1.0: np.random.uniform(float(_strip_if_dimensionless(a)), float(_strip_if_dimensionless(b)), int(round(float(_strip_if_dimensionless(m))))),
        # Interpolation
        "linterp": _linterp_fn,
        "cspline": _cspline_fn,
        # Conditionals
        "if_cond": _if_cond_fn,
        "if_v": _if_cond_fn,
        "Q": make_quantity,
        "__om_unit__": _make_unit_token,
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
    # Python AST rejects U+221E inside identifiers too, so normalize `∞` -> `inf` consistently on LHS and RHS
    s = s.replace("∞", "inf")
    # Replace Unicode operators & canonicalize equivalent Unicode identifiers (μ/µ, φ/ϕ, π/ϖ, K/K, fullwidth)
    s = unicodedata.normalize("NFKC", s).translate(_UNICODE_IDENT_CANON_MAP)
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

    # Imaginary literal: "4i" -> "4j" (only standalone numeric literals, never identifiers like x1i)
    s = re.sub(r"(?<![A-Za-zА-Яа-яЁёΑ-Ωα-ω_0-9.])(\d+(?:\.\d+)?)i\b", r"\1j", s)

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
    # Avoid breaking scientific notation like 1.5e-6, 2E+3, or 1e25 (even if variable `e25` exists).
    def _num_unit_sub(m: re.Match[str]) -> str:
        num = m.group(1)
        space = m.group(2)
        ident = m.group(3)
        if not space:
            if ident in ("j", "J"):
                return m.group(0)
            if "e" not in num.lower() and (ident in ("e", "E") or re.fullmatch(r"[eE]\d+", ident)):
                return m.group(0)
        if ident in ("and", "or", "not", "in", "is", "if", "else", "for"):
            return m.group(0)
        return f"{num}*{ident}"

    s = re.sub(
        r"(?<![A-Za-zА-Яа-яЁёΑ-Ωα-ω_0-9.])(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(\s*)([A-Za-zА-Яа-яЁёΑ-Ωα-ω°][A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_°]*)",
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

    s = re.sub(r"(?:[^\W\d]|°)(?:[\w°])*", _unit_alias_sub, s)
    for idx, lit in enumerate(str_literals):
        s = s.replace(f"__OMSTR_{idx}__", lit)
    return s


_CALCULUS_CALL_NAMES = frozenset(("integrate", "diff", "summation", "mproduct", "root", "limit"))


def _eval_calculus_calls(
    expr: str,
    env: dict[str, Any],
    defined_vars: set[str],
    tree: ast.Expression | None = None,
) -> Any:
    """Handle special calculus primitives: integrate(expr, var, a, b), diff(expr, var, at), summation(expr, var, a, b)."""
    ureg = get_ureg()

    # Check top-level integrate(...) / diff(...) / summation(...) / mproduct(...)
    if tree is None:
        tree = _parse_ast_cached(expr)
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

            # Probe interior points to discover integrand unit (avoiding exact-midpoint singularities like sinc)
            integrand_tree = _parse_ast_cached(integrand_src)
            dv_int = defined_vars | {var_name}
            use_fast_int = not any(k in integrand_src for k in ("summation(", "mproduct(", "integrate(", "diff("))

            # Fast-path additive cumulative-integral cache inside range loops (Simpson 2-eval step):
            # skips interior probing & quad when integrating over consecutive monotone sub-intervals
            # int_a^{b_k} = int_a^{b_{k-1}} + int_{b_{k-1}}^{b_k}.
            # Disabled whenever the integrand itself depends on an enclosing range loop variable
            # (e.g. Fourier / Legendre / Chebyshev / Bessel projections `A[n] := integrate(f(x)*P(n,x), x, -pi, pi)`).
            cum_cache = env.get("_om_quad_cum_cache")
            loop_vars = env.get("_om_quad_loop_vars")
            if isinstance(cum_cache, dict) and loop_vars:
                int_free_names = set(re.findall(r"[^\W\d_]\w*", integrand_src)) - {var_name}
                if int_free_names & set(loop_vars):
                    cum_cache = None
            cum_key: tuple[Any, ...] | None = None
            if isinstance(cum_cache, dict) and math.isfinite(a_num) and math.isfinite(b_num) and abs(b_num - a_num) < 1e12:
                cum_key = (integrand_src, var_name, round(a_num, 12), str(x_unit or ""))
                prev_entry = cum_cache.get(cum_key)
                if prev_entry is not None:
                    b_prev, val_prev, y_unit_prev, f_b_prev = prev_entry
                    span_step = abs(b_num - b_prev)
                    span_full = max(1e-12, abs(b_num - a_num))
                    if span_step < 1e-15:
                        val_fast = val_prev
                        if y_unit_prev is not None and x_unit is not None:
                            return simplify_quantity(ureg.Quantity(val_fast, y_unit_prev * x_unit))
                        if y_unit_prev is not None:
                            return simplify_quantity(ureg.Quantity(val_fast, y_unit_prev))
                        if x_unit is not None:
                            return simplify_quantity(ureg.Quantity(val_fast, x_unit))
                        return float(val_fast)
                    if span_step <= 0.55 * span_full and f_b_prev is not None and math.isfinite(f_b_prev):
                        try:
                            le_fast = dict(env)

                            def _f_fast(xv: float) -> float:
                                le_fast[var_name] = ureg.Quantity(xv, x_unit) if x_unit is not None else xv
                                yv = _eval_parsed_ast(integrand_tree, le_fast, dv_int) if use_fast_int else _eval_ast_expr(integrand_src, le_fast, dv_int)
                                if y_unit_prev is not None and isinstance(yv, pint.Quantity):
                                    yv = yv.to(y_unit_prev).magnitude
                                if isinstance(yv, (complex, np.complexfloating)) and abs(float(yv.imag)) < 1e-8 * max(1.0, abs(float(yv.real))):
                                    return float(yv.real)
                                return float(yv)

                            h_step = b_num - b_prev
                            f_mid = _f_fast(0.5 * (b_prev + b_num))
                            f_new = _f_fast(b_num)
                            if math.isfinite(f_mid) and math.isfinite(f_new):
                                d_trap = 0.5 * h_step * (f_b_prev + f_new)
                                d_simp = (h_step / 6.0) * (f_b_prev + 4.0 * f_mid + f_new)
                                if abs(d_simp - d_trap) <= 2e-3 * max(1e-12, abs(val_prev) + abs(d_simp)):
                                    val_fast = val_prev + d_simp
                                    cum_cache[cum_key] = (b_num, val_fast, y_unit_prev, f_new)
                                    if y_unit_prev is not None and x_unit is not None:
                                        return simplify_quantity(ureg.Quantity(val_fast, y_unit_prev * x_unit))
                                    if y_unit_prev is not None:
                                        return simplify_quantity(ureg.Quantity(val_fast, y_unit_prev))
                                    if x_unit is not None:
                                        return simplify_quantity(ureg.Quantity(val_fast, x_unit))
                                    return float(val_fast)
                        except Exception:
                            pass

            probe_y = None
            probe_err: Exception | None = None
            if math.isfinite(a_num) and math.isfinite(b_num):
                probe_pts = [a_num + frac * (b_num - a_num) for frac in (0.5, 0.37123, 0.62877, 0.21132, 0.78868)]
            elif not math.isfinite(a_num) and math.isfinite(b_num):
                probe_pts = [b_num - d for d in (1.0, 2.0, 0.5, 5.0, 10.0)]
            elif math.isfinite(a_num) and not math.isfinite(b_num):
                probe_pts = [a_num + d for d in (1.0, 2.0, 0.5, 5.0, 10.0)]
            else:
                probe_pts = [0.0, 1.0, -1.0, 2.0, -2.0]
            is_complex_int = False
            dt_probe = 0.0
            calls_prog = False
            for pt in probe_pts:
                probe_env = dict(env)
                probe_env[var_name] = ureg.Quantity(pt, x_unit) if x_unit is not None else pt

                def _num_val(val_c: Any) -> float | complex:
                    if isinstance(val_c, pint.Quantity):
                        val_c = val_c.magnitude
                    if isinstance(val_c, (complex, np.complexfloating)):
                        if abs(float(val_c.imag)) < 1e-8 * max(1.0, abs(float(val_c.real))):
                            return float(val_c.real)
                        return complex(val_c)
                    return float(val_c)

                try:
                    pseq0 = get_program_call_count()
                    t0_pr = time.monotonic()
                    cand_y = _eval_parsed_ast(integrand_tree, probe_env, dv_int) if use_fast_int else _eval_ast_expr(integrand_src, probe_env, dv_int)
                    dt_cand = time.monotonic() - t0_pr
                    pseq1 = get_program_call_count()
                    cand_mag = _num_val(cand_y)
                    if isinstance(cand_mag, complex):
                        if math.isfinite(cand_mag.real) and math.isfinite(cand_mag.imag):
                            probe_y = cand_y
                            dt_probe = dt_cand
                            calls_prog = pseq1 != pseq0
                            is_complex_int = True
                            break
                    elif math.isfinite(cand_mag):
                        probe_y = cand_y
                        dt_probe = dt_cand
                        calls_prog = pseq1 != pseq0
                        break
                except (ZeroDivisionError, ValueError, OverflowError) as exc:
                    probe_err = exc
            if probe_y is None:
                if probe_err is not None:
                    raise probe_err
                raise ValueError("Unable to evaluate integrand at interior probe points")
            y_unit = probe_y.units if isinstance(probe_y, pint.Quantity) else None

            t0_quad = time.monotonic()
            int_deadline = env.get("_om_int_deadline")
            active_dl = get_active_deadline()
            if active_dl is not None:
                int_deadline = min(int_deadline, active_dl) if int_deadline is not None else active_dl
            if int_deadline is not None and t0_quad > int_deadline:
                raise RuntimeError("Numerical integral exceeded worksheet time budget")
            le_int = dict(env)

            from openmath.engine.program import _ACTIVE_DEADLINE as _OM_PROG_DL_CHK

            _slow_integrand = calls_prog or (dt_probe >= 0.00025)
            _in_heavy_int = (
                bool(env.get("_om_quad_loop_vars"))
                or (_OM_PROG_DL_CHK.get() is not None)
                or _IN_ROOT_OR_LOOP.get()
                or bool(env.get("_om_in_root"))
                or _slow_integrand
            )
            # Fast vectorized 2-level Gauss-Legendre quadrature (16 vs 32 nodes) for finite smooth integrals
            val: float | complex | None = None
            gl32_fallback: float | complex | None = None
            if use_fast_int and math.isfinite(a_num) and math.isfinite(b_num) and abs(b_num - a_num) < 1e12:
                try:
                    if abs(b_num - a_num) < 1e-15:
                        val = 0.0
                    else:
                        half_ab = 0.5 * (b_num - a_num)
                        mid_ab = 0.5 * (a_num + b_num)
                        le_vec = dict(env)
                        le_vec["__vectorize_mode__"] = True
                        with _vectorize_mode_context(True):
                            x16 = mid_ab + half_ab * _GL16_X
                            le_vec[var_name] = ureg.Quantity(x16, x_unit) if x_unit is not None else x16
                            y16_raw = _eval_parsed_ast(integrand_tree, le_vec, dv_int)
                            if y_unit is not None and isinstance(y16_raw, pint.Quantity):
                                y16_arr = np.asarray(y16_raw.to(y_unit).magnitude)
                            else:
                                y16_arr = np.asarray(y16_raw.magnitude if isinstance(y16_raw, pint.Quantity) else y16_raw)
                            if y16_arr.shape == (16,) and np.all(np.isfinite(y16_arr)):
                                if np.iscomplexobj(y16_arr):
                                    if np.max(np.abs(y16_arr.imag)) < 1e-8 * max(1.0, float(np.max(np.abs(y16_arr.real)))):
                                        y16_arr = y16_arr.real
                                    else:
                                        is_complex_int = True
                                i16 = complex(half_ab * np.dot(_GL16_W, y16_arr)) if is_complex_int else float(half_ab * np.dot(_GL16_W, y16_arr))
                                x32 = mid_ab + half_ab * _GL32_X
                                le_vec[var_name] = ureg.Quantity(x32, x_unit) if x_unit is not None else x32
                                y32_raw = _eval_parsed_ast(integrand_tree, le_vec, dv_int)
                                if y_unit is not None and isinstance(y32_raw, pint.Quantity):
                                    y32_arr = np.asarray(y32_raw.to(y_unit).magnitude)
                                else:
                                    y32_arr = np.asarray(y32_raw.magnitude if isinstance(y32_raw, pint.Quantity) else y32_raw)
                                if y32_arr.shape == (32,) and np.all(np.isfinite(y32_arr)):
                                    if np.iscomplexobj(y32_arr):
                                        if np.max(np.abs(y32_arr.imag)) < 1e-8 * max(1.0, float(np.max(np.abs(y32_arr.real)))):
                                            y32_arr = y32_arr.real
                                        else:
                                            is_complex_int = True
                                    i32 = complex(half_ab * np.dot(_GL32_W, y32_arr)) if is_complex_int else float(half_ab * np.dot(_GL32_W, y32_arr))
                                    ok32 = (math.isfinite(i32.real) and math.isfinite(i32.imag)) if isinstance(i32, complex) else math.isfinite(i32)
                                    gl_tol_vec = 1e-5 if _in_heavy_int else 1e-7
                                    if ok32:
                                        gl32_fallback = _snap_zero_imag(i32)
                                        if abs(i32 - i16) <= gl_tol_vec * max(1e-12, abs(i32)):
                                            val = gl32_fallback
                except Exception:
                    val = None

            def _f_raw(xv: float) -> float | complex:
                now_t = time.monotonic()
                if (now_t - t0_quad) > 0.9 or (int_deadline is not None and now_t > int_deadline):
                    raise TimeoutError("Numerical integral exceeded time budget")
                le_int[var_name] = ureg.Quantity(xv, x_unit) if x_unit is not None else xv
                try:
                    yv = _eval_parsed_ast(integrand_tree, le_int, dv_int) if use_fast_int else _eval_ast_expr(integrand_src, le_int, dv_int)
                except ZeroDivisionError:
                    return 0.0
                if y_unit is not None and isinstance(yv, pint.Quantity):
                    yv = yv.to(y_unit).magnitude
                if isinstance(yv, (complex, np.complexfloating)):
                    if abs(float(yv.imag)) < 1e-8 * max(1.0, abs(float(yv.real))):
                        return float(yv.real)
                    return complex(yv)
                return float(yv)

            def _f(xv: float) -> float:
                r_raw = _f_raw(xv)
                if isinstance(r_raw, complex):
                    nonlocal is_complex_int
                    is_complex_int = True
                    return float(r_raw.real)
                return float(r_raw)

            if val is None and math.isfinite(a_num) and math.isfinite(b_num) and abs(b_num - a_num) < 1e12:
                # Fast scalar 2-level Gauss-Legendre (16 vs 32 nodes) when integrand is non-vectorizable
                # (e.g. user functions with `if`/piecewise/root inside range loops) — 5-10x faster than quad
                try:
                    if abs(b_num - a_num) < 1e-15:
                        val = 0.0
                    else:
                        half_ab = 0.5 * (b_num - a_num)
                        mid_ab = 0.5 * (a_num + b_num)
                        raw16 = [_f_raw(float(mid_ab + half_ab * xk)) for xk in _GL16_X]
                        has_c16 = is_complex_int or any(isinstance(v, complex) for v in raw16)
                        if has_c16:
                            is_complex_int = True
                        y16_s = np.array(raw16, dtype=complex if has_c16 else float)
                        if np.all(np.isfinite(y16_s)):
                            i16_s = complex(half_ab * np.dot(_GL16_W, y16_s)) if has_c16 else float(half_ab * np.dot(_GL16_W, y16_s))
                            raw32 = [_f_raw(float(mid_ab + half_ab * xk)) for xk in _GL32_X]
                            has_c32 = has_c16 or any(isinstance(v, complex) for v in raw32)
                            if has_c32:
                                is_complex_int = True
                            y32_s = np.array(raw32, dtype=complex if has_c32 else float)
                            if np.all(np.isfinite(y32_s)):
                                i32_s = complex(half_ab * np.dot(_GL32_W, y32_s)) if has_c32 else float(half_ab * np.dot(_GL32_W, y32_s))
                                ok32s = (math.isfinite(i32_s.real) and math.isfinite(i32_s.imag)) if isinstance(i32_s, complex) else math.isfinite(i32_s)
                                gl_tol_sc = 2e-4 if _in_heavy_int else 1e-7
                                if ok32s:
                                    gl32_fallback = _snap_zero_imag(i32_s)
                                    if abs(i32_s - i16_s) <= gl_tol_sc * max(1e-12, abs(i32_s)):
                                        val = gl32_fallback
                except TimeoutError:
                    pass
                except Exception:
                    val = None

            if val is None:
                _finite_bounds = math.isfinite(a_num) and math.isfinite(b_num)
                _q_limit = 10 if (_slow_integrand and _finite_bounds) else (30 if _in_heavy_int else 40)
                _q_epsrel = 1e-4 if (_slow_integrand and _finite_bounds) else (1e-5 if _in_heavy_int else 1e-7)
                try:
                    import warnings as _warnings
                    with _warnings.catch_warnings():
                        _warnings.simplefilter("ignore")
                        if is_complex_int:
                            val_re, _ = sp_integrate.quad(lambda xv: float(complex(_f_raw(xv)).real), a_num, b_num, limit=_q_limit, epsrel=_q_epsrel)
                            val_im, _ = sp_integrate.quad(lambda xv: float(complex(_f_raw(xv)).imag), a_num, b_num, limit=_q_limit, epsrel=_q_epsrel)
                            val = _snap_zero_imag(complex(val_re, val_im))
                        else:
                            val_r, _err = sp_integrate.quad(_f, a_num, b_num, limit=_q_limit, epsrel=_q_epsrel)
                            if is_complex_int:
                                val_im, _ = sp_integrate.quad(lambda xv: float(complex(_f_raw(xv)).imag), a_num, b_num, limit=_q_limit, epsrel=_q_epsrel)
                                val = _snap_zero_imag(complex(val_r, val_im))
                            else:
                                val = float(val_r)
                except TimeoutError:
                    from openmath.engine.program import _ACTIVE_DEADLINE as _OM_PROG_DL

                    prog_dl = _OM_PROG_DL.get()
                    now_to = time.monotonic()
                    if (prog_dl is not None and now_to > prog_dl) or (int_deadline is not None and now_to > int_deadline):
                        if gl32_fallback is not None:
                            val = gl32_fallback
                        else:
                            raise RuntimeError("Program/integral execution exceeded time budget")
                    elif gl32_fallback is not None:
                        val = gl32_fallback
                    if val is None:
                        # Fast bounded composite Simpson fallback for strongly oscillatory integrands
                        n_pts = 41 if (int_deadline is not None and time.monotonic() > int_deadline) else 401
                        xs = np.linspace(a_num, b_num, n_pts)
                        ys = np.zeros(xs.shape, dtype=complex if is_complex_int else float)
                        t0_simp = time.monotonic()
                        for idx_i, xv in enumerate(xs):
                            if (time.monotonic() - t0_simp) > 0.4 or (int_deadline is not None and idx_i >= 11 and time.monotonic() > int_deadline):
                                xs = xs[: max(idx_i, 3)]
                                ys = ys[: max(idx_i, 3)]
                                break
                            le_int[var_name] = ureg.Quantity(float(xv), x_unit) if x_unit is not None else float(xv)
                            try:
                                yv = _eval_parsed_ast(integrand_tree, le_int, dv_int) if use_fast_int else _eval_ast_expr(integrand_src, le_int, dv_int)
                                ym = yv.to(y_unit).magnitude if y_unit is not None and isinstance(yv, pint.Quantity) else yv
                                if isinstance(ym, (complex, np.complexfloating)):
                                    if not np.iscomplexobj(ys):
                                        ys = ys.astype(complex)
                                    ys[idx_i] = complex(ym) if (math.isfinite(ym.real) and math.isfinite(ym.imag)) else 0.0
                                else:
                                    mf = float(ym)
                                    ys[idx_i] = mf if math.isfinite(mf) else 0.0
                            except (ZeroDivisionError, ValueError, OverflowError):
                                ys[idx_i] = 0.0
                        val_s = sp_integrate.simpson(ys, x=xs)
                        val = _snap_zero_imag(complex(val_s) if np.iscomplexobj(ys) else float(val_s))
            if isinstance(cum_cache, dict) and cum_key is not None and val is not None and not isinstance(val, complex) and math.isfinite(float(val)):
                f_end: float | None = None
                try:
                    f_end = _f(b_num)
                    if not math.isfinite(f_end):
                        f_end = None
                except Exception:
                    f_end = None
                cum_cache[cum_key] = (b_num, float(val), y_unit, f_end)
            val = _snap_zero_imag(val)
            if y_unit is not None and x_unit is not None:
                return simplify_quantity(ureg.Quantity(val, y_unit * x_unit))
            if y_unit is not None:
                return simplify_quantity(ureg.Quantity(val, y_unit))
            if x_unit is not None:
                return simplify_quantity(ureg.Quantity(val, x_unit))
            return val if isinstance(val, complex) else float(val)

        if fname == "diff" and len(tree.body.args) in (2, 3, 4):
            body_node = tree.body.args[0]
            body_tree = ast.Expression(body=body_node)
            body_src = ast.unparse(body_node)
            var_name = ast.unparse(tree.body.args[1]).strip()
            use_fast_diff = not any(k in body_src for k in ("summation(", "mproduct(", "integrate(", "diff("))
            if len(tree.body.args) in (3, 4):
                at_val = _eval_parsed_ast(ast.Expression(body=tree.body.args[2]), env, defined_vars)
                order = int(round(float(_strip_if_dimensionless(_eval_parsed_ast(ast.Expression(body=tree.body.args[3]), env, defined_vars))))) if len(tree.body.args) == 4 else 1
                x_unit = at_val.units if isinstance(at_val, pint.Quantity) else None
                at_mag = at_val.magnitude if isinstance(at_val, pint.Quantity) else at_val
                is_vec_at = isinstance(at_mag, np.ndarray)
                if is_vec_at:
                    x0: Any = np.asarray(at_mag, dtype=complex if np.iscomplexobj(at_mag) else float)
                elif isinstance(at_mag, (complex, np.complexfloating)) and abs(float(at_mag.imag)) > 1e-13 * max(1e-30, abs(float(at_mag.real))):
                    x0 = complex(at_mag)
                else:
                    x0 = float(at_mag.real if isinstance(at_mag, (complex, np.complexfloating)) else at_mag)
                dv_d = defined_vars | {var_name}

                def _coerce_diff_out(res_v: Any) -> Any:
                    if isinstance(res_v, pint.Quantity):
                        return simplify_quantity(_snap_zero_imag(res_v))
                    if is_vec_at:
                        arr_v = np.asarray(res_v)
                        if np.iscomplexobj(arr_v) and np.all(np.abs(arr_v.imag) <= 1e-12 * np.maximum(1e-30, np.abs(arr_v.real))):
                            return arr_v.real.astype(float)
                        return arr_v
                    snapped = _snap_zero_imag(res_v)
                    return snapped if isinstance(snapped, complex) else float(snapped)

                def _eval_d(x_arg: Any) -> Any:
                    le_k = dict(env)
                    le_k[var_name] = ureg.Quantity(x_arg, x_unit) if x_unit is not None else x_arg
                    return _eval_parsed_ast(body_tree, le_k, dv_d) if use_fast_diff else _eval_ast_expr(body_src, le_k, dv_d)

                if order == 2:
                    h = np.maximum(2e-3, np.abs(x0) * 2e-3) if is_vec_at else max(2e-3, abs(x0) * 2e-3)
                    yp2 = _eval_d(x0 + 2 * h)
                    yp1 = _eval_d(x0 + h)
                    y0 = _eval_d(x0)
                    ym1 = _eval_d(x0 - h)
                    ym2 = _eval_d(x0 - 2 * h)
                    denom = ureg.Quantity(12.0 * h * h, x_unit ** 2) if x_unit is not None else (12.0 * h * h)
                    res = (-yp2 + 16.0 * yp1 - 30.0 * y0 + 16.0 * ym1 - ym2) / denom
                    return _coerce_diff_out(res)
                if order >= 3:
                    h = (np.maximum(1.0, np.abs(x0)) if is_vec_at else max(1.0, abs(x0))) * (2.22e-16 ** (1.0 / (order + 2)))
                    acc: Any = None
                    for k_i in range(order + 1):
                        coeff = ((-1) ** k_i) * math.comb(order, k_i)
                        dx = (0.5 * order - k_i) * h
                        yk = _eval_d(x0 + dx)
                        term = coeff * yk
                        acc = term if acc is None else (acc + term)
                    denom = ureg.Quantity(h ** order, x_unit ** order) if x_unit is not None else (h ** order)
                    res = acc / denom
                    return _coerce_diff_out(res)
                def _is_complex_num(v_chk: Any) -> bool:
                    raw_c = v_chk.magnitude if isinstance(v_chk, pint.Quantity) else v_chk
                    if isinstance(raw_c, np.ndarray):
                        return bool(np.iscomplexobj(raw_c) and np.max(np.abs(raw_c.imag)) > 1e-12)
                    return isinstance(raw_c, (complex, np.complexfloating)) and abs(float(raw_c.imag)) > 1e-12

                # 4-point O(h^4) central difference with one-sided domain-boundary fallback
                h = np.maximum(2e-3, np.abs(x0) * 2e-3) if is_vec_at else max(2e-3, abs(x0) * 2e-3)
                yp2 = _eval_d(x0 + 2 * h)
                yp1 = _eval_d(x0 + h)
                ym1 = _eval_d(x0 - h)
                ym2 = _eval_d(x0 - 2 * h)
                if not is_vec_at and (_is_complex_num(yp2) or _is_complex_num(yp1)) and not (_is_complex_num(ym1) or _is_complex_num(ym2)):
                    y0 = _eval_d(x0)
                    denom = ureg.Quantity(2.0 * h, x_unit) if x_unit is not None else (2.0 * h)
                    res = (3.0 * y0 - 4.0 * ym1 + ym2) / denom
                elif not is_vec_at and (_is_complex_num(ym2) or _is_complex_num(ym1)) and not (_is_complex_num(yp1) or _is_complex_num(yp2)):
                    y0 = _eval_d(x0)
                    denom = ureg.Quantity(2.0 * h, x_unit) if x_unit is not None else (2.0 * h)
                    res = (-3.0 * y0 + 4.0 * yp1 - yp2) / denom
                else:
                    denom = ureg.Quantity(12.0 * h, x_unit) if x_unit is not None else (12.0 * h)
                    res = (-yp2 + 8.0 * yp1 - 8.0 * ym1 + ym2) / denom
                return _coerce_diff_out(res)
            else:
                from openmath.engine.symbolic_advanced import safe_sympify as _safe_sympify

                sym_x = sp.Symbol(var_name)
                sym_expr = _safe_sympify(body_src)
                return sp.diff(sym_expr, sym_x)

        if (
            fname == "root"
            and len(tree.body.args) in (2, 4)
            and isinstance(tree.body.args[1], ast.Name)
            and not (
                len(tree.body.args) == 2
                and isinstance(tree.body.args[0], ast.Name)
                and callable(env.get(tree.body.args[0].id))
            )
        ):
            from scipy import optimize as sp_opt

            from openmath.engine.highprec import make_1d_mp_evaluator

            expr_node = tree.body.args[0]
            var_name = canonicalize_identifier(ast.unparse(tree.body.args[1]).strip())
            expr_tree = ast.Expression(body=expr_node)
            ast.fix_missing_locations(expr_tree)
            expr_src = ast.unparse(expr_node)
            dv_r = defined_vars | {var_name}
            use_fast_r = not any(k in expr_src for k in ("summation(", "mproduct(", "integrate(", "diff(", "root("))

            if len(tree.body.args) == 4:
                a_val = _eval_ast_expr(ast.unparse(tree.body.args[2]), env, defined_vars)
                b_val = _eval_ast_expr(ast.unparse(tree.body.args[3]), env, defined_vars)
                x_unit = a_val.units if isinstance(a_val, pint.Quantity) else (b_val.units if isinstance(b_val, pint.Quantity) else None)
                a_num = float(a_val.to(x_unit).magnitude) if (x_unit is not None and isinstance(a_val, pint.Quantity)) else float(a_val)
                b_num = float(b_val.to(x_unit).magnitude) if (x_unit is not None and isinstance(b_val, pint.Quantity)) else float(b_val)
                le_r = dict(env)
                le_r["_om_in_root"] = True
                root_dl = get_active_deadline()

                hp_built_4 = make_1d_mp_evaluator(expr_src, var_name, env, var_unit=x_unit)
                hp_fn_4 = hp_built_4[1] if hp_built_4 is not None else None
                hp_dps_4 = hp_built_4[2] if hp_built_4 is not None else 64
                fast_red_4 = None
                if hp_built_4 is not None:
                    try:
                        from openmath.engine.solver import _SAFE_LAMBDIFY_MODULES

                        sym_x4 = sp.Symbol(var_name, real=True)
                        fast_red_4 = sp.lambdify(sym_x4, hp_built_4[0], modules=_SAFE_LAMBDIFY_MODULES)
                    except Exception:
                        fast_red_4 = None

                def _eval_raw_root4(xv: float) -> Any:
                    if root_dl is not None and time.monotonic() > root_dl:
                        raise RuntimeError("root() exceeded worksheet time budget")
                    le_r[var_name] = ureg.Quantity(xv, x_unit) if x_unit is not None else xv
                    yv = _eval_parsed_ast(expr_tree, le_r, dv_r) if use_fast_r else _eval_ast_expr(expr_src, le_r, dv_r)
                    if isinstance(yv, pint.Quantity):
                        yv = yv.magnitude
                    if isinstance(yv, np.ndarray) and yv.size == 1:
                        yv = yv.item()
                    return yv

                def _f_root(xv: float) -> float:
                    if root_dl is not None and time.monotonic() > root_dl:
                        raise RuntimeError("root() exceeded worksheet time budget")
                    if fast_red_4 is not None:
                        try:
                            vr = float(fast_red_4(float(xv)))
                            if math.isfinite(vr):
                                return vr
                        except Exception:
                            pass
                    yv = _eval_raw_root4(xv)
                    if isinstance(yv, (complex, np.complexfloating)):
                        if float(yv.imag) != 0.0:
                            raise ValueError(f"Complex value ({yv}) encountered in real root()")
                        yv = float(yv.real)
                    return float(yv)

                def _verify_root_ev(f_cb, r_cand: float, brk: tuple[float, float] | None = None) -> bool:
                    if not math.isfinite(r_cand):
                        return False
                    # ALWAYS verify original UN-CANCELLED expression at candidate root (domain + realness check!)
                    try:
                        yv_orig = _eval_raw_root4(r_cand)
                    except Exception:
                        return False
                    if isinstance(yv_orig, (complex, np.complexfloating)):
                        if float(yv_orig.imag) != 0.0:
                            return False
                        yv_f = float(yv_orig.real)
                    else:
                        try:
                            yv_f = float(yv_orig)
                        except Exception:
                            return False
                    if not math.isfinite(yv_f):
                        return False
                    return verify_real_root_1d(
                        lambda xv: float(f_cb(xv)),
                        r_cand,
                        bracket=brk,
                        hp_fn=hp_fn_4,
                        hp_dps=hp_dps_4,
                    )

                tok_rl = _IN_ROOT_OR_LOOP.set(True)
                try:
                    fa, fb = _f_root(a_num), _f_root(b_num)
                    if fa == 0.0 and _verify_root_ev(_f_root, a_num, brk=(a_num, b_num)):
                        r_sol = a_num
                    elif fb == 0.0 and _verify_root_ev(_f_root, b_num, brk=(a_num, b_num)):
                        r_sol = b_num
                    elif fa * fb < 0.0:
                        r_sol = float(sp_opt.brentq(_f_root, a_num, b_num, xtol=1e-12, rtol=1e-12, maxiter=200))
                    else:
                        res_opt = sp_opt.minimize_scalar(lambda xv: abs(_f_root(xv)), bounds=(min(a_num, b_num), max(a_num, b_num)), method="bounded")
                        r_sol = float(res_opt.x)
                    root_ok = _verify_root_ev(_f_root, r_sol, brk=(a_num, b_num))
                    try:
                        yv_r4 = _eval_raw_root4(r_sol)
                        f_res = abs(complex(yv_r4)) if math.isfinite(r_sol) else float("inf")
                    except Exception:
                        f_res = float("inf")
                        root_ok = False
                finally:
                    _IN_ROOT_OR_LOOP.reset(tok_rl)
                if not root_ok:
                    raise ValueError(
                        f"root() found no real root in [{a_num:g}, {b_num:g}] (residual={f_res:.3g})"
                    )
                return ureg.Quantity(r_sol, x_unit) if x_unit is not None else r_sol

            # 2-argument Mathcad root(expr, var) using current env[var] as initial guess
            if var_name not in env:
                raise NameError(f"Initial guess variable '{var_name}' is not defined for root({expr_src}, {var_name})")
            x0_raw = env[var_name]
            x_unit = x0_raw.units if isinstance(x0_raw, pint.Quantity) else None
            x0_num = float(x0_raw.magnitude) if isinstance(x0_raw, pint.Quantity) else float(x0_raw)
            le_r = dict(env)
            le_r["_om_in_root"] = True

            hp_built_2 = make_1d_mp_evaluator(expr_src, var_name, env, var_unit=x_unit)
            hp_fn_2 = hp_built_2[1] if hp_built_2 is not None else None
            hp_dps_2 = hp_built_2[2] if hp_built_2 is not None else 64
            fast_red_2 = None
            if hp_built_2 is not None:
                try:
                    from openmath.engine.solver import _SAFE_LAMBDIFY_MODULES

                    sym_x2 = sp.Symbol(var_name, real=True)
                    fast_red_2 = sp.lambdify(sym_x2, hp_built_2[0], modules=_SAFE_LAMBDIFY_MODULES)
                except Exception:
                    fast_red_2 = None

            def _eval_raw_root2(xv_s: float) -> Any:
                le_r[var_name] = ureg.Quantity(xv_s, x_unit) if x_unit is not None else xv_s
                yv = _eval_parsed_ast(expr_tree, le_r, dv_r) if use_fast_r else _eval_ast_expr(expr_src, le_r, dv_r)
                if isinstance(yv, pint.Quantity):
                    yv = yv.magnitude
                if isinstance(yv, np.ndarray) and yv.size == 1:
                    yv = yv.item()
                return yv

            def _f_root2(xv: Any) -> float:
                xv_s = float(np.asarray(xv, dtype=float).ravel()[0])
                if fast_red_2 is not None:
                    try:
                        vr = float(fast_red_2(xv_s))
                        if math.isfinite(vr):
                            return vr
                    except Exception:
                        pass
                yv = _eval_raw_root2(xv_s)
                if isinstance(yv, (complex, np.complexfloating)):
                    if float(yv.imag) != 0.0:
                        return float(math.copysign(math.hypot(float(yv.real), float(yv.imag)), float(yv.real) or 1.0))
                    yv = float(yv.real)
                return float(yv)

            def _verify_root2_ev(r_cand: float) -> bool:
                if not math.isfinite(r_cand):
                    return False
                try:
                    yv_c = _eval_raw_root2(r_cand)
                except Exception:
                    return False
                if isinstance(yv_c, (complex, np.complexfloating)):
                    if float(yv_c.imag) != 0.0:
                        return False
                    yv_cf = float(yv_c.real)
                else:
                    try:
                        yv_cf = float(yv_c)
                    except Exception:
                        return False
                if not math.isfinite(yv_cf):
                    return False
                return verify_real_root_1d(
                    lambda xv: float(_f_root2(xv)),
                    r_cand,
                    hp_fn=hp_fn_2,
                    hp_dps=hp_dps_2,
                )

            tok_rl2 = _IN_ROOT_OR_LOOP.set(True)
            try:
                r_arr = sp_opt.fsolve(_f_root2, x0_num, full_output=False)
                r_sol = float(np.asarray(r_arr, dtype=float).ravel()[0])
                yv_fin = _eval_raw_root2(r_sol)
                if isinstance(yv_fin, (complex, np.complexfloating)):
                    if float(yv_fin.imag) != 0.0:
                        raise ValueError(f"Complex value ({yv_fin}) at candidate root in real root()")
                    f_res = abs(float(yv_fin.real))
                else:
                    f_res = abs(float(yv_fin))
                root2_ok = _verify_root2_ev(r_sol)
            finally:
                _IN_ROOT_OR_LOOP.reset(tok_rl2)
            if not root2_ok:
                raise ValueError(f"root() did not converge to a real root (residual={f_res:.3g})")
            return ureg.Quantity(r_sol, x_unit) if x_unit is not None else r_sol

        if fname in ("summation", "mproduct") and len(tree.body.args) in (2, 4):
            is_prod = fname == "mproduct"
            body_node = tree.body.args[0]
            var_name = ast.unparse(tree.body.args[1]).strip()
            body_tree = ast.Expression(body=body_node)
            ast.fix_missing_locations(body_tree)
            if len(tree.body.args) == 2:
                # Range-variable summation/product: iterate over already-defined range vector `var_name`
                seq = env.get(var_name)
                if seq is None:
                    raise NameError(f"Range variable '{var_name}' is not defined")
                it_vals = seq.magnitude if isinstance(seq, pint.Quantity) else seq
                acc = None
                le = dict(env)
                dv = defined_vars | {var_name}
                t0_sum = time.monotonic()
                for s_i, idx in enumerate(it_vals):
                    if (s_i & 63) == 0 and (time.monotonic() - t0_sum) > 4.0:
                        raise RuntimeError(f"{fname} exceeded 4.0s time budget")
                    le[var_name] = int(round(float(idx))) if float(idx).is_integer() else float(idx)
                    term = _eval_parsed_ast(body_tree, le, dv)
                    if acc is None:
                        acc = term
                    else:
                        acc = _mc_product_step(acc, term, bool(env.get("__vectorize_mode__") or _VECTORIZE_MODE.get())) if is_prod else (acc + term)
                return acc if acc is not None else (1.0 if is_prod else 0.0)
            start_f = float(_strip_if_dimensionless(_eval_ast_expr(ast.unparse(tree.body.args[2]), env, defined_vars)))
            end_f = float(_strip_if_dimensionless(_eval_ast_expr(ast.unparse(tree.body.args[3]), env, defined_vars)))
            if not math.isfinite(start_f) or not math.isfinite(end_f):
                from openmath.engine.symbolic_advanced import safe_sympify as _safe_sympify

                sym_k = sp.Symbol(var_name, integer=True)
                sym_locals: dict[str, Any] = {
                    var_name: sym_k,
                    "pi": sp.pi,
                    "π": sp.pi,
                    "e": sp.E,
                    "e_const": sp.E,
                    "inf": sp.oo,
                    "ln": sp.log,
                    "log": lambda v: sp.log(v, 10),
                    "sin": sp.sin,
                    "cos": sp.cos,
                    "tan": sp.tan,
                    "exp": sp.exp,
                    "sqrt": sp.sqrt,
                    "abs": sp.Abs,
                }
                for ek, ev_val in env.items():
                    if ek == var_name or ek.startswith("_") or ek in ("pi", "π", "e_const", "inf"):
                        continue
                    if isinstance(ev_val, (int, float, complex)) and not isinstance(ev_val, bool):
                        sym_locals[ek] = sp.Float(ev_val) if isinstance(ev_val, float) else sp.sympify(ev_val)
                lo_sp = sp.oo if start_f == float("inf") else (-sp.oo if start_f == float("-inf") else sp.Integer(int(round(start_f))))
                hi_sp = sp.oo if end_f == float("inf") else (-sp.oo if end_f == float("-inf") else sp.Integer(int(round(end_f))))
                try:
                    body_sp = _safe_sympify(ast.unparse(body_node), locals_map=sym_locals)
                    sym_out = sp.product(body_sp, (sym_k, lo_sp, hi_sp)) if is_prod else sp.summation(body_sp, (sym_k, lo_sp, hi_sp))
                    if not isinstance(sym_out, (sp.Sum, sp.Product)):
                        num_out = complex(sym_out.evalf(20))
                        if math.isfinite(num_out.real) and math.isfinite(num_out.imag):
                            return _snap_zero_imag(num_out)
                except Exception:
                    pass
                # Convergent numerical tail fallback for finite lower bound -> +inf
                if math.isfinite(start_f) and end_f == float("inf"):
                    s0 = int(round(start_f))
                    acc_inf: Any = None
                    le_inf = dict(env)
                    dv_inf = defined_vars | {var_name}
                    t0_inf = time.monotonic()
                    stable = 0
                    for step_i in range(2500):
                        if (step_i & 63) == 0 and (time.monotonic() - t0_inf) > 2.0:
                            break
                        le_inf[var_name] = s0 + step_i
                        term = _eval_parsed_ast(body_tree, le_inf, dv_inf)
                        prev_acc = acc_inf
                        if acc_inf is None:
                            acc_inf = term
                        else:
                            acc_inf = _mc_product_step(acc_inf, term, bool(env.get("__vectorize_mode__") or _VECTORIZE_MODE.get())) if is_prod else (acc_inf + term)
                        if prev_acc is not None and isinstance(acc_inf, (int, float, complex)) and isinstance(prev_acc, (int, float, complex)):
                            if abs(acc_inf - prev_acc) <= 1e-13 * max(1.0, abs(acc_inf)):
                                stable += 1
                                if stable >= 8:
                                    break
                            else:
                                stable = 0
                    if acc_inf is not None:
                        return _snap_zero_imag(acc_inf)
                raise ValueError(f"{fname} with infinite bounds did not converge")
            start = int(round(start_f))
            end = int(round(end_f))
            if end - start > 25_000:
                raise RuntimeError(f"{fname} range too large ({end - start + 1} iterations)")
            acc = None
            le = dict(env)
            dv = defined_vars | {var_name}
            t0_sum = time.monotonic()
            for s_i, idx in enumerate(range(start, end + 1)):
                if (s_i & 63) == 0 and (time.monotonic() - t0_sum) > 4.0:
                    raise RuntimeError(f"{fname} exceeded 4.0s time budget")
                le[var_name] = idx
                term = _eval_parsed_ast(body_tree, le, dv)
                if acc is None:
                    acc = term
                else:
                    acc = _mc_product_step(acc, term, bool(env.get("__vectorize_mode__") or _VECTORIZE_MODE.get())) if is_prod else (acc + term)
            return acc if acc is not None else (1.0 if is_prod else 0.0)

        if fname == "limit" and len(tree.body.args) in (3, 4):
            from openmath.engine.symbolic_advanced import safe_sympify as _safe_sympify

            body_node = tree.body.args[0]
            var_name = ast.unparse(tree.body.args[1]).strip()
            pt_val = _strip_if_dimensionless(_eval_ast_expr(ast.unparse(tree.body.args[2]), env, defined_vars))
            pt_f = float(pt_val.real if isinstance(pt_val, (complex, np.complexfloating)) else pt_val)
            dir_s = "+-"
            if len(tree.body.args) == 4:
                raw_dir = ast.unparse(tree.body.args[3]).strip().strip("\"'").lower()
                if raw_dir in ("+", "right", "above", "plus", "1"):
                    dir_s = "+"
                elif raw_dir in ("-", "left", "below", "minus", "-1"):
                    dir_s = "-"
            sym_v = sp.Symbol(var_name, real=True)
            sym_locals_lim: dict[str, Any] = {
                var_name: sym_v,
                "pi": sp.pi,
                "π": sp.pi,
                "e": sp.E,
                "e_const": sp.E,
                "inf": sp.oo,
                "ln": sp.log,
                "log": lambda v: sp.log(v, 10),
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
                "sqrt": sp.sqrt,
                "abs": sp.Abs,
            }
            for ek, ev_val in env.items():
                if ek == var_name or ek.startswith("_") or ek in ("pi", "π", "e_const", "inf"):
                    continue
                if isinstance(ev_val, (int, float, complex)) and not isinstance(ev_val, bool):
                    sym_locals_lim[ek] = sp.Float(ev_val) if isinstance(ev_val, float) else sp.sympify(ev_val)
            pt_sp = sp.oo if pt_f == float("inf") else (-sp.oo if pt_f == float("-inf") else (sp.E if abs(pt_f - math.e) < 1e-12 else sp.nsimplify(pt_f, tolerance=1e-12, rational=False)))
            try:
                body_sp = _safe_sympify(ast.unparse(body_node), locals_map=sym_locals_lim)
                lim_sp = sp.limit(body_sp, sym_v, pt_sp, dir=dir_s if dir_s in ("+", "-") else "+")
                if dir_s == "+-" and math.isfinite(pt_f):
                    try:
                        lim_l = sp.limit(body_sp, sym_v, pt_sp, dir="-")
                        if lim_l == lim_sp:
                            lim_sp = lim_sp
                    except Exception:
                        pass
                if lim_sp == sp.oo:
                    return float("inf")
                if lim_sp == -sp.oo:
                    return float("-inf")
                num_lim = complex(lim_sp.evalf(20))
                if math.isfinite(num_lim.real) and math.isfinite(num_lim.imag):
                    return _snap_zero_imag(num_lim)
            except Exception:
                pass
            # Numerical probe fallback near limit point
            body_tree_lim = ast.Expression(body=body_node)
            ast.fix_missing_locations(body_tree_lim)
            le_lim = dict(env)
            dv_lim = defined_vars | {var_name}
            probe_x = 1e6 if pt_f == float("inf") else (-1e6 if pt_f == float("-inf") else (pt_f - 1e-7 if dir_s == "-" else pt_f + 1e-7))
            le_lim[var_name] = probe_x
            return _snap_zero_imag(_eval_parsed_ast(body_tree_lim, le_lim, dv_lim))

    return None


_MAX_RANGE_ASSIGN_INDEX = 2_000_000
_MAX_MATRIX_ASSIGN_CELLS = 4_000_000
_FORBIDDEN_SOLVE_IDENTS = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "input",
        "__import__",
        "globals",
        "locals",
        "vars",
        "dir",
        "getattr",
        "setattr",
        "delattr",
        "breakpoint",
        "memoryview",
    }
)


def _validate_published_ident(raw_name: str) -> str:
    """Normalize and validate an identifier before binding into worksheet `env`."""
    nm = canonicalize_identifier(raw_name or "")
    if not nm:
        return ""
    if nm.startswith("__") or nm.startswith("_om_") or nm in _FORBIDDEN_SOLVE_IDENTS:
        raise SecurityError(f"Disallowed target identifier: '{nm}'")
    if not nm.isidentifier():
        raise ValueError(f"Invalid target identifier: '{nm}'")
    return nm

_RNG_CALL_RE = re.compile(
    r"\b(?:rnd|runif|rnorm|rpois|rexp|rbeta|rbinom|rgamma|rchisq|rF|rgeom|rlnorm|rlogis|rnbinom|rhypergeom|rcauchy|rweibull|rt)\s*\("
)


def _safe_fast_pow(a: float, b: float) -> Any:
    if (
        isinstance(a, int)
        and not isinstance(a, bool)
        and isinstance(b, int)
        and not isinstance(b, bool)
        and 0 <= b <= 1024
    ):
        # Preserve exact arbitrary-precision integer arithmetic (`(9^17 + 1) - 9^17 == 1`)
        # matching direct AST evaluation instead of silently rounding through float64.
        return a ** b
    af = float(a)
    bf = float(b)
    if af < 0.0 and not bf.is_integer():
        raise ValueError("Fractional power of negative base falls back to Mathcad path")
    if abs(bf) > 1024.0 and abs(af) not in (0.0, 1.0):
        if (abs(af) > 1.0 and bf > 1024.0) or (0.0 < abs(af) < 1.0 and bf < -1024.0):
            raise OverflowError("Exponent limit exceeded in fast scalar path")
    try:
        res = af ** bf
    except OverflowError:
        if (abs(af) > 1.0 and bf < 0.0) or (0.0 < abs(af) < 1.0 and bf > 0.0):
            return 0.0
        return math.inf if (af > 0.0 or (bf.is_integer() and int(bf) % 2 == 0)) else -math.inf
    if isinstance(res, complex):
        raise ValueError("Complex result in fast scalar path")
    return float(res)


def _check_mathcad_index(raw_val: Any, orig: int) -> int:
    """Convert a Mathcad subscript index to 0-based Python index, rejecting non-integers and indices < ORIGIN."""
    fv = float(raw_val)
    if not math.isfinite(fv) or abs(fv - round(fv)) > 1e-9:
        raise IndexError(f"Array index {fv:g} must be an integer (ORIGIN={orig}).")
    raw_i = int(round(fv))
    idx = raw_i - orig
    if idx < 0:
        raise IndexError(f"Array index {raw_i} is below ORIGIN ({orig}).")
    return idx


def _fast_1d_idx(v: float, orig: int) -> int:
    return _check_mathcad_index(v, orig)


def _is_offset_unit(q: pint.Quantity) -> bool:
    """Return True if a Pint Quantity uses an affine/offset unit (e.g. degC / degF)."""
    ureg = get_ureg()
    try:
        for u_name in q.units._units:
            u_def = ureg._units.get(u_name)
            if u_def is not None and not u_def.is_multiplicative:
                return True
    except Exception:
        pass
    u_str = str(q.units)
    return any(tok in u_str for tok in ("degree_Celsius", "degree_Fahrenheit", "degC", "degF"))


def _is_negligible_complex_array(arr: np.ndarray) -> bool:
    """Return True ONLY when every imaginary entry is identically zero (never erase significant imag)."""
    if not np.all(np.isfinite(arr)):
        return False
    return bool(np.all(np.imag(arr) == 0.0))


def _complex_ndarray_to_nested(arr: np.ndarray) -> Any:
    """Convert a complex ndarray to nested Python lists preserving full precision and ND shape."""
    if arr.ndim == 0:
        z = complex(arr.item())
        return {"real": float(z.real), "imag": float(z.imag)}
    return [_complex_ndarray_to_nested(sub) for sub in arr]


_FAST_MATH_FUNCS: dict[str, Any] = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "sinh": _safe_real_sinh,
    "cosh": _safe_real_cosh,
    "tanh": math.tanh,
    "exp": _safe_real_exp,
    "ln": math.log,
    "log": math.log10,
    "log10": math.log10,
    "sqrt": math.sqrt,
    "abs": lambda x: float(abs(x)),
    "floor": lambda x: float(math.floor(x)),
    "ceil": lambda x: float(math.ceil(x)),
}


def _try_compile_scalar_fn(
    tree: ast.Expression | None,
    pnames: list[str],
    base_env: dict[str, Any],
    user_vars: set[str] | None = None,
) -> Callable[..., float] | None:
    """Compile a pure scalar Mathcad user function into a fast Python callable."""
    if tree is None:
        return None
    if any(not p.isidentifier() or p.startswith("_") or keyword.iskeyword(p) for p in pnames):
        return None
    param_set = set(pnames)
    ns: dict[str, Any] = {"__builtins__": {}}
    valid = True
    max_sub_depth = 0

    def _check(n: ast.AST) -> None:
        nonlocal valid, max_sub_depth
        if not valid:
            return
        if isinstance(n, ast.Expression):
            _check(n.body)
        elif isinstance(n, ast.Constant):
            if not isinstance(n.value, (int, float)) or isinstance(n.value, bool):
                valid = False
        elif isinstance(n, ast.Name):
            nid = n.id
            if nid.startswith("_") or keyword.iskeyword(nid):
                valid = False
                return
            if nid in param_set:
                return
            if nid in base_env:
                v = base_env[nid]
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    ns[nid] = v
                    return
                valid = False
                return
            if nid == "pi" or nid == "π":
                ns[nid] = math.pi
                return
            if nid == "e":
                ns[nid] = math.e
                return
            valid = False
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            _check(n.operand)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            _check(n.left)
            _check(n.right)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            fid = n.func.id
            if fid.startswith("_") or keyword.iskeyword(fid) or fid in param_set:
                valid = False
                return
            is_user_overridden = (user_vars is not None and fid in user_vars) or (
                fid in base_env and hasattr(base_env[fid], "_om_fn_meta")
            )
            if is_user_overridden:
                sub_fn = getattr(base_env.get(fid), "_om_fast_scalar_fn", None)
                sub_d = int(getattr(sub_fn, "_om_fast_depth", 1)) if sub_fn is not None else 99
                if sub_fn is not None and sub_d <= 6:
                    ns[fid] = sub_fn
                    if sub_d > max_sub_depth:
                        max_sub_depth = sub_d
                else:
                    valid = False
                    return
            elif fid in _FAST_MATH_FUNCS and len(n.args) == 1:
                ns[fid] = _FAST_MATH_FUNCS[fid]
            elif fid in base_env and getattr(base_env[fid], "_om_fast_scalar_fn", None) is not None:
                sub_fn = base_env[fid]._om_fast_scalar_fn
                sub_d = int(getattr(sub_fn, "_om_fast_depth", 1))
                if sub_d <= 6:
                    ns[fid] = sub_fn
                    if sub_d > max_sub_depth:
                        max_sub_depth = sub_d
                else:
                    valid = False
                    return
            else:
                valid = False
                return
            for a in n.args:
                _check(a)
        else:
            valid = False

    _check(tree)
    if not valid:
        return None
    try:
        class _SafePowT(ast.NodeTransformer):
            def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
                if isinstance(node.op, ast.Pow):
                    orig_right = node.right
                    left_t = self.visit(node.left)
                    if (
                        isinstance(orig_right, ast.Constant)
                        and isinstance(orig_right.value, int)
                        and not isinstance(orig_right.value, bool)
                        and 0 <= orig_right.value <= 16
                    ):
                        return ast.BinOp(left=left_t, op=ast.Pow(), right=ast.Constant(value=int(orig_right.value)))
                    right_t = self.visit(orig_right)
                    return ast.Call(
                        func=ast.Name(id="__spow__", ctx=ast.Load()),
                        args=[left_t, right_t],
                        keywords=[],
                    )
                return self.generic_visit(node)  # type: ignore[return-value]

        ns["__spow__"] = _safe_fast_pow
        safe_body = _SafePowT().visit(ast.parse(ast.unparse(tree.body), mode="eval"))
        src = f"lambda {', '.join(pnames)}: {ast.unparse(safe_body.body)}"
        fn = eval(compile(src, "<om_fast_scalar>", "eval"), ns, {})
        if callable(fn):
            fn._om_fast_depth = max_sub_depth + 1  # type: ignore[attr-defined]
            return fn
        return None
    except Exception:
        return None


def _try_compile_1d_range_loop(
    idx_tree: ast.Expression,
    rhs_tree: ast.Expression,
    ivar: str,
    arr_name: str,
    orig: int,
    le: dict[str, Any],
    arr_was_callable: bool,
    user_vars: set[str] | None = None,
) -> tuple[Callable[[int], int], Callable[[int, list[Any]], float]] | None:
    """Compile a pure scalar 1D range assignment body for fast recurrence loops (e.g. RK4)."""
    if (
        arr_was_callable
        or not ivar.isidentifier()
        or not arr_name.isidentifier()
        or ivar.startswith("_")
        or arr_name.startswith("_")
        or keyword.iskeyword(ivar)
        or keyword.iskeyword(arr_name)
    ):
        return None
    ns: dict[str, Any] = {"__builtins__": {}}
    valid = True

    def _is_clean_1d_num(obj: Any) -> bool:
        if isinstance(obj, np.ndarray) and obj.ndim == 1 and np.issubdtype(obj.dtype, np.number) and not np.iscomplexobj(obj):
            return True
        if isinstance(obj, np.ndarray) and obj.ndim == 2 and (obj.shape[0] == 1 or obj.shape[1] == 1) and np.issubdtype(obj.dtype, np.number) and not np.iscomplexobj(obj):
            return True
        return False

    def _check(n: ast.AST, is_idx: bool) -> None:
        nonlocal valid
        if not valid:
            return
        if isinstance(n, ast.Expression):
            _check(n.body, is_idx)
        elif isinstance(n, ast.Constant):
            if not isinstance(n.value, (int, float)) or isinstance(n.value, bool):
                valid = False
        elif isinstance(n, ast.Name):
            nid = n.id
            if nid.startswith("_") or keyword.iskeyword(nid):
                valid = False
                return
            if nid == ivar or (not is_idx and nid == arr_name):
                return
            if nid in le:
                v = le[nid]
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    ns[nid] = v
                    return
                if _is_clean_1d_num(v):
                    ns[nid] = v.ravel()
                    return
                valid = False
                return
            if nid in ("pi", "π"):
                ns[nid] = math.pi
                return
            if nid == "e":
                ns[nid] = math.e
                return
            valid = False
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            _check(n.operand, is_idx)
        elif isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            _check(n.left, is_idx)
            _check(n.right, is_idx)
        elif (
            not is_idx
            and isinstance(n, ast.Subscript)
            and isinstance(n.value, ast.Name)
            and (n.value.id == arr_name or (n.value.id in le and _is_clean_1d_num(le[n.value.id])))
            and not isinstance(n.slice, ast.Tuple)
        ):
            if n.value.id != arr_name:
                ns[n.value.id] = le[n.value.id].ravel()
            _check(n.slice, False)
        elif not is_idx and isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and not n.keywords:
            fid = n.func.id
            if fid.startswith("_") or keyword.iskeyword(fid) or fid in (ivar, arr_name):
                valid = False
                return
            is_user_overridden = (user_vars is not None and fid in user_vars) or (
                fid in le and hasattr(le[fid], "_om_fn_meta")
            )
            if is_user_overridden:
                sub_fn = getattr(le.get(fid), "_om_fast_scalar_fn", None)
                if sub_fn is not None and int(getattr(sub_fn, "_om_fast_depth", 1)) <= 6:
                    ns[fid] = sub_fn
                else:
                    valid = False
                    return
            elif fid in _FAST_MATH_FUNCS and len(n.args) == 1:
                ns[fid] = _FAST_MATH_FUNCS[fid]
            elif fid in le and getattr(le[fid], "_om_fast_scalar_fn", None) is not None:
                sub_fn = le[fid]._om_fast_scalar_fn
                if int(getattr(sub_fn, "_om_fast_depth", 1)) <= 6:
                    ns[fid] = sub_fn
                else:
                    valid = False
                    return
            else:
                valid = False
                return
            for a in n.args:
                _check(a, False)
        else:
            valid = False

    _check(idx_tree, True)
    _check(rhs_tree, False)
    if not valid:
        return None

    class _ShiftSub(ast.NodeTransformer):
        def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
            val_node = self.visit(node.value)
            slice_node = self.visit(node.slice)
            return ast.Subscript(
                value=val_node,
                slice=ast.Call(
                    func=ast.Name(id="__sidx__", ctx=ast.Load()),
                    args=[slice_node, ast.Constant(value=orig)],
                    keywords=[],
                ),
                ctx=node.ctx,
            )

        def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
            if isinstance(node.op, ast.Pow):
                orig_right = node.right
                left_t = self.visit(node.left)
                if (
                    isinstance(orig_right, ast.Constant)
                    and isinstance(orig_right.value, int)
                    and not isinstance(orig_right.value, bool)
                    and 0 <= orig_right.value <= 16
                ):
                    return ast.BinOp(left=left_t, op=ast.Pow(), right=ast.Constant(value=int(orig_right.value)))
                right_t = self.visit(orig_right)
                return ast.Call(
                    func=ast.Name(id="__spow__", ctx=ast.Load()),
                    args=[left_t, right_t],
                    keywords=[],
                )
            return self.generic_visit(node)  # type: ignore[return-value]

    try:
        ns["__sidx__"] = _fast_1d_idx
        ns["__spow__"] = _safe_fast_pow
        rhs_shifted = _ShiftSub().visit(ast.parse(ast.unparse(rhs_tree.body), mode="eval"))
        idx_fn = eval(compile(f"lambda {ivar}: __sidx__({ast.unparse(idx_tree.body)}, {orig})", "<om_fast_idx>", "eval"), ns, {})
        rhs_fn = eval(compile(f"lambda {ivar}, {arr_name}: {ast.unparse(rhs_shifted.body)}", "<om_fast_rhs>", "eval"), ns, {})
        return idx_fn, rhs_fn
    except Exception:
        return None


def _eval_ast_expr(expr: str, env: dict[str, Any], defined_vars: set[str]) -> Any:
    """Safely evaluate a preprocessed OpenMath expression with Pint unit resolution."""
    tree = _parse_ast_cached(expr)
    if (
        isinstance(tree.body, ast.Call)
        and isinstance(tree.body.func, ast.Name)
        and tree.body.func.id in _CALCULUS_CALL_NAMES
    ):
        calc_res = _eval_calculus_calls(expr, env, defined_vars, tree=tree)
        if calc_res is not None:
            return calc_res
    return _eval_parsed_ast(tree, env, defined_vars)


def _eval_parsed_ast(tree: ast.Expression, env: dict[str, Any], defined_vars: set[str]) -> Any:
    """Evaluate a pre-parsed AST expression against `env` without re-parsing."""
    ureg = get_ureg()

    def _visit(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _visit(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            name = node.id
            errored_map = env.get("__om_errored_vars__")
            if isinstance(errored_map, dict) and name in errored_map:
                src_rid, src_err = errored_map[name]
                raise RuntimeError(
                    f"Variable '{name}' is invalid due to an earlier error in region '{src_rid}': {src_err}"
                )
            if name in env:
                return env[name]
            # Only allow explicitly known unit symbols as bare identifiers (prevents false matches like nb->nanobarn, Mx->maxwell)
            if name in KNOWN_UNIT_SYMBOLS or name in UNIT_ALIASES or name in UNIT_ALIASES.values():
                return _make_unit_token(name)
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
            def _to_bool_or_arr(v_eval: Any) -> Any:
                raw_v = v_eval.magnitude if isinstance(v_eval, pint.Quantity) else v_eval
                if isinstance(raw_v, np.ndarray):
                    if raw_v.size == 1:
                        return bool(raw_v.ravel()[0])
                    return np.asarray(raw_v, dtype=bool)
                return bool(raw_v)

            if isinstance(node.op, ast.And):
                acc: Any = True
                for v in node.values:
                    cur = _to_bool_or_arr(_visit(v))
                    if isinstance(acc, np.ndarray) or isinstance(cur, np.ndarray):
                        acc = np.logical_and(acc, cur)
                    else:
                        if not cur:
                            return False
                        acc = True
                return acc
            if isinstance(node.op, ast.Or):
                acc_o: Any = False
                for v in node.values:
                    cur = _to_bool_or_arr(_visit(v))
                    if isinstance(acc_o, np.ndarray) or isinstance(cur, np.ndarray):
                        acc_o = np.logical_or(acc_o, cur)
                    else:
                        if cur:
                            return True
                        acc_o = False
                return acc_o
            raise ValueError(f"Unsupported boolean operator: {type(node.op).__name__}")
        if isinstance(node, ast.BinOp):
            # Numerically stable linear solve for `(A)^(-1) * B` (avoids explicit matrix inversion
            # catastrophic cancellation on ill-conditioned Vandermonde / normal-equation matrices).
            _used_inv_solve_branch = False
            if (
                isinstance(node.op, (ast.Mult, ast.MatMult))
                and not (env.get("__vectorize_mode__") or _VECTORIZE_MODE.get())
                and isinstance(node.left, ast.BinOp)
                and isinstance(node.left.op, ast.Pow)
            ):
                _exp_n = node.left.right
                _is_neg_one = (
                    (isinstance(_exp_n, ast.Constant) and not isinstance(_exp_n.value, bool) and _exp_n.value == -1)
                    or (
                        isinstance(_exp_n, ast.UnaryOp)
                        and isinstance(_exp_n.op, ast.USub)
                        and isinstance(_exp_n.operand, ast.Constant)
                        and not isinstance(_exp_n.operand.value, bool)
                        and _exp_n.operand.value == 1
                    )
                )
                if _is_neg_one:
                    _used_inv_solve_branch = True
                    _base_a = _visit(node.left.left)
                    right = _visit(node.right)
                    if isinstance(node.left.left, ast.Name) and node.left.left.id == "sec" and callable(_base_a):
                        _base_a = ureg.Quantity(1.0, "s")
                    elif _base_a is _mc_min:
                        _base_a = ureg.Quantity(1.0, "minute")
                    elif callable(_base_a) and isinstance(node.left.left, ast.Name) and node.left.left.id in KNOWN_UNIT_SYMBOLS:
                        try:
                            _base_a = ureg.Quantity(1.0, parse_unit(node.left.left.id))
                        except Exception:
                            pass
                    if isinstance(node.right, ast.Name) and node.right.id == "sec" and callable(right):
                        right = ureg.Quantity(1.0, "s")
                    elif right is _mc_min:
                        right = ureg.Quantity(1.0, "minute")
                    elif callable(right) and isinstance(node.right, ast.Name) and node.right.id in KNOWN_UNIT_SYMBOLS:
                        try:
                            right = ureg.Quantity(1.0, parse_unit(node.right.id))
                        except Exception:
                            pass
                    _a_is_q = isinstance(_base_a, pint.Quantity)
                    _b_is_q = isinstance(right, pint.Quantity)
                    _a_raw = _base_a.magnitude if _a_is_q else _base_a
                    _b_raw = right.magnitude if _b_is_q else right
                    _is_sq_2d = (
                        isinstance(_a_raw, np.ndarray)
                        and _a_raw.ndim == 2
                        and _a_raw.shape[0] == _a_raw.shape[1] >= 2
                    )
                    if _is_sq_2d and _a_raw.size > _MAX_MATRIX_ASSIGN_CELLS:
                        raise MemoryError(f"Matrix size {_a_raw.shape} exceeds linear solve safety limit")
                    if (
                        _is_sq_2d
                        and (np.issubdtype(_a_raw.dtype, np.number) or _a_raw.dtype == bool)
                        and isinstance(_b_raw, np.ndarray)
                        and _b_raw.ndim in (1, 2)
                        and _b_raw.shape[0] == _a_raw.shape[0]
                        and (np.issubdtype(_b_raw.dtype, np.number) or _b_raw.dtype == bool)
                    ):
                        _dt = complex if (np.iscomplexobj(_a_raw) or np.iscomplexobj(_b_raw)) else float
                        _a_num = np.asarray(_a_raw, dtype=_dt)
                        _b_num = np.asarray(_b_raw, dtype=_dt)
                        if np.all(np.isfinite(_a_num)) and np.all(np.isfinite(_b_num)):
                            if _dt is complex and not np.any(np.imag(_a_num) != 0.0):
                                # Real matrix A with complex RHS B: solve Re and Im independently
                                _a_re = np.real(_a_num).astype(float)
                                _sol_re = np.linalg.solve(_a_re, np.real(_b_num).astype(float))
                                _sol_im = np.linalg.solve(_a_re, np.imag(_b_num).astype(float))
                                _sol = _sol_re + 1j * _sol_im
                            else:
                                _sol = np.linalg.solve(_a_num, _b_num)
                                if np.all(np.isfinite(_sol)):
                                    _res0 = _b_num - _a_num @ _sol
                                    if np.any(_res0 != 0):
                                        try:
                                            _dx = np.linalg.solve(_a_num, _res0)
                                            if np.all(np.isfinite(_dx)):
                                                _sol_ref = _sol + _dx
                                                if float(np.max(np.abs(_b_num - _a_num @ _sol_ref))) < float(np.max(np.abs(_res0))):
                                                    _sol = _sol_ref
                                        except np.linalg.LinAlgError:
                                            pass
                            if np.all(np.isfinite(_sol)):
                                # Never drop significant imaginary components
                                if np.iscomplexobj(_sol) and _is_negligible_complex_array(_sol):
                                    _sol = np.real(_sol)
                                if _a_is_q and _b_is_q:
                                    return _snap_zero_imag(ureg.Quantity(_sol, right.units / _base_a.units))
                                if _a_is_q:
                                    return _snap_zero_imag(ureg.Quantity(_sol, ureg.dimensionless / _base_a.units))
                                if _b_is_q:
                                    return _snap_zero_imag(ureg.Quantity(_sol, right.units))
                                return _snap_zero_imag(_sol)
                        left = _inv_fn(_base_a)
                    elif _is_sq_2d:
                        left = _inv_fn(_base_a)
                    else:
                        left = _snap_zero_imag(_base_a ** (-1))
            if not _used_inv_solve_branch:
                left = _visit(node.left)
                right = _visit(node.right)
            # Recover physical units (e.g. `kg`, `h`, `s`, `m`) when shadowed by a user function in arithmetic
            if callable(left) and isinstance(node.left, ast.Name) and node.left.id in KNOWN_UNIT_SYMBOLS:
                try:
                    left = ureg.Quantity(1.0, parse_unit(node.left.id))
                except Exception:
                    pass
            if callable(right) and isinstance(node.right, ast.Name) and node.right.id in KNOWN_UNIT_SYMBOLS:
                try:
                    right = ureg.Quantity(1.0, parse_unit(node.right.id))
                except Exception:
                    pass
            if isinstance(node.op, (ast.Add, ast.Sub)):
                # Prevent NumPy outer-broadcast `(n,) +/- (n, 1) -> (n, n)`; preserve column vector `(n, 1)`
                l_arr_p = isinstance(left, np.ndarray) or (isinstance(left, pint.Quantity) and isinstance(left.magnitude, np.ndarray))
                r_arr_p = isinstance(right, np.ndarray) or (isinstance(right, pint.Quantity) and isinstance(right.magnitude, np.ndarray))
                if l_arr_p and r_arr_p:
                    la_p = np.asarray(left.magnitude if isinstance(left, pint.Quantity) else left)
                    ra_p = np.asarray(right.magnitude if isinstance(right, pint.Quantity) else right)
                    if la_p.ndim == 1 and ra_p.ndim == 2 and ra_p.shape[1] == 1 and la_p.shape[0] == ra_p.shape[0]:
                        left = ureg.Quantity(la_p.reshape(-1, 1), left.units) if isinstance(left, pint.Quantity) else la_p.reshape(-1, 1)
                    elif ra_p.ndim == 1 and la_p.ndim == 2 and la_p.shape[1] == 1 and ra_p.shape[0] == la_p.shape[0]:
                        right = ureg.Quantity(ra_p.reshape(-1, 1), right.units) if isinstance(right, pint.Quantity) else ra_p.reshape(-1, 1)
                if isinstance(node.op, ast.Add):
                    if isinstance(left, pint.Quantity) and isinstance(right, pint.Quantity):
                        try:
                            return left + right
                        except pint.errors.OffsetUnitCalculusError:
                            if str(left.units) == str(right.units):
                                return left.to("K") + right.to("K")
                            raise
                        except pint.DimensionalityError:
                            # Mathcad zero-magnitude absorption across non-offset units (NEVER offset temperatures degC/degF)
                            if (
                                np.isscalar(right.magnitude)
                                and right.magnitude == 0
                                and not _is_offset_unit(right)
                            ):
                                return left
                            if (
                                np.isscalar(left.magnitude)
                                and left.magnitude == 0
                                and not _is_offset_unit(left)
                            ):
                                return right
                            raise
                    try:
                        return _snap_zero_imag(left + right)
                    except pint.DimensionalityError:
                        if (
                            isinstance(right, (int, float, np.number))
                            and not isinstance(right, bool)
                            and float(right) == 0.0
                            and not (isinstance(left, pint.Quantity) and _is_offset_unit(left))
                        ):
                            return left
                        if (
                            isinstance(left, (int, float, np.number))
                            and not isinstance(left, bool)
                            and float(left) == 0.0
                            and not (isinstance(right, pint.Quantity) and _is_offset_unit(right))
                        ):
                            return right
                        raise
                try:
                    return _snap_zero_imag(left - right)
                except pint.DimensionalityError:
                    if (
                        isinstance(right, pint.Quantity)
                        and np.isscalar(right.magnitude)
                        and right.magnitude == 0
                        and not _is_offset_unit(right)
                    ):
                        return left
                    if (
                        isinstance(left, pint.Quantity)
                        and np.isscalar(left.magnitude)
                        and left.magnitude == 0
                        and not _is_offset_unit(left)
                    ):
                        return -right
                    if (
                        isinstance(right, (int, float, np.number))
                        and not isinstance(right, bool)
                        and float(right) == 0.0
                        and not (isinstance(left, pint.Quantity) and _is_offset_unit(left))
                    ):
                        return left
                    if (
                        isinstance(left, (int, float, np.number))
                        and not isinstance(left, bool)
                        and float(left) == 0.0
                        and not (isinstance(right, pint.Quantity) and _is_offset_unit(right))
                    ):
                        return -right
                    raise
            if isinstance(node.op, ast.Mult):
                if isinstance(right, _OffsetUnitToken):
                    if isinstance(left, pint.Quantity):
                        delta_u = "delta_degC" if right.unit_name == "degC" else "delta_degF"
                        return left * ureg.Quantity(1.0, delta_u)
                    if isinstance(left, np.ndarray):
                        return ureg.Quantity(np.asarray(left, dtype=float), right.unit_name)
                    return ureg.Quantity(float(left), right.unit_name)
                if isinstance(left, _OffsetUnitToken):
                    if isinstance(right, pint.Quantity):
                        delta_u = "delta_degC" if left.unit_name == "degC" else "delta_degF"
                        return ureg.Quantity(1.0, delta_u) * right
                    if isinstance(right, np.ndarray):
                        return ureg.Quantity(np.asarray(right, dtype=float), left.unit_name)
                    return ureg.Quantity(float(right), left.unit_name)
                # Mathcad `bool * Quantity` / `ndarray[bool] * array` (step masks like `(x >= a) * q * (x - a)`)
                l_is_bool_arr = isinstance(left, np.ndarray) and left.dtype == bool
                r_is_bool_arr = isinstance(right, np.ndarray) and right.dtype == bool
                if l_is_bool_arr or r_is_bool_arr:
                    if l_is_bool_arr:
                        left = left.astype(float)
                    if r_is_bool_arr:
                        right = right.astype(float)
                    return left * right
                if not (env.get("__vectorize_mode__") or _VECTORIZE_MODE.get()):
                    l_is_arr = isinstance(left, np.ndarray) or (isinstance(left, pint.Quantity) and isinstance(left.magnitude, np.ndarray))
                    r_is_arr = isinstance(right, np.ndarray) or (isinstance(right, pint.Quantity) and isinstance(right.magnitude, np.ndarray))
                    if l_is_arr and r_is_arr:
                        lu = left.units if isinstance(left, pint.Quantity) else None
                        ru = right.units if isinstance(right, pint.Quantity) else None
                        la = np.asarray(left.magnitude if isinstance(left, pint.Quantity) else left)
                        ra = np.asarray(right.magnitude if isinstance(right, pint.Quantity) else right)
                        # Mathcad vector dot product: two column vectors (n,1)*(n,1) or two 1D vectors (n,)*(n,)
                        l_col = la.ndim == 2 and la.shape[1] == 1
                        r_col = ra.ndim == 2 and ra.shape[1] == 1
                        if (l_col and r_col and la.shape[0] == ra.shape[0] and la.shape[0] > 1) or (
                            la.ndim == 1 and ra.ndim == 1 and la.shape[0] == ra.shape[0] and la.shape[0] > 1
                        ):
                            dot_val = np.vdot(la.ravel(), ra.ravel())
                            if isinstance(dot_val, np.generic):
                                dot_val = dot_val.item()
                            if lu is not None and ru is not None:
                                return ureg.Quantity(dot_val, lu * ru)
                            if lu is not None:
                                return ureg.Quantity(dot_val, lu)
                            if ru is not None:
                                return ureg.Quantity(dot_val, ru)
                            return dot_val
                        # Matrix multiplication
                        if (
                            (la.ndim == 2 and ra.ndim == 2 and la.shape[1] == ra.shape[0])
                            or (la.ndim == 2 and ra.ndim == 1 and la.shape[1] == ra.shape[0])
                            or (la.ndim == 1 and ra.ndim == 2 and la.shape[0] == ra.shape[0])
                        ):
                            return _matmul_any(left, right)
                else:
                    # Inside `vectorize(...)`, preserve matrix multiplication when a nested helper
                    # multiplies non-broadcastable 2D matrices (e.g. (12, 3) * (3, 1)).
                    l_is_arr = isinstance(left, np.ndarray) or (isinstance(left, pint.Quantity) and isinstance(left.magnitude, np.ndarray))
                    r_is_arr = isinstance(right, np.ndarray) or (isinstance(right, pint.Quantity) and isinstance(right.magnitude, np.ndarray))
                    if l_is_arr and r_is_arr:
                        la = np.asarray(left.magnitude if isinstance(left, pint.Quantity) else left)
                        ra = np.asarray(right.magnitude if isinstance(right, pint.Quantity) else right)
                        if (
                            la.ndim == 2
                            and ra.ndim == 2
                            and la.shape != ra.shape
                            and la.shape[1] == ra.shape[0]
                            and not (la.shape[0] == 1 or la.shape[1] == 1 or ra.shape[0] == 1 or ra.shape[1] == 1 and la.shape[0] == ra.shape[0])
                        ):
                            try:
                                np.broadcast_shapes(la.shape, ra.shape)
                            except ValueError:
                                return _matmul_any(left, right)
                if isinstance(left, np.ndarray) and left.dtype == object and not isinstance(right, np.ndarray):
                    return _object_array_scale(left, right, op="mul", left_scalar=False)
                if isinstance(right, np.ndarray) and right.dtype == object and not isinstance(left, np.ndarray):
                    return _object_array_scale(right, left, op="mul", left_scalar=True)
                # Mathcad `20 * min` / `72 * sec` where `min`/`sec` resolve to builtins instead of time units
                if right is _mc_min:
                    right = ureg.Quantity(1.0, "minute")
                elif isinstance(node.right, ast.Name) and node.right.id == "sec" and callable(right):
                    right = ureg.Quantity(1.0, "s")
                if left is _mc_min:
                    left = ureg.Quantity(1.0, "minute")
                elif isinstance(node.left, ast.Name) and node.left.id == "sec" and callable(left):
                    left = ureg.Quantity(1.0, "s")
                # Mathcad `bool * Quantity` / `ndarray[bool] * Quantity` (e.g. Macaulay beam step terms `(x >= a) * q * a`)
                if isinstance(left, (bool, np.bool_)) and isinstance(right, pint.Quantity):
                    left = float(left)
                elif isinstance(right, (bool, np.bool_)) and isinstance(left, pint.Quantity):
                    right = float(right)
                elif isinstance(left, np.ndarray) and left.dtype == bool and isinstance(right, pint.Quantity):
                    left = left.astype(float)
                elif isinstance(right, np.ndarray) and right.dtype == bool and isinstance(left, pint.Quantity):
                    right = right.astype(float)
                # Prevent NumPy outer-broadcast `(n,) * (n, 1) -> (n, n)`; preserve column vector `(n, 1)`
                l_arr_m = isinstance(left, np.ndarray) or (isinstance(left, pint.Quantity) and isinstance(left.magnitude, np.ndarray))
                r_arr_m = isinstance(right, np.ndarray) or (isinstance(right, pint.Quantity) and isinstance(right.magnitude, np.ndarray))
                if l_arr_m and r_arr_m:
                    la_m = np.asarray(left.magnitude if isinstance(left, pint.Quantity) else left)
                    ra_m = np.asarray(right.magnitude if isinstance(right, pint.Quantity) else right)
                    if la_m.ndim == 1 and ra_m.ndim == 2 and ra_m.shape[1] == 1 and la_m.shape[0] == ra_m.shape[0]:
                        left = ureg.Quantity(la_m.reshape(-1, 1), left.units) if isinstance(left, pint.Quantity) else la_m.reshape(-1, 1)
                    elif ra_m.ndim == 1 and la_m.ndim == 2 and la_m.shape[1] == 1 and ra_m.shape[0] == la_m.shape[0]:
                        right = ureg.Quantity(ra_m.reshape(-1, 1), right.units) if isinstance(right, pint.Quantity) else ra_m.reshape(-1, 1)
                return _snap_zero_imag(left * right)
            if isinstance(node.op, ast.MatMult):
                return _matmul_any(left, right)
            if isinstance(node.op, ast.Div):
                if isinstance(right, _OffsetUnitToken):
                    return left / ureg.Quantity(1.0, f"delta_{right.unit_name}")
                if right is _mc_min:
                    right = ureg.Quantity(1.0, "minute")
                elif isinstance(node.right, ast.Name) and node.right.id == "sec" and callable(right):
                    right = ureg.Quantity(1.0, "s")
                if left is _mc_min:
                    left = ureg.Quantity(1.0, "minute")
                elif isinstance(node.left, ast.Name) and node.left.id == "sec" and callable(left):
                    left = ureg.Quantity(1.0, "s")
                l_arr_d = isinstance(left, np.ndarray) or (isinstance(left, pint.Quantity) and isinstance(left.magnitude, np.ndarray))
                r_arr_d = isinstance(right, np.ndarray) or (isinstance(right, pint.Quantity) and isinstance(right.magnitude, np.ndarray))
                if not l_arr_d and r_arr_d and not (env.get("__vectorize_mode__") or _VECTORIZE_MODE.get()):
                    ra_sq = right.magnitude if isinstance(right, pint.Quantity) else right
                    if (
                        isinstance(ra_sq, np.ndarray)
                        and ra_sq.ndim == 2
                        and ra_sq.shape[0] == ra_sq.shape[1]
                        and ra_sq.shape[0] >= 2
                    ):
                        # Mathcad convention: scalar / SquareMatrix (non-vectorized) = scalar * inv(SquareMatrix)
                        return _snap_zero_imag(left * _inv_fn(right))
                if isinstance(left, np.ndarray) and left.dtype == object and not isinstance(right, np.ndarray):
                    return _object_array_scale(left, right, op="div", left_scalar=False)
                if isinstance(right, np.ndarray) and right.dtype == object and not isinstance(left, np.ndarray):
                    return _object_array_scale(right, left, op="div", left_scalar=True)
                if isinstance(left, (bool, np.bool_)) and isinstance(right, pint.Quantity):
                    left = float(left)
                elif isinstance(right, (bool, np.bool_)) and isinstance(left, pint.Quantity):
                    right = float(right)
                elif isinstance(left, np.ndarray) and left.dtype == bool and isinstance(right, pint.Quantity):
                    left = left.astype(float)
                elif isinstance(right, np.ndarray) and right.dtype == bool and isinstance(left, pint.Quantity):
                    right = right.astype(float)
                # Prevent NumPy outer-broadcast `(n,) / (n, 1) -> (n, n)`; preserve column vector `(n, 1)`
                if l_arr_d and r_arr_d:
                    la_d = np.asarray(left.magnitude if isinstance(left, pint.Quantity) else left)
                    ra_d = np.asarray(right.magnitude if isinstance(right, pint.Quantity) else right)
                    if la_d.ndim == 1 and ra_d.ndim == 2 and ra_d.shape[1] == 1 and la_d.shape[0] == ra_d.shape[0]:
                        left = ureg.Quantity(la_d.reshape(-1, 1), left.units) if isinstance(left, pint.Quantity) else la_d.reshape(-1, 1)
                    elif ra_d.ndim == 1 and la_d.ndim == 2 and la_d.shape[1] == 1 and ra_d.shape[0] == la_d.shape[0]:
                        right = ureg.Quantity(ra_d.reshape(-1, 1), right.units) if isinstance(right, pint.Quantity) else ra_d.reshape(-1, 1)
                return _snap_zero_imag(left / right)
            if isinstance(node.op, ast.FloorDiv):
                return left // right
            if isinstance(node.op, ast.Mod):
                return left % right
            if isinstance(node.op, ast.Pow):
                if isinstance(node.left, ast.Name) and node.left.id == "sec" and callable(left):
                    left = ureg.Quantity(1.0, "s")
                elif left is _mc_min:
                    left = ureg.Quantity(1.0, "minute")
                if isinstance(right, pint.Quantity):
                    if not right.dimensionless:
                        if np.isscalar(right.magnitude) and not isinstance(right.magnitude, bool) and right.magnitude == 0:
                            right = 0.0
                        else:
                            raise pint.DimensionalityError(right.units, "dimensionless")
                    else:
                        mag_r = right.to(ureg.dimensionless).magnitude
                        if isinstance(mag_r, np.ndarray):
                            right = mag_r
                        elif isinstance(mag_r, (complex, np.complexfloating)):
                            right = complex(mag_r)
                        else:
                            right = float(mag_r)
                if not (env.get("__vectorize_mode__") or _VECTORIZE_MODE.get()):
                    l_arr = left.magnitude if isinstance(left, pint.Quantity) else left
                    if (
                        isinstance(l_arr, np.ndarray)
                        and l_arr.ndim == 2
                        and l_arr.shape[0] == l_arr.shape[1]
                        and l_arr.shape[0] >= 2
                        and isinstance(right, (int, float))
                        and float(right).is_integer()
                    ):
                        exp_i = int(round(float(right)))
                        if exp_i == -1:
                            return _inv_fn(left)
                        if exp_i >= 2 and l_arr.dtype != object:
                            mpow = np.linalg.matrix_power(np.asarray(l_arr, dtype=float), exp_i)
                            return ureg.Quantity(mpow, left.units ** exp_i) if isinstance(left, pint.Quantity) else mpow
                # Mathcad real odd-root convention: (-x)^(1/3) = -(x^(1/3)) for real negative bases
                l_is_q = isinstance(left, pint.Quantity)
                l_raw = left.magnitude if l_is_q else left
                if (
                    isinstance(l_raw, (int, float, np.floating, np.integer))
                    and not isinstance(l_raw, bool)
                    and float(l_raw) < 0.0
                    and isinstance(right, (int, float, np.floating))
                    and not isinstance(right, bool)
                ):
                    r_f = float(right)
                    for denom_odd in (3, 5, 7, 9, 11):
                        num_est = round(r_f * denom_odd)
                        if abs(r_f * denom_odd - num_est) < 1e-11 and math.gcd(abs(num_est), denom_odd) == 1:
                            sign_r = -1.0 if (num_est % 2 == 1) else 1.0
                            mag_r = sign_r * (abs(float(l_raw)) ** r_f)
                            return ureg.Quantity(mag_r, left.units ** r_f) if l_is_q else mag_r
                if (
                    l_is_q
                    and isinstance(right, (int, float, np.floating))
                    and not isinstance(right, bool)
                    and not float(right).is_integer()
                ):
                    r_f = float(right)
                    base_q = left.to_base_units()
                    res_q = base_q ** r_f
                    # Snap near-integer unit exponents (e.g. (m^-29)^(1/29) -> m^-1) to exact ints
                    try:
                        cleaned_u = ureg.Unit("dimensionless")
                        for u_key, u_exp in res_q._units.items():
                            near_i = round(u_exp)
                            exp_clean = int(near_i) if abs(u_exp - near_i) < 1e-8 else u_exp
                            if exp_clean != 0:
                                cleaned_u = cleaned_u * (ureg.Unit(u_key) ** exp_clean)
                        res_q = ureg.Quantity(res_q.magnitude, cleaned_u)
                    except Exception:
                        pass
                    return res_q
                if (
                    isinstance(left, int)
                    and isinstance(right, int)
                    and not isinstance(left, bool)
                    and not isinstance(right, bool)
                    and right > 1024
                    and abs(left) > 1
                ):
                    left = float(left)
                    right = float(right)
                return _snap_zero_imag(left ** right)
            raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
        if isinstance(node, ast.Compare):
            left = _visit(node.left)
            if len(node.ops) == 1:
                right = _visit(node.comparators[0])
                op = node.ops[0]
                l_is_arr = isinstance(left, np.ndarray) or (isinstance(left, pint.Quantity) and isinstance(left.magnitude, np.ndarray))
                r_is_arr = isinstance(right, np.ndarray) or (isinstance(right, pint.Quantity) and isinstance(right.magnitude, np.ndarray))
                if l_is_arr or r_is_arr:
                    if isinstance(op, ast.Lt):
                        return left < right
                    if isinstance(op, ast.LtE):
                        return left <= right
                    if isinstance(op, ast.Gt):
                        return left > right
                    if isinstance(op, ast.GtE):
                        return left >= right
                    if isinstance(op, ast.Eq):
                        return left == right
                    if isinstance(op, ast.NotEq):
                        return left != right
            acc_cmp: Any = True
            for op, comp in zip(node.ops, node.comparators):
                right = _visit(comp)
                if isinstance(op, ast.Lt):
                    step_res = left < right
                elif isinstance(op, ast.LtE):
                    step_res = left <= right
                elif isinstance(op, ast.Gt):
                    step_res = left > right
                elif isinstance(op, ast.GtE):
                    step_res = left >= right
                elif isinstance(op, ast.Eq):
                    step_res = left == right
                elif isinstance(op, ast.NotEq):
                    step_res = left != right
                else:
                    step_res = False
                if isinstance(step_res, np.ndarray) or isinstance(acc_cmp, np.ndarray):
                    acc_cmp = np.logical_and(acc_cmp, step_res)
                else:
                    if not bool(step_res):
                        return False
                left = right
            return acc_cmp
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
                norm_idx = []
                for idx_el in idx:
                    raw_i = _strip_if_dimensionless(idx_el)
                    if isinstance(raw_i, np.ndarray) and raw_i.ndim >= 1 and raw_i.size > 1:
                        arr_i = np.rint(raw_i).astype(int) - orig
                        if np.any(arr_i < 0):
                            raise IndexError(f"Array index below ORIGIN ({orig}).")
                        norm_idx.append(arr_i)
                    else:
                        if isinstance(raw_i, np.ndarray) and raw_i.size == 1:
                            raw_i = raw_i.item()
                        if isinstance(raw_i, (complex, np.complexfloating)) and abs(float(raw_i.imag)) < 1e-9:
                            raw_i = float(raw_i.real)
                        norm_idx.append(_check_mathcad_index(raw_i, orig))
                t_idx = tuple(norm_idx)
                if isinstance(target, pint.Quantity) and isinstance(target.magnitude, np.ndarray):
                    res_m = target.magnitude[t_idx]
                    if isinstance(res_m, np.ndarray) and res_m.ndim == 0:
                        return ureg.Quantity(res_m.item(), target.units)
                    return ureg.Quantity(res_m, target.units)
                res = target[t_idx]
                return res.item() if isinstance(res, np.ndarray) and res.ndim == 0 else res
            raw_idx_s = _strip_if_dimensionless(idx)
            if isinstance(raw_idx_s, np.ndarray) and raw_idx_s.ndim == 1 and raw_idx_s.size > 1:
                idx_arr = np.rint(raw_idx_s).astype(int) - orig
                if np.any(idx_arr < 0):
                    raise IndexError(f"Array index below ORIGIN ({orig}).")
                if isinstance(target, pint.Quantity) and isinstance(target.magnitude, np.ndarray):
                    arr_t = target.magnitude
                    if arr_t.ndim == 2 and (arr_t.shape[1] == 1 or arr_t.shape[0] == 1):
                        return ureg.Quantity(arr_t.ravel()[idx_arr], target.units)
                    return ureg.Quantity(arr_t[idx_arr], target.units)
                if isinstance(target, np.ndarray):
                    if target.ndim == 2 and (target.shape[1] == 1 or target.shape[0] == 1):
                        return target.ravel()[idx_arr]
                    return target[idx_arr]
            if isinstance(raw_idx_s, np.ndarray) and raw_idx_s.size == 1:
                raw_idx_s = raw_idx_s.item()
            if isinstance(raw_idx_s, (complex, np.complexfloating)) and abs(float(raw_idx_s.imag)) < 1e-9:
                raw_idx_s = float(raw_idx_s.real)
            i0 = _check_mathcad_index(raw_idx_s, orig)
            # Mathcad 1-index subscript on column (N,1) or row (1,N) vector returns scalar element
            if isinstance(target, pint.Quantity) and isinstance(target.magnitude, np.ndarray):
                arr = target.magnitude
                if arr.ndim == 2 and (arr.shape[1] == 1 or arr.shape[0] == 1):
                    el = arr.ravel()[i0]
                    return ureg.Quantity(el.item() if isinstance(el, np.generic) else el, target.units)
            if isinstance(target, np.ndarray) and target.ndim == 2 and (target.shape[1] == 1 or target.shape[0] == 1):
                el = target.ravel()[i0]
                return el.item() if isinstance(el, np.generic) else el
            if isinstance(target, pint.Quantity) and not isinstance(target.magnitude, np.ndarray):
                if isinstance(node.value, ast.Name) and node.value.id not in defined_vars:
                    raise NameError(f"Undefined variable or unit: '{node.value.id}'")
            res = target[i0]
            return res.item() if isinstance(res, np.ndarray) and res.ndim == 0 else res
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "if_cond" and len(node.args) == 3:
                cond_v = _visit(node.args[0])
                cond_raw = cond_v.magnitude if isinstance(cond_v, pint.Quantity) else cond_v
                if not isinstance(cond_raw, np.ndarray):
                    # Lazy (short-circuit) Mathcad `if(cond, a, b)` avoids ZeroDivisionError in untaken branch
                    return _visit(node.args[1]) if bool(cond_raw) else _visit(node.args[2])
                return _if_cond_fn(cond_v, _visit(node.args[1]), _visit(node.args[2]))
            if isinstance(node.func, ast.Name) and node.func.id == "on_error" and len(node.args) >= 2:
                try:
                    val = _visit(node.args[0])
                    raw_v = val.magnitude if isinstance(val, pint.Quantity) else val
                    if isinstance(raw_v, (float, np.floating)) and (math.isnan(raw_v) or math.isinf(raw_v)):
                        raise ValueError("Non-finite result in on_error")
                    if isinstance(raw_v, (complex, np.complexfloating)) and (
                        math.isnan(raw_v.real) or math.isnan(raw_v.imag) or math.isinf(raw_v.real) or math.isinf(raw_v.imag)
                    ):
                        raise ValueError("Non-finite complex result in on_error")
                    return val
                except (SecurityError, ProgramLimitError, TimeoutError):
                    raise
                except Exception:
                    return _visit(node.args[1])
            if isinstance(node.func, ast.Name) and node.func.id == "vectorize" and len(node.args) == 1:
                prev_vm = env.get("__vectorize_mode__")
                env["__vectorize_mode__"] = True
                try:
                    with _vectorize_mode_context(True):
                        return _visit(node.args[0])
                finally:
                    if prev_vm is None:
                        env.pop("__vectorize_mode__", None)
                    else:
                        env["__vectorize_mode__"] = prev_vm
            if isinstance(node.func, ast.Name) and node.func.id in _CALCULUS_CALL_NAMES:
                sub_res = _eval_calculus_calls("", env, defined_vars, tree=ast.Expression(body=node))
                if sub_res is not None:
                    return sub_res
            if isinstance(node.func, ast.Name) and node.func.id in ("abs", "Abs") and len(node.args) == 1:
                return _abs_fn(_visit(node.args[0]), vectorize_mode=bool(env.get("__vectorize_mode__")))
            fn = _visit(node.func)
            args = [_visit(a) for a in node.args]
            kwargs = {kw.arg: _visit(kw.value) for kw in node.keywords if kw.arg}
            # Mathcad keeps built-in math functions distinct from scalar variables of the same name (e.g. `tan := tan(θ)`).
            if not callable(fn) and isinstance(node.func, ast.Name):
                _fn_key = node.func.id
                if _fn_key in {
                    "sin", "cos", "tan", "cot", "sec", "csc",
                    "asin", "acos", "atan", "acot", "sinh", "cosh", "tanh",
                    "sqrt", "exp", "ln", "log", "abs", "Abs", "floor", "ceil", "round",
                    "pF", "dF", "qF",
                }:
                    _base_fn = _make_base_env(int(env.get("ORIGIN", 0))).get(_fn_key)
                    if callable(_base_fn):
                        fn = _base_fn
            # Mathcad legacy/smart vector indexing written as `V(i)` on a non-callable vector/Quantity[ndarray]
            if (
                not callable(fn)
                and len(args) == 1
                and not kwargs
                and (isinstance(fn, np.ndarray) or (isinstance(fn, pint.Quantity) and isinstance(fn.magnitude, np.ndarray)))
            ):
                cur_org = int(env.get("ORIGIN", 0))
                raw_idx = args[0].magnitude if isinstance(args[0], pint.Quantity) else args[0]
                if isinstance(raw_idx, (int, float, np.number)) and not isinstance(raw_idx, bool):
                    i_pos = _check_mathcad_index(raw_idx, cur_org)
                    raw_arr = fn.magnitude if isinstance(fn, pint.Quantity) else fn
                    u_arr = fn.units if isinstance(fn, pint.Quantity) else None
                    if raw_arr.ndim == 2 and raw_arr.shape[1] == 1:
                        el_v = raw_arr[i_pos, 0]
                    elif raw_arr.ndim == 2 and raw_arr.shape[0] == 1:
                        el_v = raw_arr[0, i_pos]
                    else:
                        el_v = raw_arr[i_pos]
                    if isinstance(el_v, np.generic):
                        el_v = el_v.item()
                    return ureg.Quantity(el_v, u_arr) if u_arr is not None else el_v
            try:
                _rvars = env.get("_om_range_vars")
                _call_has_rvar = bool(
                    _rvars
                    and getattr(fn, "_om_fn_meta", None) is not None
                    and any(isinstance(a_node, ast.Name) and a_node.id in _rvars for a_node in node.args)
                )
                if _call_has_rvar or env.get("__vectorize_mode__"):
                    with _vectorize_mode_context(True):
                        return fn(*args, **kwargs)
                return fn(*args, **kwargs)
            except (ValueError, TypeError) as exc:
                msg = str(exc)
                fn_name = node.func.id if isinstance(node.func, ast.Name) else ""
                _no_auto_vec = {
                    "linterp", "cspline", "pspline", "lspline", "interp",
                    "polyroots", "match", "lookup", "hlookup", "vlookup",
                    "submatrix", "stack", "augment", "rows", "cols", "length",
                    "mean", "stdev", "max", "min", "sum", "eigenvals", "eigenvecs",
                    "linfit", "slope", "intercept", "corr",
                }
                has_arr = any(
                    isinstance(a.magnitude if isinstance(a, pint.Quantity) else a, np.ndarray)
                    for a in args
                )
                if (
                    has_arr
                    and fn_name not in _no_auto_vec
                    and (
                        "truth value of an array" in msg
                        or "only length-1 arrays can be converted" in msg
                        or "only 0-dimensional arrays can be converted" in msg
                    )
                ):
                    return _vectorize_apply(fn, args, kwargs)
                raise
        raise ValueError(f"Unsupported expression syntax: {type(node).__name__}")

    return _visit(tree)


def _sympy_parse_piece(expr_s: str, env: dict[str, Any] | None = None) -> sp.Basic:
    """Parse an OpenMath expression or equality (`a == b`) into a SymPy object."""
    s = expr_s.strip().replace("^", "**")
    # Convert __om_unit__("deg") -> pi/180, other __om_unit__("...") -> base SI factor
    def _unit_to_sym(m: re.Match[str]) -> str:
        u_name = m.group(1)
        try:
            q = make_quantity(1.0, u_name)
            if u_name in ("deg", "°"):
                return "(pi/180)"
            qb = q.to_base_units()
            return repr(float(qb.magnitude))
        except Exception:
            return "1"

    s = re.sub(r'__om_unit__\("([^"]+)"\)', _unit_to_sym, s)
    # Translate 2D literal matrix indexing inside symbolic definitions (e.g. `A[1, 1]` -> `A__idx_1_1`)
    s = re.sub(
        r"\b([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*)\s*\[\s*(\d+)\s*,\s*(\d+)\s*\]",
        r"\1__idx_\2_\3",
        s,
    )
    # Preserve literal indexing of symbolic function calls (e.g. `M(a)[4]` -> `__om_sym_idx__(M(a), 4)`)
    s = re.sub(
        r"\b([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*\([^()]*\))\s*\[\s*(\d+)\s*\]",
        r"__om_sym_idx__(\1, \2)",
        s,
    )
    # Translate 1D literal vector indexing inside symbolic definitions (e.g. `T[1]` -> `T__idx_1`)
    s = re.sub(
        r"(?<!\))\b([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*)\s*\[\s*(\d+)\s*\]",
        r"\1__idx_\2",
        s,
    )
    # Preserve symbolic variable indexing (e.g. `zp[i]` inside `mproduct`/`summation`) as `__om_sym_idx__(zp, i)`
    s = re.sub(
        r"(?<!\))\b([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*)\s*\[\s*([^\[\],]+)\s*\]",
        r"__om_sym_idx__(\1, \2)",
        s,
    )
    s = s.replace("π", "pi")
    def _sym_matrix(rows: Any) -> Any:
        class _SymMcadMatrix(sp.ImmutableDenseMatrix):
            def __mul__(self, other: Any) -> Any:
                if (
                    isinstance(other, sp.MatrixBase)
                    and self.cols == 1
                    and other.cols == 1
                    and self.rows == other.rows
                ):
                    return sum(self[i, 0] * other[i, 0] for i in range(self.rows))
                out = super().__mul__(other)
                if isinstance(out, sp.MatrixBase):
                    if out.rows == 1 and out.cols == 1:
                        return out[0, 0]
                    return _sym_matrix(out.tolist())
                return out

            def __add__(self, other: Any) -> Any:
                if self.rows == 1 and self.cols == 1 and not isinstance(other, sp.MatrixBase):
                    return self[0, 0] + other
                return super().__add__(other)

            def __radd__(self, other: Any) -> Any:
                if self.rows == 1 and self.cols == 1 and not isinstance(other, sp.MatrixBase):
                    return other + self[0, 0]
                return super().__radd__(other)

            def __sub__(self, other: Any) -> Any:
                if self.rows == 1 and self.cols == 1 and not isinstance(other, sp.MatrixBase):
                    return self[0, 0] - other
                return super().__sub__(other)

            def __rsub__(self, other: Any) -> Any:
                if self.rows == 1 and self.cols == 1 and not isinstance(other, sp.MatrixBase):
                    return other - self[0, 0]
                return super().__rsub__(other)

        return _SymMcadMatrix(rows)

    def _sym_transpose(m: Any) -> Any:
        if isinstance(m, sp.MatrixBase):
            return _sym_matrix(m.T.tolist())
        return m

    def _sym_det(m: Any) -> Any:
        if isinstance(m, sp.MatrixBase):
            if m.cols == 1 or m.rows == 1:
                return sp.sqrt(sum(e * e for e in m))
            return sp.simplify(m.det())
        return sp.Abs(m)

    def _sym_inv(m: Any) -> Any:
        if isinstance(m, sp.MatrixBase):
            if m.rows != m.cols:
                raise ValueError(f"inv requires a square matrix, got {m.rows}x{m.cols}.")
            return _sym_matrix(m.inv().applyfunc(sp.simplify).tolist())
        return sp.Integer(1) / m

    def _sym_eigenvals(m: Any) -> Any:
        if isinstance(m, sp.MatrixBase):
            if m.rows != m.cols:
                raise ValueError(f"eigenvals requires a square matrix, got {m.rows}x{m.cols}.")
            ev_dict = m.eigenvals()
            vals: list[list[Any]] = []
            for ev, mult in ev_dict.items():
                ev_s = sp.simplify(ev)
                for _ in range(int(mult)):
                    vals.append([ev_s])
            return _sym_matrix(vals)
        return m

    def _sym_trace(m: Any) -> Any:
        if isinstance(m, sp.MatrixBase):
            return sp.simplify(m.trace())
        return m

    def _sym_resolve_bound(bound_s: Any) -> int | None:
        if isinstance(bound_s, sp.Integer):
            return int(bound_s)
        if isinstance(bound_s, sp.Symbol) and env is not None:
            v_b = env.get(str(bound_s))
            if isinstance(v_b, (int, float, np.number)) and not isinstance(v_b, bool):
                return int(round(float(v_b)))
        return None

    def _sym_expand_indexed(expr_in: Any) -> Any:
        if env is None or not isinstance(expr_in, sp.Basic):
            return expr_in
        sym_idx_f = sp.Function("__om_sym_idx__")
        if not expr_in.has(sym_idx_f):
            return expr_in
        cur_orig = int(env.get("ORIGIN", 0))
        rep_m: dict[Any, Any] = {}
        for ic in list(expr_in.atoms(sym_idx_f)):
            if len(ic.args) == 2 and isinstance(ic.args[0], sp.Symbol) and ic.args[1].is_number:
                arr_v = env.get(str(ic.args[0]))
                raw_a = arr_v.magnitude if isinstance(arr_v, pint.Quantity) else arr_v
                if isinstance(raw_a, np.ndarray):
                    pos = int(round(float(ic.args[1].evalf()))) - cur_orig
                    flat = raw_a.ravel()
                    if 0 <= pos < flat.size:
                        el = flat[pos]
                        if isinstance(el, (complex, np.complexfloating)):
                            rep_m[ic] = sp.Float(float(el.real)) + sp.I * sp.Float(float(el.imag))
                        else:
                            rep_m[ic] = sp.Float(float(el))
        return expr_in.xreplace(rep_m) if rep_m else expr_in

    def _sym_sum_or_prod(expr_s_: Any, var_s_: Any, a_s_: Any, b_s_: Any, *, is_prod: bool) -> Any:
        ai = _sym_resolve_bound(a_s_)
        bi = _sym_resolve_bound(b_s_)
        if ai is not None and bi is not None and 0 <= (bi - ai) <= 100:
            terms = [_sym_expand_indexed(expr_s_.subs(var_s_, sp.Integer(k))) for k in range(ai, bi + 1)]
            return sp.Mul(*terms) if is_prod else sp.Add(*terms)
        return (sp.Product(expr_s_, (var_s_, a_s_, b_s_)) if is_prod else sp.Sum(expr_s_, (var_s_, a_s_, b_s_))).doit()

    local_ns = {
        "pi": sp.pi,
        "e": sp.E,
        "e_const": sp.E,
        "inf": sp.oo,
        "oo": sp.oo,
        "Q": sp.Symbol("Q"),
        "S": sp.Symbol("S"),
        "N": sp.Symbol("N"),
        "O": sp.Symbol("O"),
        "C": sp.Symbol("C"),
        "I": sp.Symbol("I"),
        "E": sp.Symbol("E"),
        "min": sp.Symbol("min"),
        "sec": sp.Symbol("sec"),
        "beta": sp.Symbol("beta"),
        "gamma": sp.Symbol("gamma"),
        "factorial": sp.factorial,
        "identity": sp.eye,
        "matrix": _sym_matrix,
        "transpose": _sym_transpose,
        "det": _sym_det,
        "inv": _sym_inv,
        "eigenvals": _sym_eigenvals,
        "trace": _sym_trace,
        "__om_sym_idx__": sp.Function("__om_sym_idx__"),
        "sin": sp.sin,
        "cos": sp.cos,
        "tan": sp.tan,
        "asin": sp.asin,
        "acos": sp.acos,
        "atan": sp.atan,
        "sinh": sp.sinh,
        "cosh": sp.cosh,
        "tanh": sp.tanh,
        "asinh": sp.asinh,
        "acosh": sp.acosh,
        "atanh": sp.atanh,
        "sqrt": sp.sqrt,
        "ln": sp.log,
        "log": lambda x, b=10: sp.log(x, b),
        "exp": sp.exp,
        "abs": sp.Abs,
        "Φ": sp.Heaviside,
        "Heaviside": sp.Heaviside,
        "DiracDelta": sp.DiracDelta,
        "KroneckerDelta": sp.KroneckerDelta,
        "delta": sp.DiracDelta,
        "Γ": sp.gamma,
        "Leg": sp.legendre,
        "Her": sp.hermite,
        "Lag": sp.laguerre,
        "Tcheb": sp.chebyshevt,
        "Ucheb": sp.chebyshevu,
        "Jac": sp.jacobi,
        "summation": lambda expr_s_, var_s_, a_s_, b_s_: _sym_sum_or_prod(expr_s_, var_s_, a_s_, b_s_, is_prod=False),
        "mproduct": lambda expr_s_, var_s_, a_s_, b_s_: _sym_sum_or_prod(expr_s_, var_s_, a_s_, b_s_, is_prod=True),
        "diff": lambda expr_s_, var_s_, at_or_var=None, order_s_=None: (
            (
                sp.diff(expr_s_, var_s_, int(order_s_))
                if (at_or_var == var_s_ or at_or_var is None)
                else sp.diff(expr_s_, var_s_, int(order_s_)).subs(var_s_, at_or_var)
            )
            if order_s_ is not None
            else (
                sp.diff(expr_s_, var_s_).subs(var_s_, at_or_var)
                if (at_or_var is not None and at_or_var != var_s_)
                else sp.diff(expr_s_, var_s_)
            )
        ),
        "integrate": lambda expr_s_, var_s_, a_s_=None, b_s_=None: (
            sp.integrate(expr_s_, var_s_) if a_s_ is None else sp.integrate(expr_s_, (var_s_, a_s_, b_s_))
        ),
    }
    if env is not None:
        from openmath.engine.symbolic_transforms import _to_sympy_matrix as _env_to_sym_mat

        _reserved_sym_fns = frozenset({
            "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh",
            "asinh", "acosh", "atanh", "sqrt", "ln", "log", "exp", "abs",
            "matrix", "transpose", "det", "inv", "eigenvals", "trace", "identity",
            "factorial", "diff", "integrate", "summation", "mproduct",
            "Heaviside", "DiracDelta", "KroneckerDelta", "delta", "Φ", "Γ",
            "Leg", "Her", "Lag", "Tcheb", "Ucheb", "Jac",
        })
        for _ek, _ev in env.items():
            if _ek in _reserved_sym_fns:
                continue
            if callable(_ev) and (getattr(_ev, "_om_fn_meta", None) is not None or getattr(_ev, "_om_sym_expr", None) is not None):
                local_ns[_ek] = sp.Function(_ek)
            elif _ek in local_ns:
                continue
            elif isinstance(_ev, sp.MatrixBase) and _ev.rows * _ev.cols <= 64:
                if not re.search(rf"__om_sym_idx__\s*\(\s*{re.escape(_ek)}\b", s) and not re.search(rf"\b{re.escape(_ek)}\s*\[", s):
                    local_ns[_ek] = _sym_matrix(_ev.tolist())
            elif isinstance(_ev, pint.Quantity) and isinstance(_ev.magnitude, np.ndarray) and 0 < _ev.magnitude.size <= 64:
                if (
                    re.search(rf"\b{re.escape(_ek)}\b", s)
                    and not re.search(rf"__om_sym_idx__\s*\(\s*{re.escape(_ek)}\b", s)
                    and not re.search(rf"\b{re.escape(_ek)}\s*\[", s)
                ):
                    try:
                        local_ns[_ek] = _sym_matrix(_env_to_sym_mat(_ev).tolist())
                    except Exception:
                        pass
            elif isinstance(_ev, np.ndarray) and 0 < _ev.size <= 64 and _ev.ndim == 2:
                if (
                    re.search(rf"\b{re.escape(_ek)}\b", s)
                    and not re.search(rf"__om_sym_idx__\s*\(\s*{re.escape(_ek)}\b", s)
                    and not re.search(rf"\b{re.escape(_ek)}\s*\[", s)
                ):
                    try:
                        local_ns[_ek] = _sym_matrix(_env_to_sym_mat(_ev).tolist())
                    except Exception:
                        pass
    from openmath.engine.symbolic_advanced import safe_sympify as _safe_sympify

    if "==" in s:
        l_part, r_part = s.split("==", 1)
        return sp.Eq(_safe_sympify(l_part.strip(), locals=local_ns), _safe_sympify(r_part.strip(), locals=local_ns))
    return _safe_sympify(s, locals=local_ns)


def _eval_symbolic_full(
    expr_str: str,
    env: dict[str, Any],
    *,
    implicit_solve_var: str = "",
    skip_vars: set[str] | None = None,
) -> tuple[str, str, Any, Any]:
    """Run native Rust CAS (`openmath_cas`) fast-path or SymPy symbolic operations."""
    from openmath.engine.cas_rust import try_eval_symbolic_rust

    rust_fast = try_eval_symbolic_rust(
        expr_str,
        env,
        implicit_solve_var=implicit_solve_var,
        skip_vars=skip_vars,
    )
    if rust_fast is not None:
        return rust_fast

    def _split_top_level_commas(text_s: str) -> list[str]:
        parts_out: list[str] = []
        depth_p = 0
        buf_c: list[str] = []
        for ch_c in text_s:
            if ch_c in "([":
                depth_p += 1
            elif ch_c in ")]":
                depth_p = max(0, depth_p - 1)
            if ch_c == "," and depth_p == 0:
                tok_c = "".join(buf_c).strip()
                if tok_c:
                    parts_out.append(tok_c)
                buf_c = []
            else:
                buf_c.append(ch_c)
        if buf_c:
            tok_c = "".join(buf_c).strip()
            if tok_c:
                parts_out.append(tok_c)
        return parts_out

    expr_str = _strip_outer_parens(expr_str)
    if "->" in expr_str:
        parts_arrow = [p.strip() for p in expr_str.split("->") if p.strip()]
        lhs = _strip_outer_parens(parts_arrow[0])
        tokens = []
        for seg in parts_arrow[1:]:
            tokens.extend(_split_top_level_commas(seg))
    else:
        lhs, rhs = expr_str, "simplify"
        lhs = lhs.strip()
        cmd_raw = rhs.strip() or "simplify"
        tokens = _split_top_level_commas(cmd_raw)

    # Parse chained modifiers: e.g. ['simplify', 'assume', 'x>0', 'float', '4'] or `rewrite(exp)`
    _KEYWORDS = {
        "simplify", "expand", "factor", "solve", "diff", "integrate",
        "series", "substitute", "float", "laplace", "invlaplace",
        "fourier", "invfourier", "ztrans", "invztrans",
        "parfrac", "collect", "explicit", "coeffs", "assume", "rewrite",
        "det", "inv", "eigenvals", "transpose", "trace",
    }
    ops: list[tuple[str, list[str]]] = []
    cur_op = ""
    cur_args: list[str] = []
    for tok in tokens:
        low = tok.lower()
        # Support call-style modifiers such as `rewrite(exp)`, `assume(x>0)`, `parfrac(s)`, `float(4)`
        m_call = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)$", tok)
        if m_call and m_call.group(1).lower() in _KEYWORDS:
            if cur_op:
                ops.append((cur_op, cur_args))
            cur_op = m_call.group(1).lower()
            cur_args = _split_top_level_commas(m_call.group(2).strip())
        elif low in _KEYWORDS:
            if cur_op:
                ops.append((cur_op, cur_args))
            cur_op = low
            cur_args = []
        else:
            if not cur_op:
                cur_op = "simplify"
            cur_args.append(tok)
    if cur_op:
        ops.append((cur_op, cur_args))
    if not ops:
        ops = [("simplify", [])]

    # Normalize standalone `=` in symbolic equation LHS (e.g. `x^2 - 2 = 0 -> solve, x`) to `==`
    if "=" in lhs and "==" not in lhs:
        lhs = re.sub(r"(?<![<>!:=\s])\s*=\s*(?!=)", " == ", lhs)
        lhs = re.sub(r"(?<![<>!:=])=(?!=)", " == ", lhs)

    # Build SymPy expression or equation system
    is_system = False
    if lhs.startswith("matrix(") and lhs.endswith(")") and "==" in lhs:
        # Extract individual equations from matrix([[eq1], [eq2]])
        inner = lhs[len("matrix(") : -1].strip()
        eq_strs = re.findall(r"\[([^\[\]]+==[^\[\]]+)\]", inner)
        if eq_strs:
            sym_obj: Any = [_sympy_parse_piece(es, env=env) for es in eq_strs]
            is_system = True
        else:
            sym_obj = _sympy_parse_piece(lhs, env=env)
    else:
        sym_obj = _sympy_parse_piece(lhs, env=env)

    # Separate substitute/assume steps so substitute runs before solve and assume filters solutions
    subs_map: dict[sp.Symbol, sp.Basic] = {}
    assume_conds: list[str] = []
    other_ops: list[tuple[str, list[str]]] = []
    for op_name, op_args in ops:
        if op_name == "substitute":
            for arg in op_args:
                if "==" in arg:
                    k_s, v_s = arg.split("==", 1)
                    subs_map[sp.Symbol(k_s.strip())] = _sympy_parse_piece(v_s.strip())
                elif "=" in arg:
                    k_s, v_s = arg.split("=", 1)
                    subs_map[sp.Symbol(k_s.strip())] = _sympy_parse_piece(v_s.strip())
        elif op_name == "assume":
            assume_conds.extend(op_args)
        else:
            # Support implicit `substitute` pairs chained after `->` (e.g. `-> substitute, K == 4 -> b == 2, float, 5`)
            rem_args: list[str] = []
            for arg in op_args:
                if op_name in ("simplify", "float") and "==" in arg:
                    k_s, v_s = arg.split("==", 1)
                    subs_map[sp.Symbol(k_s.strip())] = _sympy_parse_piece(v_s.strip())
                else:
                    rem_args.append(arg)
            other_ops.append((op_name, rem_args))

    # Inline simple user-defined functions (e.g. `f(t) -> solve, t`, `P(N, q) -> solve, q`)
    def _resolve_sym_arg(av: Any) -> Any:
        if isinstance(av, sp.Symbol):
            an = str(av)
            an_n = canonicalize_identifier(an)
            if an not in (skip_vars or set()) and an_n not in (skip_vars or set()):
                # Avoid substituting the explicit solve target variable
                solve_targets = {a.strip() for op_n, op_a in other_ops if op_n == "solve" for a in op_a}
                if an not in solve_targets and an_n not in solve_targets:
                    key_e = an if an in env else (an_n if an_n in env else None)
                    if key_e is not None:
                        ev = env[key_e]
                        if isinstance(ev, (int, np.integer)) and not isinstance(ev, bool):
                            return sp.Integer(int(ev))
                        if isinstance(ev, (float, np.floating)) and math.isfinite(float(ev)):
                            return sp.Integer(int(ev)) if float(ev).is_integer() else sp.Float(float(ev))
        return av

    def _expand_user_fns_sym(expr_s: Any, depth: int = 0) -> Any:
        if depth >= 4 or not isinstance(expr_s, sp.Basic):
            return expr_s
        sym_idx_fn = sp.Function("__om_sym_idx__")
        cur_origin_s = int(env.get("ORIGIN", 0))
        if expr_s.has(sym_idx_fn):
            idx_repl: dict[Any, Any] = {}
            for icall in list(expr_s.atoms(sym_idx_fn)):
                if len(icall.args) != 2:
                    continue
                target_e, idx_e = icall.args
                try:
                    idx_pos = int(idx_e) - cur_origin_s
                except Exception:
                    continue
                if isinstance(target_e, sp.core.function.AppliedUndef):
                    fn_obj_i = env.get(str(target_e.func))
                    sym_expr_i = getattr(fn_obj_i, "_om_sym_expr", None) if callable(fn_obj_i) else None
                    sym_params_i = getattr(fn_obj_i, "_om_sym_params", None) if callable(fn_obj_i) else None
                    if isinstance(sym_expr_i, list) and sym_params_i and len(target_e.args) == len(sym_params_i) and 0 <= idx_pos < len(sym_expr_i):
                        arg_map_i: dict[sp.Symbol, Any] = {}
                        for pn_i, rv_i in zip(sym_params_i, target_e.args):
                            arg_map_i[sp.Symbol(pn_i)] = _resolve_sym_arg(rv_i)
                            if isinstance(rv_i, sp.Symbol):
                                rv_str = str(rv_i)
                                pat_i = re.compile(rf"^{re.escape(pn_i)}__idx_(\d+)_(\d+)$")
                                pat1_i = re.compile(rf"^{re.escape(pn_i)}__idx_(\d+)$")
                                for elem_i in sym_expr_i:
                                    if isinstance(elem_i, sp.Basic):
                                        for fs_i in elem_i.free_symbols:
                                            m_i = pat_i.match(str(fs_i))
                                            if m_i:
                                                arg_map_i[fs_i] = sp.Symbol(f"{rv_str}__idx_{m_i.group(1)}_{m_i.group(2)}")
                                            else:
                                                m1_i = pat1_i.match(str(fs_i))
                                                if m1_i:
                                                    arg_map_i[fs_i] = sp.Symbol(f"{rv_str}__idx_{m1_i.group(1)}")
                        picked = sym_expr_i[idx_pos].subs(arg_map_i)
                        idx_repl[icall] = picked
            if idx_repl:
                expr_s = expr_s.xreplace(idx_repl)
        undefs = list(expr_s.atoms(sp.core.function.AppliedUndef))
        if not undefs:
            return expr_s
        repl: dict[Any, Any] = {}
        def _build_sym_arg_map(pnames_list: list[str], rvals_list: list[Any], body_free: set[sp.Symbol]) -> dict[Any, Any]:
            amap: dict[Any, Any] = {}
            for pn, rv in zip(pnames_list, rvals_list):
                amap[sp.Symbol(pn)] = rv
                if isinstance(rv, sp.MatrixBase):
                    flat_rv = list(rv)
                    pat2_m = re.compile(rf"^{re.escape(pn)}__idx_(\d+)_(\d+)$")
                    pat1_m = re.compile(rf"^{re.escape(pn)}__idx_(\d+)$")
                    for fs_m in body_free:
                        m2 = pat2_m.match(str(fs_m))
                        if m2:
                            ri_m = int(m2.group(1)) - cur_origin_s
                            ci_m = int(m2.group(2)) - cur_origin_s
                            if 0 <= ri_m < rv.rows and 0 <= ci_m < rv.cols:
                                amap[fs_m] = rv[ri_m, ci_m]
                        else:
                            m1 = pat1_m.match(str(fs_m))
                            if m1:
                                ri_m = int(m1.group(1)) - cur_origin_s
                                if 0 <= ri_m < len(flat_rv):
                                    amap[fs_m] = flat_rv[ri_m]
                elif isinstance(rv, sp.Symbol):
                    rv_s = str(rv)
                    pat2_s = re.compile(rf"^{re.escape(pn)}__idx_(\d+)_(\d+)$")
                    pat1_s = re.compile(rf"^{re.escape(pn)}__idx_(\d+)$")
                    for fs_m in body_free:
                        m2 = pat2_s.match(str(fs_m))
                        if m2:
                            amap[fs_m] = sp.Symbol(f"{rv_s}__idx_{m2.group(1)}_{m2.group(2)}")
                        else:
                            m1 = pat1_s.match(str(fs_m))
                            if m1:
                                amap[fs_m] = sp.Symbol(f"{rv_s}__idx_{m1.group(1)}")
            return amap

        for ucall in undefs:
            fn_name_u = str(ucall.func)
            if fn_name_u == "__om_sym_idx__":
                continue
            fn_obj = env.get(fn_name_u)
            if not callable(fn_obj):
                continue
            resolved_args = [_resolve_sym_arg(_expand_user_fns_sym(av, depth + 1)) for av in ucall.args]
            sym_expr_u = getattr(fn_obj, "_om_sym_expr", None)
            sym_params_u = getattr(fn_obj, "_om_sym_params", None)
            if isinstance(sym_expr_u, sp.Basic) and sym_params_u and len(resolved_args) == len(sym_params_u):
                try:
                    arg_map = _build_sym_arg_map(sym_params_u, resolved_args, sym_expr_u.free_symbols)
                    repl[ucall] = sym_expr_u.subs(arg_map)
                    continue
                except Exception:
                    pass
            meta = getattr(fn_obj, "_om_fn_meta", None)
            if meta is None:
                continue
            pnames_u, body_u, _base_env_u = meta
            if len(resolved_args) != len(pnames_u):
                continue
            try:
                body_sym = _sympy_parse_piece(body_u, env=env)
                body_sym = _expand_user_fns_sym(body_sym, depth + 1)
                body_free = body_sym.free_symbols if isinstance(body_sym, sp.Basic) else set()
                arg_map = _build_sym_arg_map(pnames_u, resolved_args, body_free)
                repl[ucall] = body_sym.subs(arg_map)
            except Exception:
                # Retry with direct token substitution for bodies whose parse depends on literal args (e.g. diff order `n`)
                try:
                    sub_body = body_u
                    for pn, rv in zip(pnames_u, resolved_args):
                        av_str = str(rv) if isinstance(rv, (sp.Integer,)) else f"({rv})"
                        sub_body = re.sub(rf"\b{re.escape(pn)}\b", av_str, sub_body)
                    body_sym = _sympy_parse_piece(sub_body, env=env)
                    repl[ucall] = _expand_user_fns_sym(body_sym, depth + 1)
                except Exception:
                    continue
        return expr_s.xreplace(repl) if repl else expr_s

    if is_system:
        sym_obj = [_expand_user_fns_sym(eq) for eq in sym_obj]
    else:
        sym_obj = _expand_user_fns_sym(sym_obj)

    # Apply explicit substitute rules first
    if subs_map:
        if is_system:
            sym_obj = [eq.subs(subs_map) for eq in sym_obj]
        else:
            sym_obj = sym_obj.subs(subs_map)

    # Apply SymPy symbolic assumptions from `assume` (e.g. `assume, x>0`, `assume, x=real`, `assume, n=integer`, `assume, positive`)
    assume_sym_map: dict[sp.Symbol, sp.Symbol] = {}
    if assume_conds:
        _ASSUME_TAGS = {
            "real": {"real": True},
            "positive": {"real": True, "positive": True},
            "nonnegative": {"real": True, "nonnegative": True},
            "negative": {"real": True, "negative": True},
            "nonpositive": {"real": True, "nonpositive": True},
            "integer": {"integer": True, "real": True},
            "nonzero": {"real": True, "nonzero": True},
            "even": {"integer": True, "even": True},
            "odd": {"integer": True, "odd": True},
        }
        var_flags: dict[str, dict[str, bool]] = {}
        global_flags: dict[str, bool] = {}
        idx_c = 0
        while idx_c < len(assume_conds):
            raw_c = assume_conds[idx_c].strip()
            low_c = raw_c.lower()
            if low_c in _ASSUME_TAGS:
                global_flags.update(_ASSUME_TAGS[low_c])
            elif re.match(r"^[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*$", raw_c) and (idx_c + 1) < len(assume_conds) and assume_conds[idx_c + 1].strip().lower() in _ASSUME_TAGS:
                var_flags.setdefault(raw_c, {}).update(_ASSUME_TAGS[assume_conds[idx_c + 1].strip().lower()])
                idx_c += 1
            else:
                m_eq_tag = re.match(r"^([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*)\s*={1,2}\s*([A-Za-z]+)$", raw_c)
                if m_eq_tag and m_eq_tag.group(2).lower() in _ASSUME_TAGS:
                    var_flags.setdefault(m_eq_tag.group(1), {}).update(_ASSUME_TAGS[m_eq_tag.group(2).lower()])
                else:
                    m_ineq = re.match(r"^([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*)\s*(>=|<=|>|<)\s*(.+)$", raw_c)
                    if m_ineq:
                        v_n, op_i, rhs_i = m_ineq.group(1), m_ineq.group(2), m_ineq.group(3).strip()
                        try:
                            from openmath.engine.symbolic_advanced import safe_sympify as _safe_sympify

                            bnd_v = float(_safe_sympify(rhs_i).evalf())
                        except Exception:
                            bnd_v = None
                        if bnd_v is not None:
                            if op_i == ">" and bnd_v >= 0:
                                var_flags.setdefault(v_n, {}).update({"real": True, "positive": True})
                            elif op_i == ">=" and bnd_v >= 0:
                                var_flags.setdefault(v_n, {}).update({"real": True, "nonnegative": True})
                            elif op_i == "<" and bnd_v <= 0:
                                var_flags.setdefault(v_n, {}).update({"real": True, "negative": True})
                            elif op_i == "<=" and bnd_v <= 0:
                                var_flags.setdefault(v_n, {}).update({"real": True, "nonpositive": True})
                            else:
                                var_flags.setdefault(v_n, {}).update({"real": True})
            idx_c += 1

        all_free_pre = (
            set().union(*(e.free_symbols for e in sym_obj)) if is_system else set(sym_obj.free_symbols)
        )
        for fs in all_free_pre:
            merged_f = dict(global_flags)
            if str(fs) in var_flags:
                merged_f.update(var_flags[str(fs)])
            if merged_f:
                assume_sym_map[fs] = sp.Symbol(str(fs), **merged_f)
        if assume_sym_map:
            if is_system:
                sym_obj = [eq.subs(assume_sym_map) for eq in sym_obj]
            else:
                sym_obj = sym_obj.subs(assume_sym_map)

    # Identify target solve variables (never substitute numeric env values for them!)
    solve_vars: set[str] = set(skip_vars or ())
    for op_name, op_args in other_ops:
        if op_name == "solve":
            solve_vars.update(a.strip() for a in op_args if a.strip())
    if not solve_vars and isinstance(sym_obj, sp.Equality) and implicit_solve_var:
        solve_vars.add(implicit_solve_var)
        other_ops.append(("solve", [implicit_solve_var]))

    # Build numeric substitution dict from worksheet `env` (base SI magnitudes)
    env_subs: dict[sp.Symbol, Any] = {}
    free_syms = (
        set().union(*(e.free_symbols for e in sym_obj)) if is_system else set(sym_obj.free_symbols)
    )
    for sym in free_syms:
        sname = str(sym)
        sname_n = canonicalize_identifier(sname)
        if sname in solve_vars or sname_n in solve_vars:
            continue
        env_key = sname if sname in env else (sname_n if sname_n in env else None)
        if env_key is not None:
            val = env[env_key]
            if isinstance(val, pint.Quantity) and not isinstance(val.magnitude, np.ndarray):
                try:
                    env_subs[sym] = sp.Float(float(val.to_base_units().magnitude))
                except Exception:
                    pass
            elif isinstance(val, (int, float, np.number)) and not isinstance(val, bool):
                env_subs[sym] = sp.Float(float(val))

    def _resolve_sym_var(v_name: str, expr_ref: Any) -> sp.Symbol:
        vn = v_name.strip()
        f_syms = (
            set().union(*(getattr(e, "free_symbols", set()) for e in expr_ref))
            if isinstance(expr_ref, list)
            else set(getattr(expr_ref, "free_symbols", set()))
        )
        for fs in f_syms:
            if str(fs) == vn:
                return fs
        for av in assume_sym_map.values():
            if str(av) == vn:
                return av
        return sp.Symbol(vn)

    res: Any = sym_obj
    if not other_ops:
        other_ops = [("simplify", [])]

    float_prec: int | None = None
    for op_name, op_args in other_ops:
        if op_name == "float":
            float_prec = int(op_args[0]) if op_args and op_args[0].isdigit() else 6
            continue
        if op_name == "explicit":
            continue
        if op_name == "solve":
            if is_system:
                target_syms = [_resolve_sym_var(a, res) for a in op_args] if op_args else sorted(free_syms - set(env_subs.keys()), key=str)
                eqs_sub = [eq.subs(env_subs) for eq in res] if env_subs else res
                sol = sp.solve(eqs_sub, target_syms, dict=True, simplify=False, check=False)
                if isinstance(sol, list) and len(sol) == 1:
                    res = sol[0]
                elif isinstance(sol, list) and len(sol) > 1:
                    res = [[s_d.get(ts) for ts in target_syms] for s_d in sol]
                else:
                    res = sol
            else:
                var = _resolve_sym_var(op_args[0], res) if op_args else sorted(res.free_symbols - set(env_subs.keys()), key=str)[0]
                eq_sub = res.subs(env_subs) if env_subs else res
                # Guard against SymPy BooleanTrue/BooleanFalse after env substitution
                expr_check = (eq_sub.lhs - eq_sub.rhs) if isinstance(eq_sub, sp.Equality) else eq_sub
                if not isinstance(expr_check, sp.Basic) or not hasattr(expr_check, "is_polynomial"):
                    res = []
                    continue
                has_trans = expr_check.has(sp.log, sp.exp)
                rr_bounds: tuple[float, float] | None = None
                for cond in assume_conds:
                    rr_m = re.search(r"RealRange\s*\(\s*([^,]+)\s*,\s*([^)]+)\s*\)", cond, re.IGNORECASE)
                    if rr_m:
                        try:
                            from openmath.engine.symbolic_advanced import safe_sympify as _safe_sympify

                            rr_bounds = (
                                float(_safe_sympify(rr_m.group(1)).evalf()),
                                float(_safe_sympify(rr_m.group(2)).evalf()),
                            )
                            break
                        except Exception:
                            pass
                # Fast numeric path when equation is transcendental or bounded by RealRange
                if has_trans and not expr_check.free_symbols - {var}:
                    sol_num_list: list[sp.Basic] = []
                    if rr_bounds is not None:
                        try:
                            from scipy import optimize as _sp_opt

                            f_num = sp.lambdify(var, expr_check, "math")
                            lo_b, hi_b = rr_bounds
                            f_lo, f_hi = float(f_num(lo_b)), float(f_num(hi_b))
                            if math.isfinite(f_lo) and math.isfinite(f_hi) and f_lo * f_hi <= 0:
                                r_val = float(_sp_opt.brentq(f_num, lo_b, hi_b, xtol=1e-12))
                                sol_num_list = [sp.Float(r_val)]
                        except Exception:
                            pass
                    if not sol_num_list:
                        try:
                            from scipy import optimize as _sp_opt

                            f_num = sp.lambdify(var, expr_check, "math")
                            guesses_t = [0.05, 0.5, 1.0, 2.0, -0.5]
                            if rr_bounds is not None:
                                guesses_t.insert(0, 0.5 * (rr_bounds[0] + rr_bounds[1]))
                            for g0 in guesses_t:
                                try:
                                    r_val = float(_sp_opt.newton(f_num, g0, tol=1e-11, maxiter=60))
                                    if math.isfinite(r_val) and abs(float(f_num(r_val))) < 1e-6:
                                        if rr_bounds is None or (rr_bounds[0] <= r_val <= rr_bounds[1]):
                                            sol_num_list = [sp.Float(r_val)]
                                            break
                                except Exception:
                                    continue
                        except Exception:
                            pass
                    res = sol_num_list
                else:
                    # Also guard general solve against hanging on high-degree / exotic expressions
                    has_poly_like = expr_check.is_polynomial(var) if isinstance(expr_check, sp.Basic) else False
                    if has_poly_like or not has_trans:
                        eq_to_solve = eq_sub.doit() if isinstance(eq_sub, sp.Basic) and eq_sub.has(sp.Derivative) else eq_sub
                        sol = sp.solve(eq_to_solve, var, simplify=False, check=False)
                        res = sol
                    else:
                        res = []
        elif op_name == "coeffs":
            cand_c = res.subs(env_subs) if env_subs and isinstance(res, sp.Basic) else res
            var_c = _resolve_sym_var(op_args[0], cand_c) if op_args else (sorted(cand_c.free_symbols, key=str)[0] if cand_c.free_symbols else sp.Symbol("x"))
            poly_c = sp.Poly(sp.expand(cand_c), var_c)
            # Mathcad `coeffs` returns column vector from lowest degree (a0) to highest (an) for `polyroots`
            res = list(reversed(poly_c.all_coeffs()))
        elif op_name == "simplify":
            cand = res.subs(env_subs) if env_subs and not is_system and isinstance(res, sp.Basic) else res
            if isinstance(cand, sp.MatrixBase):
                res = cand.applyfunc(lambda el: sp.simplify(sp.powdenest(el, force=False)))
            else:
                res = sp.simplify(cand) if (not isinstance(cand, sp.Basic) or sp.count_ops(cand) <= 120) else cand
        elif op_name == "expand":
            res = res.applyfunc(sp.expand) if isinstance(res, sp.MatrixBase) else sp.expand(res)
        elif op_name == "factor":
            res = res.applyfunc(sp.factor) if isinstance(res, sp.MatrixBase) else sp.factor(res)
        elif op_name == "parfrac":
            from openmath.engine.symbolic_transforms import partial_fractions

            var_pf = op_args[0].strip() if op_args else (
                "s" if sp.Symbol("s") in getattr(res, "free_symbols", set())
                else (str(sorted(res.free_symbols, key=str)[0]) if getattr(res, "free_symbols", None) else "x")
            )
            res = partial_fractions(res, var_pf)
        elif op_name == "rewrite":
            from openmath.engine.symbolic_transforms import rewrite_symbolic

            tgt_rw = op_args[0].strip() if op_args else "exp"
            res = rewrite_symbolic(res, tgt_rw)
        elif op_name == "collect":
            if op_args:
                vars_col = [sp.Symbol(a.strip()) for a in op_args if a.strip()]
                # Match assumed symbol instances if present in res.free_symbols
                free_by_name = {str(fs): fs for fs in getattr(res, "free_symbols", set())}
                vars_col = [free_by_name.get(str(v), v) for v in vars_col]
                res = sp.collect(sp.expand(res), vars_col if len(vars_col) > 1 else vars_col[0])
            else:
                var = sorted(res.free_symbols, key=str)[0]
                res = sp.collect(sp.expand(res), var)
        elif op_name == "diff":
            var = _resolve_sym_var(op_args[0], res) if op_args else sorted(res.free_symbols, key=str)[0]
            order = int(op_args[1]) if len(op_args) > 1 else 1
            res = sp.diff(res, var, order)
        elif op_name == "integrate":
            var = _resolve_sym_var(op_args[0], res) if op_args else sorted(res.free_symbols, key=str)[0]
            res = sp.integrate(res, var)
        elif op_name == "series":
            var = _resolve_sym_var(op_args[0], res) if op_args else sorted(res.free_symbols, key=str)[0]
            order = int(op_args[1]) if len(op_args) > 1 else 6
            res = sp.series(res, var, 0, order).removeO()
        elif op_name == "laplace":
            from openmath.engine.symbolic_transforms import laplace_transform

            t_n = op_args[0].strip() if op_args else "t"
            s_n = op_args[1].strip() if len(op_args) > 1 else "s"
            res = laplace_transform(res, t_n, s_n)
        elif op_name == "invlaplace":
            from openmath.engine.symbolic_transforms import inv_laplace_transform

            s_n = op_args[0].strip() if op_args else "s"
            t_n = op_args[1].strip() if len(op_args) > 1 else "t"
            res = inv_laplace_transform(res, s_n, t_n)
        elif op_name == "fourier":
            from openmath.engine.symbolic_transforms import fourier_transform

            t_n = op_args[0].strip() if op_args else "t"
            w_n = op_args[1].strip() if len(op_args) > 1 else "w"
            res = fourier_transform(res, t_n, w_n)
        elif op_name == "invfourier":
            from openmath.engine.symbolic_transforms import inv_fourier_transform

            w_n = op_args[0].strip() if op_args else "w"
            t_n = op_args[1].strip() if len(op_args) > 1 else "t"
            res = inv_fourier_transform(res, w_n, t_n)
        elif op_name == "ztrans":
            from openmath.engine.symbolic_transforms import z_transform

            n_n = op_args[0].strip() if op_args else "n"
            z_n = op_args[1].strip() if len(op_args) > 1 else "z"
            res = z_transform(res, n_n, z_n)
        elif op_name == "invztrans":
            from openmath.engine.symbolic_transforms import inv_z_transform

            z_n = op_args[0].strip() if op_args else "z"
            n_n = op_args[1].strip() if len(op_args) > 1 else "n"
            res = inv_z_transform(res, z_n, n_n)
        elif op_name == "det":
            from openmath.engine.symbolic_transforms import sym_det

            res = sym_det(res)
        elif op_name == "inv":
            from openmath.engine.symbolic_transforms import sym_inv

            res = sym_inv(res)
        elif op_name == "eigenvals":
            from openmath.engine.symbolic_transforms import sym_eigenvals

            res = sym_eigenvals(res)
        elif op_name == "transpose":
            res = res.T if isinstance(res, sp.MatrixBase) else res
        elif op_name == "trace":
            res = sp.simplify(res.trace()) if isinstance(res, sp.MatrixBase) else res
        else:
            res = sp.simplify(res)

    if env_subs and isinstance(res, sp.Basic) and not isinstance(res, sp.Equality) and (res.free_symbols & set(env_subs.keys())):
        res = res.subs(env_subs)

    # Extract clean numeric value when symbolic result collapses to number(s)
    num_val: Any = None
    if isinstance(res, sp.MatrixBase) and not res.free_symbols:
        try:
            mat_eval = res.evalf(float_prec or 15)
            mat_rows_n: list[list[Any]] = []
            has_c_m = False
            for r_i in range(mat_eval.rows):
                r_n: list[Any] = []
                for c_i in range(mat_eval.cols):
                    cv = complex(mat_eval[r_i, c_i])
                    if abs(cv.imag) < 1e-10:
                        r_n.append(float(cv.real))
                    else:
                        has_c_m = True
                        r_n.append(cv)
                mat_rows_n.append(r_n)
            num_val = np.array(mat_rows_n, dtype=complex if has_c_m else float)
        except Exception:
            pass
    elif isinstance(res, sp.Basic) and not res.free_symbols:
        try:
            c = complex(res.evalf(float_prec or 15))
            num_val = float(c.real) if abs(c.imag) < 1e-10 else c
        except Exception:
            pass
    elif isinstance(res, list) and res and isinstance(res[0], list):
        # Multi-solution system matrix [[x1, y1], [x2, y2], ...]
        mat_rows: list[list[Any]] = []
        ok_mat = True
        for row_sol in res:
            r_vals: list[Any] = []
            for item in row_sol:
                if isinstance(item, sp.Basic) and not item.free_symbols:
                    try:
                        c = complex(item.evalf(float_prec or 15))
                        r_vals.append(float(c.real) if abs(c.imag) < 1e-9 else c)
                    except Exception:
                        ok_mat = False
                        break
                else:
                    ok_mat = False
                    break
            if not ok_mat:
                break
            mat_rows.append(r_vals)
        if ok_mat and mat_rows:
            has_c = any(isinstance(v, complex) for r_ in mat_rows for v in r_)
            num_val = np.array(mat_rows, dtype=complex if has_c else float)
    elif isinstance(res, list) and res:
        # Pick real numeric solutions (strictly enforcing `assume` constraints — empty set stays empty!)
        solve_var_name = ""
        for _on, _oa in other_ops:
            if _on == "solve" and _oa:
                solve_var_name = _oa[0].strip()
                break

        def _satisfies_assumes(v: float) -> bool:
            from openmath.engine.symbolic_advanced import safe_sympify as _safe_sympify

            # Build substitution map for defined worksheet parameters (excluding the solved target variable)
            param_subs: dict[sp.Symbol, Any] = {}
            if env_subs:
                for sk, sv in env_subs.items():
                    if str(sk) != solve_var_name:
                        param_subs[sk] = sv

            def _eval_assume_side(expr_txt: str, cand_v: float, target_sym_name: str) -> float:
                sym_expr = _safe_sympify(expr_txt.strip())
                if param_subs:
                    sym_expr = sym_expr.subs(param_subs)
                if target_sym_name:
                    sym_expr = sym_expr.subs(sp.Symbol(target_sym_name), sp.Float(cand_v))
                elif len(sym_expr.free_symbols) == 1:
                    only_sym = next(iter(sym_expr.free_symbols))
                    sym_expr = sym_expr.subs(only_sym, sp.Float(cand_v))
                if sym_expr.free_symbols:
                    raise ValueError(f"Unresolved symbols in assume condition: {sym_expr.free_symbols}")
                cv = complex(sym_expr.evalf())
                if abs(cv.imag) > 1e-9:
                    raise ValueError("Complex value in real assume comparison")
                return float(cv.real)

            def _check_kw_pred(kw: str) -> bool | None:
                k = kw.strip().lower()
                if k == "positive":
                    return v > 0.0
                if k == "negative":
                    return v < 0.0
                if k in ("nonnegative", "non-negative"):
                    return v >= 0.0
                if k in ("nonpositive", "non-positive"):
                    return v <= 0.0
                if k in ("nonzero", "non-zero"):
                    return abs(v) > 1e-12
                if k == "integer":
                    return abs(v - round(v)) <= 1e-9
                if k == "even":
                    return abs(v - round(v)) <= 1e-9 and (int(round(v)) % 2 == 0)
                if k == "odd":
                    return abs(v - round(v)) <= 1e-9 and (int(round(v)) % 2 != 0)
                if k == "real":
                    return math.isfinite(v)
                return None

            cmp_split_re = re.compile(r"\s*(!=|<>|>=|<=|==|>|<|=)\s*")
            for cond in assume_conds:
                c_str = cond.strip()
                if not c_str:
                    continue
                rr_m = re.search(r"RealRange\s*\(\s*([^,]+)\s*,\s*([^)]+)\s*\)", c_str, re.IGNORECASE)
                if rr_m:
                    try:
                        lo_rr = _eval_assume_side(rr_m.group(1), v, "")
                        hi_rr = _eval_assume_side(rr_m.group(2), v, "")
                        if not (lo_rr <= v <= hi_rr):
                            return False
                    except Exception:
                        return False
                    continue
                kw_direct = _check_kw_pred(c_str)
                if kw_direct is not None:
                    if not kw_direct:
                        return False
                    continue
                # Keyword equality form `x = positive` / `x == odd`
                m_kw_eq = re.match(r"^[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*\s*(?:==|=)\s*([A-Za-z-]+)$", c_str)
                if m_kw_eq:
                    kw_rhs = _check_kw_pred(m_kw_eq.group(1))
                    if kw_rhs is not None:
                        if not kw_rhs:
                            return False
                        continue
                # General single or chained comparison (`x > 3`, `3 < x`, `x > a`, `1 < x <= b`)
                parts = cmp_split_re.split(c_str)
                if len(parts) >= 3 and len(parts) % 2 == 1:
                    # Determine target variable symbol in this condition (prefer explicit solve_var_name)
                    tgt_nm = solve_var_name
                    if not tgt_nm:
                        known_p = {str(s) for s in param_subs}
                        free_cands = [
                            tok
                            for seg in parts[0::2]
                            for tok in re.findall(r"[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*", seg)
                            if tok not in known_p
                        ]
                        if free_cands:
                            tgt_nm = free_cands[0]
                    try:
                        vals_p = [_eval_assume_side(seg, v, tgt_nm) for seg in parts[0::2]]
                    except Exception:
                        return False
                    for idx_p in range(0, len(parts) - 2, 2):
                        lv_c = vals_p[idx_p // 2]
                        op_c = parts[idx_p + 1]
                        rv_c = vals_p[idx_p // 2 + 1]
                        if op_c == ">" and not (lv_c > rv_c):
                            return False
                        if op_c == ">=" and not (lv_c >= rv_c):
                            return False
                        if op_c == "<" and not (lv_c < rv_c):
                            return False
                        if op_c == "<=" and not (lv_c <= rv_c):
                            return False
                        if op_c in ("!=", "<>") and abs(lv_c - rv_c) <= 1e-9 * max(1.0, abs(lv_c), abs(rv_c)):
                            return False
                        if op_c in ("=", "==") and abs(lv_c - rv_c) > 1e-9 * max(1.0, abs(lv_c), abs(rv_c)):
                            return False
            return True

        filtered_items: list[Any] = []
        num_sols: list[float] = []
        for item in res:
            if isinstance(item, sp.Basic) and not item.free_symbols:
                try:
                    c = complex(item.evalf(float_prec or 15))
                    if abs(c.imag) < 1e-9:
                        rv = float(c.real)
                        if not assume_conds or _satisfies_assumes(rv):
                            num_sols.append(rv)
                            filtered_items.append(item)
                    else:
                        if not assume_conds:
                            filtered_items.append(item)
                except Exception:
                    if not assume_conds:
                        filtered_items.append(item)
            else:
                filtered_items.append(item)
        if assume_conds:
            res = filtered_items
        if num_sols:
            if any(op_n == "coeffs" for op_n, _ in other_ops):
                num_val = np.array([[v] for v in num_sols], dtype=float)
            elif len(num_sols) > 1 and any(op_n == "solve" for op_n, _ in other_ops) and not assume_conds:
                num_val = np.array(sorted(num_sols), dtype=float)
            else:
                num_val = num_sols[0]
    elif isinstance(res, dict) and res:
        vals_num = []
        for v in res.values():
            if isinstance(v, sp.Basic) and not v.free_symbols:
                try:
                    c = complex(v.evalf(float_prec or 15))
                    vals_num.append(float(c.real) if abs(c.imag) < 1e-9 else c)
                except Exception:
                    pass
        if vals_num:
            num_val = vals_num if len(vals_num) > 1 else vals_num[0]

    if float_prec is not None:
        if isinstance(res, sp.Basic):
            res = res.evalf(float_prec)
        elif isinstance(res, list):
            res = [item.evalf(float_prec) if isinstance(item, sp.Basic) else item for item in res]
        elif isinstance(res, dict):
            res = {k: (v.evalf(float_prec) if isinstance(v, sp.Basic) else v) for k, v in res.items()}

    return str(res), sp.latex(res), num_val, res


def _eval_symbolic(
    expr_str: str,
    env: dict[str, Any],
    *,
    implicit_solve_var: str = "",
) -> tuple[str, str, Any]:
    s, tex, num, _ = _eval_symbolic_full(expr_str, env, implicit_solve_var=implicit_solve_var)
    return s, tex, num


def _format_scalar(mag: float, precision: int) -> str:
    if not math.isfinite(mag):
        return str(mag)
    if abs(mag) == 0:
        return "0"
    if abs(mag) >= 1e7 or (0 < abs(mag) < 1e-4):
        return f"{mag:.{precision}e}"
    return f"{mag:.{precision}g}"


def _format_value(
    val: Any,
    target_unit: str,
    precision: int,
    env: dict[str, Any] | None = None,
    *,
    si_base_default: bool = False,
    unit_system: str = "si",
) -> tuple[Any, str, str, str]:
    """Return (json_value, display_value, unit_short, result_latex)."""
    tu_clean = (target_unit or "").strip()
    # Handle percent ("%", "0.01", "percent") and pure numeric unitOverride scaling (Mathcad 15 `<ml:unitOverride><ml:id>%</ml:id>`)
    _num_scale: float | None = None
    _scale_label = tu_clean
    if tu_clean in ("%", "percent"):
        _num_scale = 0.01
        _scale_label = "%"
    elif tu_clean:
        try:
            _sv_cand = float(tu_clean)
            if _sv_cand != 0.0 and math.isfinite(_sv_cand):
                _num_scale = _sv_cand
                _scale_label = "%" if abs(_sv_cand - 0.01) < 1e-12 else tu_clean
        except ValueError:
            _num_scale = None
    if _num_scale is not None:
        if isinstance(val, pint.Quantity) and val.dimensionless:
            raw_p = val.to(get_ureg().dimensionless).magnitude
            if isinstance(raw_p, np.ndarray) and np.issubdtype(raw_p.dtype, np.number):
                arr_p = (raw_p / _num_scale).tolist()
                u_tex_p = "\\%" if _scale_label == "%" else _scale_label
                return arr_p, _matrix_to_text(arr_p, precision), _scale_label, f"{_matrix_to_latex(arr_p, precision)}{u_tex_p}"
            if np.isscalar(raw_p) and not isinstance(raw_p, (bool, complex)):
                fmag = float(raw_p) / _num_scale
                disp = _format_scalar(fmag, precision)
                val_tex = _scalar_to_latex(fmag, precision)
                u_tex_p = "\\%" if _scale_label == "%" else f"\\,{_scale_label}"
                return fmag, disp, _scale_label, f"{val_tex}{u_tex_p}"
        elif isinstance(val, (int, float, np.number)) and not isinstance(val, (bool, complex)):
            fmag = float(val) / _num_scale
            disp = _format_scalar(fmag, precision)
            val_tex = _scalar_to_latex(fmag, precision)
            u_tex_p = "\\%" if _scale_label == "%" else f"\\,{_scale_label}"
            return fmag, disp, _scale_label, f"{val_tex}{u_tex_p}"
        elif isinstance(val, np.ndarray) and np.issubdtype(val.dtype, np.number):
            arr_p = (val / _num_scale).tolist()
            u_tex_p = "\\%" if _scale_label == "%" else _scale_label
            return arr_p, _matrix_to_text(arr_p, precision), _scale_label, f"{_matrix_to_latex(arr_p, precision)}{u_tex_p}"

    if isinstance(val, pint.Quantity):
        # Handle scaled Mathcad unitOverride like "(10)**(-34) * (kg * (m)**(2)) / (s)" or "((1) * 0.01)"
        if target_unit and any(ch in target_unit for ch in ("(", "**", "10^", "%")):
            try:
                scale_q = _eval_ast_expr(preprocess_expression(target_unit, set()), env or {}, set())
                if isinstance(scale_q, pint.Quantity):
                    ratio = (val / scale_q).to(get_ureg().dimensionless).magnitude
                    fmag = float(ratio)
                    disp = _format_scalar(fmag, precision)
                    val_tex = _scalar_to_latex(fmag, precision)
                    return fmag, disp, target_unit, f"{val_tex}\\,{target_unit}"
                if val.dimensionless and isinstance(scale_q, (int, float, np.number)) and not isinstance(scale_q, bool):
                    sv = float(scale_q)
                    if sv != 0.0 and math.isfinite(sv):
                        fmag = float(val.to(get_ureg().dimensionless).magnitude) / sv
                        disp = _format_scalar(fmag, precision)
                        val_tex = _scalar_to_latex(fmag, precision)
                        return fmag, disp, target_unit, f"{val_tex}\\,{target_unit}"
            except Exception:
                pass
        q = simplify_quantity(val, target_unit, si_base_default=si_base_default, unit_system=unit_system)
        u_short = format_unit_short(q.units)
        u_tex = unit_to_latex(q.units)
        mag = q.magnitude
        if isinstance(mag, np.ndarray):
            if np.iscomplexobj(mag):
                if _is_negligible_complex_array(mag):
                    mag = np.real(mag).astype(float)
                else:
                    nested_json = _complex_ndarray_to_nested(mag)
                    raw_nested = mag.tolist()
                    disp = _matrix_to_text(raw_nested, precision)
                    m_tex = _matrix_to_latex(raw_nested, precision)
                    full_tex = f"{m_tex}\\,{u_tex}" if u_tex else m_tex
                    return nested_json, disp, u_short, full_tex
            arr_list = mag.tolist()
            disp = _matrix_to_text(arr_list, precision)
            m_tex = _matrix_to_latex(arr_list, precision)
            full_tex = f"{m_tex}\\,{u_tex}" if u_tex else m_tex
            return arr_list, disp, u_short, full_tex
        if isinstance(mag, (complex, np.complexfloating)):
            mag_c = complex(mag)
            re_s = _format_scalar(mag_c.real, precision)
            im_s = _format_scalar(abs(mag_c.imag), precision)
            sign = "+" if mag_c.imag >= 0 else "-"
            disp = f"{re_s} {sign} {im_s}i"
            full_tex = f"({disp})\\,{u_tex}" if u_tex else disp
            return {"real": mag_c.real, "imag": mag_c.imag}, disp, u_short, full_tex
        fmag = float(mag)
        disp = _format_scalar(fmag, precision)
        val_tex = _scalar_to_latex(fmag, precision)
        full_tex = f"{val_tex}\\,{u_tex}" if u_tex else val_tex
        return fmag, disp, u_short, full_tex

    if isinstance(val, (complex, np.complexfloating)):
        val_c = complex(val)
        re_s = _format_scalar(val_c.real, precision)
        im_s = _format_scalar(abs(val_c.imag), precision)
        sign = "+" if val_c.imag >= 0 else "-"
        disp = f"{re_s} {sign} {im_s}i"
        return {"real": val_c.real, "imag": val_c.imag}, disp, "", disp

    if isinstance(val, np.ndarray):
        if np.iscomplexobj(val):
            if _is_negligible_complex_array(val):
                val = np.real(val).astype(float)
            else:
                nested_json = _complex_ndarray_to_nested(val)
                raw_nested = val.tolist()
                return nested_json, _matrix_to_text(raw_nested, precision), "", _matrix_to_latex(raw_nested, precision)
        if np.issubdtype(val.dtype, np.number):
            arr_list = val.tolist()
            return arr_list, _matrix_to_text(arr_list, precision), "", _matrix_to_latex(arr_list, precision)
        def _to_nested(x: Any) -> Any:
            if isinstance(x, pint.Quantity):
                try:
                    xq = simplify_quantity(
                        x, target_unit, si_base_default=si_base_default, unit_system=unit_system
                    )
                    return _to_nested(xq.magnitude)
                except Exception:
                    if si_base_default:
                        try:
                            xq = simplify_quantity(x, "", si_base_default=True, unit_system=unit_system)
                            return _to_nested(xq.magnitude)
                        except Exception:
                            pass
                    return _to_nested(x.magnitude)
            if isinstance(x, np.ndarray):
                return [_to_nested(el) for el in x.tolist()]
            if isinstance(x, list):
                return [_to_nested(el) for el in x]
            if isinstance(x, np.generic):
                x = x.item()
            if isinstance(x, complex):
                if x.imag == 0.0:
                    return float(x.real)
                return {"real": float(x.real), "imag": float(x.imag)}
            return x
        arr_list = _to_nested(val)
        return arr_list, str(arr_list), target_unit if target_unit else "", str(arr_list)

    if isinstance(val, (list, tuple)):
        def _to_json_nested(x: Any) -> Any:
            if isinstance(x, pint.Quantity):
                try:
                    xq = simplify_quantity(
                        x, target_unit, si_base_default=si_base_default, unit_system=unit_system
                    )
                    return _to_json_nested(xq.magnitude)
                except Exception:
                    return _to_json_nested(x.magnitude)
            if isinstance(x, np.ndarray):
                return [_to_json_nested(el) for el in x.tolist()]
            if isinstance(x, (list, tuple)):
                return [_to_json_nested(el) for el in x]
            if isinstance(x, np.generic):
                x = x.item()
            if isinstance(x, complex):
                if x.imag == 0.0:
                    return float(x.real)
                return {"real": float(x.real), "imag": float(x.imag)}
            return x
        clean_list = _to_json_nested(val)
        return clean_list, str(clean_list), target_unit if target_unit else "", str(clean_list)

    if isinstance(val, bool):
        s = "true" if val else "false"
        return val, s, "", rf"\mathrm{{{s}}}"

    if isinstance(val, (int, float, np.number)):
        fval = float(val)
        if target_unit and target_unit.strip() in ("deg", "°", "grad", "arcmin", "arcsec"):
            try:
                q_ang = get_ureg().Quantity(fval, "rad").to(normalize_unit_expr(target_unit))
                fmag = float(q_ang.magnitude)
                disp = _format_scalar(fmag, precision)
                u_short = format_unit_short(q_ang.units)
                return fmag, disp, u_short, f"{_scalar_to_latex(fmag, precision)}\\,{unit_to_latex(q_ang.units)}"
            except Exception:
                pass
        if target_unit and any(ch in target_unit for ch in ("(", "**", "10^", "%")):
            try:
                scale_raw = _eval_ast_expr(preprocess_expression(target_unit, set()), env or {}, set())
                if isinstance(scale_raw, pint.Quantity) and scale_raw.dimensionless:
                    scale_v = float(scale_raw.to(get_ureg().dimensionless).magnitude)
                elif isinstance(scale_raw, (int, float, np.number)) and not isinstance(scale_raw, bool):
                    scale_v = float(scale_raw)
                else:
                    scale_v = 0.0
                if scale_v != 0.0 and math.isfinite(scale_v):
                    fmag = fval / scale_v
                    disp = _format_scalar(fmag, precision)
                    val_tex = _scalar_to_latex(fmag, precision)
                    return fmag, disp, target_unit, f"{val_tex}\\,{target_unit}"
            except Exception:
                pass
        disp = _format_scalar(fval, precision)
        return fval, disp, "", _scalar_to_latex(fval, precision)

    if isinstance(val, sp.Basic):
        return str(val), str(val), "", sp.latex(val)

    return str(val), str(val), "", rf"\mathrm{{{str(val)}}}"


def _scalar_to_latex(v: float, precision: int) -> str:
    s = _format_scalar(v, precision)
    if "e" in s or "E" in s:
        mant, exp = s.lower().split("e", 1)
        return rf"{mant} \cdot 10^{{{int(exp)}}}"
    return s


def _format_cell_text(x: Any, precision: int) -> str:
    if isinstance(x, (complex, np.complexfloating)):
        re_s = _format_scalar(float(x.real), precision)
        im_s = _format_scalar(abs(float(x.imag)), precision)
        sign = "+" if float(x.imag) >= 0 else "-"
        return f"{re_s} {sign} {im_s}i"
    return _format_scalar(float(x), precision)


def _format_cell_latex(x: Any, precision: int) -> str:
    if isinstance(x, (complex, np.complexfloating)):
        re_s = _scalar_to_latex(float(x.real), precision)
        im_s = _scalar_to_latex(abs(float(x.imag)), precision)
        sign = "+" if float(x.imag) >= 0 else "-"
        return f"{re_s} {sign} {im_s}i"
    return _scalar_to_latex(float(x), precision)


def _matrix_to_text(rows: Any, precision: int) -> str:
    if not isinstance(rows, list):
        return _format_cell_text(rows, precision)
    if rows and not isinstance(rows[0], list):
        if len(rows) > 25000:
            head = ", ".join(_format_cell_text(x, precision) for x in rows[:20])
            tail = ", ".join(_format_cell_text(x, precision) for x in rows[-5:])
            return f"[{head}, ... ({len(rows)} items) ..., {tail}]"
        return "[" + ", ".join(_format_cell_text(x, precision) for x in rows) + "]"
    n_cols = len(rows[0]) if (rows and isinstance(rows[0], list)) else 0
    if len(rows) * max(1, n_cols) > 25000:
        sample_rows = rows[:10]
        body = "; ".join(", ".join(_format_cell_text(x, precision) for x in r[:10]) for r in sample_rows)
        return f"[{body}; ... ({len(rows)}×{n_cols})]"
    return "[" + "; ".join(", ".join(_format_cell_text(x, precision) for x in r) for r in rows) + "]"


def _matrix_to_latex(rows: Any, precision: int) -> str:
    if not isinstance(rows, list):
        return _format_cell_latex(rows, precision)
    if rows and not isinstance(rows[0], list):
        if len(rows) > 25000:
            inner = r" \\ ".join(_format_cell_latex(x, precision) for x in rows[:15]) + r" \\ \vdots \\ " + _format_cell_latex(rows[-1], precision)
            return rf"\begin{{bmatrix}} {inner} \end{{bmatrix}}"
        inner = r" \\ ".join(_format_cell_latex(x, precision) for x in rows)
        return rf"\begin{{bmatrix}} {inner} \end{{bmatrix}}"
    n_cols = len(rows[0]) if (rows and isinstance(rows[0], list)) else 0
    if len(rows) * max(1, n_cols) > 25000:
        sample_rows = rows[:8]
        row_strs = [" & ".join(_format_cell_latex(x, precision) for x in r[:8]) for r in sample_rows]
        return r"\begin{bmatrix} " + r" \\ ".join(row_strs) + r" \\ \vdots \end{bmatrix}"
    row_strs = [" & ".join(_format_cell_latex(x, precision) for x in r) for r in rows]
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
            if isinstance(node.value, str):
                safe_s = node.value.replace("\\", r"\textbackslash ").replace("_", r"\_").replace("%", r"\%")
                return rf'\text{{"{safe_s}"}}'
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
            safe_fn = fn_name.replace("_", r"\_")
            return rf"\mathrm{{{safe_fn}}}\left({args_tex}\right)"
        return ast.unparse(node)

    try:
        return _to_sub(tree)
    except Exception:
        return ""


def _parse_user_function(lhs: str) -> tuple[str, list[str]] | None:
    """Detect function definition like 'M(x)' or 'f(x, y)'."""
    _ic = r"\w\u0300-\u036f\u0483-\u0489\u20d0-\u20ff"
    m = re.match(rf"^([^\W\d][{_ic}]*)\s*\(([^)]+)\)$", lhs.strip(), re.UNICODE)
    if not m:
        return None
    fn_name = m.group(1)
    params = [p.strip() for p in m.group(2).split(",") if p.strip()]
    if all(re.match(rf"^[^\W\d][{_ic}]*$", p, re.UNICODE) for p in params):
        return fn_name, params
    return None


_ISOLATED_EVAL_HOOK: contextvars.ContextVar[Callable[[Worksheet], Worksheet] | None] = contextvars.ContextVar(
    "_openmath_isolated_eval_hook", default=None
)
_ISOLATED_SYMBOLIC_HOOK: contextvars.ContextVar[Callable[[dict[str, Any]], dict[str, Any]] | None] = contextvars.ContextVar(
    "_openmath_isolated_symbolic_hook", default=None
)


@contextlib.contextmanager
def isolated_eval_hook_context(
    hook: Callable[[Worksheet], Worksheet] | None,
    symbolic_hook: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
):
    """Route all `evaluate_worksheet()` and `symbolic_eval_service()` calls through an isolated worker pool."""
    tok_e = _ISOLATED_EVAL_HOOK.set(hook)
    tok_s = _ISOLATED_SYMBOLIC_HOOK.set(symbolic_hook)
    try:
        yield
    finally:
        _ISOLATED_SYMBOLIC_HOOK.reset(tok_s)
        _ISOLATED_EVAL_HOOK.reset(tok_e)


def evaluate_worksheet(worksheet: Worksheet) -> Worksheet:
    """Evaluate all regions in Mathcad order (page, top-to-bottom, left-to-right).

    Returns a new Worksheet copy with `.result` populated on every region.
    When an isolated server worker hook is active in the current context (and we are not
    already inside a child worker process), delegates evaluation to the worker subprocess pool.
    """
    if os.environ.get("OPENMATH_IN_ISOLATED_WORKER") != "1":
        hook = _ISOLATED_EVAL_HOOK.get()
        if hook is not None:
            return hook(worksheet)
    with worksheet_heavy_deadline_context(13.0):
        return _evaluate_worksheet_impl(worksheet)


def _evaluate_worksheet_impl(worksheet: Worksheet) -> Worksheet:
    ws = copy.deepcopy(worksheet)
    precision = ws.page_settings.precision or 4
    origin = int(ws.page_settings.origin or 0)
    si_base_default = (ws.metadata or {}).get("source_format") == "mcdx"
    unit_system = str((ws.metadata or {}).get("unit_system") or "si").lower()
    env = _make_base_env(origin=origin)
    from openmath.engine.iapws_if97 import make_if97_env, props1_si, props_si

    all_exprs = [r.expression or "" for r in ws.regions]
    has_if97 = any("if97_" in e for e in all_exprs)
    if has_if97:
        pa_votes = sum(
            1 for e in all_exprs if "if97_" in e and ("/ (Pa)" in e or "* (Pa)**(-1)" in e)
        )
        mpa_votes = sum(
            1 for e in all_exprs if "if97_" in e and ("/ (MPa)" in e or "* (MPa)**(-1)" in e)
        )
        env.update(make_if97_env(si_units=(pa_votes > mpa_votes)))
    else:
        env.update(make_if97_env(si_units=False))
    env["PropsSI"] = props_si
    env["Props1SI"] = props1_si
    env["_om_int_deadline"] = time.monotonic() + 14.0
    defined_vars: set[str] = set()
    range_vars: set[str] = set()
    errored_vars: dict[str, tuple[str, str]] = {}
    env["_om_range_vars"] = range_vars
    env["__om_errored_vars__"] = errored_vars
    plot_time_used = 0.0

    def _poison_failed_lhs(raw_expr: str, rid: str, err_msg: str) -> None:
        """Invalidate/poison any LHS variable(s) when a definition fails (prevents stale reuse)."""
        if ":=" not in raw_expr:
            return
        lhs_raw_f = canonicalize_identifier(raw_expr.split(":=", 1)[0])
        if not lhs_raw_f:
            return
        targets_f: list[str] = []
        if lhs_raw_f.startswith("matrix(") and lhs_raw_f.endswith(")"):
            for tok_f in re.findall(r"[^\W\d_]\w*", lhs_raw_f):
                if tok_f != "matrix":
                    targets_f.append(tok_f)
        elif "(" in lhs_raw_f:
            fn_f = lhs_raw_f.split("(", 1)[0].strip()
            if fn_f.isidentifier():
                targets_f.append(fn_f)
        elif "[" in lhs_raw_f:
            arr_f = lhs_raw_f.split("[", 1)[0].strip()
            if arr_f.isidentifier():
                targets_f.append(arr_f)
        elif lhs_raw_f.isidentifier():
            targets_f.append(lhs_raw_f)
        for tn in targets_f:
            env.pop(tn, None)
            range_vars.discard(tn)
            errored_vars[tn] = (rid, err_msg)

    _helper_pre_cache: dict[tuple[str, int, tuple[str, ...]], tuple[str, set[str]]] = {}

    def _eval_helper(raw_expr: str, custom_env: dict[str, Any]) -> Any:
        ckey = (raw_expr, len(defined_vars), tuple(custom_env.keys()))
        cached = _helper_pre_cache.get(ckey)
        if cached is not None:
            pre, vars_union = cached
        else:
            vars_union = defined_vars | set(custom_env.keys())
            pre = preprocess_expression(raw_expr, vars_union)
            if len(_helper_pre_cache) > 512:
                _helper_pre_cache.clear()
            _helper_pre_cache[ckey] = (pre, vars_union)
        return _eval_ast_expr(pre, custom_env, vars_union)

    # Evaluate Mathcad global definitions (`≡` / <ml:globalDefine>) first, then spatial order.
    ordered = [
        r
        for _, r in sorted(
            enumerate(ws.regions),
            key=lambda item: (
                0 if item[1].operator == "global_define" else 1,
                item[1].page,
                round(item[1].y, 4),
                round(item[1].x, 2),
                item[0],
            ),
        )
    ]

    for region in ordered:
        if region.kind == "text":
            region.result = EvalResult(ok=True, display_value=region.text)
            continue

        if region.kind == "area":
            region.result = EvalResult(ok=True, display_value=region.area_title or "Area")
            continue

        if region.kind == "control":
            try:
                from openmath.engine.controls import resolve_control_binding

                c_var, c_bound, c_disp, c_unit = resolve_control_binding(region)
                if c_var:
                    env[c_var] = c_bound
                    defined_vars.add(c_var)
                out_val = c_bound.magnitude if isinstance(c_bound, pint.Quantity) else c_bound
                region.result = EvalResult(
                    ok=True,
                    value=out_val,
                    display_value=c_disp,
                    unit=c_unit,
                )
            except Exception as exc:
                region.result = EvalResult(ok=False, error=str(exc))
            continue

        if region.kind == "table":
            def _poison_excel_outputs(err_msg: str) -> None:
                for spec_p in region.excel_outputs:
                    nm_p = (spec_p.get("name") or "").strip()
                    base_p = nm_p.split("[", 1)[0].strip() if "[" in nm_p else nm_p
                    if base_p:
                        env.pop(base_p, None)
                        errored_vars[base_p] = (region.id, err_msg)
                if region.table_name and region.table_name.isidentifier():
                    env.pop(region.table_name, None)
                    errored_vars[region.table_name] = (region.id, err_msg)

            try:
                computed_grid_rows: list[list[Any]] | None = None
                has_grid_formulas = any(
                    isinstance(c, str) and c.strip().startswith("=")
                    for r_row in region.rows
                    for c in r_row
                )

                # Reactive ExcelComponent recalculation:
                # 1) Embedded .xlsx archive with input/output bindings
                if region.excel_xlsx_b64 and (region.excel_inputs or region.excel_outputs):
                    import base64 as _b64
                    from openmath.engine.excel_component import recalculate_embedded_xlsx

                    raw_xlsx = _b64.b64decode(region.excel_xlsx_b64)
                    in_map: dict[str, Any] = {}
                    for inp in region.excel_inputs:
                        cell_spec = (inp.get("cell") or "").strip()
                        sh_spec = (inp.get("sheet") or "").strip()
                        expr_spec = (inp.get("expr") or "").strip()
                        unit_spec = (inp.get("unit") or "").strip()
                        if not cell_spec or not expr_spec:
                            continue
                        key = f"{sh_spec}!{cell_spec}" if (sh_spec and "!" not in cell_spec) else cell_spec
                        val_in = _eval_ast_expr(expr_spec, env, defined_vars)
                        if isinstance(val_in, pint.Quantity) and unit_spec:
                            val_in = val_in.to(unit_spec).magnitude
                        in_map[key] = val_in

                    xl_res = recalculate_embedded_xlsx(raw_xlsx, inputs=in_map, outputs=region.excel_outputs)
                    if xl_res["preview_rows"]:
                        computed_grid_rows = xl_res["preview_rows"]
                        if not has_grid_formulas:
                            region.rows = [[str(c) for c in r] for r in xl_res["preview_rows"]]
                    if xl_res.get("xlsx_b64"):
                        region.excel_xlsx_b64 = xl_res["xlsx_b64"]
                    if xl_res["errors"]:
                        err_joined = "; ".join(xl_res["errors"])
                        _poison_excel_outputs(err_joined)
                        region.result = EvalResult(ok=False, error=err_joined)
                        continue
                    for spec in region.excel_outputs:
                        out_name = (spec.get("name") or "").strip()
                        out_unit = (spec.get("unit") or "").strip()
                        if out_name in xl_res["outputs"]:
                            out_v = xl_res["outputs"][out_name]
                            if out_unit and isinstance(out_v, (int, float, np.number, np.ndarray)):
                                out_v = make_quantity(out_v, out_unit)
                            m_idx_out = re.match(
                                r"^([A-Za-zА-Яа-яЁёΑ-Ωα-ω_][A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_]*)\s*\[\s*([^\]]+)\s*\]$",
                                out_name,
                            )
                            if m_idx_out:
                                arr_nm = m_idx_out.group(1)
                                idx_val = _eval_ast_expr(m_idx_out.group(2), env, defined_vars)
                                env[arr_nm] = _om_prog_setitem(env.get(arr_nm), idx_val, out_v, origin)
                                defined_vars.add(arr_nm)
                                errored_vars.pop(arr_nm, None)
                            else:
                                env[out_name] = out_v
                                defined_vars.add(out_name)
                                errored_vars.pop(out_name, None)

                # 2) Live inline ExcelComponent grid on A4 sheet (formulas `=...` and/or input/output bindings)
                elif has_grid_formulas or region.excel_inputs or region.excel_outputs:
                    from openmath.engine.excel_component import evaluate_grid_excel_component

                    in_map_grid: dict[str, Any] = {}
                    for inp in region.excel_inputs:
                        cell_spec = (inp.get("cell") or "").strip()
                        sh_spec = (inp.get("sheet") or "").strip()
                        expr_spec = (inp.get("expr") or "").strip()
                        unit_spec = (inp.get("unit") or "").strip()
                        if not cell_spec or not expr_spec:
                            continue
                        key = f"{sh_spec}!{cell_spec}" if (sh_spec and "!" not in cell_spec) else cell_spec
                        val_in = _eval_ast_expr(expr_spec, env, defined_vars)
                        if isinstance(val_in, pint.Quantity) and unit_spec:
                            val_in = val_in.to(unit_spec).magnitude
                        elif isinstance(val_in, pint.Quantity):
                            val_in = val_in.magnitude
                        in_map_grid[key] = val_in

                    grid_res = evaluate_grid_excel_component(
                        region.rows,
                        inputs=in_map_grid,
                        outputs=region.excel_outputs,
                    )
                    computed_grid_rows = grid_res["computed_rows"]
                    if grid_res["errors"]:
                        err_joined = "; ".join(grid_res["errors"])
                        _poison_excel_outputs(err_joined)
                        region.result = EvalResult(
                            ok=False,
                            value=computed_grid_rows,
                            error=err_joined,
                        )
                        continue
                    for spec in region.excel_outputs:
                        out_name = (spec.get("name") or "").strip()
                        out_unit = (spec.get("unit") or "").strip()
                        if out_name in grid_res["outputs"]:
                            out_v = grid_res["outputs"][out_name]
                            if out_unit and isinstance(out_v, (int, float, np.number, np.ndarray)):
                                out_v = make_quantity(out_v, out_unit)
                            m_idx_out = re.match(
                                r"^([A-Za-zА-Яа-яЁёΑ-Ωα-ω_][A-Za-zА-Яа-яЁёΑ-Ωα-ω0-9_]*)\s*\[\s*([^\]]+)\s*\]$",
                                out_name,
                            )
                            if m_idx_out:
                                arr_nm = m_idx_out.group(1)
                                idx_val = _eval_ast_expr(m_idx_out.group(2), env, defined_vars)
                                env[arr_nm] = _om_prog_setitem(env.get(arr_nm), idx_val, out_v, origin)
                                defined_vars.add(arr_nm)
                                errored_vars.pop(arr_nm, None)
                            else:
                                env[out_name] = out_v
                                defined_vars.add(out_name)
                                errored_vars.pop(out_name, None)

                # Bind table columns and matrix to environment if table_name is given
                source_rows = computed_grid_rows if computed_grid_rows is not None else region.rows
                if region.table_name:
                    num_rows = []
                    for r in source_rows:
                        row_vals = []
                        for c_idx, cell in enumerate(r):
                            val = float(cell) if isinstance(cell, (int, float)) and not isinstance(cell, bool) else _try_float(cell)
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
                if region.excel_outputs:
                    out_names = ", ".join(o.get("name", "") for o in region.excel_outputs if o.get("name"))
                    region.result = EvalResult(
                        ok=True,
                        value=computed_grid_rows,
                        display_value=f"ExcelComponent: {out_names}",
                    )
                else:
                    region.result = EvalResult(
                        ok=True,
                        value=computed_grid_rows,
                        display_value=f"{len(region.rows)} rows",
                    )
            except Exception as exc:
                _poison_excel_outputs(str(exc))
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
                # Symbolic region (`->`, including `lhs := expr -> solve/substitute/float`)
                if region.operator == "symbolic" or "->" in raw:
                    lhs_assign = ""
                    sym_input = raw
                    if ":=" in raw and raw.index(":=") < raw.index("->"):
                        lhs_part, sym_input = raw.split(":=", 1)
                        lhs_assign = canonicalize_identifier(lhs_part)
                    sym_input = _strip_outer_parens(sym_input)

                    # Fast numeric path for `expr -> [substitute, k == val,] float, N` when RHS evaluates directly in Python env
                    num_direct = None
                    direct_float_prec: int | None = None
                    if "->" in sym_input and "==" not in sym_input.split("->", 1)[0]:
                        body_s, mod_s = sym_input.split("->", 1)
                        body_s = _strip_outer_parens(body_s)
                        mod_low = mod_s.strip().lower()
                        float_m = re.search(r"\bfloat\s*,\s*(\d+)", mod_s, re.IGNORECASE)
                        if float_m:
                            direct_float_prec = max(1, min(15, int(float_m.group(1))))
                        if not mod_low or "float" in mod_low or mod_low.startswith("substitute") or mod_low.startswith("explicit"):
                            try:
                                eval_env = dict(env)
                                eval_vars = set(defined_vars)
                                for tok in [t.strip() for t in mod_s.split(",") if t.strip()]:
                                    if "==" in tok:
                                        sk, sv = tok.split("==", 1)
                                        sk_n = canonicalize_identifier(sk)
                                        eval_env[sk_n] = _eval_ast_expr(
                                            preprocess_expression(sv.strip(), eval_vars), eval_env, eval_vars
                                        )
                                        eval_vars.add(sk_n)
                                num_direct = _eval_ast_expr(
                                    preprocess_expression(body_s.strip(), eval_vars), eval_env, eval_vars
                                )
                            except Exception:
                                num_direct = None

                    if num_direct is not None:
                        val_store = num_direct
                        if lhs_assign:
                            idx_sym = re.match(r"^([^\W\d_]\w*)\s*\[([^\]]+)\]$", lhs_assign)
                            if idx_sym:
                                a_name = idx_sym.group(1)
                                pos = int(round(float(_strip_if_dimensionless(_eval_ast_expr(preprocess_expression(idx_sym.group(2), defined_vars), env, defined_vars))))) - int(env.get("ORIGIN", origin))
                                existing = env.get(a_name)
                                cur_list = list(existing.ravel()) if isinstance(existing, np.ndarray) else []
                                while len(cur_list) <= pos:
                                    cur_list.append(0.0)
                                cur_list[pos] = float(val_store.magnitude) if isinstance(val_store, pint.Quantity) else val_store
                                env[a_name] = np.array(cur_list, dtype=float if all(isinstance(x, (int, float)) for x in cur_list) else object)
                                defined_vars.add(a_name)
                            else:
                                env[lhs_assign] = val_store
                                defined_vars.add(lhs_assign)
                        eff_prec = direct_float_prec if direct_float_prec is not None else precision
                        jval, disp, u_short, res_tex = _format_value(
                            val_store, region.result_unit, eff_prec, env, si_base_default=si_base_default, unit_system=unit_system
                        )
                        region.result = EvalResult(
                            ok=True,
                            value=jval,
                            display_value=disp,
                            unit=u_short,
                            symbolic_latex=res_tex,
                            latex=region.latex or expr_to_latex(raw),
                        )
                        continue

                    fn_sym_m = re.match(r"^([^\W\d_]\w*)\s*\(([^)]+)\)$", lhs_assign)
                    fn_sym_params = (
                        [canonicalize_identifier(p) for p in fn_sym_m.group(2).split(",") if p.strip()]
                        if fn_sym_m
                        else []
                    )
                    sym_str, sym_tex, sym_num, sym_raw = _eval_symbolic_full(
                        sym_input,
                        env,
                        implicit_solve_var=lhs_assign if (lhs_assign and "[" not in lhs_assign and "(" not in lhs_assign) else "",
                        skip_vars=set(fn_sym_params),
                    )
                    out_val: Any = sym_str
                    out_disp = sym_str
                    out_unit = ""
                    if fn_sym_m and isinstance(sym_raw, (sp.Basic, list)):
                        fn_name_s = fn_sym_m.group(1)

                        def _make_sym_fn(expr_obj: Any, p_names: list[str]):
                            p_syms = [sp.Symbol(p) for p in p_names]
                            # Pre-compile fast numeric callable via sp.lambdify for scalar/complex symbolic functions
                            _fast_lam = None
                            if (
                                isinstance(expr_obj, sp.Basic)
                                and not expr_obj.has(sp.Heaviside)
                                and expr_obj.free_symbols.issubset(set(p_syms))
                            ):
                                try:
                                    _fast_lam = sp.lambdify(p_syms, expr_obj, modules=[{"Abs": abs}, "cmath", "numpy"])
                                except Exception:
                                    _fast_lam = None

                            def _eval_one_sym(item_obj: sp.Basic, sub_d: dict[sp.Symbol, Any]) -> Any:
                                ev_s = item_obj.subs(sub_d)
                                if ev_s.has(sp.Heaviside):
                                    ev_s = ev_s.replace(
                                        sp.Heaviside,
                                        lambda arg, *rest: sp.Integer(1) if arg == 0 else sp.Heaviside(arg, 1),
                                    )
                                c = complex(ev_s.evalf())
                                return float(c.real) if abs(c.imag) < 1e-10 else c

                            def _sym_callable(*call_args: Any) -> Any:
                                if _fast_lam is not None and len(call_args) == len(p_syms):
                                    if all(
                                        isinstance(a, (int, float, complex, np.number))
                                        and not isinstance(a, bool)
                                        for a in call_args
                                    ):
                                        try:
                                            v_fast = _fast_lam(*call_args)
                                            if isinstance(v_fast, (complex, np.complexfloating)):
                                                return float(v_fast.real) if abs(float(v_fast.imag)) < 1e-10 else complex(v_fast)
                                            return float(v_fast)
                                        except Exception:
                                            pass
                                sub_d: dict[sp.Symbol, Any] = {}
                                free_all: set[sp.Symbol] = set()
                                if isinstance(expr_obj, list):
                                    for _it in expr_obj:
                                        if isinstance(_it, sp.Basic):
                                            free_all.update(_it.free_symbols)
                                elif isinstance(expr_obj, sp.Basic):
                                    free_all.update(expr_obj.free_symbols)
                                cur_origin = int(env.get("ORIGIN", 0))
                                for pn_s, ps, av in zip(p_names, p_syms, call_args):
                                    raw_av = av.magnitude if isinstance(av, pint.Quantity) else av
                                    if isinstance(raw_av, np.ndarray):
                                        idx_pat = re.compile(rf"^{re.escape(pn_s)}__idx_(\d+)_(\d+)$")
                                        idx1_pat = re.compile(rf"^{re.escape(pn_s)}__idx_(\d+)$")
                                        has_idx_ref = any(idx_pat.match(str(fs)) or idx1_pat.match(str(fs)) for fs in free_all)
                                        if not has_idx_ref:
                                            if ps in free_all and (raw_av.ndim == 1 or (raw_av.ndim == 2 and 1 in raw_av.shape)):
                                                # Elementwise evaluation for 1D/column vector inputs (e.g. `Fp(nx)`)
                                                arg_i = p_names.index(pn_s)
                                                flat_res = [
                                                    _sym_callable(*(el if j_a == arg_i else call_args[j_a] for j_a in range(len(call_args))))
                                                    for el in raw_av.ravel()
                                                ]
                                                out_arr = np.array(
                                                    flat_res,
                                                    dtype=complex if any(isinstance(v, complex) for v in flat_res) else float,
                                                )
                                                return out_arr.reshape(raw_av.shape)
                                            continue
                                        flat_av = raw_av.ravel()
                                        for fs in free_all:
                                            m_idx = idx_pat.match(str(fs))
                                            if m_idx:
                                                ri = int(m_idx.group(1)) - cur_origin
                                                ci = int(m_idx.group(2)) - cur_origin
                                                sub_d[fs] = sp.Float(float(raw_av[ri, ci]))
                                            else:
                                                m_idx1 = idx1_pat.match(str(fs))
                                                if m_idx1:
                                                    ri = int(m_idx1.group(1)) - cur_origin
                                                    el_v = flat_av[ri]
                                                    if isinstance(el_v, (complex, np.complexfloating)):
                                                        sub_d[fs] = sp.Float(float(el_v.real)) + sp.I * sp.Float(float(el_v.imag))
                                                    else:
                                                        sub_d[fs] = sp.Float(float(el_v))
                                    elif isinstance(av, pint.Quantity):
                                        sub_d[ps] = sp.Float(float(av.to_base_units().magnitude))
                                    elif isinstance(av, complex):
                                        sub_d[ps] = sp.sympify(av)
                                    else:
                                        sub_d[ps] = sp.Float(float(av))
                                if isinstance(expr_obj, list):
                                    vals_out = [_eval_one_sym(it, sub_d) for it in expr_obj]
                                    return np.array(
                                        vals_out,
                                        dtype=complex if any(isinstance(v, complex) for v in vals_out) else float,
                                    )
                                return _eval_one_sym(expr_obj, sub_d)

                            _sym_callable._om_sym_expr = expr_obj  # type: ignore[attr-defined]
                            _sym_callable._om_sym_params = list(p_names)  # type: ignore[attr-defined]
                            return _sym_callable

                        env[fn_name_s] = _make_sym_fn(sym_raw, fn_sym_params)
                        defined_vars.add(fn_name_s)
                    if sym_num is not None:
                        stored_v: Any = sym_num
                        # Convert dimensionless radian solution to deg if unitOverride requests angle unit
                        if isinstance(sym_num, (int, float)) and region.result_unit.strip() in ("deg", "°"):
                            stored_v = get_ureg().Quantity(float(sym_num), "rad")
                            jval, disp, u_short, _ = _format_value(
                                stored_v, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                            )
                            out_val, out_disp, out_unit = jval, disp, u_short
                        else:
                            out_val = sym_num.tolist() if isinstance(sym_num, np.ndarray) else sym_num
                            out_disp = _format_scalar(float(sym_num), precision) if isinstance(sym_num, (int, float)) else str(out_val)
                        if lhs_assign and "[" not in lhs_assign and "(" not in lhs_assign:
                            if isinstance(stored_v, list):
                                stored_v = np.array(stored_v)
                            env[lhs_assign] = stored_v
                            defined_vars.add(lhs_assign)
                            errored_vars.pop(lhs_assign, None)
                    elif lhs_assign and "[" not in lhs_assign and "(" not in lhs_assign and isinstance(sym_raw, list) and len(sym_raw) == 0:
                        # Empty symbolic solution set (e.g. assume excluded all roots): never leave stale or false scalar
                        env.pop(lhs_assign, None)
                        errored_vars[lhs_assign] = (region.id, "Symbolic solve returned empty solution set under assume constraints")
                    region.result = EvalResult(
                        ok=True,
                        value=out_val,
                        display_value=out_disp,
                        unit=out_unit,
                        symbolic_latex=sym_tex,
                        latex=region.latex or expr_to_latex(raw),
                    )
                    continue

                # Split definition vs evaluation
                if ":=" in raw:
                    lhs_raw, rhs_raw = raw.split(":=", 1)
                    lhs = canonicalize_identifier(lhs_raw)
                    rhs = rhs_raw.strip()
                    # Check trailing '=' in define_eval (e.g. "sigma := M / W =")
                    inline_eval = region.operator == "define_eval"
                    if rhs.endswith("=") and not rhs.endswith("==") and not rhs.endswith("<=") and not rhs.endswith(">="):
                        rhs = rhs[:-1].strip()
                        inline_eval = True

                    # Destructuring matrix assignment: matrix([[a1, a2], [b1, b2]]) := M
                    # Also supports range-indexed targets: matrix([[a[i]], [b[i]]]) := matrix([[x[0, i]], [x[1, i]]])
                    if lhs.startswith("matrix(") and lhs.endswith(")"):
                        lhs_ast = ast.parse(lhs, mode="eval").body
                        has_sub_lhs = any(isinstance(n, ast.Subscript) for n in ast.walk(lhs_ast))
                        if has_sub_lhs and isinstance(lhs_ast, ast.Call) and lhs_ast.args and isinstance(lhs_ast.args[0], ast.List):
                            sub_targets: list[tuple[int, int, str, str]] = []
                            lhs_ivar: str | None = None
                            for r_i, row_node in enumerate(lhs_ast.args[0].elts):
                                if isinstance(row_node, ast.List):
                                    for c_i, cell_node in enumerate(row_node.elts):
                                        if isinstance(cell_node, ast.Subscript) and isinstance(cell_node.value, ast.Name):
                                            tname = canonicalize_identifier(cell_node.value.id)
                                            idx_src = ast.unparse(cell_node.slice).strip()
                                            sub_targets.append((r_i, c_i, tname, idx_src))
                                            if lhs_ivar is None:
                                                for tok in re.findall(r"[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*", idx_src):
                                                    if tok in env and isinstance(env[tok], (np.ndarray, list, tuple)):
                                                        lhs_ivar = tok
                                                        break
                            orig = int(env.get("ORIGIN", 0))
                            pre_rhs = preprocess_expression(rhs, defined_vars | ({lhs_ivar} if lhs_ivar else set()))
                            rng_seq = list(np.asarray(env[lhs_ivar]).ravel()) if lhs_ivar is not None else [None]
                            last_rv_val: Any = None
                            for iv in rng_seq:
                                le_d = dict(env)
                                if lhs_ivar is not None and iv is not None:
                                    le_d[lhs_ivar] = int(round(float(iv))) if float(iv).is_integer() else float(iv)
                                rhs_v = _eval_ast_expr(pre_rhs, le_d, defined_vars | ({lhs_ivar} if lhs_ivar else set()))
                                last_rv_val = rhs_v
                                rhs_u_d = rhs_v.units if isinstance(rhs_v, pint.Quantity) else None
                                rhs_a_d = np.asarray(rhs_v.magnitude if isinstance(rhs_v, pint.Quantity) else rhs_v)
                                for r_i, c_i, tname, idx_src in sub_targets:
                                    pos_v = _eval_ast_expr(preprocess_expression(idx_src, defined_vars | ({lhs_ivar} if lhs_ivar else set())), le_d, defined_vars)
                                    pos_i = int(round(float(pos_v.magnitude if isinstance(pos_v, pint.Quantity) else pos_v))) - orig
                                    el = rhs_a_d[r_i, c_i] if rhs_a_d.ndim == 2 else rhs_a_d.ravel()[r_i]
                                    if isinstance(el, np.generic):
                                        el = el.item()
                                    val_item = get_ureg().Quantity(el, rhs_u_d) if rhs_u_d is not None else el
                                    env[tname] = _om_prog_setitem(env.get(tname), pos_i + orig, val_item, orig)
                                    defined_vars.add(tname)
                                    range_vars.discard(tname)
                            jval, disp, u_short, res_tex = _format_value(last_rv_val, region.result_unit, precision, env)
                            region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                            continue
                        pre_rhs = preprocess_expression(rhs, defined_vars)
                        rhs_val = _eval_ast_expr(pre_rhs, env, defined_vars)
                        rhs_u = rhs_val.units if isinstance(rhs_val, pint.Quantity) else None
                        rhs_arr = np.asarray(rhs_val.magnitude if isinstance(rhs_val, pint.Quantity) else rhs_val)
                        if isinstance(lhs_ast, ast.Call) and lhs_ast.args and isinstance(lhs_ast.args[0], ast.List):
                            for r_i, row_node in enumerate(lhs_ast.args[0].elts):
                                if isinstance(row_node, ast.List):
                                    for c_i, cell_node in enumerate(row_node.elts):
                                        if isinstance(cell_node, ast.Name):
                                            vname = canonicalize_identifier(cell_node.id)
                                            el = rhs_arr[r_i, c_i] if rhs_arr.ndim == 2 else rhs_arr[r_i]
                                            if isinstance(el, np.generic):
                                                el = el.item()
                                            env[vname] = get_ureg().Quantity(el, rhs_u) if rhs_u is not None else el
                                            defined_vars.add(vname)
                        jval, disp, u_short, res_tex = _format_value(rhs_val, region.result_unit, precision, env)
                        region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                        continue

                    # Column/row slice definition: matcol(M, k) := expr or matrow(M, k) := expr (scalar or range k)
                    mc_m = re.match(
                        r"^(matcol|matrow)\s*\(\s*([A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*)\s*,\s*([^)]+)\)$",
                        lhs,
                    )
                    if mc_m:
                        slice_kind = mc_m.group(1)
                        arr_name = mc_m.group(2)
                        idx_expr = mc_m.group(3).strip()
                        orig = int(env.get("ORIGIN", 0))
                        setter = _om_prog_setcol if slice_kind == "matcol" else _om_prog_setrow
                        ivar = None
                        if idx_expr in env and isinstance(env[idx_expr], (np.ndarray, list, tuple)):
                            ivar = idx_expr
                        else:
                            for tok in re.findall(r"[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*", idx_expr):
                                if tok in env and isinstance(env[tok], (np.ndarray, list, tuple)):
                                    ivar = tok
                                    break
                        if ivar is not None:
                            rng_vals = list(np.asarray(env[ivar]).ravel())
                            cur_arr = env.get(arr_name)
                            pre_idx = preprocess_expression(idx_expr, defined_vars | {ivar})
                            pre_rhs = preprocess_expression(rhs, defined_vars | {ivar, arr_name})
                            for rv in rng_vals:
                                le = dict(env)
                                le[ivar] = rv
                                if cur_arr is not None:
                                    le[arr_name] = cur_arr
                                pos_v = _eval_ast_expr(pre_idx, le, defined_vars | {ivar})
                                val_k = _eval_ast_expr(pre_rhs, le, defined_vars | {ivar, arr_name})
                                cur_arr = setter(cur_arr, pos_v, val_k, orig)
                            env[arr_name] = cur_arr
                            defined_vars.add(arr_name)
                        else:
                            pos_v = _eval_ast_expr(preprocess_expression(idx_expr, defined_vars), env, defined_vars)
                            val_k = _eval_ast_expr(preprocess_expression(rhs, defined_vars | {arr_name}), env, defined_vars | {arr_name})
                            env[arr_name] = setter(env.get(arr_name), pos_v, val_k, orig)
                            defined_vars.add(arr_name)
                        jval, disp, u_short, res_tex = _format_value(env[arr_name], region.result_unit, precision, env)
                        region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                        continue

                    # Indexed vector/matrix definition using range variables: X[i] := expr, (tEL1)[i] := expr, Data[i + N] := expr, or M[i, j] := expr
                    idx_m = re.match(r"^\(?([^\W\d_]\w*)\)?\s*\[([^\]]+)\]$", lhs)
                    if idx_m:
                        arr_name = idx_m.group(1)
                        range_vars.discard(arr_name)
                        idx_exprs = [s.strip() for s in idx_m.group(2).split(",")]
                        orig = int(env.get("ORIGIN", 0))
                        if len(idx_exprs) == 1:
                            idx_expr = idx_exprs[0]
                            def _is_range_like(v: Any) -> bool:
                                raw_v = v.magnitude if isinstance(v, pint.Quantity) else v
                                return isinstance(raw_v, (np.ndarray, list, tuple))

                            ivar = None
                            if idx_expr in env and _is_range_like(env[idx_expr]):
                                ivar = idx_expr
                            else:
                                for tok in re.findall(r"[^\W\d_]\w*", idx_expr):
                                    if tok in env and _is_range_like(env[tok]):
                                        ivar = tok
                                        break
                            if ivar is not None:
                                rng_raw = env[ivar]
                                if isinstance(rng_raw, pint.Quantity):
                                    rng = rng_raw.to(get_ureg().dimensionless).magnitude if rng_raw.dimensionless else rng_raw.magnitude
                                else:
                                    rng = rng_raw
                                rng = np.asarray(rng).ravel()
                                existing = env.get(arr_name)
                                buf: dict[int, Any] = {}
                                if isinstance(existing, pint.Quantity) and isinstance(existing.magnitude, np.ndarray):
                                    for k_i, v_i in enumerate(existing.magnitude.ravel()):
                                        v_s = v_i.item() if isinstance(v_i, np.generic) else v_i
                                        buf[k_i] = get_ureg().Quantity(v_s, existing.units)
                                elif isinstance(existing, np.ndarray):
                                    for k_i, v_i in enumerate(existing.ravel()):
                                        buf[k_i] = v_i
                                common_u = None
                                has_str = False
                                has_nested = False
                                has_complex = False
                                range_vals_list: list[Any] = []
                                pre_idx = preprocess_expression(idx_expr, defined_vars | {ivar})
                                pre_rhs_i = preprocess_expression(rhs, defined_vars | {ivar})
                                idx_tree = ast.parse(pre_idx, mode="eval")
                                rhs_tree_i = ast.parse(pre_rhs_i, mode="eval")
                                use_fast_rhs = (
                                    not any(k in pre_rhs_i for k in ("summation(", "mproduct(", "integrate(", "diff("))
                                    and _RNG_CALL_RE.search(pre_rhs_i) is None
                                )
                                dv_i = defined_vars | {ivar, arr_name}

                                # Vectorized NumPy fast path for large non-recurrent 1D range assignments (e.g. N=15000)
                                # Also supports outer `summation(body, k, lo, hi)` over a small index range on large 1D vectors.
                                rng_arr = np.asarray(rng)
                                rhs_refs_arr = arr_name in set(re.findall(r"[^\W\d_]\w*", pre_rhs_i))
                                is_vec_sum = (
                                    isinstance(rhs_tree_i.body, ast.Call)
                                    and isinstance(rhs_tree_i.body.func, ast.Name)
                                    and rhs_tree_i.body.func.id == "summation"
                                    and len(rhs_tree_i.body.args) == 4
                                    and isinstance(rhs_tree_i.body.args[1], ast.Name)
                                    and rhs_tree_i.body.args[1].id != ivar
                                    and not any(k in pre_rhs_i for k in ("mproduct(", "integrate(", "diff("))
                                )
                                if (
                                    (use_fast_rhs or is_vec_sum)
                                    and not rhs_refs_arr
                                    and idx_expr.strip() == ivar
                                    and rng_arr.ndim == 1
                                    and rng_arr.size >= 32
                                    and np.issubdtype(rng_arr.dtype, np.number)
                                ):
                                    try:
                                        rng_int = np.rint(rng_arr).astype(int)
                                        positions = rng_int - orig
                                        if np.all(positions >= 0):
                                            if int(np.max(positions)) > _MAX_RANGE_ASSIGN_INDEX:
                                                raise MemoryError("1D range assignment index exceeds safety limit")
                                            le_vec = dict(env)
                                            # Use IEEE-754 float64 for arithmetic (Mathcad has no int64 wrap-around);
                                            # ast.Subscript converts ndarray indices back via rint().astype(int).
                                            le_vec[ivar] = rng_int.astype(np.float64)
                                            le_vec["__vectorize_mode__"] = True
                                            if is_vec_sum:
                                                sum_call = rhs_tree_i.body
                                                assert isinstance(sum_call, ast.Call) and isinstance(sum_call.args[1], ast.Name)
                                                sum_idx_nm = sum_call.args[1].id
                                                body_names = {n.id for n in ast.walk(sum_call.args[0]) if isinstance(n, ast.Name)}
                                                lo_names = {n.id for n in ast.walk(sum_call.args[2]) if isinstance(n, ast.Name)}
                                                if (
                                                    isinstance(sum_call.args[3], ast.Name)
                                                    and sum_call.args[3].id == ivar
                                                    and ivar not in body_names
                                                    and ivar not in lo_names
                                                ):
                                                    # O(n) prefix-sum fast path for `T[i] := summation(f(j), j, lo, i)`
                                                    sum_lo = int(round(float(_strip_if_dimensionless(_eval_parsed_ast(ast.Expression(sum_call.args[2]), env, dv_i)))))
                                                    max_hi = int(np.max(rng_int))
                                                    min_hi = int(np.min(rng_int))
                                                    if min_hi >= sum_lo and 0 <= (max_hi - sum_lo) <= 50_000:
                                                        sum_body_expr = ast.Expression(sum_call.args[0])
                                                        dv_sum = dv_i | {sum_idx_nm}
                                                        k_span = np.arange(sum_lo, max_hi + 1, dtype=np.float64)
                                                        le_pref = dict(env)
                                                        le_pref[sum_idx_nm] = k_span
                                                        le_pref["__vectorize_mode__"] = True
                                                        terms_raw = None
                                                        try:
                                                            tv = _eval_parsed_ast(sum_body_expr, le_pref, dv_sum)
                                                            tv_u = tv.units if isinstance(tv, pint.Quantity) else None
                                                            tv_m = tv.magnitude if isinstance(tv, pint.Quantity) else tv
                                                            if isinstance(tv_m, np.ndarray) and tv_m.size == k_span.size and tv_m.dtype != object:
                                                                csum = np.cumsum(tv_m.ravel())
                                                                picked = csum[rng_int - sum_lo]
                                                                terms_raw = get_ureg().Quantity(picked, tv_u) if tv_u is not None else picked
                                                        except Exception:
                                                            terms_raw = None
                                                        if terms_raw is None:
                                                            le_lin = dict(env)
                                                            acc_lin: Any = None
                                                            pref_list: list[Any] = []
                                                            for k_val in range(sum_lo, max_hi + 1):
                                                                le_lin[sum_idx_nm] = k_val
                                                                t_k = _eval_parsed_ast(sum_body_expr, le_lin, dv_sum)
                                                                acc_lin = t_k if acc_lin is None else (acc_lin + t_k)
                                                                pref_list.append(acc_lin)
                                                            picked_items = [pref_list[int(hi_v) - sum_lo] for hi_v in rng_int]
                                                            if picked_items and isinstance(picked_items[0], pint.Quantity):
                                                                u_p = picked_items[0].units
                                                                terms_raw = get_ureg().Quantity(
                                                                    np.array([float(el.to(u_p).magnitude) for el in picked_items], dtype=float),
                                                                    u_p,
                                                                )
                                                            else:
                                                                has_pc = any(isinstance(el, (complex, np.complexfloating)) for el in picked_items)
                                                                terms_raw = np.array(picked_items, dtype=complex if has_pc else float)
                                                        vec_val = terms_raw
                                                    else:
                                                        raise RuntimeError("Prefix summation range out of fast-path bounds")
                                                else:
                                                    sum_lo = int(round(float(_strip_if_dimensionless(_eval_parsed_ast(ast.Expression(sum_call.args[2]), env, dv_i)))))
                                                    sum_hi = int(round(float(_strip_if_dimensionless(_eval_parsed_ast(ast.Expression(sum_call.args[3]), env, dv_i)))))
                                                    if 0 <= (sum_hi - sum_lo) <= 512:
                                                        sum_body_expr = ast.Expression(sum_call.args[0])
                                                        dv_sum = dv_i | {sum_idx_nm}
                                                        acc_vec: Any = None
                                                        for k_sum in range(sum_lo, sum_hi + 1):
                                                            le_vec[sum_idx_nm] = k_sum
                                                            term_v = _eval_parsed_ast(sum_body_expr, le_vec, dv_sum)
                                                            acc_vec = term_v if acc_vec is None else (acc_vec + term_v)
                                                        vec_val = acc_vec if acc_vec is not None else np.zeros(rng_arr.size, dtype=float)
                                                    else:
                                                        raise RuntimeError("Summation range too large for vectorized fast path")
                                            else:
                                                vec_val = _eval_parsed_ast(rhs_tree_i, le_vec, dv_i)
                                            vec_u = vec_val.units if isinstance(vec_val, pint.Quantity) else None
                                            vec_raw = vec_val.magnitude if isinstance(vec_val, pint.Quantity) else vec_val
                                            if isinstance(vec_raw, (int, float, np.number, complex)):
                                                vec_np = np.full(rng_arr.size, vec_raw)
                                            elif isinstance(vec_raw, np.ndarray) and vec_raw.size == rng_arr.size and vec_raw.dtype != object:
                                                vec_np = vec_raw.ravel()
                                            else:
                                                vec_np = None
                                            if vec_np is not None:
                                                max_pos_v = max(int(np.max(positions)), max(buf.keys()) if buf else -1)
                                                buf_has_complex = any(
                                                    isinstance(
                                                        bv.magnitude if isinstance(bv, pint.Quantity) else bv,
                                                        (complex, np.complexfloating),
                                                    )
                                                    for bv in buf.values()
                                                )
                                                out_dtype = complex if (np.iscomplexobj(vec_np) or buf_has_complex) else float
                                                base_mags = np.zeros(max_pos_v + 1, dtype=out_dtype)
                                                for bk, bv in buf.items():
                                                    if vec_u is not None and isinstance(bv, pint.Quantity):
                                                        base_mags[bk] = bv.to(vec_u).magnitude
                                                    else:
                                                        base_mags[bk] = bv.magnitude if isinstance(bv, pint.Quantity) else bv
                                                base_mags[positions] = vec_np
                                                out_vec: Any = get_ureg().Quantity(base_mags, vec_u) if vec_u is not None else base_mags
                                                disp_vec: Any = get_ureg().Quantity(vec_np, vec_u) if vec_u is not None else vec_np
                                                env[arr_name] = out_vec
                                                defined_vars.add(arr_name)
                                                jval, disp, u_short, res_tex = _format_value(
                                                    disp_vec, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                                                )
                                                region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                                                continue
                                    except MemoryError:
                                        raise
                                    except Exception:
                                        pass

                                le = dict(env)
                                arr_was_callable = callable(existing)
                                # Maintain a live array view inside `le[arr_name]` so recurrent assignments
                                # like `y[i + 1] := 2 * y[i]` immediately see previously computed elements,
                                # while preserving callable `env[arr_name]` for `F[i] := F(x[i])`.
                                live_arr: list[Any] = []
                                if buf and not arr_was_callable:
                                    live_arr = [buf.get(k, 0.0) for k in range(max(buf.keys()) + 1)]
                                    has_obj = any(isinstance(x, (str, np.ndarray, list, pint.Quantity)) for x in live_arr)
                                    has_cplx = any(isinstance(x, (complex, np.complexfloating)) for x in live_arr)
                                    live_dtype = object if has_obj else (complex if has_cplx else float)
                                    le[arr_name] = np.array(
                                        [
                                            x.magnitude if isinstance(x, pint.Quantity) else x
                                            for x in live_arr
                                        ],
                                        dtype=live_dtype,
                                    )
                                t0_rng1 = time.monotonic()
                                active_dl1 = get_active_deadline()
                                rng1_dl = min(t0_rng1 + 4.0, active_dl1) if active_dl1 is not None else (t0_rng1 + 4.0)
                                le["_om_int_deadline"] = rng1_dl
                                le["_om_quad_cum_cache"] = {}
                                le["_om_quad_loop_vars"] = {ivar}
                                tok_rng1 = _IN_ROOT_OR_LOOP.set(True)
                                try:
                                    fast_pair = (
                                        _try_compile_1d_range_loop(
                                            idx_tree, rhs_tree_i, ivar, arr_name, orig, le, arr_was_callable, user_vars=defined_vars
                                        )
                                        if (use_fast_rhs and len(rng) >= 64)
                                        else None
                                    )
                                    fast_ok = False
                                    if fast_pair is not None and not (buf and any(isinstance(bv, (pint.Quantity, complex, str, np.ndarray, list)) for bv in buf.values())):
                                        f_idx, f_rhs = fast_pair
                                        f_live: list[Any] = list(live_arr)
                                        f_buf: dict[int, Any] = {}
                                        f_vals: list[Any] = []
                                        try:
                                            for r_idx1, iv in enumerate(rng):
                                                if (r_idx1 & 127) == 0 and time.monotonic() > rng1_dl:
                                                    raise RuntimeError("1D range assignment exceeded time budget")
                                                iv_i = int(round(float(iv)))
                                                pos = f_idx(iv_i)
                                                if pos > _MAX_RANGE_ASSIGN_INDEX:
                                                    raise MemoryError("1D range assignment index exceeds safety limit")
                                                val_f = f_rhs(iv_i, f_live)
                                                if not isinstance(val_f, (int, float)) or isinstance(val_f, bool) or not math.isfinite(val_f):
                                                    raise ValueError("Non-finite or non-scalar fast 1D result")
                                                f_buf[pos] = val_f
                                                if pos >= len(f_live):
                                                    f_live.extend([0.0] * (pos + 1 - len(f_live)))
                                                f_live[pos] = val_f
                                                f_vals.append(val_f)
                                            buf.update(f_buf)
                                            live_arr = f_live
                                            range_vals_list.extend(f_vals)
                                            fast_ok = True
                                        except (RuntimeError, MemoryError, IndexError):
                                            raise
                                        except Exception:
                                            fast_ok = False
                                    if not fast_ok:
                                        for r_idx1, iv in enumerate(rng):
                                            if time.monotonic() > rng1_dl:
                                                raise RuntimeError("1D range assignment exceeded time budget")
                                            le[ivar] = int(round(float(iv)))
                                            pos = _check_mathcad_index(_strip_if_dimensionless(_eval_parsed_ast(idx_tree, le, dv_i)), orig)
                                            if pos > _MAX_RANGE_ASSIGN_INDEX:
                                                raise MemoryError("1D range assignment index exceeds safety limit")
                                            val_i = _eval_parsed_ast(rhs_tree_i, le, dv_i) if use_fast_rhs else _eval_ast_expr(pre_rhs_i, le, dv_i)
                                            if isinstance(val_i, pint.Quantity) and isinstance(val_i.magnitude, np.ndarray) and val_i.magnitude.size == 1:
                                                val_i = get_ureg().Quantity(val_i.magnitude.item(), val_i.units)
                                            elif isinstance(val_i, np.ndarray) and val_i.size == 1:
                                                val_i = val_i.item()
                                            if isinstance(val_i, pint.Quantity):
                                                if common_u is None:
                                                    common_u = val_i.units
                                                val_i = val_i.to(common_u)
                                                if isinstance(val_i.magnitude, (complex, np.complexfloating)):
                                                    has_complex = True
                                            elif isinstance(val_i, (complex, np.complexfloating)):
                                                has_complex = True
                                            elif isinstance(val_i, str):
                                                has_str = True
                                            elif isinstance(val_i, (np.ndarray, list)):
                                                has_nested = True
                                            buf[pos] = val_i
                                            if pos >= 0 and not arr_was_callable:
                                                while len(live_arr) <= pos:
                                                    live_arr.append(0.0)
                                                live_arr[pos] = val_i
                                                le[arr_name] = live_arr
                                            range_vals_list.append(val_i)
                                finally:
                                    _IN_ROOT_OR_LOOP.reset(tok_rng1)
                                max_pos = max(buf.keys()) if buf else -1
                                buf_has_complex = bool(buf) and any(
                                    isinstance(
                                        bv.magnitude if isinstance(bv, pint.Quantity) else bv,
                                        (complex, np.complexfloating),
                                    )
                                    for bv in buf.values()
                                )
                                mixed_real_complex = buf_has_complex and not has_complex
                                use_complex = has_complex or (buf_has_complex and common_u is not None)
                                num_cast = complex if use_complex else float
                                np_dtype = complex if use_complex else float
                                if has_nested or has_str:
                                    out_arr: Any = np.empty(max_pos + 1, dtype=object)
                                    for k in range(max_pos + 1):
                                        out_arr[k] = buf.get(k, "" if has_str else None)
                                elif mixed_real_complex and common_u is None:
                                    out_arr = np.empty(max_pos + 1, dtype=object)
                                    for k in range(max_pos + 1):
                                        v_k = buf.get(k, 0.0)
                                        if isinstance(v_k, pint.Quantity):
                                            v_k = v_k.magnitude
                                        if isinstance(v_k, np.generic):
                                            v_k = v_k.item()
                                        out_arr[k] = v_k
                                elif common_u is not None:
                                    mags = [num_cast(buf[k].to(common_u).magnitude) if k in buf and isinstance(buf[k], pint.Quantity) else num_cast(buf.get(k, 0.0)) for k in range(max_pos + 1)]
                                    out_arr = get_ureg().Quantity(np.array(mags, dtype=np_dtype), common_u)
                                else:
                                    mags = [num_cast(buf[k].magnitude if isinstance(buf[k], pint.Quantity) else buf[k]) if k in buf else num_cast(0.0) for k in range(max_pos + 1)]
                                    out_arr = np.array(mags, dtype=np_dtype)
                                env[arr_name] = out_arr
                                defined_vars.add(arr_name)
                                # Display values evaluated over the range (so 1..3 range doesn't prepend 0.0)
                                disp_target = out_arr
                                if not has_nested and not has_str and range_vals_list:
                                    if common_u is not None:
                                        disp_target = get_ureg().Quantity(np.array([num_cast(v.to(common_u).magnitude) for v in range_vals_list], dtype=np_dtype), common_u)
                                    else:
                                        disp_target = np.array([num_cast(v.magnitude if isinstance(v, pint.Quantity) else v) for v in range_vals_list], dtype=np_dtype)
                                jval, disp, u_short, res_tex = _format_value(
                                    disp_target, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                                )
                                region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                                continue
                            else:
                                raw_pos_idx = _strip_if_dimensionless(
                                    _eval_ast_expr(preprocess_expression(idx_expr, defined_vars), env, defined_vars)
                                )
                                _check_mathcad_index(raw_pos_idx, orig)
                                pos_idx = int(round(float(raw_pos_idx)))
                                val_i = _eval_ast_expr(preprocess_expression(rhs, defined_vars), env, defined_vars)
                                out_arr = _om_prog_setitem(env.get(arr_name), pos_idx, val_i, orig)
                                env[arr_name] = out_arr
                                defined_vars.add(arr_name)
                                jval, disp, u_short, res_tex = _format_value(
                                    val_i, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                                )
                                region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                                continue
                        elif len(idx_exprs) == 2:
                            ie1, ie2 = idx_exprs
                            # Detect range variables inside index expressions (e.g. `j[M - m - 2, i]`)
                            def _find_rvar(iexpr: str) -> str | None:
                                def _is_rl(v: Any) -> bool:
                                    rv = v.magnitude if isinstance(v, pint.Quantity) else v
                                    return isinstance(rv, (np.ndarray, list, tuple))
                                if iexpr in env and _is_rl(env[iexpr]):
                                    return iexpr
                                for tok in re.findall(r"[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*", iexpr):
                                    if tok in env and _is_rl(env[tok]):
                                        return tok
                                return None

                            def _unwrap_rng(v: Any) -> Any:
                                if isinstance(v, pint.Quantity):
                                    v = v.to(get_ureg().dimensionless).magnitude if v.dimensionless else v.magnitude
                                return np.asarray(v).ravel()

                            iv1 = _find_rvar(ie1)
                            iv2 = _find_rvar(ie2)
                            r1 = _unwrap_rng(env[iv1]) if iv1 else [None]
                            r2 = _unwrap_rng(env[iv2]) if iv2 else [None]
                            if iv1 is not None or iv2 is not None:
                                existing = env.get(arr_name)
                                common_u = existing.units if isinstance(existing, pint.Quantity) else None
                                existing_arr = existing.magnitude if isinstance(existing, pint.Quantity) else existing
                                grid_buf: dict[tuple[int, int], Any] = {}
                                max_r, max_c = -1, -1
                                if isinstance(existing_arr, np.ndarray) and existing_arr.ndim == 2:
                                    for er in range(existing_arr.shape[0]):
                                        for ec in range(existing_arr.shape[1]):
                                            val_e = existing_arr[er, ec]
                                            val_s = val_e.item() if isinstance(val_e, np.generic) else val_e
                                            grid_buf[(er, ec)] = get_ureg().Quantity(val_s, common_u) if common_u is not None else val_s
                                    max_r = existing_arr.shape[0] - 1
                                    max_c = existing_arr.shape[1] - 1

                                dv_2 = defined_vars | {arr_name} | ({iv1} if iv1 else set()) | ({iv2} if iv2 else set())
                                pre_ie1 = preprocess_expression(ie1, dv_2)
                                pre_ie2 = preprocess_expression(ie2, dv_2)
                                pre_rhs_2 = preprocess_expression(rhs, dv_2)
                                t_ie1 = ast.parse(pre_ie1, mode="eval")
                                t_ie2 = ast.parse(pre_ie2, mode="eval")
                                t_rhs2 = ast.parse(pre_rhs_2, mode="eval")
                                use_fast2 = not any(k in pre_rhs_2 for k in ("summation(", "mproduct(", "integrate(", "diff("))

                                # Pre-size live 2D array to cover all computed coordinates
                                coords_r: list[tuple[Any, int]] = []
                                le_tmp = dict(env)
                                for v1 in r1:
                                    if iv1:
                                        le_tmp[iv1] = int(round(float(v1)))
                                    p1 = _check_mathcad_index(
                                        _strip_if_dimensionless(_eval_parsed_ast(t_ie1, le_tmp, dv_2)), orig
                                    )
                                    coords_r.append((v1, p1))
                                    if p1 > max_r:
                                        max_r = p1
                                coords_c: list[tuple[Any, int]] = []
                                for v2 in r2:
                                    if iv2:
                                        le_tmp[iv2] = int(round(float(v2)))
                                    p2 = _check_mathcad_index(
                                        _strip_if_dimensionless(_eval_parsed_ast(t_ie2, le_tmp, dv_2)), orig
                                    )
                                    coords_c.append((v2, p2))
                                    if p2 > max_c:
                                        max_c = p2

                                grid_has_complex = any(
                                    isinstance(
                                        ev_val.magnitude if isinstance(ev_val, pint.Quantity) else ev_val,
                                        (complex, np.complexfloating),
                                    )
                                    for ev_val in grid_buf.values()
                                )
                                if (
                                    max_r > _MAX_RANGE_ASSIGN_INDEX
                                    or max_c > _MAX_RANGE_ASSIGN_INDEX
                                    or (max(1, max_r + 1) * max(1, max_c + 1)) > _MAX_MATRIX_ASSIGN_CELLS
                                ):
                                    raise MemoryError("2D range assignment matrix exceeds safety limit")
                                live_mat = np.zeros((max(1, max_r + 1), max(1, max_c + 1)), dtype=complex if grid_has_complex else float)
                                g_cast = complex if grid_has_complex else float
                                for (er, ec), ev_val in grid_buf.items():
                                    live_mat[er, ec] = g_cast(ev_val.to(common_u).magnitude) if (common_u is not None and isinstance(ev_val, pint.Quantity)) else g_cast(ev_val)

                                le2 = dict(env)
                                arr2_was_callable = callable(existing)
                                if not arr2_was_callable:
                                    le2[arr_name] = get_ureg().Quantity(live_mat, common_u) if common_u is not None else live_mat
                                t0_rng2 = time.monotonic()
                                active_dl2 = get_active_deadline()
                                rng2_dl = min(t0_rng2 + 4.0, active_dl2) if active_dl2 is not None else (t0_rng2 + 4.0)
                                le2["_om_int_deadline"] = rng2_dl
                                le2["_om_quad_cum_cache"] = {}
                                le2["_om_quad_loop_vars"] = {v for v in (iv1, iv2) if v}
                                r_cnt2 = 0
                                gram_done = False
                                # Separable 2D Gram-matrix fast path: M[i, j] := integrate(f(t, i) * g(t, j), t, a, b)
                                if (
                                    iv1 is not None
                                    and iv2 is not None
                                    and iv1 != iv2
                                    and len(coords_r) >= 4
                                    and len(coords_c) >= 4
                                    and isinstance(t_rhs2.body, ast.Call)
                                    and isinstance(t_rhs2.body.func, ast.Name)
                                    and t_rhs2.body.func.id in ("integrate", "integral")
                                    and len(t_rhs2.body.args) == 4
                                    and isinstance(t_rhs2.body.args[0], ast.BinOp)
                                    and isinstance(t_rhs2.body.args[0].op, ast.Mult)
                                ):
                                    try:
                                        _ig_l, _ig_r = t_rhs2.body.args[0].left, t_rhs2.body.args[0].right
                                        _ig_v = ast.unparse(t_rhs2.body.args[1]).strip()
                                        _ig_a_node, _ig_b_node = t_rhs2.body.args[2], t_rhs2.body.args[3]
                                        _l_names = {n.id for n in ast.walk(_ig_l) if isinstance(n, ast.Name)}
                                        _r_names = {n.id for n in ast.walk(_ig_r) if isinstance(n, ast.Name)}
                                        _ab_names = {n.id for n in ast.walk(_ig_a_node) if isinstance(n, ast.Name)} | {
                                            n.id for n in ast.walk(_ig_b_node) if isinstance(n, ast.Name)
                                        }
                                        if (
                                            iv2 not in _l_names
                                            and iv1 not in _r_names
                                            and iv1 not in _ab_names
                                            and iv2 not in _ab_names
                                            and arr_name not in (_l_names | _r_names)
                                        ):
                                            _a_g = _eval_parsed_ast(ast.Expression(body=_ig_a_node), le2, dv_2)
                                            _b_g = _eval_parsed_ast(ast.Expression(body=_ig_b_node), le2, dv_2)
                                            if not isinstance(_a_g, pint.Quantity) and not isinstance(_b_g, pint.Quantity):
                                                _a_f, _b_f = float(_a_g), float(_b_g)
                                                if math.isfinite(_a_f) and math.isfinite(_b_f):
                                                    _half_g = 0.5 * (_b_f - _a_f)
                                                    _mid_g = 0.5 * (_a_f + _b_f)
                                                    _x32 = _mid_g + _half_g * _GL32_X
                                                    _x16 = _mid_g + _half_g * _GL16_X
                                                    _lt = ast.Expression(body=_ig_l)
                                                    _rt = ast.Expression(body=_ig_r)
                                                    _dv_g = dv_2 | {_ig_v}
                                                    _le_g = dict(le2)
                                                    _le_g["__vectorize_mode__"] = True

                                                    def _eval_factor_rows(tree_f: ast.Expression, var_i: str, coords_list: list[tuple[Any, int]], x_nodes: np.ndarray) -> np.ndarray | None:
                                                        mat_f = np.empty((len(coords_list), x_nodes.size), dtype=float)
                                                        _le_g[_ig_v] = x_nodes
                                                        with _vectorize_mode_context(True):
                                                            for row_k, (vv, _) in enumerate(coords_list):
                                                                _le_g[var_i] = int(round(float(vv)))
                                                                yv = _eval_parsed_ast(tree_f, _le_g, _dv_g)
                                                                if isinstance(yv, pint.Quantity):
                                                                    return None
                                                                ya = np.asarray(yv, dtype=float)
                                                                if ya.ndim == 0:
                                                                    ya = np.full(x_nodes.size, float(ya))
                                                                elif ya.shape != (x_nodes.size,):
                                                                    return None
                                                                if not np.all(np.isfinite(ya)):
                                                                    return None
                                                                mat_f[row_k] = ya
                                                        return mat_f

                                                    _L32 = _eval_factor_rows(_lt, iv1, coords_r, _x32)
                                                    if _L32 is not None:
                                                        _same_sym = (
                                                            coords_r == coords_c
                                                            and ast.unparse(_ig_r).replace(iv2, iv1) == ast.unparse(_ig_l)
                                                        )
                                                        _R32 = _L32 if _same_sym else _eval_factor_rows(_rt, iv2, coords_c, _x32)
                                                        if _R32 is not None:
                                                            # Convergence check on sample entry using 16 vs 32 nodes
                                                            _L16_0 = _eval_factor_rows(_lt, iv1, coords_r[:1], _x16)
                                                            _R16_0 = _L16_0 if _same_sym else _eval_factor_rows(_rt, iv2, coords_c[:1], _x16)
                                                            if _L16_0 is not None and _R16_0 is not None:
                                                                _c16 = float(_half_g * np.dot(_GL16_W, _L16_0[0] * _R16_0[0]))
                                                                _c32 = float(_half_g * np.dot(_GL32_W, _L32[0] * _R32[0]))
                                                                if abs(_c32 - _c16) <= 1e-4 * max(1e-12, abs(_c32)):
                                                                    _G = (_L32 * (_half_g * _GL32_W)) @ _R32.T
                                                                else:
                                                                    _x64 = _mid_g + _half_g * _GL64_X
                                                                    _L64 = _eval_factor_rows(_lt, iv1, coords_r, _x64)
                                                                    _R64 = _L64 if (_same_sym and _L64 is not None) else (_eval_factor_rows(_rt, iv2, coords_c, _x64) if _L64 is not None else None)
                                                                    if _L64 is not None and _R64 is not None:
                                                                        _c64 = float(_half_g * np.dot(_GL64_W, _L64[0] * _R64[0]))
                                                                        if abs(_c64 - _c32) <= 5e-3 * max(1e-12, abs(_c64)):
                                                                            _G = (_L64 * (_half_g * _GL64_W)) @ _R64.T
                                                                        else:
                                                                            _G = None
                                                                    else:
                                                                        _G = None
                                                                if _G is not None:
                                                                    for r_k, (_, p1) in enumerate(coords_r):
                                                                        if p1 < 0:
                                                                            continue
                                                                        for c_k, (_, p2) in enumerate(coords_c):
                                                                            if p2 >= 0:
                                                                                live_mat[p1, p2] = float(_G[r_k, c_k])
                                                                    gram_done = True
                                    except Exception:
                                        gram_done = False

                                if gram_done:
                                    pass
                                elif iv1 is not None and iv1 == iv2:
                                    # Same range variable in both indices (e.g. diagonal `M[n, n] := 3*n + 0.1`)
                                    tok_rng2d = _IN_ROOT_OR_LOOP.set(True)
                                    try:
                                        for (v1, p1), (_, p2) in zip(coords_r, coords_c):
                                            r_cnt2 += 1
                                            if time.monotonic() > rng2_dl:
                                                raise RuntimeError("2D range assignment exceeded time budget")
                                            le2[iv1] = int(round(float(v1)))
                                            val_ij = _eval_parsed_ast(t_rhs2, le2, dv_2) if use_fast2 else _eval_ast_expr(pre_rhs_2, le2, dv_2)
                                            if isinstance(val_ij, pint.Quantity):
                                                if common_u is None:
                                                    common_u = val_ij.units
                                                    if not arr2_was_callable:
                                                        le2[arr_name] = get_ureg().Quantity(live_mat, common_u)
                                                num_ij = float(val_ij.to(common_u).magnitude)
                                            else:
                                                num_ij = float(val_ij)
                                            if p1 >= 0 and p2 >= 0:
                                                live_mat[p1, p2] = num_ij
                                    finally:
                                        _IN_ROOT_OR_LOOP.reset(tok_rng2d)
                                else:
                                    tok_rng2 = _IN_ROOT_OR_LOOP.set(True)
                                    try:
                                        for v1, p1 in coords_r:
                                            if iv1:
                                                le2[iv1] = int(round(float(v1)))
                                            for v2, p2 in coords_c:
                                                r_cnt2 += 1
                                                if time.monotonic() > rng2_dl:
                                                    raise RuntimeError("2D range assignment exceeded time budget")
                                                if iv2:
                                                    le2[iv2] = int(round(float(v2)))
                                                val_ij = _eval_parsed_ast(t_rhs2, le2, dv_2) if use_fast2 else _eval_ast_expr(pre_rhs_2, le2, dv_2)
                                                if isinstance(val_ij, pint.Quantity):
                                                    if common_u is None:
                                                        common_u = val_ij.units
                                                        if not arr2_was_callable:
                                                            le2[arr_name] = get_ureg().Quantity(live_mat, common_u)
                                                    raw_ij = val_ij.to(common_u).magnitude
                                                else:
                                                    raw_ij = val_ij
                                                if isinstance(raw_ij, (complex, np.complexfloating)):
                                                    if float(raw_ij.imag) == 0.0:
                                                        num_ij: Any = float(raw_ij.real)
                                                    else:
                                                        if not np.iscomplexobj(live_mat):
                                                            live_mat = live_mat.astype(complex)
                                                            if not arr2_was_callable:
                                                                le2[arr_name] = get_ureg().Quantity(live_mat, common_u) if common_u is not None else live_mat
                                                        num_ij = complex(raw_ij)
                                                else:
                                                    num_ij = float(raw_ij)
                                                if p1 >= 0 and p2 >= 0:
                                                    live_mat[p1, p2] = num_ij
                                    finally:
                                        _IN_ROOT_OR_LOOP.reset(tok_rng2)
                                out_mat: Any = get_ureg().Quantity(live_mat, common_u) if common_u is not None else live_mat
                                env[arr_name] = out_mat
                                defined_vars.add(arr_name)
                                jval, disp, u_short, res_tex = _format_value(
                                    out_mat, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                                )
                                region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                                continue
                            else:
                                # Scalar 2D element assignment (e.g. `D[0, 0] := val`, `D[1, 2] := val`)
                                raw_p1 = _strip_if_dimensionless(
                                    _eval_ast_expr(preprocess_expression(ie1, defined_vars), env, defined_vars)
                                )
                                raw_p2 = _strip_if_dimensionless(
                                    _eval_ast_expr(preprocess_expression(ie2, defined_vars), env, defined_vars)
                                )
                                _check_mathcad_index(raw_p1, orig)
                                _check_mathcad_index(raw_p2, orig)
                                p1_idx = int(round(float(raw_p1)))
                                p2_idx = int(round(float(raw_p2)))
                                val_ij = _eval_ast_expr(preprocess_expression(rhs, defined_vars), env, defined_vars)
                                out_mat = _om_prog_setitem(env.get(arr_name), (p1_idx, p2_idx), val_ij, orig)
                                env[arr_name] = out_mat
                                defined_vars.add(arr_name)
                                jval, disp, u_short, res_tex = _format_value(
                                    val_ij, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                                )
                                region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                                continue

                    # Destructuring vector/matrix assignment: e.g. `matrix([[e], [kx], [ky]]) := E[j]`
                    if lhs.startswith("matrix(") and lhs.endswith(")"):
                        pre_rhs = preprocess_expression(rhs, defined_vars)
                        val = _eval_ast_expr(pre_rhs, env, defined_vars)
                        rhs_u = val.units if isinstance(val, pint.Quantity) else None
                        rhs_arr = np.asarray(val.magnitude if isinstance(val, pint.Quantity) else val, dtype=object)
                        lhs_ast = ast.parse(lhs, mode="eval").body
                        if isinstance(lhs_ast, ast.Call) and lhs_ast.args and isinstance(lhs_ast.args[0], ast.List):
                            flat_els = rhs_arr.ravel()
                            flat_i = 0
                            for r_i, row_node in enumerate(lhs_ast.args[0].elts):
                                if isinstance(row_node, ast.List):
                                    for c_i, cell_node in enumerate(row_node.elts):
                                        if isinstance(cell_node, ast.Name):
                                            vname = canonicalize_identifier(cell_node.id)
                                            if rhs_arr.ndim == 2 and r_i < rhs_arr.shape[0] and c_i < rhs_arr.shape[1]:
                                                el = rhs_arr[r_i, c_i]
                                            elif flat_i < flat_els.size:
                                                el = flat_els[flat_i]
                                            else:
                                                continue
                                            flat_i += 1
                                            if isinstance(el, np.generic):
                                                el = el.item()
                                            env[vname] = (
                                                get_ureg().Quantity(el, rhs_u)
                                                if (rhs_u is not None and not isinstance(el, pint.Quantity))
                                                else el
                                            )
                                            defined_vars.add(vname)
                        jval, disp, u_short, res_tex = _format_value(
                            val, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                        )
                        region.result = EvalResult(ok=True, value=jval, display_value=disp, unit=u_short, latex=res_tex)
                        continue

                    # User-defined function f(x) := ...
                    fn_sig = _parse_user_function(lhs)
                    if fn_sig is not None:
                        fn_name, params = fn_sig
                        closure_env = dict(env)
                        closure_vars = set(defined_vars)

                        def _make_fn(body_str: str, pnames: list[str], base_env: dict[str, Any], base_vars: set[str]):
                            local_v = set(base_vars) | set(pnames)
                            pre_b = preprocess_expression(body_str, local_v)
                            try:
                                compiled_tree = _parse_ast_cached(pre_b)
                                is_calc = (
                                    isinstance(compiled_tree.body, ast.Call)
                                    and isinstance(compiled_tree.body.func, ast.Name)
                                    and compiled_tree.body.func.id in _CALCULUS_CALL_NAMES
                                )
                            except SyntaxError:
                                compiled_tree = None
                                is_calc = False
                            is_pure_memo = (
                                not any(
                                    tok in pre_b
                                    for tok in (
                                        "time(",
                                        "Seed(",
                                        "READ",
                                        "WRITE",
                                        "rfp_set_fluids",
                                    )
                                )
                                and _RNG_CALL_RE.search(pre_b) is None
                            )
                            _memo: dict[tuple[Any, ...], Any] = {}
                            _work_env = dict(base_env)
                            _busy = False
                            _fast_scalar_fn = (
                                _try_compile_scalar_fn(compiled_tree, pnames, base_env, user_vars=base_vars)
                                if (is_pure_memo and not is_calc)
                                else None
                            )

                            def _user_fn(*call_args):
                                nonlocal _busy
                                if len(call_args) != len(pnames):
                                    raise TypeError(f"{fn_name}() expects {len(pnames)} arguments, got {len(call_args)}")
                                vec_mode = _VECTORIZE_MODE.get()
                                if _fast_scalar_fn is not None and not vec_mode:
                                    if all(type(a) is float or type(a) is int for a in call_args):
                                        try:
                                            fv = _fast_scalar_fn(*call_args)
                                            if isinstance(fv, (int, float)) and not isinstance(fv, bool) and math.isfinite(fv):
                                                return fv
                                        except (ZeroDivisionError, OverflowError, ValueError, TypeError):
                                            pass
                                mkey: tuple[Any, ...] | None = None
                                if is_pure_memo and not vec_mode:
                                    k_parts: list[Any] = []
                                    ok_key = True
                                    for a in call_args:
                                        t_a = type(a)
                                        if t_a is float or t_a is int:
                                            k_parts.append(a)
                                        elif isinstance(a, (int, float, complex, str, bool)):
                                            k_parts.append(a)
                                        elif isinstance(a, np.number):
                                            k_parts.append(a.item())
                                        elif isinstance(a, pint.Quantity) and isinstance(a.magnitude, (int, float, complex, np.number)):
                                            k_parts.append(("Q", float(a.magnitude) if not isinstance(a.magnitude, complex) else a.magnitude, str(a.units)))
                                        else:
                                            ok_key = False
                                            break
                                    if ok_key:
                                        mkey = tuple(k_parts)
                                        cached_v = _memo.get(mkey)
                                        if cached_v is not None:
                                            return cached_v
                                use_shared = (not _busy) and (not vec_mode) and (compiled_tree is not None) and (not is_calc)
                                if use_shared:
                                    _busy = True
                                    local_e = _work_env
                                else:
                                    local_e = dict(base_env)
                                    if vec_mode:
                                        local_e["__vectorize_mode__"] = True
                                for pname, aval in zip(pnames, call_args):
                                    local_e[pname] = aval
                                try:
                                    if compiled_tree is not None and not is_calc:
                                        res_v = _eval_parsed_ast(compiled_tree, local_e, local_v)
                                    else:
                                        res_v = _eval_ast_expr(pre_b, local_e, local_v)
                                except Exception:
                                    # Elementwise fallback when a scalar calculus/root user function is called on a 1D vector (e.g. `E_f(T1)`).
                                    if (
                                        len(pnames) == 1
                                        and is_calc
                                        and (
                                            isinstance(call_args[0], np.ndarray)
                                            or (isinstance(call_args[0], pint.Quantity) and isinstance(call_args[0].magnitude, np.ndarray))
                                        )
                                    ):
                                        arg0 = call_args[0]
                                        a_u = arg0.units if isinstance(arg0, pint.Quantity) else None
                                        a_raw = np.asarray(arg0.magnitude if isinstance(arg0, pint.Quantity) else arg0).ravel()
                                        if 1 <= a_raw.size <= 500:
                                            elems_v: list[Any] = []
                                            out_u = None
                                            for el_x in a_raw:
                                                el_in = get_ureg().Quantity(float(el_x), a_u) if a_u is not None else float(el_x)
                                                le_el = dict(base_env)
                                                le_el[pnames[0]] = el_in
                                                ev_el = _eval_ast_expr(pre_b, le_el, local_v)
                                                if isinstance(ev_el, pint.Quantity):
                                                    if out_u is None:
                                                        out_u = ev_el.units
                                                    elems_v.append(float(ev_el.to(out_u).magnitude))
                                                else:
                                                    elems_v.append(float(ev_el))
                                            arr_out = np.array(elems_v, dtype=float)
                                            return get_ureg().Quantity(arr_out, out_u) if out_u is not None else arr_out
                                    raise
                                finally:
                                    if use_shared:
                                        _busy = False
                                if mkey is not None and (
                                    isinstance(res_v, (int, float, complex, str, bool, np.number))
                                    or (isinstance(res_v, pint.Quantity) and isinstance(res_v.magnitude, (int, float, complex, np.number)))
                                ):
                                    if len(_memo) >= 2048:
                                        _memo.clear()
                                    _memo[mkey] = res_v
                                return res_v
                            _user_fn._om_fn_meta = (list(pnames), body_str, base_env)  # type: ignore[attr-defined]
                            if _fast_scalar_fn is not None:
                                _user_fn._om_fast_scalar_fn = _fast_scalar_fn  # type: ignore[attr-defined]
                            return _user_fn

                        env[fn_name] = _make_fn(rhs, params, closure_env, closure_vars)
                        defined_vars.add(fn_name)
                        errored_vars.pop(fn_name, None)
                        region.result = EvalResult(
                            ok=True,
                            display_value=f"{fn_name}({', '.join(params)}) defined",
                            latex=region.latex or expr_to_latex(raw),
                        )
                        continue

                    pre_rhs = preprocess_expression(rhs, defined_vars)
                    val = _eval_ast_expr(pre_rhs, env, defined_vars)
                    fmt_target_unit = region.result_unit
                    if isinstance(val, pint.Quantity) and region.result_unit:
                        val = simplify_quantity(val, region.result_unit)
                        # If `g` acceleration override already converted to dimensionless g-multiples, avoid re-applying as gram!
                        if region.result_unit.strip() == "g" and val.dimensionless:
                            fmt_target_unit = ""

                    env[lhs] = val
                    defined_vars.add(lhs)
                    errored_vars.pop(lhs, None)
                    if lhs == "ORIGIN":
                        try:
                            new_origin = int(round(float(_strip_if_dimensionless(val))))
                            env["ORIGIN"] = new_origin
                            for b_k, b_v in make_mathcad_builtins(origin=new_origin).items():
                                if b_k not in defined_vars:
                                    env[b_k] = b_v
                        except Exception:
                            pass
                    if "mrange(" in pre_rhs:
                        range_vars.add(lhs)
                    else:
                        range_vars.discard(lhs)
                    jval, disp, u_short, res_tex = _format_value(
                        val, fmt_target_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                    )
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
                # Mathcad range-variable auto-iteration on evaluation (e.g. `Asl[i] =`, `j[0, i] =`, `1 - k[i] =`)
                eval_tokens = set(re.findall(r"[^\W\d_]\w*", pre))
                used_rvar = None
                if pre.strip() not in range_vars and not any(k in pre for k in ("summation(", "mproduct(")):
                    for rv in eval_tokens & range_vars:
                        if re.search(rf"[\[(,\s]{re.escape(rv)}\b", pre):
                            used_rvar = rv
                            break
                if used_rvar is not None and isinstance(env.get(used_rvar), (np.ndarray, list, tuple)):
                    rng_eval = np.asarray(env[used_rvar])
                    val_vec_ok = False
                    if rng_eval.ndim == 1 and rng_eval.size >= 32 and np.issubdtype(rng_eval.dtype, np.number):
                        try:
                            le_vec_e = dict(env)
                            le_vec_e[used_rvar] = rng_eval.astype(np.float64)
                            le_vec_e["__vectorize_mode__"] = True
                            cand_v = _eval_ast_expr(pre, le_vec_e, defined_vars)
                            cand_m = cand_v.magnitude if isinstance(cand_v, pint.Quantity) else cand_v
                            if isinstance(cand_m, np.ndarray) and cand_m.size == rng_eval.size and cand_m.dtype != object:
                                val = cand_v
                                val_vec_ok = True
                        except Exception:
                            val_vec_ok = False
                    if not val_vec_ok:
                        rvals = []
                        eval_tree_r = _parse_ast_cached(pre)
                        eval_dl = get_active_deadline()
                        for k_rv, iv in enumerate(env[used_rvar]):
                            if eval_dl is not None and (k_rv & 63) == 63 and time.monotonic() > eval_dl:
                                raise RuntimeError("Range evaluation exceeded worksheet time budget")
                            le = dict(env)
                            le[used_rvar] = int(round(float(iv))) if float(iv).is_integer() else float(iv)
                            rvals.append(_eval_parsed_ast(eval_tree_r, le, defined_vars))
                        if rvals and all(isinstance(v, pint.Quantity) for v in rvals):
                            cu = rvals[0].units
                            conv_rv = [v.to(cu).magnitude for v in rvals]
                            rv_c = any(isinstance(m, (complex, np.complexfloating)) for m in conv_rv)
                            rv_cast = complex if rv_c else float
                            val = get_ureg().Quantity(np.array([rv_cast(m) for m in conv_rv], dtype=complex if rv_c else float), cu)
                        elif rvals and all(isinstance(v, (int, float, complex, np.number)) for v in rvals):
                            rv_c = any(isinstance(v, (complex, np.complexfloating)) for v in rvals)
                            rv_cast = complex if rv_c else float
                            val = np.array([rv_cast(v) for v in rvals], dtype=complex if rv_c else float)
                        else:
                            val = np.array(rvals, dtype=object)
                else:
                    val = _eval_ast_expr(pre, env, defined_vars)
                jval, disp, u_short, res_tex = _format_value(
                    val, region.result_unit, precision, env, si_base_default=si_base_default, unit_system=unit_system
                )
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
                err_s = f"Dimensionality error: cannot convert {exc.units1} to {exc.units2}"
                _poison_failed_lhs(raw, region.id, err_s)
                region.result = EvalResult(ok=False, error=err_s)
            except Exception as exc:
                _poison_failed_lhs(raw, region.id, str(exc))
                region.result = EvalResult(ok=False, error=str(exc))
            continue

        if region.kind == "solve":
            try:
                is_destructure = bool(
                    region.solve_func_name
                    and (
                        region.solve_func_name.strip() == "matrix"
                        or region.solve_func_name.strip().startswith("matrix(")
                    )
                )
                if region.solve_func_name and region.solve_func_params and not is_destructure:
                    # Parametric Solve Block function: e.g., f(a, b) := Find(x)
                    fn_pub = _validate_published_ident(region.solve_func_name)
                    sb_reg = region
                    sb_base_env = dict(env)
                    sb_params = [_validate_published_ident(p) for p in region.solve_func_params if (p or "").strip()]

                    def _make_solve_fn(reg_obj: Region, base_e: dict[str, Any], p_names: list[str]):
                        def _sb_fn(*call_args):
                            loc_e = dict(base_e)
                            for pn, av in zip(p_names, call_args):
                                loc_e[pn] = av
                            loc_vars = set(loc_e.keys())
                            loc_pre_cache: dict[tuple[str, tuple[str, ...]], tuple[str, set[str]]] = {}

                            def _loc_eval(expr_s: str, e_in: dict[str, Any]) -> Any:
                                ckey = (expr_s, tuple(e_in.keys()))
                                cached = loc_pre_cache.get(ckey)
                                if cached is not None:
                                    pre_s, v_u = cached
                                else:
                                    v_u = set(e_in.keys()) | loc_vars
                                    pre_s = preprocess_expression(expr_s, v_u)
                                    loc_pre_cache[ckey] = (pre_s, v_u)
                                return _eval_ast_expr(pre_s, e_in, v_u)

                            call_reg = reg_obj
                            if reg_obj.guesses and any(pn in reg_obj.guesses for pn in p_names):
                                # Let passed call arguments override captured static guesses (e.g. resp(V2) := Find(V))
                                call_reg = reg_obj.model_copy(
                                    update={"guesses": {k: v for k, v in reg_obj.guesses.items() if k not in p_names}}
                                )
                            s_env, _sum = execute_solve_block(call_reg, _loc_eval, loc_e, precision=precision)
                            vals = [s_env[t] for t in (reg_obj.targets or list(s_env.keys())) if t in s_env]
                            return vals[0] if len(vals) == 1 else _matrix_fn([[v] for v in vals])
                        return _sb_fn

                    env[fn_pub] = _make_solve_fn(sb_reg, sb_base_env, sb_params)
                    defined_vars.add(fn_pub)
                    region.result = EvalResult(
                        ok=True,
                        display_value=f"{fn_pub}({', '.join(sb_params)}) defined",
                    )
                    continue

                solved_env, summary = execute_solve_block(region, _eval_helper, env, precision=precision)
                raw_solve_lhs = (
                    region.solve_target
                    or (region.alias if region.alias_role not in ("input", "output") else "")
                    or ""
                ).strip()
                solve_lhs = _validate_published_ident(raw_solve_lhs) if raw_solve_lhs else ""

                def _publish_solved_var(k_raw: str, val_v: Any, *, only_if_new: bool = False) -> None:
                    kn = canonicalize_identifier(str(k_raw))
                    if not kn:
                        return
                    if kn.startswith("__") or kn.startswith("_om_") or kn in _FORBIDDEN_SOLVE_IDENTS:
                        raise SecurityError(f"Disallowed target identifier: '{kn}'")
                    if not kn.isidentifier():
                        return
                    if only_if_new and kn in defined_vars:
                        return
                    env[kn] = val_v
                    defined_vars.add(kn)
                    errored_vars.pop(kn, None)

                if is_destructure and region.solve_func_params:
                    published_ds = False
                    ds_names: list[str] = []
                    try:
                        ds_expr = f"matrix({', '.join(region.solve_func_params)})"
                        ds_ast = ast.parse(ds_expr, mode="eval").body
                        if isinstance(ds_ast, ast.Call) and ds_ast.args and isinstance(ds_ast.args[0], ast.List):
                            for r_node in ds_ast.args[0].elts:
                                if isinstance(r_node, ast.List):
                                    for c_node in r_node.elts:
                                        if isinstance(c_node, ast.Name):
                                            ds_names.append(_validate_published_ident(c_node.id))
                                elif isinstance(r_node, ast.Name):
                                    ds_names.append(_validate_published_ident(r_node.id))
                    except (SecurityError, ValueError):
                        raise
                    except Exception:
                        ds_names = []
                    if ds_names:
                        ordered_vals = [solved_env[t] for t in (region.targets or []) if t in solved_env]
                        if len(ordered_vals) != len(ds_names):
                            ordered_vals = list(solved_env.values())
                        for dst_name, dst_val in zip(ds_names, ordered_vals):
                            if dst_name:
                                env[dst_name] = dst_val
                                defined_vars.add(dst_name)
                                published_ds = True
                    if not published_ds:
                        for k, v in solved_env.items():
                            _publish_solved_var(k, v)
                elif solve_lhs and solved_env:
                    # Named assignment (`c := Find(x)` or `x := Find(x1, x2, ...)`) binds `solve_lhs`
                    # without overwriting already-defined external guess variables (Mathcad semantics).
                    vals = [solved_env[t] for t in region.targets if t in solved_env]
                    if not vals:
                        vals = list(solved_env.values())
                    env[solve_lhs] = vals[0] if len(vals) == 1 else _matrix_fn([[v] for v in vals])
                    defined_vars.add(solve_lhs)
                    errored_vars.pop(solve_lhs, None)
                    for k, v in solved_env.items():
                        _publish_solved_var(k, v, only_if_new=True)
                elif region.operator == "eval":
                    # Bare `<ml:eval>Find(x)=` does not clobber already-defined outer variables.
                    for k, v in solved_env.items():
                        _publish_solved_var(k, v, only_if_new=True)
                else:
                    # Interactive OpenMath solve block without explicit LHS (`operator == "define"`): publish targets.
                    for k, v in solved_env.items():
                        _publish_solved_var(k, v)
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
                sb_err = str(exc)
                if region.solve_target and region.solve_target.strip().isidentifier():
                    tn = canonicalize_identifier(region.solve_target)
                    env.pop(tn, None)
                    defined_vars.discard(tn)
                    errored_vars[tn] = (region.id, sb_err)
                elif region.operator != "eval" and region.targets:
                    for t_nm in region.targets:
                        tn = canonicalize_identifier(str(t_nm))
                        if tn.isidentifier():
                            env.pop(tn, None)
                            defined_vars.discard(tn)
                            errored_vars[tn] = (region.id, sb_err)
                region.result = EvalResult(ok=False, error=sb_err)
            continue

        if region.kind == "program":
            try:
                target = (region.program_target or "").strip()
                idx_tgt_m = re.match(r"^([^\W\d_]\w*)\s*\[\s*([^\W\d_]\w*)\s*\]$", target)
                idx_tgt_2d = re.match(r"^([^\W\d_]\w*)\s*\[\s*([^\W\d_]\w*)\s*,\s*([^\W\d_]\w*)\s*\]$", target)
                if idx_tgt_2d and idx_tgt_2d.group(2) in env and idx_tgt_2d.group(3) in env and (
                    idx_tgt_2d.group(2) in range_vars
                    or idx_tgt_2d.group(3) in range_vars
                    or isinstance(env[idx_tgt_2d.group(2)], (np.ndarray, int, float, np.number))
                ):
                    arr_name, r_name, c_name = idx_tgt_2d.group(1), idx_tgt_2d.group(2), idx_tgt_2d.group(3)
                    raw_r = env[r_name]
                    raw_c = env[c_name]
                    r_seq = np.asarray([raw_r]).ravel() if isinstance(raw_r, (int, float, np.number)) else np.asarray(raw_r).ravel()
                    c_seq = np.asarray([raw_c]).ravel() if isinstance(raw_c, (int, float, np.number)) else np.asarray(raw_c).ravel()
                    cur_orig = int(env.get("ORIGIN", origin))
                    r_positions = [int(round(float(v.magnitude if isinstance(v, pint.Quantity) else v))) - cur_orig for v in r_seq]
                    c_positions = [int(round(float(v.magnitude if isinstance(v, pint.Quantity) else v))) - cur_orig for v in c_seq]
                    max_r = max((p for p in r_positions if p >= 0), default=-1)
                    max_c = max((p for p in c_positions if p >= 0), default=-1)
                    existing = env.get(arr_name)
                    if isinstance(existing, np.ndarray) and existing.ndim == 2:
                        n_rows = max(existing.shape[0], max_r + 1)
                        n_cols = max(existing.shape[1], max_c + 1)
                        mat = np.zeros((n_rows, n_cols), dtype=object)
                        mat[: existing.shape[0], : existing.shape[1]] = existing
                    else:
                        mat = np.zeros((max(1, max_r + 1), max(1, max_c + 1)), dtype=object)
                    stdout_parts: list[str] = []
                    code_tokens_2d = set(re.findall(r"[^\W\d_]\w*", region.program_code or ""))
                    compiled_2d = None
                    if region.program_lang == "mathcad" and arr_name not in code_tokens_2d:
                        try:
                            fn_reg_2d = region.model_copy(update={"program_target": f"om_idx_fn_tmp({r_name}, {c_name})"})
                            fn_cand_2d, s_def_2d = execute_program_block(fn_reg_2d, env)
                            if callable(fn_cand_2d):
                                compiled_2d = fn_cand_2d
                                if s_def_2d:
                                    stdout_parts.append(s_def_2d)
                        except Exception:
                            compiled_2d = None
                    sub_reg = region.model_copy(update={"program_target": ""})
                    for raw_ri, r_pos in zip(r_seq, r_positions):
                        if r_pos < 0:
                            continue
                        ri_val = raw_ri.item() if isinstance(raw_ri, np.generic) else raw_ri
                        for raw_ci, c_pos in zip(c_seq, c_positions):
                            if c_pos < 0:
                                continue
                            ci_val = raw_ci.item() if isinstance(raw_ci, np.generic) else raw_ci
                            if compiled_2d is not None:
                                v_ij = compiled_2d(ri_val, ci_val)
                            else:
                                sub_env = dict(env)
                                sub_env[r_name] = ri_val
                                sub_env[c_name] = ci_val
                                v_ij, s_ij = execute_program_block(sub_reg, sub_env)
                                if s_ij:
                                    stdout_parts.append(s_ij)
                            mat[r_pos, c_pos] = v_ij
                    # Convert to numeric float array if all elements are plain real numbers
                    if all(isinstance(el, (int, float, np.number)) and not isinstance(el, (bool, complex)) for el in mat.ravel()):
                        mat = mat.astype(float)
                    env[arr_name] = mat
                    defined_vars.add(arr_name)
                    val, stdout_txt = env[arr_name], "\n".join(stdout_parts)
                elif idx_tgt_m and idx_tgt_m.group(2) in env and (
                    idx_tgt_m.group(2) in range_vars
                    or (isinstance(env[idx_tgt_m.group(2)], np.ndarray) and env[idx_tgt_m.group(2)].ndim == 1)
                    or isinstance(env[idx_tgt_m.group(2)], (int, float, np.number))
                ):
                    arr_name, idx_name = idx_tgt_m.group(1), idx_tgt_m.group(2)
                    raw_r = env[idx_name]
                    seq = np.asarray([raw_r]).ravel() if isinstance(raw_r, (int, float, np.number)) else np.asarray(raw_r).ravel()
                    existing = env.get(arr_name)
                    out_list: list[Any] = list(np.asarray(existing, dtype=object).ravel()) if isinstance(existing, np.ndarray) else []
                    stdout_parts: list[str] = []
                    last_val: Any = None
                    code_tokens_1d = set(re.findall(r"[^\W\d_]\w*", region.program_code or ""))
                    compiled_1d = None
                    if region.program_lang == "mathcad" and arr_name not in code_tokens_1d:
                        try:
                            fn_reg_1d = region.model_copy(update={"program_target": f"om_idx_fn_tmp({idx_name})"})
                            fn_cand_1d, s_def_1d = execute_program_block(fn_reg_1d, env)
                            if callable(fn_cand_1d):
                                compiled_1d = fn_cand_1d
                                if s_def_1d:
                                    stdout_parts.append(s_def_1d)
                        except Exception:
                            compiled_1d = None
                    sub_reg = region.model_copy(update={"program_target": ""})
                    cur_orig = int(env.get("ORIGIN", origin))
                    for raw_idx in seq:
                        pos = int(round(float(raw_idx.magnitude if isinstance(raw_idx, pint.Quantity) else raw_idx))) - cur_orig
                        if pos < 0:
                            continue
                        idx_val = raw_idx.item() if isinstance(raw_idx, np.generic) else raw_idx
                        if compiled_1d is not None:
                            v_i = compiled_1d(idx_val)
                        else:
                            sub_env = dict(env)
                            sub_env[idx_name] = idx_val
                            v_i, s_i = execute_program_block(sub_reg, sub_env)
                            if s_i:
                                stdout_parts.append(s_i)
                        while len(out_list) <= pos:
                            out_list.append(0.0)
                        out_list[pos] = v_i
                        last_val = v_i
                    if out_list and all(isinstance(el, (int, float, np.number)) and not isinstance(el, (bool, complex)) for el in out_list):
                        env[arr_name] = np.array(out_list, dtype=float)
                    else:
                        env[arr_name] = np.array(out_list, dtype=object)
                    defined_vars.add(arr_name)
                    val, stdout_txt = env[arr_name], "\n".join(stdout_parts)
                else:
                    val, stdout_txt = execute_program_block(region, env)
                if target and not idx_tgt_m and not idx_tgt_2d:
                    if target.startswith("matrix(") and target.endswith(")"):
                        rhs_u = val.units if isinstance(val, pint.Quantity) else None
                        rhs_arr = np.asarray(val.magnitude if isinstance(val, pint.Quantity) else val, dtype=object)
                        lhs_ast = ast.parse(target, mode="eval").body
                        if isinstance(lhs_ast, ast.Call) and lhs_ast.args and isinstance(lhs_ast.args[0], ast.List):
                            for r_i, row_node in enumerate(lhs_ast.args[0].elts):
                                if isinstance(row_node, ast.List):
                                    for c_i, cell_node in enumerate(row_node.elts):
                                        if isinstance(cell_node, ast.Name):
                                            vname = canonicalize_identifier(cell_node.id)
                                            el = rhs_arr[r_i, c_i] if rhs_arr.ndim == 2 else rhs_arr[r_i]
                                            if isinstance(el, np.generic):
                                                el = el.item()
                                            env[vname] = get_ureg().Quantity(el, rhs_u) if (rhs_u is not None and not isinstance(el, pint.Quantity)) else el
                                            defined_vars.add(vname)
                    else:
                        fn_m = re.match(r"^([^\W\d_]\w*)\s*\(", target)
                        key_name = fn_m.group(1) if fn_m else target
                        env[key_name] = val
                        defined_vars.add(key_name)
                        errored_vars.pop(key_name, None)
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
                prog_err = str(exc)
                pt = (region.program_target or "").strip()
                if pt:
                    _poison_failed_lhs(f"{pt} := 0", region.id, prog_err)
                region.result = EvalResult(ok=False, error=prog_err)
            continue

        if region.kind == "plot":
            try:
                active_plot_dl = get_active_deadline()
                now_plot = time.monotonic()
                if plot_time_used > 5.0 or (active_plot_dl is not None and now_plot > active_plot_dl):
                    region.result = EvalResult(ok=False, error="Worksheet plot rendering exceeded 5.0s cumulative budget")
                    continue
                t0_plot = now_plot
                rem_ws = (active_plot_dl - now_plot) if active_plot_dl is not None else 5.0
                per_plot_limit = min(2.5, max(0.3, min(5.0 - plot_time_used, rem_ws)))

                def _plot_eval_helper(raw_expr: str, custom_env: dict[str, Any]) -> Any:
                    if (time.monotonic() - t0_plot) > per_plot_limit:
                        raise RuntimeError("Plot evaluation exceeded time budget")
                    return _eval_helper(raw_expr, custom_env)

                try:
                    series, svg, plot_grid = evaluate_plot_region(region, _plot_eval_helper, env)
                finally:
                    plot_time_used += time.monotonic() - t0_plot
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

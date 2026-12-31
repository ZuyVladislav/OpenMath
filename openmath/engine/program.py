"""Safe execution engine for Mathcad-style program blocks and embedded Python scripts.

Supports:
- Mathcad program syntax: `←` / `:=`, `if / else if / else`, `for`, `while`,
  `break`, `continue`, `try` / `on error`, `return`, implicit last-expression
  return, dynamic ORIGIN-aware 1D/2D array growth on indexed assignments
  (`X[i] ← v`, `M[i, j] ← v`), destructuring targets (`matrix([[a], [b]])`),
  and recursive user program functions (`program_target = "fact(n)"`).
- Full Pint physical units (`mm`, `m`, `MPa`, `kN`, `Q(...)`, `ureg`) inside both
  Mathcad and Python program blocks.
"""

from __future__ import annotations

import ast
import contextlib
import contextvars
import io
import math
import re
import sys
import time
import weakref
from contextlib import redirect_stdout
from typing import Any

import numpy as np
import pint

from openmath.models import Region
from openmath.units import get_ureg, make_quantity, parse_unit, simplify_quantity

_FORBIDDEN_AST_NODES = (
    ast.Import,
    ast.ImportFrom,
    ast.Global,
    ast.Nonlocal,
    ast.AsyncFunctionDef,
    ast.AsyncFor,
    ast.AsyncWith,
    ast.With,
    ast.ClassDef,
    ast.GeneratorExp,
    ast.Yield,
    ast.YieldFrom,
    ast.Await,
)

_FORBIDDEN_ATTRS = frozenset(
    {
        "gi_frame",
        "gi_code",
        "gi_yieldfrom",
        "cr_frame",
        "cr_code",
        "cr_await",
        "ag_frame",
        "ag_code",
        "ag_await",
        "f_globals",
        "f_locals",
        "f_builtins",
        "f_back",
        "f_code",
        "tb_frame",
        "tb_next",
        "func_globals",
        "func_code",
        "func_closure",
        "im_func",
        "im_class",
        "im_self",
        "load",
        "loads",
        "save",
        "savez",
        "savez_compressed",
        "loadtxt",
        "savetxt",
        "genfromtxt",
        "fromregex",
        "fromfile",
        "tofile",
        "memmap",
        "ctypeslib",
        "ctypes",
        "DataSource",
        "testing",
        "f2py",
        "distutils",
    }
)

_FORBIDDEN_NAMES = {
    "__import__",
    "open",
    "exec",
    "eval",
    "compile",
    "input",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "__builtins__",
    "__subclasses__",
    "__class__",
    "__bases__",
}

_SAFE_BUILTINS = {
    "abs": abs,
    "min": min,
    "max": max,
    "sum": sum,
    "len": len,
    "range": range,
    "round": round,
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
    "list": list,
    "tuple": tuple,
    "dict": dict,
    "enumerate": enumerate,
    "zip": zip,
    "sorted": sorted,
    "any": any,
    "all": all,
    "print": print,
    "Exception": Exception,
    "RuntimeError": RuntimeError,
    "ValueError": ValueError,
    "ZeroDivisionError": ZeroDivisionError,
    "TypeError": TypeError,
    "isinstance": isinstance,
    "KeyError": KeyError,
    "IndexError": IndexError,
}

_FUNC_TARGET_RE = re.compile(r"^([^\W\d_]\w*)\s*\(([^)]*)\)$")
_MAX_LOOP_STEPS = 250_000
_MAX_PROGRAM_SECONDS = 8.5
_ACTIVE_DEADLINE: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "openmath_active_deadline", default=None
)
_WORKSHEET_HEAVY_DEADLINE: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "openmath_ws_heavy_deadline", default=None
)
_PROGRAM_CALL_SEQ: int = 0


def get_program_call_count() -> int:
    """Return monotonic counter of user program-function invocations (used for deterministic integrand profiling)."""
    return _PROGRAM_CALL_SEQ


def get_active_deadline() -> float | None:
    """Return the strictest active monotonic execution deadline (program or worksheet heavy budget)."""
    p_dl = _ACTIVE_DEADLINE.get()
    w_dl = _WORKSHEET_HEAVY_DEADLINE.get()
    if p_dl is not None and w_dl is not None:
        return min(p_dl, w_dl)
    return p_dl if p_dl is not None else w_dl


@contextlib.contextmanager
def worksheet_heavy_deadline_context(seconds: float = 13.0):
    """Bound cumulative time spent in heavy programs/integrals across a single worksheet evaluation."""
    parent = _WORKSHEET_HEAVY_DEADLINE.get()
    cand = time.monotonic() + seconds
    eff = min(parent, cand) if parent is not None else cand
    tok = _WORKSHEET_HEAVY_DEADLINE.set(eff)
    try:
        yield eff
    finally:
        _WORKSHEET_HEAVY_DEADLINE.reset(tok)


@contextlib.contextmanager
def program_deadline_context(seconds: float = _MAX_PROGRAM_SECONDS):
    """Enforce a non-extendable execution deadline across nested program/integral calls."""
    parent = get_active_deadline()
    cand = time.monotonic() + seconds
    eff = min(parent, cand) if parent is not None else cand
    tok = _ACTIVE_DEADLINE.set(eff)
    try:
        yield eff
    finally:
        _ACTIVE_DEADLINE.reset(tok)


def _om_check_time(t0: float) -> None:
    now = time.monotonic()
    dl = get_active_deadline()
    if (now - t0) > _MAX_PROGRAM_SECONDS or (dl is not None and now > dl):
        raise ProgramLimitError(f"Program execution exceeded {_MAX_PROGRAM_SECONDS}s time budget")


class SecurityError(RuntimeError):
    """Raised when a program block attempts an unsafe operation."""


class ProgramLimitError(RuntimeError):
    """Raised when a program block exceeds loop iteration or execution time budgets."""


_TRANSPILER_ALLOWED_DUNDER_LOADS = frozenset(
    {
        "__openmath_prog__",
        "__om_unpack_row__",
        "__om_try__",
        "__om_setcol__",
        "__om_setrow__",
        "__om_unit__",
    }
)
_PYTHON_ALLOWED_DUNDER_LOADS = frozenset({"__om_unit__"})


_TRANSPILER_PAR_TMP_RE = re.compile(r"^__om_par_\d+__$")


def _validate_python_ast(code: str, *, allow_transpiler_helpers: bool = False) -> ast.Module:
    """Validate that a program block uses only safe computational Python constructs."""
    tree = ast.parse(code, mode="exec")
    allowed_loads = _TRANSPILER_ALLOWED_DUNDER_LOADS if allow_transpiler_helpers else _PYTHON_ALLOWED_DUNDER_LOADS
    allowed_stores = frozenset({"__result__"}) if allow_transpiler_helpers else frozenset()
    for node in ast.walk(tree):
        if isinstance(node, _FORBIDDEN_AST_NODES):
            raise SecurityError(f"Disallowed statement in program block: {type(node).__name__}")
        if isinstance(node, ast.FunctionDef) and node.name.startswith("__"):
            if not (allow_transpiler_helpers and node.name == "__openmath_prog__"):
                raise SecurityError(f"Disallowed function name in program block: {node.name}")
        if isinstance(node, ast.arg) and node.arg.startswith("__"):
            raise SecurityError(f"Disallowed parameter name in program block: {node.arg}")
        if isinstance(node, ast.Name):
            if node.id in _FORBIDDEN_NAMES:
                raise SecurityError(f"Disallowed identifier in program block: {node.id}")
            if node.id.startswith("__"):
                if allow_transpiler_helpers and _TRANSPILER_PAR_TMP_RE.match(node.id):
                    continue
                if isinstance(node.ctx, ast.Load) and node.id not in allowed_loads:
                    raise SecurityError(f"Disallowed identifier in program block: {node.id}")
                if isinstance(node.ctx, (ast.Store, ast.Del)) and node.id not in allowed_stores:
                    raise SecurityError(f"Disallowed assignment to internal identifier: {node.id}")
        if isinstance(node, ast.Attribute) and (node.attr.startswith("__") or node.attr in _FORBIDDEN_ATTRS):
            raise SecurityError(f"Disallowed attribute access in program block: {node.attr}")
    return tree


class _SafeNumpyProxy:
    """Read-only proxy exposing numerical NumPy APIs while blocking file I/O, pickle, and ctypes."""

    _BLOCKED = frozenset(
        {
            "load",
            "loads",
            "save",
            "savez",
            "savez_compressed",
            "loadtxt",
            "savetxt",
            "genfromtxt",
            "fromregex",
            "fromfile",
            "tofile",
            "memmap",
            "ctypeslib",
            "DataSource",
            "testing",
            "f2py",
            "distutils",
        }
    )

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name in self._BLOCKED:
            raise SecurityError(f"NumPy attribute '{name}' is blocked in program sandbox.")
        return getattr(np, name)


_SAFE_NP_PROXY = _SafeNumpyProxy()


def _strip_dimless_int(val: Any) -> int:
    if isinstance(val, pint.Quantity):
        val = val.to(get_ureg().dimensionless).magnitude if val.dimensionless else val.magnitude
    return int(round(float(val)))


def _check_prog_index(val: Any, origin: int = 0) -> int:
    """Validate an integer Mathcad array index in program blocks and shift by ORIGIN."""
    raw = val
    if isinstance(raw, pint.Quantity):
        if not raw.dimensionless:
            raise IndexError(f"Array index cannot have physical units ({raw.units}).")
        raw = raw.to(get_ureg().dimensionless).magnitude
    fv = float(raw)
    if not math.isfinite(fv) or abs(fv - round(fv)) > 1e-9:
        raise IndexError(f"Array index {fv:g} must be an integer (ORIGIN={origin}).")
    k_val = int(round(fv))
    pos = k_val - origin
    if pos < 0:
        raise IndexError(f"Array index {k_val} is below ORIGIN ({origin}).")
    return pos


_OWNED_ARRS: contextvars.ContextVar[dict[int, weakref.ReferenceType[np.ndarray]] | None] = contextvars.ContextVar(
    "_OWNED_ARRS", default=None
)
_Q_MUL_UNIT_CACHE: dict[tuple[Any, Any], Any] = {}
_Q_DIV_UNIT_CACHE: dict[tuple[Any, Any], Any] = {}
_Q_NON_OFFSET_CACHE: dict[Any, bool] = {}
_UNIT_CACHE_MAX = 4096
_MAX_PROG_ARRAY_INDEX = 2_000_000
_MAX_PROG_MATRIX_CELLS = 4_000_000


def _is_non_offset_unit(u: Any, ureg: Any) -> bool:
    cached = _Q_NON_OFFSET_CACHE.get(u)
    if cached is not None:
        return cached
    try:
        ok = ureg.is_compatible_with(ureg.Quantity(1.0, u), ureg.Quantity(1.0, u)) and not any(
            getattr(ureg._units.get(name), "converter", None) is not None
            and not getattr(ureg._units[name].converter, "is_multiplicative", True)
            for name in u
        )
    except Exception:
        ok = False
    if len(_Q_NON_OFFSET_CACHE) < _UNIT_CACHE_MAX:
        _Q_NON_OFFSET_CACHE[u] = ok
    return ok


def _make_q_fast(ureg: Any, mag: Any, units: Any) -> pint.Quantity:
    q = object.__new__(ureg.Quantity)
    q._magnitude = mag
    q._units = units
    return q


def _detach_owned(val: Any) -> Any:
    owned = _OWNED_ARRS.get()
    if owned is not None:
        if isinstance(val, pint.Quantity) and isinstance(val.magnitude, np.ndarray):
            owned.pop(id(val.magnitude), None)
        elif isinstance(val, np.ndarray):
            owned.pop(id(val), None)
    return val


def _mark_owned(arr: np.ndarray) -> None:
    owned = _OWNED_ARRS.get()
    if owned is not None and isinstance(arr, np.ndarray) and arr.base is None:
        aid = id(arr)
        owned[aid] = weakref.ref(arr, lambda _w, k=aid, d=owned: d.pop(k, None))


@contextlib.contextmanager
def _owned_arrays_context():
    tok = _OWNED_ARRS.set({})
    try:
        yield
    finally:
        _OWNED_ARRS.reset(tok)


def _om_prog_setitem(arr: Any, idx: Any, val: Any, origin: int = 0) -> Any:
    """Mathcad-compatible auto-growing 1D/2D array assignment preserving Pint units."""
    # True copy-on-write check BEFORE binding extra local references to `arr` or `arr._magnitude`:
    # in-place mutation is safe iff `arr` was allocated in the current program scope (`_OWNED_ARRS`),
    # owns its buffer (`base is None`), and has no live aliases anywhere in Python (`refcount <= 3`).
    _owned_map = _OWNED_ARRS.get()
    _can_inplace = False
    if _owned_map is not None:
        if isinstance(arr, pint.Quantity):
            _arr_rc = sys.getrefcount(arr)
            _m_ref = arr._magnitude
            if (
                isinstance(_m_ref, np.ndarray)
                and _m_ref.base is None
                and _arr_rc <= 3
                and sys.getrefcount(_m_ref) <= 3
            ):
                _w = _owned_map.get(id(_m_ref))
                _can_inplace = _w is not None and _w() is _m_ref
            del _m_ref
        elif isinstance(arr, np.ndarray):
            if arr.base is None and sys.getrefcount(arr) <= 3:
                _w = _owned_map.get(id(arr))
                _can_inplace = _w is not None and _w() is arr

    ureg = get_ureg()
    # Unwrap 1-element (e.g. 1x1 matrix dot-product) arrays before scalar insertion
    if isinstance(val, pint.Quantity) and isinstance(val.magnitude, np.ndarray) and val.magnitude.size == 1:
        el0 = val.magnitude.ravel()[0]
        val = ureg.Quantity(el0.item() if isinstance(el0, np.generic) else el0, val.units)
    elif isinstance(val, np.ndarray) and val.size == 1:
        el0 = val.ravel()[0]
        val = el0.item() if isinstance(el0, np.generic) else el0

    if isinstance(idx, tuple) and len(idx) == 2:
        r = _check_prog_index(idx[0], origin)
        c = _check_prog_index(idx[1], origin)
        if r > _MAX_PROG_ARRAY_INDEX or c > _MAX_PROG_ARRAY_INDEX or (r + 1) * (c + 1) > _MAX_PROG_MATRIX_CELLS:
            raise MemoryError(f"2D program matrix index ({r}, {c}) exceeds safety limit")
        if isinstance(val, (np.ndarray, list, dict)) or (
            isinstance(val, pint.Quantity) and isinstance(val.magnitude, np.ndarray)
        ):
            _detach_owned(val)
        arr_u = arr.units if isinstance(arr, pint.Quantity) else None
        raw_arr = arr.magnitude if isinstance(arr, pint.Quantity) else arr
        val_u = val.units if isinstance(val, pint.Quantity) else None
        val_mag_raw = val.magnitude if isinstance(val, pint.Quantity) else val
        val_is_complex = isinstance(val_mag_raw, (complex, np.complexfloating))
        if raw_arr is None or callable(raw_arr):
            init_dt = object if isinstance(val, (str, np.ndarray, list)) else (complex if val_is_complex else float)
            mat = np.zeros((r + 1, c + 1), dtype=init_dt)
            _mark_owned(mat)
            u_out = val_u
        else:
            mat = np.asarray(raw_arr)
            mat_fresh = False
            if mat.ndim == 0:
                mat = np.zeros((r + 1, c + 1), dtype=complex if val_is_complex else float)
                _mark_owned(mat)
                mat_fresh = True
            elif mat.ndim == 1:
                mat = mat.reshape(-1, 1)
            if val_is_complex and mat.dtype != object and not np.iscomplexobj(mat):
                mat = mat.astype(complex)
                _mark_owned(mat)
                mat_fresh = True
            elif np.issubdtype(mat.dtype, np.integer) and isinstance(
                val_mag_raw, (float, np.floating)
            ):
                mat = mat.astype(float)
                _mark_owned(mat)
                mat_fresh = True
            u_out = arr_u
            if mat.shape[0] <= r or mat.shape[1] <= c:
                nr = max(mat.shape[0], r + 1)
                nc = max(mat.shape[1], c + 1)
                if nr * nc > _MAX_PROG_MATRIX_CELLS:
                    raise MemoryError(f"2D program matrix shape ({nr}, {nc}) exceeds safety limit")
                new_mat = np.zeros((nr, nc), dtype=mat.dtype)
                new_mat[: mat.shape[0], : mat.shape[1]] = mat
                _detach_owned(mat)
                mat = new_mat
                _mark_owned(mat)
            elif not mat_fresh and not (_can_inplace and mat is raw_arr):
                mat = mat.copy()
                _mark_owned(mat)
        if u_out is not None and val_u is not None:
            try:
                v_num = float(val.to(u_out).magnitude)
                mat[r, c] = v_num
                return ureg.Quantity(mat, u_out)
            except pint.DimensionalityError:
                # Heterogeneous unit matrix (e.g. structural stiffness matrix mixing N/m, N, N*m)
                obj_mat = np.empty(mat.shape, dtype=object)
                for rr in range(mat.shape[0]):
                    for cc in range(mat.shape[1]):
                        obj_mat[rr, cc] = ureg.Quantity(float(mat[rr, cc]), u_out) if mat[rr, cc] != 0 else 0.0
                obj_mat[r, c] = val
                return obj_mat
        if u_out is None and val_u is not None and (raw_arr is None or callable(raw_arr)):
            mat[r, c] = float(val.magnitude)
            return ureg.Quantity(mat, val_u)
        if u_out is None and val_u is not None:
            if mat.dtype != object:
                if np.all(mat == 0):
                    mat[r, c] = float(val.magnitude)
                    return ureg.Quantity(mat, val_u)
                mat = mat.astype(object)
            mat[r, c] = val
            return mat
        v_store = float(val.magnitude) if isinstance(val, pint.Quantity) else val
        if isinstance(v_store, (str, np.ndarray, list)) and mat.dtype != object:
            mat = mat.astype(object)
        mat[r, c] = v_store
        return ureg.Quantity(mat, u_out) if u_out is not None else mat

    # 1D vector assignment
    i = _check_prog_index(idx, origin)
    if i > _MAX_PROG_ARRAY_INDEX:
        raise MemoryError(f"1D program array index {i} exceeds safety limit")
    arr_u = arr.units if isinstance(arr, pint.Quantity) else None
    raw_arr = arr.magnitude if isinstance(arr, pint.Quantity) else arr
    val_u = val.units if isinstance(val, pint.Quantity) else None

    val_mag_1d = val.magnitude if isinstance(val, pint.Quantity) else val
    val_is_complex_1d = isinstance(val_mag_1d, (complex, np.complexfloating))
    if raw_arr is None or callable(raw_arr) or (isinstance(raw_arr, (int, float, np.number, bool)) and not isinstance(raw_arr, np.ndarray)):
        val_is_nested_arr = isinstance(val, (str, np.ndarray, list, dict)) or (
            isinstance(val, pint.Quantity) and isinstance(val.magnitude, np.ndarray) and val.magnitude.size > 1
        )
        init_dt_1d = object if val_is_nested_arr else (complex if val_is_complex_1d else float)
        vec = np.zeros(i + 1, dtype=init_dt_1d)
        _mark_owned(vec)
        if val_u is not None and not val_is_nested_arr:
            vec[i] = complex(val.magnitude) if val_is_complex_1d else float(val.magnitude)
            return ureg.Quantity(vec, val_u)
        if val_is_nested_arr:
            _detach_owned(val)
        vec[i] = val
        return vec

    if isinstance(raw_arr, np.ndarray) and raw_arr.ndim == 1:
        vec = raw_arr if (len(raw_arr) <= i or _can_inplace) else raw_arr.copy()
    else:
        flat_raw = np.asarray(raw_arr).ravel()
        vec = flat_raw if len(flat_raw) <= i else flat_raw.copy()
    val_is_nested_arr = isinstance(val, (str, np.ndarray, list, dict)) or (
        isinstance(val, pint.Quantity) and isinstance(val.magnitude, np.ndarray) and val.magnitude.size > 1
    )
    if val_is_nested_arr:
        _detach_owned(val)
        if vec.dtype != object:
            if arr_u is not None:
                vec = np.array([ureg.Quantity(float(x), arr_u) if x != 0 else 0.0 for x in vec], dtype=object)
            else:
                vec = vec.astype(object)
        if len(vec) <= i:
            new_vec = np.zeros(i + 1, dtype=object)
            new_vec[: len(vec)] = vec
            _detach_owned(vec)
            vec = new_vec
        _mark_owned(vec)
        vec[i] = val
        return vec
    if val_is_complex_1d and vec.dtype != object and not np.iscomplexobj(vec):
        _detach_owned(vec)
        vec = vec.astype(complex)
    elif np.issubdtype(vec.dtype, np.integer) and isinstance(
        val_mag_1d, (float, np.floating)
    ):
        _detach_owned(vec)
        vec = vec.astype(float)
    if len(vec) <= i:
        new_vec = np.zeros(i + 1, dtype=vec.dtype)
        new_vec[: len(vec)] = vec
        _detach_owned(vec)
        vec = new_vec
    _mark_owned(vec)
    if arr_u is not None and val_u is not None:
        try:
            vec[i] = float(val.to(arr_u).magnitude)
            return ureg.Quantity(vec, arr_u)
        except pint.DimensionalityError:
            # Heterogeneous 1D vector (e.g. structural load vector mixing forces N and moments N*m)
            obj_vec = np.empty(len(vec), dtype=object)
            for idx_k in range(len(vec)):
                el_k = vec[idx_k]
                obj_vec[idx_k] = ureg.Quantity(float(el_k), arr_u) if el_k != 0 else 0.0
            obj_vec[i] = val
            return obj_vec
    if arr_u is None and val_u is not None:
        all_zero = (
            bool(np.all(vec == 0))
            if vec.dtype != object
            else all(isinstance(x, (int, float, np.number)) and x == 0 for x in vec.flat)
        )
        if all_zero:
            vec = np.zeros(len(vec), dtype=float)
            vec[i] = float(val.magnitude)
            return ureg.Quantity(vec, val_u)
        if vec.dtype != object:
            vec = vec.astype(object)
        vec[i] = val
        return vec
    v_store = float(val.magnitude) if isinstance(val, pint.Quantity) else val
    if isinstance(v_store, (str, np.ndarray, list, dict)) and vec.dtype != object:
        vec = vec.astype(object)
    vec[i] = v_store
    return ureg.Quantity(vec, arr_u) if arr_u is not None else vec


def _om_prog_getitem(arr: Any, idx: Any, origin: int = 0) -> Any:
    """Mathcad ORIGIN-aware 1D/2D indexing inside program blocks (strictly rejects negative indices)."""
    ureg = get_ureg()

    def _chk_idx(raw_k: Any) -> int:
        return _check_prog_index(raw_k, origin)

    if isinstance(idx, tuple):
        norm_idx = tuple(_chk_idx(k) for k in idx)
        if isinstance(arr, pint.Quantity):
            m = arr.magnitude
            if isinstance(m, np.ndarray) and m.ndim == 1 and len(norm_idx) == 2 and norm_idx[0] == 0:
                el = m[norm_idx[1]]
            else:
                el = m[norm_idx]
            return ureg.Quantity(el.item() if isinstance(el, np.generic) else el, arr.units)
        if isinstance(arr, np.ndarray) and arr.ndim == 1 and len(norm_idx) == 2 and norm_idx[0] == 0:
            el = arr[norm_idx[1]]
        else:
            el = arr[norm_idx]
        return el.item() if isinstance(el, np.generic) else el
    if isinstance(idx, np.ndarray):
        idxs = np.asarray(idx, dtype=int) - origin
        if np.any(idxs < 0):
            raise IndexError(f"Array index below ORIGIN ({origin}).")
        if isinstance(arr, pint.Quantity) and isinstance(arr.magnitude, np.ndarray):
            m = arr.magnitude
            if m.ndim == 2 and (m.shape[1] == 1 or m.shape[0] == 1):
                return ureg.Quantity(m.ravel()[idxs], arr.units)
            return ureg.Quantity(m[idxs], arr.units)
        if isinstance(arr, np.ndarray):
            if arr.ndim == 2 and (arr.shape[1] == 1 or arr.shape[0] == 1):
                return arr.ravel()[idxs]
            return arr[idxs]
    i0 = _chk_idx(idx)
    if isinstance(arr, pint.Quantity) and isinstance(arr.magnitude, np.ndarray):
        a = arr.magnitude
        el = a.ravel()[i0] if (a.ndim == 2 and (a.shape[1] == 1 or a.shape[0] == 1)) else a[i0]
        return ureg.Quantity(el.item() if isinstance(el, np.generic) else el, arr.units)
    if isinstance(arr, np.ndarray) and arr.ndim == 2 and (arr.shape[1] == 1 or arr.shape[0] == 1):
        el = arr.ravel()[i0]
        return el.item() if isinstance(el, np.generic) else el
    el = arr[i0]
    return el.item() if isinstance(el, np.generic) else el


_IN_VEC_SUM = False


def _om_prog_mul(left: Any, right: Any) -> Any:
    """Mathcad-compatible `*` inside program blocks: matrix multiply for 2D arrays, dot for vectors, elementwise in vectorized sums."""
    tl = type(left)
    tr = type(right)
    if (tl is float or tl is int) and (tr is float or tr is int):
        return left * right
    l_is_q = isinstance(left, pint.Quantity)
    r_is_q = isinstance(right, pint.Quantity)
    if l_is_q and r_is_q:
        lm = left._magnitude
        rm = right._magnitude
        if isinstance(lm, (int, float)) and isinstance(rm, (int, float)) and not isinstance(lm, bool) and not isinstance(rm, bool):
            ureg = get_ureg()
            lu, ru = left._units, right._units
            key = (lu, ru)
            pu = _Q_MUL_UNIT_CACHE.get(key)
            if pu is None and _is_non_offset_unit(lu, ureg) and _is_non_offset_unit(ru, ureg):
                pu = lu * ru
                if len(_Q_MUL_UNIT_CACHE) < _UNIT_CACHE_MAX:
                    _Q_MUL_UNIT_CACHE[key] = pu
            if pu is not None:
                return _make_q_fast(ureg, lm * rm, pu)
    elif l_is_q and isinstance(right, (int, float)) and not isinstance(right, bool):
        lm = left._magnitude
        if isinstance(lm, (int, float)) and not isinstance(lm, bool):
            ureg = get_ureg()
            if _is_non_offset_unit(left._units, ureg):
                return _make_q_fast(ureg, lm * right, left._units)
    elif r_is_q and isinstance(left, (int, float)) and not isinstance(left, bool):
        rm = right._magnitude
        if isinstance(rm, (int, float)) and not isinstance(rm, bool):
            ureg = get_ureg()
            if _is_non_offset_unit(right._units, ureg):
                return _make_q_fast(ureg, left * rm, right._units)
    l_is_arr = isinstance(left, np.ndarray) or (l_is_q and isinstance(left.magnitude, np.ndarray))
    r_is_arr = isinstance(right, np.ndarray) or (r_is_q and isinstance(right.magnitude, np.ndarray))
    if l_is_arr and r_is_arr and not _IN_VEC_SUM:
        lu = left.units if isinstance(left, pint.Quantity) else None
        ru = right.units if isinstance(right, pint.Quantity) else None
        la = np.asarray(left.magnitude if isinstance(left, pint.Quantity) else left)
        ra = np.asarray(right.magnitude if isinstance(right, pint.Quantity) else right)
        # Mathcad dot product for two 1D vectors (n,) or column vectors (n, 1)
        l_col = la.ndim == 2 and la.shape[1] == 1
        r_col = ra.ndim == 2 and ra.shape[1] == 1
        if (
            la.dtype != object
            and ra.dtype != object
            and (
                (la.ndim == 1 and ra.ndim == 1 and la.shape[0] == ra.shape[0] and la.shape[0] > 1)
                or (l_col and r_col and la.shape[0] == ra.shape[0] and la.shape[0] > 1)
            )
        ):
            dot_val = np.vdot(la.ravel(), ra.ravel())
            if isinstance(dot_val, np.generic):
                dot_val = dot_val.item()
            if lu is not None and ru is not None:
                return get_ureg().Quantity(dot_val, lu * ru)
            if lu is not None:
                return get_ureg().Quantity(dot_val, lu)
            if ru is not None:
                return get_ureg().Quantity(dot_val, ru)
            return dot_val
        if (
            (la.ndim == 2 and ra.ndim == 2 and la.shape[1] == ra.shape[0])
            or (la.ndim == 2 and ra.ndim == 1 and la.shape[1] == ra.shape[0])
            or (la.ndim == 1 and ra.ndim == 2 and la.shape[0] == ra.shape[0])
        ):
            if la.dtype == object or ra.dtype == object:
                la2 = la.reshape(1, -1) if la.ndim == 1 else la
                ra2 = ra.reshape(-1, 1) if ra.ndim == 1 else ra
                m, k = la2.shape
                p = ra2.shape[1]
                ureg = get_ureg()
                out = np.empty((m, p), dtype=object)
                for i in range(m):
                    for j in range(p):
                        acc = None
                        for t in range(k):
                            a_el = ureg.Quantity(la2[i, t], lu) if lu is not None else la2[i, t]
                            b_el = ureg.Quantity(ra2[t, j], ru) if ru is not None else ra2[t, j]
                            a_mag = a_el.magnitude if isinstance(a_el, pint.Quantity) else a_el
                            b_mag = b_el.magnitude if isinstance(b_el, pint.Quantity) else b_el
                            if (isinstance(a_mag, (int, float, np.number)) and float(a_mag) == 0.0) or (
                                isinstance(b_mag, (int, float, np.number)) and float(b_mag) == 0.0
                            ):
                                continue
                            term = a_el * b_el
                            if isinstance(term, pint.Quantity):
                                term = term.to_base_units()
                            if acc is None:
                                acc = term
                            else:
                                acc = acc + term
                        out[i, j] = acc if acc is not None else 0.0
                return out.ravel() if (p == 1 and ra.ndim == 1) else out
            res = la @ ra
            if lu is not None and ru is not None:
                return get_ureg().Quantity(res, lu * ru)
            if lu is not None:
                return get_ureg().Quantity(res, lu)
            if ru is not None:
                return get_ureg().Quantity(res, ru)
            return res
    if isinstance(left, np.ndarray) and left.dtype == object and not isinstance(right, np.ndarray):
        out = np.empty(left.shape, dtype=object)
        for idx in np.ndindex(left.shape):
            out[idx] = left[idx] * right
        return out
    if isinstance(right, np.ndarray) and right.dtype == object and not isinstance(left, np.ndarray):
        out = np.empty(right.shape, dtype=object)
        for idx in np.ndindex(right.shape):
            out[idx] = left * right[idx]
        return out
    return left * right


def _om_prog_pow(left: Any, right: Any) -> Any:
    """Mathcad-compatible `**` inside program blocks supporting matrix / array-of-matrix inversion."""
    if not isinstance(left, np.ndarray):
        if (
            isinstance(left, int)
            and isinstance(right, int)
            and not isinstance(left, bool)
            and not isinstance(right, bool)
            and right > 1024
            and abs(left) > 1
        ):
            return float(left) ** float(right)
        return left**right
    exp_i: int | None = None
    if isinstance(right, (int, np.integer)) and not isinstance(right, bool):
        exp_i = int(right)
    elif isinstance(right, (float, np.floating)) and np.isfinite(right) and float(right).is_integer():
        exp_i = int(round(float(right)))
    if exp_i is not None and isinstance(left, np.ndarray):
        if left.ndim == 2 and left.shape[0] == left.shape[1] and left.shape[0] > 0:
            if left.dtype != object:
                try:
                    return np.linalg.matrix_power(np.asarray(left, dtype=float), exp_i)
                except (np.linalg.LinAlgError, ValueError, TypeError):
                    pass
        elif left.ndim == 1 and left.dtype == object and len(left) > 0:
            sample = next((x for x in left if x is not None), None)
            if isinstance(sample, np.ndarray) and sample.ndim == 2 and sample.shape[0] == sample.shape[1]:
                out = np.empty(left.shape, dtype=object)
                all_ok = True
                for idx, el in enumerate(left):
                    if isinstance(el, np.ndarray) and el.ndim == 2 and el.shape[0] == el.shape[1]:
                        try:
                            out[idx] = np.linalg.matrix_power(np.asarray(el, dtype=float), exp_i)
                        except (np.linalg.LinAlgError, ValueError, TypeError):
                            all_ok = False
                            break
                    else:
                        all_ok = False
                        break
                if all_ok:
                    return out
    return left**right


def _om_prog_sub(left: Any, right: Any) -> Any:
    """Fast Pint-aware `-` inside Mathcad program blocks."""
    tl = type(left)
    tr = type(right)
    if (tl is float or tl is int) and (tr is float or tr is int):
        return left - right
    if isinstance(left, pint.Quantity) and isinstance(right, pint.Quantity):
        lm, rm = left._magnitude, right._magnitude
        if (
            left._units == right._units
            and isinstance(lm, (int, float))
            and isinstance(rm, (int, float))
            and not isinstance(lm, bool)
            and not isinstance(rm, bool)
        ):
            ureg = get_ureg()
            if _is_non_offset_unit(left._units, ureg):
                return _make_q_fast(ureg, lm - rm, left._units)
    return left - right


def _om_prog_div(left: Any, right: Any) -> Any:
    """Fast Pint-aware `/` inside Mathcad program blocks."""
    tl = type(left)
    tr = type(right)
    if (tl is float or tl is int) and (tr is float or tr is int):
        return left / right
    l_is_q = isinstance(left, pint.Quantity)
    r_is_q = isinstance(right, pint.Quantity)
    if l_is_q and r_is_q:
        lm, rm = left._magnitude, right._magnitude
        if isinstance(lm, (int, float)) and isinstance(rm, (int, float)) and not isinstance(lm, bool) and not isinstance(rm, bool):
            ureg = get_ureg()
            lu, ru = left._units, right._units
            key = (lu, ru)
            du = _Q_DIV_UNIT_CACHE.get(key)
            if du is None and _is_non_offset_unit(lu, ureg) and _is_non_offset_unit(ru, ureg):
                du = lu / ru
                if len(_Q_DIV_UNIT_CACHE) < _UNIT_CACHE_MAX:
                    _Q_DIV_UNIT_CACHE[key] = du
            if du is not None:
                return _make_q_fast(ureg, lm / rm, du)
    elif l_is_q and isinstance(right, (int, float)) and not isinstance(right, bool):
        lm = left._magnitude
        if isinstance(lm, (int, float)) and not isinstance(lm, bool):
            ureg = get_ureg()
            if _is_non_offset_unit(left._units, ureg):
                return _make_q_fast(ureg, lm / right, left._units)
    return left / right


def _om_prog_add(left: Any, right: Any) -> Any:
    """Mathcad-compatible `+` inside program blocks supporting zero-initialized arrays + Quantity matrices."""
    tl = type(left)
    tr = type(right)
    if (tl is float or tl is int) and (tr is float or tr is int):
        return left + right
    if isinstance(left, pint.Quantity) and isinstance(right, pint.Quantity):
        lm, rm = left._magnitude, right._magnitude
        if (
            left._units == right._units
            and isinstance(lm, (int, float))
            and isinstance(rm, (int, float))
            and not isinstance(lm, bool)
            and not isinstance(rm, bool)
        ):
            ureg = get_ureg()
            if _is_non_offset_unit(left._units, ureg):
                return _make_q_fast(ureg, lm + rm, left._units)
    if isinstance(left, (int, float, np.integer, np.floating)) and not isinstance(left, bool) and float(left) == 0.0:
        return right
    if isinstance(right, (int, float, np.integer, np.floating)) and not isinstance(right, bool) and float(right) == 0.0:
        return left
    la = left.magnitude if isinstance(left, pint.Quantity) else left
    ra = right.magnitude if isinstance(right, pint.Quantity) else right
    if isinstance(la, np.ndarray) and isinstance(ra, np.ndarray) and la.shape == ra.shape:
        if la.dtype == object or ra.dtype == object:
            lu = left.units if isinstance(left, pint.Quantity) else None
            ru = right.units if isinstance(right, pint.Quantity) else None
            ureg = get_ureg()
            out = np.empty(la.shape, dtype=object)
            for idx in np.ndindex(la.shape):
                a_el = ureg.Quantity(la[idx], lu) if lu is not None else la[idx]
                b_el = ureg.Quantity(ra[idx], ru) if ru is not None else ra[idx]
                if isinstance(a_el, (int, float, np.integer, np.floating)) and not isinstance(a_el, bool) and float(a_el) == 0.0:
                    out[idx] = b_el
                elif isinstance(b_el, (int, float, np.integer, np.floating)) and not isinstance(b_el, bool) and float(b_el) == 0.0:
                    out[idx] = a_el
                else:
                    out[idx] = a_el + b_el
            return out
        if not isinstance(left, pint.Quantity) and isinstance(right, pint.Quantity) and np.all(la == 0):
            return right
        if isinstance(left, pint.Quantity) and not isinstance(right, pint.Quantity) and np.all(ra == 0):
            return left
    return left + right


def _om_iter_range(seq: Any) -> Any:
    """Iterate cleanly over Mathcad mrange/Quantity/ndarray/list/scalar in `for` loops."""
    if isinstance(seq, pint.Quantity):
        mag = seq.magnitude
        if not isinstance(mag, np.ndarray):
            return [seq]
        arr = np.asarray(mag).ravel()
        u = seq.units
        return [get_ureg().Quantity(float(v), u) for v in arr]
    if isinstance(seq, (int, float, np.number, bool)):
        return [int(seq) if isinstance(seq, (int, np.integer)) else seq]
    if isinstance(seq, np.ndarray):
        out = []
        for v in seq.ravel():
            if isinstance(v, (int, np.integer)):
                out.append(int(v))
            elif isinstance(v, (float, np.floating)) and float(v).is_integer():
                out.append(int(round(float(v))))
            else:
                out.append(v.item() if isinstance(v, np.generic) else v)
        return out
    return seq


_GL8_X, _GL8_W = np.polynomial.legendre.leggauss(8)
_GL16_X, _GL16_W = np.polynomial.legendre.leggauss(16)
_GL32_X, _GL32_W = np.polynomial.legendre.leggauss(32)


def _om_prog_integrate(fn: Any, a: Any, b: Any) -> Any:
    """Pint-aware definite integral inside Mathcad program blocks.

    Uses staged Gauss-Legendre quadrature (8 -> 16 -> 32 nodes) for speed inside
    nested program loops, automatically falling back to bounded adaptive `quad`
    for piecewise/non-smooth integrands.
    """
    from scipy import integrate as sp_integrate

    ureg = get_ureg()
    x_unit = a.units if isinstance(a, pint.Quantity) else (b.units if isinstance(b, pint.Quantity) else None)
    a_val = float(a.to(x_unit).magnitude) if (x_unit is not None and isinstance(a, pint.Quantity)) else float(a)
    b_val = float(b.to(x_unit).magnitude) if (x_unit is not None and isinstance(b, pint.Quantity)) else float(b)
    if abs(b_val - a_val) < 1e-15:
        sample = fn(ureg.Quantity(a_val, x_unit) if x_unit is not None else a_val)
        f_unit = sample.units if isinstance(sample, pint.Quantity) else None
        if f_unit is not None and x_unit is not None:
            return ureg.Quantity(0.0, f_unit * x_unit)
        if f_unit is not None:
            return ureg.Quantity(0.0, f_unit)
        return ureg.Quantity(0.0, x_unit) if x_unit is not None else 0.0

    half = 0.5 * (b_val - a_val)
    mid = 0.5 * (a_val + b_val)
    sample = fn(ureg.Quantity(mid, x_unit) if x_unit is not None else mid)
    f_unit = sample.units if isinstance(sample, pint.Quantity) else None

    def _f_scalar(xv: float) -> float:
        dl = get_active_deadline()
        if dl is not None and time.monotonic() > dl:
            raise RuntimeError(f"Program execution exceeded {_MAX_PROGRAM_SECONDS}s time budget")
        arg = ureg.Quantity(xv, x_unit) if x_unit is not None else xv
        val = fn(arg)
        if isinstance(val, pint.Quantity):
            if f_unit is None or val.units == f_unit:
                return float(val.magnitude)
            return float(val.to(f_unit).magnitude)
        return float(val)

    # Staged Gauss-Legendre quadrature (8 -> 16 -> 32 -> 4-panel GL16 / adaptive GL8)
    seq0 = _PROGRAM_CALL_SEQ
    t_int0 = time.monotonic()
    i8 = half * float(sum(_GL8_W[k] * _f_scalar(mid + half * float(_GL8_X[k])) for k in range(8)))
    nested_prog = _PROGRAM_CALL_SEQ != seq0
    i16 = half * float(sum(_GL16_W[k] * _f_scalar(mid + half * float(_GL16_X[k])) for k in range(16)))
    if abs(i16 - i8) / max(1e-12, abs(i16)) <= 2e-3:
        res_val = i16
    else:
        i32 = half * float(sum(_GL32_W[k] * _f_scalar(mid + half * float(_GL32_X[k])) for k in range(32)))
        if abs(i32 - i16) / max(1e-12, abs(i32)) <= 3e-3:
            res_val = i32
        else:
            def _gl16_seg(lo: float, hi: float) -> float:
                h = 0.5 * (hi - lo)
                m = 0.5 * (hi + lo)
                return h * float(sum(_GL16_W[k] * _f_scalar(m + h * float(_GL16_X[k])) for k in range(16)))

            sub_dl = get_active_deadline()
            if sub_dl is not None and (sub_dl - time.monotonic()) < 1.5:
                res_val = i32
            elif nested_prog or (time.monotonic() - t_int0) > 0.002:
                # Fast 4-panel GL16 for heavy nested program integrands inside loops
                edges = np.linspace(a_val, b_val, 5)
                res_val = sum(_gl16_seg(float(edges[s_i]), float(edges[s_i + 1])) for s_i in range(4))
            else:
                # Priority adaptive GL8 bisection for fast non-smooth/singular/oscillatory integrands
                def _gl8_seg(lo: float, hi: float) -> float:
                    h = 0.5 * (hi - lo)
                    m = 0.5 * (hi + lo)
                    return h * float(sum(_GL8_W[k] * _f_scalar(m + h * float(_GL8_X[k])) for k in range(8)))

                edges = np.linspace(a_val, b_val, 5)
                panels: list[tuple[float, float, float, float, float, float, int]] = []
                for s_i in range(4):
                    lo_s, hi_s = float(edges[s_i]), float(edges[s_i + 1])
                    mid_s = 0.5 * (lo_s + hi_s)
                    whole_s = _gl8_seg(lo_s, hi_s)
                    il_s = _gl8_seg(lo_s, mid_s)
                    ir_s = _gl8_seg(mid_s, hi_s)
                    panels.append((abs(il_s + ir_s - whole_s), lo_s, hi_s, il_s + ir_s, il_s, ir_s, 1))
                tol_s = 1e-4 * max(1e-12, abs(sum(p[3] for p in panels)))
                for _ in range(12):
                    best_idx = -1
                    best_err = tol_s
                    for p_idx, p_item in enumerate(panels):
                        if p_item[0] > best_err and p_item[6] < 12:
                            best_err = p_item[0]
                            best_idx = p_idx
                    if best_idx < 0:
                        break
                    _, lo_b, hi_b, _, il_b, ir_b, d_b = panels.pop(best_idx)
                    m_b = 0.5 * (lo_b + hi_b)
                    ml_b = 0.5 * (lo_b + m_b)
                    ill_b = _gl8_seg(lo_b, ml_b)
                    ilr_b = _gl8_seg(ml_b, m_b)
                    mr_b = 0.5 * (m_b + hi_b)
                    irl_b = _gl8_seg(m_b, mr_b)
                    irr_b = _gl8_seg(mr_b, hi_b)
                    panels.append((abs(ill_b + ilr_b - il_b), lo_b, m_b, ill_b + ilr_b, ill_b, ilr_b, d_b + 1))
                    panels.append((abs(irl_b + irr_b - ir_b), m_b, hi_b, irl_b + irr_b, irl_b, irr_b, d_b + 1))
                res_val = sum(p[3] for p in panels)

    if f_unit is not None and x_unit is not None:
        return ureg.Quantity(float(res_val), f_unit * x_unit)
    if f_unit is not None:
        return ureg.Quantity(float(res_val), f_unit)
    if x_unit is not None:
        return ureg.Quantity(float(res_val), x_unit)
    return float(res_val)


def _om_prog_diff(fn: Any, at: Any, order: Any = 1) -> Any:
    """Pint-aware numerical central-difference derivative inside Mathcad program blocks."""
    ureg = get_ureg()
    x_unit = at.units if isinstance(at, pint.Quantity) else None
    x0 = float(at.magnitude) if isinstance(at, pint.Quantity) else float(at)
    n_ord = int(round(float(order.magnitude if isinstance(order, pint.Quantity) else order)))
    n_ord = max(1, min(4, n_ord))
    h = max(1e-6, 1e-6 * abs(x0)) if n_ord == 1 else max(1e-4, 1e-4 * abs(x0))

    def _eval(xv: float) -> Any:
        arg = ureg.Quantity(xv, x_unit) if x_unit is not None else xv
        return fn(arg)

    if n_ord == 1:
        fp = _eval(x0 + h)
        fm = _eval(x0 - h)
        den = ureg.Quantity(2.0 * h, x_unit) if x_unit is not None else (2.0 * h)
        return (fp - fm) / den
    if n_ord == 2:
        fp = _eval(x0 + h)
        f0 = _eval(x0)
        fm = _eval(x0 - h)
        den = ureg.Quantity(h * h, x_unit ** 2) if x_unit is not None else (h * h)
        return (fp - 2.0 * f0 + fm) / den
    # Recursive central difference for order 3..4
    return _om_prog_diff(lambda t: _om_prog_diff(fn, t, n_ord - 1), at, 1)


def _om_prog_summation(fn: Any, a: Any, b: Any = None, is_prod: bool = False) -> Any:
    """Pint-aware summation / mproduct inside Mathcad program blocks (vectorized fast path)."""
    t0 = time.monotonic()
    if b is None:
        seq = _om_iter_range(a)
        acc: Any = None
        for idx_i, item in enumerate(seq):
            if (idx_i & 63) == 0 and (time.monotonic() - t0) > 4.0:
                raise RuntimeError("Program summation/product exceeded 4.0s time budget")
            term = fn(item)
            if acc is None:
                acc = term
            else:
                acc = _om_prog_mul(acc, term) if is_prod else _om_prog_add(acc, term)
        return acc if acc is not None else (1.0 if is_prod else 0.0)

    start = _strip_dimless_int(a)
    end = _strip_dimless_int(b)
    if end < start:
        return 1.0 if is_prod else 0.0
    if end - start > 50_000:
        raise RuntimeError(f"Program summation/product range too large ({end - start + 1} iterations)")

    # Vectorized fast path: evaluate fn(np.arange(start, end + 1)) in one NumPy call
    if end - start >= 4:
        global _IN_VEC_SUM
        prev_flag = _IN_VEC_SUM
        _IN_VEC_SUM = True
        try:
            k_vec = np.arange(start, end + 1, dtype=int)
            vec_res = fn(k_vec)
            if isinstance(vec_res, pint.Quantity) and isinstance(vec_res.magnitude, np.ndarray) and vec_res.magnitude.shape == k_vec.shape:
                agg = float(np.prod(vec_res.magnitude) if is_prod else np.sum(vec_res.magnitude))
                return get_ureg().Quantity(agg, vec_res.units ** k_vec.size if is_prod else vec_res.units)
            if isinstance(vec_res, np.ndarray) and vec_res.shape == k_vec.shape and vec_res.dtype != object:
                return float(np.prod(vec_res) if is_prod else np.sum(vec_res))
        except Exception:
            pass
        finally:
            _IN_VEC_SUM = prev_flag

    acc = None
    for idx_i, k in enumerate(range(start, end + 1)):
        if (idx_i & 63) == 0 and (time.monotonic() - t0) > 4.0:
            raise RuntimeError("Program summation/product exceeded 4.0s time budget")
        term = fn(k)
        if acc is None:
            acc = term
        else:
            acc = _om_prog_mul(acc, term) if is_prod else _om_prog_add(acc, term)
    return acc if acc is not None else (1.0 if is_prod else 0.0)


_DIMLESS_SCALE_CACHE: dict[Any, float | None] = {}


def _dimless_scale(u: Any, ureg: Any) -> float | None:
    """Return cached conversion factor to dimensionless, or None if unit is dimensional."""
    val = _DIMLESS_SCALE_CACHE.get(u)
    if val is not None or u in _DIMLESS_SCALE_CACHE:
        return val
    try:
        q = ureg.Quantity(1.0, u)
        factor: float | None = float(q.to(ureg.dimensionless).magnitude) if q.dimensionless else None
    except Exception:
        factor = None
    if len(_DIMLESS_SCALE_CACHE) < 512:
        _DIMLESS_SCALE_CACHE[u] = factor
    return factor


def _om_prog_cmp(op_code: str, left: Any, right: Any) -> bool:
    """Pint-safe comparison inside Mathcad program blocks (handles Quantity vs 0 and 1x1 arrays)."""
    # Fast path for plain Python scalars
    if type(left) in (int, float) and type(right) in (int, float):
        if op_code == "<":
            return left < right
        if op_code == "<=":
            return left <= right
        if op_code == ">":
            return left > right
        if op_code == ">=":
            return left >= right
        if op_code == "==":
            return left == right
        if op_code == "!=":
            return left != right
    # Fast path for same-unit scalar Pint quantities (skips Pint Quantity.__new__ & unit validation)
    if (
        isinstance(left, pint.Quantity)
        and isinstance(right, pint.Quantity)
        and left._units == right._units
        and isinstance(left._magnitude, (int, float, np.number))
        and isinstance(right._magnitude, (int, float, np.number))
    ):
        left, right = left._magnitude, right._magnitude
        if op_code == "<":
            return bool(left < right)
        if op_code == "<=":
            return bool(left <= right)
        if op_code == ">":
            return bool(left > right)
        if op_code == ">=":
            return bool(left >= right)
        if op_code == "==":
            return bool(left == right)
        if op_code == "!=":
            return bool(left != right)
    ureg = get_ureg()
    # Fast path for scalar dimensionless-compound Quantity vs scalar (avoids 100k Pint conversions in loops)
    if (
        isinstance(left, pint.Quantity)
        and isinstance(right, (int, float, np.number))
        and isinstance(left._magnitude, (int, float, np.number))
    ):
        sc = _dimless_scale(left._units, ureg)
        if sc is not None:
            left = left._magnitude * sc
            if op_code == "<":
                return bool(left < right)
            if op_code == "<=":
                return bool(left <= right)
            if op_code == ">":
                return bool(left > right)
            if op_code == ">=":
                return bool(left >= right)
            if op_code == "==":
                return bool(left == right)
            if op_code == "!=":
                return bool(left != right)
    elif (
        isinstance(right, pint.Quantity)
        and isinstance(left, (int, float, np.number))
        and isinstance(right._magnitude, (int, float, np.number))
    ):
        sc = _dimless_scale(right._units, ureg)
        if sc is not None:
            right = right._magnitude * sc
            if op_code == "<":
                return bool(left < right)
            if op_code == "<=":
                return bool(left <= right)
            if op_code == ">":
                return bool(left > right)
            if op_code == ">=":
                return bool(left >= right)
            if op_code == "==":
                return bool(left == right)
            if op_code == "!=":
                return bool(left != right)
    # Fast path for scalar Quantity vs 0 (multiplicative units share sign with magnitude)
    if isinstance(left, pint.Quantity) and type(right) in (int, float) and right == 0 and isinstance(left._magnitude, (int, float, np.number)):
        if left._units and all(u not in ("degree_Celsius", "degree_Fahrenheit", "degC", "degF") for u in left._units):
            left = left._magnitude
            if op_code == "<":
                return bool(left < 0)
            if op_code == "<=":
                return bool(left <= 0)
            if op_code == ">":
                return bool(left > 0)
            if op_code == ">=":
                return bool(left >= 0)
            if op_code == "==":
                return bool(left == 0)
            if op_code == "!=":
                return bool(left != 0)
    if isinstance(left, pint.Quantity) and isinstance(left.magnitude, np.ndarray) and left.magnitude.size == 1:
        left = ureg.Quantity(left.magnitude.item(), left.units)
    elif isinstance(left, np.ndarray) and left.size == 1:
        left = left.item()
    if isinstance(right, pint.Quantity) and isinstance(right.magnitude, np.ndarray) and right.magnitude.size == 1:
        right = ureg.Quantity(right.magnitude.item(), right.units)
    elif isinstance(right, np.ndarray) and right.size == 1:
        right = right.item()
    if isinstance(left, pint.Quantity) and not isinstance(right, pint.Quantity):
        if isinstance(right, (int, float, np.number)) and float(right) == 0.0:
            right = ureg.Quantity(0.0, left.units)
        elif left.dimensionless:
            left = float(left.to(ureg.dimensionless).magnitude)
    elif isinstance(right, pint.Quantity) and not isinstance(left, pint.Quantity):
        if isinstance(left, (int, float, np.number)) and float(left) == 0.0:
            left = ureg.Quantity(0.0, right.units)
        elif right.dimensionless:
            right = float(right.to(ureg.dimensionless).magnitude)
    if op_code == "==":
        return bool(left == right)
    if op_code == "!=":
        return bool(left != right)
    if op_code == "<":
        return bool(left < right)
    if op_code == "<=":
        return bool(left <= right)
    if op_code == ">":
        return bool(left > right)
    if op_code == ">=":
        return bool(left >= right)
    raise ValueError(f"Unsupported comparison operator: {op_code}")


def _om_prog_setcol(arr: Any, col_idx: Any, val: Any, origin: int = 0) -> Any:
    """Assign a column vector `val` into column `col_idx` of 2D matrix `arr` (auto-growing)."""
    c = _check_prog_index(col_idx, origin)
    col_u = val.units if isinstance(val, pint.Quantity) else None
    col_raw = np.asarray(val.magnitude if isinstance(val, pint.Quantity) else val).ravel()
    n_rows = int(col_raw.shape[0])
    if arr is None:
        mat = np.zeros((n_rows, c + 1), dtype=col_raw.dtype if col_raw.dtype != object else object)
        mat[:, c] = col_raw
        return get_ureg().Quantity(mat, col_u) if col_u is not None else mat
    arr_u = arr.units if isinstance(arr, pint.Quantity) else None
    base = np.asarray(arr.magnitude if isinstance(arr, pint.Quantity) else arr)
    if base.ndim <= 1:
        base = base.reshape(-1, 1)
    r_need = max(base.shape[0], n_rows)
    c_need = max(base.shape[1], c + 1)
    dtype = object if (base.dtype == object or col_raw.dtype == object) else np.result_type(base.dtype, col_raw.dtype, np.float64)
    out = np.zeros((r_need, c_need), dtype=dtype)
    out[: base.shape[0], : base.shape[1]] = base
    if arr_u is not None and col_u is not None and arr_u != col_u:
        col_raw = np.asarray(val.to(arr_u).magnitude).ravel()
    out[:n_rows, c] = col_raw
    out_u = arr_u if arr_u is not None else col_u
    return get_ureg().Quantity(out, out_u) if out_u is not None else out


def _om_prog_setrow(arr: Any, row_idx: Any, val: Any, origin: int = 0) -> Any:
    """Assign a row vector `val` into row `row_idx` of 2D matrix `arr` (auto-growing)."""
    r = _check_prog_index(row_idx, origin)
    row_u = val.units if isinstance(val, pint.Quantity) else None
    row_raw = np.asarray(val.magnitude if isinstance(val, pint.Quantity) else val).ravel()
    n_cols = int(row_raw.shape[0])
    if arr is None:
        mat = np.zeros((r + 1, n_cols), dtype=row_raw.dtype if row_raw.dtype != object else object)
        mat[r, :] = row_raw
        return get_ureg().Quantity(mat, row_u) if row_u is not None else mat
    arr_u = arr.units if isinstance(arr, pint.Quantity) else None
    base = np.asarray(arr.magnitude if isinstance(arr, pint.Quantity) else arr)
    if base.ndim <= 1:
        base = base.reshape(1, -1)
    r_need = max(base.shape[0], r + 1)
    c_need = max(base.shape[1], n_cols)
    dtype = object if (base.dtype == object or row_raw.dtype == object) else np.result_type(base.dtype, row_raw.dtype, np.float64)
    out = np.zeros((r_need, c_need), dtype=dtype)
    out[: base.shape[0], : base.shape[1]] = base
    if arr_u is not None and row_u is not None and arr_u != row_u:
        row_raw = np.asarray(val.to(arr_u).magnitude).ravel()
    out[r, :n_cols] = row_raw
    out_u = arr_u if arr_u is not None else row_u
    return get_ureg().Quantity(out, out_u) if out_u is not None else out


def _om_prog_sqrt(x: Any) -> Any:
    """Pint- and object-array-aware square root inside Mathcad program blocks."""
    ureg = get_ureg()
    if isinstance(x, pint.Quantity):
        mag = x.magnitude
        if isinstance(mag, np.ndarray):
            arr = np.asarray(mag)
            res = np.sqrt(arr.astype(complex) if np.any(arr < 0) else arr.astype(float))
            return ureg.Quantity(res, x.units ** 0.5)
        v = complex(mag) if (isinstance(mag, (int, float, np.number)) and float(mag) < 0) else mag
        return ureg.Quantity(np.sqrt(v), x.units ** 0.5)
    if isinstance(x, np.ndarray) and x.dtype == object:
        out = np.empty(x.shape, dtype=object)
        for idx in np.ndindex(x.shape):
            out[idx] = _om_prog_sqrt(x[idx])
        return out
    if isinstance(x, (list, tuple)):
        return [_om_prog_sqrt(el) for el in x]
    return np.sqrt(x)


class _MathcadProgramRewriter(ast.NodeTransformer):
    """Rewrite Mathcad program AST for auto-growing array assignment, ORIGIN indexing, and implicit returns."""

    def __init__(self, origin: int) -> None:
        self.origin = origin
        self.assigned_arrays: set[str] = set()

    def _has_tail_expr(self, stmts: list[ast.stmt]) -> bool:
        if not stmts:
            return False
        last = stmts[-1]
        if isinstance(last, ast.Expr):
            return True
        if isinstance(last, (ast.If, ast.For, ast.While)):
            return self._has_tail_expr(last.body) or self._has_tail_expr(last.orelse)
        return False

    def _has_tail_value(self, stmts: list[ast.stmt]) -> bool:
        """True if `stmts` ends in a value-producing expression, plain assignment, or assign-before-break."""
        if not stmts:
            return False
        last = stmts[-1]
        if isinstance(last, ast.Expr):
            return True
        if isinstance(last, ast.Assign) and len(last.targets) == 1 and isinstance(last.targets[0], ast.Name):
            return True
        if isinstance(last, ast.Break) and len(stmts) >= 2:
            prev = stmts[-2]
            if isinstance(prev, ast.Assign) and len(prev.targets) == 1 and isinstance(prev.targets[0], ast.Name):
                return True
            if isinstance(prev, ast.Expr):
                return True
        if isinstance(last, (ast.If, ast.For, ast.While)):
            return self._has_tail_value(last.body) or self._has_tail_value(last.orelse)
        return False

    def _rewrite_body_last_expr(self, stmts: list[ast.stmt], var_name: str, *, include_assign: bool = False) -> list[ast.stmt]:
        if not stmts:
            return stmts
        last = stmts[-1]
        if isinstance(last, ast.Expr):
            stmts[-1] = ast.Assign(targets=[ast.Name(id=var_name, ctx=ast.Store())], value=last.value)
        elif include_assign and isinstance(last, ast.Assign) and len(last.targets) == 1 and isinstance(last.targets[0], ast.Name):
            stmts.append(
                ast.Assign(
                    targets=[ast.Name(id=var_name, ctx=ast.Store())],
                    value=ast.Name(id=last.targets[0].id, ctx=ast.Load()),
                )
            )
        elif include_assign and isinstance(last, ast.Break) and len(stmts) >= 2:
            prev = stmts[-2]
            if isinstance(prev, ast.Assign) and len(prev.targets) == 1 and isinstance(prev.targets[0], ast.Name):
                stmts.insert(
                    -1,
                    ast.Assign(
                        targets=[ast.Name(id=var_name, ctx=ast.Store())],
                        value=ast.Name(id=prev.targets[0].id, ctx=ast.Load()),
                    ),
                )
            elif isinstance(prev, ast.Expr):
                stmts[-2] = ast.Assign(targets=[ast.Name(id=var_name, ctx=ast.Store())], value=prev.value)
        elif isinstance(last, (ast.If, ast.For, ast.While)):
            last.body = self._rewrite_body_last_expr(last.body, var_name, include_assign=include_assign)
            if last.orelse:
                last.orelse = self._rewrite_body_last_expr(last.orelse, var_name, include_assign=include_assign)
        return stmts

    def _rewrite_body_return(self, stmts: list[ast.stmt]) -> list[ast.stmt]:
        if not stmts:
            return stmts
        # Mathcad Prime semantics: a trailing sequence of `if` branches without `else`
        # evaluates to the value of the LAST matching branch (not `None`).
        if isinstance(stmts[-1], ast.If) and (
            not stmts[-1].orelse
            or (len(stmts) >= 2 and isinstance(stmts[-2], ast.If))
        ):
            idx_start = len(stmts) - 1
            while idx_start > 0 and isinstance(stmts[idx_start - 1], ast.If):
                idx_start -= 1
            has_non_empty_trailing = False
            for j in range(idx_start, len(stmts)):
                br = stmts[j]
                if isinstance(br, ast.If) and br.body and isinstance(br.body[-1], (ast.Expr, ast.If)):
                    has_non_empty_trailing = True
                    break
            if has_non_empty_trailing:
                tmp_var = "__om_last_if__"
                out: list[ast.stmt] = list(stmts[:idx_start])
                init_expr: ast.expr = ast.Constant(value=None)
                if out and isinstance(out[-1], ast.Expr):
                    init_expr = out.pop().value
                elif out and isinstance(out[-1], ast.Assign) and len(out[-1].targets) == 1 and isinstance(out[-1].targets[0], ast.Name):
                    init_expr = ast.Name(id=out[-1].targets[0].id, ctx=ast.Load())
                out.append(ast.Assign(targets=[ast.Name(id=tmp_var, ctx=ast.Store())], value=init_expr))
                for j in range(idx_start, len(stmts)):
                    br = stmts[j]
                    assert isinstance(br, ast.If)
                    br.body = self._rewrite_body_last_expr(br.body, tmp_var)
                    if br.orelse:
                        br.orelse = self._rewrite_body_last_expr(br.orelse, tmp_var)
                    out.append(br)
                out.append(ast.Return(value=ast.Name(id=tmp_var, ctx=ast.Load())))
                return out

        last = stmts[-1]
        if isinstance(last, ast.Expr):
            stmts[-1] = ast.Return(value=last.value)
        elif isinstance(last, ast.Assign) and len(last.targets) == 1 and isinstance(last.targets[0], ast.Name):
            stmts.append(ast.Return(value=ast.Name(id=last.targets[0].id, ctx=ast.Load())))
        elif isinstance(last, ast.If):
            last.body = self._rewrite_body_return(last.body)
            if last.orelse:
                last.orelse = self._rewrite_body_return(last.orelse)
        elif isinstance(last, ast.Try):
            # Mathcad Prime semantics: trailing `try / on error` returns the last value of the
            # matching branch (normal body or error handler).
            if not last.orelse:
                last.body = self._rewrite_body_return(last.body)
            else:
                last.orelse = self._rewrite_body_return(last.orelse)
            for handler in last.handlers:
                handler.body = self._rewrite_body_return(handler.body)
        elif isinstance(last, (ast.For, ast.While)):
            if self._has_tail_expr(last.body) or self._has_tail_expr(last.orelse):
                tmp_var = "__om_last_loop__"
                last.body = self._rewrite_body_last_expr(last.body, tmp_var)
                if last.orelse:
                    last.orelse = self._rewrite_body_last_expr(last.orelse, tmp_var)
                stmts[-1] = ast.Assign(targets=[ast.Name(id=tmp_var, ctx=ast.Store())], value=ast.Constant(value=None))
                stmts.append(last)
                stmts.append(ast.Return(value=ast.Name(id=tmp_var, ctx=ast.Load())))
            elif last.body and isinstance(last.body[-1], ast.Assign) and len(last.body[-1].targets) == 1 and isinstance(last.body[-1].targets[0], ast.Name):
                stmts.append(ast.Return(value=ast.Name(id=last.body[-1].targets[0].id, ctx=ast.Load())))
            elif self._has_tail_value(last.body) or self._has_tail_value(last.orelse):
                tmp_var = "__om_last_loop__"
                last.body = self._rewrite_body_last_expr(last.body, tmp_var, include_assign=True)
                if last.orelse:
                    last.orelse = self._rewrite_body_last_expr(last.orelse, tmp_var, include_assign=True)
                stmts[-1] = ast.Assign(targets=[ast.Name(id=tmp_var, ctx=ast.Store())], value=ast.Constant(value=None))
                stmts.append(last)
                stmts.append(ast.Return(value=ast.Name(id=tmp_var, ctx=ast.Load())))
        return stmts

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        # First scan all assigned targets (subscripted arrays, matcol/matrow, and plain locals)
        # and detect whether each is read BEFORE being written (e.g. `Si ← Si(U)` shadowing an outer function).
        local_arrs: set[str] = set()
        local_plain: set[str] = set()
        read_before_write: set[str] = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Assign):
                for tgt in sub.targets:
                    if isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name):
                        local_arrs.add(tgt.value.id)
                    elif (
                        isinstance(tgt, ast.Name)
                        and isinstance(sub.value, ast.Call)
                        and isinstance(sub.value.func, ast.Name)
                        and sub.value.func.id in ("__om_setcol__", "__om_setrow__")
                    ):
                        local_arrs.add(tgt.id)
                    elif isinstance(tgt, ast.Name):
                        local_plain.add(tgt.id)
                # Exclude the self-argument of __om_setcol__(M, ...) from read_before_write
                if (
                    isinstance(sub.value, ast.Call)
                    and isinstance(sub.value.func, ast.Name)
                    and sub.value.func.id in ("__om_setcol__", "__om_setrow__")
                ):
                    for r_arg in sub.value.args[1:]:
                        for r_sub in ast.walk(r_arg):
                            if isinstance(r_sub, ast.Name) and isinstance(r_sub.ctx, ast.Load):
                                read_before_write.add(r_sub.id)
                else:
                    for r_sub in ast.walk(sub.value):
                        if isinstance(r_sub, ast.Name) and isinstance(r_sub.ctx, ast.Load):
                            read_before_write.add(r_sub.id)
        self.assigned_arrays = local_arrs

        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.FunctionDef)
        node.body = self._rewrite_body_return(node.body)

        # Pre-initialize local arrays and any plain locals that shadow an outer name while reading it
        arg_names = {a.arg for a in node.args.args}
        init_stmts: list[ast.stmt] = [
            ast.Assign(
                targets=[ast.Name(id="__om_steps__", ctx=ast.Store())],
                value=ast.Constant(value=0),
            ),
            ast.Assign(
                targets=[ast.Name(id="__om_t0__", ctx=ast.Store())],
                value=ast.Call(func=ast.Name(id="__om_now__", ctx=ast.Load()), args=[], keywords=[]),
            ),
        ]
        for aname in sorted(local_arrs - arg_names):
            init_val: ast.expr = (
                ast.Call(
                    func=ast.Name(id="__om_init_arr__", ctx=ast.Load()),
                    args=[ast.Constant(value=aname)],
                    keywords=[],
                )
                if aname in read_before_write
                else ast.Constant(value=None)
            )
            init_stmts.append(
                ast.Assign(
                    targets=[ast.Name(id=aname, ctx=ast.Store())],
                    value=init_val,
                )
            )
        for sname in sorted((local_plain & read_before_write) - local_arrs - arg_names):
            init_stmts.append(
                ast.Assign(
                    targets=[ast.Name(id=sname, ctx=ast.Store())],
                    value=ast.Call(
                        func=ast.Name(id="__om_init_local__", ctx=ast.Load()),
                        args=[ast.Constant(value=sname)],
                        keywords=[],
                    ),
                )
            )
        node.body = init_stmts + node.body
        return node

    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        node.value = self.visit(node.value)
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Subscript):
            sub = node.targets[0]
            if isinstance(sub.value, ast.Name):
                arr_name = sub.value.id
                idx_node = self.visit(sub.slice)
                return ast.Assign(
                    targets=[ast.Name(id=arr_name, ctx=ast.Store())],
                    value=ast.Call(
                        func=ast.Name(id="__om_setitem__", ctx=ast.Load()),
                        args=[
                            ast.Name(id=arr_name, ctx=ast.Load()),
                            idx_node,
                            node.value,
                            ast.Constant(value=self.origin),
                        ],
                        keywords=[],
                    ),
                )
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Call):
            call_t = node.targets[0]
            if (
                isinstance(call_t.func, ast.Name)
                and call_t.func.id in ("matcol", "matrow")
                and len(call_t.args) == 2
                and isinstance(call_t.args[0], ast.Name)
            ):
                arr_name = call_t.args[0].id
                idx_node = self.visit(call_t.args[1])
                helper_id = "__om_setcol__" if call_t.func.id == "matcol" else "__om_setrow__"
                return ast.Assign(
                    targets=[ast.Name(id=arr_name, ctx=ast.Store())],
                    value=ast.Call(
                        func=ast.Name(id=helper_id, ctx=ast.Load()),
                        args=[
                            ast.Name(id=arr_name, ctx=ast.Load()),
                            idx_node,
                            node.value,
                            ast.Constant(value=self.origin),
                        ],
                        keywords=[],
                    ),
                )
        if (
            len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Name)
            and node.targets[0].id != node.value.id
        ):
            node.value = ast.Call(
                func=ast.Name(id="__om_detach__", ctx=ast.Load()),
                args=[node.value],
                keywords=[],
            )
        return node

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.BinOp)
        if isinstance(node.op, ast.Mult):
            if getattr(self, "_in_vectorize", 0) > 0:
                return ast.Call(
                    func=ast.Name(id="__om_emul__", ctx=ast.Load()),
                    args=[node.left, node.right],
                    keywords=[],
                )
            return ast.Call(
                func=ast.Name(id="__om_mul__", ctx=ast.Load()),
                args=[node.left, node.right],
                keywords=[],
            )
        if isinstance(node.op, ast.Add):
            return ast.Call(
                func=ast.Name(id="__om_add__", ctx=ast.Load()),
                args=[node.left, node.right],
                keywords=[],
            )
        if isinstance(node.op, ast.Sub):
            return ast.Call(
                func=ast.Name(id="__om_sub__", ctx=ast.Load()),
                args=[node.left, node.right],
                keywords=[],
            )
        if isinstance(node.op, ast.Div):
            return ast.Call(
                func=ast.Name(id="__om_div__", ctx=ast.Load()),
                args=[node.left, node.right],
                keywords=[],
            )
        if isinstance(node.op, ast.Pow) and getattr(self, "_in_vectorize", 0) == 0:
            # Skip wrapping common positive literal exponents (e.g. x**2, x**3) to keep hot loops fast.
            is_pos_const = (
                isinstance(node.right, ast.Constant)
                and isinstance(node.right.value, (int, float))
                and not isinstance(node.right.value, bool)
                and 0 <= node.right.value <= 64
            )
            if not is_pos_const:
                return ast.Call(
                    func=ast.Name(id="__om_pow__", ctx=ast.Load()),
                    args=[node.left, node.right],
                    keywords=[],
                )
        return node

    def visit_Call(self, node: ast.Call) -> ast.AST:
        # Inside `vectorize(...)`, `*` is strictly elementwise (never dot/matrix product)
        if isinstance(node.func, ast.Name) and node.func.id == "vectorize" and len(node.args) == 1:
            self._in_vectorize = getattr(self, "_in_vectorize", 0) + 1
            try:
                inner = self.visit(node.args[0])
            finally:
                self._in_vectorize -= 1
            return inner
        # Rewrite `integrate(body, var, a, b)` -> `__om_integrate__(lambda var: body, a, b)`
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "integrate"
            and len(node.args) == 4
            and isinstance(node.args[1], ast.Name)
        ):
            var_name = node.args[1].id
            body_expr = self.visit(node.args[0])
            lo_expr = self.visit(node.args[2])
            hi_expr = self.visit(node.args[3])
            lam = ast.Lambda(
                args=ast.arguments(
                    posonlyargs=[],
                    args=[ast.arg(arg=var_name)],
                    kwonlyargs=[],
                    kw_defaults=[],
                    defaults=[],
                ),
                body=body_expr,
            )
            return ast.Call(
                func=ast.Name(id="__om_integrate__", ctx=ast.Load()),
                args=[lam, lo_expr, hi_expr],
                keywords=[],
            )
        # Rewrite `diff(body, var, at[, order])`
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "diff"
            and len(node.args) in (3, 4)
            and isinstance(node.args[1], ast.Name)
        ):
            var_name = node.args[1].id
            body_expr = self.visit(node.args[0])
            at_expr = self.visit(node.args[2])
            ord_expr = self.visit(node.args[3]) if len(node.args) == 4 else ast.Constant(value=1)
            lam = ast.Lambda(
                args=ast.arguments(
                    posonlyargs=[],
                    args=[ast.arg(arg=var_name)],
                    kwonlyargs=[],
                    kw_defaults=[],
                    defaults=[],
                ),
                body=body_expr,
            )
            return ast.Call(
                func=ast.Name(id="__om_diff__", ctx=ast.Load()),
                args=[lam, at_expr, ord_expr],
                keywords=[],
            )
        # Rewrite `summation(body, var, a, b)` / `mproduct(body, var, a, b)`
        if (
            isinstance(node.func, ast.Name)
            and node.func.id in ("summation", "mproduct")
            and len(node.args) in (2, 4)
            and isinstance(node.args[1], ast.Name)
        ):
            is_prod = node.func.id == "mproduct"
            var_name = node.args[1].id
            body_expr = self.visit(node.args[0])
            lam = ast.Lambda(
                args=ast.arguments(
                    posonlyargs=[],
                    args=[ast.arg(arg=var_name)],
                    kwonlyargs=[],
                    kw_defaults=[],
                    defaults=[],
                ),
                body=body_expr,
            )
            if len(node.args) == 4:
                lo_expr = self.visit(node.args[2])
                hi_expr = self.visit(node.args[3])
                call_args = [lam, lo_expr, hi_expr, ast.Constant(value=is_prod)]
            else:
                seq_expr = ast.Name(id=var_name, ctx=ast.Load())
                call_args = [lam, seq_expr, ast.Constant(value=None), ast.Constant(value=is_prod)]
            return ast.Call(
                func=ast.Name(id="__om_summation__", ctx=ast.Load()),
                args=call_args,
                keywords=[],
            )
        return self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.Compare)
        op_map = {
            ast.Eq: "==",
            ast.NotEq: "!=",
            ast.Lt: "<",
            ast.LtE: "<=",
            ast.Gt: ">",
            ast.GtE: ">=",
        }
        if all(type(op) in op_map for op in node.ops):
            if len(node.ops) == 1:
                return ast.Call(
                    func=ast.Name(id="__om_cmp__", ctx=ast.Load()),
                    args=[ast.Constant(value=op_map[type(node.ops[0])]), node.left, node.comparators[0]],
                    keywords=[],
                )
            # Chained comparison `a < b <= c` -> `__om_cmp__("<", a, b) and __om_cmp__("<=", b, c)`
            parts: list[ast.expr] = []
            prev = node.left
            for op, comp in zip(node.ops, node.comparators):
                parts.append(
                    ast.Call(
                        func=ast.Name(id="__om_cmp__", ctx=ast.Load()),
                        args=[ast.Constant(value=op_map[type(op)]), prev, comp],
                        keywords=[],
                    )
                )
                prev = comp
            return ast.BoolOp(op=ast.And(), values=parts)
        return node

    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        if isinstance(node.ctx, ast.Load):
            val_node = self.visit(node.value)
            idx_node = self.visit(node.slice)
            return ast.Call(
                func=ast.Name(id="__om_getitem__", ctx=ast.Load()),
                args=[val_node, idx_node, ast.Constant(value=self.origin)],
                keywords=[],
            )
        return self.generic_visit(node)

    def visit_For(self, node: ast.For) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.For)
        node.iter = ast.Call(
            func=ast.Name(id="__om_iter__", ctx=ast.Load()),
            args=[node.iter],
            keywords=[],
        )
        guard = ast.parse(
            f"__om_steps__ = __om_steps__ + 1\nif __om_steps__ > {_MAX_LOOP_STEPS}: raise __om_lim_err__('Program loop iteration limit exceeded')\n__om_check_time__(__om_t0__)"
        ).body
        node.body = guard + node.body
        return node

    def visit_While(self, node: ast.While) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.While)
        guard = ast.parse(
            f"__om_steps__ = __om_steps__ + 1\nif __om_steps__ > {_MAX_LOOP_STEPS}: raise __om_lim_err__('Program loop iteration limit exceeded')\n__om_check_time__(__om_t0__)"
        ).body
        node.body = guard + node.body
        return node

    def visit_Try(self, node: ast.Try) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.Try)
        node.handlers = [_make_sandbox_try_guard()] + list(node.handlers)
        return node


def _make_sandbox_try_guard() -> ast.ExceptHandler:
    """Prevent user try/except blocks from catching sandbox SecurityError or budget timeouts."""
    return ast.ExceptHandler(
        type=ast.Tuple(
            elts=[
                ast.Name(id="__om_sec_err__", ctx=ast.Load()),
                ast.Name(id="__om_lim_err__", ctx=ast.Load()),
                ast.Name(id="__om_to_err__", ctx=ast.Load()),
            ],
            ctx=ast.Load(),
        ),
        name=None,
        body=[ast.Raise(exc=None, cause=None)],
    )


class _PythonProgramGuard(ast.NodeTransformer):
    """Inject iteration/time budget ticks and uncatchable sandbox error guards into Python program blocks."""

    @staticmethod
    def _tick_stmt() -> ast.stmt:
        return ast.Expr(
            value=ast.Call(
                func=ast.Name(id="__om_tick__", ctx=ast.Load()),
                args=[],
                keywords=[],
            )
        )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.FunctionDef)
        node.body = [self._tick_stmt()] + list(node.body)
        return node

    def visit_For(self, node: ast.For) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.For)
        node.body = [self._tick_stmt()] + list(node.body)
        return node

    def visit_While(self, node: ast.While) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.While)
        node.body = [self._tick_stmt()] + list(node.body)
        return node

    def visit_Try(self, node: ast.Try) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        assert isinstance(node, ast.Try)
        node.handlers = [_make_sandbox_try_guard()] + list(node.handlers)
        return node


def _replace_caret_outside_strings(line: str) -> str:
    """Replace Mathcad exponentiation `^` with Python `**` outside quoted string literals."""
    if "^" not in line:
        return line
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch in ('"', "'"):
            q = ch
            j = i + 1
            while j < n:
                if line[j] == "\\":
                    j += 2
                    continue
                if line[j] == q:
                    j += 1
                    break
                j += 1
            out.append(line[i:j])
            i = j
            continue
        if ch == "^":
            out.append("**")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _transpile_mathcad_program(
    code: str,
    func_name: str = "__openmath_prog__",
    func_params: list[str] | None = None,
    invoke: bool = True,
) -> str:
    """Convert Mathcad program pseudocode (←, if/else if/else, for/while, break/continue, try/on error, return) to Python."""
    params_str = ", ".join(func_params or [])
    out_lines: list[str] = [f"def {func_name}({params_str}):"]
    raw_lines = code.splitlines()
    if not raw_lines:
        out_lines.append("    return None")
        if invoke:
            out_lines.append(f"__result__ = {func_name}()")
        return "\n".join(out_lines) + "\n"

    for raw in raw_lines:
        stripped = _replace_caret_outside_strings(raw.strip())
        if not stripped or stripped.startswith("#") or stripped.startswith("//"):
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        py_indent = " " * (4 + indent)
        # Destructuring row assignment: `matrix([[a, b]]) ← rhs` -> `a, b = __om_unpack_row__(rhs, 2)`
        destr_row = re.match(
            r"^matrix\s*\(\s*\[\s*\[([^\[\]]+)\]\s*\]\s*\)\s*(?:←|:=)\s*(.+)$",
            stripped,
        )
        # Destructuring column assignment: `matrix([[a], [b]]) ← rhs` -> `a, b = __om_unpack_row__(rhs, 2)`
        destr_col = re.match(
            r"^matrix\s*\(\s*\[\s*(\[[^\[\]]+\](?:\s*,\s*\[[^\[\]]+\])+)\s*\]\s*\)\s*(?:←|:=)\s*(.+)$",
            stripped,
        )
        # Inline Mathcad try/on error: `lhs ← try expr on error fb` or `return try expr on error fb`
        inline_try_assign = re.match(
            r"^(.+?)\s*(?:←|:=)\s*try\s+(.+?)\s+on(?:\s+error|_error)\s+(.+)$",
            stripped,
        )
        inline_try_ret = re.match(
            r"^return\s+try\s+(.+?)\s+on(?:\s+error|_error)\s+(.+)$",
            stripped,
        )
        inline_try_expr = re.match(
            r"^try\s+(.+?)\s+on(?:\s+error|_error)\s+(.+)$",
            stripped,
        )
        # Matrix column/row slice assignment: `matcol(M, j) ← val` / `matrow(M, i) ← val`
        mc_m = re.match(
            r"^(matcol|matrow)\s*\(\s*([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*,\s*([^)]+)\)\s*(?:←|:=)\s*(.+)$",
            stripped,
        )
        # Local function definition inside Mathcad program: `f(x) ← expr` -> `f = lambda x: expr`
        loc_fn = re.match(
            r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\(([^)]+)\)\s*(?:←|:=)\s*(.+)$",
            stripped,
        )
        if destr_row:
            names = [nm.strip() for nm in destr_row.group(1).split(",") if nm.strip()]
            rhs_s = destr_row.group(2).strip()
            if names and all(re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", nm) for nm in names):
                line = f"{', '.join(names)} = __om_unpack_row__({rhs_s}, {len(names)})"
            else:
                line = stripped.replace("←", "=").replace(":=", "=")
        elif destr_col:
            cells = re.findall(r"\[([^\[\]]+)\]", destr_col.group(1))
            names = [nm.strip() for nm in cells if nm.strip()]
            rhs_s = destr_col.group(2).strip()
            if names and all(re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", nm) for nm in names):
                line = f"{', '.join(names)} = __om_unpack_row__({rhs_s}, {len(names)})"
            else:
                line = stripped.replace("←", "=").replace(":=", "=")
        elif inline_try_ret:
            line = f"return __om_try__(lambda: {inline_try_ret.group(1).strip()}, lambda: {inline_try_ret.group(2).strip()})"
        elif inline_try_assign:
            lhs_s = inline_try_assign.group(1).strip()
            line = f"{lhs_s} = __om_try__(lambda: {inline_try_assign.group(2).strip()}, lambda: {inline_try_assign.group(3).strip()})"
        elif inline_try_expr:
            line = f"__om_try__(lambda: {inline_try_expr.group(1).strip()}, lambda: {inline_try_expr.group(2).strip()})"
        elif mc_m:
            helper_nm = "__om_setcol__" if mc_m.group(1) == "matcol" else "__om_setrow__"
            arr_nm = mc_m.group(2).strip()
            idx_s = mc_m.group(3).strip()
            rhs_s = mc_m.group(4).strip()
            line = f"{arr_nm} = {helper_nm}({arr_nm}, {idx_s}, {rhs_s})"
        elif loc_fn and not re.match(r"^(if|elif|while|for|return|matrix)\b", loc_fn.group(1)):
            p_list = [p.strip() for p in loc_fn.group(2).split(",") if p.strip()]
            if p_list and all(re.match(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$", p) for p in p_list):
                line = f"{loc_fn.group(1)} = lambda {', '.join(p_list)}: {loc_fn.group(3).strip()}"
            else:
                line = stripped.replace("←", "=").replace(":=", "=")
        else:
            line = stripped.replace("←", "=").replace(":=", "=")
        if "on_error(" in line:
            line = _rewrite_on_error_calls(line)
        # Mathcad range literals inside `for v in a..b` or `for v in a, step..b`
        for_step = re.match(
            r"^for\s+([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s+(?:in|∈)\s+([^,=]+?),\s*(.+?)\.\.([^:]+?):?$",
            line,
        )
        for_simple = re.match(
            r"^for\s+([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s+(?:in|∈)\s+(.+?)\.\.([^:]+?):?$",
            line,
        )
        if for_step:
            line = f"for {for_step.group(1)} in mrange({for_step.group(2).strip()}, {for_step.group(4).strip()}, {for_step.group(3).strip()}):"
        elif for_simple:
            line = f"for {for_simple.group(1)} in mrange({for_simple.group(2).strip()}, {for_simple.group(3).strip()}):"
        elif re.match(r"^for\s+([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s+∈\s+", line):
            line = re.sub(r"\s+∈\s+", " in ", line, count=1)
        line = re.sub(r"^else\s+if\b", "elif", line)
        line = re.sub(r"\belseif\b", "elif", line)
        line = re.sub(r"^also\s+if\b", "if", line)
        line = re.sub(r"^otherwise\b", "else", line)
        line = re.sub(r"^on\s+error\b", "except Exception", line)
        line = re.sub(r"^on_error\b", "except Exception", line)

        # Ensure colon on control-flow headers
        if re.match(r"^(if|elif|else|for|while|try|except|finally)\b", line) and not line.endswith(":"):
            line = line + ":"

        out_lines.append(f"{py_indent}{line}")

    if len(out_lines) == 1:
        out_lines.append("    return None")
    if invoke:
        out_lines.append(f"__result__ = {func_name}()")
    return "\n".join(out_lines) + "\n"


def _rewrite_on_error_calls(line: str) -> str:
    """Rewrite inline `on_error(expr, fallback)` calls into lazy `__om_try__` lambdas.

    Tracks string literals (`"..."` / `'...'` with backslash escapes) and nested
    `()`, `[]`, `{}` delimiters so 2D matrix indexing (`M[i, j]`) and string commas/parens
    never split arguments prematurely or rewrite inside quoted text.
    """
    out: list[str] = []
    i = 0
    n = len(line)
    token = "on_error("
    tlen = len(token)
    while i < n:
        ch0 = line[i]
        if ch0 in ('"', "'"):
            q = ch0
            k = i + 1
            while k < n:
                if line[k] == "\\":
                    k += 2
                    continue
                if line[k] == q:
                    k += 1
                    break
                k += 1
            out.append(line[i:k])
            i = k
            continue
        if line.startswith(token, i) and not (i > 0 and (line[i - 1].isalnum() or line[i - 1] == "_")):
            j = i + tlen
            paren_depth = 1
            bracket_depth = 0
            brace_depth = 0
            comma_pos = -1
            while j < n and paren_depth > 0:
                ch = line[j]
                if ch in ('"', "'"):
                    q = ch
                    j += 1
                    while j < n:
                        if line[j] == "\\":
                            j += 2
                            continue
                        if line[j] == q:
                            j += 1
                            break
                        j += 1
                    continue
                if ch == "(":
                    paren_depth += 1
                elif ch == ")":
                    paren_depth -= 1
                    if paren_depth == 0:
                        break
                elif ch == "[":
                    bracket_depth += 1
                elif ch == "]":
                    bracket_depth = max(0, bracket_depth - 1)
                elif ch == "{":
                    brace_depth += 1
                elif ch == "}":
                    brace_depth = max(0, brace_depth - 1)
                elif (
                    ch == ","
                    and paren_depth == 1
                    and bracket_depth == 0
                    and brace_depth == 0
                    and comma_pos == -1
                ):
                    comma_pos = j
                j += 1
            if paren_depth == 0 and bracket_depth == 0 and brace_depth == 0 and comma_pos != -1:
                primary = _rewrite_on_error_calls(line[i + tlen : comma_pos].strip())
                fallback = _rewrite_on_error_calls(line[comma_pos + 1 : j].strip())
                out.append(f"__om_try__(lambda: {primary}, lambda: {fallback})")
                i = j + 1
                continue
            out.append(token)
            i += tlen
            continue
        out.append(ch0)
        i += 1
    return "".join(out)


def _om_prog_try(fn: Any, fallback_fn: Any) -> Any:
    """Mathcad inline `try expr on error fallback` evaluator."""
    try:
        return fn()
    except (SecurityError, ProgramLimitError, TimeoutError):
        raise
    except Exception:
        dl = get_active_deadline()
        if dl is not None and time.monotonic() > dl:
            raise ProgramLimitError(f"Program execution exceeded {_MAX_PROGRAM_SECONDS}s time budget")
        return fallback_fn()


def _om_unpack_row(val: Any, n: int) -> tuple[Any, ...]:
    """Unpack a row/column vector or 1xN/Nx1 matrix into `n` scalars for Mathcad destructuring."""
    if isinstance(val, pint.Quantity):
        mag = val.magnitude
        u = val.units
        arr = np.asarray(mag).ravel()
        return tuple(get_ureg().Quantity(arr[i].item() if isinstance(arr[i], np.generic) else arr[i], u) for i in range(n))
    if isinstance(val, np.ndarray):
        arr = val.ravel()
        return tuple(arr[i].item() if isinstance(arr[i], np.generic) else arr[i] for i in range(n))
    if isinstance(val, (list, tuple)):
        flat: list[Any] = []
        for el in val:
            if isinstance(el, (list, tuple)):
                flat.extend(el)
            else:
                flat.append(el)
        return tuple(flat[i] for i in range(n))
    return tuple(val for _ in range(n))


def _ensure_conditional_locals_init(tree: ast.Module, outer_names: set[str]) -> None:
    """In Mathcad programs, locals assigned only inside if/elif/else/loops default to 0 if read before assignment."""
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        params = {a.arg for a in node.args.args}
        top_assigned: set[str] = set()
        for stmt in node.body:
            if isinstance(stmt, ast.Assign):
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name):
                        top_assigned.add(tgt.id)
        cond_assigned: set[str] = set()
        read_names: set[str] = set()
        for stmt in node.body:
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                    read_names.add(sub.id)
            if isinstance(stmt, (ast.If, ast.For, ast.While, ast.Try)):
                for sub in ast.walk(stmt):
                    if isinstance(sub, ast.Assign):
                        for tgt in sub.targets:
                            if isinstance(tgt, ast.Name):
                                cond_assigned.add(tgt.id)
        # Initialize only variables assigned conditionally, also read, not params/top_assigned/outer/dunder
        to_init = sorted(
            nm
            for nm in (cond_assigned & read_names)
            if nm not in params
            and nm not in top_assigned
            and nm not in outer_names
            and not nm.startswith("__")
        )
        if to_init:
            init_stmts = [
                ast.Assign(
                    targets=[ast.Name(id=nm, ctx=ast.Store())],
                    value=ast.Constant(value=0),
                )
                for nm in to_init
            ]
            node.body = init_stmts + node.body
            ast.fix_missing_locations(node)


def execute_program_block(
    region: Region,
    env: dict[str, Any],
) -> tuple[Any, str]:
    """Execute a Mathcad or Python program block inside a restricted computational sandbox."""
    ureg = get_ureg()
    code = (region.program_code or "").strip()
    if not code:
        return None, ""

    target = (region.program_target or "").strip()
    if region.program_lang == "mathcad":
        code = code.replace("∞", "inf")
        target = target.replace("∞", "inf")
    # Destructuring targets like `matrix([[Xs], [Ys], [n]])` are NOT function definitions
    fn_match = None if target.startswith("matrix(") else _FUNC_TARGET_RE.match(target)
    is_func_def = bool(fn_match)
    fn_name = fn_match.group(1) if fn_match else "__openmath_prog__"
    fn_params = (
        [p.strip() for p in fn_match.group(2).split(",") if p.strip()]
        if fn_match
        else []
    )
    origin = int(env.get("ORIGIN", 0))

    if region.program_lang == "mathcad":
        py_code = _transpile_mathcad_program(
            code,
            func_name=fn_name,
            func_params=fn_params,
            invoke=not is_func_def,
        )
    else:
        py_code = code

    tree = _validate_python_ast(py_code, allow_transpiler_helpers=(region.program_lang == "mathcad"))
    if region.program_lang == "mathcad":
        tree = _MathcadProgramRewriter(origin=origin).visit(tree)
        _ensure_conditional_locals_init(tree, set(env.keys()))
        ast.fix_missing_locations(tree)
    else:
        tree = _PythonProgramGuard().visit(tree)
        ast.fix_missing_locations(tree)

    _py_steps = [0]
    _py_t0 = [time.monotonic()]

    def _om_tick() -> None:
        _py_steps[0] += 1
        if _py_steps[0] > _MAX_LOOP_STEPS:
            raise ProgramLimitError("Program loop iteration limit exceeded")
        if (_py_steps[0] & 63) == 0 or _py_steps[0] <= 4:
            _om_check_time(_py_t0[0])

    # Prepare execution namespace with worksheet variables, math/numpy and unit helpers
    ns: dict[str, Any] = {
        "__builtins__": dict(_SAFE_BUILTINS),
        "math": math,
        "np": _SAFE_NP_PROXY,
        "pi": math.pi,
        "e": math.e,
        "sqrt": _om_prog_sqrt,
        "sin": np.sin,
        "cos": np.cos,
        "tan": np.tan,
        "exp": np.exp,
        "ln": np.log,
        "log": np.log10,
        "Q": make_quantity,
        "U": parse_unit,
        "ureg": ureg,
        "vectorize": lambda x: x,
        "NaN": float("nan"),
        "nan": float("nan"),
        "__om_setitem__": _om_prog_setitem,
        "__om_detach__": _detach_owned,
        "__om_setcol__": lambda a, idx, v: _om_prog_setcol(a, idx, v, origin),
        "__om_setrow__": lambda a, idx, v: _om_prog_setrow(a, idx, v, origin),
        "__om_unpack_row__": _om_unpack_row,
        "__om_try__": _om_prog_try,
        "__om_sec_err__": SecurityError,
        "__om_lim_err__": ProgramLimitError,
        "__om_to_err__": TimeoutError,
        "__om_tick__": _om_tick,
        "__om_getitem__": _om_prog_getitem,
        "__om_iter__": _om_iter_range,
        "__om_mul__": _om_prog_mul,
        "__om_emul__": lambda a, b: a * b,
        "__om_add__": _om_prog_add,
        "__om_sub__": _om_prog_sub,
        "__om_div__": _om_prog_div,
        "__om_pow__": _om_prog_pow,
        "__om_integrate__": _om_prog_integrate,
        "__om_diff__": _om_prog_diff,
        "__om_summation__": _om_prog_summation,
        "trunc": lambda x: math.trunc(float(x.magnitude if isinstance(x, pint.Quantity) else x)),
        "Trunc": lambda x, y=None: math.trunc(float(x.magnitude if isinstance(x, pint.Quantity) else x)) if y is None else (math.trunc(float(x.magnitude if isinstance(x, pint.Quantity) else x) / float(y)) * float(y)),
        "__om_cmp__": _om_prog_cmp,
        "__om_now__": time.monotonic,
        "__om_check_time__": _om_check_time,
        "__om_unit__": lambda u_str: ureg.Quantity(1.0, parse_unit(u_str)),
    }
    # Inject unit constants commonly used in engineering calculations
    for u_sym in (
        "mm", "cm", "m", "km", "kg", "g", "ton", "short_ton", "tonne", "metric_ton", "s", "ms", "min", "hour",
        "N", "kN", "MN", "Pa", "kPa", "MPa", "GPa",
        "W", "kW", "MW", "J", "kJ", "deg", "rad", "rpm", "Hz", "V", "A", "ohm",
        "inch", "ft", "psi", "ksi", "kip", "lbf", "lb", "tf", "mol", "mole", "debye",
    ):
        try:
            ns[u_sym] = ureg.Quantity(1.0, parse_unit(u_sym))
        except Exception:
            pass

    # Inject worksheet variables (quantities, numbers, functions, arrays) — overrides bare units!
    for k, v in env.items():
        if not k.startswith("_") or k == "__om_unit__":
            ns[k] = v

    # Helpers to preserve outer variable if present in outer env, else None (arrays) or 0 (Mathcad scalar locals)
    ns["__om_init_arr__"] = lambda name: ns.get(name, None) if name in env else None
    ns["__om_init_local__"] = lambda name: ns.get(name, 0) if name in env else 0

    stdout_buf = io.StringIO()
    compiled = compile(tree, filename=f"<program:{region.id}>", mode="exec")
    with redirect_stdout(stdout_buf), program_deadline_context(_MAX_PROGRAM_SECONDS), _owned_arrays_context():
        exec(compiled, ns, ns)

    if is_func_def and fn_name in ns and callable(ns[fn_name]):
        raw_fn = ns[fn_name]
        res_unit = region.program_result_unit

        def _wrapped_prog_fn(*args):
            global _PROGRAM_CALL_SEQ
            _PROGRAM_CALL_SEQ += 1
            _py_steps[0] = 0
            if (_PROGRAM_CALL_SEQ & 63) == 0:
                _py_t0[0] = time.monotonic()
            if _ACTIVE_DEADLINE.get() is not None:
                tok_own = _OWNED_ARRS.set({})
                try:
                    out = raw_fn(*args)
                finally:
                    _OWNED_ARRS.reset(tok_own)
            else:
                with program_deadline_context(_MAX_PROGRAM_SECONDS), _owned_arrays_context():
                    out = raw_fn(*args)
            if isinstance(out, pint.Quantity) and res_unit:
                return simplify_quantity(out, res_unit)
            return out

        return _wrapped_prog_fn, stdout_buf.getvalue().strip()

    if region.program_lang == "mathcad":
        result = ns.get("__result__")
    elif target and target in ns:
        result = ns[target]
    elif "result" in ns:
        result = ns["result"]
    else:
        result = None

    if isinstance(result, pint.Quantity) and region.program_result_unit:
        result = simplify_quantity(result, region.program_result_unit)

    return result, stdout_buf.getvalue().strip()

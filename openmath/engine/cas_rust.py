"""Native Rust/PyO3 symbolic CAS adapter (`openmath_cas`, Apache-2.0, `#![forbid(unsafe_code)]`)
with transparent SymPy fallback.

Environment controls:
- `OPENMATH_CAS_BACKEND=auto|rust|sympy` (default: `auto`)
- `OPENMATH_REQUIRE_RUST_CAS=1` (require native Rust CAS extension in tests/CI)
"""

from __future__ import annotations

import json
import math
import os
import re
from typing import Any

import numpy as np
import pint

try:
    import openmath_cas as _rust_cas  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional native wheel fallback
    _rust_cas = None


_SYMPY_ONLY_RE = re.compile(
    r"\b(__om_sym_idx__|Leg|Her|Lag|Tcheb|Ucheb|Jac|summation|mproduct|Derivative|Integral|dsolve_ode)\b"
)
_IDENT_RE = re.compile(r"[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*")
_INDEX_ACCESS_RE = re.compile(r"[A-Za-zΑ-Ωα-ω_][A-Za-zΑ-Ωα-ω0-9_]*\s*\[")
_SYMBOLIC_RESERVED_CONSTS = frozenset(
    {
        "pi",
        "π",
        "e",
        "e_const",
        "oo",
        "inf",
        "NaN",
        "nan",
        "ORIGIN",
        "TOL",
        "CTOL",
        "PRNPRECISION",
        "PRNCOLWIDTH",
    }
)


def is_rust_cas_available() -> bool:
    """Return True when the native Rust `openmath_cas` PyO3 extension is loaded."""
    return _rust_cas is not None


def should_use_rust_cas(backend: str = "auto") -> bool:
    """Decide whether symbolic CAS operations should route through native Rust `openmath_cas`."""
    req = (backend or "auto").strip().lower()
    if req in ("sympy", "python"):
        return False
    if req in ("rust", "rust_cas", "native"):
        if _rust_cas is None:
            raise RuntimeError("Native Rust openmath_cas backend requested but not installed.")
        return True
    if req != "auto":
        raise ValueError(f"Unknown CAS backend {backend!r} (expected 'auto', 'rust', or 'sympy').")
    env_override = os.environ.get("OPENMATH_CAS_BACKEND", "auto").strip().lower()
    if env_override in ("sympy", "python"):
        return False
    if env_override in ("rust", "rust_cas", "native"):
        if _rust_cas is None:
            raise RuntimeError("OPENMATH_CAS_BACKEND=rust requested but openmath_cas is not installed.")
        return True
    return _rust_cas is not None


def is_strict_rust_mode() -> bool:
    """Return True if the caller forced `OPENMATH_CAS_BACKEND=rust` (no silent fallback)."""
    return os.environ.get("OPENMATH_CAS_BACKEND", "auto").strip().lower() in (
        "rust",
        "rust_cas",
        "native",
    )


def cas_backend_info() -> dict[str, Any]:
    """Return metadata about the active symbolic CAS backend."""
    env_override = os.environ.get("OPENMATH_CAS_BACKEND", "auto").strip().lower()
    if _rust_cas is not None and env_override not in ("sympy", "python"):
        try:
            info = json.loads(_rust_cas.engine_info())
        except (json.JSONDecodeError, TypeError, ValueError, RuntimeError):
            info = {"name": "openmath-cas", "license": "Apache-2.0", "unsafe_code": "forbidden"}
        return {"backend": "rust_cas", "available": True, "info": info}
    return {
        "backend": "sympy_python",
        "available": _rust_cas is not None,
        "info": {
            "name": "sympy_fallback",
            "license": "BSD-3-Clause",
        },
    }


def _require_rust() -> Any:
    if _rust_cas is None:
        raise RuntimeError("Native Rust openmath_cas extension is not installed.")
    return _rust_cas


# --- Direct native Rust CAS API wrappers ---


def rust_evaluate_symbolic(
    expr: str,
    *,
    modifiers: list[str] | None = None,
    env: dict[str, str] | None = None,
    mathcad_mode: bool = False,
) -> dict[str, Any]:
    mod = _require_rust()
    env_json = json.dumps(env) if env else None
    return dict(mod.evaluate_symbolic(expr, modifiers, env_json, mathcad_mode))


def rust_simplify(expr: str, assumptions: list[str] | None = None) -> str:
    return str(_require_rust().simplify(expr, assumptions))


def rust_expand(expr: str) -> str:
    return str(_require_rust().expand(expr))


def rust_factor(expr: str) -> str:
    return str(_require_rust().factor(expr))


def rust_collect(expr: str, var: str = "x") -> str:
    return str(_require_rust().collect(expr, var))


def rust_coeffs(expr: str, var: str = "x") -> list[str]:
    return list(_require_rust().coeffs(expr, var))


def rust_cancel(expr: str) -> str:
    return str(_require_rust().cancel(expr))


def rust_parfrac(expr: str, var: str = "s") -> str:
    return str(_require_rust().parfrac(expr, var))


def rust_rewrite(expr: str, target: str = "exp") -> str:
    return str(_require_rust().rewrite(expr, target))


def rust_diff(expr: str, var: str = "x", order: int = 1) -> str:
    return str(_require_rust().diff(expr, var, int(order)))


def rust_integrate(
    expr: str,
    var: str = "x",
    *,
    lower: str | None = None,
    upper: str | None = None,
    assumptions: list[str] | None = None,
) -> str:
    return str(_require_rust().integrate(expr, var, lower, upper, assumptions))


def rust_limit(expr: str, var: str = "x", point: str = "0", direction: str = "both") -> str:
    return str(_require_rust().limit(expr, var, point, direction))


def rust_series(expr: str, var: str = "x", x0: str = "0", order: int = 6) -> str:
    return str(_require_rust().series(expr, var, x0, int(order)))


def rust_solve(expr: str, var: str = "x", assumptions: list[str] | None = None) -> list[str]:
    return list(_require_rust().solve(expr, var, assumptions))


def rust_solve_system(
    eqs: list[str],
    vars_list: list[str],
    assumptions: list[str] | None = None,
) -> list[dict[str, str]]:
    raw = str(_require_rust().solve_system(eqs, vars_list, assumptions))
    return list(json.loads(raw))


def rust_laplace(expr: str, t: str = "t", s: str = "s") -> str:
    return str(_require_rust().laplace(expr, t, s))


def rust_invlaplace(expr: str, s: str = "s", t: str = "t") -> str:
    return str(_require_rust().invlaplace(expr, s, t))


def rust_fourier(expr: str, t: str = "t", w: str = "w") -> str:
    return str(_require_rust().fourier(expr, t, w))


def rust_invfourier(expr: str, w: str = "w", t: str = "t") -> str:
    return str(_require_rust().invfourier(expr, w, t))


def rust_ztrans(expr: str, n: str = "n", z: str = "z") -> str:
    return str(_require_rust().ztrans(expr, n, z))


def rust_invztrans(expr: str, z: str = "z", n: str = "n") -> str:
    return str(_require_rust().invztrans(expr, z, n))


def rust_matrix_det(mat_expr: str) -> str:
    return str(_require_rust().matrix_det(mat_expr))


def rust_matrix_inv(mat_expr: str) -> str:
    return str(_require_rust().matrix_inv(mat_expr))


def rust_matrix_eigenvals(mat_expr: str) -> list[str]:
    return list(_require_rust().matrix_eigenvals(mat_expr))


def rust_matrix_rref(mat_expr: str) -> str:
    return str(_require_rust().matrix_rref(mat_expr))


def rust_matrix_solve(a_expr: str, b_expr: str) -> str:
    return str(_require_rust().matrix_solve(a_expr, b_expr))


def rust_to_latex(expr: str) -> str:
    return str(_require_rust().to_latex(expr))


def rust_eval_float(expr: str, digits: int = 15) -> str:
    return str(_require_rust().eval_float(expr, int(digits)))


# --- Fast-path bridge for `openmath.engine.evaluator._eval_symbolic_full` ---


def _format_unit_expr(unit_obj: Any) -> str:
    raw = f"{unit_obj:~}".replace(" ", "")
    if not raw or raw == "dimensionless":
        return ""
    return raw.replace("**", "^")


def _encode_scalar_for_rust(val: Any) -> str | None:
    if isinstance(val, (int, np.integer)) and not isinstance(val, bool):
        return str(int(val))
    if isinstance(val, (float, np.floating)):
        fv = float(val)
        if not math.isfinite(fv):
            return None
        return str(int(fv)) if fv.is_integer() and abs(fv) < 1e15 else repr(fv)
    if isinstance(val, pint.Quantity) and not isinstance(val.magnitude, np.ndarray):
        try:
            mag = float(val.to_base_units().magnitude)
            if not math.isfinite(mag):
                return None
            return str(int(mag)) if mag.is_integer() and abs(mag) < 1e15 else repr(mag)
        except (pint.DimensionalityError, TypeError, ValueError):
            return None
    return None


def _encode_matrix_for_rust(val: Any) -> str | None:
    unit_suffix = ""
    raw = val
    if isinstance(val, pint.Quantity):
        u_str = _format_unit_expr(val.units)
        if u_str:
            unit_suffix = f" * ({u_str})"
        raw = val.magnitude
    if isinstance(raw, np.ndarray):
        if raw.ndim != 2 or raw.size == 0 or raw.size > 64:
            return None
        rows = raw.tolist()
    elif hasattr(raw, "tolist") and hasattr(raw, "rows") and hasattr(raw, "cols"):
        # SymPy MatrixBase
        if int(raw.rows) * int(raw.cols) > 64:
            return None
        rows = [[str(raw[r, c]) for c in range(int(raw.cols))] for r in range(int(raw.rows))]
    else:
        return None
    row_strs: list[str] = []
    for row in rows:
        els: list[str] = []
        for el in row:
            if isinstance(el, str):
                els.append(el)
            else:
                enc = _encode_scalar_for_rust(el)
                if enc is None:
                    return None
                els.append(enc)
        row_strs.append("[" + ", ".join(els) + "]")
    return f"matrix([{', '.join(row_strs)}]){unit_suffix}"


def _decode_numeric_json(num_json: str | None) -> Any:
    if not num_json:
        return None
    obj = json.loads(num_json)
    if isinstance(obj, (int, float)):
        return float(obj)
    if isinstance(obj, dict) and "re" in obj and "im" in obj:
        re_v, im_v = float(obj["re"]), float(obj["im"])
        return re_v if abs(im_v) < 1e-10 else complex(re_v, im_v)
    if isinstance(obj, list):
        def _conv(item: Any) -> Any:
            if isinstance(item, dict) and "re" in item and "im" in item:
                return complex(float(item["re"]), float(item["im"]))
            if isinstance(item, list):
                return [_conv(x) for x in item]
            return float(item)

        converted = _conv(obj)
        has_c = any(
            isinstance(x, complex)
            for row in (converted if (converted and isinstance(converted[0], list)) else [converted])
            for x in row
        )
        return np.array(converted, dtype=complex if has_c else float)
    return None


def _is_hard_error(msg: str) -> bool:
    low = msg.lower()
    return any(
        tok in low
        for tok in (
            "sandbox",
            "disallowed",
            "exceeds",
            "diverges",
            "division by zero",
            "must not be empty",
        )
    )


def try_eval_symbolic_rust(
    expr_str: str,
    env: dict[str, Any],
    *,
    implicit_solve_var: str = "",
    skip_vars: set[str] | None = None,
) -> tuple[str, str, Any, Any] | None:
    """Attempt fast native Rust symbolic evaluation for `_eval_symbolic_full`.

    Returns `(display_str, latex_str, numeric_value, raw_placeholder)` when handled by Rust,
    or `None` to fall back cleanly to SymPy for rare non-elementary functions / user-defined functions.
    """
    if not should_use_rust_cas():
        return None
    # Function definition (`f(x) := ... -> ...`) needs a live SymPy object for `lambdify`
    if skip_vars:
        return None
    if _SYMPY_ONLY_RE.search(expr_str) or _INDEX_ACCESS_RE.search(expr_str):
        return None
    # Inline unit literals (`10*kN` in LHS with `::` or weird Mathcad syntax) or implicit solve without explicit `solve`
    if implicit_solve_var and "solve" not in expr_str.lower() and ("==" in expr_str or "=" in expr_str.split("->")[0]):
        return None

    # Check whether any referenced identifier in `expr_str` is a user-defined worksheet function
    referenced = set(_IDENT_RE.findall(expr_str))
    env_for_rust: dict[str, str] = {}
    for ident in referenced:
        if ident in _SYMBOLIC_RESERVED_CONSTS or ident not in env:
            continue
        val = env[ident]
        if callable(val):
            # User-defined worksheet function (`f(x) := ...`) -> let evaluator inline it via SymPy
            if getattr(val, "_om_fn_meta", None) is not None or getattr(val, "_om_sym_expr", None) is not None:
                return None
            continue
        mat_enc = _encode_matrix_for_rust(val)
        if mat_enc is not None:
            env_for_rust[ident] = mat_enc
            continue
        sc_enc = _encode_scalar_for_rust(val)
        if sc_enc is not None:
            env_for_rust[ident] = sc_enc
            continue
        # Complex/unknown worksheet object referenced -> fall back safely
        if not isinstance(val, (str, bool, type(None))):
            return None

    try:
        out = rust_evaluate_symbolic(
            expr_str,
            modifiers=None,
            env=env_for_rust or None,
            mathcad_mode=True,
        )
    except ValueError as exc:
        if _is_hard_error(str(exc)) or is_strict_rust_mode():
            raise
        return None
    except (RuntimeError, TypeError):
        if is_strict_rust_mode():
            raise
        return None

    num_val = _decode_numeric_json(out.get("numeric_json"))
    raw_placeholder: Any = [] if out.get("is_empty_list") else None
    return str(out["result_str"]), str(out["latex"]), num_val, raw_placeholder

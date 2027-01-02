"""Native Rust/PyO3 physical units adapter (`openmath_units`) with transparent Pint fallback.

Controls via environment variables:
- `OPENMATH_UNITS_BACKEND=auto|rust|pint` (default: `auto`)
- `OPENMATH_REQUIRE_RUST_UNITS=1` (enforce native Rust availability; fail closed if missing)
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Sequence
from typing import Any

import numpy as np

try:
    import openmath_units as _rust_units  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - optional native wheel fallback
    _rust_units = None


def is_rust_units_available() -> bool:
    """Return True when the native Rust `openmath_units` PyO3 extension is loaded."""
    return _rust_units is not None


def _is_require_rust_env() -> bool:
    return os.environ.get("OPENMATH_REQUIRE_RUST_UNITS", "").strip() == "1"


def _resolve_backend(backend: str = "auto") -> str:
    req = (backend or "auto").strip().lower()
    env_mode = os.environ.get("OPENMATH_UNITS_BACKEND", "auto").strip().lower()
    mode = req if req != "auto" else env_mode

    if mode == "pint":
        if _is_require_rust_env() and req == "auto":
            raise RuntimeError(
                "OPENMATH_REQUIRE_RUST_UNITS=1 conflicts with OPENMATH_UNITS_BACKEND=pint"
            )
        return "pint"
    if mode == "rust":
        if _rust_units is None:
            raise RuntimeError("Native Rust openmath_units backend requested but not installed")
        return "rust"
    if _rust_units is not None:
        return "rust"
    if _is_require_rust_env():
        raise RuntimeError(
            "OPENMATH_REQUIRE_RUST_UNITS=1 is set, but native openmath_units module is unavailable"
        )
    return "pint"


def units_backend_info() -> dict[str, Any]:
    """Return metadata describing the active physical units backend."""
    env_mode = os.environ.get("OPENMATH_UNITS_BACKEND", "auto").strip().lower()
    require_rust = _is_require_rust_env()
    if _rust_units is not None and env_mode != "pint":
        try:
            info = json.loads(_rust_units.engine_info())
        except Exception:
            info = {"name": "openmath-units", "license": "Apache-2.0"}
        return {
            "backend": "rust",
            "available": True,
            "require_rust": require_rust,
            "env_backend": env_mode,
            "info": info,
        }
    return {
        "backend": "pint",
        "available": _rust_units is not None,
        "require_rust": require_rust,
        "env_backend": env_mode,
        "info": {"name": "pint", "license": "BSD-3-Clause"},
    }


def _is_unknown_unit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "unknown unit" in msg


def parse_unit_spec(unit_str: str, *, backend: str = "auto") -> dict[str, Any]:
    """Parse a unit expression and return its normalized metadata (scale, offset, signature)."""
    active = _resolve_backend(backend)
    if active == "rust":
        try:
            spec = dict(_rust_units.parse_unit(unit_str))
            spec["backend"] = "rust"
            return spec
        except ValueError as exc:
            if backend != "auto" or _is_require_rust_env() or not _is_unknown_unit_error(exc):
                raise

    from openmath.units import get_ureg, parse_unit

    ureg = get_ureg()
    u = parse_unit(unit_str)
    q = ureg.Quantity(1.0, u)
    try:
        base = q.to_base_units()
        scale = float(base.magnitude)
        si_unit = str(base.units)
    except Exception:
        scale = 1.0
        si_unit = str(u)
    return {
        "symbol": str(u),
        "scale": scale,
        "offset": 0.0,
        "is_offset": any(tok in str(u) for tok in ("degree_Celsius", "degree_Fahrenheit")),
        "is_delta": "delta_" in str(u),
        "is_dimensionless": bool(q.dimensionless),
        "signature": str(u.dimensionality),
        "si_unit": si_unit,
        "backend": "pint",
    }


def convert_value(
    value: float,
    from_unit: str,
    to_unit: str,
    *,
    backend: str = "auto",
) -> float:
    """Convert a scalar numeric value between physical units via Rust (or Pint fallback)."""
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"non-finite value: {value}")

    active = _resolve_backend(backend)
    if active == "rust":
        try:
            return float(_rust_units.convert(fval, from_unit, to_unit))
        except ValueError as exc:
            if backend != "auto" or _is_require_rust_env() or not _is_unknown_unit_error(exc):
                raise

    from openmath.units import get_ureg, parse_unit

    ureg = get_ureg()
    src = ureg.Quantity(fval, parse_unit(from_unit))
    dst = parse_unit(to_unit)
    return float(src.to(dst).magnitude)


def convert_batch(
    values: Sequence[float] | np.ndarray,
    from_unit: str,
    to_unit: str,
    *,
    backend: str = "auto",
) -> list[float]:
    """Convert a sequence of floats in one Rust pass (releasing the GIL)."""
    vals_list = values.tolist() if isinstance(values, np.ndarray) else [float(v) for v in values]
    active = _resolve_backend(backend)
    if active == "rust":
        try:
            return list(_rust_units.convert_batch(vals_list, from_unit, to_unit))
        except ValueError as exc:
            if backend != "auto" or _is_require_rust_env() or not _is_unknown_unit_error(exc):
                raise

    from openmath.units import get_ureg, parse_unit

    ureg = get_ureg()
    arr = np.asarray(vals_list, dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise ValueError("non-finite value in batch")
    res = ureg.Quantity(arr, parse_unit(from_unit)).to(parse_unit(to_unit)).magnitude
    return [float(x) for x in np.asarray(res, dtype=np.float64).ravel()]


def convert_array(
    values: Sequence[float] | np.ndarray,
    from_unit: str,
    to_unit: str,
    *,
    shape: Sequence[int] | None = None,
    backend: str = "auto",
) -> tuple[np.ndarray, str]:
    """Convert an N-D numeric array between units and return `(ndarray, unit_symbol)`."""
    arr = np.asarray(values, dtype=np.float64)
    target_shape = tuple(int(d) for d in shape) if shape is not None else arr.shape
    flat = arr.ravel().tolist()

    active = _resolve_backend(backend)
    if active == "rust":
        try:
            qa = _rust_units.batch_convert_array(flat, list(target_shape), from_unit, to_unit)
            out = np.asarray(qa.values(), dtype=np.float64).reshape(tuple(qa.shape))
            return out, str(qa.unit)
        except ValueError as exc:
            if backend != "auto" or _is_require_rust_env() or not _is_unknown_unit_error(exc):
                raise

    from openmath.units import format_unit_short, get_ureg, parse_unit

    ureg = get_ureg()
    reshaped = arr.reshape(target_shape)
    if not np.all(np.isfinite(reshaped)):
        raise ValueError("non-finite value in array")
    q = ureg.Quantity(reshaped, parse_unit(from_unit)).to(parse_unit(to_unit))
    return np.asarray(q.magnitude, dtype=np.float64), format_unit_short(q.units)


def eval_unit_expr(
    expr: str,
    target_unit: str | None = None,
    *,
    backend: str = "auto",
) -> dict[str, Any]:
    """Evaluate a full engineering unit expression (e.g. `'50*кН*м / (20*мм)^3'`)."""
    active = _resolve_backend(backend)
    if active == "rust":
        try:
            q = _rust_units.eval_unit_expr(expr, target_unit)
            si = q.to_si()
            return {
                "value": float(q.value),
                "unit": str(q.unit),
                "signature": str(q.dimension_signature),
                "si_value": float(si.value),
                "si_unit": str(si.unit),
                "is_offset": bool(q.is_offset),
                "is_delta": bool(q.is_delta),
                "backend": "rust",
            }
        except ValueError as exc:
            if backend != "auto" or _is_require_rust_env() or not _is_unknown_unit_error(exc):
                raise

    from openmath.units import format_unit_short, get_ureg, normalize_unit_expr, parse_unit

    ureg = get_ureg()
    parsed = ureg.parse_expression(normalize_unit_expr(expr))
    q = parsed if hasattr(parsed, "to") else ureg.Quantity(float(parsed), "dimensionless")
    if target_unit and target_unit.strip():
        q = q.to(parse_unit(target_unit))
    si = q.to_base_units()
    return {
        "value": float(q.magnitude),
        "unit": format_unit_short(q.units),
        "signature": str(q.dimensionality),
        "si_value": float(si.magnitude),
        "si_unit": format_unit_short(si.units),
        "is_offset": any(tok in str(q.units) for tok in ("degree_Celsius", "degree_Fahrenheit")),
        "is_delta": "delta_" in str(q.units),
        "backend": "pint",
    }


def is_compatible(unit_a: str, unit_b: str, *, backend: str = "auto") -> bool:
    """Return True if two unit expressions share the same physical dimensionality."""
    active = _resolve_backend(backend)
    if active == "rust":
        try:
            return bool(_rust_units.is_compatible(unit_a, unit_b))
        except ValueError as exc:
            if backend != "auto" or _is_require_rust_env() or not _is_unknown_unit_error(exc):
                raise

    from openmath.units import parse_unit

    return parse_unit(unit_a).dimensionality == parse_unit(unit_b).dimensionality


def dimension_signature(unit_expr: str, *, backend: str = "auto") -> str:
    """Return the canonical dimensional signature string of `unit_expr`."""
    active = _resolve_backend(backend)
    if active == "rust":
        try:
            return str(_rust_units.dimension_signature(unit_expr))
        except ValueError as exc:
            if backend != "auto" or _is_require_rust_env() or not _is_unknown_unit_error(exc):
                raise

    from openmath.units import parse_unit

    return str(parse_unit(unit_expr).dimensionality)


def to_si(value: float, unit_expr: str, *, backend: str = "auto") -> tuple[float, str]:
    """Convert `(value, unit_expr)` to coherent SI base units."""
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"non-finite value: {value}")

    active = _resolve_backend(backend)
    if active == "rust":
        try:
            val, sym = _rust_units.to_si(fval, unit_expr)
            return float(val), str(sym)
        except ValueError as exc:
            if backend != "auto" or _is_require_rust_env() or not _is_unknown_unit_error(exc):
                raise

    from openmath.units import format_unit_short, get_ureg, parse_unit

    q = get_ureg().Quantity(fval, parse_unit(unit_expr)).to_base_units()
    return float(q.magnitude), format_unit_short(q.units)


def eval_batch_arith(
    left: Sequence[float] | np.ndarray,
    left_unit: str,
    op: str,
    right: Sequence[float] | np.ndarray,
    right_unit: str,
    *,
    target_unit: str | None = None,
    backend: str = "auto",
) -> tuple[list[float], str]:
    """Vectorized element-wise unit-checked arithmetic (`+`, `-`, `*`, `/`) in Rust."""
    l_list = left.tolist() if isinstance(left, np.ndarray) else [float(v) for v in left]
    r_list = right.tolist() if isinstance(right, np.ndarray) else [float(v) for v in right]
    active = _resolve_backend(backend)
    if active == "rust":
        vals, sym = _rust_units.eval_batch_arith(
            l_list, left_unit, op, r_list, right_unit, target_unit
        )
        return list(vals), str(sym)

    from openmath.units import format_unit_short, get_ureg, parse_unit

    ureg = get_ureg()
    qa = ureg.Quantity(np.asarray(l_list, dtype=np.float64), parse_unit(left_unit))
    qb = ureg.Quantity(np.asarray(r_list, dtype=np.float64), parse_unit(right_unit))
    if op in ("+", "add"):
        res = qa + qb
    elif op in ("-", "sub"):
        res = qa - qb
    elif op in ("*", "mul"):
        res = qa * qb
    elif op in ("/", "div"):
        res = qa / qb
    else:
        raise ValueError(f"unsupported operator '{op}'")
    if target_unit and target_unit.strip():
        res = res.to(parse_unit(target_unit))
    return [float(x) for x in np.asarray(res.magnitude, dtype=np.float64).ravel()], format_unit_short(
        res.units
    )


def matmul_units(
    a: np.ndarray | Sequence[Sequence[float]],
    b: np.ndarray | Sequence[Sequence[float]],
    a_unit: str,
    b_unit: str,
    *,
    target_unit: str | None = None,
    backend: str = "auto",
) -> tuple[np.ndarray, str]:
    """Matrix multiplication `[m, k] @ [k, n]` with O(1) dimensional validation."""
    ma = np.asarray(a, dtype=np.float64)
    mb = np.asarray(b, dtype=np.float64)
    if ma.ndim != 2 or mb.ndim != 2:
        raise ValueError(f"matmul_units requires 2D matrices, got {ma.shape} and {mb.shape}")

    active = _resolve_backend(backend)
    if active == "rust":
        flat, shp, sym = _rust_units.matmul_units(
            ma.ravel().tolist(),
            (int(ma.shape[0]), int(ma.shape[1])),
            a_unit,
            mb.ravel().tolist(),
            (int(mb.shape[0]), int(mb.shape[1])),
            b_unit,
            target_unit,
        )
        return np.asarray(flat, dtype=np.float64).reshape(shp), str(sym)

    from openmath.units import format_unit_short, get_ureg, parse_unit

    ureg = get_ureg()
    qa = ureg.Quantity(ma, parse_unit(a_unit))
    qb = ureg.Quantity(mb, parse_unit(b_unit))
    res = ureg.Quantity(qa.magnitude @ qb.magnitude, qa.units * qb.units)
    if target_unit and target_unit.strip():
        res = res.to(parse_unit(target_unit))
    return np.asarray(res.magnitude, dtype=np.float64), format_unit_short(res.units)

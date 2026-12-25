"""Safe execution engine for Mathcad-style program blocks and embedded Python scripts."""

from __future__ import annotations

import ast
import io
import math
import re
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
}


def _validate_python_ast(code: str) -> ast.Module:
    """Validate that a program block uses only safe computational Python constructs."""
    tree = ast.parse(code, mode="exec")
    for node in ast.walk(tree):
        if isinstance(node, _FORBIDDEN_AST_NODES):
            raise SecurityError(f"Disallowed statement in program block: {type(node).__name__}")
        if isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
            raise SecurityError(f"Disallowed identifier in program block: {node.id}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise SecurityError(f"Disallowed dunder attribute access: {node.attr}")
    return tree


class SecurityError(RuntimeError):
    """Raised when a program block attempts an unsafe operation."""


def _transpile_mathcad_program(code: str) -> str:
    """Convert Mathcad-style program pseudocode (←, :=, if/else if/else, for/while, return) to Python."""
    out_lines: list[str] = ["def __openmath_prog__():"]
    raw_lines = code.splitlines()
    if not raw_lines:
        return "def __openmath_prog__():\n    return None\n"

    for raw in raw_lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("//"):
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        py_indent = " " * (4 + indent)
        line = stripped.replace("←", "=").replace(":=", "=")
        line = re.sub(r"^else\s+if\b", "elif", line)
        line = re.sub(r"\belseif\b", "elif", line)

        # Ensure colon on control-flow headers
        if re.match(r"^(if|elif|else|for|while)\b", line) and not line.endswith(":"):
            line = line + ":"

        # Auto-support bare final expression as return if it's the last line without return
        out_lines.append(f"{py_indent}{line}")

    if len(out_lines) == 1:
        out_lines.append("    return None")
    return "\n".join(out_lines) + "\n__result__ = __openmath_prog__()\n"


def execute_program_block(
    region: Region,
    env: dict[str, Any],
) -> tuple[Any, str]:
    """Execute a Mathcad or Python program block inside a restricted computational sandbox."""
    ureg = get_ureg()
    code = (region.program_code or "").strip()
    if not code:
        return None, ""

    if region.program_lang == "mathcad":
        py_code = _transpile_mathcad_program(code)
    else:
        py_code = code

    tree = _validate_python_ast(py_code)

    # Prepare execution namespace with worksheet variables, math/numpy and unit helpers
    ns: dict[str, Any] = {
        "__builtins__": dict(_SAFE_BUILTINS),
        "math": math,
        "np": np,
        "pi": math.pi,
        "e": math.e,
        "sqrt": np.sqrt,
        "sin": np.sin,
        "cos": np.cos,
        "tan": np.tan,
        "exp": np.exp,
        "ln": np.log,
        "log": np.log10,
        "Q": make_quantity,
        "U": parse_unit,
        "ureg": ureg,
    }
    # Inject unit constants commonly used in calculations
    for u_sym in ("mm", "cm", "m", "km", "kg", "g", "s", "min", "hour", "N", "kN", "MN", "Pa", "kPa", "MPa", "GPa", "W", "kW", "MW", "J", "kJ", "deg", "rad", "rpm"):
        try:
            ns[u_sym] = ureg.Unit(u_sym)
        except Exception:
            pass

    # Inject worksheet variables (quantities, numbers, functions, arrays)
    for k, v in env.items():
        if not k.startswith("_"):
            ns[k] = v

    stdout_buf = io.StringIO()
    compiled = compile(tree, filename=f"<program:{region.id}>", mode="exec")
    with redirect_stdout(stdout_buf):
        exec(compiled, ns, ns)

    target = (region.program_target or "").strip()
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

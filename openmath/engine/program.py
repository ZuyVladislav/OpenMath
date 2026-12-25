"""Safe execution engine for Mathcad-style program blocks and embedded Python scripts.

Supports:
- Mathcad program syntax: `←` / `:=`, `if / else if / else`, `for`, `while`,
  `break`, `continue`, `try` / `on error`, `return`, and recursive user program
  functions (`program_target = "fact(n)"`).
- Full Pint physical units (`mm`, `m`, `MPa`, `kN`, `Q(...)`, `ureg`) inside both
  Mathcad and Python program blocks.
"""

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
    "Exception": Exception,
    "ValueError": ValueError,
    "ZeroDivisionError": ZeroDivisionError,
    "TypeError": TypeError,
}

_FUNC_TARGET_RE = re.compile(r"^([A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*)\s*\(([^)]*)\)$")


class SecurityError(RuntimeError):
    """Raised when a program block attempts an unsafe operation."""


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
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("//"):
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        py_indent = " " * (4 + indent)
        line = stripped.replace("←", "=").replace(":=", "=")
        line = re.sub(r"^else\s+if\b", "elif", line)
        line = re.sub(r"\belseif\b", "elif", line)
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
    fn_match = _FUNC_TARGET_RE.match(target)
    is_func_def = bool(fn_match)
    fn_name = fn_match.group(1) if fn_match else "__openmath_prog__"
    fn_params = (
        [p.strip() for p in fn_match.group(2).split(",") if p.strip()]
        if fn_match
        else []
    )

    if region.program_lang == "mathcad":
        py_code = _transpile_mathcad_program(
            code,
            func_name=fn_name,
            func_params=fn_params,
            invoke=not is_func_def,
        )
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
    # Inject unit constants commonly used in engineering calculations
    for u_sym in (
        "mm", "cm", "m", "km", "kg", "g", "s", "ms", "min", "hour",
        "N", "kN", "MN", "Pa", "kPa", "MPa", "GPa",
        "W", "kW", "MW", "J", "kJ", "deg", "rad", "rpm", "Hz", "V", "A", "ohm",
    ):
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

    if is_func_def and fn_name in ns and callable(ns[fn_name]):
        raw_fn = ns[fn_name]
        res_unit = region.program_result_unit

        def _wrapped_prog_fn(*args):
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

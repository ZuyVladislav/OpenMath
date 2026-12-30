"""Interactive worksheet Controls (Slider, Checkbox, ComboBox, Button, TextBox)
with a strict AST-whitelisted sandbox script handler (<1 ms reactive evaluation).

Zero `eval()`/`exec()`/`__import__`/filesystem/network access.
"""

from __future__ import annotations

import ast
import math
import re
from typing import Any

import pint

from openmath.models import Region
from openmath.units import format_unit_short, make_quantity

_MAX_AST_NODES = 256
_MAX_SEQ_LEN = 4096
_MAX_INT_BITS = 4096
_IDENT_RE = re.compile(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$")

_SAFE_FUNCS: dict[str, Any] = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "int": int,
    "float": float,
    "str": str,
    "bool": bool,
    "len": len,
    "clamp": lambda v, lo, hi: max(lo, min(hi, v)),
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "sqrt": math.sqrt,
    "log": math.log,
    "exp": math.exp,
    "floor": math.floor,
    "ceil": math.ceil,
}

_SAFE_CONSTS: dict[str, Any] = {
    "pi": math.pi,
    "e": math.e,
    "True": True,
    "False": False,
}


class ControlSandboxError(ValueError):
    """Raised when a control script violates sandbox safety constraints."""


def _safe_add(lv: Any, rv: Any) -> Any:
    if isinstance(lv, (str, list, tuple)) and isinstance(rv, (str, list, tuple)):
        if len(lv) + len(rv) > _MAX_SEQ_LEN:
            raise ControlSandboxError(f"Sequence/string length limit exceeded (<= {_MAX_SEQ_LEN}).")
    return lv + rv


def _safe_mul(lv: Any, rv: Any) -> Any:
    if isinstance(lv, (str, list, tuple)) and isinstance(rv, int) and not isinstance(rv, bool):
        if rv > 0 and len(lv) * rv > _MAX_SEQ_LEN:
            raise ControlSandboxError(f"Sequence/string repetition limit exceeded (<= {_MAX_SEQ_LEN}).")
    elif isinstance(rv, (str, list, tuple)) and isinstance(lv, int) and not isinstance(lv, bool):
        if lv > 0 and len(rv) * lv > _MAX_SEQ_LEN:
            raise ControlSandboxError(f"Sequence/string repetition limit exceeded (<= {_MAX_SEQ_LEN}).")
    elif isinstance(lv, int) and isinstance(rv, int) and not isinstance(lv, bool) and not isinstance(rv, bool):
        if lv.bit_length() + rv.bit_length() > _MAX_INT_BITS:
            raise ControlSandboxError("Integer magnitude limit exceeded in control sandbox.")
    return lv * rv


def _safe_pow(lv: Any, rv: Any) -> Any:
    if isinstance(rv, (int, float)) and abs(rv) > 1000:
        raise ControlSandboxError("Exponent magnitude limit exceeded (|p| <= 1000).")
    if isinstance(lv, int) and isinstance(rv, int) and not isinstance(lv, bool) and not isinstance(rv, bool) and rv > 0:
        if max(1, lv.bit_length()) * rv > _MAX_INT_BITS:
            raise ControlSandboxError("Integer power result size limit exceeded in control sandbox.")
    return lv ** rv


def _eval_expr_node(node: ast.AST, ns: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, str, bool)) or node.value is None:
            return node.value
        raise ControlSandboxError(f"Disallowed literal type: {type(node.value).__name__}")
    if isinstance(node, ast.Name):
        if node.id.startswith("_"):
            raise ControlSandboxError(f"Access to private identifier '{node.id}' is blocked.")
        if node.id in ns:
            return ns[node.id]
        if node.id in _SAFE_CONSTS:
            return _SAFE_CONSTS[node.id]
        raise ControlSandboxError(f"Undefined identifier '{node.id}' in control script.")
    if isinstance(node, ast.UnaryOp):
        v = _eval_expr_node(node.operand, ns)
        if isinstance(node.op, ast.UAdd):
            return +v
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.Not):
            return not bool(v)
        raise ControlSandboxError(f"Unsupported unary operator: {type(node.op).__name__}")
    if isinstance(node, ast.BinOp):
        lv = _eval_expr_node(node.left, ns)
        rv = _eval_expr_node(node.right, ns)
        if isinstance(node.op, ast.Add):
            return _safe_add(lv, rv)
        if isinstance(node.op, ast.Sub):
            return lv - rv
        if isinstance(node.op, ast.Mult):
            return _safe_mul(lv, rv)
        if isinstance(node.op, ast.Div):
            return lv / rv
        if isinstance(node.op, ast.FloorDiv):
            return lv // rv
        if isinstance(node.op, ast.Mod):
            return lv % rv
        if isinstance(node.op, ast.Pow):
            return _safe_pow(lv, rv)
        raise ControlSandboxError(f"Unsupported binary operator: {type(node.op).__name__}")
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            res: Any = True
            for val_n in node.values:
                res = _eval_expr_node(val_n, ns)
                if not res:
                    return res
            return res
        if isinstance(node.op, ast.Or):
            res = False
            for val_n in node.values:
                res = _eval_expr_node(val_n, ns)
                if res:
                    return res
            return res
        raise ControlSandboxError("Unsupported boolean operator.")
    if isinstance(node, ast.Compare):
        left = _eval_expr_node(node.left, ns)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval_expr_node(comp, ns)
            if isinstance(op, ast.Eq):
                ok = left == right
            elif isinstance(op, ast.NotEq):
                ok = left != right
            elif isinstance(op, ast.Lt):
                ok = left < right
            elif isinstance(op, ast.LtE):
                ok = left <= right
            elif isinstance(op, ast.Gt):
                ok = left > right
            elif isinstance(op, ast.GtE):
                ok = left >= right
            elif isinstance(op, ast.In):
                ok = left in right
            elif isinstance(op, ast.NotIn):
                ok = left not in right
            else:
                raise ControlSandboxError(f"Unsupported comparison: {type(op).__name__}")
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval_expr_node(node.body, ns) if _eval_expr_node(node.test, ns) else _eval_expr_node(node.orelse, ns)
    if isinstance(node, ast.List):
        return [_eval_expr_node(e, ns) for e in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_eval_expr_node(e, ns) for e in node.elts)
    if isinstance(node, ast.Subscript):
        seq = _eval_expr_node(node.value, ns)
        idx = _eval_expr_node(node.slice, ns)
        return seq[idx]
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ControlSandboxError("Attribute/method calls are blocked in control sandbox.")
        fn_name = node.func.id
        if fn_name not in _SAFE_FUNCS:
            raise ControlSandboxError(f"Function '{fn_name}' is not allowed in control sandbox.")
        if node.keywords:
            raise ControlSandboxError("Keyword arguments are not allowed in control sandbox.")
        args = [_eval_expr_node(a, ns) for a in node.args]
        return _SAFE_FUNCS[fn_name](*args)
    raise ControlSandboxError(f"Disallowed AST expression node: {type(node).__name__}")


def _exec_stmt_list(stmts: list[ast.stmt], ns: dict[str, Any]) -> None:
    for stmt in stmts:
        if isinstance(stmt, ast.Assign):
            if len(stmt.targets) != 1 or not isinstance(stmt.targets[0], ast.Name):
                raise ControlSandboxError("Only simple variable assignments are allowed in control scripts.")
            tname = stmt.targets[0].id
            if tname.startswith("_"):
                raise ControlSandboxError("Cannot assign to private identifiers.")
            ns[tname] = _eval_expr_node(stmt.value, ns)
        elif isinstance(stmt, ast.AugAssign):
            if not isinstance(stmt.target, ast.Name):
                raise ControlSandboxError("Only simple variable augmented assignments are allowed.")
            tname = stmt.target.id
            if tname.startswith("_") or tname not in ns:
                raise ControlSandboxError(f"Cannot mutate '{tname}'.")
            cur = ns[tname]
            rhs = _eval_expr_node(stmt.value, ns)
            if isinstance(stmt.op, ast.Add):
                ns[tname] = _safe_add(cur, rhs)
            elif isinstance(stmt.op, ast.Sub):
                ns[tname] = cur - rhs
            elif isinstance(stmt.op, ast.Mult):
                ns[tname] = _safe_mul(cur, rhs)
            elif isinstance(stmt.op, ast.Div):
                ns[tname] = cur / rhs
            elif isinstance(stmt.op, ast.Mod):
                ns[tname] = cur % rhs
            else:
                raise ControlSandboxError(f"Unsupported augmented assignment: {type(stmt.op).__name__}")
        elif isinstance(stmt, ast.If):
            if _eval_expr_node(stmt.test, ns):
                _exec_stmt_list(stmt.body, ns)
            elif stmt.orelse:
                _exec_stmt_list(stmt.orelse, ns)
        elif isinstance(stmt, ast.Expr):
            _eval_expr_node(stmt.value, ns)
        elif isinstance(stmt, ast.Pass):
            continue
        else:
            raise ControlSandboxError(f"Disallowed statement in control sandbox: {type(stmt).__name__}")


def run_control_script(script: str, context: dict[str, Any]) -> dict[str, Any]:
    """Safely execute a short control event handler script inside a strict AST sandbox."""
    src = (script or "").strip()
    if not src:
        return dict(context)
    try:
        tree = ast.parse(src, mode="exec")
    except SyntaxError as exc:
        raise ControlSandboxError(f"Control script syntax error: {exc.msg}") from exc

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > _MAX_AST_NODES:
        raise ControlSandboxError(f"Control script too complex ({node_count} > {_MAX_AST_NODES} AST nodes).")

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.Attribute, ast.Lambda, ast.For, ast.While, ast.With, ast.Try, ast.FunctionDef, ast.ClassDef, ast.Global, ast.Nonlocal)):
            raise ControlSandboxError(f"Disallowed construct '{type(node).__name__}' in control sandbox.")

    ns = dict(context)
    _exec_stmt_list(tree.body, ns)
    return ns


def _coerce_numeric(val: Any) -> float | None:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    try:
        s = str(val).strip().replace(",", ".")
        if not s:
            return None
        f = float(s)
        return f if math.isfinite(f) else None
    except (ValueError, TypeError):
        return None


def trigger_control(
    region: Region,
    *,
    action: str = "change",
    value: Any = None,
) -> Region:
    """Apply a user interaction (`change`/`click`/`reset`) to a Control region and execute its sandbox script."""
    if region.kind != "control":
        raise ValueError(f"Region '{region.id}' is not a control (kind='{region.kind}').")

    ctype = region.control_type or "slider"
    cur_val = region.control_value

    if action == "reset":
        if ctype == "slider":
            next_val: Any = float(region.control_min)
        elif ctype == "checkbox":
            next_val = False
        elif ctype == "combobox":
            next_val = region.control_options[0] if region.control_options else ""
        elif ctype == "button":
            next_val = 0
        else:
            next_val = ""
    elif ctype == "button":
        cur_clicks = int(_coerce_numeric(cur_val) or 0)
        next_val = cur_clicks + 1 if value is None else value
    elif ctype == "checkbox":
        if value is None:
            next_val = not bool(cur_val)
        elif isinstance(value, str):
            next_val = value.strip().lower() in ("1", "true", "yes", "on")
        else:
            next_val = bool(value)
    elif ctype == "slider":
        raw_num = _coerce_numeric(value if value is not None else cur_val)
        num = float(region.control_min) if raw_num is None else raw_num
        lo = float(region.control_min)
        hi = float(region.control_max)
        if lo <= hi:
            num = max(lo, min(hi, num))
        next_val = int(num) if float(num).is_integer() else round(num, 8)
    elif ctype == "combobox":
        cand = cur_val if value is None else value
        if region.control_options:
            s_cand = str(cand)
            if s_cand in region.control_options:
                next_val = s_cand
            else:
                # Allow numeric matching against option labels
                num_c = _coerce_numeric(s_cand)
                matched = next((opt for opt in region.control_options if num_c is not None and _coerce_numeric(opt) == num_c), None)
                next_val = matched if matched is not None else region.control_options[0]
        else:
            next_val = cand
    else:
        # textbox
        next_val = cur_val if value is None else value

    if (region.control_script or "").strip():
        ctx: dict[str, Any] = {
            "value": next_val,
            "prev_value": cur_val,
            "action": action,
            "min_val": float(region.control_min),
            "max_val": float(region.control_max),
            "step": float(region.control_step),
            "options": list(region.control_options),
        }
        out_ctx = run_control_script(region.control_script, ctx)
        next_val = out_ctx.get("value", next_val)

    region.control_value = next_val
    return region


def resolve_control_binding(region: Region) -> tuple[str, Any, str, str]:
    """Return `(var_name, bound_value, display_value, display_unit)` for evaluating a control region."""
    var_name = (region.control_var or "").strip()
    if var_name:
        if var_name.startswith("_") or not _IDENT_RE.match(var_name):
            raise ControlSandboxError(f"Invalid or private control variable name '{var_name}'.")

    ctype = region.control_type or "slider"
    raw = region.control_value
    unit_s = (region.control_unit or "").strip()

    if ctype == "checkbox":
        bval = bool(raw) if not isinstance(raw, str) else raw.strip().lower() in ("1", "true", "yes", "on")
        num_v: Any = 1.0 if bval else 0.0
        return var_name, num_v, ("1" if bval else "0"), ""

    num = _coerce_numeric(raw)
    if num is not None:
        if unit_s:
            q: pint.Quantity = make_quantity(num, unit_s)
            disp_u = format_unit_short(q.units)
            disp_v = f"{int(num)}" if float(num).is_integer() else f"{num:g}"
            return var_name, q, disp_v, disp_u
        disp_v = f"{int(num)}" if float(num).is_integer() else f"{num:g}"
        return var_name, float(num), disp_v, ""

    s_val = "" if raw is None else str(raw)
    return var_name, s_val, s_val, ""

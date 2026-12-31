"""PTC Mathcad Prime (.mcdx) OPC/XML writer with XSD-conformant output.

Produces valid `.mcdx` ZIP/OPC archives containing:
- `[Content_Types].xml`, `_rels/.rels`, `mathcad/_rels/worksheet.xml.rels`
- `docProps/core.xml`, `docProps/app.xml`
- `mathcad/worksheet.xml` (ws:worksheet / ml:* AST / region coordinates in 96-DPI DIP)
- `mathcad/result.xml` (cached synchronized calculation results)
- `mathcad/integration.xml` (Input/Output aliases compatible with Mathcad Automation API)
- `mathcad/settings/presentation.xml` & `mathcad/settings/calculation.xml`
- `mathcad/header.xml` & `mathcad/footer.xml`
- `mathcad/xaml/FlowDocument{N}.XamlPackage` nested ZIP packages for text regions
"""

from __future__ import annotations

import ast
import base64
import io
import json
import math
import pathlib
import re
import uuid
import zipfile
from typing import Any

from lxml import etree


def _safe_xml_comment(tag: str, payload: dict[str, Any]) -> etree._Comment:
    """Serialize metadata JSON into an XML comment escaping `--` per XML 1.0 grammar."""
    encoded = json.dumps(payload, ensure_ascii=False).replace("--", "-\\u002d")
    if encoded.endswith("-"):
        encoded = encoded[:-1] + "\\u002d"
    return etree.Comment(f" {tag}: {encoded} ")

from openmath.engine.evaluator import preprocess_expression
from openmath.mcdx.namespaces import (
    A4_HEIGHT_PX,
    APP_NS,
    CALC_NS,
    CP_NS,
    CT_NS,
    DC_NS,
    INT_NS,
    ML_NS,
    P_NS,
    PRES_NS,
    PX_PER_MM,
    R_NS,
    REL_NS,
    RES_NS,
    U_NS,
    VE_NS,
    WS_NS,
    XAML_NS,
    XML_NS,
    XSI_NS,
)
from openmath.models import Region, Worksheet
from openmath.units import KNOWN_UNIT_SYMBOLS

_ML = f"{{{ML_NS}}}"
_WS = f"{{{WS_NS}}}"
_U = f"{{{U_NS}}}"
_XML_SPACE = f"{{{XML_NS}}}space"

# Pint short unit -> Mathcad unitReference canonical name
_MC_UNIT_MAP = {
    "m": "meter",
    "mm": "millimeter",
    "cm": "centimeter",
    "km": "kilometer",
    "um": "micrometer",
    "µm": "micrometer",
    "in": "inch",
    "inch": "inch",
    "ft": "foot",
    "kg": "kilogram",
    "g": "gram",
    "t": "tonne",
    "lb": "pound",
    "s": "second",
    "ms": "millisecond",
    "min": "minute",
    "h": "hour",
    "hr": "hour",
    "N": "newton",
    "kN": "kilonewton",
    "MN": "meganewton",
    "lbf": "pound_force",
    "Pa": "pascal",
    "kPa": "kilopascal",
    "MPa": "megapascal",
    "GPa": "gigapascal",
    "bar": "bar",
    "atm": "atmosphere",
    "psi": "psi",
    "J": "joule",
    "kJ": "kilojoule",
    "MJ": "megajoule",
    "W": "watt",
    "kW": "kilowatt",
    "MW": "megawatt",
    "Hz": "hertz",
    "kHz": "kilohertz",
    "MHz": "megahertz",
    "rpm": "rpm",
    "rad": "radian",
    "deg": "degree",
    "K": "kelvin",
    "degC": "celsius",
    "degF": "fahrenheit",
    "A": "ampere",
    "V": "volt",
    "ohm": "ohm",
    "F": "farad",
    "H": "henry",
    "T": "tesla",
    "mol": "mole",
    "L": "liter",
    "l": "liter",
}


def _build_unit_monomial(unit_str: str) -> etree._Element | None:
    """Convert a simple or compound Pint unit string (e.g. 'kN*m', 'cm^3', 'kg/m^3') into <u:unitMonomial>."""
    raw = (unit_str or "").strip()
    if not raw:
        return None
    if raw in _MC_UNIT_MAP:
        um = etree.Element(f"{_U}unitMonomial")
        ur = etree.SubElement(um, f"{_U}unitReference")
        ur.set("unit", _MC_UNIT_MAP[raw])
        ur.set("power-numerator", "1")
        ur.set("power-denominator", "1")
        return um
    try:
        from openmath.units import get_ureg, normalize_unit_expr

        ureg = get_ureg()
        parsed = ureg.parse_units(normalize_unit_expr(raw))
        units_dict = getattr(parsed, "_units", {})
        if not units_dict:
            return None
        um = etree.Element(f"{_U}unitMonomial")
        count = 0
        for u_name, power in units_dict.items():
            # Map canonical Pint unit name or short symbol to Mathcad unit name
            short_u = f"{ureg.Unit(u_name):~}"
            mc_name = _MC_UNIT_MAP.get(short_u) or _MC_UNIT_MAP.get(str(u_name)) or str(u_name)
            ur = etree.SubElement(um, f"{_U}unitReference")
            ur.set("unit", mc_name)
            p_float = float(power)
            if p_float.is_integer():
                ur.set("power-numerator", str(int(p_float)))
                ur.set("power-denominator", "1")
            else:
                from fractions import Fraction

                fr = Fraction(p_float).limit_denominator(12)
                ur.set("power-numerator", str(fr.numerator))
                ur.set("power-denominator", str(fr.denominator))
            count += 1
        return um if count > 0 else None
    except Exception:
        return None


def _scalar_to_ml_result(val: Any) -> etree._Element | None:
    if isinstance(val, bool):
        el = etree.Element(f"{_ML}real")
        el.text = "1" if val else "0"
        return el
    if isinstance(val, (int, float)):
        fval = float(val)
        if not math.isfinite(fval):
            return None
        el = etree.Element(f"{_ML}real")
        el.text = repr(fval)
        return el
    if isinstance(val, dict) and "real" in val and "imag" in val:
        try:
            re_v = float(val["real"])
            im_v = float(val["imag"])
        except Exception:
            return None
        if not (math.isfinite(re_v) and math.isfinite(im_v)):
            return None
        if abs(im_v) < 1e-12:
            el = etree.Element(f"{_ML}real")
            el.text = repr(re_v)
            return el
        app = etree.Element(f"{_ML}apply")
        etree.SubElement(app, f"{_ML}plus")
        re_el = etree.SubElement(app, f"{_ML}real")
        re_el.text = repr(re_v)
        im_el = etree.SubElement(app, f"{_ML}imag")
        im_el.text = repr(im_v)
        return app
    return None


def _append_ml_result_value(rd: etree._Element, val: Any, unit_str: str) -> None:
    """Append XSD-valid <ml:result> for scalar, complex, 1D vector, or 2D matrix values with optional units."""
    if isinstance(val, list) and val:
        # 2D matrix or 1D column vector (column-major in Mathcad Prime <ml:matrix>)
        if isinstance(val[0], list):
            rows = len(val)
            cols = max((len(r) for r in val if isinstance(r, list)), default=0)
            if rows > 0 and cols > 0:
                mat = etree.Element(f"{_ML}matrix", rows=str(rows), cols=str(cols))
                for c in range(cols):
                    for r in range(rows):
                        row_v = val[r] if r < len(val) and isinstance(val[r], list) else []
                        cell_v = row_v[c] if c < len(row_v) else 0.0
                        cell_el = _scalar_to_ml_result(cell_v)
                        if cell_el is None:
                            cell_el = etree.Element(f"{_ML}real")
                            cell_el.text = "0"
                        mat.append(cell_el)
                ml_res = etree.SubElement(rd, f"{_ML}result")
                um = _build_unit_monomial(unit_str)
                if um is not None:
                    uv = etree.SubElement(ml_res, f"{_ML}unitedValue")
                    uv.append(mat)
                    uv.append(um)
                else:
                    ml_res.append(mat)
                return
        else:
            rows = len(val)
            mat = etree.Element(f"{_ML}matrix", rows=str(rows), cols="1")
            ok_any = False
            for item in val:
                cell_el = _scalar_to_ml_result(item)
                if cell_el is None:
                    cell_el = etree.Element(f"{_ML}real")
                    cell_el.text = "0"
                else:
                    ok_any = True
                mat.append(cell_el)
            if ok_any:
                ml_res = etree.SubElement(rd, f"{_ML}result")
                um = _build_unit_monomial(unit_str)
                if um is not None:
                    uv = etree.SubElement(ml_res, f"{_ML}unitedValue")
                    uv.append(mat)
                    uv.append(um)
                else:
                    ml_res.append(mat)
                return

    sc_el = _scalar_to_ml_result(val)
    if sc_el is None:
        return
    ml_res = etree.SubElement(rd, f"{_ML}result")
    um = _build_unit_monomial(unit_str)
    if um is not None:
        uv = etree.SubElement(ml_res, f"{_ML}unitedValue")
        uv.append(sc_el)
        uv.append(um)
    else:
        ml_res.append(sc_el)


def _xml_bytes(root: etree._Element) -> bytes:
    return etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=False)


def _ml_id(name: str, label: str = "VARIABLE", contextual: bool = False) -> etree._Element:
    el = etree.Element(f"{_ML}id")
    el.set("labels", label)
    if contextual:
        el.set("label-is-contextual", "true")
    el.set(_XML_SPACE, "preserve")
    el.text = name
    return el


def _wrap_parens(el: etree._Element) -> etree._Element:
    par = etree.Element(f"{_ML}parens")
    par.append(el)
    return par


def _ast_to_ml(node: ast.AST, defined_vars: set[str]) -> etree._Element:
    """Convert a Python AST expression into PTC Mathcad Prime <ml:*> XML."""
    if isinstance(node, ast.Expression):
        return _ast_to_ml(node.body, defined_vars)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return _ml_id("true" if node.value else "false", label="VARIABLE")
        if isinstance(node.value, complex):
            im = node.value.imag
            im_el = etree.Element(f"{_ML}imag")
            im_el.text = str(int(im)) if float(im).is_integer() else repr(im)
            if node.value.real == 0.0:
                return im_el
            re_el = etree.Element(f"{_ML}real")
            re_el.text = str(int(node.value.real)) if float(node.value.real).is_integer() else repr(node.value.real)
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}plus")
            app.append(re_el)
            app.append(im_el)
            return app
        if isinstance(node.value, (int, float)):
            el = etree.Element(f"{_ML}real")
            val = node.value
            if isinstance(val, float) and val.is_integer():
                el.text = str(int(val))
            else:
                el.text = repr(val)
            return el
        el = etree.Element(f"{_ML}str")
        el.text = str(node.value)
        return el

    if isinstance(node, ast.Name):
        _SYS_VARS = {"ORIGIN", "TOL", "CTOL", "PRNPRECISION", "PRNCOLWIDTH"}
        if node.id in _SYS_VARS:
            return _ml_id(node.id, label="SYSTEM", contextual=False)
        _CONST_MAP = {
            "pi": "π",
            "e": "e",
            "e_const": "e",
            "inf": "∞",
            "g": "g",
            "g_0": "g",
            "g_n": "g",
            "c_0": "c",
        }
        if node.id not in defined_vars and node.id in _CONST_MAP:
            return _ml_id(_CONST_MAP[node.id], label="CONSTANT", contextual=True)
        is_unit = (node.id in KNOWN_UNIT_SYMBOLS) and (node.id not in defined_vars)
        if is_unit and node.id == "rpm":
            # Mathcad Prime defines `rpm = 2*pi/60 rad/s`, whereas OpenMath defines `rpm = 1/min` (Hz/60)
            app_rpm = etree.Element(f"{_ML}apply")
            etree.SubElement(app_rpm, f"{_ML}div")
            r1 = etree.SubElement(app_rpm, f"{_ML}real")
            r1.text = "1"
            app_rpm.append(_ml_id("min", label="UNIT", contextual=True))
            return app_rpm
        _MC_UNIT_TOK = {"h": "hr", "g": "gm"}
        u_tok = _MC_UNIT_TOK.get(node.id, node.id) if is_unit else node.id
        # For any user-defined variable (including Greek symbols like α/γ or unit-like names e/N/g/m),
        # omit `label-is-contextual="true"` so Prime 10 respects explicit `labels="VARIABLE"`.
        is_user_var = (not is_unit) and (node.id in defined_vars)
        return _ml_id(u_tok, label="UNIT" if is_unit else "VARIABLE", contextual=not is_user_var)

    # Translate Pint `.to('mm').magnitude` into native Mathcad unit division `expr / mm`
    if (
        isinstance(node, ast.Attribute)
        and node.attr == "magnitude"
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "to"
        and len(node.value.args) == 1
        and isinstance(node.value.args[0], ast.Constant)
        and isinstance(node.value.args[0].value, str)
    ):
        unit_str = node.value.args[0].value.strip()
        app = etree.Element(f"{_ML}apply")
        etree.SubElement(app, f"{_ML}div")
        app.append(_ast_to_ml(node.value.func.value, defined_vars))
        app.append(_expr_to_ml(unit_str, set()))
        return app

    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.USub):
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}neg")
            op_el = _ast_to_ml(node.operand, defined_vars)
            if isinstance(node.operand, ast.BinOp) and isinstance(node.operand.op, (ast.Add, ast.Sub)):
                op_el = _wrap_parens(op_el)
            app.append(op_el)
            return app
        if isinstance(node.op, ast.Not):
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}not")
            app.append(_ast_to_ml(node.operand, defined_vars))
            return app
        return _ast_to_ml(node.operand, defined_vars)

    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        cmp_map = {
            ast.Eq: "equal",
            ast.NotEq: "notEqual",
            ast.Lt: "lessThan",
            ast.LtE: "lessOrEqual",
            ast.Gt: "greaterThan",
            ast.GtE: "greaterOrEqual",
        }
        ml_cmp = cmp_map.get(type(node.ops[0]))
        if ml_cmp:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}{ml_cmp}")
            app.append(_ast_to_ml(node.left, defined_vars))
            app.append(_ast_to_ml(node.comparators[0], defined_vars))
            return app

    if isinstance(node, ast.BoolOp) and len(node.values) >= 2:
        ml_bop = "and" if isinstance(node.op, ast.And) else "or"
        cur = _ast_to_ml(node.values[0], defined_vars)
        for nxt in node.values[1:]:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}{ml_bop}")
            app.append(cur)
            app.append(_ast_to_ml(nxt, defined_vars))
            cur = app
        return cur

    if isinstance(node, ast.BinOp):
        op = node.op
        # Detect number * unit -> <ml:apply><ml:scale/>...
        if isinstance(op, ast.Mult) and isinstance(node.right, ast.Name):
            if node.right.id in KNOWN_UNIT_SYMBOLS and node.right.id not in defined_vars:
                # Bare `var * g` (e.g. `mass * g`) means gravitational acceleration constant, not gram;
                # only numeric literal `120 * g` scales by gram (`gm`).
                if node.right.id == "g" and not isinstance(node.left, ast.Constant):
                    pass
                elif node.right.id == "rpm":
                    app = etree.Element(f"{_ML}apply")
                    etree.SubElement(app, f"{_ML}div")
                    lhs_el = _ast_to_ml(node.left, defined_vars)
                    if isinstance(node.left, ast.BinOp) and isinstance(node.left.op, (ast.Add, ast.Sub)):
                        lhs_el = _wrap_parens(lhs_el)
                    app.append(lhs_el)
                    app.append(_ml_id("min", label="UNIT", contextual=True))
                    return app
                else:
                    app = etree.Element(f"{_ML}apply")
                    etree.SubElement(app, f"{_ML}scale")
                    lhs_el = _ast_to_ml(node.left, defined_vars)
                    if isinstance(node.left, ast.BinOp) and isinstance(node.left.op, (ast.Add, ast.Sub, ast.Mult)):
                        lhs_el = _wrap_parens(lhs_el)
                    app.append(lhs_el)
                    _MC_SCALE_TOK = {"h": "hr", "g": "gm"}
                    u_tok = _MC_SCALE_TOK.get(node.right.id, node.right.id)
                    app.append(_ml_id(u_tok, label="UNIT", contextual=True))
                    return app

        tag_map = {
            ast.Add: "plus",
            ast.Sub: "minus",
            ast.Mult: "mult",
            ast.MatMult: "mult",
            ast.Div: "div",
            ast.Pow: "pow",
        }
        ml_op = tag_map.get(type(op), "mult")
        app = etree.Element(f"{_ML}apply")
        etree.SubElement(app, f"{_ML}{ml_op}")
        lhs_el = _ast_to_ml(node.left, defined_vars)
        rhs_el = _ast_to_ml(node.right, defined_vars)

        # Preserve operator precedence explicitly with <ml:parens> for 1-to-1 Mathcad round-trip
        if isinstance(op, (ast.Mult, ast.MatMult)):
            if isinstance(node.left, ast.BinOp) and isinstance(node.left.op, (ast.Add, ast.Sub)):
                lhs_el = _wrap_parens(lhs_el)
            if isinstance(node.right, ast.BinOp) and isinstance(node.right.op, (ast.Add, ast.Sub)):
                rhs_el = _wrap_parens(rhs_el)
        elif isinstance(op, ast.Sub):
            if isinstance(node.right, ast.BinOp) and isinstance(node.right.op, (ast.Add, ast.Sub)):
                rhs_el = _wrap_parens(rhs_el)
        elif isinstance(op, ast.Pow):
            if isinstance(node.left, (ast.BinOp, ast.UnaryOp)):
                lhs_el = _wrap_parens(lhs_el)

        app.append(lhs_el)
        app.append(rhs_el)
        return app

    if isinstance(node, ast.Call):
        fn_name = ast.unparse(node.func)
        if (
            fn_name == "__om_unit__"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            raw_u = node.args[0].value.strip()
            _MC_EXPLICIT_UNIT = {"h": "hr", "g": "gm", "inch": "in"}
            u_tok = _MC_EXPLICIT_UNIT.get(raw_u, raw_u)
            return _ml_id(u_tok, label="UNIT", contextual=False)
        if fn_name == "matrix" and len(node.args) == 1 and isinstance(node.args[0], ast.List):
            return _list_ast_to_ml_matrix(node.args[0], defined_vars)
        if fn_name == "sqrt" and len(node.args) == 1:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}sqrt")
            app.append(_ast_to_ml(node.args[0], defined_vars))
            return app
        if fn_name == "abs" and len(node.args) == 1:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}absval")
            app.append(_ast_to_ml(node.args[0], defined_vars))
            return app
        if fn_name == "det" and len(node.args) == 1:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}determinant")
            app.append(_ast_to_ml(node.args[0], defined_vars))
            return app
        if fn_name == "mrange" and len(node.args) in (2, 3):
            rng = etree.Element(f"{_ML}range")
            if len(node.args) == 3:
                seq = etree.SubElement(rng, f"{_ML}sequence")
                seq.append(_ast_to_ml(node.args[0], defined_vars))
                seq.append(_ast_to_ml(node.args[2], defined_vars))
                rng.append(_ast_to_ml(node.args[1], defined_vars))
            else:
                rng.append(_ast_to_ml(node.args[0], defined_vars))
                rng.append(_ast_to_ml(node.args[1], defined_vars))
            return rng
        if fn_name == "factorial" and len(node.args) == 1:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}factorial")
            app.append(_ast_to_ml(node.args[0], defined_vars))
            return app
        if fn_name == "matcol" and len(node.args) == 2:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}matcol")
            app.append(_ast_to_ml(node.args[0], defined_vars))
            app.append(_ast_to_ml(node.args[1], defined_vars))
            return app
        if fn_name == "matrow" and len(node.args) == 2:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}matrow")
            app.append(_ast_to_ml(node.args[0], defined_vars))
            app.append(_ast_to_ml(node.args[1], defined_vars))
            return app
        if fn_name == "transpose" and len(node.args) == 1:
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}transpose")
            app.append(_ast_to_ml(node.args[0], defined_vars))
            return app
        if fn_name in ("integrate", "integral") and len(node.args) == 4:
            var_s = ast.unparse(node.args[1]).strip()
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}integral")
            lam = etree.SubElement(app, f"{_ML}lambda")
            bv = etree.SubElement(lam, f"{_ML}boundVars")
            bv.append(_ml_id(var_s, label="VARIABLE"))
            lam.append(_ast_to_ml(node.args[0], defined_vars | {var_s}))
            lb = etree.SubElement(app, f"{_ML}lowerBound")
            lb.append(_ast_to_ml(node.args[2], defined_vars))
            ub = etree.SubElement(app, f"{_ML}upperBound")
            ub.append(_ast_to_ml(node.args[3], defined_vars))
            return app
        if fn_name in ("summation", "mproduct") and len(node.args) == 4:
            var_s = ast.unparse(node.args[1]).strip()
            app = etree.Element(f"{_ML}apply")
            etree.SubElement(app, f"{_ML}{'summation' if fn_name == 'summation' else 'product'}")
            lam = etree.SubElement(app, f"{_ML}lambda")
            bv = etree.SubElement(lam, f"{_ML}boundVars")
            bv.append(_ml_id(var_s, label="VARIABLE"))
            lam.append(_ast_to_ml(node.args[0], defined_vars | {var_s}))
            lb = etree.SubElement(app, f"{_ML}lowerBound")
            lb.append(_ast_to_ml(node.args[2], defined_vars))
            ub = etree.SubElement(app, f"{_ML}upperBound")
            ub.append(_ast_to_ml(node.args[3], defined_vars))
            return app

        mc_fn_name = {
            "log10": "log",
            "arccos": "acos",
            "arcsin": "asin",
            "arctan": "atan",
            "if_cond": "if",
        }.get(fn_name, fn_name)
        app = etree.Element(f"{_ML}apply")
        app.append(_ml_id(mc_fn_name, label="FUNCTION", contextual=True))
        if len(node.args) == 1:
            app.append(_ast_to_ml(node.args[0], defined_vars))
        elif len(node.args) > 1:
            seq = etree.SubElement(app, f"{_ML}sequence")
            for a in node.args:
                seq.append(_ast_to_ml(a, defined_vars))
        else:
            etree.SubElement(app, f"{_ML}placeholder")
        return app

    if isinstance(node, ast.Subscript):
        app = etree.Element(f"{_ML}apply")
        etree.SubElement(app, f"{_ML}indexer")
        app.append(_ast_to_ml(node.value, defined_vars))
        if isinstance(node.slice, ast.Tuple):
            seq = etree.SubElement(app, f"{_ML}sequence")
            for elt in node.slice.elts:
                seq.append(_ast_to_ml(elt, defined_vars))
        else:
            app.append(_ast_to_ml(node.slice, defined_vars))
        return app

    if isinstance(node, ast.List):
        return _list_ast_to_ml_matrix(node, defined_vars)

    return _ml_id(ast.unparse(node), label="VARIABLE", contextual=True)


def _list_ast_to_ml_matrix(list_node: ast.List, defined_vars: set[str]) -> etree._Element:
    """Emit column-major <ml:matrix rows= cols=> element."""
    if list_node.elts and isinstance(list_node.elts[0], ast.List):
        rows = len(list_node.elts)
        cols = len(list_node.elts[0].elts)
        mat = etree.Element(f"{_ML}matrix", rows=str(rows), cols=str(cols))
        for c in range(cols):
            for r in range(rows):
                row_node = list_node.elts[r]
                if isinstance(row_node, ast.List) and c < len(row_node.elts):
                    mat.append(_ast_to_ml(row_node.elts[c], defined_vars))
        return mat
    rows = len(list_node.elts)
    mat = etree.Element(f"{_ML}matrix", rows=str(rows), cols="1")
    for el in list_node.elts:
        mat.append(_ast_to_ml(el, defined_vars))
    return mat


def _expr_to_ml(expr_str: str, defined_vars: set[str]) -> etree._Element:
    pre = preprocess_expression(expr_str, defined_vars)
    try:
        tree = ast.parse(pre, mode="eval")
        return _ast_to_ml(tree, defined_vars)
    except Exception:
        # Handle Mathcad single `=` boolean equality inside nested calls (e.g. `solve(t^2 = 4*t - 5, t)`)
        pre_eq = re.sub(r"(?<![:<>!=])=(?!=)", "==", pre)
        if pre_eq != pre:
            try:
                tree = ast.parse(pre_eq, mode="eval")
                return _ast_to_ml(tree, defined_vars)
            except Exception:
                pass
        return _ml_id(expr_str.strip(), label="VARIABLE", contextual=True)


def _build_unit_override(unit_str: str) -> etree._Element:
    uo = etree.Element(f"{_ML}unitOverride")
    if not unit_str or not unit_str.strip():
        etree.SubElement(uo, f"{_ML}placeholder")
    else:
        uo.append(_expr_to_ml(unit_str.strip(), set()))
    return uo


def _build_xaml_package(text: str) -> bytes:
    """Build a valid nested .XamlPackage ZIP archive for a Mathcad Prime text region."""
    sec = etree.Element(
        f"{{{XAML_NS}}}Section",
        nsmap={None: XAML_NS},
    )
    sec.set(_XML_SPACE, "preserve")
    sec.set("TextAlignment", "Left")
    sec.set("FontFamily", "Tahoma")
    sec.set("FontSize", "12")
    sec.set("Foreground", "#FF000000")

    lines = text.splitlines() if text else [""]
    for line in lines:
        p = etree.SubElement(sec, f"{{{XAML_NS}}}Paragraph")
        run = etree.SubElement(p, f"{{{XAML_NS}}}Run")
        run.text = line

    doc_xaml = etree.tostring(sec, encoding="utf-8", xml_declaration=False)

    ct = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />'
        '<Default Extension="xaml" ContentType="application/vnd.ms-wpf.xaml+xml" />'
        "</Types>"
    ).encode("utf-8")

    rels = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Type="http://schemas.microsoft.com/wpf/2005/10/xaml/entry" Target="/Xaml/Document.xaml" Id="Rxaml1" />'
        "</Relationships>"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as nzf:
        nzf.writestr("[Content_Types].xml", ct)
        nzf.writestr("_rels/.rels", rels)
        nzf.writestr("Xaml/Document.xaml", doc_xaml)
    return buf.getvalue()


def _build_presentation_xml(ws: Worksheet) -> bytes:
    ps = ws.page_settings
    nsmap = {"ws": WS_NS, None: PRES_NS}
    root = etree.Element(f"{{{PRES_NS}}}presentation", nsmap=nsmap)

    m_top = ps.margin_top_mm * PX_PER_MM
    m_bot = ps.margin_bottom_mm * PX_PER_MM
    m_left = ps.margin_left_mm * PX_PER_MM
    m_right = ps.margin_right_mm * PX_PER_MM

    pm = etree.SubElement(root, f"{{{PRES_NS}}}pageModel")
    pm.set("paper-code", ps.paper_size)
    pm.set("grid-size", "Fine")
    pm.set("orientation", "Landscape" if ps.orientation == "landscape" else "Portrait")
    pm.set("margin-type", "Custom")
    pm.set("page-margin", f"{m_left:.4f},{m_top:.4f},{m_right:.4f},{m_bot:.4f}")
    pm.set("show-page-frame", "true" if ps.gost_frame else "false")
    pm.set("show-header-frame", "false")
    pm.set("spell-check-enabled", "false")

    mr = etree.SubElement(root, f"{{{PRES_NS}}}mathRendering")
    styles = etree.SubElement(mr, f"{{{PRES_NS}}}mathStyles")
    for name, weight, style, color in [
        ("Variable", "Normal", "Italic", "#FF000000"),
        ("Unit", "Bold", "Italic", "#FF00008B"),
        ("Constant", "Bold", "Italic", "#FF556B2F"),
        ("Function", "Normal", "Normal", "#FF000000"),
        ("System", "Bold", "Normal", "#FF000000"),
        ("Keyword", "Bold", "Normal", "#FF000000"),
    ]:
        st = etree.SubElement(styles, f"{{{PRES_NS}}}mathStyle")
        st.set("name", name)
        st.set("font-family", "Mathcad UniMath Prime")
        st.set("font-size", "14.666666666666668")
        st.set("font-weight", weight)
        st.set("font-style", style)
        st.set("color", color)
        st.set("font-stretch", "Normal")

    fmt = etree.SubElement(mr, f"{{{PRES_NS}}}formatting")
    fmt.set("FontFamily", "Arial")
    fmt.set("FontSize", "10")
    fmt.set("Bold", "false")
    fmt.set("Italic", "false")
    fmt.set("Underline", "false")
    fmt.set("ForegroundColor", "#FF000000")
    fmt.set("BackgroundColor", "#00FFFFFF")

    ws_res = etree.SubElement(mr, f"{_WS}results")
    gen = etree.SubElement(ws_res, f"{_WS}general")
    gen.set("precision", str(ps.precision))
    gen.set("show-trailing-zeros", "false")
    gen.set("radix", "dec")
    gen.set("zero-threshold", "15")
    gen.set("imaginary-value", "i")
    gen.set("exponential-threshold", "4")
    mat = etree.SubElement(ws_res, f"{_WS}matrix")
    mat.set("size", "12,12")
    mat.set("offset", "0,0")
    mat.set("show-indices", "false")
    mat.set("expand-nested-arrays", "false")
    unit_el = etree.SubElement(ws_res, f"{_WS}unit")
    unit_el.set("simplify-units", "true")

    tr = etree.SubElement(root, f"{{{PRES_NS}}}textRendering")
    tr.set("ProofingLanguage", "en-us")
    tstyles = etree.SubElement(tr, f"{{{PRES_NS}}}textStyles")
    for name, fam, sz in [("areaLayoutStyle", "Arial", "10"), ("headerLayoutStyle", "Tahoma", "11"), ("footerLayoutStyle", "Tahoma", "11")]:
        ts = etree.SubElement(tstyles, f"{{{PRES_NS}}}textStyle")
        ts.set("name", name)
        ts.set("font-family", fam)
        ts.set("font-size", sz)
        ts.set("font-weight", "Normal")
        ts.set("font-style", "Normal")
        ts.set("variants", "Normal")
        ts.set("background", "#00FFFFFF")
        ts.set("foreground", "#FF000000")

    return _xml_bytes(root)


def _build_calculation_xml(origin: int = 0) -> bytes:
    root = etree.Element(f"{{{CALC_NS}}}calculation", nsmap={None: CALC_NS})
    root.set("cache-worksheet", "true")
    biv = etree.SubElement(root, f"{{{CALC_NS}}}builtInVariables")
    biv.set("array-origin", str(origin))
    biv.set("convergence-tolerance", "0.001")
    biv.set("constraint-tolerance", "0.001")
    biv.set("prn-col-width", "8")
    biv.set("prn-precision", "4")
    biv.set("random-seed", "1")
    cb = etree.SubElement(root, f"{{{CALC_NS}}}calculationBehavior")
    cb.set("automatic-recalculation", "true")
    cb.set("strings-use-origin", "false")
    cb.set("matrix-strict-singularity-check", "false")
    cb.set("exact-boolean", "true")
    cb.set("units-in-symbolics", "false")
    cb.set("constants-in-symbolics", "false")
    cb.set("symbolic-engine", "axiom")
    units = etree.SubElement(root, f"{{{CALC_NS}}}units")
    cur = etree.SubElement(units, f"{{{CALC_NS}}}currentUnitSystem")
    cur.set("name", "si")
    return _xml_bytes(root)


def _build_core_xml(ws: Worksheet) -> bytes:
    root = etree.Element(f"{{{CP_NS}}}coreProperties", nsmap={"cp": CP_NS, "dc": DC_NS})
    creator = etree.SubElement(root, f"{{{DC_NS}}}creator")
    creator.text = ws.author or ws.page_settings.gost_stamp.author or "OpenMath User"
    title = etree.SubElement(root, f"{{{DC_NS}}}title")
    title.text = ws.title or ws.page_settings.gost_stamp.title or "Worksheet"
    if ws.description:
        desc = etree.SubElement(root, f"{{{DC_NS}}}description")
        desc.text = ws.description
    lmb = etree.SubElement(root, f"{{{CP_NS}}}lastModifiedBy")
    lmb.text = ws.author or ws.page_settings.gost_stamp.author or "OpenMath User"
    rev = etree.SubElement(root, f"{{{CP_NS}}}revision")
    rev.text = "1"
    return _xml_bytes(root)


def _build_app_xml() -> bytes:
    root = etree.Element(
        f"{{{APP_NS}}}properties",
        nsmap={"xsd": "http://www.w3.org/2001/XMLSchema", "xsi": XSI_NS, None: APP_NS},
    )
    etree.SubElement(root, f"{{{APP_NS}}}appVersion").text = "7.0.0.0"
    sv = etree.SubElement(root, f"{{{APP_NS}}}serializationVersion")
    sv.set("architecture", "x64")
    sv.set("Culture", "en-US")
    sv.set("UiCulture", "en-US")
    sv.text = "7.0.0.0"
    etree.SubElement(root, f"{{{APP_NS}}}engineVersion").text = "7.0.0.30"
    etree.SubElement(root, f"{{{APP_NS}}}build").text = "2021.02.16.002"
    spl = etree.SubElement(root, f"{{{APP_NS}}}schemaPropertiesList")
    for name, ver in [
        ("App", "1.3.4"),
        ("Calculation", "1.4.2"),
        ("Integration", "1.3.1"),
        ("Math", "5.7.0"),
        ("Presentation", "1.7.1"),
        ("Provenance", "1.3.1"),
        ("Result", "1.5.1"),
        ("SimpleTypes", "1.3.1"),
        ("Units", "12.3.1"),
        ("Worksheet", "5.7.0"),
    ]:
        sp_el = etree.SubElement(spl, f"{{{APP_NS}}}schemaProperties")
        sp_el.set("name", name)
        sp_el.set("version", ver)
    return _xml_bytes(root)


def _build_header_footer_parts(
    tag_name: str,
    text: str,
) -> tuple[bytes, bytes | None, tuple[str, bytes] | None]:
    """Build mathcad/header.xml or footer.xml plus optional rels + XamlPackage when text is non-empty."""
    nsmap = {
        "xsi": XSI_NS,
        "ve": VE_NS,
        "r": R_NS,
        "ml": ML_NS,
        "u": U_NS,
        "p": P_NS,
        None: WS_NS,
    }
    root = etree.Element(f"{_WS}{tag_name}", nsmap=nsmap)
    regs = etree.SubElement(root, f"{_WS}regions")

    clean = (text or "").strip()
    if not clean:
        return _xml_bytes(root), None, None

    rel_id = f"R{tag_name}1"
    pkg_path = f"mathcad/xaml/{tag_name.capitalize()}FlowDocument.XamlPackage"
    pkg_bytes = _build_xaml_package(clean)

    reg_el = etree.SubElement(regs, f"{_WS}region")
    reg_el.set("region-id", "0")
    reg_el.set("top", "8.00")
    reg_el.set("left", "20.00")
    reg_el.set("width", "640.00")
    reg_el.set("actualWidth", "640.00")
    reg_el.set("actualHeight", "24.00")
    t_el = etree.SubElement(reg_el, f"{_WS}text")
    t_el.set("item-idref", rel_id)
    fd = etree.SubElement(t_el, f"{{{XAML_NS}}}FlowDocument", nsmap={None: XAML_NS})
    fd.set("FontFamily", "Tahoma")
    fd.set("FontStyle", "Normal")
    fd.set("FontWeight", "Normal")
    fd.set("FontSize", "12")
    fd.set("Foreground", "#FF000000")
    fd.set("Background", "#00FFFFFF")
    fd.set("TextAlignment", "Left")
    fd.set(f"{{{XML_NS}}}lang", "en-us")

    rels_root = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})
    rel = etree.SubElement(rels_root, f"{{{REL_NS}}}Relationship")
    rel.set("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/flowDocument")
    rel.set("Target", f"/{pkg_path}")
    rel.set("Id", rel_id)

    return _xml_bytes(root), _xml_bytes(rels_root), (pkg_path, pkg_bytes)


def _build_ml_program(code: str, defined_vars: set[str]) -> etree._Element:
    """Emit an XSD-valid Mathcad Prime <ml:program> tree from Mathcad program lines."""
    prog = etree.Element(f"{_ML}program")
    local_vars = set(defined_vars)
    raw_lines = [ln for ln in (code or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    i = 0

    inline_try_re = re.compile(r"^try\s+(.+?)\s+on\s+error\s+(.+)$", re.IGNORECASE)

    def _emit_expr_or_try(expr_s: str) -> etree._Element:
        es = expr_s.strip()
        m_tr = inline_try_re.match(es)
        if m_tr:
            tc = etree.Element(f"{_ML}tryCatch")
            tc.append(_emit_expr_or_try(m_tr.group(1)))
            tc.append(_emit_expr_or_try(m_tr.group(2)))
            return tc
        return _expr_to_ml(es, local_vars)

    def _emit_block(start_idx: int, min_indent: int, container: etree._Element) -> int:
        idx = start_idx
        while idx < len(raw_lines):
            raw = raw_lines[idx]
            ind = len(raw) - len(raw.lstrip(" \t"))
            if ind < min_indent:
                break
            s = raw.strip()
            if s.lower() in ("try", "try:"):
                tc_el = etree.SubElement(container, f"{_ML}tryCatch")
                try_prog = etree.SubElement(tc_el, f"{_ML}program")
                idx = _emit_block(idx + 1, ind + 1, try_prog)
                catch_prog = etree.SubElement(tc_el, f"{_ML}program")
                if idx < len(raw_lines):
                    nxt_t = raw_lines[idx]
                    n_ind_t = len(nxt_t) - len(nxt_t.lstrip(" \t"))
                    ns_t = nxt_t.strip().lower()
                    if n_ind_t == ind and ns_t in ("on error", "on error:", "on_error", "on_error:"):
                        idx = _emit_block(idx + 1, ind + 1, catch_prog)
                continue
            if s.startswith("if "):
                cond_s = s[3:].rstrip(":").strip()
                if_el = etree.SubElement(container, f"{_ML}if")
                test_el = etree.SubElement(if_el, f"{_ML}test")
                test_el.append(_emit_expr_or_try(cond_s))
                then_el = etree.SubElement(if_el, f"{_ML}then")
                then_prog = etree.SubElement(then_el, f"{_ML}program")
                idx = _emit_block(idx + 1, ind + 1, then_prog)
                cur_if = if_el
                while idx < len(raw_lines):
                    nxt = raw_lines[idx]
                    n_ind = len(nxt) - len(nxt.lstrip(" \t"))
                    ns = nxt.strip()
                    if n_ind != ind:
                        break
                    if ns.startswith("elif ") or ns.startswith("else if "):
                        # Emit XSD-valid nested <ml:else><ml:program><ml:if> for 1-to-1 reader/XSD parity
                        ec = ns[5:] if ns.startswith("elif ") else ns[8:]
                        else_el = etree.SubElement(cur_if, f"{_ML}else")
                        else_prog = etree.SubElement(else_el, f"{_ML}program")
                        nested_if = etree.SubElement(else_prog, f"{_ML}if")
                        et = etree.SubElement(nested_if, f"{_ML}test")
                        et.append(_emit_expr_or_try(ec.rstrip(":").strip()))
                        ethen = etree.SubElement(nested_if, f"{_ML}then")
                        eprog = etree.SubElement(ethen, f"{_ML}program")
                        idx = _emit_block(idx + 1, ind + 1, eprog)
                        cur_if = nested_if
                        continue
                    if ns.startswith("else") and not ns.startswith("else if"):
                        else_el = etree.SubElement(cur_if, f"{_ML}else")
                        else_prog = etree.SubElement(else_el, f"{_ML}program")
                        idx = _emit_block(idx + 1, ind + 1, else_prog)
                        break
                    break
                continue
            if s.startswith("for ") and " in " in s:
                head = s[4:].rstrip(":").strip()
                vname, it_expr = head.split(" in ", 1)
                for_el = etree.SubElement(container, f"{_ML}for")
                for_el.append(_ml_id(vname.strip(), label="VARIABLE"))
                local_vars.add(vname.strip())
                for_el.append(_emit_expr_or_try(it_expr.strip()))
                body_prog = etree.SubElement(for_el, f"{_ML}program")
                idx = _emit_block(idx + 1, ind + 1, body_prog)
                continue
            if s.startswith("while "):
                cond_s = s[6:].rstrip(":").strip()
                w_el = etree.SubElement(container, f"{_ML}while")
                w_el.append(_emit_expr_or_try(cond_s))
                body_prog = etree.SubElement(w_el, f"{_ML}program")
                idx = _emit_block(idx + 1, ind + 1, body_prog)
                continue
            if s.startswith("return "):
                ret_el = etree.SubElement(container, f"{_ML}return")
                ret_el.append(_emit_expr_or_try(s[7:].strip()))
                idx += 1
                continue
            if "←" in s or ":=" in s:
                sep = "←" if "←" in s else ":="
                lhs, rhs = s.split(sep, 1)
                lhs_c = lhs.strip()
                ld = etree.SubElement(container, f"{_ML}localDefine")
                if lhs_c.startswith("matrix(") and lhs_c.endswith(")"):
                    for cell_nm in re.findall(r"[^\W\d_]\w*", lhs_c):
                        if cell_nm != "matrix":
                            local_vars.add(cell_nm)
                    ld.append(_expr_to_ml(lhs_c, local_vars))
                elif "[" in lhs_c:
                    arr_nm = lhs_c.split("[", 1)[0].strip().lstrip("(").rstrip(")")
                    if arr_nm:
                        local_vars.add(arr_nm)
                    ld.append(_expr_to_ml(lhs_c, local_vars))
                else:
                    ld.append(_ml_id(lhs_c, label="VARIABLE"))
                    local_vars.add(lhs_c)
                ld.append(_emit_expr_or_try(rhs.strip()))
                idx += 1
                continue
            container.append(_emit_expr_or_try(s))
            idx += 1
        return idx

    _emit_block(i, 0, prog)
    return prog


def _split_top_level_relation(expr: str) -> tuple[str, str, str] | None:
    """Split a constraint on a top-level relational operator (ignoring nested parentheses/brackets)."""
    ops = (("<=", "lessOrEqual"), (">=", "greaterOrEqual"), ("==", "equal"), ("!=", "notEqual"), ("=", "equal"))
    depth = 0
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0:
            for sym, tag in ops:
                if expr.startswith(sym, i):
                    if sym == "=" and i > 0 and expr[i - 1] in ":<>!=":
                        continue
                    lhs = expr[:i].strip()
                    rhs = expr[i + len(sym) :].strip()
                    if lhs and rhs:
                        return lhs, tag, rhs
        i += 1
    return None


_SIMPLE_IDENT_RE = re.compile(r"^[A-Za-zА-Яа-яΑ-Ωα-ω_][A-Za-zА-Яа-яΑ-Ωα-ω0-9_]*$")


def _extract_destructure_names(solve_func_params: list[str]) -> list[str]:
    """Extract ordered target variable names from `matrix([[x1], [x2], ...])` destructuring params."""
    if not solve_func_params:
        return []
    try:
        ds_expr = f"matrix({', '.join(solve_func_params)})"
        ds_ast = ast.parse(ds_expr, mode="eval").body
        names: list[str] = []
        if isinstance(ds_ast, ast.Call) and ds_ast.args and isinstance(ds_ast.args[0], ast.List):
            for r_node in ds_ast.args[0].elts:
                if isinstance(r_node, ast.List):
                    for c_node in r_node.elts:
                        if isinstance(c_node, ast.Name):
                            names.append(c_node.id)
                elif isinstance(r_node, ast.Name):
                    names.append(r_node.id)
        return names
    except Exception:
        return []


def _emit_solveblock_region(
    reg_el: etree._Element,
    region: Region,
    defined_vars: set[str],
    start_res_id: int,
    res_root: etree._Element | None = None,
    start_sub_reg_id: int = 1000,
) -> tuple[int, int, float, list[str]]:
    """Emit a native Mathcad Prime <solveblock> inside <region> with integer region-ids.

    Returns `(next_res_id, next_sub_reg_id, block_height_px, published_var_names)`.
    """
    sb = etree.SubElement(reg_el, f"{_WS}solveblock")
    sub_regs = etree.SubElement(sb, f"{_WS}regions")
    res_id = start_res_id
    sub_reg_id = start_sub_reg_id
    y_cur = 18.0
    local_vars = set(defined_vars)

    def _add_rd(rid_str: str) -> None:
        if res_root is not None:
            rd = etree.SubElement(res_root, f"{{{RES_NS}}}resultData")
            rd.set("result-id", rid_str)
            rd.set("calculation-status", "Pending")

    guess_fn_names: set[str] = set()
    for k, v in region.guesses.items():
        k_c = (k or "").strip()
        sr = etree.SubElement(sub_regs, f"{_WS}region")
        sr.set("region-id", str(sub_reg_id))
        sr.set("actualWidth", "80.00")
        sr.set("actualHeight", "26.00")
        sr.set("top", f"{y_cur:.2f}")
        sr.set("left", "18.00")
        sr.set("solve-block-category", "guess-value")
        m_el = etree.SubElement(sr, f"{_WS}math", resultRef=str(res_id))
        d_el = etree.SubElement(m_el, f"{_ML}define")
        rhs_local_vars = local_vars
        fn_g = None if (k_c.startswith("matrix(") and k_c.endswith(")")) else re.match(r"^([^\W\d_]\w*)\s*\(([^)]+)\)$", k_c)
        if fn_g:
            fn_el = etree.SubElement(d_el, f"{_ML}function")
            fn_el.append(_ml_id(fn_g.group(1), label="FUNCTION"))
            bvars = etree.SubElement(fn_el, f"{_ML}boundVars")
            g_args = [a.strip() for a in fn_g.group(2).split(",") if a.strip()]
            for ga in g_args:
                bvars.append(_ml_id(ga, label="VARIABLE"))
            local_vars.add(fn_g.group(1))
            guess_fn_names.add(fn_g.group(1))
            rhs_local_vars = local_vars | set(g_args)
        elif "[" in k_c:
            arr_nm = k_c.split("[", 1)[0].strip().lstrip("(").rstrip(")")
            if arr_nm:
                local_vars.add(arr_nm)
            d_el.append(_expr_to_ml(k_c, local_vars))
        else:
            d_el.append(_ml_id(k_c, label="VARIABLE"))
            local_vars.add(k_c)
        d_el.append(_expr_to_ml(v, rhs_local_vars))
        _add_rd(str(res_id))
        res_id += 1
        sub_reg_id += 1
        y_cur += 32.0

    for c_str in region.constraints:
        c_clean = (c_str or "").strip()
        if not c_clean:
            continue
        sr = etree.SubElement(sub_regs, f"{_WS}region")
        sr.set("region-id", str(sub_reg_id))
        sr.set("actualWidth", "120.00")
        sr.set("actualHeight", "26.00")
        sr.set("top", f"{y_cur:.2f}")
        sr.set("left", "18.00")
        sr.set("solve-block-category", "constraint")
        m_el = etree.SubElement(sr, f"{_WS}math", resultRef=str(res_id))
        rel = _split_top_level_relation(c_clean)
        if rel is not None:
            l_s, tag, r_s = rel
            app = etree.SubElement(m_el, f"{_ML}apply")
            etree.SubElement(app, f"{_ML}{tag}")
            app.append(_expr_to_ml(l_s, local_vars))
            app.append(_expr_to_ml(r_s, local_vars))
        else:
            m_el.append(_expr_to_ml(c_clean, local_vars))
        _add_rd(str(res_id))
        res_id += 1
        sub_reg_id += 1
        y_cur += 32.0

    # Solver call: Find/Minimize/Maximize/Minerr/odesolve/pdesolve(...)
    sr = etree.SubElement(sub_regs, f"{_WS}region")
    sr.set("region-id", str(sub_reg_id))
    sr.set("actualWidth", "140.00")
    sr.set("actualHeight", "36.00")
    sr.set("top", f"{y_cur:.2f}")
    sr.set("left", "18.00")
    sr.set("solve-block-category", "solver")
    m_el = etree.SubElement(sr, f"{_WS}math", resultRef=str(res_id))
    fn_label = {
        "find": "Find",
        "minimize": "Minimize",
        "maximize": "Maximize",
        "minerr": "Minerr",
        "odesolve": "odesolve",
        "pdesolve": "pdesolve",
    }.get(region.solve_mode, "Find")

    def _target_to_ml(tok: str) -> etree._Element:
        t_clean = (tok or "").strip()
        if _SIMPLE_IDENT_RE.match(t_clean):
            t_lbl = "FUNCTION" if t_clean in guess_fn_names else "VARIABLE"
            return _ml_id(t_clean, label=t_lbl, contextual=False)
        return _expr_to_ml(t_clean, local_vars)

    app = etree.Element(f"{_ML}apply")
    app.append(_ml_id(fn_label, label="KEYWORD", contextual=False))
    tgts = [t for t in (region.targets or list(region.guesses.keys())) if (t or "").strip()]
    if len(tgts) == 0:
        # Never emit an empty <ml:sequence/> (rejected by Mathcad Prime XSD)
        etree.SubElement(app, f"{_ML}placeholder")
        t_unit = ""
    elif len(tgts) == 1:
        app.append(_target_to_ml(tgts[0]))
        t_unit = region.target_units.get(tgts[0], "")
    else:
        seq = etree.SubElement(app, f"{_ML}sequence")
        for t in tgts:
            seq.append(_target_to_ml(t))
        t_unit = ""

    published_vars: list[str] = []
    sf_name = (region.solve_func_name or "").strip()
    is_destructure = bool(sf_name and (sf_name == "matrix" or sf_name.startswith("matrix(")))
    ds_names = _extract_destructure_names(region.solve_func_params) if is_destructure else []
    solve_lhs = (
        region.solve_target
        or (region.alias if region.alias_role not in ("input", "output") else "")
        or ""
    ).strip()

    if is_destructure and ds_names:
        d_sol = etree.SubElement(m_el, f"{_ML}define")
        mat_lhs = etree.SubElement(d_sol, f"{_ML}matrix", rows=str(len(ds_names)), cols="1")
        for nm in ds_names:
            mat_lhs.append(_ml_id(nm, label="VARIABLE"))
        d_sol.append(app)
        published_vars.extend(ds_names)
    elif sf_name and region.solve_func_params and not is_destructure and _SIMPLE_IDENT_RE.match(sf_name):
        d_sol = etree.SubElement(m_el, f"{_ML}define")
        fn_el = etree.SubElement(d_sol, f"{_ML}function")
        fn_el.append(_ml_id(sf_name, label="FUNCTION"))
        bvars = etree.SubElement(fn_el, f"{_ML}boundVars")
        for param_s in region.solve_func_params:
            p_clean = param_s.strip()
            if p_clean:
                bvars.append(_ml_id(p_clean, label="VARIABLE"))
        d_sol.append(app)
        published_vars.append(sf_name)
    elif solve_lhs and _SIMPLE_IDENT_RE.match(solve_lhs):
        d_sol = etree.SubElement(m_el, f"{_ML}define")
        d_sol.append(_ml_id(solve_lhs, label="VARIABLE"))
        d_sol.append(app)
        published_vars.append(solve_lhs)
    else:
        ev = etree.SubElement(m_el, f"{_ML}eval")
        ev.append(app)
        ev.append(_build_unit_override(t_unit))
    _add_rd(str(res_id))
    block_h = max(140.0, y_cur + max(48.0, 22.0 * len(ds_names)))
    return res_id + 1, sub_reg_id + 1, block_h, published_vars


def write_mcdx(worksheet: Worksheet, out_path: str | pathlib.Path) -> pathlib.Path:
    """Export an OpenMath `Worksheet` into an XSD-valid PTC Mathcad Prime `.mcdx` archive."""
    dst = pathlib.Path(out_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)

    ws_nsmap = {
        "xsi": XSI_NS,
        "ve": VE_NS,
        "r": R_NS,
        "ml": ML_NS,
        "u": U_NS,
        "p": P_NS,
        None: WS_NS,
    }
    ws_root = etree.Element(f"{_WS}worksheet", nsmap=ws_nsmap)
    ws_root.set("msg-id", "NoMessage")
    regions_el = etree.SubElement(ws_root, f"{_WS}regions")

    res_root = etree.Element(f"{{{RES_NS}}}resultsList", nsmap={"ml": ML_NS, "u": U_NS, None: RES_NS})
    int_root = etree.Element(f"{{{INT_NS}}}regions", nsmap={None: INT_NS})
    ws_rels_root = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})

    xaml_files: dict[str, bytes] = {}
    media_files: dict[str, bytes] = {}
    media_content_types: dict[str, str] = {}
    defined_vars: set[str] = set()
    # Pre-scan global definitions (`≡` / `operator == "global_define"`) so earlier regions treat them as VARIABLE
    for _g_reg in worksheet.sorted_regions():
        if _g_reg.kind == "math" and _g_reg.operator == "global_define":
            _g_raw = (_g_reg.expression or "").strip()
            if ":=" in _g_raw:
                _g_lhs = _g_raw.split(":=", 1)[0].strip()
                if _g_lhs.startswith("matrix(") and _g_lhs.endswith(")"):
                    for _g_cell in re.findall(r"[^\W\d_]\w*", _g_lhs):
                        if _g_cell != "matrix":
                            defined_vars.add(_g_cell)
                else:
                    _g_fn = re.match(r"^([^\W\d_]\w*)\s*\(", _g_lhs)
                    if _g_fn:
                        defined_vars.add(_g_fn.group(1))
                    elif "[" in _g_lhs:
                        _g_arr = _g_lhs.split("[", 1)[0].strip().lstrip("(").rstrip(")")
                        if _g_arr:
                            defined_vars.add(_g_arr)
                    elif _g_lhs:
                        defined_vars.add(_g_lhs)
    math_res_counter = 0
    sub_reg_counter = 10000
    prev_raw_top_px = -1.0
    prev_top_px = -1.0
    prev_left_px = -1.0
    prev_bottom_px = -1.0
    prev_kind = ""
    y_shift_px = 0.0

    for idx, region in enumerate(worksheet.sorted_regions()):
        raw_top_px = (region.page - 1) * A4_HEIGHT_PX + region.y * PX_PER_MM
        left_px = region.x * PX_PER_MM
        top_px = raw_top_px + y_shift_px
        if prev_kind == "solve" and top_px < prev_bottom_px + 16.0:
            y_shift_px += (prev_bottom_px + 16.0) - top_px
            top_px = raw_top_px + y_shift_px
        elif (
            prev_raw_top_px >= 0.0
            and raw_top_px > prev_raw_top_px + 1e-4
            and left_px < prev_left_px - 1.0
            and (top_px - prev_top_px) < 30.0
        ):
            y_shift_px += 30.0 - (top_px - prev_top_px)
            top_px = raw_top_px + y_shift_px
        elif prev_top_px >= 0.0 and top_px < prev_top_px and (prev_top_px - top_px) < 1.0:
            top_px = prev_top_px
        prev_raw_top_px = raw_top_px
        prev_top_px = top_px
        prev_left_px = left_px
        prev_kind = region.kind
        prev_bottom_px = top_px + 26.0
        width_px = max(60.0, region.width * PX_PER_MM)

        reg_el = etree.SubElement(regions_el, f"{_WS}region")
        reg_el.set("region-id", str(idx))
        reg_el.set("actualWidth", f"{width_px:.2f}")
        reg_el.set("actualHeight", "26.0")
        reg_el.set("top", f"{top_px:.2f}")
        reg_el.set("left", f"{left_px:.2f}")
        reg_el.append(_safe_xml_comment("openmath-region", {"id": region.id}))

        if region.kind == "math":
            res_id = str(math_res_counter)
            math_res_counter += 1
            math_el = etree.SubElement(reg_el, f"{_WS}math")
            math_el.set("resultRef", res_id)

            raw = (region.expression or "").strip()
            if ":=" in raw:
                lhs, rhs = raw.split(":=", 1)
                lhs = lhs.strip()
                rhs = rhs.strip()
                if rhs.endswith("=") and not rhs.endswith("=="):
                    rhs = rhs[:-1].strip()
                # Check matrix destructuring vs function definition lhs
                is_mat_lhs = lhs.startswith("matrix(") and lhs.endswith(")")
                fn_m = None if is_mat_lhs else re.match(r"^([^\W\d_]\w*)\s*\(([^)]+)\)$", lhs)
                def_tag = f"{_ML}globalDefine" if region.operator == "global_define" else f"{_ML}define"
                def_el = etree.SubElement(math_el, def_tag)
                rhs_defined = defined_vars
                if is_mat_lhs:
                    for cell_nm in re.findall(r"[^\W\d_]\w*", lhs):
                        if cell_nm != "matrix":
                            defined_vars.add(cell_nm)
                    def_el.append(_expr_to_ml(lhs, defined_vars))
                elif fn_m:
                    fn_el = etree.SubElement(def_el, f"{_ML}function")
                    fn_el.append(_ml_id(fn_m.group(1), label="FUNCTION"))
                    bvars = etree.SubElement(fn_el, f"{_ML}boundVars")
                    fn_args = [a.strip() for a in fn_m.group(2).split(",") if a.strip()]
                    for arg in fn_args:
                        bvars.append(_ml_id(arg, label="VARIABLE"))
                    defined_vars.add(fn_m.group(1))
                    rhs_defined = defined_vars | set(fn_args)
                elif "[" in lhs:
                    arr_nm = lhs.split("[", 1)[0].strip().lstrip("(").rstrip(")")
                    if arr_nm:
                        defined_vars.add(arr_nm)
                    def_el.append(_expr_to_ml(lhs, defined_vars))
                else:
                    _sys_lbl = (
                        "SYSTEM"
                        if lhs in {"ORIGIN", "TOL", "CTOL", "PRNPRECISION", "PRNCOLWIDTH"}
                        else "VARIABLE"
                    )
                    def_el.append(_ml_id(lhs, label=_sys_lbl, contextual=False))
                    defined_vars.add(lhs)

                rhs_ml = _expr_to_ml(rhs, rhs_defined)
                _is_sys_lhs = lhs in {"ORIGIN", "TOL", "CTOL", "PRNPRECISION", "PRNCOLWIDTH"}
                if (
                    (region.operator == "define_eval" or region.result_unit)
                    and region.operator != "global_define"
                    and not _is_sys_lhs
                ):
                    ev_el = etree.SubElement(def_el, f"{_ML}eval")
                    ev_el.append(rhs_ml)
                    ev_el.append(_build_unit_override(region.result_unit))
                else:
                    def_el.append(rhs_ml)
            elif region.operator == "symbolic" or "->" in raw:
                lhs = raw.split("->", 1)[0].strip()
                se = etree.SubElement(math_el, f"{_ML}symEval")
                se.append(_expr_to_ml(lhs, defined_vars))
            else:
                eval_rhs = raw[:-1].strip() if raw.endswith("=") and not raw.endswith("==") else raw
                ev_el = etree.SubElement(math_el, f"{_ML}eval")
                ev_el.append(_expr_to_ml(eval_rhs, defined_vars))
                ev_el.append(_build_unit_override(region.result_unit))

            # Add cached result in result.xml (scalar, complex, 1D/2D matrix, simple & compound units)
            rd = etree.SubElement(res_root, f"{{{RES_NS}}}resultData")
            rd.set("result-id", res_id)
            rd.set("calculation-status", "Synchronized")
            if region.result and region.result.ok and region.result.value is not None:
                _append_ml_result_value(rd, region.result.value, region.result.unit or "")

            # Integration aliases (Input / Output for Mathcad Automation API)
            if region.alias and region.alias_role in ("input", "output"):
                ireg = etree.SubElement(int_root, f"{{{INT_NS}}}region")
                ireg.set("region-id", str(idx))
                if region.alias_role == "input":
                    ireg.set("ioTagType", "Input")
                    wrap = etree.SubElement(ireg, f"{{{INT_NS}}}inputAliases")
                else:
                    ireg.set("ioTagType", "Output")
                    wrap = etree.SubElement(ireg, f"{{{INT_NS}}}outputAliases")
                etree.SubElement(wrap, f"{{{INT_NS}}}alias").text = region.alias

        elif region.kind == "solve":
            sb_w = max(width_px, 280.0)
            reg_el.set("left", "0")
            reg_el.set("width", f"{sb_w:.2f}")
            reg_el.set("actualWidth", f"{sb_w:.2f}")
            math_res_counter, sub_reg_counter, sb_h, pub_vars = _emit_solveblock_region(
                reg_el, region, defined_vars, math_res_counter, res_root=res_root, start_sub_reg_id=sub_reg_counter
            )
            reg_el.set("height", f"{sb_h:.2f}")
            reg_el.set("actualHeight", f"{sb_h:.2f}")
            prev_bottom_px = top_px + sb_h
            for pv in pub_vars:
                defined_vars.add(pv)

        elif region.kind == "program" and region.program_lang == "mathcad":
            res_id = str(math_res_counter)
            math_res_counter += 1
            math_el = etree.SubElement(reg_el, f"{_WS}math")
            math_el.set("resultRef", res_id)
            def_el = etree.SubElement(math_el, f"{_ML}define")
            tgt = (region.program_target or "prog_res").strip()
            prog_defined = set(defined_vars)
            is_mat_tgt = tgt.startswith("matrix(") and tgt.endswith(")")
            fn_p = None if is_mat_tgt else re.match(r"^([^\W\d_]\w*)\s*\(([^)]+)\)$", tgt)
            if is_mat_tgt:
                for cell_nm in re.findall(r"[^\W\d_]\w*", tgt):
                    if cell_nm != "matrix":
                        defined_vars.add(cell_nm)
                        prog_defined.add(cell_nm)
                def_el.append(_expr_to_ml(tgt, prog_defined))
            elif fn_p:
                fn_el = etree.SubElement(def_el, f"{_ML}function")
                fn_el.append(_ml_id(fn_p.group(1), label="FUNCTION"))
                bvars = etree.SubElement(fn_el, f"{_ML}boundVars")
                fn_args = [a.strip() for a in fn_p.group(2).split(",") if a.strip()]
                for arg in fn_args:
                    bvars.append(_ml_id(arg, label="VARIABLE"))
                defined_vars.add(fn_p.group(1))
                prog_defined = defined_vars | set(fn_args)
            elif "[" in tgt:
                arr_nm = tgt.split("[", 1)[0].strip().lstrip("(").rstrip(")")
                if arr_nm:
                    defined_vars.add(arr_nm)
                    prog_defined.add(arr_nm)
                def_el.append(_expr_to_ml(tgt, prog_defined))
            else:
                def_el.append(_ml_id(tgt, label="VARIABLE"))
                defined_vars.add(tgt)
                prog_defined.add(tgt)
            prog_ml = _build_ml_program(region.program_code, prog_defined)
            if region.program_result_unit:
                ev_el = etree.SubElement(def_el, f"{_ML}eval")
                ev_el.append(prog_ml)
                ev_el.append(_build_unit_override(region.program_result_unit))
            else:
                def_el.append(prog_ml)
            rd = etree.SubElement(res_root, f"{{{RES_NS}}}resultData")
            rd.set("result-id", res_id)
            rd.set("calculation-status", "Synchronized")

        elif region.kind == "area":
            import json as _json

            reg_el.attrib.pop("actualWidth", None)
            reg_el.attrib.pop("actualHeight", None)
            reg_el.set("left", "0")
            reg_el.set("height", f"{float(region.area_height_mm or 70.0) * PX_PER_MM:.2f}")
            area_el = etree.SubElement(reg_el, f"{_WS}Area")
            area_el.set("IsCollapsed", "true" if region.area_collapsed else "false")
            meta_obj: dict[str, Any] = {
                "id": region.id,
                "title": region.area_title or "Area",
                "hide_on_export": bool(region.area_hide_on_export),
            }
            if region.area_locked:
                meta_obj["locked"] = True
                meta_obj["encrypted_payload"] = region.area_encrypted_payload or ""
                meta_obj["kdf_salt"] = region.area_kdf_salt or ""
                meta_obj["kdf_iterations"] = int(region.area_kdf_iterations or 200_000)
                meta_obj["protected_count"] = int(region.area_protected_count or 0)
            area_el.append(_safe_xml_comment("openmath-area", meta_obj))
            etree.SubElement(area_el, f"{_WS}regions")

        elif region.kind == "plot":
            p_w = max(width_px, 320.0)
            p_h = 240.0
            reg_el.set("width", f"{p_w:.2f}")
            reg_el.set("height", f"{p_h:.2f}")
            reg_el.set("actualWidth", f"{p_w:.2f}")
            reg_el.set("actualHeight", f"{p_h:.2f}")

            plot_el = etree.SubElement(reg_el, f"{_WS}plot")
            plot_el.set("origin-positioning", "true")
            plot_el.append(
                _safe_xml_comment(
                    "openmath-plot",
                    {
                        "plot_type": region.plot_type or "xy",
                        "plot_title": region.plot_title or "Plot",
                        "plot_var": region.plot_var or "x",
                        "plot_var_y": region.plot_var_y or "",
                        "x_min": str(region.x_min or ""),
                        "x_max": str(region.x_max or ""),
                        "y_min": str(region.y_min or ""),
                        "y_max": str(region.y_max or ""),
                        "x_label": str(region.x_label or ""),
                        "y_label": str(region.y_label or ""),
                        "y2_label": str(region.y2_label or ""),
                        "z_label": str(region.z_label or ""),
                        "log_x": bool(region.log_x),
                        "log_y": bool(region.log_y),
                        "x_unit": str(region.x_unit or ""),
                        "y_unit": str(region.y_unit or ""),
                        "y2_unit": str(region.y2_unit or ""),
                        "z_unit": str(region.z_unit or ""),
                        "samples": int(region.samples or 120),
                        "azimuth": float(region.azimuth if region.azimuth is not None else 40.0),
                        "elevation": float(region.elevation if region.elevation is not None else 28.0),
                        "annotate_extrema": bool(region.annotate_extrema),
                        "project_contours": bool(region.project_contours),
                        "plot_exprs": list(region.plot_exprs or []),
                        "plot_secondary_exprs": list(region.plot_secondary_exprs or []),
                        "plot_markers": list(region.plot_markers or []),
                        "plot_series_styles": list(region.plot_series_styles or []),
                    },
                )
            )

            xy = etree.SubElement(plot_el, f"{_WS}xyPlot")
            etree.SubElement(xy, f"{_WS}title")
            etree.SubElement(xy, f"{_WS}legend")
            traces_el = etree.SubElement(xy, f"{_WS}traces")
            valid_exprs = [e.strip() for e in (region.plot_exprs or []) if e and e.strip()] or ["x"]
            p_var = region.plot_var or "x"
            _dash_to_mcad = {
                "": "Solid",
                "solid": "Solid",
                "dashed": "Dash",
                "6,3": "Dash",
                "dotted": "Dot",
                "2,2": "Dot",
                "dashdot": "DashDot",
                "8,3,2,3": "DashDot",
            }
            for tr_idx, _ in enumerate(valid_exprs[:4]):
                tr_res_id = str(math_res_counter)
                math_res_counter += 1
                tr_el = etree.SubElement(traces_el, f"{_WS}trace")
                tr_el.set("num-of-points", str(max(20, min(int(region.samples or 200), 1000))))
                tr_el.set("resultRef", tr_res_id)
                st_d = region.plot_series_styles[tr_idx] if tr_idx < len(region.plot_series_styles or []) else {}
                raw_col = str(st_d.get("color") or "").strip()
                mcad_col = f"#FF{raw_col[1:].upper()}" if re.match(r"^#[0-9A-Fa-f]{6}$", raw_col) else "#FF00008B"
                raw_dash = str(st_d.get("dash") or "").strip().lower()
                mcad_dash = _dash_to_mcad.get(raw_dash, "Solid")
                raw_w = st_d.get("width")
                mcad_w = str(int(max(1, min(5, round(float(raw_w)))))) if isinstance(raw_w, (int, float)) else "1"
                raw_mk = str(st_d.get("marker") or "none").strip().lower()
                _mk_to_mcad = {
                    "none": "none",
                    "circle": "circle",
                    "square": "rectangle",
                    "rectangle": "rectangle",
                    "filledrectangle": "filledRectangle",
                    "triangle": "filledTriangle",
                    "filledtriangle": "filledTriangle",
                    "diamond": "rhombus",
                    "rhombus": "rhombus",
                    "filledrhombus": "filledRhombus",
                    "star": "filledStar",
                    "filledstar": "filledStar",
                    "cross": "x",
                    "x": "x",
                    "plus": "plus",
                    "point": "point",
                }
                mcad_mk = _mk_to_mcad.get(raw_mk, "none")
                ts_el = etree.SubElement(tr_el, f"{_WS}traceStyle")
                ts_el.set("color", mcad_col)
                ts_el.set("symbol", mcad_mk)
                ts_el.set("line-weight", mcad_w)
                ts_el.set("line-style", mcad_dash)
                ts_el.text = "lines"
                rd_tr = etree.SubElement(res_root, f"{{{RES_NS}}}resultData")
                rd_tr.set("result-id", tr_res_id)
                rd_tr.set("calculation-status", "Pending")
            gs_el = etree.SubElement(xy, f"{_WS}graph-size")
            gs_el.set("width", "230.4")
            gs_el.set("height", "192.0")
            axes_el = etree.SubElement(xy, f"{_WS}axes")

            # X Axis (logarithmic axis requires strictly positive start/end in Mathcad Prime)
            x_start_s = "1" if region.log_x else "-10"
            x_end_s = "1000" if region.log_x else "10"
            xa = etree.SubElement(axes_el, f"{_WS}xAxis", rank="1", start=x_start_s, end=x_end_s)
            xa.set("legend-position", "PlotBoundaryBottom")
            etree.SubElement(xa, f"{_WS}axisLine", position="origin", positionticmark="3", legendWidth="68.38")
            xg = etree.SubElement(xa, f"{_WS}axisGrid")
            etree.SubElement(xg, f"{_WS}gridFrequency").text = "11"
            etree.SubElement(xg, f"{_WS}gridLabels", display="true")
            etree.SubElement(xg, f"{_WS}gridLines")
            etree.SubElement(xg, f"{_WS}tickMarks", display="true")
            etree.SubElement(xa, f"{_WS}axisLabel")
            etree.SubElement(xa, f"{_WS}markers")
            x_peqs = etree.SubElement(xa, f"{_WS}plotEquations")
            x_peq = etree.SubElement(x_peqs, f"{_WS}plotEquation")
            x_m1 = etree.SubElement(x_peq, f"{_WS}math")
            x_m1.append(_ml_id(p_var, label="VARIABLE"))
            x_m2 = etree.SubElement(x_peq, f"{_WS}math")
            etree.SubElement(x_m2, f"{_ML}placeholder")
            x_dom = etree.SubElement(xa, f"{_WS}xyDomain")
            x_dom.set("scale-type", "logarithmic" if region.log_x else "linear")
            x_dom.set("auto-scale", "true")
            x_sv = etree.SubElement(x_dom, f"{_WS}startValue")
            etree.SubElement(x_sv, f"{_ML}placeholder")
            x_ev = etree.SubElement(x_dom, f"{_WS}endValue")
            etree.SubElement(x_ev, f"{_ML}placeholder")

            # Y Axis (logarithmic axis requires strictly positive start/end in Mathcad Prime)
            y_start_s = "1" if region.log_y else "-10"
            y_end_s = "1000" if region.log_y else "10"
            ya = etree.SubElement(axes_el, f"{_WS}yAxis", rank="1", start=y_start_s, end=y_end_s)
            ya.set("legend-position", "PlotBoundaryRight")
            etree.SubElement(ya, f"{_WS}axisLine", position="origin", positionticmark="5", legendWidth="68.38")
            yg = etree.SubElement(ya, f"{_WS}axisGrid")
            etree.SubElement(yg, f"{_WS}gridFrequency").text = "11"
            etree.SubElement(yg, f"{_WS}gridLabels", display="true")
            etree.SubElement(yg, f"{_WS}gridLines")
            etree.SubElement(yg, f"{_WS}tickMarks", display="true")
            etree.SubElement(ya, f"{_WS}axisLabel")
            etree.SubElement(ya, f"{_WS}markers")
            y_peqs = etree.SubElement(ya, f"{_WS}plotEquations")
            for p_expr in valid_exprs[:4]:
                y_peq = etree.SubElement(y_peqs, f"{_WS}plotEquation")
                y_m1 = etree.SubElement(y_peq, f"{_WS}math")
                y_m1.append(_expr_to_ml(p_expr, defined_vars | {p_var, region.plot_var_y or "y"}))
                y_m2 = etree.SubElement(y_peq, f"{_WS}math")
                etree.SubElement(y_m2, f"{_ML}placeholder")
            y_dom = etree.SubElement(ya, f"{_WS}xyDomain")
            y_dom.set("scale-type", "logarithmic" if region.log_y else "linear")
            y_dom.set("auto-scale", "true")
            y_sv = etree.SubElement(y_dom, f"{_WS}startValue")
            etree.SubElement(y_sv, f"{_ML}placeholder")
            y_ev = etree.SubElement(y_dom, f"{_WS}endValue")
            etree.SubElement(y_ev, f"{_ML}placeholder")

        elif region.kind == "control":
            from openmath.engine.controls import resolve_control_binding

            ctrl_meta_dict = {
                "control_type": region.control_type or "slider",
                "control_var": region.control_var or "x_ctrl",
                "control_label": region.control_label or "",
                "control_value": region.control_value,
                "control_unit": region.control_unit or "",
                "control_min": float(region.control_min),
                "control_max": float(region.control_max),
                "control_step": float(region.control_step),
                "control_options": list(region.control_options or []),
                "control_script": region.control_script or "",
            }
            c_var, c_val, _c_disp, _c_u = resolve_control_binding(region)
            if not c_var:
                c_var = "x_ctrl"
            res_id = str(math_res_counter)
            math_res_counter += 1
            math_el = etree.SubElement(reg_el, f"{_WS}math")
            math_el.set("resultRef", res_id)

            raw_val_c = c_val.magnitude if hasattr(c_val, "magnitude") and hasattr(c_val, "units") else c_val
            if isinstance(raw_val_c, bool):
                rhs_expr_c = "1" if raw_val_c else "0"
            elif isinstance(raw_val_c, (int, float)):
                rhs_expr_c = repr(float(raw_val_c)) if isinstance(raw_val_c, float) else str(raw_val_c)
            else:
                rhs_expr_c = f'"{str(raw_val_c)}"'
            c_unit = (region.control_unit or "").strip()
            if c_unit and isinstance(raw_val_c, (int, float)) and not isinstance(raw_val_c, bool):
                rhs_expr_c = f"({rhs_expr_c}) * ({c_unit})"
            def_el = etree.SubElement(math_el, f"{_ML}define")
            def_el.append(_ml_id(c_var, label="VARIABLE", contextual=False))
            def_el.append(_expr_to_ml(rhs_expr_c, defined_vars))
            defined_vars.add(c_var)
            math_el.append(_safe_xml_comment("openmath-control", ctrl_meta_dict))

            rd = etree.SubElement(res_root, f"{{{RES_NS}}}resultData")
            rd.set("result-id", res_id)
            rd.set("calculation-status", "Synchronized")

        elif (region.image_data_uri or "").strip().startswith("data:image/"):
            # Native <ws:picture> region with binary image part in mathcad/media/ + OpenMath caption metadata
            uri = region.image_data_uri.strip()
            m_uri = re.match(r"^data:(image/[A-Za-z0-9.+-]+);base64,(.*)$", uri, flags=re.DOTALL)
            raw_img_bytes = b""
            img_mime = "image/png"
            img_ext = "png"
            if m_uri:
                img_mime = m_uri.group(1).lower()
                sub = img_mime.split("/", 1)[1]
                if sub in ("jpeg", "jpg"):
                    img_ext = "jpg"
                    img_mime = "image/jpeg"
                elif sub == "svg+xml":
                    img_ext = "svg"
                elif sub in ("png", "gif", "webp", "bmp"):
                    img_ext = sub
                else:
                    img_ext = "png"
                try:
                    raw_img_bytes = base64.b64decode(m_uri.group(2).strip(), validate=False)
                except Exception:
                    raw_img_bytes = b""
            rel_id = f"R{uuid.uuid4().hex[:16]}"
            media_part = f"mathcad/media/image{idx}.{img_ext}"
            media_files[media_part] = raw_img_bytes
            media_content_types[img_ext] = img_mime

            rel_el = etree.SubElement(ws_rels_root, f"{{{REL_NS}}}Relationship")
            rel_el.set("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image")
            rel_el.set("Target", f"/{media_part}")
            rel_el.set("Id", rel_id)

            reg_el.set("width", f"{width_px:.2f}")
            pic_el = etree.SubElement(reg_el, f"{_WS}picture")
            pic_el.set("item-idref", rel_id)
            pic_el.append(
                _safe_xml_comment(
                    "openmath-image",
                    {
                        "image_caption": region.image_caption or "",
                        "text": region.text or "",
                        "text_style": region.text_style or "note",
                    },
                )
            )

        else:
            # Render text, table, python script descriptions as valid FlowDocument text regions
            text_body = _region_as_text(region)
            rel_id = f"R{uuid.uuid4().hex[:16]}"
            pkg_name = f"mathcad/xaml/FlowDocument{idx}.XamlPackage"
            xaml_files[pkg_name] = _build_xaml_package(text_body)

            rel_el = etree.SubElement(ws_rels_root, f"{{{REL_NS}}}Relationship")
            rel_el.set("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/flowDocument")
            rel_el.set("Target", f"/{pkg_name}")
            rel_el.set("Id", rel_id)

            reg_el.set("width", f"{width_px:.2f}")
            t_el = etree.SubElement(reg_el, f"{_WS}text")
            t_el.set("item-idref", rel_id)
            if region.kind == "table":
                t_el.append(
                    _safe_xml_comment(
                        "openmath-table",
                        {
                            "table_name": region.table_name or "",
                            "headers": list(region.headers or []),
                            "column_units": list(region.column_units or []),
                            "rows": [list(r) for r in (region.rows or [])],
                            "excel_inputs": list(region.excel_inputs or []),
                            "excel_outputs": list(region.excel_outputs or []),
                            "excel_xlsx_b64": region.excel_xlsx_b64 or "",
                        },
                    )
                )
            elif region.kind == "program":
                t_el.append(
                    _safe_xml_comment(
                        "openmath-program",
                        {
                            "program_lang": region.program_lang or "python",
                            "program_target": region.program_target or "",
                            "program_code": region.program_code or "",
                            "program_result_unit": region.program_result_unit or "",
                        },
                    )
                )
                ptgt = (region.program_target or "").strip()
                if ptgt:
                    fn_m = re.match(r"^([^\W\d_]\w*)\s*\(", ptgt)
                    if fn_m:
                        defined_vars.add(fn_m.group(1))
                    elif ptgt.isidentifier():
                        defined_vars.add(ptgt)
            fd = etree.SubElement(t_el, f"{{{XAML_NS}}}FlowDocument", nsmap={None: XAML_NS})
            fd.set("FontFamily", "Tahoma")
            fd.set("FontStyle", "Normal")
            fd.set("FontWeight", "Normal")
            fd.set("FontSize", "12")
            fd.set("Foreground", "#FF000000")
            fd.set("Background", "#00FFFFFF")
            fd.set("TextAlignment", "Left")
            fd.set(f"{{{XML_NS}}}lang", "en-us")

    # Package-level [Content_Types].xml
    ct_root = etree.Element(f"{{{CT_NS}}}Types", nsmap={None: CT_NS})
    for ext, ctype in [
        ("xml", "application/vnd.openxmlformats-officedocument.mathprocessingml.mathcad.main+xml"),
        ("rels", "application/vnd.openxmlformats-package.relationships+xml"),
        ("XamlPackage", "application/zip"),
        *sorted(media_content_types.items()),
    ]:
        d = etree.SubElement(ct_root, f"{{{CT_NS}}}Default")
        d.set("Extension", ext)
        d.set("ContentType", ctype)
    for part, ctype in [
        ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        ("/docProps/app.xml", "application/mathcad.extended-properties+xml"),
        ("/mathcad/settings/presentation.xml", "application/vnd.openxmlformats-officedocument.mathprocessingml.mathcad.settings.presentation+xml"),
        ("/mathcad/settings/calculation.xml", "application/vnd.openxmlformats-officedocument.mathprocessingml.mathcad.settings.calculation+xml"),
        ("/mathcad/result.xml", "application/vnd.openxmlformats-officedocument.mathprocessingml.mathcad.result+xml"),
        ("/mathcad/integration.xml", "application/vnd.openxmlformats-officedocument.mathprocessingml.mathcad.integration+xml"),
    ]:
        ov = etree.SubElement(ct_root, f"{{{CT_NS}}}Override")
        ov.set("PartName", part)
        ov.set("ContentType", ctype)

    # Package-level _rels/.rels
    pkg_rels = etree.Element(f"{{{REL_NS}}}Relationships", nsmap={None: REL_NS})
    for rtype, target, rid in [
        ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "/mathcad/worksheet.xml", "Rworksheet"),
        ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "/mathcad/header.xml", "Rheader"),
        ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument", "/mathcad/footer.xml", "Rfooter"),
        ("http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties", "/docProps/core.xml", "Rcore"),
    ]:
        rel = etree.SubElement(pkg_rels, f"{{{REL_NS}}}Relationship")
        rel.set("Type", rtype)
        rel.set("Target", target)
        rel.set("Id", rid)

    hdr_text = worksheet.page_settings.header_text or ""
    if not hdr_text and worksheet.page_settings.gost_frame:
        stamp = worksheet.page_settings.gost_stamp
        hdr_parts = [p for p in (stamp.organization, stamp.document_code, stamp.title) if p]
        hdr_text = " | ".join(hdr_parts)
    ftr_text = worksheet.page_settings.footer_text or ""

    header_xml, header_rels, header_xaml = _build_header_footer_parts("header", hdr_text)
    footer_xml, footer_rels, footer_xaml = _build_header_footer_parts("footer", ftr_text)

    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _xml_bytes(ct_root))
        zf.writestr("_rels/.rels", _xml_bytes(pkg_rels))
        zf.writestr("docProps/core.xml", _build_core_xml(worksheet))
        zf.writestr("docProps/app.xml", _build_app_xml())
        zf.writestr("mathcad/worksheet.xml", _xml_bytes(ws_root))
        if xaml_files or media_files:
            zf.writestr("mathcad/_rels/worksheet.xml.rels", _xml_bytes(ws_rels_root))
            for fname, data in xaml_files.items():
                zf.writestr(fname, data)
            for fname, data in media_files.items():
                zf.writestr(fname, data)
        zf.writestr("mathcad/result.xml", _xml_bytes(res_root))
        zf.writestr("mathcad/integration.xml", _xml_bytes(int_root))
        zf.writestr("mathcad/header.xml", header_xml)
        if header_rels and header_xaml:
            zf.writestr("mathcad/_rels/header.xml.rels", header_rels)
            zf.writestr(header_xaml[0], header_xaml[1])
        zf.writestr("mathcad/footer.xml", footer_xml)
        if footer_rels and footer_xaml:
            zf.writestr("mathcad/_rels/footer.xml.rels", footer_rels)
            zf.writestr(footer_xaml[0], footer_xaml[1])
        zf.writestr("mathcad/settings/presentation.xml", _build_presentation_xml(worksheet))
        zf.writestr("mathcad/settings/calculation.xml", _build_calculation_xml(worksheet.page_settings.origin))

    return dst


def _region_as_text(region: Region) -> str:
    if region.kind == "text":
        return region.text or ""
    if region.kind == "table":
        lines = [f"Table: {region.table_name}" if region.table_name else "Table"]
        if region.headers:
            lines.append(" | ".join(region.headers))
        for row in region.rows:
            lines.append(" | ".join(str(c) for c in row))
        return "\n".join(lines)
    if region.kind == "solve":
        lines = [f"Solve Block ({region.solve_mode.upper()})"]
        for k, v in region.guesses.items():
            lines.append(f"Guess: {k} := {v}")
        for c in region.constraints:
            lines.append(f"Constraint: {c}")
        if region.result and region.result.display_value:
            lines.append(f"Solution: {region.result.display_value}")
        return "\n".join(lines)
    if region.kind == "program":
        header = f"Program ({region.program_lang}): {region.program_target}" if region.program_target else f"Program ({region.program_lang})"
        out = f"\nResult: {region.result.display_value} {region.result.unit}".strip() if region.result and region.result.ok else ""
        return f"{header}\n{region.program_code}{out}"
    if region.kind == "plot":
        return f"2D Plot: {region.plot_title or ', '.join(region.plot_exprs)} ({region.plot_var} in [{region.x_min}, {region.x_max}])"
    if region.kind == "control":
        lbl = region.control_label or region.control_var or "Control"
        u_s = f" {region.control_unit}" if region.control_unit else ""
        return f"Control ({region.control_type}): {lbl} := {region.control_value}{u_s}"
    return ""

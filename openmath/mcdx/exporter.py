"""High-level PTC Mathcad Prime (.mcdx) exporter with XSD validation and lossless round-trip verification."""

from __future__ import annotations

import math
import pathlib
import tempfile
from typing import Any

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Worksheet


def export_mcdx(
    worksheet: Worksheet,
    out_path: str | pathlib.Path,
    *,
    evaluate_first: bool = True,
    validate_xsd: bool = True,
) -> dict[str, Any]:
    """Export a `Worksheet` to `.mcdx` and optionally run OPC/XSD validation."""
    ws_out = evaluate_worksheet(worksheet) if evaluate_first else worksheet
    dst = write_mcdx(ws_out, out_path)
    report: dict[str, Any] = {
        "path": str(dst),
        "valid": True,
        "checked_parts": [],
        "errors": [],
        "regions_exported": len(ws_out.regions),
    }
    if validate_xsd:
        v = validate_mcdx_archive(dst)
        report["valid"] = bool(v["valid"])
        report["checked_parts"] = list(v.get("checked_parts", []))
        report["errors"] = list(v.get("errors", []))
        if not report["valid"]:
            raise ValueError(f"Generated .mcdx failed XSD validation: {report['errors'][:3]}")
    return report


def _values_close(
    a: Any,
    b: Any,
    *,
    unit_a: str = "",
    unit_b: str = "",
    rtol: float = 1e-4,
    atol: float = 1e-7,
) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        fa, fb = float(a), float(b)
        if not (math.isfinite(fa) and math.isfinite(fb)):
            return False
        if unit_a and unit_b and unit_a != unit_b:
            try:
                from openmath.units import get_ureg

                ureg = get_ureg()
                qa = ureg.Quantity(fa, unit_a.replace("²", "**2").replace("³", "**3").replace("⁴", "**4").replace("·", "*"))
                qb = ureg.Quantity(fb, unit_b.replace("²", "**2").replace("³", "**3").replace("⁴", "**4").replace("·", "*"))
                fb_conv = float(qb.to(qa.units).magnitude)
                return math.isclose(fa, fb_conv, rel_tol=rtol, abs_tol=atol)
            except Exception:
                return False
        return math.isclose(fa, fb, rel_tol=rtol, abs_tol=atol)
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return all(_values_close(x, y, unit_a=unit_a, unit_b=unit_b, rtol=rtol, atol=atol) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict) and "real" in a and "real" in b:
        return _values_close(a["real"], b["real"], rtol=rtol, atol=atol) and _values_close(
            a["imag"], b["imag"], rtol=rtol, atol=atol
        )
    return a == b


def verify_mcdx_roundtrip(worksheet: Worksheet, *, rtol: float = 1e-4) -> dict[str, Any]:
    """Verify lossless `.omath -> .mcdx -> XSD validate -> read_mcdx -> evaluate` round-trip."""
    orig_eval = evaluate_worksheet(worksheet)
    with tempfile.TemporaryDirectory() as td:
        mcdx_path = pathlib.Path(td) / "roundtrip.mcdx"
        exp_info = export_mcdx(orig_eval, mcdx_path, evaluate_first=False, validate_xsd=True)
        reimported = read_mcdx(mcdx_path)
        rt_eval = evaluate_worksheet(reimported)

    orig_math = [r for r in orig_eval.sorted_regions() if r.kind == "math" and r.result and r.result.ok and r.result.value is not None]
    rt_math = [r for r in rt_eval.sorted_regions() if r.kind == "math" and r.result and r.result.ok and r.result.value is not None]

    mismatches: list[dict[str, Any]] = []
    matched = 0
    for r_o, r_r in zip(orig_math, rt_math):
        if _values_close(
            r_o.result.value,
            r_r.result.value,
            unit_a=r_o.result.unit or "",
            unit_b=r_r.result.unit or "",
            rtol=rtol,
        ):
            matched += 1
        else:
            mismatches.append(
                {
                    "expr_orig": r_o.expression,
                    "expr_rt": r_r.expression,
                    "orig_value": r_o.result.value,
                    "orig_unit": r_o.result.unit,
                    "rt_value": r_r.result.value,
                    "rt_unit": r_r.result.unit,
                }
            )

    orig_plots = [r for r in orig_eval.regions if r.kind == "plot"]
    rt_plots = [r for r in rt_eval.regions if r.kind == "plot"]
    orig_areas = [r for r in orig_eval.regions if r.kind == "area"]
    rt_areas = [r for r in rt_eval.regions if r.kind == "area"]

    ok = (
        exp_info["valid"]
        and len(orig_math) == len(rt_math)
        and matched == len(orig_math)
        and len(orig_plots) == len(rt_plots)
        and len(orig_areas) == len(rt_areas)
        and not mismatches
    )
    return {
        "ok": ok,
        "xsd_valid": exp_info["valid"],
        "math_checked": len(orig_math),
        "math_matched": matched,
        "plots_orig": len(orig_plots),
        "plots_rt": len(rt_plots),
        "areas_orig": len(orig_areas),
        "areas_rt": len(rt_areas),
        "mismatches": mismatches,
    }


__all__ = ["export_mcdx", "verify_mcdx_roundtrip", "write_mcdx"]

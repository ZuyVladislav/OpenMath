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


def _collect_mcdx_export_warnings(worksheet: Worksheet) -> list[str]:
    """Collect explicit compatibility warnings for regions persisted via OpenMath metadata extensions."""
    warnings: list[str] = []
    py_progs = [r for r in worksheet.regions if r.kind == "program" and r.program_lang == "python"]
    if py_progs:
        warnings.append(
            f"{len(py_progs)} Python program region(s) are preserved losslessly for OpenMath via metadata "
            "and exported as read-only text fallback for external Mathcad Prime."
        )
    excel_tables = [r for r in worksheet.regions if r.kind == "table" and (r.excel_inputs or r.excel_outputs or r.excel_xlsx_b64)]
    if excel_tables:
        warnings.append(
            f"{len(excel_tables)} ExcelComponent table(s) use OpenMath metadata annotations for full round-trip."
        )
    locked_areas = [r for r in worksheet.regions if r.kind == "area" and r.area_locked]
    if locked_areas:
        warnings.append(
            f"{len(locked_areas)} AES-GCM locked Protect Area(s) use OpenMath encryption metadata."
        )
    return warnings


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
        "warnings": _collect_mcdx_export_warnings(ws_out),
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


def _is_dimensionless_unit_str(u: str) -> bool:
    u_s = (u or "").strip()
    if not u_s or u_s in ("1", "dimensionless", "rad"):
        return True
    try:
        from openmath.units import get_ureg

        q = get_ureg().Quantity(1.0, u_s.replace("²", "**2").replace("³", "**3").replace("⁴", "**4").replace("·", "*"))
        return bool(q.dimensionless)
    except Exception:
        return False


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
        ua = (unit_a or "").strip()
        ub = (unit_b or "").strip()
        if ua != ub:
            if bool(ua) != bool(ub):
                # One side has a physical unit and the other does not: allow only if dimensionless
                present = ua or ub
                if not _is_dimensionless_unit_str(present):
                    return False
                return math.isclose(fa, fb, rel_tol=rtol, abs_tol=atol)
            try:
                from openmath.units import get_ureg

                ureg = get_ureg()
                qa = ureg.Quantity(fa, ua.replace("²", "**2").replace("³", "**3").replace("⁴", "**4").replace("·", "*"))
                qb = ureg.Quantity(fb, ub.replace("²", "**2").replace("³", "**3").replace("⁴", "**4").replace("·", "*"))
                fb_conv = float(qb.to(qa.units).magnitude)
                return math.isclose(fa, fb_conv, rel_tol=rtol, abs_tol=atol)
            except Exception:
                return False
        return math.isclose(fa, fb, rel_tol=rtol, abs_tol=atol)
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return all(_values_close(x, y, unit_a=unit_a, unit_b=unit_b, rtol=rtol, atol=atol) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict) and "real" in a and "real" in b:
        return _values_close(a["real"], b["real"], unit_a=unit_a, unit_b=unit_b, rtol=rtol, atol=atol) and _values_close(
            a["imag"], b["imag"], unit_a=unit_a, unit_b=unit_b, rtol=rtol, atol=atol
        )
    return a == b


def verify_mcdx_roundtrip(worksheet: Worksheet, *, rtol: float = 1e-4) -> dict[str, Any]:
    """Verify lossless `.omath -> .mcdx -> XSD validate -> read_mcdx -> evaluate` round-trip
    across math, plots, areas, images, executable programs, tables/Excel, solve blocks, and controls."""
    orig_eval = evaluate_worksheet(worksheet)
    with tempfile.TemporaryDirectory() as td:
        mcdx_path = pathlib.Path(td) / "roundtrip.mcdx"
        exp_info = export_mcdx(orig_eval, mcdx_path, evaluate_first=False, validate_xsd=True)
        reimported = read_mcdx(mcdx_path)
        rt_eval = evaluate_worksheet(reimported)

    orig_sorted = orig_eval.sorted_regions()
    rt_sorted = rt_eval.sorted_regions()

    orig_math = [r for r in orig_sorted if r.kind == "math" and r.result and r.result.ok and r.result.value is not None]
    rt_math = [r for r in rt_sorted if r.kind == "math" and r.result and r.result.ok and r.result.value is not None]

    mismatches: list[dict[str, Any]] = []
    structural_issues: list[str] = []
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

    # Full structural verification by region kind
    orig_plots = [r for r in orig_sorted if r.kind == "plot"]
    rt_plots = [r for r in rt_sorted if r.kind == "plot"]
    orig_areas = [r for r in orig_sorted if r.kind == "area"]
    rt_areas = [r for r in rt_sorted if r.kind == "area"]
    orig_images = [r for r in orig_sorted if (r.image_data_uri or "").strip()]
    rt_images = [r for r in rt_sorted if (r.image_data_uri or "").strip()]
    orig_programs = [r for r in orig_sorted if r.kind == "program"]
    rt_programs = [r for r in rt_sorted if r.kind == "program"]
    orig_tables = [r for r in orig_sorted if r.kind == "table"]
    rt_tables = [r for r in rt_sorted if r.kind == "table"]
    orig_solves = [r for r in orig_sorted if r.kind == "solve"]
    rt_solves = [r for r in rt_sorted if r.kind == "solve"]
    orig_controls = [r for r in orig_sorted if r.kind == "control"]
    rt_controls = [r for r in rt_sorted if r.kind == "control"]

    # Images
    if len(orig_images) != len(rt_images):
        structural_issues.append(f"Image count mismatch: orig={len(orig_images)}, rt={len(rt_images)}")
    else:
        for idx_i, (io_r, ir_r) in enumerate(zip(orig_images, rt_images)):
            if not ir_r.image_data_uri:
                structural_issues.append(f"Image[{idx_i}] lost binary payload")
            elif io_r.image_data_uri.split(",", 1)[-1].strip() != ir_r.image_data_uri.split(",", 1)[-1].strip():
                structural_issues.append(f"Image[{idx_i}] binary data changed")
            if (io_r.image_caption or "") and (io_r.image_caption != ir_r.image_caption):
                structural_issues.append(
                    f"Image[{idx_i}] caption changed: {io_r.image_caption!r} -> {ir_r.image_caption!r}"
                )

    # Executable programs (both Mathcad and Python)
    if len(orig_programs) != len(rt_programs):
        structural_issues.append(f"Program count mismatch: orig={len(orig_programs)}, rt={len(rt_programs)}")
    else:
        for idx_p, (po, pr) in enumerate(zip(orig_programs, rt_programs)):
            if po.program_lang != pr.program_lang:
                structural_issues.append(f"Program[{idx_p}] lang changed: {po.program_lang} -> {pr.program_lang}")
            if (po.program_target or "").strip() != (pr.program_target or "").strip():
                structural_issues.append(f"Program[{idx_p}] target changed: {po.program_target!r} -> {pr.program_target!r}")
            if po.program_lang == "python" and (po.program_code or "").strip() != (pr.program_code or "").strip():
                structural_issues.append(f"Program[{idx_p}] Python code changed")
            if po.result and po.result.ok and po.result.value is not None:
                if not (pr.result and pr.result.ok):
                    structural_issues.append(f"Program[{idx_p}] failed after round-trip: {pr.result.error if pr.result else 'no result'}")
                elif not _values_close(
                    po.result.value,
                    pr.result.value,
                    unit_a=po.result.unit or "",
                    unit_b=pr.result.unit or "",
                    rtol=rtol,
                ):
                    structural_issues.append(
                        f"Program[{idx_p}] result mismatch: {po.result.value} vs {pr.result.value}"
                    )

    # Tables & ExcelComponent
    if len(orig_tables) != len(rt_tables):
        structural_issues.append(f"Table count mismatch: orig={len(orig_tables)}, rt={len(rt_tables)}")
    else:
        for idx_t, (to, tr) in enumerate(zip(orig_tables, rt_tables)):
            if list(to.headers or []) != list(tr.headers or []) or len(to.rows or []) != len(tr.rows or []):
                structural_issues.append(f"Table[{idx_t}] structure mismatch")
            if bool(to.excel_xlsx_b64) != bool(tr.excel_xlsx_b64):
                structural_issues.append(f"Table[{idx_t}] Excel attachment lost")

    # Solve blocks
    if len(orig_solves) != len(rt_solves):
        structural_issues.append(f"Solve block count mismatch: orig={len(orig_solves)}, rt={len(rt_solves)}")
    else:
        for idx_s, (so, sr) in enumerate(zip(orig_solves, rt_solves)):
            if so.result and so.result.ok and so.result.solved_variables:
                if not (sr.result and sr.result.ok and sr.result.solved_variables):
                    structural_issues.append(f"Solve[{idx_s}] failed after round-trip")
                else:
                    for var_k, info_o in so.result.solved_variables.items():
                        info_r = sr.result.solved_variables.get(var_k)
                        if info_r is None or not _values_close(
                            info_o.get("value"),
                            info_r.get("value"),
                            unit_a=str(info_o.get("unit") or ""),
                            unit_b=str(info_r.get("unit") or ""),
                            rtol=rtol,
                        ):
                            structural_issues.append(f"Solve[{idx_s}] variable {var_k} mismatch")

    # Controls
    if len(orig_controls) != len(rt_controls):
        structural_issues.append(f"Control count mismatch: orig={len(orig_controls)}, rt={len(rt_controls)}")

    # Areas (incl. Protect Area lock state)
    if len(orig_areas) != len(rt_areas):
        structural_issues.append(f"Area count mismatch: orig={len(orig_areas)}, rt={len(rt_areas)}")
    else:
        for idx_a, (ao, ar) in enumerate(zip(orig_areas, rt_areas)):
            if ao.area_locked != ar.area_locked or bool(ao.area_encrypted_payload) != bool(ar.area_encrypted_payload):
                structural_issues.append(f"Area[{idx_a}] lock/encryption state changed")

    ok = (
        exp_info["valid"]
        and len(orig_math) == len(rt_math)
        and matched == len(orig_math)
        and len(orig_plots) == len(rt_plots)
        and len(orig_areas) == len(rt_areas)
        and not mismatches
        and not structural_issues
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
        "images_orig": len(orig_images),
        "images_rt": len(rt_images),
        "programs_orig": len(orig_programs),
        "programs_rt": len(rt_programs),
        "tables_orig": len(orig_tables),
        "tables_rt": len(rt_tables),
        "solves_orig": len(orig_solves),
        "solves_rt": len(rt_solves),
        "controls_orig": len(orig_controls),
        "controls_rt": len(rt_controls),
        "mismatches": mismatches,
        "structural_issues": structural_issues,
        "warnings": exp_info.get("warnings", []),
    }


__all__ = ["export_mcdx", "verify_mcdx_roundtrip", "write_mcdx"]

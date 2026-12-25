"""Environment diagnostics for OpenMath CAD bridges (`openmath cad doctor`)."""

from __future__ import annotations

import importlib
import math
import platform
import shutil
import sys
from typing import Any

from openmath.cad.base import CadParameter
from openmath.cad.freecad_bridge import FreeCADBridge
from openmath.cad.kompas3d import Kompas3DBridge


def _find_freecadcmd() -> str | None:
    """Locate FreeCADCmd / freecadcmd CLI binary if installed."""
    for candidate in ("freecadcmd", "FreeCADCmd", "FreeCADCmd.exe", "freecadcmd.exe"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _check_pint() -> dict[str, Any]:
    try:
        pint_mod = importlib.import_module("pint")
        p_len = CadParameter(name="probe_len", value=1.0, unit="m").to_unit("mm")
        p_ang = CadParameter(name="probe_ang", value=math.pi, unit="rad").to_unit("deg")
        ok = math.isclose(p_len.value, 1000.0, rel_tol=1e-9) and math.isclose(
            p_ang.value, 180.0, rel_tol=1e-9
        )
        return {
            "available": True,
            "ok": ok,
            "version": str(getattr(pint_mod, "__version__", "unknown")),
        }
    except Exception as exc:
        return {"available": False, "ok": False, "error": str(exc)}


def _check_lxml() -> dict[str, Any]:
    try:
        lxml_mod = importlib.import_module("lxml")
        return {
            "available": True,
            "version": str(getattr(lxml_mod, "__version__", "unknown")),
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def _check_pywin32() -> dict[str, Any]:
    if sys.platform != "win32":
        return {
            "available": False,
            "applicable": False,
            "note": "Windows-only COM dependency (not required on Linux).",
        }
    try:
        importlib.import_module("win32com.client")
        return {"available": True, "applicable": True}
    except Exception:
        return {
            "available": False,
            "applicable": True,
            "note": "Install `pywin32` on Windows to enable KOMPAS-3D COM automation.",
        }


def run_cad_doctor() -> dict[str, Any]:
    """Run comprehensive CAD environment diagnostics across Pint, KOMPAS-3D, and FreeCAD."""
    pint_info = _check_pint()
    lxml_info = _check_lxml()
    pywin32_info = _check_pywin32()
    kompas_diag = Kompas3DBridge().diagnostics()
    freecad_diag = FreeCADBridge().diagnostics()
    freecadcmd_path = _find_freecadcmd()

    recommendations: list[str] = []
    if sys.platform == "win32" and not pywin32_info["available"]:
        recommendations.append(
            "Install pywin32 (`pip install pywin32`) on Windows to connect to KOMPAS-3D COM API."
        )
    elif sys.platform == "win32" and not kompas_diag.get("available"):
        recommendations.append(
            "KOMPAS-3D COM server is not registered; install KOMPAS-3D or use FreeCAD/JSON bridges."
        )
    if not freecad_diag.get("native_freecad_available") and not freecadcmd_path:
        recommendations.append(
            "FreeCAD headless .FCStd archive engine is ready out of the box; install FreeCAD "
            "if you also need automatic 3D BREP recomputation via `freecadcmd`."
        )

    ready = bool(pint_info.get("ok") and lxml_info.get("available") and freecad_diag.get("archive_engine_available"))
    return {
        "status": "ready" if ready else "degraded",
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "sys_platform": sys.platform,
            "python_version": platform.python_version(),
        },
        "pint": pint_info,
        "lxml": lxml_info,
        "pywin32": pywin32_info,
        "kompas3d": kompas_diag,
        "freecad": {
            **freecad_diag,
            "freecadcmd_path": freecadcmd_path,
            "freecadcmd_available": freecadcmd_path is not None,
        },
        "recommendations": recommendations,
    }


def format_cad_doctor_text(report: dict[str, Any]) -> str:
    """Format `run_cad_doctor()` report as a clean human-readable CLI diagnostic summary."""
    plat = report["platform"]
    pint_i = report["pint"]
    lxml_i = report["lxml"]
    pywin_i = report["pywin32"]
    kompas_i = report["kompas3d"]
    fc_i = report["freecad"]

    def _badge(flag: bool) -> str:
        return "OK" if flag else "MISSING"

    lines = [
        f"OpenMath CAD Doctor [{report['status'].upper()}]",
        f"Platform : {plat['system']} {plat['release']} ({plat['machine']}), Python {plat['python_version']}",
        f"Pint     : {_badge(bool(pint_i.get('ok')))} (v{pint_i.get('version', '?')})",
        f"lxml     : {_badge(bool(lxml_i.get('available')))} (v{lxml_i.get('version', '?')})",
        f"Headless .FCStd : {_badge(bool(fc_i.get('archive_engine_available')))} (Spreadsheet, VarSet, Sketcher, PartDesign)",
        f"FreeCAD Python  : {_badge(bool(fc_i.get('native_freecad_available')))}",
        f"FreeCADCmd CLI  : {_badge(bool(fc_i.get('freecadcmd_available')))} ({fc_i.get('freecadcmd_path') or 'not in PATH'})",
        f"pywin32 COM     : {_badge(bool(pywin_i.get('available')))} ({pywin_i.get('note', 'ready')})",
        f"KOMPAS-3D COM   : {_badge(bool(kompas_i.get('available')))} (API7={kompas_i.get('kompas_api7_registered')}, API5={kompas_i.get('kompas_api5_registered')})",
    ]
    if report.get("recommendations"):
        lines.append("Hints:")
        for rec in report["recommendations"]:
            lines.append(f"  - {rec}")
    return "\n".join(lines)

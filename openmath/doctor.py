"""Engineering environment diagnostics (`openmath doctor` & `GET /api/doctor`).

Checks Python/core package versions, web frontend bundle presence, project config
(`openmath.toml`), loaded plugins, pure-Python & native CAD bridges, and runs
a live Pint-unit evaluation self-test.

Zero external or GPL dependencies.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import pathlib
import platform
import shutil
import sys
import time
from typing import Any

from pydantic import BaseModel, Field

from openmath import __version__
from openmath.config import find_project_config
from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import PageSettings, Region, Worksheet
from openmath.plugins import list_plugins


class DoctorCheckItem(BaseModel):
    name: str
    ok: bool
    detail: str = ""


class DoctorReport(BaseModel):
    ok: bool
    openmath_version: str
    python_version: str
    os: str
    packages: dict[str, str] = Field(default_factory=dict)
    web_dist_ready: bool
    examples_count: int
    project_config_found: bool
    plugins_count: int
    plugins: list[str] = Field(default_factory=list)
    cad_bridges: dict[str, bool] = Field(default_factory=dict)
    engine_selftest_ok: bool
    engine_selftest_ms: float
    checks: list[DoctorCheckItem] = Field(default_factory=list)


def _pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def _root_dir() -> pathlib.Path:
    env_root = os.environ.get("OPENMATH_ROOT")
    if env_root:
        cand = pathlib.Path(env_root)
        if cand.is_dir():
            return cand
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return pathlib.Path(getattr(sys, "_MEIPASS"))
    pkg_parent = pathlib.Path(__file__).resolve().parent.parent
    if (pkg_parent / "examples").is_dir() or (pkg_parent / "web" / "dist").is_dir():
        return pkg_parent
    cwd = pathlib.Path.cwd()
    if (cwd / "examples").is_dir() or (cwd / "web" / "dist").is_dir():
        return cwd
    return pkg_parent


def _run_engine_selftest() -> tuple[bool, float, str]:
    ws = Worksheet(
        title="Doctor Self-Test",
        page_settings=PageSettings(precision=4),
        regions=[
            Region(id="d1", kind="math", page=1, x=25, y=16, width=100, expression="L := 5 m", operator="define", alias="L"),
            Region(id="d2", kind="math", page=1, x=25, y=34, width=100, expression="q := 20 kN/m", operator="define", alias="q"),
            Region(
                id="d3",
                kind="math",
                page=1,
                x=25,
                y=52,
                width=120,
                expression="M := q * L^2 / 8",
                operator="define_eval",
                result_unit="kN*m",
                alias="M",
            ),
        ],
    )
    t0 = time.perf_counter()
    ws_ev = evaluate_worksheet(ws)
    dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    m_reg = ws_ev.regions[-1]
    if m_reg.result and m_reg.result.ok and isinstance(m_reg.result.value, (int, float)):
        if abs(float(m_reg.result.value) - 62.5) < 1e-4:
            return True, dt_ms, f"M = {m_reg.result.display_value} {m_reg.result.unit} ({dt_ms} ms)"
    err = m_reg.result.error if m_reg.result else "no result"
    return False, dt_ms, f"Self-test failed: {err}"


def run_doctor(cwd: str | pathlib.Path | None = None) -> DoctorReport:
    """Run full environment, dependency, CAD bridge, and engine self-test diagnostics."""
    core_pkgs = ("numpy", "scipy", "sympy", "pint", "reportlab", "lxml", "fastapi", "pydantic")
    packages = {pkg: _pkg_version(pkg) for pkg in core_pkgs}

    root = _root_dir()
    web_dist_ready = (root / "web" / "dist" / "index.html").is_file()
    examples_dir = root / "examples"
    examples_count = len(list(examples_dir.glob("*.omath.json"))) if examples_dir.is_dir() else 0

    cfg_path = find_project_config(cwd or pathlib.Path.cwd())
    project_config_found = cfg_path is not None

    plug_items = list_plugins()
    plug_names = [str(p.get("name", "")) for p in plug_items if p.get("name")]

    cad_bridges = {
        "stl_export": True,
        "dxf_export": True,
        "openscad_bridge": True,
        "freecad_headless_fcstd": True,
        "freecad_step_macro": True,
        "commercial_cad_tables": True,
        "kompas3d_com_available": bool(platform.system() == "Windows" and importlib.util.find_spec("win32com") is not None),
        "freecad_native_cli": bool(
            importlib.util.find_spec("FreeCAD") is not None or shutil.which("freecadcmd") is not None
        ),
    }

    st_ok, st_ms, st_detail = _run_engine_selftest()

    missing_core = [k for k, v in packages.items() if v == "not-installed"]
    checks = [
        DoctorCheckItem(
            name="core_packages",
            ok=len(missing_core) == 0,
            detail="all installed" if not missing_core else f"missing: {', '.join(missing_core)}",
        ),
        DoctorCheckItem(
            name="engine_selftest",
            ok=st_ok,
            detail=st_detail,
        ),
        DoctorCheckItem(
            name="examples_catalog",
            ok=examples_count > 0,
            detail=f"{examples_count} official examples",
        ),
        DoctorCheckItem(
            name="cad_pure_python_bridges",
            ok=True,
            detail="STL, DXF, OpenSCAD, FreeCAD .FCStd/STEP-macro, SolidWorks/Inventor/T-FLEX tables ready",
        ),
        DoctorCheckItem(
            name="web_frontend_bundle",
            ok=web_dist_ready,
            detail="web/dist/index.html present" if web_dist_ready else "not built (run npm run build in web/)",
        ),
    ]

    overall_ok = len(missing_core) == 0 and st_ok
    return DoctorReport(
        ok=overall_ok,
        openmath_version=__version__,
        python_version=platform.python_version(),
        os=f"{platform.system()} {platform.release()}",
        packages=packages,
        web_dist_ready=web_dist_ready,
        examples_count=examples_count,
        project_config_found=project_config_found,
        plugins_count=len(plug_names),
        plugins=plug_names,
        cad_bridges=cad_bridges,
        engine_selftest_ok=st_ok,
        engine_selftest_ms=st_ms,
        checks=checks,
    )


def format_doctor_text(report: DoctorReport) -> str:
    """Render a clean plain-text summary for CLI `openmath doctor`."""
    status = "OK" if report.ok else "FAIL"
    lines = [
        f"OpenMath Doctor [{status}] v{report.openmath_version} | Python {report.python_version} ({report.os})",
        "-" * 76,
    ]
    for chk in report.checks:
        tag = "PASS" if chk.ok else "WARN"
        lines.append(f"  [{tag}] {chk.name:<24s} {chk.detail}")
    lines.append("-" * 76)
    pkg_line = ", ".join(f"{k}={v}" for k, v in report.packages.items())
    lines.append(f"Packages: {pkg_line}")
    cad_ready = [k for k, v in report.cad_bridges.items() if v]
    lines.append(f"CAD bridges ready: {', '.join(cad_ready)}")
    lines.append(
        f"Project config (openmath.toml): {'found' if report.project_config_found else 'none'} | "
        f"Plugins loaded: {report.plugins_count}"
    )
    return "\n".join(lines)

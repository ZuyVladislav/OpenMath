"""Wave W35 tests: Official Newmark seismic MDOF example (`examples/newmark_seismic_mdof_response.omath.json`),
3D stress tensor principal stresses (`principal_stresses_3d`), 2D Mohr's circle (`mohr_circle_2d`),
arbitrary polygon section properties (`polygon_section_props`), spline arc length (`spline_arc_length`),
and 2D convex hull area (`convex_hull_area`).
"""

from __future__ import annotations

import math
import pathlib

import numpy as np
import pytest

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.geometry_tensors import (
    convex_hull_area,
    mohr_circle_2d,
    polygon_section_props,
    principal_stresses_3d,
    spline_arc_length,
)
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_newmark_seismic_mdof_example_audit_checks_and_exports(tmp_path: pathlib.Path) -> None:
    """Official 3-story seismic Newmark example: 0E/0W lint, 2/2 checks PASS, Grade A 100/100, PDF & DOCX."""
    ex_path = EXAMPLES_DIR / "newmark_seismic_mdof_response.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        if r.kind in ("math", "plot", "program"):
            assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    plot_r = next(r for r in ev.regions if r.id == "r_plot_u")
    assert plot_r.result is not None and (plot_r.result.plot_svg or "").startswith("<svg")

    checks_rep = extract_design_checks(ev)
    assert checks_rep.total_checks >= 2
    assert checks_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A", f"Expected Grade A, got {audit_rep.grade} ({audit_rep.score}): {audit_rep.findings}"
    assert audit_rep.score == 100

    pdf_path = tmp_path / "newmark_seismic.pdf"
    docx_path = tmp_path / "newmark_seismic.docx"
    export_pdf(ev, pdf_path)
    export_docx(ev, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 5000
    assert docx_path.is_file() and docx_path.stat().st_size > 5000


def test_principal_stresses_3d_and_mohr_circle_2d() -> None:
    """Verify 3D stress tensor eigenvalues, invariants, von Mises, Tresca, triaxiality, and 2D Mohr circle."""
    ureg = get_ureg()

    # Known 3D stress state: pure shear tau=50 MPa in x-y plane + hydrostatic 100 MPa
    # Eigenvalues: 150, 100, 50 MPa; I1 = 300 MPa; J2 = 2500 MPa^2; vm = sqrt(7500) = 86.6025 MPa;
    # tresca = 100 MPa; tau_max = 50 MPa; triaxiality = 100 / 86.6025 = 1.1547
    res = principal_stresses_3d(
        100 * ureg.MPa, 100 * ureg.MPa, 100 * ureg.MPa, 50 * ureg.MPa, 0 * ureg.MPa, 0 * ureg.MPa
    )
    assert res["kind"] == "principal_stresses_3d"
    assert res["sigma1"].to("MPa").magnitude == pytest.approx(150.0, rel=1e-9)
    assert res["sigma2"].to("MPa").magnitude == pytest.approx(100.0, rel=1e-9)
    assert res["sigma3"].to("MPa").magnitude == pytest.approx(50.0, rel=1e-9)
    assert res["I1"].to("MPa").magnitude == pytest.approx(300.0, rel=1e-9)
    assert res["J2"].to("MPa**2").magnitude == pytest.approx(2500.0, rel=1e-9)
    assert res["von_mises"].to("MPa").magnitude == pytest.approx(50.0 * math.sqrt(3.0), rel=1e-9)
    assert res["tresca"].to("MPa").magnitude == pytest.approx(100.0, rel=1e-9)
    assert res["tau_max"].to("MPa").magnitude == pytest.approx(50.0, rel=1e-9)
    assert res["triaxiality"] == pytest.approx(100.0 / (50.0 * math.sqrt(3.0)), rel=1e-9)

    # 2D Mohr's circle: sxx = 120 MPa, syy = 40 MPa, txy = 30 MPa
    # center = 80, half_diff = 40, radius = hypot(40, 30) = 50 => s1 = 130, s2 = 30, theta_p = 0.5*atan2(60, 80) = 18.4349 deg
    mc = mohr_circle_2d(120 * ureg.MPa, 40 * ureg.MPa, 30 * ureg.MPa)
    assert mc["kind"] == "mohr_circle_2d"
    assert mc["center"].to("MPa").magnitude == pytest.approx(80.0, rel=1e-9)
    assert mc["radius"].to("MPa").magnitude == pytest.approx(50.0, rel=1e-9)
    assert mc["sigma1"].to("MPa").magnitude == pytest.approx(130.0, rel=1e-9)
    assert mc["sigma2"].to("MPa").magnitude == pytest.approx(30.0, rel=1e-9)
    assert mc["theta_p"].to("deg").magnitude == pytest.approx(0.5 * math.degrees(math.atan2(60.0, 80.0)), rel=1e-9)


def test_polygon_section_props_rectangle_and_channel_exact_within_0_01_pct() -> None:
    """Verify Green's theorem polygon section properties on a shifted rectangle and C-channel (< 0.01%)."""
    ureg = get_ureg()

    # 1) Shifted rectangle b=100 mm, h=200 mm at x in [50, 150], y in [20, 220] (CW order to test auto-orientation)
    b, h = 100.0, 200.0
    rect_cw = np.array([[50.0, 20.0], [50.0, 220.0], [150.0, 220.0], [150.0, 20.0]]) * ureg.mm
    rp = polygon_section_props(rect_cw)
    assert rp["kind"] == "polygon_section_props"
    assert rp["area"].to("mm**2").magnitude == pytest.approx(b * h, rel=1e-6)
    assert rp["xc"].to("mm").magnitude == pytest.approx(100.0, rel=1e-6)
    assert rp["yc"].to("mm").magnitude == pytest.approx(120.0, rel=1e-6)
    assert rp["Ix"].to("mm**4").magnitude == pytest.approx(b * h ** 3 / 12.0, rel=1e-6)
    assert rp["Iy"].to("mm**4").magnitude == pytest.approx(h * b ** 3 / 12.0, rel=1e-6)
    assert abs(rp["Ixy"].to("mm**4").magnitude) < 1e-6
    assert rp["Wx"].to("mm**3").magnitude == pytest.approx(b * h ** 2 / 6.0, rel=1e-6)
    assert rp["Wy"].to("mm**3").magnitude == pytest.approx(h * b ** 2 / 6.0, rel=1e-6)

    # 2) Symmetric C-channel: outer width B=80, height H=160, web tw=10, flange tf=12 (mm)
    # Exact decomposition: outer rect (80x160) minus inner cutout (70x136) centered at x = 10 + 35 = 45, y = 80
    B, H, tw, tf = 80.0, 160.0, 10.0, 12.0
    ch_verts = [
        [0.0, 0.0],
        [B, 0.0],
        [B, tf],
        [tw, tf],
        [tw, H - tf],
        [B, H - tf],
        [B, H],
        [0.0, H],
    ]
    cp = polygon_section_props(ch_verts)
    A_out = B * H
    A_in = (B - tw) * (H - 2.0 * tf)
    A_exact = A_out - A_in
    xc_exact = (A_out * (B / 2.0) - A_in * (tw + (B - tw) / 2.0)) / A_exact
    Ix_exact = (B * H ** 3 - (B - tw) * (H - 2.0 * tf) ** 3) / 12.0
    Iy_out = H * B ** 3 / 12.0 + A_out * (B / 2.0 - xc_exact) ** 2
    Iy_in = (H - 2.0 * tf) * (B - tw) ** 3 / 12.0 + A_in * (tw + (B - tw) / 2.0 - xc_exact) ** 2
    Iy_exact = Iy_out - Iy_in

    assert cp["area"] == pytest.approx(A_exact, rel=1e-6)
    assert cp["xc"] == pytest.approx(xc_exact, rel=1e-6)
    assert cp["yc"] == pytest.approx(H / 2.0, rel=1e-6)
    assert cp["Ix"] == pytest.approx(Ix_exact, rel=1e-6)
    assert cp["Iy"] == pytest.approx(Iy_exact, rel=1e-6)
    assert abs(cp["Ixy"]) < 1e-6


def test_spline_arc_length_convex_hull_and_worksheet_integration() -> None:
    """Verify parametric spline arc length on a semicircle, convex hull area, and worksheet calls."""
    ureg = get_ureg()

    # Semicircle of radius R = 10 m -> exact arc length = pi * R
    R = 10.0
    th = np.linspace(0.0, math.pi, 25)
    vx = (R * np.cos(th)) * ureg.m
    vy = (R * np.sin(th)) * ureg.m
    arc = spline_arc_length(vx, vy)
    assert arc.to("m").magnitude == pytest.approx(math.pi * R, rel=1e-4)

    # Convex hull of a 10x6 mm rectangle plus interior points -> area = 60 mm^2
    pts = np.array([[0, 0], [10, 0], [10, 6], [0, 6], [3, 2], [7, 4], [5, 3]]) * ureg.mm
    area = convex_hull_area(pts)
    assert area.to("mm**2").magnitude == pytest.approx(60.0, rel=1e-9)

    # Worksheet evaluation check
    ws = Worksheet(
        title="W35 Geometry and Stress Tensors",
        regions=[
            Region(id="r1", kind="math", y=15, expression="st := principal_stresses_3d(120 MPa, 40 MPa, 0 MPa, 30 MPa, 0 MPa, 0 MPa)", operator="define"),
            Region(id="r2", kind="math", y=30, expression="mc := mohr_circle_2d(120 MPa, 40 MPa, 30 MPa)", operator="define"),
            Region(id="r3", kind="math", y=45, expression="sec := polygon_section_props([[0, 0], [100, 0], [100, 200], [0, 200]])", operator="define"),
            Region(id="r4", kind="math", y=60, expression="L_arc := spline_arc_length([0, 3, 6], [0, 4, 8])", operator="define_eval"),
            Region(id="r5", kind="math", y=75, expression="A_hull := convex_hull_area([[0, 0], [4, 0], [4, 3], [0, 3], [2, 1]])", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"
    assert float(next(r for r in ev.regions if r.id == "r4").result.value) == pytest.approx(10.0, rel=1e-4)
    assert float(next(r for r in ev.regions if r.id == "r5").result.value) == pytest.approx(12.0, rel=1e-6)

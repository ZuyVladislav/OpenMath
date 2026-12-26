"""Wave W30 tests: Isometric 3D Space Truss plot (`plot_type="truss3d"`),
official 3D tripod tower example (`examples/fem_truss_3d_tripod_tower.omath.json`),
and BVP / nonlinear systems / matrix sqrt & log / Lyapunov equation solvers.
"""

from __future__ import annotations

import math
import pathlib

import numpy as np
import pytest
from scipy import linalg as sp_linalg

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.bvp_and_nonlinear import make_bvp_and_nonlinear_builtins
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.plotting import build_truss3d_svg
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Region, Worksheet
from openmath.units import get_ureg

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_build_truss3d_svg_and_worksheet_plot_region() -> None:
    """Verify isometric 3D truss SVG output, painter's sorting, axes triad, legend, and fallback."""
    ws = Worksheet(
        title="3D Truss Plot Check",
        regions=[
            Region(
                id="r1",
                kind="math",
                y=15,
                expression="nodes := [[0, 0, 0], [2, 0, 0], [1, 1.732, 0], [1, 0.577, 2.2]]",
                operator="define",
            ),
            Region(id="r2", kind="math", y=30, expression="mems := [[0, 3], [1, 3], [2, 3]]", operator="define"),
            Region(id="r3", kind="math", y=45, expression="sup := [[0, 1, 1, 1], [1, 1, 1, 1], [2, 1, 1, 1]]", operator="define"),
            Region(id="r4", kind="math", y=60, expression="lds := [[3, 12 kN, 4 kN, -30 kN]]", operator="define"),
            Region(
                id="r5",
                kind="math",
                y=75,
                expression="res := fem_truss_3d(nodes, mems, 210 GPa, 10 cm^2, sup, lds)",
                operator="define",
            ),
            Region(
                id="r_plot",
                kind="plot",
                y=100,
                height=110,
                plot_type="truss3d",
                plot_title="Изометрия 3D фермы",
                plot_exprs=["res"],
                azimuth=38.0,
                elevation=24.0,
            ),
            Region(
                id="r_plot_fallback",
                kind="plot",
                y=220,
                height=90,
                plot_type="truss3d",
                plot_title="Демо-тренога",
                plot_exprs=["missing_var"],
            ),
        ],
    )
    out = evaluate_worksheet(ws)
    plot_r = next(r for r in out.regions if r.id == "r_plot")
    assert plot_r.result is not None and plot_r.result.ok is True
    svg = plot_r.result.plot_svg or ""
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert 'data-truss3d-axes="1"' in svg
    assert 'data-truss3d-orig="0"' in svg
    assert 'data-truss3d-mem="0"' in svg
    assert 'data-truss3d-node="3"' in svg
    assert "N [kN]" in svg
    assert "max |u|" in svg
    assert "max |σ|" in svg

    grid = plot_r.result.plot_grid
    assert grid is not None
    assert grid["type"] == "truss3d"
    assert grid["n_nodes"] == 4
    assert grid["n_members"] == 3
    assert grid["u_max_mm"] > 0.0
    assert grid["sigma_max_mpa"] > 0.0
    assert grid["scale"] > 0.0

    # Fallback demo tripod still renders cleanly when plot_exprs misses
    fb_r = next(r for r in out.regions if r.id == "r_plot_fallback")
    assert fb_r.result is not None and fb_r.result.ok is True
    assert 'data-truss3d-mem="0"' in (fb_r.result.plot_svg or "")

    # Direct SVG builder smoke check
    direct_svg = build_truss3d_svg(
        [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0.3, 0.3, 1.5]],
        [[0, 3], [1, 3], [2, 3]],
        [0, 0, 0, 0.5],
        [0, 0, 0, -0.2],
        [0, 0, 0, -1.0],
        [-20.0, 10.0, -15.0],
        scale=100.0,
        u_max_mm=1.14,
        sigma_max_mpa=20.0,
        title="Direct 3D Truss",
    )
    assert 'data-truss3d-axes="1"' in direct_svg
    assert out.model_dump_json()


def test_fem_truss_3d_tripod_tower_example_quality_and_exports(tmp_path: pathlib.Path) -> None:
    """Official 3D tripod tower example: 0E/0W lint, 100% checks PASS, Grade A 100/100, PDF & DOCX."""
    ex_path = EXAMPLES_DIR / "fem_truss_3d_tripod_tower.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    plot_r = next(r for r in ev.regions if r.id == "r_truss3d_plot")
    assert plot_r.result is not None
    assert plot_r.result.plot_grid is not None
    assert plot_r.result.plot_grid["type"] == "truss3d"
    assert plot_r.result.plot_grid["n_nodes"] == 7
    assert plot_r.result.plot_grid["n_members"] == 12
    assert 'data-truss3d-mem="11"' in (plot_r.result.plot_svg or "")

    checks_rep = extract_design_checks(ev)
    assert checks_rep.total_checks >= 2
    assert checks_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A", f"Expected Grade A, got {audit_rep.grade} ({audit_rep.score}): {audit_rep.findings}"
    assert audit_rep.score == 100

    pdf_path = tmp_path / "truss3d_tower.pdf"
    docx_path = tmp_path / "truss3d_tower.docx"
    export_pdf(ev, pdf_path)
    export_docx(ev, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 5000
    assert docx_path.is_file() and docx_path.stat().st_size > 5000


def test_bvp_solve_2nd_analytical_and_worksheet() -> None:
    """Verify bvp_solve_2nd against exact analytical solutions for 2-arg and 3-arg RHS."""
    bvp = make_bvp_and_nonlinear_builtins()["bvp_solve_2nd"]

    # 1) Harmonic oscillator: y'' = -y, y(0)=0, y(pi/2)=1 => y(x) = sin(x), y'(x) = cos(x)
    sol_sin = bvp(lambda x, y: -y, 0.0, math.pi / 2.0, 0.0, 1.0, 50)
    assert sol_sin.shape == (50, 3)
    x_grid = sol_sin[:, 0]
    assert np.max(np.abs(sol_sin[:, 1] - np.sin(x_grid))) < 1e-4
    assert np.max(np.abs(sol_sin[:, 2] - np.cos(x_grid))) < 1e-4

    # 2) Critically damped 3-arg BVP: y'' = -2*y' - y, y(0)=0, y(1)=exp(-1) => y(x) = x * exp(-x)
    sol_damp = bvp(lambda x, y, dy: -2.0 * dy - y, 0.0, 1.0, 0.0, math.exp(-1.0), 41)
    assert sol_damp.shape == (41, 3)
    xg2 = sol_damp[:, 0]
    y_exact = xg2 * np.exp(-xg2)
    dy_exact = (1.0 - xg2) * np.exp(-xg2)
    assert np.max(np.abs(sol_damp[:, 1] - y_exact)) < 1e-4
    assert np.max(np.abs(sol_damp[:, 2] - dy_exact)) < 1e-4

    # 3) Worksheet evaluation: simply supported beam deflection y'' = -1, y(0)=0, y(1)=0 => y(0.5) = 0.125
    ws = Worksheet(
        title="BVP Beam",
        regions=[
            Region(id="r1", kind="math", y=15, expression="f_rhs(x, y, dy) := -1", operator="define"),
            Region(id="r2", kind="math", y=30, expression="sol := bvp_solve_2nd(f_rhs, 0, 1, 0, 0, 21)", operator="define"),
            Region(id="r3", kind="math", y=45, expression="y_mid := sol[10, 1]", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    r3 = next(r for r in ev.regions if r.id == "r3")
    assert r3.result is not None and r3.result.ok is True
    assert float(r3.result.value) == pytest.approx(0.125, rel=1e-4)


def test_nonlinear_system_solve_and_worksheet() -> None:
    """Verify nonlinear_system_solve on circle-parabola intersection (list of fns + vector fn + worksheet)."""
    fns = make_bvp_and_nonlinear_builtins()
    nls = fns["nonlinear_system_solve"]
    nls_x = fns["nls_x"]

    # x^2 + y^2 - 4 = 0,  y - x^2 + 1 = 0 => x^2 = (1 + sqrt(13))/2
    u_exact = 0.5 * (1.0 + math.sqrt(13.0))
    x_exact = math.sqrt(u_exact)
    y_exact = u_exact - 1.0

    res = nls([lambda x, y: x * x + y * y - 4.0, lambda x, y: y - x * x + 1.0], [1.5, 1.0])
    assert res["kind"] == "nonlinear_system_result"
    assert res["success"] is True
    assert res["residual_norm"] < 1e-9
    xv = nls_x(res)
    assert xv[0] == pytest.approx(x_exact, rel=1e-8)
    assert xv[1] == pytest.approx(y_exact, rel=1e-8)

    # Single vector callable F(v)
    res_vec = nls(lambda v: [v[0] ** 2 + v[1] ** 2 - 4.0, v[1] - v[0] ** 2 + 1.0], [1.2, 1.2])
    assert res_vec["success"] is True
    assert res_vec["residual_norm"] < 1e-9
    assert res_vec["x"][0] == pytest.approx(x_exact, rel=1e-8)

    # Through OpenMath worksheet evaluator
    ws = Worksheet(
        title="Nonlinear System",
        regions=[
            Region(id="r1", kind="math", y=15, expression="g1(x, y) := x^2 + y^2 - 4", operator="define"),
            Region(id="r2", kind="math", y=30, expression="g2(x, y) := y - x^2 + 1", operator="define"),
            Region(id="r3", kind="math", y=45, expression="nsol := nonlinear_system_solve([g1, g2], [1.5, 1.0])", operator="define"),
            Region(id="r4", kind="math", y=60, expression="x_root := nls_x(nsol)[0]", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    r4 = next(r for r in ev.regions if r.id == "r4")
    assert r4.result is not None and r4.result.ok is True
    assert float(r4.result.value) == pytest.approx(x_exact, rel=1e-7)


def test_matrix_sqrt_log_and_lyapunov_solve() -> None:
    """Verify matrix_sqrt (incl. Pint), matrix_log, and continuous Lyapunov equation A*X + X*A^T = Q."""
    ureg = get_ureg()
    fns = make_bvp_and_nonlinear_builtins()
    m_sqrt = fns["matrix_sqrt"]
    m_log = fns["matrix_log"]
    lyap = fns["lyapunov_solve"]

    M = np.array([[4.0, 1.0], [1.0, 3.0]])
    S = m_sqrt(M)
    assert np.isrealobj(S)
    assert np.max(np.abs(S @ S - M)) < 1e-10

    # Pint unit preservation on matrix_sqrt
    S_u = m_sqrt(M * (ureg.m ** 2))
    assert str(S_u.units) == "meter"
    assert np.max(np.abs(S_u.magnitude @ S_u.magnitude - M)) < 1e-10

    # Matrix logarithm inverse of expm
    L0 = np.array([[0.3, -0.4], [0.4, 0.2]])
    E0 = sp_linalg.expm(L0)
    L_rec = m_log(E0)
    assert np.isrealobj(L_rec)
    assert np.max(np.abs(L_rec - L0)) < 1e-10

    # Continuous Lyapunov equation A X + X A^T = Q for Hurwitz A
    A = np.array([[-2.0, 1.0], [0.0, -3.0]])
    Q = -np.eye(2)
    X = lyap(A, Q)
    assert np.isrealobj(X)
    assert np.max(np.abs(A @ X + X @ A.T - Q)) < 1e-10
    eigvals = np.linalg.eigvalsh(0.5 * (X + X.T))
    assert np.all(eigvals > 0.0)

    # Worksheet integration check
    ws = Worksheet(
        title="Matrix Functions and Lyapunov",
        regions=[
            Region(id="r1", kind="math", y=15, expression="A := [[-2, 1], [0, -3]]", operator="define"),
            Region(id="r2", kind="math", y=30, expression="Q := [[-1, 0], [0, -1]]", operator="define"),
            Region(id="r3", kind="math", y=45, expression="X := lyapunov_solve(A, Q)", operator="define"),
            Region(id="r4", kind="math", y=60, expression="M := [[4, 1], [1, 3]]", operator="define"),
            Region(id="r5", kind="math", y=75, expression="S := matrix_sqrt(M)", operator="define"),
            Region(id="r6", kind="math", y=90, expression="L := matrix_log(M)", operator="define"),
            Region(id="r7", kind="math", y=105, expression="x00 := X[0, 0]", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    r7 = next(r for r in ev.regions if r.id == "r7")
    assert r7.result is not None and r7.result.ok is True
    assert float(r7.result.value) == pytest.approx(float(X[0, 0]), rel=1e-5)

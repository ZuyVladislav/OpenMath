"""Wave W25 regression tests: 2D FEM mesh2d SVG visualization, official cantilever plate
example, and Pareto-310 engine pack 2 improvements (Pint eigenvals, column-vector linterp,
local program array shadowing, and relative-tolerance Solve Block convergence).
"""

from __future__ import annotations

import pathlib

import numpy as np
import pytest

from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.models import Region, Worksheet

EXAMPLES_DIR = pathlib.Path(__file__).resolve().parent.parent / "examples"


def test_mesh2d_plot_renders_deformed_cst_svg_and_colorbar() -> None:
    ws = Worksheet(
        title="2D FEM mesh2d SVG test",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="mesh := fem_rect_mesh(300 mm, 60 mm, 6, 3)", operator="define"),
            Region(id="r2", kind="math", x=10, y=25, expression="nodes := fem_mesh_nodes(mesh)", operator="define"),
            Region(id="r3", kind="math", x=10, y=40, expression="elems := fem_mesh_elements(mesh)", operator="define"),
            Region(
                id="r4",
                kind="math",
                x=10,
                y=55,
                expression='res := fem_plane_stress(nodes, elems, 210 GPa, 0.3, 10 mm, [["left", "fixed"]], [["right", 0, -4 kN]])',
                operator="define",
            ),
            Region(
                id="r5",
                kind="plot",
                x=10,
                y=80,
                width=170,
                height=105,
                plot_type="mesh2d",
                plot_title="Von Mises Stress Field",
                plot_exprs=["res"],
            ),
        ],
    )
    out = evaluate_worksheet(ws)
    plot_reg = next(r for r in out.regions if r.id == "r5")
    assert plot_reg.result is not None
    assert plot_reg.result.ok, plot_reg.result.error
    svg = plot_reg.result.plot_svg or ""
    assert "<svg " in svg
    assert "data-mesh2d-elem=" in svg
    assert svg.count("data-mesh2d-elem=") == 36  # 2 * 6 * 3 CST triangles
    assert "MPa" in svg
    assert plot_reg.result.plot_grid is not None
    assert plot_reg.result.plot_grid.get("type") == "mesh2d"
    assert plot_reg.result.plot_grid.get("n_elems") == 36
    assert plot_reg.result.plot_grid.get("vm_max_mpa", 0.0) > 50.0
    # Must serialize cleanly to JSON
    dumped = out.model_dump_json()
    assert '"mesh2d"' in dumped


def test_official_fem_plate_2d_von_mises_example_lint_checks_and_exports(tmp_path: pathlib.Path) -> None:
    ex_path = EXAMPLES_DIR / "fem_plate_2d_von_mises.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    out = evaluate_worksheet(ws)
    for r in out.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok, f"Region {r.id} failed: {r.result}"

    checks_rep = extract_design_checks(out)
    assert checks_rep.total_checks >= 2
    assert checks_rep.failed == 0

    plot_reg = next(r for r in out.regions if r.kind == "plot")
    assert plot_reg.plot_type == "mesh2d"
    assert plot_reg.result is not None and "data-mesh2d-elem=" in (plot_reg.result.plot_svg or "")

    # Verify PDF and DOCX exports handle mesh2d plot cleanly
    pdf_path = tmp_path / "fem_plate_2d.pdf"
    docx_path = tmp_path / "fem_plate_2d.docx"
    export_pdf(out, pdf_path)
    export_docx(out, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 2000
    assert docx_path.is_file() and docx_path.stat().st_size > 2000


def test_pareto_pack2_eigenvals_units_linterp_column_and_program_local_shadow() -> None:
    ws = Worksheet(
        title="Pareto Pack 2 regression",
        regions=[
            # 1. eigenvals preserves Pint matrix units
            Region(id="r1", kind="math", x=10, y=10, expression="K_m := [[4, 0], [0, 9]] * s^2", operator="define"),
            Region(id="r2", kind="math", x=10, y=25, expression="lam := eigenvals(K_m)", operator="define"),
            Region(id="r3", kind="math", x=10, y=40, expression="w0 := sqrt(1 / lam[0])", operator="define_eval", result_unit="1/s"),
            # 2. linterp accepts 2D column vectors (N, 1) with Pint units
            Region(id="r4", kind="math", x=10, y=55, expression="xv := [[0], [10], [20]] * m", operator="define"),
            Region(id="r5", kind="math", x=10, y=70, expression="yv := [[1.0], [1.5], [2.5]]", operator="define"),
            Region(id="r6", kind="math", x=10, y=85, expression="yi := linterp(xv, yv, 15 * m)", operator="define_eval"),
            # 3. Local array E[i] <- 1 in a program does not inherit outer scalar Quantity E
            Region(id="r7", kind="math", x=10, y=100, expression="E := 30000 MPa", operator="define"),
            Region(
                id="r8",
                kind="program",
                x=10,
                y=115,
                program_target="arr_one",
                operator="define",
                program_code="for i in mrange(0, 2)\n    E[i] ← 1\nE",
            ),
            Region(id="r9", kind="math", x=10, y=145, expression="s_arr := sum_vec(arr_one)", operator="define_eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    by_id = {r.id: r for r in out.regions}

    assert by_id["r3"].result is not None and by_id["r3"].result.ok, by_id["r3"].result
    assert float(by_id["r3"].result.value) == pytest.approx(1.0 / 3.0, rel=1e-4)

    assert by_id["r6"].result is not None and by_id["r6"].result.ok, by_id["r6"].result
    assert float(by_id["r6"].result.value) == pytest.approx(2.0, rel=1e-4)

    assert by_id["r9"].result is not None and by_id["r9"].result.ok, by_id["r9"].result
    assert float(by_id["r9"].result.value) == pytest.approx(3.0, rel=1e-4)


def test_pareto_pack2_large_scale_solve_block_relative_tolerance() -> None:
    # Engineering equilibrium with ~1e7 N forces where residual ~0.5 N is 5e-8 relative
    ws = Worksheet(
        title="Large scale solve block",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="N_target := 8.5 * 10^6", operator="define"),
            Region(id="r2", kind="math", x=10, y=25, expression="K_ax := 4.25 * 10^9", operator="define"),
            Region(
                id="r3",
                kind="solve",
                x=10,
                y=45,
                solve_mode="find",
                guesses={"eps": "0.001"},
                constraints=["K_ax * eps + 1000 * eps^3 = N_target"],
                targets=["eps"],
            ),
            Region(id="r4", kind="math", x=10, y=90, expression="eps", operator="eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    r4 = next(r for r in out.regions if r.id == "r4")
    assert r4.result is not None and r4.result.ok, r4.result
    assert float(r4.result.value) == pytest.approx(2e-3, rel=1e-3)


def test_pareto_pack2_symbolic_functions_infinite_series_complex_polyroots_and_matcol() -> None:
    ws = Worksheet(
        title="Pareto Pack 2 symbolic and builtins",
        regions=[
            # 1. Symbolic function definition `f(x) := expr ->` becomes callable in env
            Region(id="r1", kind="math", x=10, y=10, expression="M_b(x) := integrate(10 * x, x) ->", operator="symbolic"),
            Region(id="r2", kind="math", x=10, y=25, expression="v_mb := M_b(4)", operator="define_eval"),
            # 2. Infinite symbolic summation and product (`inf` -> oo)
            Region(id="r3", kind="math", x=10, y=40, expression="summation(e^(-3 * k), k, 1, inf) ->", operator="symbolic"),
            Region(id="r4", kind="math", x=10, y=55, expression="mproduct(1 - 1 / (3 * k)^2, k, 1, inf) ->", operator="symbolic"),
            # 3. Complex polyroots, 3-arg expfit, rnd, Grubbs outlier matrix
            Region(id="r5", kind="math", x=10, y=70, expression="rts := polyroots([[4 + 3j], [2 + 3j], [1]])", operator="define"),
            Region(id="r6", kind="math", x=10, y=85, expression="n_rts := length(rts)", operator="define_eval"),
            Region(id="r7", kind="math", x=10, y=100, expression="ef := expfit([0, 1, 2, 3], [2.0, 5.4366, 14.7781, 40.1711], [2.0, 1.0, 0.0])", operator="define_eval"),
            Region(id="r8", kind="math", x=10, y=115, expression="u_rnd := rnd(5)", operator="define_eval"),
            Region(id="r9", kind="math", x=10, y=130, expression="g_out := Grubbs([12.1, 11.8, 12.4, 12.0, 11.9, 12.3, 12.2, 11.7, 12.5, 19.5], 0.95)", operator="define_eval"),
            # 4. Program matcol(M, i) <- col assignment
            Region(
                id="r10",
                kind="program",
                x=10,
                y=150,
                program_target="mat_built",
                operator="define",
                program_code="for i in mrange(0, 1)\n    matcol(M, i) ← matrix([[i + 1], [i + 10]])\nM",
            ),
            Region(id="r11", kind="math", x=10, y=185, expression="m_el := mat_built[1, 1]", operator="define_eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    by_id = {r.id: r for r in out.regions}

    assert by_id["r2"].result is not None and by_id["r2"].result.ok, by_id["r2"].result
    assert float(by_id["r2"].result.value) == pytest.approx(80.0, rel=1e-4)

    assert by_id["r3"].result is not None and by_id["r3"].result.ok, by_id["r3"].result
    assert float(by_id["r3"].result.value) == pytest.approx(1.0 / (np.exp(3.0) - 1.0), rel=1e-4)

    assert by_id["r4"].result is not None and by_id["r4"].result.ok, by_id["r4"].result
    assert float(by_id["r4"].result.value) == pytest.approx(3.0 * np.sqrt(3.0) / (2.0 * np.pi), rel=1e-4)

    assert by_id["r6"].result is not None and by_id["r6"].result.ok, by_id["r6"].result
    assert float(by_id["r6"].result.value) == pytest.approx(2.0)

    assert by_id["r7"].result is not None and by_id["r7"].result.ok, by_id["r7"].result
    assert float(by_id["r7"].result.value[0]) == pytest.approx(2.0, rel=1e-2)

    assert by_id["r8"].result is not None and by_id["r8"].result.ok, by_id["r8"].result
    assert 0.0 <= float(by_id["r8"].result.value) <= 5.0

    assert by_id["r9"].result is not None and by_id["r9"].result.ok, by_id["r9"].result
    assert float(by_id["r9"].result.value[0][0]) == pytest.approx(9.0)

    assert by_id["r11"].result is not None and by_id["r11"].result.ok, by_id["r11"].result
    assert float(by_id["r11"].result.value) == pytest.approx(11.0)


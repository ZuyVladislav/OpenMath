"""Wave W39 tests: Kirsch circular hole FEM mesh (`fem_plate_hole_mesh`),
40th official example (`fem_plate_hole_stress_concentration.omath.json`),
and synthetic regressions for MCDX-351 Pareto Pack 5.
"""

from __future__ import annotations

import base64
import pathlib

import numpy as np
import pint
from lxml import etree

from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.fem_plate_2d import make_fem_plate_2d_builtins
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.linter import lint_worksheet
from openmath.mcdx.namespaces import ML_NS
from openmath.mcdx.reader import _parse_inline_if, _parse_scriptable_control_rl
from openmath.models import Region, Worksheet
from openmath.units import get_ureg


ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES_DIR = ROOT / "examples"


def test_fem_plate_hole_mesh_kirsch_stress_concentration() -> None:
    """Quarter-symmetry graded CST mesh around a circular hole reproduces Kirsch K_t in [2.5, 3.2]."""
    ureg = get_ureg()
    b = make_fem_plate_2d_builtins(origin=0)

    W_half = 100.0 * ureg.mm
    H_half = 100.0 * ureg.mm
    R_hole = 15.0 * ureg.mm
    t_pl = 10.0 * ureg.mm
    sigma_nom = 80.0 * ureg.MPa
    F_half = (sigma_nom * H_half * t_pl).to("kN")

    mesh = b["fem_plate_hole_mesh"](W_half, H_half, R_hole, 10, 20)
    assert mesh["kind"] == "fem_plate_hole_mesh"
    nodes = b["fem_mesh_nodes"](mesh)
    elems = b["fem_mesh_elements"](mesh)
    assert nodes.shape == (231, 2)
    assert elems.shape == (400, 3)

    # All nodes must lie on or outside the circular hole boundary r >= R_hole
    radii = np.hypot(nodes[:, 0], nodes[:, 1])
    assert float(np.min(radii)) >= 0.015 - 1e-9
    # Symmetry edges x=0 and y=0 must both contain n_rad + 1 = 11 nodes
    assert int(np.sum(np.abs(nodes[:, 0]) < 1e-9)) == 11
    assert int(np.sum(np.abs(nodes[:, 1]) < 1e-9)) == 11

    res = b["fem_plane_stress"](
        nodes,
        elems,
        210.0 * ureg.GPa,
        0.30,
        t_pl,
        [["left", "roller_x"], ["bottom", "roller_y"]],
        [["right", F_half, 0.0 * ureg.kN]],
    )
    vm_max = float(b["fem_plate_max_vm"](res).to("MPa").magnitude)
    kt = vm_max / 80.0
    assert 2.5 <= kt <= 3.2, f"Expected Kirsch K_t in [2.5, 3.2], got {kt:.3f}"
    # Smooth gradient: minimum element von Mises well below maximum
    assert min(res["von_mises"]) < 0.5 * vm_max


def test_pareto5_inline_lowercase_elseif_and_scriptable_control_rl() -> None:
    """Verify lowercase <ml:elseif> in inline <ml:if> and ScriptableControl RL base64 decoding."""
    xml_if = f"""
    <ml:if xmlns:ml="{ML_NS}">
      <ml:test><ml:apply><ml:greaterThan/><ml:id>e</ml:id><ml:real>0</ml:real></ml:apply></ml:test>
      <ml:then><ml:program><ml:real>0</ml:real></ml:program></ml:then>
      <ml:elseif>
        <ml:test><ml:apply><ml:greaterThan/><ml:id>e</ml:id><ml:real>-0.002</ml:real></ml:apply></ml:test>
        <ml:then><ml:program><ml:real>-10</ml:real></ml:program></ml:then>
      </ml:elseif>
      <ml:else><ml:program><ml:real>-20</ml:real></ml:program></ml:else>
    </ml:if>
    """
    expr = _parse_inline_if(etree.fromstring(xml_if.encode("utf-8")))
    assert "if_cond(" in expr
    assert "-10" in expr and "-20" in expr

    # Verify evaluating the 3-branch piecewise function inside a worksheet
    ws = Worksheet(
        title="Pareto5 inline elseif",
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression=f"f(e) := {expr}", operator="define"),
            Region(id="r2", kind="math", page=1, x=10, y=25, expression="f(0.001)", operator="eval"),
            Region(id="r3", kind="math", page=1, x=10, y=40, expression="f(-0.001)", operator="eval"),
            Region(id="r4", kind="math", page=1, x=10, y=55, expression="f(-0.005)", operator="eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    assert [r.result.value for r in ev.regions[1:]] == [0.0, -10.0, -20.0]

    # Verify ScriptableControl RL S-expression decoding (matrix and scalar)
    sexpr_mat = "(op_matrix:0x00000003 (unboxed 2) (unboxed 1) (list (number 3:0x00000004) (number 0.13:0x00000005)))"
    b64_mat = base64.b64encode(sexpr_mat.encode("utf-8")).decode("ascii")
    assert _parse_scriptable_control_rl(b64_mat) == "matrix([[3], [0.13]])"

    sexpr_num = "(number -42.5:0x00000001)"
    b64_num = base64.b64encode(sexpr_num.encode("utf-8")).decode("ascii")
    assert _parse_scriptable_control_rl(b64_num) == "-42.5"


def test_pareto5_heterogeneous_augment_matmul_and_minmax_pint() -> None:
    """Verify mixed-unit augment(ones, X[m], Y[m]) * [e, kx[1/m], ky[1/m]] and vectorize(min/max)."""
    ws = Worksheet(
        title="Pareto5 heterogeneous augment matmul",
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="Xs := matrix([[0.2], [-0.2]]) * m", operator="define"),
            Region(id="r2", kind="math", page=1, x=10, y=25, expression="Ys := matrix([[0.3], [-0.3]]) * m", operator="define"),
            Region(id="r3", kind="math", page=1, x=10, y=40, expression="e_vec := augment(matrix([[1], [1]]), Xs, Ys) * matrix([[-0.0005], [0.001 / m], [0.002 / m]])", operator="define"),
            Region(id="r4", kind="math", page=1, x=10, y=55, expression="Es := 200 GPa", operator="define"),
            Region(id="r5", kind="math", page=1, x=10, y=70, expression="fyd := 400 MPa", operator="define"),
            Region(id="r6", kind="math", page=1, x=10, y=85, expression="sig_s(e) := min(fyd, max(-fyd, Es * e))", operator="define"),
            Region(id="r7", kind="math", page=1, x=10, y=100, expression="s_max := max(vectorize(sig_s(e_vec)))", operator="define_eval", result_unit="MPa"),
            Region(id="r8", kind="math", page=1, x=10, y=115, expression="f_pos := max(0, 15000 * N)", operator="define_eval", result_unit="kN"),
            Region(id="r9", kind="math", page=1, x=10, y=130, expression="eps_ppm := 0.000202", operator="define_eval", result_unit="(10)**(-6)"),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok, f"Region {r.id} failed: {r.result}"
    # Row 0 strain: -0.0005 + 0.2*0.001 + 0.3*0.002 = +0.0003 -> 200 GPa * 0.0003 = 60 MPa
    assert abs(float(ev.regions[6].result.value) - 60.0) < 1e-6
    assert abs(float(ev.regions[7].result.value) - 15.0) < 1e-6
    assert abs(float(ev.regions[8].result.value) - 202.0) < 1e-6


def test_kirsch_official_example_40_audit_checks_and_exports(tmp_path: pathlib.Path) -> None:
    """40th official example passes lint --strict, checks 3/3 PASS, audit Grade A 100/100, mesh2d SVG, PDF/DOCX."""
    ex_path = EXAMPLES_DIR / "fem_plate_hole_stress_concentration.omath.json"
    assert ex_path.is_file()

    lint_rep = lint_worksheet(ex_path, strict=True)
    assert lint_rep.error_count == 0, f"Lint errors: {lint_rep.issues}"
    assert lint_rep.warning_count == 0, f"Lint warnings: {lint_rep.issues}"

    ws = Worksheet.model_validate_json(ex_path.read_text(encoding="utf-8"))
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        if r.kind in ("math", "plot"):
            assert r.result is not None and r.result.ok is True, f"Region {r.id} failed: {r.result}"

    plot_r = next(r for r in ev.regions if r.id == "r_mesh_plot")
    assert plot_r.result is not None and (plot_r.result.plot_svg or "").startswith("<svg")

    checks_rep = extract_design_checks(ev)
    assert checks_rep.total_checks >= 3 and checks_rep.failed == 0

    audit_rep = audit_worksheet(ex_path)
    assert audit_rep.grade == "A" and audit_rep.score == 100

    pdf_path = tmp_path / "kirsch_hole.pdf"
    docx_path = tmp_path / "kirsch_hole.docx"
    export_pdf(ev, pdf_path)
    export_docx(ev, docx_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 5000
    assert docx_path.is_file() and docx_path.stat().st_size > 5000

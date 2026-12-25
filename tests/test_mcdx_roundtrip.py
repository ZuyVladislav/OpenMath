"""Tests for 1-to-1 PTC Mathcad Prime (.mcdx) OPC/XML import, export, XSD validation, and round-trip."""

from __future__ import annotations

import math
import pathlib

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import inspect_mcdx, read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def test_import_and_evaluate_real_mathcad_io_fixture():
    """Import real Mathcad Prime io.mcdx, verify Input/Output aliases, and recalculate identically."""
    io_path = FIXTURES / "io.mcdx"
    assert io_path.exists()

    info = inspect_mcdx(io_path)
    assert info["regions_count"] >= 6
    assert "x" in info["inputs_aliases"]
    assert "y" in info["inputs_aliases"]
    assert "out" in info["outputs_aliases"]

    ws = read_mcdx(io_path)
    evaluated = evaluate_worksheet(ws)

    # In io.mcdx: x := 1 m, y := 4 m, F := 10 MN, A := 2*x*y (= 8 m^2), sigma := F/A (= 1.25 MPa)
    eval_by_alias = {r.alias: r.result for r in evaluated.regions if r.alias}
    assert eval_by_alias["out"].ok
    assert math.isclose(eval_by_alias["out"].value, 8.0, rel_tol=1e-5)
    assert eval_by_alias["out_0"].ok
    assert math.isclose(eval_by_alias["out_0"].value, 1.25, rel_tol=1e-5)
    assert eval_by_alias["out_0"].unit == "MPa"


def test_import_real_mathcad_rc_torsion_and_matrices():
    """Import real Mathcad Prime worksheets with FlowDocument XamlPackage text and matrices."""
    ws_rc = read_mcdx(FIXTURES / "RC_torsion.mcdx")
    text_regions = [r for r in ws_rc.regions if r.kind == "text" and r.text]
    math_regions = [r for r in ws_rc.regions if r.kind == "math"]
    assert len(text_regions) >= 5
    assert any("Torsion" in r.text for r in text_regions)
    assert len(math_regions) >= 5

    ws_mat = read_mcdx(FIXTURES / "matrices.mcdx")
    mat_exprs = [r.expression for r in ws_mat.regions if r.kind == "math" and "matrix(" in r.expression]
    assert len(mat_exprs) >= 2


def test_mcdx_roundtrip_and_xsd_validation(tmp_path: pathlib.Path):
    """Build an engineering worksheet, export to .mcdx, validate OPC/XSD, re-import, and recalculate."""
    ws = Worksheet(
        title="Beam Strength Calculation",
        author="Vladislav Zyuzin",
        regions=[
            Region(id="t1", kind="text", x=20, y=15, width=160, text="Расчет стальной балки на изгиб", text_style="title"),
            Region(id="r1", kind="math", x=20, y=35, width=80, expression="q := 15 kN/m", operator="define", alias="q_load", alias_role="input"),
            Region(id="r2", kind="math", x=110, y=35, width=70, expression="L := 4 m", operator="define", alias="span_L", alias_role="input"),
            Region(id="r3", kind="math", x=20, y=55, width=90, expression="W_x := 250 cm^3", operator="define"),
            Region(id="r4", kind="math", x=20, y=75, width=120, expression="M_max := q * L^2 / 8", operator="define_eval", result_unit="kN*m", alias="M_max", alias_role="output"),
            Region(id="r5", kind="math", x=20, y=95, width=120, expression="sigma := M_max / W_x", operator="define_eval", result_unit="MPa", alias="sigma", alias_role="output"),
            Region(id="r6", kind="math", x=20, y=115, width=100, expression="K := matrix([[2, 1], [1, 3]])", operator="define"),
            Region(id="r7", kind="math", x=20, y=135, width=90, expression="det_K := det(K)", operator="define_eval"),
        ],
    )
    ws_eval = evaluate_worksheet(ws)
    out_mcdx = tmp_path / "Beam Strength.mcdx"
    write_mcdx(ws_eval, out_mcdx)
    assert out_mcdx.exists() and out_mcdx.stat().st_size > 1000

    # Validate OPC archive & XML against Mathcad Prime XSD schemas
    report = validate_mcdx_archive(out_mcdx)
    assert report["valid"], f"MCDX validation failed: {report['errors']}"

    # Re-import and re-evaluate -> 1-to-1 preservation of results, units, text, coordinates, aliases
    ws_re = read_mcdx(out_mcdx)
    ws_re_eval = evaluate_worksheet(ws_re)

    assert any(r.kind == "text" and "Расчет стальной балки" in r.text for r in ws_re_eval.regions)
    by_alias = {r.alias: r for r in ws_re_eval.regions if r.alias}
    assert set(by_alias.keys()) == {"q_load", "span_L", "M_max", "sigma"}
    assert by_alias["q_load"].alias_role == "input"
    assert by_alias["sigma"].alias_role == "output"

    # M_max = 15 * 16 / 8 = 30 kN*m; sigma = 30e3 / 250e-6 = 120 MPa
    assert math.isclose(by_alias["M_max"].result.value, 30.0, rel_tol=1e-5)
    assert math.isclose(by_alias["sigma"].result.value, 120.0, rel_tol=1e-5)
    assert by_alias["sigma"].result.unit == "MPa"

    det_reg = next(r for r in ws_re_eval.regions if "det_K" in r.expression)
    assert det_reg.result and det_reg.result.ok
    assert math.isclose(det_reg.result.value, 5.0, rel_tol=1e-6)

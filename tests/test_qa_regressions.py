"""Regression tests covering QA audit findings (P0/P1/P2)."""

from __future__ import annotations

import pathlib

from fastapi.testclient import TestClient

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.latex_parser import expr_to_latex, latex_to_expr
from openmath.models import Region, Worksheet
from openmath.server import create_app


def test_mathlive_coloneq_and_placeholder_parsing():
    """MathLive emits \\coloneq (single q) when user types ':=' on keyboard."""
    assert latex_to_expr(r"a\coloneq12\,\mathrm{kN}") == "a:=12 kN"
    assert latex_to_expr(r"b\coloneq\frac{a}{4}\placeholder{}") == "b:=((a)/(4))"

    ws = Worksheet(
        title="Manual Input Test",
        regions=[
            Region(id="r1", kind="math", x=20, y=20, latex=r"a\coloneq12\,\mathrm{kN}", operator="define_eval"),
            Region(id="r2", kind="math", x=20, y=40, latex=r"b\coloneq\frac{a}{4}", operator="define_eval", result_unit="N"),
        ],
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result is not None and ev.regions[0].result.ok
    assert ev.regions[1].result is not None and ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 3000.0) < 1e-6


def test_underscore_escaping_in_functions_and_units_roundtrip():
    """Multi-word function/unit identifiers must escape underscores inside \\mathrm{}."""
    tex_fn = expr_to_latex('R_y := gost_steel("С245", "Ry")')
    assert r"\mathrm{gost\_steel}" in tex_fn
    assert "gost_steel" in latex_to_expr(tex_fn)

    tex_unit = expr_to_latex("N_vr := 1.45 machine_hour")
    assert r"\mathrm{machine\_hour}" in tex_unit
    assert "machine_hour" in latex_to_expr(tex_unit)


def test_import_mcdx_uses_uploaded_filename_for_title():
    """POST /api/import/mcdx must not leak NamedTemporaryFile stem as worksheet title."""
    client = TestClient(create_app())
    fixture = pathlib.Path(__file__).resolve().parent / "fixtures" / "RC_torsion.mcdx"
    with fixture.open("rb") as f:
        resp = client.post(
            "/api/import/mcdx",
            files={"file": ("RC_torsion.mcdx", f.read(), "application/octet-stream")},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert not data["title"].startswith("tmp"), f"Leaked temp filename: {data['title']}"
    math_errors = [
        r for r in data["regions"] if r["kind"] == "math" and r.get("result") and not r["result"]["ok"]
    ]
    assert len(math_errors) == 0, f"Unexpected errors in RC_torsion.mcdx: {math_errors}"

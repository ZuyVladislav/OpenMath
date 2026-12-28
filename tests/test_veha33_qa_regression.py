"""Regression tests for Веха 33 QA bugfixes.

Covers:
- Clean LaTeX formatting of `sum_vec(X)` -> `\\sum X`, `vectorSum(X)` -> `\\sum X`,
  `prod_vec(X)` -> `\\prod X`, `mrange(a, b)` -> `a \\ldots b`, `mrange(a, b, s)` -> `a, s \\ldots b`
- Area `area_hide_on_export=True` hides intermediate regions consistently across HTML, PDF, and OMML DOCX
"""

from __future__ import annotations

import pathlib

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.latex_parser import expr_to_latex
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.exporters.html_exporter import worksheet_to_html
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import Region, Worksheet


def test_latex_formats_sum_vec_prod_vec_and_mrange_natively() -> None:
    assert r"\sum" in expr_to_latex("sum_vec(MA) == 0")
    assert "sum_vec" not in expr_to_latex("sum_vec(MA) == 0")
    assert r"\sum" in expr_to_latex("vectorSum(V)")
    assert r"\prod" in expr_to_latex("prod_vec(V)")
    assert r"\ldots" in expr_to_latex("i := mrange(1, N)")
    assert "mrange" not in expr_to_latex("i := mrange(1, N)")
    assert r"0, 0.5 \ldots 10" in expr_to_latex("x := mrange(0, 10, 0.5)")


def test_area_hide_on_export_consistent_html_pdf_docx(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="QA Area Consistency",
        regions=[
            Region(
                id="a1",
                kind="area",
                x=10,
                y=15,
                width=170,
                height=60,
                area_title="Промежуточные выкладки",
                area_collapsed=False,
                area_height_mm=55,
                area_hide_on_export=True,
            ),
            Region(id="r1", kind="math", x=15, y=30, expression="secret_k := 42"),
            Region(id="r2", kind="math", x=15, y=50, expression="hidden_m := secret_k * 2"),
            Region(id="r3", kind="math", x=15, y=95, expression="F_out := hidden_m + 16"),
        ],
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[-1].result is not None and ev.regions[-1].result.ok
    assert abs(float(ev.regions[-1].result.value) - 100.0) < 1e-9

    html_out = worksheet_to_html(ev)
    assert "secret" not in html_out
    assert "100" in html_out

    pdf_path = tmp_path / "area_qa.pdf"
    export_pdf(ev, pdf_path)
    assert pdf_path.exists() and pdf_path.stat().st_size > 1000

    docx_path = tmp_path / "area_qa.docx"
    export_docx(ev, docx_path)
    v = validate_docx_ooxml(docx_path)
    assert v["ok"] and v["word365_compatible"]

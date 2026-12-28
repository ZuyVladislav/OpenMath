"""Tests for interactive symbolic modifiers, 2D/3D plot axis & marker units, and A4 pagination of large tables/matrices."""

from __future__ import annotations

import pathlib
import zipfile

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import GostStamp, PageSettings, Region, Worksheet


def test_symbolic_modifiers_simplify_expand_factor_substitute_float_solve() -> None:
    ws = Worksheet(
        title="Symbolic Modifiers",
        regions=[
            Region(id="s1", kind="math", y=10, expression="sin(x)^2 + cos(x)^2 -> simplify", operator="symbolic"),
            Region(id="s2", kind="math", y=25, expression="(x + 2)^3 -> expand", operator="symbolic"),
            Region(id="s3", kind="math", y=40, expression="x^2 - 5*x + 6 -> factor", operator="symbolic"),
            Region(id="s4", kind="math", y=55, expression="a*x^2 + b -> substitute, a=3, b=1, x=2", operator="symbolic"),
            Region(id="s5", kind="math", y=70, expression="sqrt(2) -> float, 5", operator="symbolic"),
            Region(id="s6", kind="math", y=85, expression="x^2 - 2 = 0 -> solve, x, float, 4", operator="symbolic"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}

    assert by_id["s1"].ok and by_id["s1"].symbolic_latex.strip() == "1"
    assert by_id["s2"].ok and "x^{3}" in by_id["s2"].symbolic_latex and "6 x^{2}" in by_id["s2"].symbolic_latex
    assert by_id["s3"].ok and "x - 3" in by_id["s3"].symbolic_latex and "x - 2" in by_id["s3"].symbolic_latex
    assert by_id["s4"].ok and "13" in by_id["s4"].symbolic_latex
    assert by_id["s5"].ok and "1.4142" in by_id["s5"].symbolic_latex
    assert by_id["s6"].ok and "1.414" in by_id["s6"].symbolic_latex


def test_2d_and_3d_plot_axis_and_marker_units() -> None:
    ws = Worksheet(
        title="Plot Units & Markers",
        regions=[
            Region(id="r1", kind="math", y=10, expression="q := 12 kN/m", operator="define"),
            Region(id="r2", kind="math", y=22, expression="L := 5 m", operator="define"),
            Region(id="r3", kind="math", y=34, expression="M_adm := 40 kN*m", operator="define"),
            Region(id="r4", kind="math", y=46, expression="M(x) := q * x * (L - x) / 2", operator="define"),
            Region(
                id="p2d",
                kind="plot",
                y=60,
                plot_type="xy",
                plot_title="Момент M(x)",
                plot_exprs=["M(x)"],
                plot_markers=["M_adm"],
                plot_var="x",
                x_min="0 m",
                x_max="L",
                x_unit="m",
                y_unit="kN*m",
                x_label="Координата x",
                y_label="Момент M",
            ),
            Region(
                id="p3d",
                kind="plot",
                page=2,
                y=20,
                plot_type="surface3d",
                plot_title="Прогиб пластины",
                plot_exprs=["(10 mm) * sin(pi * x / (4 m)) * sin(pi * y / (3 m))"],
                plot_var="x",
                plot_var_y="y",
                x_min="0 m",
                x_max="4 m",
                y_min="0 m",
                y_max="3 m",
                x_unit="m",
                y_unit="m",
                z_unit="mm",
                x_label="x",
                y_label="y",
                z_label="w",
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    p2d = next(r for r in ev.regions if r.id == "p2d").result
    p3d = next(r for r in ev.regions if r.id == "p3d").result

    assert p2d is not None and p2d.ok
    assert p2d.plot_series and p2d.plot_series[0]["x_unit"] == "m"
    assert p2d.plot_series[0]["y_unit"] in ("kN·m", "kN⋅m", "kN*m")
    assert "[m]" in (p2d.plot_svg or "")
    assert "M_adm = 40" in (p2d.plot_svg or "")

    assert p3d is not None and p3d.ok and p3d.plot_grid is not None
    assert p3d.plot_grid["x_unit"] == "m"
    assert p3d.plot_grid["y_unit"] == "m"
    assert p3d.plot_grid["z_unit"] == "mm"
    assert "w [mm]" in (p3d.plot_svg or "")


def test_large_table_and_large_matrix_pagination_gost_pdf_and_docx(tmp_path: pathlib.Path) -> None:
    # 30-row engineering table + 18x3 numeric matrix evaluated on GOST 2.104 sheet
    big_rows = [[f"Стержень {i + 1}", f"{(i + 1) * 12.5:.1f}", f"{120.0 + i * 2.5:.1f}"] for i in range(30)]
    mat_expr = "K_big := matrix([" + ", ".join(f"[{i + 1}, {(i + 1) * 2}, {(i + 1) * 3}]" for i in range(18)) + "]) * kN"

    ws = Worksheet(
        title="Многостраничный расчёт крупных таблиц и матриц",
        page_settings=PageSettings(
            gost_frame=True,
            gost_stamp=GostStamp(
                document_code="ОМ-ТАБ-31",
                title="Перенос таблиц и матриц",
                organization="OpenMath Engineering",
                author="Инженер",
            ),
        ),
        regions=[
            Region(
                id="t_big",
                kind="table",
                page=1,
                x=25,
                y=20,
                width=165,
                table_name="Усилия в стержнях",
                headers=["Элемент", "N", "sigma"],
                column_units=["", "kN", "MPa"],
                rows=big_rows,
            ),
            Region(
                id="m_big",
                kind="math",
                page=2,
                x=25,
                y=20,
                width=165,
                expression=mat_expr,
                operator="define_eval",
                result_unit="kN",
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result is not None and ev.regions[1].result.ok

    pdf_path = export_pdf(ev, tmp_path / "large_tables_matrices.pdf")
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")
    # Multi-page PDF produced cleanly without cramming onto 1 page
    assert pdf_bytes.count(b"/Type /Page") >= 3

    docx_path = export_docx(ev, tmp_path / "large_tables_matrices.docx")
    rep = validate_docx_ooxml(docx_path)
    assert rep["ok"] is True
    assert rep["word365_compatible"] is True

    with zipfile.ZipFile(docx_path, "r") as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    assert len(root.xpath(".//*[local-name()='shd']")) == 0
    # Both large table and large matrix rendered as Word tables with repeating <w:tblHeader/>
    assert len(root.xpath(".//*[local-name()='tblHeader']")) >= 2
    txt = "".join(t.text or "" for t in root.iter() if t.tag.endswith("}t"))
    assert "Усилия в стержнях" in txt
    assert "Матрица K_big (18×3" in txt

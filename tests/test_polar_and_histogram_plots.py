"""Regression tests for Polar r(theta) and Histogram plots (SVG, PDF, DOCX)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import GostStamp, PageSettings, Region, Worksheet


def _make_polar_and_histogram_sheet() -> Worksheet:
    return Worksheet(
        title="Полярная диаграмма и гистограмма",
        page_settings=PageSettings(
            gost_frame=True,
            gost_stamp=GostStamp(
                document_code="W12-01",
                title="Диаграмма и статистика",
                organization="OpenMath Lab",
                author="Инженер",
            ),
        ),
        regions=[
            Region(
                id="v_samples",
                kind="math",
                page=1,
                x=20,
                y=20,
                width=165,
                expression="S_vec := vector(10.1, 10.4, 9.8, 10.2, 10.0, 9.9, 10.5, 10.3, 9.7, 10.1, 10.2, 10.0)",
                operator="define_eval",
            ),
            Region(
                id="p_polar",
                kind="plot",
                page=1,
                x=20,
                y=42,
                width=165,
                height=90,
                plot_type="polar",
                plot_title="Диаграмма направленности r(θ)",
                plot_exprs=["1 + 0.5 * cos(3 * theta)", "0.8 + 0.25 * sin(2 * theta)"],
                plot_var="theta",
                x_min="0",
                x_max="2*pi",
                y_label="G",
                samples=180,
            ),
            Region(
                id="p_hist_vec",
                kind="plot",
                page=1,
                x=20,
                y=142,
                width=165,
                height=85,
                plot_type="histogram",
                plot_title="Гистограмма выборки S_vec",
                plot_exprs=["S_vec"],
                x_label="d [mm]",
                y_label="Частота",
                samples=0,
            ),
            Region(
                id="p_hist_expr",
                kind="plot",
                page=2,
                x=20,
                y=25,
                width=165,
                height=85,
                plot_type="histogram",
                plot_title="Распределение функции f(x)",
                plot_exprs=["sin(x) + 0.3 * cos(3 * x)"],
                x_min="0",
                x_max="20",
                x_label="f(x)",
                y_label="Частота",
                samples=10,
            ),
        ],
    )


def test_polar_plot_svg_spokes_rings_and_multi_curve():
    ws = evaluate_worksheet(_make_polar_and_histogram_sheet())
    polar_reg = next(r for r in ws.regions if r.id == "p_polar")
    assert polar_reg.result is not None
    assert polar_reg.result.ok is True
    svg = polar_reg.result.plot_svg or ""
    assert "<svg" in svg
    assert 'data-polar-ring="1"' in svg
    # All 12 radial spokes every 30 degrees (0..330)
    for deg in range(0, 360, 30):
        assert f'data-polar-spoke="{deg}"' in svg
        assert f"{deg}°" in svg
    assert svg.count("<polyline") >= 2
    grid = polar_reg.result.plot_grid
    assert grid is not None
    assert grid["type"] == "polar"
    assert len(grid["curves"]) == 2
    assert grid["r_max"] >= 1.45


def test_polar_plot_degrees_mode():
    ws = Worksheet(
        title="Polar degrees",
        regions=[
            Region(
                id="p_deg",
                kind="plot",
                plot_type="polar",
                plot_title="Полярный в градусах",
                plot_exprs=["1 + cos(theta)"],
                plot_var="theta",
                x_min="0",
                x_max="360",
                x_unit="deg",
                samples=120,
            )
        ],
    )
    ev = evaluate_worksheet(ws)
    reg = ev.regions[0]
    assert reg.result is not None and reg.result.ok
    assert reg.result.plot_grid is not None
    assert reg.result.plot_grid["angle_unit"] == "deg"
    assert reg.result.plot_grid["r_max"] >= 1.95
    assert "<polyline" in (reg.result.plot_svg or "")


def test_histogram_vector_and_expression_mean_std():
    ws = evaluate_worksheet(_make_polar_and_histogram_sheet())

    h_vec = next(r for r in ws.regions if r.id == "p_hist_vec")
    assert h_vec.result is not None and h_vec.result.ok
    g_vec = h_vec.result.plot_grid
    assert g_vec is not None and g_vec["type"] == "histogram"
    assert g_vec["n"] == 12
    assert sum(g_vec["counts"]) == 12
    assert 10.0 <= g_vec["mean"] <= 10.2
    assert 0.15 <= g_vec["std"] <= 0.35
    svg_vec = h_vec.result.plot_svg or ""
    assert 'data-hist-bar="0"' in svg_vec
    assert 'data-hist-mean="1"' in svg_vec
    assert "N = 12" in svg_vec
    assert "mean =" in svg_vec
    assert "std =" in svg_vec

    h_expr = next(r for r in ws.regions if r.id == "p_hist_expr")
    assert h_expr.result is not None and h_expr.result.ok
    g_expr = h_expr.result.plot_grid
    assert g_expr is not None and g_expr["type"] == "histogram"
    assert len(g_expr["counts"]) == 10
    assert g_expr["n"] == 240
    assert sum(g_expr["counts"]) == 240


def test_polar_and_histogram_export_to_pdf_and_docx(tmp_path: Path):
    ws = evaluate_worksheet(_make_polar_and_histogram_sheet())

    pdf_path = export_pdf(ws, tmp_path / "polar_hist.pdf")
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 6000

    docx_path = export_docx(ws, tmp_path / "polar_hist.docx")
    docx_bytes = docx_path.read_bytes()
    assert docx_bytes[:2] == b"PK"
    with zipfile.ZipFile(docx_path) as zf:
        media = [n for n in zf.namelist() if n.startswith("word/media/") and n.endswith(".png")]
        # Polar + 2 histograms -> 3 embedded plot PNGs
        assert len(media) >= 3

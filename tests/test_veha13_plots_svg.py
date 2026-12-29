"""Веха 13: тесты промышленных 2D/3D графиков (множественные кривые, log-оси, экстремумы, SVG/PDF/DOCX)."""

from __future__ import annotations

import math

import pytest
from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.plotting import (
    build_plot_svg,
    build_surface3d_svg,
    detect_curve_extrema,
    export_plot_svg_file,
)
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import Region, Worksheet


def test_multicurve_log_axes_and_extrema_markers_svg(tmp_path) -> None:
    xs = [10 ** (i / 10.0) for i in range(21)]
    s1 = {"label": "H1", "x": xs, "y": [1.0 / (1.0 + (x / 10.0 - 1.0) ** 2) for x in xs]}
    s2 = {"label": "H2", "x": xs, "y": [0.2 + 0.5 * math.exp(-((x - 20.0) / 15.0) ** 2) for x in xs]}

    ext = detect_curve_extrema([s1, s2], log_x=True, log_y=True)
    assert any(e["label"] == "H1" and e["kind"] == "max" and e["y"] == pytest.approx(1.0, rel=1e-3) for e in ext)
    assert any(e["label"] == "H2" and e["kind"] == "min" for e in ext)

    svg = build_plot_svg(
        [s1, s2],
        title="АЧХ (лог. оси)",
        x_label="f, Гц",
        y_label="|H(f)|",
        log_x=True,
        log_y=False,
        markers=[{"value": 0.707, "label": "-3 dB"}],
        annotate_extrema=True,
    )
    assert "<svg" in svg
    assert 'data-decade="10^1"' in svg
    assert 'data-extrema="max"' in svg
    assert 'data-extrema="min"' in svg
    assert "-3 dB" in svg

    svg_path = export_plot_svg_file(svg, tmp_path / "bode.svg")
    assert svg_path.is_file()
    root = etree.parse(str(svg_path)).getroot()
    assert root.tag.endswith("}svg")


def test_contour_surface3d_and_gost_pdf_docx_export(tmp_path) -> None:
    ws = Worksheet(
        title="Графики 2D и 3D",
        regions=[
            Region(
                id="p_xy",
                kind="plot",
                page=1,
                x=20,
                y=20,
                plot_type="xy",
                plot_title="Несколько кривых",
                plot_exprs=["sin(x)", "0.5 * cos(x)"],
                x_min="0",
                x_max="6.28",
                x_label="x",
                y_label="y",
            ),
            Region(
                id="p_cnt",
                kind="plot",
                page=1,
                x=20,
                y=105,
                plot_type="contour",
                plot_title="Контурная карта",
                plot_exprs=["x**2 + y**2"],
                x_min="-2",
                x_max="2",
                y_min="-2",
                y_max="2",
            ),
            Region(
                id="p_3d",
                kind="plot",
                page=2,
                x=20,
                y=20,
                plot_type="surface3d",
                plot_title="3D поверхность",
                plot_exprs=["sin(x) * cos(y)"],
                x_min="-3",
                x_max="3",
                y_min="-3",
                y_max="3",
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    for r in ev.regions:
        assert r.result is not None and r.result.ok, r.result
        assert r.result.plot_svg and "<svg" in r.result.plot_svg

    pdf_out = tmp_path / "plots.pdf"
    docx_out = tmp_path / "plots.docx"
    export_pdf(ev, pdf_out)
    export_docx(ev, docx_out)
    assert pdf_out.is_file() and pdf_out.stat().st_size > 2000
    assert docx_out.is_file() and docx_out.stat().st_size > 2000


@pytest.mark.parametrize(("azimuth", "elevation"), [(40, 28), (135, 60), (215, 15), (315, 80)])
def test_surface_fits_between_title_and_labels(azimuth, elevation) -> None:
    svg = build_surface3d_svg(
        [0, 3, 6], [0, 2, 4], [[0, 0, 0], [0, 14, 0], [0, 0, 0]],
        title="Прогиб", azimuth=azimuth, elevation=elevation,
    )
    root = etree.fromstring(svg.encode())
    polygons = root.findall("{*}polygon")
    assert len(polygons) == 5
    assert {(p.get("data-grid-x"), p.get("data-grid-y")) for p in polygons[1:]} == {
        ("0", "0"), ("1", "0"), ("0", "1"), ("1", "1")
    }
    for polygon in polygons:
        for point in polygon.attrib["points"].split():
            x, y = map(float, point.split(","))
            assert 0 < x < float(root.attrib["width"]) - 74
            assert 30 < y < float(root.attrib["height"]) - 24

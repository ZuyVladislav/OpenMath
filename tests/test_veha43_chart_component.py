"""Tests for Chart Component + Lossless .mcdx Plots (PR 2, v0.8.4):
- Polar plot, Dual-Y (Y2) plot, Quiver vector field, Histogram & Tukey Boxplot
- Log-Log decade grid (major + minor ticks)
- Custom curve styles (color, dash, width, marker, label)
- Lossless .mcdx round-trip of all plot attributes + XSD validation
- Vector PDF and native SVG-in-DOCX (<asvg:svgBlip> + PNG fallback, word365 compatible, shd=0)
"""

from __future__ import annotations

import pathlib
import zipfile

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.exporters.pdf_exporter import export_pdf
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import GostStamp, PageSettings, Region, Worksheet


def test_chart_component_all_types_styles_and_loglog():
    ws = Worksheet(
        title="Chart Component Suite",
        regions=[
            Region(id="v1", kind="math", expression="g1 := matrix([[10], [12], [13], [14], [15], [16], [28]]) * MPa", y=10),
            Region(id="v2", kind="math", expression="g2 := matrix([[18], [19], [20], [21], [22], [23]]) * MPa", y=24),
            # 1. Dual-Y + Log-Log decade grid + custom series styles & markers
            Region(
                id="p_xy",
                kind="plot",
                plot_type="xy",
                plot_title="Bode / Dual-Y Log-Log",
                plot_exprs=["x^2", "10 * x"],
                plot_secondary_exprs=["sin(x) * 100"],
                plot_series_styles=[
                    {"label": "Мощность P(f)", "color": "#0F52BA", "dash": "solid", "width": 2.4, "marker": "circle"},
                    {"label": "Предел L(f)", "color": "#1E7D32", "dash": "dashed", "width": 1.8, "marker": "square"},
                    {"label": "Фаза φ(f)", "color": "#C62828", "dash": "dashdot", "width": 1.6, "marker": "triangle"},
                ],
                plot_markers=["50"],
                plot_var="x",
                x_min="1",
                x_max="1000",
                log_x=True,
                log_y=True,
                x_label="f [Hz]",
                y_label="A",
                y2_label="φ [deg]",
                y=40,
            ),
            # 2. Polar plot
            Region(
                id="p_polar",
                kind="plot",
                plot_type="polar",
                plot_title="Диаграмма направленности",
                plot_exprs=["1 + 0.5 * cos(3 * theta)"],
                plot_var="theta",
                x_min="0",
                x_max="2*pi",
                y_label="r",
                samples=120,
                y=115,
            ),
            # 3. Quiver vector field
            Region(
                id="p_quiver",
                kind="plot",
                plot_type="quiver",
                plot_title="Поле скоростей",
                plot_exprs=["-y", "x"],
                x_min="-2",
                x_max="2",
                y_min="-2",
                y_max="2",
                samples=9,
                y=190,
            ),
            # 4. Histogram
            Region(
                id="p_hist",
                kind="plot",
                plot_type="histogram",
                plot_title="Распределение прочности",
                plot_exprs=["g1"],
                samples=6,
                y=265,
            ),
            # 5. Boxplot with Tukey outlier detection & units
            Region(
                id="p_box",
                kind="plot",
                plot_type="boxplot",
                plot_title="Сравнение партий стали",
                plot_exprs=["g1", "g2"],
                plot_series_styles=[
                    {"label": "Партия А", "color": "#135D9C"},
                    {"label": "Партия Б", "color": "#1E6B3A"},
                ],
                y_label="Предел текучести",
                y=340,
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    for pid in ("p_xy", "p_polar", "p_quiver", "p_hist", "p_box"):
        res = by_id[pid]
        assert res is not None and res.ok and res.plot_svg and "<svg" in res.plot_svg

    # Verify log-log minor ticks, custom colors/labels/markers, Y2
    svg_xy = by_id["p_xy"].plot_svg or ""
    assert 'data-minor-tick="x"' in svg_xy and 'data-minor-tick="y"' in svg_xy
    assert "#0F52BA" in svg_xy and "#1E7D32" in svg_xy and "#C62828" in svg_xy
    assert "Мощность P(f)" in svg_xy and "Фаза φ(f) [Y2]" in svg_xy
    assert 'data-marker="circle"' in svg_xy and 'data-marker="square"' in svg_xy and 'data-marker="triangle"' in svg_xy

    # Verify Boxplot statistics & outlier detection (28 MPa is Tukey outlier in g1)
    box_grid = by_id["p_box"].plot_grid
    assert box_grid is not None and box_grid["type"] == "boxplot"
    assert len(box_grid["groups"]) == 2
    assert box_grid["groups"][0]["label"] == "Партия А"
    assert 28.0 in box_grid["groups"][0]["outliers"]
    assert box_grid["y_unit"] == "MPa"
    assert 'data-plot-type="boxplot"' in (by_id["p_box"].plot_svg or "")


def test_lossless_mcdx_plot_roundtrip_and_vector_pdf_docx_export(tmp_path: pathlib.Path):
    ws = Worksheet(
        title="Plot Roundtrip & Vector Export",
        page_settings=PageSettings(
            gost_frame=True,
            gost_stamp=GostStamp(document_code="ОМ-43.02", title="Графики и векторный экспорт", author="Инженер"),
        ),
        regions=[
            Region(id="v1", kind="math", expression="s_a := matrix([[100], [105], [108], [110], [112], [140]]) * MPa", page=1, x=20, y=18),
            Region(
                id="p1",
                kind="plot",
                plot_type="xy",
                plot_title="Лог-лог + Y2",
                plot_exprs=["x^2"],
                plot_secondary_exprs=["2 * x"],
                plot_series_styles=[
                    {"label": "Кривая Y1", "color": "#0F52BA", "dash": "dashed", "width": 2.2, "marker": "circle"},
                    {"label": "Кривая Y2", "color": "#B02A37", "dash": "dotted", "width": 1.8, "marker": "none"},
                ],
                plot_markers=["25"],
                plot_var="x",
                x_min="1",
                x_max="100",
                x_label="f",
                y_label="A",
                y2_label="B",
                x_unit="Hz",
                y_unit="",
                y2_unit="",
                log_x=True,
                log_y=True,
                samples=60,
                annotate_extrema=True,
                page=1,
                x=20,
                y=36,
            ),
            Region(
                id="p2",
                kind="plot",
                plot_type="boxplot",
                plot_title="Boxplot партий",
                plot_exprs=["s_a"],
                plot_series_styles=[{"label": "Сталь 09Г2С", "color": "#1E6B3A"}],
                y_label="σ_т",
                page=2,
                x=20,
                y=24,
            ),
            Region(
                id="p3",
                kind="plot",
                plot_type="polar",
                plot_title="Полярный",
                plot_exprs=["1 + 0.4 * cos(2 * theta)"],
                plot_var="theta",
                x_min="0",
                x_max="2*pi",
                samples=90,
                page=2,
                x=20,
                y=115,
            ),
            Region(
                id="p4",
                kind="plot",
                plot_type="quiver",
                plot_title="Quiver",
                plot_exprs=["-y", "x"],
                x_min="-2",
                x_max="2",
                y_min="-2",
                y_max="2",
                samples=7,
                page=3,
                x=20,
                y=24,
            ),
        ],
    )
    ev = evaluate_worksheet(ws)

    # 1. Lossless .mcdx round-trip + XSD validation
    mcdx_path = tmp_path / "charts_roundtrip.mcdx"
    write_mcdx(ev, mcdx_path)
    xsd = validate_mcdx_archive(mcdx_path)
    assert xsd["valid"] is True, f"XSD failed: {xsd}"

    restored = read_mcdx(mcdx_path)
    r_plots = [r for r in restored.regions if r.kind == "plot"]
    assert len(r_plots) == 4
    rp1, rp2, rp3, rp4 = r_plots
    assert rp1.plot_type == "xy" and rp1.log_x is True and rp1.log_y is True
    assert rp1.plot_secondary_exprs == ["2 * x"]
    assert rp1.plot_markers == ["25"]
    assert rp1.y2_label == "B" and rp1.x_unit == "Hz" and rp1.annotate_extrema is True
    assert rp1.plot_series_styles[0]["label"] == "Кривая Y1"
    assert rp1.plot_series_styles[0]["color"] == "#0F52BA"
    assert rp1.plot_series_styles[0]["marker"] == "circle"
    assert rp2.plot_type == "boxplot" and rp2.plot_series_styles[0]["label"] == "Сталь 09Г2С"
    assert rp3.plot_type == "polar" and rp3.plot_var == "theta"
    assert rp4.plot_type == "quiver" and rp4.plot_exprs == ["-y", "x"]

    # Re-evaluate restored sheet and make sure all 4 plots evaluate cleanly
    ev_rt = evaluate_worksheet(restored)
    for r in ev_rt.regions:
        if r.kind == "plot":
            assert r.result is not None and r.result.ok and r.result.plot_svg

    # 2. Vector GOST PDF export (all 4 charts including boxplot, log-log, polar, quiver)
    pdf_path = tmp_path / "charts_gost.pdf"
    export_pdf(ev, pdf_path)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 10_000

    # 3. Vector SVG-in-DOCX export (<asvg:svgBlip> + PNG fallback + Word 365 compatibility)
    docx_path = tmp_path / "charts_gost.docx"
    export_docx(ev, docx_path)
    assert docx_path.is_file() and docx_path.stat().st_size > 10_000
    ooxml = validate_docx_ooxml(docx_path)
    assert ooxml["ok"] is True and ooxml["word365_compatible"] is True

    with zipfile.ZipFile(docx_path, "r") as zf:
        names = set(zf.namelist())
        svg_parts = sorted(n for n in names if n.startswith("word/media/") and n.endswith(".svg"))
        png_parts = sorted(n for n in names if n.startswith("word/media/") and n.endswith(".png"))
        assert len(svg_parts) == 4 and len(png_parts) == 4
        ct_xml = zf.read("[Content_Types].xml").decode("utf-8")
        assert 'Extension="svg"' in ct_xml and 'ContentType="image/svg+xml"' in ct_xml
        doc_xml = zf.read("word/document.xml")
        doc_root = etree.fromstring(doc_xml)
        svg_blips = doc_root.xpath(".//*[local-name()='svgBlip']")
        assert len(svg_blips) == 4
        # Strict classical style check: 0 decorative shading
        assert len(doc_root.xpath(".//*[local-name()='shd']")) == 0

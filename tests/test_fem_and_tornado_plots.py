"""Tests for 2D FEM Truss (truss2d) and Tornado Sensitivity (tornado) plots in SVG, PDF, and DOCX."""

from __future__ import annotations

import zipfile
from pathlib import Path

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.plotting import evaluate_plot_region
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import GostStamp, PageSettings, Region, Worksheet


def _make_truss_and_tornado_sheet() -> Worksheet:
    return Worksheet(
        title="Визуализация 2D МКЭ-фермы и торнадо чувствительности",
        page_settings=PageSettings(
            gost_frame=True,
            gost_stamp=GostStamp(
                document_code="W17-01",
                title="МКЭ-ферма и чувствительность",
                organization="OpenMath Lab",
                author="Инженер",
            ),
        ),
        regions=[
            Region(
                id="p_truss",
                kind="plot",
                page=1,
                x=20,
                y=20,
                width=170,
                height=105,
                plot_type="truss2d",
                plot_title="Деформированная схема 2D МКЭ-фермы",
                plot_exprs=[],
            ),
            Region(
                id="p_tornado",
                kind="plot",
                page=1,
                x=20,
                y=135,
                width=170,
                height=95,
                plot_type="tornado",
                plot_title="Торнадо-диаграмма чувствительности σ",
                plot_exprs=[],
                x_label="Напряжение σ",
                x_unit="MPa",
            ),
        ],
    )


def test_truss2d_plot_with_explicit_fem_dict_and_svg_elements():
    env = {
        "nodes": [[0.0, 0.0], [4.0, 0.0], [2.0, 2.0]],
        "elements": [[0, 1], [0, 2], [1, 2]],
        "supports": [[0, 1, 1], [1, 0, 1]],
        "truss_res": {
            "kind": "fem_truss_2d",
            "disp": [[0.0, 0.0], [0.001, 0.0], [0.0005, -0.003]],
            "forces": [25000.0, -35355.0, -35355.0],
            "reactions": [[0.0, 25000.0], [0.0, 25000.0], [0.0, 0.0]],
            "max_disp": 0.00304,
        },
    }
    reg = Region(
        id="tr1",
        kind="plot",
        plot_type="truss2d",
        plot_title="Треугольная ферма МКЭ",
        plot_exprs=["truss_res"],
    )
    _series, svg, grid = evaluate_plot_region(reg, lambda expr, e: e[expr], env)
    assert "<svg" in svg
    assert 'data-truss-orig="1"' in svg
    assert 'data-truss-bar="0"' in svg
    assert 'data-truss-node="2"' in svg
    assert 'data-truss-support="0"' in svg
    assert grid is not None and grid["type"] == "truss2d"
    assert len(grid["elements"]) == 3
    assert grid["forces_kn"][0] == 25.0
    assert grid["max_disp_mm"] > 2.9


def test_tornado_plot_with_sensitivity_matrix():
    env = {
        "T_mat": [
            ["q", 120.0, 180.0, 60.0, 60.0],
            ["L", 130.0, 170.0, 40.0, 40.0],
        ]
    }
    reg = Region(
        id="tor1",
        kind="plot",
        plot_type="tornado",
        plot_title="Чувствительность",
        plot_exprs=["T_mat"],
        x_label="σ",
        x_unit="MPa",
    )
    _series, svg, grid = evaluate_plot_region(reg, lambda expr, e: e[expr], env)
    assert "<svg" in svg
    assert 'data-tornado-bar="0"' in svg
    assert 'data-tornado-base="1"' in svg
    assert "60.0%" in svg
    assert "40.0%" in svg
    assert grid is not None and grid["type"] == "tornado"
    assert grid["items"][0]["name"] == "q"


def test_truss2d_and_tornado_export_pdf_and_docx(tmp_path: Path):
    ws = evaluate_worksheet(_make_truss_and_tornado_sheet())
    for r in ws.regions:
        assert r.result is not None and r.result.ok is True
        assert r.result.plot_svg and "<svg" in r.result.plot_svg

    pdf_bytes = export_pdf(ws, tmp_path / "truss_tornado.pdf").read_bytes()
    assert pdf_bytes.startswith(b"%PDF")
    assert len(pdf_bytes) > 5000

    docx_path = export_docx(ws, tmp_path / "truss_tornado.docx")
    assert docx_path.is_file()
    with zipfile.ZipFile(docx_path) as zf:
        media = [n for n in zf.namelist() if n.startswith("word/media/") and n.endswith(".png")]
        assert len(media) >= 2

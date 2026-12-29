"""Геометрия научных графиков и совместимость с листами без настроек UI v6."""

import math

import pytest
from lxml import etree

from openmath.engine.plotting import (
    _colormap_engineering,
    build_plot_svg,
    build_surface3d_svg,
)
from openmath.models import Region


@pytest.mark.parametrize(("az", "el"), [(0, 5), (42, 28), (90, 82), (180, 32), (230, 35), (310, 50)])
def test_box_and_optional_projection(az, el):
    args = ([0, 3, 6], [0, 2, 4], [[0, 0, 0], [0, 14.5, 0], [0, 0, 0]])
    svg = build_surface3d_svg(*args, azimuth=az, elevation=el, z_label="w [мм]",
                              title="M < 5 & M > 0", project_contours=True)
    root = etree.fromstring(svg.encode())
    assert len(root.findall("./*[@data-wall]")) == 3
    assert len(root.findall("./*[@data-isoline]")) == 8
    assert len(root.findall("./*[@data-grid-x]")) == 4
    assert {el.get("data-axis") for el in root.findall("./*[@data-axis]")} == {"x", "y", "z"}
    assert len(root.findall("./*[@data-colorbar-tick]")) >= 4
    labels = root.findall("{*}text")
    assert {"M < 5 & M > 0", "w [мм]", "w, мм", "14.5"} <= {t.text for t in labels}
    assert all(0 < float(t.get("x")) < 560 and 0 < float(t.get("y")) < 340 for t in labels)
    assert "data-isoline" not in build_surface3d_svg(*args)


def test_invalid_and_constant_surface():
    svg = build_surface3d_svg([1, 2, 3], [0, 1], [[math.nan, 2, 2], [2, 2, 2]], project_contours=True)
    assert svg.count("data-grid-x") == 1
    assert svg.count("data-colorbar-tick") == 1
    assert "data-isoline" not in svg and "nan" not in svg.lower()
    assert "No finite plot data" in build_surface3d_svg([0], [0], [[math.nan]])


def test_palette_luminance_increases():
    def luminance(t):
        rgb = _colormap_engineering(t)
        return sum(weight * ((channel / 255 + 0.055) / 1.055) ** 2.4
                   for weight, channel in zip((0.2126, 0.7152, 0.0722), rgb))

    ramp = [luminance(i / 50) for i in range(51)]
    assert ramp == sorted(ramp)


def test_baseline_and_marker_opt_in():
    legacy = Region(kind="plot", id="p1")
    assert not legacy.annotate_extrema and not legacy.project_contours
    beam = {"x": [0, 3, 6], "y": [0, 95.17, 0]}
    svg = build_plot_svg([beam])
    assert 'data-fill="baseline"' in svg
    assert 'data-minor-tick="x"' in svg and 'data-minor-tick="y"' in svg
    assert "data-extrema" not in svg
    marked = build_plot_svg([beam], annotate_extrema=True)
    assert "max  (3, 95.17)" in marked and "min  (0, 0)" in marked
    assert "data-fill" not in build_plot_svg([beam, beam])
    assert "data-fill" not in build_plot_svg([beam], log_x=True)
    assert "data-fill" not in build_plot_svg([beam], secondary_series=[beam])
    assert "data-fill" not in build_plot_svg([{"x": [0, 1, 2], "y": [0, math.nan, 2]}])

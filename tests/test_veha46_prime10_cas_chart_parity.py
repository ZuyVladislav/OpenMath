"""Regression tests for Prime 10 native `.mcdx` export of summation/product bounds and Chart traceStyle enums."""

from __future__ import annotations

import pathlib
import zipfile

from lxml import etree

from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet


def test_mcdx_summation_and_product_use_native_lower_and_upper_bounds(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Prime 10 Summation & Product Bounds",
        regions=[
            Region(id="r1", kind="math", page=1, x=20, y=20, operator="define_eval", expression="S := summation(k^2, k, 1, 10)"),
            Region(id="r2", kind="math", page=1, x=20, y=40, operator="define_eval", expression="P := mproduct(k, k, 1, 5)"),
        ],
    )
    out = tmp_path / "sum_prod.mcdx"
    write_mcdx(ws, out)
    vrep = validate_mcdx_archive(out)
    assert vrep["valid"] is True, vrep["errors"]

    with zipfile.ZipFile(out, "r") as zf:
        root = etree.fromstring(zf.read("mathcad/worksheet.xml"))
    # Ensure <ml:boundVars> holds <ml:id> directly (not <ml:define>) and <ml:lowerBound>/<ml:upperBound> are present
    bvs = root.xpath(".//*[local-name()='boundVars']")
    assert len(bvs) == 2
    for bv in bvs:
        assert not bv.xpath("./*[local-name()='define']"), "boundVars must not wrap lower bound in ml:define"
        assert bv.xpath("./*[local-name()='id']")
    assert len(root.xpath(".//*[local-name()='lowerBound']")) == 2
    assert len(root.xpath(".//*[local-name()='upperBound']")) == 2

    restored = read_mcdx(out)
    exprs = [r.expression for r in restored.regions if r.kind == "math"]
    assert any("summation(" in e and ", 1, 10)" in e for e in exprs), exprs
    assert any("mproduct(" in e and ", 1, 5)" in e for e in exprs), exprs


def test_mcdx_chart_tracestyle_uses_prime10_symbol_enums_and_roundtrips(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Prime 10 Chart TraceStyle Enum",
        regions=[
            Region(
                id="p1",
                kind="plot",
                page=1,
                x=20,
                y=40,
                plot_type="xy",
                plot_title="Styled Curves",
                plot_var="x",
                plot_exprs=["x^2", "2*x + 1", "sin(x)"],
                x_min="0",
                x_max="5",
                plot_series_styles=[
                    {"label": "A", "color": "#1d4ed8", "dash": "solid", "width": 2, "marker": "circle"},
                    {"label": "B", "color": "#dc2626", "dash": "dashed", "width": 2, "marker": "square"},
                    {"label": "C", "color": "#059669", "dash": "dotted", "width": 1.5, "marker": "triangle"},
                ],
            ),
        ],
    )
    out = tmp_path / "styled_plot.mcdx"
    write_mcdx(ws, out)
    vrep = validate_mcdx_archive(out)
    assert vrep["valid"] is True, vrep["errors"]

    with zipfile.ZipFile(out, "r") as zf:
        root = etree.fromstring(zf.read("mathcad/worksheet.xml"))
    syms = [el.get("symbol") for el in root.xpath(".//*[local-name()='traceStyle']")]
    assert syms == ["circle", "rectangle", "filledTriangle"], syms

    # Native fallback parsing (strip OpenMath XML metadata comment to test native <traceStyle> reader)
    xml_bytes = zipfile.ZipFile(out, "r").read("mathcad/worksheet.xml")
    stripped = etree.fromstring(xml_bytes)
    for node in list(stripped.iter()):
        if isinstance(node, etree._Comment):
            parent = node.getparent()
            if parent is not None:
                parent.remove(node)
    native_out = tmp_path / "native_only_plot.mcdx"
    with zipfile.ZipFile(out, "r") as zin, zipfile.ZipFile(native_out, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename == "mathcad/worksheet.xml":
                zout.writestr(item, etree.tostring(stripped, xml_declaration=True, encoding="UTF-8"))
            else:
                zout.writestr(item, zin.read(item.filename))
    restored = read_mcdx(native_out)
    plt = next(r for r in restored.regions if r.kind == "plot")
    assert [st.get("marker") for st in plt.plot_series_styles] == ["circle", "square", "triangle"]

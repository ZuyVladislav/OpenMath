"""Unit tests for Milestone 38 PR #1: PTC Mathcad Prime 10 native .mcdx export parity
(header FlowDocument, native xyPlot with log-axis bounds, pi/g/rpm unit & constant mapping,
integral/summation boundVars, and Unicode fractional-exponent unit normalization).
"""

from __future__ import annotations

import math
import zipfile

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.exporter import export_mcdx
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet
from openmath.units import get_ureg, normalize_unit_expr


def test_normalize_unit_expr_fractional_unicode_exponents() -> None:
    assert normalize_unit_expr("MPa·m⁰⋅⁵") == "MPa*m**(0.5)"
    assert normalize_unit_expr("cm⁻²") == "cm**(-2)"
    assert normalize_unit_expr("kN·m¹⋅⁵") == "kN*m**(1.5)"
    ureg = get_ureg()
    q = ureg.Quantity(26.049645164097633, normalize_unit_expr("MPa·m⁰⋅⁵")).to("kg * m**(-0.5) * s**(-2)")
    assert math.isclose(float(q.magnitude), 26049645.164097633, rel_tol=1e-9)


def test_mcdx_writer_prime10_header_plot_constants_and_units(tmp_path) -> None:
    ws = Worksheet(
        title="Prime10 Full Archetype",
        regions=[
            Region(id="r1", kind="math", x=15, y=15, expression="m_c := 68 * g"),
            Region(id="r2", kind="math", x=15, y=30, expression="n_r := 960 * rpm"),
            Region(id="r3", kind="math", x=15, y=45, expression="w := 2 * pi * n_r"),
            Region(id="r4", kind="math", x=15, y=60, expression="I_s := integrate(sin(x), x, 0, pi)"),
            Region(id="r5", kind="math", x=15, y=75, expression="S_n := summation(k, k, 1, 10)"),
            Region(
                id="p1",
                kind="plot",
                x=15,
                y=95,
                width=140,
                plot_type="xy",
                plot_title="Bode Log",
                plot_var="f",
                plot_exprs=["1 / (1 + f)"],
                log_x=True,
                log_y=False,
            ),
        ],
    )
    ws.page_settings.gost_frame = True
    ws.page_settings.gost_stamp.title = "Bode & Units"
    ev = evaluate_worksheet(ws)
    out_p = tmp_path / "prime10_full.mcdx"
    exp = export_mcdx(ev, out_p, validate_xsd=True)
    assert exp["valid"] is True

    with zipfile.ZipFile(out_p) as zf:
        hdr = zf.read("mathcad/header.xml").decode("utf-8")
        ws_xml = zf.read("mathcad/worksheet.xml").decode("utf-8")

        # Header must use integer region-id and embedded FlowDocument
        assert 'region-id="0"' in hdr and "header_0" not in hdr
        assert "<FlowDocument " in hdr

        # Constants & units mapped to native Mathcad Prime tokens
        assert ">gm</ml:id>" in ws_xml
        assert ">min</ml:id>" in ws_xml
        assert 'labels="CONSTANT"' in ws_xml and ">π</ml:id>" in ws_xml

        # Integral and summation use Prime 10 boundVars + lowerBound/upperBound
        assert "<ml:integral/>" in ws_xml and "<ml:boundVars>" in ws_xml
        assert "<ml:lowerBound>" in ws_xml and "<ml:upperBound>" in ws_xml

        # Native xyPlot with strictly positive start on log axis
        assert "<xyPlot>" in ws_xml
        assert 'scale-type="logarithmic"' in ws_xml
        assert 'start="1" end="1000"' in ws_xml

    # Lossless plot + summation/integral round-trip in OpenMath reader
    rt = read_mcdx(out_p)
    plots = [r for r in rt.regions if r.kind == "plot"]
    assert len(plots) == 1
    assert plots[0].plot_title == "Bode Log"
    assert plots[0].log_x is True
    assert plots[0].log_y is False
    rt_ev = evaluate_worksheet(rt)
    by_expr = {r.expression.split(":=")[0].strip(): r for r in rt_ev.regions if r.kind == "math" and ":=" in r.expression}
    assert by_expr["S_n"].result is not None and by_expr["S_n"].result.ok
    assert math.isclose(float(by_expr["S_n"].result.value), 55.0, rel_tol=1e-9)
    assert by_expr["I_s"].result is not None and by_expr["I_s"].result.ok
    assert math.isclose(float(by_expr["I_s"].result.value), 2.0, rel_tol=1e-5)

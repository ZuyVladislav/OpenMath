"""Regression unit tests for Pareto Round 2: parametric integral loops, Prime 10 Control MCDX export, and vector calculus fallback."""

from __future__ import annotations

import math
import pathlib
import zipfile

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet


def test_parametric_integral_range_loop_does_not_reuse_stale_cumulative_cache() -> None:
    """Fourier/Legendre/moment integrals with fixed bounds [a, b] and loop-dependent integrand must recompute per index."""
    ws = Worksheet(
        title="Parametric Integral Loop",
        regions=[
            Region(id="m1", kind="math", expression="m := mrange(0, 4)", operator="define"),
            Region(id="v1", kind="math", expression="V[m] := integrate(t**(m), t, 0, 1)", operator="define_eval"),
            Region(id="n1", kind="math", expression="n := mrange(1, 3)", operator="define"),
            Region(id="a1", kind="math", expression="A[n] := integrate(cos(n * x)**2, x, 0, π)", operator="define_eval"),
        ],
    )
    ws.page_settings.precision = 8
    ev = evaluate_worksheet(ws)
    res = {r.id: r.result for r in ev.regions}
    assert res["v1"].ok
    expected_v = [1.0 / (k + 1) for k in range(5)]
    for got, exp in zip(res["v1"].value, expected_v):
        assert math.isclose(float(got), exp, rel_tol=1e-6)

    assert res["a1"].ok
    for got in res["a1"].value:
        assert math.isclose(float(got), math.pi / 2.0, rel_tol=1e-5)


def test_control_mcdx_export_emits_native_math_define_and_lossless_roundtrip(tmp_path: pathlib.Path) -> None:
    """Exported Control regions emit real <math><ml:define> for Prime 10 compatibility and round-trip losslessly in OpenMath."""
    ws = Worksheet(
        title="Control Prime 10 Export",
        regions=[
            Region(
                id="c1",
                kind="control",
                x=15,
                y=15,
                control_type="slider",
                control_var="F_load",
                control_label="Load",
                control_value=40,
                control_unit="kN",
                control_min=10,
                control_max=100,
                control_step=5,
            ),
            Region(
                id="c2",
                kind="control",
                x=15,
                y=40,
                control_type="checkbox",
                control_var="flag_on",
                control_label="Enabled",
                control_value=True,
            ),
            Region(
                id="m1",
                kind="math",
                x=15,
                y=70,
                expression="F_eff := F_load * (1 + 0.25 * flag_on)",
                operator="define_eval",
                result_unit="kN",
            ),
        ],
    )
    out = tmp_path / "controls_prime10.mcdx"
    write_mcdx(ws, out)

    # Verify native <math><ml:define> exists in worksheet.xml so PTC Mathcad Prime 10 evaluates it natively
    with zipfile.ZipFile(out, "r") as zf:
        ws_xml = zf.read("mathcad/worksheet.xml").decode("utf-8")
    assert "<ml:define>" in ws_xml
    assert ">F_load<" in ws_xml
    assert "openmath-control:" in ws_xml

    # Verify lossless round-trip back into OpenMath as kind="control"
    reloaded = read_mcdx(out)
    ctrls = [r for r in reloaded.regions if r.kind == "control"]
    assert len(ctrls) == 2
    assert ctrls[0].control_var == "F_load" and ctrls[0].control_unit == "kN"
    ev = evaluate_worksheet(reloaded)
    m_r = next(r for r in ev.regions if r.kind == "math" and "F_eff" in r.expression)
    assert m_r.result is not None and m_r.result.ok
    assert math.isclose(float(m_r.result.value), 50.0, rel_tol=1e-6)


def test_vector_call_fallback_on_root_user_function() -> None:
    """Calling a 1-arg user function containing `root(...)` on a 1D vector evaluates elementwise with units."""
    ws = Worksheet(
        title="Vector Root Fallback",
        regions=[
            Region(id="r1", kind="math", expression="sq_root(a) := root(x**2 - a, x, 0, 100)", operator="define"),
            Region(id="r2", kind="math", expression="vals := matrix([[4], [9], [16], [25]])", operator="define"),
            Region(id="r3", kind="math", expression="res := sq_root(vals)", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    r3 = next(r for r in ev.regions if r.id == "r3")
    assert r3.result is not None and r3.result.ok
    got = [float(x) for x in r3.result.value]
    assert len(got) == 4
    for g, e in zip(got, [2.0, 3.0, 4.0, 5.0]):
        assert math.isclose(g, e, rel_tol=1e-5)

"""Regression & parity tests for OpenMath v0.9.3 systemic fixes (OM-M49)."""

from __future__ import annotations

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def _eval(regions: list[Region], origin: int = 0) -> Worksheet:
    ws = Worksheet(title="v093_test", regions=regions)
    ws.page_settings.origin = origin
    return evaluate_worksheet(ws)


def test_rpois_and_rexp_and_stateful_seed() -> None:
    ws1 = _eval(
        [
            Region(id="s", kind="math", expression="Seed(123)", operator="eval"),
            Region(id="p", kind="math", expression="rpois(5, 4.0)", operator="eval"),
            Region(id="e", kind="math", expression="rexp(5, 2.0)", operator="eval"),
            Region(id="n", kind="math", expression="rnorm(5, 0, 1)", operator="eval"),
        ]
    )
    ws2 = _eval(
        [
            Region(id="s", kind="math", expression="Seed(123)", operator="eval"),
            Region(id="p", kind="math", expression="rpois(5, 4.0)", operator="eval"),
            Region(id="e", kind="math", expression="rexp(5, 2.0)", operator="eval"),
            Region(id="n", kind="math", expression="rnorm(5, 0, 1)", operator="eval"),
        ]
    )
    ws3 = _eval(
        [
            Region(id="s", kind="math", expression="Seed(999)", operator="eval"),
            Region(id="p", kind="math", expression="rpois(5, 4.0)", operator="eval"),
            Region(id="e", kind="math", expression="rexp(5, 2.0)", operator="eval"),
            Region(id="n", kind="math", expression="rnorm(5, 0, 1)", operator="eval"),
        ]
    )
    for idx in (1, 2, 3):
        assert ws1.regions[idx].result is not None and ws1.regions[idx].result.ok
        assert len(ws1.regions[idx].result.value) == 5
        assert np.allclose(ws1.regions[idx].result.value, ws2.regions[idx].result.value)
        assert not np.allclose(ws1.regions[idx].result.value, ws3.regions[idx].result.value)


def test_program_copy_on_write_and_fast_pint_arithmetic() -> None:
    ws = _eval(
        [
            Region(id="x", kind="math", expression="x := matrix([[1], [2], [3]])", operator="define"),
            Region(
                id="p",
                kind="program",
                program_lang="mathcad",
                program_target="f()",
                program_code="y ← x\ny[0] ← 99\ny",
            ),
            Region(id="y_eval", kind="math", expression="f()", operator="eval"),
            Region(id="x_eval", kind="math", expression="x", operator="eval"),
            Region(
                id="pint_p",
                kind="program",
                program_lang="mathcad",
                program_target="beam_val()",
                program_code="S ← 10 * kN\nL ← 4 * m\ns ← 0 * kN * m\nfor i in mrange(1, 500)\n    s ← s + (S * L - 2 * kN * m) / 2\ns",
            ),
            Region(id="pv", kind="math", expression="beam_val()", operator="eval", result_unit="kN * m"),
        ]
    )
    assert ws.regions[2].result.ok
    assert ws.regions[3].result.ok
    # Alias mutation inside program must not mutate outer worksheet array `x`
    assert float(ws.regions[2].result.value[0]) == pytest.approx(99.0)
    assert float(ws.regions[3].result.value[0][0]) == pytest.approx(1.0)
    # Fast Pint arithmetic matches exact analytical result: 500 * (40 - 2) / 2 = 9500 kN*m
    assert ws.regions[5].result.ok
    assert float(ws.regions[5].result.value) == pytest.approx(9500.0, rel=1e-9)


def test_fast_scalar_fn_and_1d_range_recurrence_rk4() -> None:
    ws = _eval(
        [
            Region(id="n", kind="math", expression="n := 2000", operator="define"),
            Region(id="h", kind="math", expression="h := 1 / n", operator="define"),
            Region(id="f", kind="math", expression="f(x, t) := x", operator="define"),
            Region(id="k1", kind="math", expression="K1(x, h, t) := h * f(x, t)", operator="define"),
            Region(id="k2", kind="math", expression="K2(x, h, t) := h * f(x + 0.5 * K1(x, h, t), t)", operator="define"),
            Region(id="m", kind="math", expression="m := mrange(0, n - 1)", operator="define"),
            Region(id="y0", kind="math", expression="y[0] := 1", operator="define"),
            Region(id="y_loop", kind="math", expression="y[m + 1] := y[m] + K2(y[m], h, 0)", operator="define"),
            Region(id="y_end", kind="math", expression="y[n]", operator="eval"),
        ]
    )
    assert ws.regions[8].result is not None and ws.regions[8].result.ok
    # 2nd-order midpoint/RK2 step for dy/dx = y, y(0) = 1 -> y(1) ~ e
    assert float(ws.regions[8].result.value) == pytest.approx(np.e, rel=1e-5)


def test_fast_scalar_pow_guard_falls_back_cleanly() -> None:
    ws = _eval(
        [
            Region(id="g", kind="math", expression="g(x) := x ** 2 + 1", operator="define"),
            Region(id="v", kind="math", expression="g(3)", operator="eval"),
            Region(id="c", kind="math", expression="h(x) := x ** (1 / 2)", operator="define"),
            Region(id="cv", kind="math", expression="h(-4)", operator="eval"),
        ]
    )
    assert ws.regions[1].result.ok and float(ws.regions[1].result.value) == pytest.approx(10.0)
    # Negative base fractional exponent falls back cleanly from real fast path to complex Mathcad semantics
    assert ws.regions[3].result.ok
    val = ws.regions[3].result.value
    assert isinstance(val, dict) and abs(val["imag"] - 2.0) < 1e-9


def test_undefined_var_matching_unit_subscript_message() -> None:
    ws = _eval(
        [
            Region(id="t_idx", kind="math", expression="T[0]", operator="eval"),
        ]
    )
    res = ws.regions[0].result
    assert res is not None and not res.ok
    assert "Undefined variable or unit: 'T'" in (res.error or "")


def test_maximize_matrix_guess_supported() -> None:
    ws = _eval(
        [
            Region(id="x0", kind="math", expression="x0 := matrix([[0], [0]])", operator="define"),
            Region(id="f", kind="math", expression="f(v) := -((v[0] - 2) ** 2 + (v[1] + 3) ** 2)", operator="define"),
            Region(id="opt", kind="math", expression="Maximize(f, x0)", operator="eval"),
        ]
    )
    res = ws.regions[2].result
    assert res is not None and res.ok
    arr = np.asarray(res.value, dtype=float).ravel()
    assert arr[0] == pytest.approx(2.0, abs=1e-3)
    assert arr[1] == pytest.approx(-3.0, abs=1e-3)


def test_user_var_e_shadows_euler_in_fast_scalar_fn() -> None:
    ws = _eval(
        [
            Region(id="e_def", kind="math", expression="e := 1.602176634e-19", operator="define"),
            Region(id="fn", kind="math", expression="qratio(x) := x / e", operator="define"),
            Region(id="ev", kind="math", expression="qratio(1)", operator="eval"),
        ]
    )
    res = ws.regions[2].result
    assert res is not None and res.ok
    assert float(res.value) == pytest.approx(1.0 / 1.602176634e-19, rel=1e-9)


def test_large_vector_display_truncation_keeps_full_value() -> None:
    ws = _eval(
        [
            Region(id="i", kind="math", expression="i := mrange(0, 26000)", operator="define"),
            Region(id="ev", kind="math", expression="i", operator="eval"),
        ]
    )
    res = ws.regions[1].result
    assert res is not None and res.ok
    assert len(res.value) == 26001
    assert "26001 items" in (res.display_value or "")

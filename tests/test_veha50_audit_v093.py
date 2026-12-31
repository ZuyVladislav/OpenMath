"""Pre-release security, CoW, Pint cache, PRNG, and quadrature audit tests for v0.9.3."""

from __future__ import annotations

import time

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def _eval(regions: list[Region], origin: int = 0) -> Worksheet:
    ws = Worksheet(title="v093_audit", regions=regions)
    ws.page_settings.origin = origin
    return evaluate_worksheet(ws)


def test_cow_cross_call_and_conditional_and_2d_nested_aliasing() -> None:
    ws = _eval(
        [
            Region(
                id="f",
                kind="program",
                program_lang="mathcad",
                program_target="mutate_arg(x)",
                program_code="x[0] ← 99\nx",
            ),
            Region(
                id="g1",
                kind="program",
                program_lang="mathcad",
                program_target="cross_call()",
                program_code="A[0] ← 1\nA[1] ← 2\nB ← mutate_arg(A)\nA[0]",
            ),
            Region(id="r1", kind="math", expression="cross_call()", operator="eval"),
            Region(
                id="g2",
                kind="program",
                program_lang="mathcad",
                program_target="cond_alias()",
                program_code="A[0] ← 1\nA[1] ← 2\nD[0] ← 5\nB ← if_cond(1 > 0, A, D)\nB[0] ← 99\nA[0]",
            ),
            Region(id="r2", kind="math", expression="cond_alias()", operator="eval"),
            Region(
                id="g3",
                kind="program",
                program_lang="mathcad",
                program_target="nested_2d()",
                program_code="A[0] ← 1\nA[1] ← 2\nM[0, 0] ← A\nA[0] ← 99\n(M[0, 0])[0]",
            ),
            Region(id="r3", kind="math", expression="nested_2d()", operator="eval"),
        ]
    )
    assert ws.regions[2].result is not None and ws.regions[2].result.ok
    assert float(ws.regions[2].result.value) == pytest.approx(1.0)
    assert ws.regions[4].result is not None and ws.regions[4].result.ok
    assert float(ws.regions[4].result.value) == pytest.approx(1.0)
    assert ws.regions[6].result is not None and ws.regions[6].result.ok
    assert float(ws.regions[6].result.value) == pytest.approx(1.0)


def test_fast_scalar_pow_dos_and_nested_bigint_prevention() -> None:
    t0 = time.monotonic()
    ws = _eval(
        [
            Region(id="p_huge", kind="math", expression="2 ** (10 ** 9)", operator="eval"),
            Region(id="f1", kind="math", expression="f1(x) := x ** 16", operator="define"),
            Region(id="f2", kind="math", expression="f2(x) := f1(f1(f1(f1(x))))", operator="define"),
            Region(id="f2_ev", kind="math", expression="f2(2)", operator="eval"),
            Region(id="f1_ev", kind="math", expression="f1(2)", operator="eval"),
            Region(id="odd_fn", kind="math", expression="cbrt_mc(x) := x ** (1 / 3)", operator="define"),
            Region(id="odd_ev", kind="math", expression="cbrt_mc(-8)", operator="eval"),
            Region(
                id="prog_pow",
                kind="program",
                program_lang="mathcad",
                program_target="p_overflow()",
                program_code="2 ** 1000000000",
            ),
            Region(id="prog_ev", kind="math", expression="p_overflow()", operator="eval"),
        ]
    )
    elapsed = time.monotonic() - t0
    assert elapsed < 1.0
    assert ws.regions[0].result is not None and not ws.regions[0].result.ok
    assert ws.regions[3].result is not None and not ws.regions[3].result.ok
    assert ws.regions[4].result is not None and ws.regions[4].result.ok
    assert float(ws.regions[4].result.value) == pytest.approx(65536.0)
    assert ws.regions[6].result is not None and ws.regions[6].result.ok
    assert float(ws.regions[6].result.value) == pytest.approx(-2.0, rel=1e-9)
    assert ws.regions[8].result is not None and not ws.regions[8].result.ok


def test_fast_scalar_user_override_builtin_math_not_shadowed() -> None:
    ws = _eval(
        [
            Region(id="s", kind="math", expression="sin(x) := 10 * x", operator="define"),
            Region(id="g", kind="math", expression="g(x) := sin(x) + 1", operator="define"),
            Region(id="gv", kind="math", expression="g(2)", operator="eval"),
            Region(id="lg", kind="math", expression="h(x) := log(x, 2)", operator="define"),
            Region(id="lv", kind="math", expression="h(64)", operator="eval"),
            Region(id="i", kind="math", expression="i := mrange(0, 70)", operator="define"),
            Region(id="y0", kind="math", expression="y[0] := 0", operator="define"),
            Region(id="yl", kind="math", expression="y[i + 1] := y[i] + sin(1)", operator="define"),
            Region(id="yv", kind="math", expression="y[10]", operator="eval"),
        ]
    )
    assert ws.regions[2].result is not None and ws.regions[2].result.ok
    assert float(ws.regions[2].result.value) == pytest.approx(21.0)
    assert ws.regions[4].result is not None and ws.regions[4].result.ok
    assert float(ws.regions[4].result.value) == pytest.approx(6.0)
    assert ws.regions[8].result is not None and ws.regions[8].result.ok
    assert float(ws.regions[8].result.value) == pytest.approx(100.0)


def test_compiled_1d_range_loop_index_rounding_and_oom_guard() -> None:
    ws = _eval(
        [
            Region(id="x", kind="math", expression="x := mrange(0, 100)", operator="define"),
            Region(id="i1", kind="math", expression="i1 := mrange(0, 10)", operator="define"),
            Region(id="a0", kind="math", expression="a[0] := 0", operator="define"),
            Region(id="al", kind="math", expression="a[i1 + 1] := a[i1] + x[round(0.6 * i1)]", operator="define"),
            Region(id="av", kind="math", expression="a[10]", operator="eval"),
            Region(id="i2", kind="math", expression="i2 := mrange(0, 70)", operator="define"),
            Region(id="b0", kind="math", expression="b[0] := 0", operator="define"),
            Region(id="bl", kind="math", expression="b[i2 + 1] := b[i2] + x[round(0.6 * i2)]", operator="define"),
            Region(id="bv", kind="math", expression="b[10]", operator="eval"),
            Region(id="bad", kind="math", expression="z[i2 * 100000000] := 1", operator="define"),
            Region(id="bad_frac", kind="math", expression="c[0] := 0", operator="define"),
            Region(id="bad_frac_loop", kind="math", expression="c[i2 + 1] := c[i2] + x[0.6 * i2]", operator="define"),
        ]
    )
    assert ws.regions[4].result is not None and ws.regions[4].result.ok
    assert ws.regions[8].result is not None and ws.regions[8].result.ok
    assert float(ws.regions[8].result.value) == pytest.approx(float(ws.regions[4].result.value))
    assert ws.regions[9].result is not None and not ws.regions[9].result.ok
    assert ws.regions[11].result is not None and not ws.regions[11].result.ok


def test_prng_runif_seed_and_rexp_no_memo_or_vec_duplication() -> None:
    def _run_seed(seed_val: int) -> Worksheet:
        return _eval(
            [
                Region(id="s", kind="math", expression=f"Seed({seed_val})", operator="eval"),
                Region(id="u", kind="math", expression="runif(6, -2.0, 5.0)", operator="eval"),
            ]
        )

    w1 = _run_seed(77)
    w2 = _run_seed(77)
    w3 = _run_seed(88)
    assert w1.regions[1].result is not None and w1.regions[1].result.ok
    assert np.allclose(w1.regions[1].result.value, w2.regions[1].result.value)
    assert not np.allclose(w1.regions[1].result.value, w3.regions[1].result.value)

    ws_rng = _eval(
        [
            Region(id="s", kind="math", expression="Seed(42)", operator="eval"),
            Region(id="f", kind="math", expression="f(r) := (rexp(1, r))[0]", operator="define"),
            Region(id="a", kind="math", expression="f(2.0)", operator="eval"),
            Region(id="b", kind="math", expression="f(2.0)", operator="eval"),
            Region(id="i", kind="math", expression="i := mrange(0, 40)", operator="define"),
            Region(id="y", kind="math", expression="y[i] := (rexp(1, 2.0))[0]", operator="define"),
            Region(id="yv", kind="math", expression="y", operator="eval"),
            Region(id="bad_r", kind="math", expression="rexp(5, -1.0)", operator="eval"),
            Region(id="bad_m", kind="math", expression="rpois(10000000, 2.0)", operator="eval"),
        ]
    )
    assert ws_rng.regions[2].result.ok and ws_rng.regions[3].result.ok
    assert float(ws_rng.regions[2].result.value) != float(ws_rng.regions[3].result.value)
    arr_y = np.asarray(ws_rng.regions[6].result.value, dtype=float)
    assert len(np.unique(arr_y)) == 41
    assert not ws_rng.regions[7].result.ok
    assert not ws_rng.regions[8].result.ok


def test_maximize_quadratic_matrix_form_1x1() -> None:
    ws = _eval(
        [
            Region(id="A", kind="math", expression="A := matrix([[-2, 0], [0, -2]])", operator="define"),
            Region(id="b", kind="math", expression="b := matrix([[4], [-6]])", operator="define"),
            Region(id="x0", kind="math", expression="x0 := matrix([[0], [0]])", operator="define"),
            Region(
                id="f",
                kind="math",
                expression="f(v) := 0.5 * transpose(v) * A * v + transpose(b) * v",
                operator="define",
            ),
            Region(id="opt", kind="math", expression="Maximize(f, x0)", operator="eval"),
        ]
    )
    res = ws.regions[4].result
    assert res is not None and res.ok
    vec = np.asarray(res.value, dtype=float).ravel()
    assert vec[0] == pytest.approx(2.0, abs=1e-3)
    assert vec[1] == pytest.approx(-3.0, abs=1e-3)


def test_prog_integrate_adaptive_gl8_and_pint_offset_safety() -> None:
    ws = _eval(
        [
            Region(
                id="p_sing",
                kind="program",
                program_lang="mathcad",
                program_target="int_sing()",
                program_code="integrate(1 / sqrt(x), x, 0, 1)",
            ),
            Region(id="r_sing", kind="math", expression="int_sing()", operator="eval"),
            Region(
                id="p_step",
                kind="program",
                program_lang="mathcad",
                program_target="int_step()",
                program_code="integrate(if_cond(x < 0.31, 10, 0), x, 0, 1)",
            ),
            Region(id="r_step", kind="math", expression="int_step()", operator="eval"),
            Region(
                id="p_osc",
                kind="program",
                program_lang="mathcad",
                program_target="int_osc()",
                program_code="integrate(sin(100 * x), x, 0, 1)",
            ),
            Region(id="r_osc", kind="math", expression="int_osc()", operator="eval"),
            Region(
                id="p_temp",
                kind="program",
                program_lang="mathcad",
                program_target="dt_c()",
                program_code="Q(20, 'degC') - Q(10, 'degC')",
            ),
            Region(id="r_temp", kind="math", expression="dt_c()", operator="eval", result_unit="K"),
        ]
    )
    assert ws.regions[1].result.ok and float(ws.regions[1].result.value) == pytest.approx(2.0, rel=1e-3)
    assert ws.regions[3].result.ok and float(ws.regions[3].result.value) == pytest.approx(3.1, rel=1e-3)
    assert ws.regions[5].result.ok and float(ws.regions[5].result.value) == pytest.approx(
        (1.0 - float(np.cos(100.0))) / 100.0, abs=1e-6
    )
    assert ws.regions[7].result.ok and float(ws.regions[7].result.value) == pytest.approx(10.0, rel=1e-9)

"""Веха 15: инкрементальный пересчёт 200+ формул (< 50 мс) и Verification Book 150/150."""

from __future__ import annotations

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.incremental import IncrementalEvaluator
from openmath.models import Region, Worksheet
from openmath.verification import run_verification_benchmarks


def _build_large_sheet(n_formulas: int = 240, base_load: float = 100.0) -> Worksheet:
    regions: list[Region] = [
        Region(id="in_F", kind="math", x=10, y=10, expression=f"F_in := {base_load} kN"),
        Region(id="in_L", kind="math", x=10, y=35, expression="L_in := 4 m"),
        Region(id="dep_M", kind="math", x=10, y=60, expression="M_0 := F_in * L_in / 4", result_unit="kN*m"),
        Region(id="dep_s", kind="math", x=10, y=85, expression="sig_0 := M_0 / 0.001 m^3", result_unit="MPa"),
    ]
    y = 115.0
    # 236 независимых инженерных расчётов, которые не зависят от F_in
    for i in range(1, n_formulas - 3):
        regions.append(
            Region(
                id=f"c_{i}",
                kind="math",
                x=10,
                y=y,
                expression=f"k_{i} := ({i} + 1) * 1.25 * sqrt({i} + 3)",
            )
        )
        y += 22.0
    return Worksheet(title="VEHA15_PERF_240", regions=regions)


def test_incremental_evaluator_240_formulas_under_50ms_and_exact():
    inc = IncrementalEvaluator()
    ws1 = _build_large_sheet(n_formulas=240, base_load=100.0)
    out1 = inc.evaluate(ws1)
    assert inc.last_stats["mode"] == "full"
    assert inc.last_stats["evaluated_count"] == 240

    # Изменяем 1 входной параметр F_in: 100 kN -> 150 kN
    ws2 = _build_large_sheet(n_formulas=240, base_load=150.0)
    out2 = inc.evaluate(ws2)
    stats = inc.last_stats
    assert stats["mode"] == "incremental"
    assert stats["evaluated_count"] == 3  # только in_F, dep_M, dep_s
    assert stats["skipped_count"] == 237
    assert stats["elapsed_ms"] < 50.0, f"Incremental eval took {stats['elapsed_ms']:.2f} ms (>= 50 ms)"

    # Сверка точности с полным пересчётом
    full2 = evaluate_worksheet(ws2)
    for rid in ("dep_M", "dep_s", "c_100", "c_200"):
        r_inc = next(r for r in out2.regions if r.id == rid)
        r_full = next(r for r in full2.regions if r.id == rid)
        assert r_inc.result is not None and r_inc.result.ok
        assert r_full.result is not None and r_full.result.ok
        assert r_inc.result.value == pytest.approx(r_full.result.value, rel=1e-9)

    # Повторный прогон без изменений — cache_hit
    out3 = inc.evaluate(ws2)
    assert inc.last_stats["mode"] == "cache_hit"
    assert inc.last_stats["evaluated_count"] == 0
    assert len(out3.regions) == 240

    # Проверка, что значения действительно пересчитались (100 -> 150 kN => 100 -> 150 kN*m)
    m1 = next(r for r in out1.regions if r.id == "dep_M").result.value
    m2 = next(r for r in out2.regions if r.id == "dep_M").result.value
    assert float(m1) == pytest.approx(100.0, rel=1e-6)
    assert float(m2) == pytest.approx(150.0, rel=1e-6)


def test_verification_book_reaches_150_passing_cases():
    rep = run_verification_benchmarks()
    assert rep.total_cases >= 150, f"Expected >= 150 cases, got {rep.total_cases}"
    failed = [c for c in rep.cases if not c.passed]
    assert not failed, f"Failed verification cases: {[(c.id, c.expected, c.computed, c.rel_error_pct) for c in failed]}"
    assert rep.ok is True
    assert rep.passed_cases == rep.total_cases
    assert rep.max_rel_error_pct <= 0.1

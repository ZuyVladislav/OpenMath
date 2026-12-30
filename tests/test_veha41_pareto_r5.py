"""Unit tests for Milestone 41 Pareto Round 5 fixes:
- O(n) prefix-sum fast path for `T[i] := summation(f(j), j, lo, i)`
- Plot rendering respects worksheet heavy deadline budget (zero timeouts)
"""

from __future__ import annotations

import math
import time

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_prefix_summation_o_n_speed_and_accuracy():
    t0 = time.monotonic()
    ws = Worksheet(
        title="prefix_sum_test",
        regions=[
            Region(id="r1", kind="math", expression="n := 1000", operator="eval", x=10, y=20),
            Region(id="r2", kind="math", expression="i := mrange(1, n)", operator="eval", x=10, y=50),
            Region(id="r3", kind="math", expression="t[i] := i * 0.5", operator="eval", x=10, y=80),
            Region(id="r4", kind="math", expression="T[i] := summation(t[j], j, 1, i)", operator="eval", x=10, y=110),
            Region(id="r5", kind="math", expression="T[100]", operator="eval", x=10, y=140),
            Region(id="r6", kind="math", expression="T[1000]", operator="eval", x=10, y=170),
        ],
    )
    ws.page_settings.origin = 1
    out = evaluate_worksheet(ws)
    dt = time.monotonic() - t0
    assert dt < 1.5, f"Prefix summation too slow: {dt:.2f}s"
    assert out.regions[4].result is not None and out.regions[4].result.ok
    assert out.regions[5].result is not None and out.regions[5].result.ok
    assert math.isclose(float(out.regions[4].result.value), 0.5 * 100 * 101 / 2.0, rel_tol=1e-6)
    assert math.isclose(float(out.regions[5].result.value), 0.5 * 1000 * 1001 / 2.0, rel_tol=1e-6)


def test_vectorized_range_eval_table_speed():
    t0 = time.monotonic()
    ws = Worksheet(
        title="vec_range_eval",
        regions=[
            Region(id="r1", kind="math", expression="i := mrange(0, 5000)", operator="eval", x=10, y=20),
            Region(id="r2", kind="math", expression="d[i] := (i + 3) * 0.1 * nm", operator="eval", x=10, y=50),
            Region(id="r3", kind="math", expression="T(x) := 1000 * K * (1 - 0.1 * nm / x)", operator="eval", x=10, y=80),
            Region(id="r4", kind="math", expression="dT(x) := diff(T(x), x, x, 1)", operator="eval", x=10, y=110),
            Region(id="r5", kind="math", expression="dT(d[i])", operator="eval", x=10, y=140),
        ],
    )
    out = evaluate_worksheet(ws)
    dt = time.monotonic() - t0
    assert dt < 1.5, f"Vectorized range evaluation table too slow: {dt:.2f}s"
    assert out.regions[4].result is not None and out.regions[4].result.ok


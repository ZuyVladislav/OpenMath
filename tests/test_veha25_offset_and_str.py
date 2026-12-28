"""Unit tests for milestone 25 offset-unit vectors, str2vec/vec2str, and symbolic substitute chaining."""

from __future__ import annotations

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_offset_unit_applied_to_vector_and_averaged() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression='t1 := matrix([[100], [120]]) * __om_unit__("degF")'),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression='t2 := matrix([[140], [160]]) * __om_unit__("degF")'),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="(t1 + t2) / 2", result_unit="degF"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[2].result.ok
    vals = ev.regions[2].result.value
    assert abs(float(vals[0][0]) - 120.0) < 1e-5
    assert abs(float(vals[1][0]) - 140.0) < 1e-5


def test_str2vec_and_vec2str_roundtrip() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression='v := str2vec("OpenMath")'),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="v[0]"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="vec2str(v)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - ord("O")) < 1e-9
    assert ev.regions[2].result.ok
    assert ev.regions[2].result.value == "OpenMath"


def test_chained_implicit_substitute_and_boolean_false_solve_guard() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="r := (K + b) -> substitute, K == 4 -> b == 2, float, 5"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="r"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="f := 0.3"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="exp(f) == 2 -> solve, b"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 6.0) < 1e-6
    assert ev.regions[3].result.ok


def test_lbm_and_gm_unit_aliases() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression='ρ := 8.24 * (lbm) / (gal)'),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression='ρ / (__om_unit__("lb") / __om_unit__("gal"))'),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression='m := 1000 * gm'),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression='m / __om_unit__("kg")'),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok and abs(float(ev.regions[1].result.value) - 8.24) < 1e-6
    assert ev.regions[3].result.ok and abs(float(ev.regions[3].result.value) - 1.0) < 1e-6


def test_polyfitc_preserves_units_with_offset_temperature() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression='tx := matrix([[40], [60], [80], [100]]) * __om_unit__("degF")'),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression='cp := matrix([[4200], [4190], [4182], [4180]]) * (__om_unit__("J") / (__om_unit__("kg") * __om_unit__("K")))'),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="cf := polyfitc(tx, cp, 2)"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="fcp(T) := cf[3, 1] * T**2 + cf[2, 1] * T + cf[1, 1]"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression='fcp(80 * __om_unit__("degF"))', result_unit="J/(kg*K)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[4].result.ok
    assert abs(float(ev.regions[4].result.value) - 4182.0) < 2.0

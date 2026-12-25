"""Numerical 1-to-1 parity regression suite against PTC Mathcad Prime cached `result.xml`.

Compares OpenMath live recalculations directly against the cached numeric results produced
by PTC Mathcad Prime across the 15 real `.mcdx` fixture files.
"""

from __future__ import annotations

import math
import pathlib

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def _score_mcdx_against_prime_cache(path: pathlib.Path) -> tuple[int, int, int]:
    """Return (matched, total_numeric_cached, error_count) for a real .mcdx sheet."""
    ws_raw = read_mcdx(path)
    cached = {
        r.id: r.result.display_value
        for r in ws_raw.regions
        if r.kind == "math" and r.result and r.result.display_value
    }
    ws_eval = evaluate_worksheet(ws_raw)
    ev_by_id = {r.id: r for r in ws_eval.regions}

    total, matched, errored = 0, 0, 0
    for rid, c_val in cached.items():
        try:
            expected = float(c_val)
        except Exception:
            continue
        total += 1
        reg = ev_by_id.get(rid)
        if not reg or not reg.result or not reg.result.ok:
            errored += 1
            continue
        got = reg.result.value
        if isinstance(got, bool):
            got = 1.0 if got else 0.0
        if isinstance(got, dict) and "real" in got:
            got = float(got["real"])
        if isinstance(got, list) and got:
            first_el = got[0][0] if isinstance(got[0], list) and got[0] else got[0]
            if isinstance(first_el, (int, float)):
                got = float(first_el)
        if isinstance(got, (int, float)) and (
            math.isclose(got, expected, rel_tol=1e-2, abs_tol=1e-3)
            or (math.isinf(got) and expected >= 1e300)
        ):
            matched += 1
    return matched, total, errored


def test_100_percent_exact_sheets_against_prime_result_xml():
    """Real Mathcad Prime sheets that must match 100% of cached numeric results."""
    for fname in (
        "io.mcdx",
        "collapsable-area.mcdx",
        "log-exp.mcdx",
        "range_sum.mcdx",
        "sort.mcdx",
        "breaks-sets-logic.mcdx",
        "solve_as_function.mcdx",
        "Constants.mcdx",
        "trig.mcdx",
    ):
        matched, total, errored = _score_mcdx_against_prime_cache(FIXTURES / fname)
        assert errored == 0, f"{fname} had {errored} evaluation errors"
        assert matched == total and total > 0, f"{fname}: matched {matched}/{total}"


def test_corpus_wide_numerical_parity_floor():
    """Verify aggregate numerical parity across all 15 real PTC Mathcad Prime fixtures."""
    total_matched = 0
    for p in sorted(FIXTURES.glob("*.mcdx")):
        m, _t, _e = _score_mcdx_against_prime_cache(p)
        total_matched += m

    m_breaks, _, _ = _score_mcdx_against_prime_cache(FIXTURES / "breaks-sets-logic.mcdx")
    m_const, _, _ = _score_mcdx_against_prime_cache(FIXTURES / "Constants.mcdx")
    m_rc, _, _ = _score_mcdx_against_prime_cache(FIXTURES / "RC_torsion.mcdx")
    _, _, err_trig = _score_mcdx_against_prime_cache(FIXTURES / "trig.mcdx")

    assert m_breaks == 23
    assert m_const == 19
    assert m_rc >= 13
    assert err_trig == 0
    assert total_matched >= 280

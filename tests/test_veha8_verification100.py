"""Веха 8: тест Верификационной книги 100/100 эталонных задач ГОСТ/СП/ISO."""

from __future__ import annotations

from openmath.verification import run_verification_benchmarks


def test_verification_book_reaches_100_passing_cases() -> None:
    rep = run_verification_benchmarks()
    assert rep.total_cases >= 100, f"Expected >= 100 cases, got {rep.total_cases}"
    failed = [c for c in rep.cases if not c.passed]
    assert not failed, f"Failed verification cases: {[(c.id, c.expected, c.computed, c.rel_error_pct) for c in failed]}"
    assert rep.ok is True
    assert rep.passed_cases == rep.total_cases
    assert rep.max_rel_error_pct <= 0.1

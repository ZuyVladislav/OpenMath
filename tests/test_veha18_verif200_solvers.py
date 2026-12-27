"""Milestone 18 tests: Verification Book 200/200, stiff ODEs (Radau/BDF/DOP853) and constrained Minimize/Maximize with units."""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.ode_signals_pro import ode_solve_ivp
from openmath.models import Region, Worksheet
from openmath.verification import run_verification_benchmarks


def test_verification_book_reaches_200_passing_cases() -> None:
    rep = run_verification_benchmarks()
    assert rep.total_cases >= 200
    assert rep.passed_cases == rep.total_cases, [c.model_dump() for c in rep.cases if not c.passed]
    assert rep.ok is True
    assert rep.max_rel_error_pct <= 0.05


def test_ode_solve_ivp_stiff_and_dop853_accuracy() -> None:
    # Robertson-like linear stiff system: y' = -500*(y - 1), y(0) = 0
    for method in ("RK45", "DOP853", "Radau", "BDF"):
        sol = ode_solve_ivp(lambda _t, y: -500.0 * (y - 1.0), 0.0, 0.0, 0.01, method=method, n_points=21)
        assert sol.shape == (21, 2)
        assert np.all(np.isfinite(sol))
        expected = 1.0 - math.exp(-5.0)
        assert math.isclose(float(sol[-1, 1]), expected, rel_tol=2e-3), f"{method}: {sol[-1, 1]} vs {expected}"


def test_constrained_minimize_and_maximize_with_units() -> None:
    # Minimize beam cross-section area b*h subject to section modulus b*h^2/6 >= 200 cm^3 and h <= 240 mm
    ws_min = Worksheet(
        title="Min Area Beam",
        regions=[
            Region(
                id="sb1",
                kind="solve",
                solve_mode="minimize",
                objective="b * h",
                guesses={"b": "80 mm", "h": "200 mm"},
                constraints=["b * h^2 / 6 >= 200 cm^3", "h <= 240 mm", "b >= 20 mm"],
                targets=["b", "h"],
                target_units={"b": "mm", "h": "mm"},
            )
        ],
    )
    out = evaluate_worksheet(ws_min)
    sb = out.regions[0].result
    assert sb is not None and sb.ok, sb
    assert sb.solved_variables is not None
    h_mm = float(sb.solved_variables["h"]["value"])
    b_mm = float(sb.solved_variables["b"]["value"])
    assert math.isclose(h_mm, 240.0, rel_tol=1e-2)
    assert math.isclose(b_mm * h_mm**2 / 6.0 / 1000.0, 200.0, rel_tol=1e-2)

    # Maximize rectangle area subject to perimeter 2*(w + d) = 12 m
    ws_max = Worksheet(
        title="Max Area Rect",
        regions=[
            Region(
                id="sb2",
                kind="solve",
                solve_mode="maximize",
                objective="w * d",
                guesses={"w": "2 m", "d": "4 m"},
                constraints=["2 * (w + d) = 12 m"],
                targets=["w", "d"],
                target_units={"w": "m", "d": "m"},
            )
        ],
    )
    out2 = evaluate_worksheet(ws_max)
    sb2 = out2.regions[0].result
    assert sb2 is not None and sb2.ok, sb2
    assert sb2.solved_variables is not None
    assert math.isclose(float(sb2.solved_variables["w"]["value"]), 3.0, rel_tol=1e-3)
    assert math.isclose(float(sb2.solved_variables["d"]["value"]), 3.0, rel_tol=1e-3)

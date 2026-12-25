"""Tests for Solve Blocks (Given/Find/Minimize) and Mathcad/Python program blocks."""

from __future__ import annotations

import math

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_solve_block_find_with_units():
    # Find required rectangular beam height h so that sigma = 6*M/(b*h^2) = 160 MPa
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="M := 20 kN*m", operator="define"),
            Region(id="r2", kind="math", y=20, expression="b := 80 mm", operator="define"),
            Region(id="r3", kind="math", y=30, expression="sigma_adm := 160 MPa", operator="define"),
            Region(
                id="s1",
                kind="solve",
                y=45,
                solve_mode="find",
                guesses={"h": "100 mm"},
                constraints=["6 * M / (b * h^2) = sigma_adm"],
                targets=["h"],
                target_units={"h": "mm"},
            ),
            Region(id="r4", kind="math", y=80, expression="check_sigma := 6 * M / (b * h^2)", operator="define_eval", result_unit="MPa"),
        ]
    )
    res = evaluate_worksheet(ws)
    s1 = next(r for r in res.regions if r.id == "s1")
    chk = next(r for r in res.regions if r.id == "r4")

    assert s1.result and s1.result.ok
    # h = sqrt(6 * 20000 / (0.08 * 160e6)) = 0.09682458 m = 96.8246 mm
    assert math.isclose(s1.result.solved_variables["h"]["value"], 96.8246, rel_tol=1e-3)
    assert chk.result and chk.result.ok
    assert math.isclose(chk.result.value, 160.0, rel_tol=1e-3)


def test_solve_block_system_of_equations():
    ws = Worksheet(
        regions=[
            Region(
                id="s1",
                kind="solve",
                y=20,
                solve_mode="find",
                guesses={"x": "1", "y": "1"},
                constraints=["x + y = 10", "2*x - y = 5"],
                targets=["x", "y"],
            )
        ]
    )
    res = evaluate_worksheet(ws)
    s1 = res.regions[0].result
    assert s1 and s1.ok
    assert math.isclose(s1.solved_variables["x"]["value"], 5.0, rel_tol=1e-4)
    assert math.isclose(s1.solved_variables["y"]["value"], 5.0, rel_tol=1e-4)


def test_solve_block_minimize():
    ws = Worksheet(
        regions=[
            Region(
                id="s1",
                kind="solve",
                y=20,
                solve_mode="minimize",
                guesses={"x": "0"},
                objective="(x - 3)^2 + 4",
                constraints=["x >= 1"],
                targets=["x"],
            )
        ]
    )
    res = evaluate_worksheet(ws)
    s1 = res.regions[0].result
    assert s1 and s1.ok
    assert math.isclose(s1.solved_variables["x"]["value"], 3.0, rel_tol=1e-3)


def test_mathcad_program_block_and_python_block():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="d_calc := 42 mm", operator="define"),
            Region(
                id="p1",
                kind="program",
                y=30,
                program_lang="mathcad",
                program_target="d_std",
                program_result_unit="mm",
                program_code=(
                    "d_mm ← d_calc.to('mm').magnitude\n"
                    "if d_mm <= 30\n"
                    "    return 30 * mm\n"
                    "else if d_mm <= 45\n"
                    "    return 45 * mm\n"
                    "else\n"
                    "    return 50 * mm\n"
                ),
            ),
            Region(
                id="p2",
                kind="program",
                y=70,
                program_lang="python",
                program_target="total_sum",
                program_code=(
                    "acc = 0\n"
                    "for i in range(1, 6):\n"
                    "    acc += i * 2\n"
                    "total_sum = acc\n"
                ),
            ),
        ]
    )
    res = evaluate_worksheet(ws)
    p1 = next(r for r in res.regions if r.id == "p1")
    p2 = next(r for r in res.regions if r.id == "p2")

    assert p1.result and p1.result.ok
    assert math.isclose(p1.result.value, 45.0, rel_tol=1e-6)
    assert p1.result.unit == "mm"
    assert p2.result and p2.result.ok
    assert math.isclose(p2.result.value, 30.0, rel_tol=1e-9)


def test_program_block_sandbox_rejects_unsafe_code():
    ws = Worksheet(
        regions=[
            Region(
                id="p_bad",
                kind="program",
                y=10,
                program_lang="python",
                program_target="x",
                program_code="import os\nx = 1\n",
            )
        ]
    )
    res = evaluate_worksheet(ws)
    p_bad = res.regions[0].result
    assert p_bad and not p_bad.ok
    assert "Disallowed" in (p_bad.error or "")

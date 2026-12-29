"""Unit tests for Milestone 38 PR #2: real-world .mcdx/.xmcd corpus parity fixes
(zero-magnitude Quantity absorption, % unitOverride scaling, Angstrom/pci units,
2D range-indexed program targets with dynamic ORIGIN, complex matrix det/inv/lsolve,
small-step eV mrange, inline math inside .xmcd text paragraphs, and parametric solve-block guesses).
"""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.xmcd.reader import parse_xmcd_xml


def test_zero_magnitude_quantity_absorption_and_percent_unit() -> None:
    ws = Worksheet(
        title="Zero Quantity & Percent",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="beta := 0.5 / m"),
            Region(id="r2", kind="math", x=10, y=20, expression="Z := 0"),
            Region(id="r3", kind="math", x=10, y=30, expression="c_val := cos(beta * Z) + exp(-(beta * Z))"),
            Region(id="r4", kind="math", x=10, y=40, expression="fy := 400 * MPa"),
            Region(id="r5", kind="math", x=10, y=50, expression="Pc := 0 * N"),
            Region(id="r6", kind="math", x=10, y=60, expression="f_eff := fy - Pc", result_unit="MPa"),
            Region(id="r7", kind="math", x=10, y=70, expression="ratio := (77.94 * MPa) / (100 * MPa)", result_unit="%"),
            Region(id="r8", kind="math", x=10, y=80, expression="ratio2 := 0.8118", result_unit="0.01"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r3"].result and by_id["r3"].result.ok
    assert math.isclose(float(by_id["r3"].result.value), 2.0, rel_tol=1e-9)
    assert by_id["r6"].result and by_id["r6"].result.ok
    assert math.isclose(float(by_id["r6"].result.value), 400.0, rel_tol=1e-9)
    assert by_id["r7"].result and by_id["r7"].result.ok
    assert math.isclose(float(by_id["r7"].result.value), 77.94, rel_tol=1e-6)
    assert by_id["r7"].result.unit == "%"
    assert by_id["r8"].result and by_id["r8"].result.ok
    assert math.isclose(float(by_id["r8"].result.value), 81.18, rel_tol=1e-6)
    assert by_id["r8"].result.unit == "%"


def test_2d_program_target_with_dynamic_origin_and_complex_linalg() -> None:
    ws = Worksheet(
        title="2D Program Origin & Complex Linalg",
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="ORIGIN := 1"),
            Region(id="r1", kind="math", x=10, y=20, expression="n := mrange(1, 3)"),
            Region(id="r2", kind="math", x=10, y=30, expression="m := mrange(1, 3)"),
            Region(
                id="r3",
                kind="program",
                x=10,
                y=40,
                program_target="M[n, m]",
                program_code="if (n == m)\n    (3 * n + 0.1)\nelse\n    (2 * n + m)",
            ),
            Region(id="r4", kind="math", x=10, y=60, expression="dM := det(M)"),
            Region(id="r5", kind="math", x=10, y=75, expression="Z := matrix([[4 + 2j, 1], [1, 3 - 1j]])"),
            Region(id="r6", kind="math", x=10, y=90, expression="dZ := det(Z)"),
            Region(id="r7", kind="math", x=10, y=105, expression="Zinv := (Z)**(-1)"),
            Region(id="r8", kind="math", x=10, y=120, expression="x_c := lsolve(Z, matrix([[1], [0]]))"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r4"].result and by_id["r4"].result.ok
    expected_M = np.array([[3.1, 4.0, 5.0], [5.0, 6.1, 7.0], [7.0, 8.0, 9.1]])
    assert math.isclose(float(by_id["r4"].result.value), float(np.linalg.det(expected_M)), rel_tol=1e-6)
    assert by_id["r6"].result and by_id["r6"].result.ok
    assert math.isclose(float(by_id["r6"].result.value["real"]), 13.0, rel_tol=1e-9)
    assert math.isclose(float(by_id["r6"].result.value["imag"]), 2.0, rel_tol=1e-9)
    assert by_id["r7"].result and by_id["r7"].result.ok
    assert by_id["r8"].result and by_id["r8"].result.ok


def test_small_step_ev_mrange_and_engineering_units_angstrom_pci_mu0() -> None:
    ws = Worksheet(
        title="Small-step mrange & Units",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="E_g := 1.43 * eV"),
            Region(id="r2", kind="math", x=10, y=20, expression="E_arr := mrange(E_g, 1.53 * eV, E_g + 0.01 * eV)"),
            Region(id="r3", kind="math", x=10, y=30, expression="n_pts := length(E_arr)"),
            Region(id="r4", kind="math", x=10, y=40, expression="d0 := 5 * Angstrom", result_unit="nm"),
            Region(id="r5", kind="math", x=10, y=50, expression="k_sub := 100 * pci", result_unit="kgf / cm**3"),
            Region(id="r6", kind="math", x=10, y=60, expression="m0 := μ_0", result_unit="H / m"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r3"].result and by_id["r3"].result.ok
    assert int(round(float(by_id["r3"].result.value))) == 11
    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 0.5, rel_tol=1e-6)
    assert by_id["r5"].result and by_id["r5"].result.ok
    assert math.isclose(float(by_id["r5"].result.value), 2.76799, rel_tol=1e-4)
    assert by_id["r6"].result and by_id["r6"].result.ok
    assert math.isclose(float(by_id["r6"].result.value), 4e-7 * math.pi, rel_tol=1e-6)


def test_xmcd_inline_math_in_text_and_parametric_solve_guess() -> None:
    xmcd_xml = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet30" xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="10" top="10" width="300" height="20">
      <text><p>Design strength <region region-id="2" left="100" top="10"><math><ml:define><ml:id>fck</ml:id><ml:real>240</ml:real></ml:define></math></region> MPa</p></text>
    </region>
    <region region-id="3" left="10" top="40" width="120" height="20">
      <math><ml:eval><ml:apply><ml:mult/><ml:real>0.5</ml:real><ml:id>fck</ml:id></ml:apply></ml:eval></math>
    </region>
  </regions>
</worksheet>"""
    ws = parse_xmcd_xml(xmcd_xml)
    ev = evaluate_worksheet(ws)
    eval_regs = [r for r in ev.regions if r.kind == "math" and r.operator == "eval"]
    assert len(eval_regs) == 1
    assert eval_regs[0].result and eval_regs[0].result.ok
    assert math.isclose(float(eval_regs[0].result.value), 120.0, rel_tol=1e-9)

    # Parametric solve block must use passed argument as guess rather than static prior guess
    ws_sb = Worksheet(
        title="Parametric Solve Guess",
        regions=[
            Region(id="g0", kind="math", x=10, y=10, expression="x := 1"),
            Region(
                id="sb1",
                kind="solve",
                x=10,
                y=25,
                solve_mode="find",
                solve_func_name="froot",
                solve_func_params=["x"],
                targets=["x"],
                guesses={"x": "1"},
                constraints=["(x - 2) * (x - 10) = 0"],
            ),
            Region(id="e1", kind="math", x=10, y=45, expression="r1 := froot(1.5)"),
            Region(id="e2", kind="math", x=10, y=60, expression="r2 := froot(11)"),
        ],
    )
    ev_sb = evaluate_worksheet(ws_sb)
    by_id = {r.id: r for r in ev_sb.regions}
    assert by_id["e1"].result and by_id["e1"].result.ok
    assert math.isclose(float(by_id["e1"].result.value), 2.0, rel_tol=1e-5)
    assert by_id["e2"].result and by_id["e2"].result.ok
    assert math.isclose(float(by_id["e2"].result.value), 10.0, rel_tol=1e-5)

    # Overdetermined equality Solve Block (M > N, e.g. Markov stationary balance + normalization)
    ws_ov = Worksheet(
        title="Overdetermined Markov Solve",
        regions=[
            Region(
                id="sb_ov",
                kind="solve",
                x=10,
                y=10,
                solve_mode="find",
                targets=["p0", "p1", "p2"],
                guesses={"p0": "0", "p1": "0", "p2": "0"},
                constraints=[
                    "0.5 * p0 - 0.5 * p1 = 0",
                    "0.5 * p1 - 0.5 * p2 = 0",
                    "0.5 * p2 - 0.5 * p0 = 0",
                    "p0 + p1 + p2 = 1",
                ],
            ),
            Region(id="e_p0", kind="math", x=10, y=40, expression="p0"),
        ],
    )
    ev_ov = evaluate_worksheet(ws_ov)
    by_ov = {r.id: r for r in ev_ov.regions}
    assert by_ov["e_p0"].result and by_ov["e_p0"].result.ok
    assert math.isclose(float(by_ov["e_p0"].result.value), 1.0 / 3.0, rel_tol=1e-6)

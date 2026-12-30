"""Unit tests for Milestone 42 Pareto Round 1 fixes:
- Constant Euler `e_const` preserved when user defines variable `e` in .mcdx
- Lowercase `odesolve` / `pdesolve` / `minerr` inside .mcdx `<solveblock>`
- Mathcad program implicit running value before trailing `if` without `else`
- Mathcad program trailing `for` loop with indexed assignment returns assigned array
- Inline `<ml:program><ml:ifThen>...</ml:program>` inside `.xmcd` expressions
- Complex-safe `acos`/`asin` for |x| > 1 and rounding tolerance clamp near ±1
"""

from __future__ import annotations

import math

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet
from openmath.xmcd.reader import read_xmcd


def test_euler_constant_isolated_from_user_variable_e():
    ws = Worksheet(
        title="euler_const_test",
        regions=[
            Region(id="r1", kind="math", expression="e := 5 + 2i", operator="eval", x=10, y=20),
            Region(id="r2", kind="math", expression="y := (e_const)**(2)", operator="eval", x=10, y=50),
            Region(id="r3", kind="math", expression="z := abs(e)", operator="eval", x=10, y=80),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[1].result is not None and out.regions[1].result.ok
    assert math.isclose(float(out.regions[1].result.value), math.e ** 2, rel_tol=1e-6)
    assert out.regions[2].result is not None and out.regions[2].result.ok
    assert math.isclose(float(out.regions[2].result.value), math.hypot(5.0, 2.0), rel_tol=1e-6)


def test_program_default_expr_before_trailing_if_without_else():
    ws = Worksheet(
        title="prog_running_val",
        regions=[
            Region(
                id="p1",
                kind="program",
                program_lang="mathcad",
                program_target="P_y(y)",
                program_code="y * exp(-y)\nif y < 0\n    0",
                x=10,
                y=20,
            ),
            Region(id="r1", kind="math", expression="P_y(2)", operator="eval", x=10, y=80),
            Region(id="r2", kind="math", expression="P_y(-3)", operator="eval", x=10, y=110),
            Region(id="r3", kind="math", expression="integrate(P_y(y), y, 0, inf)", operator="eval", x=10, y=140),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[1].result is not None and out.regions[1].result.ok
    assert math.isclose(float(out.regions[1].result.value), 2.0 * math.exp(-2.0), rel_tol=1e-4)
    assert out.regions[2].result is not None and out.regions[2].result.ok
    assert float(out.regions[2].result.value) == 0.0
    assert out.regions[3].result is not None and out.regions[3].result.ok
    assert math.isclose(float(out.regions[3].result.value), 1.0, rel_tol=1e-3)


def test_program_trailing_for_loop_returns_assigned_array():
    ws = Worksheet(
        title="prog_for_return",
        regions=[
            Region(id="r0", kind="math", expression="M := matrix([[10, 1], [20, 2], [30, 3]])", operator="eval", x=10, y=20),
            Region(
                id="p1",
                kind="program",
                program_lang="mathcad",
                program_target="X",
                program_code="for i in mrange(0, 2)\n    X[i] ← M[i, 0]",
                x=10,
                y=60,
            ),
            Region(id="r2", kind="math", expression="mean(X)", operator="eval", x=10, y=120),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[2].result is not None and out.regions[2].result.ok
    assert math.isclose(float(out.regions[2].result.value), 20.0, rel_tol=1e-9)


def test_acos_asin_complex_and_boundary_clamp():
    ws = Worksheet(
        title="acos_asin_complex",
        regions=[
            Region(id="r1", kind="math", expression="acos(1 + 1e-14)", operator="eval", x=10, y=20),
            Region(id="r2", kind="math", expression="acos(2)", operator="eval", x=10, y=50),
            Region(id="r3", kind="math", expression="asin(2)", operator="eval", x=10, y=80),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[0].result is not None and out.regions[0].result.ok
    assert abs(float(out.regions[0].result.value)) < 1e-12
    assert out.regions[1].result is not None and out.regions[1].result.ok
    assert isinstance(out.regions[1].result.value, dict)
    assert math.isclose(abs(out.regions[1].result.value["imag"]), math.acosh(2.0), rel_tol=1e-5)
    assert out.regions[2].result is not None and out.regions[2].result.ok
    assert isinstance(out.regions[2].result.value, dict)


def test_xmcd_inline_program_ifthen_inside_expression(tmp_path):
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet version="3.0.3" xmlns="http://schemas.mathsoft.com/worksheet30" xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="10" top="10">
      <math>
        <ml:define>
          <ml:function><ml:id>f</ml:id><ml:boundVars><ml:id>y</ml:id></ml:boundVars></ml:function>
          <ml:apply>
            <ml:plus/>
            <ml:program>
              <ml:ifThen>
                <ml:apply><ml:greaterThan/><ml:id>y</ml:id><ml:real>0</ml:real></ml:apply>
                <ml:apply><ml:mult/><ml:real>2</ml:real><ml:id>y</ml:id></ml:apply>
              </ml:ifThen>
              <ml:otherwise><ml:real>0</ml:real></ml:otherwise>
            </ml:program>
            <ml:real>1</ml:real>
          </ml:apply>
        </ml:define>
      </math>
    </region>
    <region region-id="2" left="10" top="50"><math><ml:eval><ml:apply><ml:id>f</ml:id><ml:real>3</ml:real></ml:apply></ml:eval></math></region>
    <region region-id="3" left="10" top="90"><math><ml:eval><ml:apply><ml:id>f</ml:id><ml:real>-2</ml:real></ml:apply></ml:eval></math></region>
  </regions>
</worksheet>"""
    p = tmp_path / "inline_prog.xmcd"
    p.write_text(xml, encoding="utf-8")
    ws = evaluate_worksheet(read_xmcd(p))
    assert ws.regions[1].result is not None and ws.regions[1].result.ok
    assert math.isclose(float(ws.regions[1].result.value), 7.0, rel_tol=1e-9)
    assert ws.regions[2].result is not None and ws.regions[2].result.ok
    assert math.isclose(float(ws.regions[2].result.value), 1.0, rel_tol=1e-9)


def test_solve_block_odesolve_second_order_ivp():
    # Harmonic oscillator: y''(t) + 4*y(t) = 0, y(0) = 1, y'(0) = 0 -> y(t) = cos(2*t)
    ws = Worksheet(
        title="odesolve_sb_test",
        regions=[
            Region(
                id="sb1",
                kind="solve",
                solve_mode="odesolve",
                alias="y",
                targets=["y(t)", "3.14159265"],
                constraints=[
                    "y(0) = 1",
                    "(fderiv(y, 1))(0) = 0",
                    "diff(y(t), t, t, 2) + 4 * y(t) = 0",
                ],
                x=10,
                y=20,
            ),
            Region(id="r1", kind="math", expression="y(0.5)", operator="eval", x=10, y=140),
            Region(id="r2", kind="math", expression="(fderiv(y, 1))(0.5)", operator="eval", x=10, y=170),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[0].result is not None and out.regions[0].result.ok, out.regions[0].result
    assert out.regions[1].result is not None and out.regions[1].result.ok, out.regions[1].result
    assert math.isclose(float(out.regions[1].result.value), math.cos(1.0), rel_tol=1e-4)
    assert out.regions[2].result is not None and out.regions[2].result.ok, out.regions[2].result
    assert math.isclose(float(out.regions[2].result.value), -2.0 * math.sin(1.0), rel_tol=1e-3)


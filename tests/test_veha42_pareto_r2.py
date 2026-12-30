"""Unit tests for Milestone 42 Round 2 systematic engine & reader fixes:
- 2D bivariate cubic spline `cspline(X, Y)` / `interp(S, X, Y, [x, y])`
- Complex Pint Quantity arrays/matrices in 1D/2D range assignments and value formatting
- Parallel `<ml:matrix>` localDefine assignments inside `<ml:program>` (including swap)
- Full 3-parameter Mathcad regression family: `lgsfit`, `sinfit`, `pwrfit(x, y, g)`, `logfit(x, y, g)`
"""

from __future__ import annotations

import math
import zipfile
from pathlib import Path

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def _eval_exprs(exprs: list[str]) -> list[Region]:
    ws = Worksheet(
        regions=[
            Region(id=f"r{i}", kind="math", x=10.0, y=10.0 + 12.0 * i, expression=e)
            for i, e in enumerate(exprs)
        ]
    )
    res = evaluate_worksheet(ws)
    return res.regions


def test_bivariate_2d_cspline_and_interp() -> None:
    """2D tensor-product cubic spline on (n x 2) grid X and (n x n) values Y."""
    regs = _eval_exprs(
        [
            "X := matrix([[0, 0], [1, 1], [2, 2], [3, 3], [4, 4]])",
            "Y := matrix([[0, 1, 4, 9, 16], [1, 2, 5, 10, 17], [4, 5, 8, 13, 20], [9, 10, 13, 18, 25], [16, 17, 20, 25, 32]])",
            "S := cspline(X, Y)",
            "v := interp(S, X, Y, matrix([[1.5], [2.5]]))",
        ]
    )
    assert all(r.result and r.result.ok for r in regs), [r.result.error for r in regs if r.result and not r.result.ok]
    # Exact surface is z = x^2 + y^2 => 1.5^2 + 2.5^2 = 8.5
    assert math.isclose(float(regs[-1].result.value), 8.5, rel_tol=1e-4)


def test_complex_quantity_array_range_assignment_and_overwrite() -> None:
    """Complex Pint Quantity arrays in 1D range assignments, overwrites, and abs/arg extraction."""
    regs = _eval_exprs(
        [
            "i := mrange(0, 3)",
            "w := matrix([[100], [200], [300], [400]]) * (1 / s)",
            "R := 50 * ohm",
            "L := 0.1 * H",
            "Z(om) := R + j * om * L",
            "Zarr[i] := Z(w[i])",
            "Zarr[i] := Z(w[i]) * 2",
            "Zmag := abs(Zarr[1])",
        ]
    )
    assert all(r.result and r.result.ok for r in regs), [r.result.error for r in regs if r.result and not r.result.ok]
    # At i=1, w=200 rad/s => Z = 50 + 20j ohm, *2 => 100 + 40j ohm, |Z| = sqrt(100^2 + 40^2)
    expected = math.hypot(100.0, 40.0)
    assert math.isclose(float(regs[-1].result.value), expected, rel_tol=1e-5)


def test_regression_lgsfit_sinfit_pwrfit3_logfit3() -> None:
    """Mathcad 3-parameter regression family: lgsfit, sinfit, pwrfit(vx,vy,vg), logfit(vx,vy,vg)."""
    xs = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    y_lgs = [10.0 / (1.0 + 4.0 * math.exp(-0.7 * x)) for x in xs]
    y_sin = [2.5 * math.sin(x + 0.4) - 1.2 for x in xs]
    y_pwr = [3.0 * (x ** 1.5) + 2.0 for x in xs]
    y_log = [2.2 * math.log(x + 1.5) - 0.8 for x in xs]

    def _mvec(vals: list[float]) -> str:
        return "matrix([" + ", ".join(f"[{v:.10f}]" for v in vals) + "])"

    regs = _eval_exprs(
        [
            f"vx := {_mvec(xs)}",
            f"yl := {_mvec(y_lgs)}",
            f"ys := {_mvec(y_sin)}",
            f"yp := {_mvec(y_pwr)}",
            f"yg := {_mvec(y_log)}",
            "g := matrix([[1], [1], [1]])",
            "p_lgs := lgsfit(vx, yl, matrix([[8], [3], [0.5]]))",
            "p_sin := sinfit(vx, ys, matrix([[2], [0.2], [-1]]))",
            "p_pwr := pwrfit(vx, yp, matrix([[2], [1], [1]]))",
            "p_log := logfit(vx, yg, matrix([[2], [1], [0]]))",
        ]
    )
    assert all(r.result and r.result.ok for r in regs), [r.result.error for r in regs if r.result and not r.result.ok]
    p_lgs = np.asarray(regs[6].result.value, dtype=float).ravel()
    p_sin = np.asarray(regs[7].result.value, dtype=float).ravel()
    p_pwr = np.asarray(regs[8].result.value, dtype=float).ravel()
    p_log = np.asarray(regs[9].result.value, dtype=float).ravel()
    assert np.allclose(p_lgs, [10.0, 4.0, 0.7], rtol=1e-3)
    assert np.allclose(p_sin, [2.5, 0.4, -1.2], rtol=1e-3)
    assert np.allclose(p_pwr, [3.0, 1.5, 2.0], rtol=1e-3)
    assert np.allclose(p_log, [2.2, 1.5, -0.8], rtol=1e-3)


def test_mcdx_program_matrix_parallel_local_define(tmp_path: Path) -> None:
    """Mathcad Prime <ml:matrix> holding <ml:localDefine> elements inside <ml:program> (including swap)."""
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" left="10" top="10">
      <math>
        <ml:define>
          <ml:function>
            <ml:id>swap_add</ml:id>
            <ml:boundVars><ml:id>a</ml:id><ml:id>b</ml:id></ml:boundVars>
          </ml:function>
          <ml:program>
            <ml:matrix rows="1" cols="2">
              <ml:localDefine><ml:id>a</ml:id><ml:id>b</ml:id></ml:localDefine>
              <ml:localDefine><ml:id>b</ml:id><ml:id>a</ml:id></ml:localDefine>
            </ml:matrix>
            <ml:apply><ml:plus/>
              <ml:apply><ml:mult/><ml:real>10</ml:real><ml:id>a</ml:id></ml:apply>
              <ml:id>b</ml:id>
            </ml:apply>
          </ml:program>
        </ml:define>
      </math>
    </region>
    <region region-id="2" left="10" top="60">
      <math>
        <ml:eval>
          <ml:apply>
            <ml:id>swap_add</ml:id>
            <ml:sequence><ml:real>3</ml:real><ml:real>7</ml:real></ml:sequence>
          </ml:apply>
        </ml:eval>
      </math>
    </region>
  </regions>
</worksheet>
"""
    mcdx_p = tmp_path / "par_assign.mcdx"
    with zipfile.ZipFile(mcdx_p, "w") as z:
        z.writestr("mathcad/worksheet.xml", ws_xml.encode("utf-8"))
    ws = read_mcdx(mcdx_p)
    res = evaluate_worksheet(ws)
    assert all(r.result and r.result.ok for r in res.regions), [r.result.error for r in res.regions if r.result and not r.result.ok]
    # After swapping (a=3, b=7) -> (a=7, b=3) => 10*7 + 3 = 73
    assert math.isclose(float(res.regions[-1].result.value), 73.0, rel_tol=1e-9)


def test_complex_valued_definite_integral() -> None:
    """Complex-valued Fourier-style integral integrate(exp(j*w), w, 0, pi) = 2j."""
    regs = _eval_exprs(["I := integrate(exp(j * w), w, 0, pi)"])
    assert regs[0].result and regs[0].result.ok, regs[0].result.error
    val = regs[0].result.value
    assert isinstance(val, dict)
    assert abs(val["real"]) < 1e-4
    assert math.isclose(val["imag"], 2.0, rel_tol=1e-4)


def test_program_trailing_for_if_assign_break_returns_value() -> None:
    """Trailing for-loop with if/assign/break returns the last assigned branch value."""
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="xs := matrix([[1], [3], [5], [9]])"),
            Region(
                id="r1",
                kind="program",
                x=10,
                y=25,
                program_target="idx",
                program_code=(
                    "for i in mrange(0, 3)\n"
                    "    if (4 - xs[i]) < 0\n"
                    "        idx ← i - 1\n"
                    "        break\n"
                    "    else\n"
                    "        idx ← i + 1"
                ),
            ),
            Region(id="r2", kind="math", x=10, y=45, expression="xs[idx]"),
        ]
    )
    res = evaluate_worksheet(ws)
    assert all(r.result and r.result.ok for r in res.regions), [r.result.error for r in res.regions if r.result and not r.result.ok]
    assert math.isclose(float(res.regions[1].result.value), 1.0, rel_tol=1e-9)
    assert math.isclose(float(res.regions[2].result.value), 3.0, rel_tol=1e-9)


def test_solve_block_linear_with_variable_rhs_fixed_scale() -> None:
    """Solve Block Find() with variable-dependent RHS converges cleanly via fixed constraint scaling."""
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=0, y=0, expression="A := matrix([[4], [7], [1]])"),
            Region(id="r2", kind="math", x=0, y=10, expression="B := matrix([[8], [14], [1]])"),
            Region(id="r3", kind="math", x=0, y=20, expression="C := matrix([[12], [6], [1]])"),
            Region(id="r4", kind="math", x=0, y=30, expression="CAB := (A + B) / 2"),
            Region(id="r5", kind="math", x=0, y=40, expression="CBC := (B + C) / 2"),
            Region(
                id="r6",
                kind="solve",
                x=0,
                y=50,
                solve_mode="find",
                guesses={"x": "0", "y": "0"},
                constraints=[
                    "(x - A[0]) / (CBC[0] - A[0]) = (y - A[1]) / (CBC[1] - A[1])",
                    "(x - C[0]) / (CAB[0] - C[0]) = (y - C[1]) / (CAB[1] - C[1])",
                ],
                targets=["x", "y"],
            ),
        ]
    )
    res = evaluate_worksheet(ws)
    sb_res = res.regions[-1].result
    assert sb_res and sb_res.ok, sb_res.error if sb_res else None
    assert math.isclose(float(sb_res.solved_variables["x"]["value"]), 8.0, rel_tol=1e-6)
    assert math.isclose(float(sb_res.solved_variables["y"]["value"]), 9.0, rel_tol=1e-6)


def test_xmcd_degree_symbol_and_leading_zero_reals(tmp_path: Path) -> None:
    """Mathcad 15 bare degree symbol `<ml:id>°</ml:id>` and leading-zero integer indices `J[01]`."""
    from openmath.xmcd.reader import read_xmcd

    xmcd_xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet version="3.0.3" xmlns="http://schemas.mathsoft.com/worksheet30" xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="10" top="10">
      <math><ml:define><ml:id>ang</ml:id><ml:apply><ml:mult/><ml:real>60</ml:real><ml:id>°</ml:id></ml:apply></ml:define></math>
    </region>
    <region region-id="2" left="10" top="40">
      <math><ml:define><ml:apply><ml:indexer/><ml:id>J</ml:id><ml:real>01</ml:real></ml:apply><ml:real>42</ml:real></ml:define></math>
    </region>
    <region region-id="3" left="10" top="70">
      <math><ml:eval><ml:apply><ml:id>cos</ml:id><ml:id>ang</ml:id></ml:apply></ml:eval></math>
    </region>
    <region region-id="4" left="10" top="100">
      <math><ml:eval><ml:apply><ml:indexer/><ml:id>J</ml:id><ml:real>01</ml:real></ml:apply></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    p = tmp_path / "deg_zero.xmcd"
    p.write_text(xmcd_xml, encoding="utf-8")
    ws = read_xmcd(p)
    res = evaluate_worksheet(ws)
    assert all(r.result and r.result.ok for r in res.regions), [r.result.error for r in res.regions if r.result and not r.result.ok]
    assert math.isclose(float(res.regions[2].result.value), 0.5, rel_tol=1e-6)
    assert math.isclose(float(res.regions[3].result.value), 42.0, rel_tol=1e-9)


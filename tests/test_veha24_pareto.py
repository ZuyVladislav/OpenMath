"""Unit tests for milestone 24 Pareto solver, symbolic, unit, and MCDX reader fixes."""

from __future__ import annotations

import io
import zipfile

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def test_least_squares_fit_exponential_model() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="vx := matrix([[0], [1], [2], [3], [4]])"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="vy := matrix([[2.0], [1.2130613], [0.7357589], [0.4462603], [0.2706706]])"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="f(x, a, b) := a * exp(-b * x)"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="p := LeastSquaresFit(vx, vy, f, matrix([[1.5], [0.4]]))"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression="p[0]"),
            Region(id="r6", kind="math", page=1, x=10, y=110, expression="p[1]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[4].result.ok
    assert ev.regions[5].result.ok
    assert abs(float(ev.regions[4].result.value) - 2.0) < 1e-4
    assert abs(float(ev.regions[5].result.value) - 0.5) < 1e-4


def test_vec_converts_range_to_column_vector() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="v := vec(mrange(1, 4, 2))"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="v[3]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 4.0) < 1e-9


def test_symbolic_matrix_indexing_and_legendre_solve() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", page=1, x=10, y=10, expression="P(n, x) := (1) / ((2)**(n) * factorial(n)) * (diff((((x)**(2) - 1))**(n), x, x, n))"),
            Region(id="r1", kind="math", page=1, x=10, y=30, expression="N := 2"),
            Region(id="r2", kind="math", page=1, x=10, y=50, expression="roots := P(N, q) == 0 -> solve, q"),
            Region(id="r3", kind="math", page=1, x=10, y=70, expression="M(A) := det(λ * identity(2) - matrix([[A[0, 0], A[0, 1]], [A[1, 0], A[1, 1]]])) -> collect, λ -> coeffs, λ"),
            Region(id="r4", kind="math", page=1, x=10, y=90, expression="c0(a) := M(a)[0] ->"),
            Region(id="r5", kind="math", page=1, x=10, y=110, expression="K := matrix([[4, 1], [1, 3]])"),
            Region(id="r6", kind="math", page=1, x=10, y=130, expression="c0(K)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[2].result.ok
    r_vals = sorted(float(v) for v in ev.regions[2].result.value)
    assert len(r_vals) == 2
    assert abs(r_vals[0] + 1.0 / np.sqrt(3.0)) < 1e-6
    assert abs(r_vals[1] - 1.0 / np.sqrt(3.0)) < 1e-6
    assert ev.regions[6].result.ok
    assert abs(float(ev.regions[6].result.value) - 11.0) < 1e-6


def test_picofarad_not_shadowed_by_f_cdf() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="C0 := 7 * pF"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="C0 / __om_unit__('F')".replace("'", '"')),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="p := pf(2.5, 4, 8)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 7e-12) < 1e-20
    assert ev.regions[2].result.ok
    assert 0.8 < float(ev.regions[2].result.value) < 0.9


def test_si_units_of_and_cholesky_and_lu_tuple() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression='u := SIUnitsOf(5 * __om_unit__("km"))'),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression='(12 * __om_unit__("m")) / u'),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="A := matrix([[4, 1, 0], [1, 4, 1], [0, 1, 4]])"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="L := Cholesky(A, 0, 0)"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression="U := Cholesky(A, 0, 1)"),
            Region(id="r6", kind="math", page=1, x=10, y=110, expression="(L * transpose(L))[0, 0]"),
            Region(id="r7", kind="math", page=1, x=10, y=130, expression="(transpose(U) * U)[0, 0]"),
            Region(id="r8", kind="math", page=1, x=10, y=150, expression="P_lu := LU(A)[0]"),
            Region(id="r9", kind="math", page=1, x=10, y=170, expression="L_lu := LU(A)[1]"),
            Region(id="r10", kind="math", page=1, x=10, y=190, expression="U_lu := LU(A)[2]"),
            Region(id="r11", kind="math", page=1, x=10, y=210, expression="(transpose(P_lu) * L_lu * U_lu)[0, 0]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 12.0) < 1e-9
    assert ev.regions[5].result.ok
    assert abs(float(ev.regions[5].result.value) - 4.0) < 1e-9
    assert ev.regions[6].result.ok
    assert abs(float(ev.regions[6].result.value) - 4.0) < 1e-9
    assert ev.regions[10].result.ok
    assert abs(float(ev.regions[10].result.value) - 4.0) < 1e-9


def test_symbolic_solve_evaluates_derivative_and_1x1_matrix_scalar() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="f(x) := ((x)**(3)) / (4) - (3) / (2) * (x)**(2) + 2 * x"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="f1(x) := diff(f(x), x, x, 1)"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="E := f1(x) -> solve, x"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="E[0]"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression="Geo(x, y, K) := transpose(matrix([[x], [y]])) * matrix([[1, 0], [0, 2]]) * matrix([[x], [y]]) + K -> simplify -> expand"),
            Region(id="r6", kind="math", page=1, x=10, y=110, expression="Geo(2, 3, -5)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[2].result.ok
    assert ev.regions[3].result.ok
    roots = sorted(float(v) for v in ev.regions[2].result.value)
    assert len(roots) == 2
    assert abs(roots[0] - (2.0 - 2.0 / np.sqrt(3.0))) < 1e-6
    assert abs(roots[1] - (2.0 + 2.0 / np.sqrt(3.0))) < 1e-6
    assert ev.regions[5].result.ok
    assert abs(float(ev.regions[5].result.value) - (4.0 + 18.0 - 5.0)) < 1e-6


def test_reader_extracts_math_nested_inside_text_region(tmp_path) -> None:
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50" xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" left="10" top="10" actualWidth="200">
      <text>
        <regions>
          <region region-id="2">
            <math><ml:define><ml:id labels="VARIABLE">U_nested</ml:id><ml:real>3</ml:real></ml:define></math>
          </region>
        </regions>
      </text>
    </region>
    <region region-id="3" left="10" top="40" actualWidth="120">
      <math><ml:eval><ml:apply><ml:mult /><ml:id labels="VARIABLE">U_nested</ml:id><ml:real>4</ml:real></ml:apply></ml:eval></math>
    </region>
  </regions>
</worksheet>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", ws_xml.encode("utf-8"))
        zf.writestr("mathcad/result.xml", b'<resultsList xmlns="http://schemas.mathsoft.com/result10" />')
    p = tmp_path / "nested_math.mcdx"
    p.write_bytes(buf.getvalue())
    ws = read_mcdx(p)
    ev = evaluate_worksheet(ws)
    math_regs = [r for r in ev.regions if r.kind == "math"]
    assert len(math_regs) == 2
    assert math_regs[1].result.ok
    assert abs(float(math_regs[1].result.value) - 12.0) < 1e-9

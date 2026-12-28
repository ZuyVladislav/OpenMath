"""Unit tests for Веха 33 PR #2: systemic Mathcad parity improvements.

Covers:
- 1D literal vector indexing inside symbolic function definitions (`Coeff(T, D) := ... -> coeffs, t`)
- Symbolic `mproduct` / `summation` expansion with indexed worksheet arrays (`zp[i]`)
- `eigenvals` and `eigenvecs` descending real-part ordering
- `CFFT`/`ICFFT` (1/N) and `cfft`/`icfft` (1/sqrt(N)) Mathcad scaling
- `hist(intvls, data)` (1-column counts) vs `histogram(intvls, data)` (2-column midpoints+counts)
- `vectorSum` alias and `pF` CDF builtin shadowing unit token in calls
- Improper numerical integrals with infinite bounds (`integrate(..., -inf, b)`)
- Multi-solution symbolic systems returning 2D NumPy matrix (`L[0, 1]`)
- Complex array auto-promotion in `_om_prog_setitem` and one-sided boundary `fderiv`
"""

from __future__ import annotations

import math

import numpy as np

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_symbolic_1d_vector_indexing_and_coeffs() -> None:
    """Symbolic function `Coeff(T, D) := ... -> coeffs, t` with 1D vector indexing T[1], D[1]."""
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=0, y=0, expression="ORIGIN := 1"),
            Region(
                id="r1",
                kind="math",
                x=0,
                y=20,
                expression="Geo(x, y, z, a, b, c) := (x**2)/(a**2) + (y**2)/(b**2) + (z**2)/(c**2) - 1",
            ),
            Region(
                id="r2",
                kind="math",
                x=0,
                y=40,
                expression="Coeff(T, D, E) := Geo(T[1] + D[1]*t, T[2] + D[2]*t, T[3] + D[3]*t, E[1], E[2], E[3]) -> coeffs, t",
            ),
            Region(id="r3", kind="math", x=0, y=60, expression="O0 := matrix([[-9], [0], [0]])"),
            Region(id="r4", kind="math", x=0, y=80, expression="PD := matrix([[sqrt(3)/2], [1/2], [0]])"),
            Region(id="r5", kind="math", x=0, y=100, expression="E0 := matrix([[5], [5], [5]])"),
            Region(id="r6", kind="math", x=0, y=120, expression="CA := Coeff(O0, PD, E0)[1]"),
            Region(id="r7", kind="math", x=0, y=140, expression="BA := Coeff(O0, PD, E0)[2]"),
            Region(id="r8", kind="math", x=0, y=160, expression="AA := Coeff(O0, PD, E0)[3]"),
        ]
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r6"].ok and abs(float(by_id["r6"].value) - 2.24) < 1e-6
    assert by_id["r7"].ok and abs(float(by_id["r7"].value) - (-18.0 * math.sqrt(3.0) / 50.0)) < 1e-5
    assert by_id["r8"].ok and abs(float(by_id["r8"].value) - 0.04) < 1e-6


def test_symbolic_mproduct_with_indexed_array_and_complex_program() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=0, y=0, expression="ORIGIN := 1"),
            Region(id="r1", kind="math", x=0, y=20, expression="n := 2"),
            Region(id="r2", kind="math", x=0, y=40, expression="zp := matrix([[-1], [1]])"),
            Region(id="r3", kind="math", x=0, y=60, expression="f(z) := mproduct(abs(z - zp[i]), i, 1, n) - 1.1 ->"),
            Region(id="r4", kind="math", x=0, y=80, expression="f(0)"),
            Region(
                id="r5",
                kind="program",
                x=0,
                y=100,
                program_lang="mathcad",
                program_target="mk_circle(N)",
                program_code="for k in mrange(1, N)\n    z[k] ← cos(2*pi*k/N) + 1j*sin(2*pi*k/N)\nz",
            ),
            Region(id="r6", kind="math", x=0, y=120, expression="C := mk_circle(4)"),
            Region(id="r7", kind="math", x=0, y=140, expression="abs(C[1])"),
        ]
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r4"].ok and abs(float(by_id["r4"].value) - (-0.1)) < 1e-6
    assert by_id["r7"].ok and abs(float(by_id["r7"].value) - 1.0) < 1e-6


def test_eigenvals_real_descending_and_fft_hist_vectorsum_pf() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=0, y=0, expression="A := matrix([[1, 2, -1], [2, 3, -1], [-2, 0, -3]])"),
            Region(id="r2", kind="math", x=0, y=20, expression="ev := eigenvals(A)"),
            Region(id="r3", kind="math", x=0, y=40, expression="ev[0]"),
            Region(id="r4", kind="math", x=0, y=60, expression="ev[1]"),
            Region(id="r5", kind="math", x=0, y=80, expression="ev[2]"),
            Region(id="r6", kind="math", x=0, y=100, expression="s := matrix([[2], [2], [2], [2]])"),
            Region(id="r7", kind="math", x=0, y=120, expression="dc_upper := Re(CFFT(s)[0])"),
            Region(id="r8", kind="math", x=0, y=140, expression="dc_lower := Re(cfft(s)[0])"),
            Region(id="r9", kind="math", x=0, y=160, expression="h1 := hist(2, matrix([[0.1], [0.2], [0.8], [0.9]]))"),
            Region(id="r10", kind="math", x=0, y=180, expression="cols(h1)"),
            Region(id="r11", kind="math", x=0, y=200, expression="h2 := histogram(2, matrix([[0.1], [0.2], [0.8], [0.9]]))"),
            Region(id="r12", kind="math", x=0, y=220, expression="cols(h2)"),
            Region(id="r13", kind="math", x=0, y=240, expression="vs := vectorSum(matrix([[10], [20], [30]]))"),
            Region(id="r14", kind="math", x=0, y=260, expression="fp := pF(0.75, 5, 7)"),
            Region(id="r15", kind="math", x=0, y=280, expression="cap := 10 * pF", result_unit="pF"),
        ]
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    # Descending real part: 4.4339 > -0.0670 > -3.3669
    assert by_id["r3"].ok and float(by_id["r3"].value) > 4.0
    assert by_id["r4"].ok and -0.1 < float(by_id["r4"].value) < 0.0
    assert by_id["r5"].ok and float(by_id["r5"].value) < -3.0
    # CFFT (1/N) gives DC=2.0; cfft (1/sqrt(N)) gives DC=4.0
    assert by_id["r7"].ok and abs(float(by_id["r7"].value) - 2.0) < 1e-6
    assert by_id["r8"].ok and abs(float(by_id["r8"].value) - 4.0) < 1e-6
    # hist returns 1-column counts; histogram returns 2-column [mid, count]
    assert by_id["r10"].ok and int(round(float(by_id["r10"].value))) == 1
    assert by_id["r12"].ok and int(round(float(by_id["r12"].value))) == 2
    assert by_id["r13"].ok and abs(float(by_id["r13"].value) - 60.0) < 1e-9
    assert by_id["r14"].ok and abs(float(by_id["r14"].value) - 0.388535) < 1e-4
    assert by_id["r15"].ok and abs(float(by_id["r15"].value) - 10.0) < 1e-9


def test_improper_integral_symbolic_system_matrix_and_boundary_fderiv() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", x=0, y=0, expression="g(x) := exp(-x**2 / 2) / sqrt(2 * pi)"),
            Region(id="r2", kind="math", x=0, y=20, expression="I_inf := integrate(g(x), x, -(inf), 0)"),
            Region(
                id="r3",
                kind="math",
                x=0,
                y=40,
                expression="L := matrix([[x + y == 3], [x * y == 2]]) -> solve, x, y",
            ),
            Region(id="r4", kind="math", x=0, y=60, expression="L[0, 0] + L[0, 1]"),
            Region(id="r5", kind="math", x=0, y=80, expression="h(x) := sqrt(x) + 2 * x"),
            Region(id="r6", kind="math", x=0, y=100, expression="dh := (fderiv(h, 1))(0.25)"),
            Region(id="r7", kind="math", x=0, y=120, expression="p(x) := x**(3/2) + 3 * x"),
            Region(id="r8", kind="math", x=0, y=140, expression="dp0 := (fderiv(p, 1))(0)"),
        ]
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r2"].ok and abs(float(by_id["r2"].value) - 0.5) < 1e-5
    assert by_id["r4"].ok and abs(float(by_id["r4"].value) - 3.0) < 1e-6
    assert by_id["r6"].ok and abs(float(by_id["r6"].value) - 3.0) < 1e-4
    assert by_id["r8"].ok and abs(float(by_id["r8"].value) - 3.0) < 1e-3


def test_symbolic_matrix_argument_indexing_and_unicode_cyrillic_identifiers() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r0", kind="math", x=0, y=0, expression="ORIGIN := 1"),
            Region(id="r1", kind="math", x=0, y=20, expression="Q(v) := v[1]**2 + v[2]**2 - 1"),
            Region(id="r2", kind="math", x=0, y=40, expression="Coe(T, D) := Q(matrix([[T[1] + D[1]*t], [T[2] + D[2]*t]])) -> coeffs, t"),
            Region(id="r3", kind="math", x=0, y=60, expression="T0 := matrix([[0], [0]])"),
            Region(id="r4", kind="math", x=0, y=80, expression="D0 := matrix([[3], [4]])"),
            Region(id="r5", kind="math", x=0, y=100, expression="c0 := Coe(T0, D0)[1]"),
            Region(id="r6", kind="math", x=0, y=120, expression="c2 := Coe(T0, D0)[3]"),
            # Ukrainian Cyrillic identifier ending in `дм` must NOT be corrupted into `dm` unit alias
            Region(id="r7", kind="math", x=0, y=140, expression="P_відм := 0.25"),
            Region(id="r8", kind="math", x=0, y=160, expression="A_rel := 100 * (1 - P_відм)"),
        ]
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}
    assert by_id["r5"].ok and abs(float(by_id["r5"].value) - (-1.0)) < 1e-6
    assert by_id["r6"].ok and abs(float(by_id["r6"].value) - 25.0) < 1e-6
    assert by_id["r8"].ok and abs(float(by_id["r8"].value) - 75.0) < 1e-6

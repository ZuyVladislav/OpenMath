"""Synthetic regression tests for Wave 12 (MCDX-220 Pareto Pack 1).

Covers general PTC Mathcad Prime mechanisms recovered from the expanded open corpus:
- Mid-identifier digits not split by implicit multiplication (`k1EB`, `i12STAS`, `Vs1ϕ`, `x1i`)
- Diagonal 2D range assignment (`M[n, n] := ...`) preserving off-diagonal entries
- Heterogeneous Pint-unit `lsolve(K, F)` for mixed-DOF structural stiffness matrices
- `<ml:ComboBoxControl>`, collapsed `<Area>` evaluation ordering, and inline `<ml:localDefine>`
- Extended probability distributions (`dbeta`/`dgamma`/`dlogis`/`dgeom`/`dnbinom`/`dhypergeom`/`dweibull`),
  1D `submatrix`, `conjugate`, unit aliases (`mph`, `newton`, `20 * min`)
- Definite `integrate(...)` and Pint-safe chained comparisons inside Mathcad program blocks
"""

from __future__ import annotations

import math
import pathlib
import zipfile

from openmath.engine.evaluator import evaluate_worksheet, preprocess_expression
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def test_preprocess_preserves_mid_identifier_digits_and_imag_suffix():
    assert preprocess_expression("k1EB + i12STAS + L10A + F1x + x1i", set()) == "k1EB + i12STAS + L10A + F1x + x1i"
    assert preprocess_expression("Vs1ϕ", set()) == "Vs1φ"
    # Standalone numeric literals still get implicit multiplication / imaginary j
    assert preprocess_expression("2x + 10mm + 4i", set()) == "2*x + 10*mm + 4j"


def test_diagonal_range_assignment_and_1d_submatrix():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="n := mrange(0, 3)", operator="define"),
            Region(id="r2", kind="math", y=20, expression="m := mrange(0, 3)", operator="define"),
            Region(id="r3", kind="math", y=30, expression="M[n, m] := 2 * n + m", operator="define"),
            Region(id="r4", kind="math", y=40, expression="M[n, n] := 3 * n + 0.5", operator="define"),
            Region(id="r5", kind="math", y=50, expression="M[0, 1]", operator="eval"),
            Region(id="r6", kind="math", y=60, expression="M[2, 2]", operator="eval"),
            Region(id="r7", kind="math", y=70, expression="det(M)", operator="eval"),
            # 1D vector passed to 2D submatrix (Mathcad treats 1D vector as column matrix)
            Region(id="r8", kind="math", y=80, expression="ev := eigenvals(matrix([[4, 0], [0, 9]]))", operator="define"),
            Region(id="r9", kind="math", y=90, expression="submatrix(ev, 0, 1, 0, 0)", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert math.isclose(float(by_id["r5"].result.value), 1.0, rel_tol=1e-9)
    assert math.isclose(float(by_id["r6"].result.value), 6.5, rel_tol=1e-9)
    # Non-singular matrix (diagonal was updated without wiping off-diagonal terms)
    assert abs(float(by_id["r7"].result.value)) > 0.1
    assert by_id["r9"].result and by_id["r9"].result.ok
    assert sorted(round(float(v), 4) for v in by_id["r9"].result.value) == [4.0, 9.0]


def test_heterogeneous_pint_lsolve_for_mixed_dof_stiffness_matrix():
    """Mixed translation/rotation 2x2 stiffness system: [N/m, N; N, N*m] * [u (m); theta (1)] = [N; N*m]."""
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="math",
                y=10,
                expression="K := matrix([[200 * N / m, 10 * N], [10 * N, 50 * N * m]])",
                operator="define",
            ),
            Region(
                id="r2",
                kind="math",
                y=20,
                expression="F := matrix([[410 * N], [120 * N * m]])",
                operator="define",
            ),
            Region(id="r3", kind="math", y=30, expression="q := lsolve(K, F)", operator="define"),
            Region(id="r4", kind="math", y=40, expression="q[0]", operator="eval", result_unit="m"),
            Region(id="r5", kind="math", y=50, expression="q[1]", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    # 200*2 + 10*2 = 420? Solve exact: 200u + 10t = 410, 10u + 50t = 120 -> u = 1.949495 m, t = 2.010101
    assert by_id["r4"].result and by_id["r4"].result.ok
    assert by_id["r5"].result and by_id["r5"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 193.0 / 99.0, rel_tol=1e-5)
    assert math.isclose(float(by_id["r5"].result.value), 199.0 / 99.0, rel_tol=1e-5)


def test_distributions_units_program_integrate_and_chained_compare():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="dbeta(0.5, 2, 2)", operator="eval"),
            Region(id="r2", kind="math", y=20, expression="pgeom(0, 0.25)", operator="eval"),
            Region(id="r3", kind="math", y=30, expression="dhypergeom(1, 3, 2, 2)", operator="eval"),
            Region(id="r4", kind="math", y=40, expression="pweibull(1, 2)", operator="eval"),
            Region(id="r5", kind="math", y=50, expression="Re(conjugate(3 + 4j)) + Im(conjugate(3 + 4j))", operator="eval"),
            Region(id="r6", kind="math", y=60, expression="v := 60 * mph", operator="define_eval", result_unit="m / s"),
            Region(id="r7", kind="math", y=70, expression="dt := 1 * hr + 20 * min", operator="define_eval", result_unit="s"),
            Region(id="r8", kind="math", y=80, expression="F := 250 * newton", operator="define_eval", result_unit="kN"),
            Region(
                id="r9",
                kind="program",
                y=90,
                program_lang="mathcad",
                program_target="work_calc(L)",
                program_code="if 0 < L <= 10 * m\n    W ← integrate(2 * N * x / m, x, 0 * m, L)\nelse\n    W ← 0 * J\nreturn W",
            ),
            Region(id="r10", kind="math", y=130, expression="work_calc(3 * m)", operator="eval", result_unit="J"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert math.isclose(float(by_id["r1"].result.value), 1.5, rel_tol=1e-6)
    assert math.isclose(float(by_id["r2"].result.value), 0.25, rel_tol=1e-6)
    assert math.isclose(float(by_id["r3"].result.value), 0.6, rel_tol=1e-6)
    assert math.isclose(float(by_id["r4"].result.value), 1.0 - math.exp(-1.0), rel_tol=1e-6)
    assert math.isclose(float(by_id["r5"].result.value), -1.0, rel_tol=1e-6)
    assert math.isclose(float(by_id["r6"].result.value), 26.8224, rel_tol=1e-4)
    assert math.isclose(float(by_id["r7"].result.value), 4800.0, rel_tol=1e-6)
    assert math.isclose(float(by_id["r8"].result.value), 0.25, rel_tol=1e-6)
    # integral of 2*(N/m)*x dx from 0 to 3 m = 9 J
    assert by_id["r10"].result and by_id["r10"].result.ok
    assert math.isclose(float(by_id["r10"].result.value), 9.0, rel_tol=1e-4)


def test_mcdx_combobox_collapsed_area_and_inline_local_define(tmp_path: pathlib.Path):
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="1" left="20" top="100" actualHeight="24" width="300">
          <Area isCollapsed="true">
            <regions>
              <region region-id="2" left="20" top="50" width="200">
                <math>
                  <ml:define>
                    <ml:id labels="VARIABLE">bar</ml:id>
                    <ml:ComboBoxControl rows="3" cols="2" SelectedRow="1">
                      <ml:ComboBoxScaleFactors>
                        <ml:id labels="UNIT">mm</ml:id>
                        <ml:placeholder/>
                      </ml:ComboBoxScaleFactors>
                      <ml:ComboBoxValues>
                        <ml:real>10</ml:real><ml:real>1</ml:real>
                        <ml:real>25</ml:real><ml:real>4</ml:real>
                        <ml:real>40</ml:real><ml:real>9</ml:real>
                      </ml:ComboBoxValues>
                    </ml:ComboBoxControl>
                  </ml:define>
                </math>
              </region>
              <region region-id="3" left="20" top="600" width="200">
                <math>
                  <ml:define>
                    <ml:id labels="VARIABLE">diam</ml:id>
                    <ml:apply><ml:indexer/><ml:id>bar</ml:id><ml:real>0</ml:real></ml:apply>
                  </ml:define>
                </math>
              </region>
            </regions>
          </Area>
        </region>
        <region region-id="4" left="20" top="140" width="200">
          <math>
            <ml:eval><ml:id>diam</ml:id></ml:eval>
          </math>
        </region>
        <region region-id="5" left="20" top="180" width="200">
          <math>
            <ml:define>
              <ml:id labels="VARIABLE">beta1</ml:id>
              <ml:apply>
                <ml:id>max</ml:id>
                <ml:sequence>
                  <ml:localDefine><ml:id>tmp</ml:id><ml:real>0.85</ml:real></ml:localDefine>
                  <ml:real>0.67</ml:real>
                </ml:sequence>
              </ml:apply>
            </ml:define>
          </math>
        </region>
        <region region-id="6" left="20" top="220" width="200">
          <math>
            <ml:eval><ml:id>beta1</ml:id></ml:eval>
          </math>
        </region>
      </regions>
    </worksheet>"""
    p = tmp_path / "w12_combo_area.mcdx"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mathcad/worksheet.xml", ws_xml.encode("utf-8"))
        zf.writestr("mathcad/result.xml", b'<results xmlns="http://schemas.mathsoft.com/result50"/>')

    ws = read_mcdx(p)
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    # Collapsed Area child r3 (top=600 inside Area at top=100) must evaluate BEFORE r4 (top=140)!
    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 0.025, rel_tol=1e-6)
    assert by_id["r6"].result and by_id["r6"].result.ok
    assert math.isclose(float(by_id["r6"].result.value), 0.85, rel_tol=1e-6)

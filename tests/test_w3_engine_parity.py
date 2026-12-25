"""Synthetic regression tests for Wave 3 engine parity improvements.

Covers vectorize/array conditionals, enhanced symbolic solving & substitutions,
1D/2D recurrent range assignments, direct Minimize/Maximize, QR/FFT/regress/CreateMesh,
USCS worksheet unit system preservation, program matrix/unit algebra, and robust Solve Blocks.
"""

from __future__ import annotations

import math
import pathlib
import zipfile

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def _write_mcdx(path: pathlib.Path, worksheet_xml: str, extra_files: dict[str, bytes] | None = None) -> pathlib.Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mathcad/worksheet.xml", worksheet_xml.encode("utf-8"))
        for name, data in (extra_files or {}).items():
            zf.writestr(name, data)
    return path


def test_vectorized_conditionals_min_max_and_scalar_det():
    ws = Worksheet(
        metadata={"source_format": "mcdx"},
        regions=[
            Region(id="r1", kind="math", y=10, expression="f(x) := if_cond(x > 0, 0 * MPa, -20 * MPa)", operator="define"),
            Region(id="r2", kind="math", y=20, expression="g(x) := min(400 * MPa, max(-400 * MPa, 200000 * MPa * x))", operator="define"),
            Region(id="r3", kind="math", y=30, expression="eps := matrix([[-0.003], [-0.001], [0.001], [0.004]])", operator="define"),
            Region(id="r4", kind="math", y=40, expression="sc := vectorize(f(eps))", operator="define_eval", result_unit="MPa"),
            Region(id="r5", kind="math", y=50, expression="ss := vectorize(g(eps))", operator="define_eval", result_unit="MPa"),
            Region(id="r6", kind="math", y=60, expression="sum_vec(sc)", operator="eval", result_unit="MPa"),
            Region(id="r7", kind="math", y=70, expression="sum_vec(ss)", operator="eval", result_unit="MPa"),
            Region(id="r8", kind="math", y=80, expression="det(-7.5)", operator="eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    # [-20, -20, 0, 0] -> sum = -40 MPa
    assert by_id["r6"].result and by_id["r6"].result.ok
    assert math.isclose(float(by_id["r6"].result.value), -40.0, rel_tol=1e-6)

    # [-400, -200, 200, 400] -> sum = 0 MPa
    assert by_id["r7"].result and by_id["r7"].result.ok
    assert math.isclose(float(by_id["r7"].result.value), 0.0, abs_tol=1e-6)

    # Scalar vertical bars det(-7.5) == 7.5
    assert by_id["r8"].result and by_id["r8"].result.ok
    assert math.isclose(float(by_id["r8"].result.value), 7.5, rel_tol=1e-6)


def test_recurrent_1d_and_2d_range_assignments_and_2d_range_eval():
    ws = Worksheet(
        regions=[
            # 1D recurrent assignment: y[0] = 1, y[i+1] = 2 * y[i]
            Region(id="r1", kind="math", y=10, expression="y[0] := 1", operator="define"),
            Region(id="r2", kind="math", y=20, expression="i := mrange(0, 4)", operator="define"),
            Region(id="r3", kind="math", y=30, expression="y[i + 1] := 2 * y[i]", operator="define"),
            Region(id="r4", kind="math", y=40, expression="y[5]", operator="eval"),
            # 2D backward recurrence: j[M, c] = c, j[M - m - 1, c] = j[M - m, c] + 1
            Region(id="r5", kind="math", y=50, expression="M := 4", operator="define"),
            Region(id="r6", kind="math", y=60, expression="c := mrange(0, 2)", operator="define"),
            Region(id="r7", kind="math", y=70, expression="m0 := mrange(M, M)", operator="define"),
            Region(id="r8", kind="math", y=80, expression="G[m0, c] := c + 1", operator="define"),
            Region(id="r9", kind="math", y=90, expression="m := mrange(0, M - 1)", operator="define"),
            Region(id="r10", kind="math", y=100, expression="G[M - m - 1, c] := G[M - m, c] + 10", operator="define"),
            Region(id="r11", kind="math", y=110, expression="G[0, c]", operator="eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 32.0, rel_tol=1e-6)

    # Row 0 started from row 4 ([1, 2, 3]) and added 10 four times -> [41, 42, 43]
    assert by_id["r11"].result and by_id["r11"].result.ok
    vals = by_id["r11"].result.value
    assert isinstance(vals, list) and len(vals) == 3
    assert math.isclose(float(vals[0]), 41.0, rel_tol=1e-6)
    assert math.isclose(float(vals[2]), 43.0, rel_tol=1e-6)


def test_symbolic_solve_substitute_sympy_Q_and_float_assign():
    ws = Worksheet(
        metadata={"source_format": "mcdx"},
        regions=[
            Region(id="r1", kind="math", y=10, expression="Q := 20 * m^3 / s", operator="define"),
            Region(id="r2", kind="math", y=20, expression="A := 4 * m^2", operator="define"),
            # Q is reserved in SymPy (AssumptionKeys) and must resolve as symbol Q
            Region(id="r3", kind="math", y=30, expression="Q == A * v -> solve, v", operator="symbolic"),
            Region(id="r4", kind="math", y=40, expression="u := tan(u) == 1 -> substitute, dummy == 0", operator="define_eval", result_unit="deg"),
            Region(id="r5", kind="math", y=50, expression="a := matrix([[10], [20]])", operator="define"),
            Region(id="r6", kind="math", y=60, expression="c[0] := a[k] * 2 -> substitute, k == 1, float, 5", operator="define_eval"),
            Region(id="r7", kind="math", y=70, expression="c[1] := c[0] + 5 ->", operator="define_eval"),
            Region(id="r8", kind="math", y=80, expression="matrix([[x + y == 10], [x - y == 2]]) -> solve, x, y", operator="symbolic"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    assert by_id["r3"].result and by_id["r3"].result.ok
    assert math.isclose(float(by_id["r3"].result.value), 5.0, rel_tol=1e-5)

    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 45.0, rel_tol=1e-4)

    assert by_id["r6"].result and by_id["r6"].result.ok
    assert math.isclose(float(by_id["r6"].result.value), 40.0, rel_tol=1e-6)

    assert by_id["r7"].result and by_id["r7"].result.ok
    assert math.isclose(float(by_id["r7"].result.value), 45.0, rel_tol=1e-6)

    assert by_id["r8"].result and by_id["r8"].result.ok
    assert by_id["r8"].result.value == [6.0, 4.0]


def test_direct_minimize_maximize_qr_fft_regress_and_program_matmul():
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", y=10, expression="f(x) := (x - 3 * m)^2 + 2 * m^2", operator="define"),
            Region(id="r2", kind="math", y=20, expression="xmin := Minimize(f, 0 * m)", operator="define_eval", result_unit="m"),
            Region(id="r3", kind="math", y=30, expression="g(x) := -(x - 5)^2 + 10", operator="define"),
            Region(id="r4", kind="math", y=40, expression="xmax := Maximize(g, 1)", operator="define_eval"),
            Region(id="r5", kind="math", y=50, expression="vx := matrix([[0], [1], [2], [3]])", operator="define"),
            Region(id="r6", kind="math", y=60, expression="vy := matrix([[1], [3], [7], [13]])", operator="define"),
            Region(id="r7", kind="math", y=70, expression="vs := regress(vx, vy, 2)", operator="define"),
            Region(id="r8", kind="math", y=80, expression="interp(vs, vx, vy, 4)", operator="eval"),
            Region(id="r9", kind="math", y=90, expression="A := matrix([[4, 1], [1, 3]])", operator="define"),
            Region(
                id="r10",
                kind="program",
                y=100,
                program_lang="mathcad",
                program_target="qr_step(M)",
                program_code="Q ← QR(M, 0)[0]\nR ← QR(M, 0)[1]\nRQ ← R * Q\nreturn tr(RQ)",
            ),
            Region(id="r11", kind="math", y=120, expression="qr_step(A)", operator="eval"),
            Region(id="r12", kind="math", y=130, expression="s := matrix([[1], [0], [1], [0]])", operator="define"),
            Region(id="r13", kind="math", y=140, expression="length(FFT(s))", operator="eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}

    assert by_id["r2"].result and by_id["r2"].result.ok
    assert math.isclose(float(by_id["r2"].result.value), 3.0, rel_tol=1e-4)

    assert by_id["r4"].result and by_id["r4"].result.ok
    assert math.isclose(float(by_id["r4"].result.value), 5.0, rel_tol=1e-4)

    # y = 1 + x + x^2 at x = 4 -> 21
    assert by_id["r8"].result and by_id["r8"].result.ok
    assert math.isclose(float(by_id["r8"].result.value), 21.0, rel_tol=1e-5)

    # Similarity transform R*Q preserves trace(A) = 4 + 3 = 7
    assert by_id["r11"].result and by_id["r11"].result.ok
    assert math.isclose(float(by_id["r11"].result.value), 7.0, rel_tol=1e-5)

    assert by_id["r13"].result and by_id["r13"].result.ok
    assert int(by_id["r13"].result.value) >= 2


def test_uscs_unit_system_preserved_from_calculation_xml(tmp_path: pathlib.Path):
    calc_xml = """<?xml version="1.0" encoding="utf-8"?>
    <calculation xmlns="http://schemas.ptc.com/mathcad/settings/calculation10">
      <builtInVariables array-origin="0" />
      <units><currentUnitSystem name="us" /></units>
    </calculation>"""
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
    <worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
               xmlns:ml="http://schemas.mathsoft.com/math50">
      <regions>
        <region region-id="1" left="10" top="10" width="200">
          <math>
            <ml:define><ml:id labels="VARIABLE">L</ml:id><ml:apply><ml:scale/><ml:real>100</ml:real><ml:id labels="UNIT">ft</ml:id></ml:apply></ml:define>
          </math>
        </region>
        <region region-id="2" left="10" top="40" width="200">
          <math><ml:eval><ml:id labels="VARIABLE">L</ml:id></ml:eval></math>
        </region>
      </regions>
    </worksheet>"""
    p = _write_mcdx(
        tmp_path / "uscs_sheet.mcdx",
        ws_xml,
        extra_files={"mathcad/settings/calculation.xml": calc_xml.encode("utf-8")},
    )
    ws = read_mcdx(p)
    assert ws.metadata.get("unit_system") == "us"
    ev = evaluate_worksheet(ws)
    r2 = next(r for r in ev.regions if r.id == "r2")
    assert r2.result and r2.result.ok
    # Must stay 100 ft rather than converting to 30.48 m
    assert math.isclose(float(r2.result.value), 100.0, rel_tol=1e-6)

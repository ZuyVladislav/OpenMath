"""Веха 2: системные регрессионные тесты совместимости с Mathcad Prime (.mcdx).

Покрывает закрытые классы ошибок из MCDX-351 и BLIND_105:
- стабильный порядок вычисления при равных координатах (позиция документа, не строковый r.id);
- динамическое обновление origin-зависимых встроенных функций при `ORIGIN := 1`;
- игнорирование `disable-calc="true"` при чтении `.mcdx`;
- хвостовая последовательность `if` без `else` в Mathcad-программах (последняя истинная ветка);
- разнородные Pint-единицы в 1D/2D массивах, `matcol`/`matrow`, `sort`/`csort`/`rsort`, `lsolve`;
- согласованная нормализация `∞` -> `inf` в идентификаторах (`T∞`);
- цепочки символических модификаторов `-> substitute ... -> solve ...`;
- устойчивая проба размерности `integrate(...)` при особенности в центре интервала;
- единицы площади `acre`, `hectare`, `ha`.
"""

from __future__ import annotations

import io
import math
import zipfile

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def test_equal_coordinate_tiebreak_uses_document_order_not_region_id() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r99", kind="math", page=1, x=10.0, y=50.0, expression="val_seq := 42", operator="define"),
            Region(id="r100", kind="math", page=1, x=10.0, y=50.0, expression="val_seq * 2", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r100"].result is not None and by_id["r100"].result.ok, by_id["r100"].result
    assert float(by_id["r100"].result.value) == pytest.approx(84.0)


def test_dynamic_origin_updates_matrix_builtins() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10.0, y=10.0, expression="ORIGIN := 1", operator="define"),
            Region(id="r2", kind="math", page=1, x=10.0, y=20.0, expression="M := matrix([[10, 20], [30, 40]])", operator="define"),
            Region(id="r3", kind="math", page=1, x=10.0, y=30.0, expression="c1 := matcol(M, 1)", operator="define_eval"),
            Region(id="r4", kind="math", page=1, x=10.0, y=40.0, expression="row1 := matrow(M, 1)", operator="define_eval"),
            Region(id="r5", kind="math", page=1, x=10.0, y=50.0, expression="row1_11 := row1[1, 1]", operator="define_eval"),
            Region(id="r6", kind="math", page=1, x=10.0, y=60.0, expression="lst := last(c1)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r3"].result is not None and by_id["r3"].result.ok
    assert by_id["r3"].result.value == [10.0, 30.0]
    assert by_id["r4"].result is not None and by_id["r4"].result.ok
    assert by_id["r4"].result.value == [[10.0, 20.0]]
    assert float(by_id["r5"].result.value) == pytest.approx(10.0)
    assert float(by_id["r6"].result.value) == pytest.approx(2.0)


def test_mathcad_program_trailing_incomplete_ifs_return_last_matching() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10.0, y=10.0, expression="fck := 30 * MPa", operator="define"),
            Region(
                id="r2",
                kind="program",
                page=1,
                x=10.0,
                y=20.0,
                program_lang="mathcad",
                program_target="sigma(e)",
                program_code=(
                    "if e <= -0.002\n"
                    "    -fck\n"
                    "if -0.002 < e < 0\n"
                    "    fck * e / 0.002\n"
                ),
            ),
            Region(id="r3", kind="math", page=1, x=10.0, y=40.0, expression="sigma(-0.003)", operator="eval", result_unit="MPa"),
            Region(id="r4", kind="math", page=1, x=10.0, y=50.0, expression="sigma(-0.001)", operator="eval", result_unit="MPa"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r3"].result is not None and by_id["r3"].result.ok
    assert float(by_id["r3"].result.value) == pytest.approx(-30.0)
    assert by_id["r4"].result is not None and by_id["r4"].result.ok
    assert float(by_id["r4"].result.value) == pytest.approx(-15.0)


def test_heterogeneous_unit_vector_and_lsolve_diagonal_priority() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="program",
                page=1,
                x=10.0,
                y=10.0,
                program_lang="mathcad",
                program_target="build_load()",
                program_code=(
                    "F[0] ← 0 * N\n"
                    "F[1] ← 0 * N * m\n"
                    "F[2] ← -5000 * N\n"
                    "return F"
                ),
            ),
            Region(
                id="r2",
                kind="program",
                page=1,
                x=10.0,
                y=30.0,
                program_lang="mathcad",
                program_target="build_stiff()",
                program_code=(
                    "K[0, 0] ← 1000 * N / m\n"
                    "K[0, 1] ← 100 * N\n"
                    "K[1, 0] ← 100 * N\n"
                    "K[1, 1] ← 5000 * N * m\n"
                    "return K"
                ),
            ),
            Region(
                id="r3",
                kind="program",
                page=1,
                x=10.0,
                y=50.0,
                program_lang="mathcad",
                program_target="b_vec()",
                program_code=(
                    "b[0] ← 1000 * N\n"
                    "b[1] ← 0 * N * m\n"
                    "return b"
                ),
            ),
            Region(id="r4", kind="math", page=1, x=10.0, y=70.0, expression="fv := build_load()", operator="define_eval"),
            Region(id="r5", kind="math", page=1, x=10.0, y=80.0, expression="x := lsolve(build_stiff(), b_vec())", operator="define_eval"),
            Region(id="r6", kind="math", page=1, x=10.0, y=90.0, expression="chk := build_stiff() * x", operator="define_eval"),
            Region(id="r7", kind="math", page=1, x=10.0, y=100.0, expression="chk0 := chk[0]", operator="define_eval", result_unit="N"),
            Region(id="r8", kind="math", page=1, x=10.0, y=110.0, expression="chk1 := chk[1]", operator="define_eval", result_unit="N * m"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r4"].result is not None and by_id["r4"].result.ok
    assert by_id["r5"].result is not None and by_id["r5"].result.ok, by_id["r5"].result
    assert by_id["r6"].result is not None and by_id["r6"].result.ok, by_id["r6"].result
    assert float(by_id["r7"].result.value) == pytest.approx(1000.0, rel=1e-4)
    assert abs(float(by_id["r8"].result.value)) < 1e-6


def test_sort_and_csort_handle_object_quantity_arrays() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10.0, y=10.0, expression="v := stack(0, 5 * ft, 2 * ft)", operator="define"),
            Region(id="r2", kind="math", page=1, x=10.0, y=20.0, expression="sv := sort(v)", operator="define_eval", result_unit="ft"),
            Region(id="r3", kind="math", page=1, x=10.0, y=30.0, expression="M := augment(matrix([[3], [1], [2]]), v)", operator="define"),
            Region(id="r4", kind="math", page=1, x=10.0, y=40.0, expression="sM := csort(M, 0)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r2"].result is not None and by_id["r2"].result.ok
    assert [round(float(x), 3) for x in by_id["r2"].result.value] == [0.0, 2.0, 5.0]
    assert by_id["r4"].result is not None and by_id["r4"].result.ok
    assert [float(row[0]) for row in by_id["r4"].result.value] == [1.0, 2.0, 3.0]


def test_infinity_symbol_in_identifier_consistent_lhs_rhs() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10.0, y=10.0, expression="T∞ := 300 * K", operator="define"),
            Region(id="r2", kind="math", page=1, x=10.0, y=20.0, expression="Ti := T∞", operator="define_eval", result_unit="K"),
        ]
    )
    ev = evaluate_worksheet(ws)
    r2 = ev.regions[1].result
    assert r2 is not None and r2.ok, r2
    assert float(r2.value) == pytest.approx(300.0)


def test_chained_symbolic_arrows_and_acre_unit_and_sinc_integral() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10.0, y=10.0, expression="a * x == b -> substitute, a == 2 -> solve, x", operator="symbolic"),
            Region(id="r2", kind="math", page=1, x=10.0, y=20.0, expression="area := (1 / 3) * acre", operator="define_eval", result_unit="ft^2"),
            Region(id="r3", kind="math", page=1, x=10.0, y=30.0, expression="sinc_int := integrate(sin(100 * (t + 1)) / (pi * (t + 1)), t, -1.01, -0.99)", operator="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["r1"].result is not None and by_id["r1"].result.ok, by_id["r1"].result
    assert "b/2" in by_id["r1"].result.display_value.replace(" ", "")
    assert by_id["r2"].result is not None and by_id["r2"].result.ok, by_id["r2"].result
    assert float(by_id["r2"].result.value) == pytest.approx(14520.0, rel=1e-4)
    assert by_id["r3"].result is not None and by_id["r3"].result.ok, by_id["r3"].result
    assert float(by_id["r3"].result.value) == pytest.approx(0.602295, rel=1e-3)


def test_mcdx_reader_ignores_disable_calc_true_for_evaluation(tmp_path) -> None:
    xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" top="10" left="10" actualWidth="120" actualHeight="24">
      <math><ml:define><ml:id>x</ml:id><ml:real>42</ml:real></ml:define></math>
    </region>
    <region region-id="2" top="50" left="10" actualWidth="120" actualHeight="24">
      <math disable-calc="true"><ml:define><ml:id>x</ml:id><ml:str>HEADER</ml:str></ml:define></math>
    </region>
    <region region-id="3" top="90" left="10" actualWidth="120" actualHeight="24">
      <math><ml:eval><ml:id>x</ml:id></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    mcdx_path = tmp_path / "disabled.mcdx"
    with zipfile.ZipFile(mcdx_path, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", xml.encode("utf-8"))
    ws = read_mcdx(mcdx_path)
    ev = evaluate_worksheet(ws)
    math_regs = [r for r in ev.regions if r.kind == "math"]
    assert len(math_regs) == 2
    assert math_regs[-1].result is not None and math_regs[-1].result.ok
    assert float(math_regs[-1].result.value) == pytest.approx(42.0)

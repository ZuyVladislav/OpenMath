"""Веха 3: тесты полноценного языка программирования Mathcad Prime.

Покрывает:
- `if / else if / also if / else / otherwise` с локальными переменными и Pint-единицами;
- `for` по `mrange`, диапазонам `0..n` / `0, 2..10`, операторам `∈` и Pint-векторам;
- `while` с физическими единицами, `break`, `continue`, ранний `return`;
- многострочный и однострочный `try / on error` (ZeroDivisionError, DimensionalityError, неявный возврат);
- деструктуризацию строки `matrix([[a, b]])` и столбца `matrix([[a], [b]])` с единицами;
- чтение `<ml:break/>` и `<ml:continue/>` из `.mcdx`.
"""

from __future__ import annotations

import zipfile

import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def test_if_elif_also_if_otherwise_with_units() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="p1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="classify_stress(sig)",
                program_code=(
                    "if sig <= 100 * MPa\n"
                    "    return 1\n"
                    "else if sig <= 240 * MPa\n"
                    "    return 2\n"
                    "otherwise\n"
                    "    return 3\n"
                ),
            ),
            Region(id="e1", kind="math", page=1, x=10, y=30, expression="classify_stress(50 * MPa)", operator="eval"),
            Region(id="e2", kind="math", page=1, x=10, y=40, expression="classify_stress(180 * MPa)", operator="eval"),
            Region(id="e3", kind="math", page=1, x=10, y=50, expression="classify_stress(300 * MPa)", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert float(by_id["e1"].result.value) == pytest.approx(1.0)
    assert float(by_id["e2"].result.value) == pytest.approx(2.0)
    assert float(by_id["e3"].result.value) == pytest.approx(3.0)


def test_for_range_literal_while_break_continue_with_units() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="p1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="sum_even(n)",
                program_code=(
                    "acc ← 0 * m\n"
                    "for i in 1..n\n"
                    "    if i % 2 != 0\n"
                    "        continue\n"
                    "    if i > 8\n"
                    "        break\n"
                    "    acc ← acc + i * m\n"
                    "return acc\n"
                ),
            ),
            Region(
                id="p2",
                kind="program",
                page=1,
                x=10,
                y=30,
                program_lang="mathcad",
                program_target="sum_step()",
                program_code=(
                    "s ← 0\n"
                    "for k ∈ 0, 2..10\n"
                    "    s ← s + k\n"
                    "return s\n"
                ),
            ),
            Region(
                id="p3",
                kind="program",
                page=1,
                x=10,
                y=50,
                program_lang="mathcad",
                program_target="grow_len(limit_len)",
                program_code=(
                    "cur ← 100 * mm\n"
                    "steps ← 0\n"
                    "while cur < limit_len\n"
                    "    cur ← cur + 250 * mm\n"
                    "    steps ← steps + 1\n"
                    "    if steps >= 10\n"
                    "        break\n"
                    "return cur\n"
                ),
            ),
            Region(id="e1", kind="math", page=1, x=10, y=70, expression="sum_even(20)", operator="eval", result_unit="m"),
            Region(id="e2", kind="math", page=1, x=10, y=80, expression="sum_step()", operator="eval"),
            Region(id="e3", kind="math", page=1, x=10, y=90, expression="grow_len(1 * m)", operator="eval", result_unit="mm"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["e1"].result.ok and float(by_id["e1"].result.value) == pytest.approx(20.0)  # 2+4+6+8
    assert by_id["e2"].result.ok and float(by_id["e2"].result.value) == pytest.approx(30.0)  # 0+2+4+6+8+10
    assert by_id["e3"].result.ok and float(by_id["e3"].result.value) == pytest.approx(1100.0)


def test_for_loop_over_quantity_vector_preserves_units() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="L_vec := stack(1 * m, 2500 * mm, 50 * cm)", operator="define"),
            Region(
                id="p1",
                kind="program",
                page=1,
                x=10,
                y=20,
                program_lang="mathcad",
                program_target="total_len(vs)",
                program_code=(
                    "tot ← 0 * m\n"
                    "for v in vs\n"
                    "    tot ← tot + v\n"
                    "return tot\n"
                ),
            ),
            Region(id="e1", kind="math", page=1, x=10, y=40, expression="total_len(L_vec)", operator="eval", result_unit="m"),
        ]
    )
    ev = evaluate_worksheet(ws)
    e1 = ev.regions[-1].result
    assert e1 is not None and e1.ok, e1
    assert float(e1.value) == pytest.approx(4.0)


def test_try_on_error_multiline_implicit_return_and_inline() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="p1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="safe_div(a, b)",
                program_code=(
                    "try\n"
                    "    a / b\n"
                    "on error\n"
                    "    -1 * N\n"
                ),
            ),
            Region(
                id="p2",
                kind="program",
                page=1,
                x=10,
                y=30,
                program_lang="mathcad",
                program_target="safe_add(x, y)",
                program_code=(
                    "res ← try x + y on error 0 * m\n"
                    "return res\n"
                ),
            ),
            Region(
                id="p3",
                kind="program",
                page=1,
                x=10,
                y=50,
                program_lang="mathcad",
                program_target="inline_ret(a, b)",
                program_code="return try a / b on error 999\n",
            ),
            Region(id="e1", kind="math", page=1, x=10, y=70, expression="safe_div(10 * N, 2)", operator="eval", result_unit="N"),
            Region(id="e2", kind="math", page=1, x=10, y=80, expression="safe_div(10 * N, 0)", operator="eval", result_unit="N"),
            Region(id="e3", kind="math", page=1, x=10, y=90, expression="safe_add(2 * m, 3 * s)", operator="eval", result_unit="m"),
            Region(id="e4", kind="math", page=1, x=10, y=100, expression="inline_ret(5, 0)", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r for r in ev.regions}
    assert by_id["e1"].result.ok and float(by_id["e1"].result.value) == pytest.approx(5.0)
    assert by_id["e2"].result.ok and float(by_id["e2"].result.value) == pytest.approx(-1.0)
    assert by_id["e3"].result.ok and float(by_id["e3"].result.value) == pytest.approx(0.0)
    assert by_id["e4"].result.ok and float(by_id["e4"].result.value) == pytest.approx(999.0)


def test_column_destructuring_inside_program_with_units() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="p1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="span_ratio(pair)",
                program_code=(
                    "matrix([[a], [b]]) ← pair\n"
                    "return a / b\n"
                ),
            ),
            Region(id="e1", kind="math", page=1, x=10, y=30, expression="span_ratio(matrix([[6 * m], [2 * m]]))", operator="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    e1 = ev.regions[-1].result
    assert e1 is not None and e1.ok, e1
    assert float(e1.value) == pytest.approx(3.0)


def test_mcdx_reader_parses_break_and_continue_in_program(tmp_path) -> None:
    xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" top="10" left="10" actualWidth="200" actualHeight="120">
      <math>
        <ml:define>
          <ml:id>stop_sum</ml:id>
          <ml:program>
            <ml:localDefine><ml:id>s</ml:id><ml:real>0</ml:real></ml:localDefine>
            <ml:for>
              <ml:id>i</ml:id>
              <ml:apply><ml:range/><ml:real>1</ml:real><ml:real>10</ml:real></ml:apply>
              <ml:program>
                <ml:if>
                  <ml:test><ml:apply><ml:equal/><ml:id>i</ml:id><ml:real>3</ml:real></ml:apply></ml:test>
                  <ml:then><ml:continue/></ml:then>
                </ml:if>
                <ml:if>
                  <ml:test><ml:apply><ml:greaterThan/><ml:id>i</ml:id><ml:real>5</ml:real></ml:apply></ml:test>
                  <ml:then><ml:break/></ml:then>
                </ml:if>
                <ml:localDefine><ml:id>s</ml:id><ml:apply><ml:plus/><ml:id>s</ml:id><ml:id>i</ml:id></ml:apply></ml:localDefine>
              </ml:program>
            </ml:for>
            <ml:return><ml:id>s</ml:id></ml:return>
          </ml:program>
        </ml:define>
      </math>
    </region>
    <region region-id="2" top="160" left="10" actualWidth="100" actualHeight="24">
      <math><ml:eval><ml:id>stop_sum</ml:id></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    mcdx_path = tmp_path / "prog_ctrl.mcdx"
    with zipfile.ZipFile(mcdx_path, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", xml.encode("utf-8"))
    ws = read_mcdx(mcdx_path)
    ev = evaluate_worksheet(ws)
    prog_reg = [r for r in ev.regions if r.kind == "program"][0]
    assert "continue" in prog_reg.program_code
    assert "break" in prog_reg.program_code
    assert prog_reg.result is not None and prog_reg.result.ok, prog_reg.result
    assert float(prog_reg.result.value) == pytest.approx(12.0)  # 1+2+4+5


def test_for_range_float_step_and_mcdx_alsoif_otherwise(tmp_path) -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="p1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="sum_half()",
                program_code=(
                    "acc ← 0 * m\n"
                    "for x in 0, 0.5..2.0\n"
                    "    acc ← acc + x * m\n"
                    "return acc\n"
                ),
            ),
            Region(id="e1", kind="math", page=1, x=10, y=30, expression="sum_half()", operator="eval", result_unit="m"),
        ]
    )
    ev = evaluate_worksheet(ws)
    e1 = ev.regions[-1].result
    assert e1 is not None and e1.ok, e1
    assert float(e1.value) == pytest.approx(5.0)  # 0+0.5+1.0+1.5+2.0

    # Compact <ml:if> without <ml:test>/<ml:then> containing <ml:alsoIf> + <ml:otherwise>
    xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" top="10" left="10" actualWidth="200" actualHeight="100">
      <math>
        <ml:define>
          <ml:function><ml:id>zone</ml:id><ml:boundVars><ml:id>v</ml:id></ml:boundVars></ml:function>
          <ml:program>
            <ml:if>
              <ml:apply><ml:lessThan/><ml:id>v</ml:id><ml:real>0</ml:real></ml:apply>
              <ml:real>-1</ml:real>
              <ml:alsoIf>
                <ml:apply><ml:equal/><ml:id>v</ml:id><ml:real>0</ml:real></ml:apply>
                <ml:real>0</ml:real>
              </ml:alsoIf>
              <ml:otherwise><ml:real>1</ml:real></ml:otherwise>
            </ml:if>
          </ml:program>
        </ml:define>
      </math>
    </region>
    <region region-id="2" top="130" left="10" actualWidth="100" actualHeight="24">
      <math><ml:eval><ml:apply><ml:id>zone</ml:id><ml:real>-5</ml:real></ml:apply></ml:eval></math>
    </region>
    <region region-id="3" top="160" left="10" actualWidth="100" actualHeight="24">
      <math><ml:eval><ml:apply><ml:id>zone</ml:id><ml:real>0</ml:real></ml:apply></ml:eval></math>
    </region>
    <region region-id="4" top="190" left="10" actualWidth="100" actualHeight="24">
      <math><ml:eval><ml:apply><ml:id>zone</ml:id><ml:real>7</ml:real></ml:apply></ml:eval></math>
    </region>
  </regions>
</worksheet>
"""
    mcdx_path = tmp_path / "alsoif.mcdx"
    with zipfile.ZipFile(mcdx_path, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", xml.encode("utf-8"))
    ws2 = read_mcdx(mcdx_path)
    ev2 = evaluate_worksheet(ws2)
    vals = [float(r.result.value) for r in ev2.regions if r.kind == "math" and r.operator == "eval"]
    assert vals == pytest.approx([-1.0, 0.0, 1.0])


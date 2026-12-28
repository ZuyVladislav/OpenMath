"""Unit tests for milestone 26 iteration 2 (loop tail returns, orthogonal polynomials, eval-wrapped for)."""

from __future__ import annotations

import zipfile

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.models import Region, Worksheet


def test_program_trailing_for_loop_returns_last_tail_expr() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="arr",
                program_code=(
                    "for i in mrange(0, 2)\n"
                    "    res[i] ← (i + 1) * 10\n"
                    "    res"
                ),
            ),
            Region(id="r2", kind="math", page=1, x=10, y=50, expression="arr[2]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 30.0) < 1e-9


def test_program_nested_for_loop_returns_last_branch_value() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="M",
                program_code=(
                    "for i in mrange(0, 1)\n"
                    "    for j in mrange(0, 1)\n"
                    "        if i == j\n"
                    "            a[i, j] ← 1\n"
                    "            a\n"
                    "        else\n"
                    "            a[i, j] ← 0.5\n"
                    "            a"
                ),
            ),
            Region(id="r2", kind="math", page=1, x=10, y=60, expression="M[0, 1]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 0.5) < 1e-9


def test_orthogonal_polynomials_numeric_and_symbolic() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="Leg(2, 0.5)"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="Tcheb(3, 0.5)"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="W(n, x) := diff(Leg(n, x), x, x, 1)"),
            Region(id="r4", kind="math", page=1, x=10, y=70, expression="W(2, 0.5)"),
            Region(id="r5", kind="math", page=1, x=10, y=90, expression="Γ(5)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok and abs(float(ev.regions[0].result.value) - (-0.125)) < 1e-9
    assert ev.regions[1].result.ok and abs(float(ev.regions[1].result.value) - (-1.0)) < 1e-9
    assert ev.regions[3].result.ok and abs(float(ev.regions[3].result.value) - 1.5) < 1e-9
    assert ev.regions[4].result.ok and abs(float(ev.regions[4].result.value) - 24.0) < 1e-9


def test_mcdx_reader_parses_eval_wrapped_for_program(tmp_path) -> None:
    mcdx_path = tmp_path / "eval_for.mcdx"
    ws_xml = (
        '<worksheet xmlns="http://schemas.mathsoft.com/worksheet50" '
        'xmlns:ml="http://schemas.mathsoft.com/math50"><regions>'
        '<region region-id="1" top="10" left="10"><math><ml:define>'
        '<ml:id labels="VARIABLE">out</ml:id>'
        "<ml:eval><ml:for>"
        '<ml:id labels="VARIABLE">i</ml:id>'
        "<ml:range><ml:real>0</ml:real><ml:real>2</ml:real></ml:range>"
        "<ml:program>"
        '<ml:localDefine><ml:apply><ml:indexer/><ml:id labels="VARIABLE">v</ml:id>'
        '<ml:id labels="VARIABLE">i</ml:id></ml:apply>'
        '<ml:apply><ml:plus/><ml:id labels="VARIABLE">i</ml:id><ml:real>5</ml:real></ml:apply>'
        "</ml:localDefine>"
        '<ml:id labels="VARIABLE">v</ml:id>'
        "</ml:program></ml:for></ml:eval></ml:define></math></region>"
        '<region region-id="2" top="50" left="10"><math><ml:eval>'
        '<ml:apply><ml:indexer/><ml:id labels="VARIABLE">out</ml:id><ml:real>2</ml:real></ml:apply>'
        "</ml:eval></math></region>"
        "</regions></worksheet>"
    )
    with zipfile.ZipFile(mcdx_path, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", ws_xml)
    ws = read_mcdx(mcdx_path)
    assert ws.regions[0].kind == "program"
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok and abs(float(ev.regions[1].result.value) - 7.0) < 1e-9

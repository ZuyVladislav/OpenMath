"""Unit tests for milestone 26 Pareto engine and program fixes."""

from __future__ import annotations

from openmath.engine.evaluator import evaluate_worksheet
from openmath.models import Region, Worksheet


def test_program_setcol_handles_scalar_accumulator() -> None:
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
                program_code="A ← 0\ne ← matrix([[1], [2]])\nmatcol(A, 1) ← e\nA",
            ),
            Region(id="r2", kind="math", page=1, x=10, y=40, expression="M[1, 1]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 2.0) < 1e-9


def test_unicode_program_function_name_parses_params() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="nskär(w)",
                program_code="if w > 5\n    8\nelse\n    6",
            ),
            Region(id="r2", kind="math", page=1, x=10, y=40, expression="nskär(7)"),
            Region(id="r3", kind="math", page=1, x=10, y=60, expression="nskär(3)"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok and float(ev.regions[1].result.value) == 8.0
    assert ev.regions[2].result.ok and float(ev.regions[2].result.value) == 6.0


def test_builtin_math_function_not_shadowed_by_scalar_variable() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="tan := 0.5"),
            Region(id="r2", kind="math", page=1, x=10, y=30, expression="tan(0)"),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="tan + 1"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok and abs(float(ev.regions[1].result.value) - 0.0) < 1e-9
    assert ev.regions[2].result.ok and abs(float(ev.regions[2].result.value) - 1.5) < 1e-9


def test_program_vectorize_mul_is_elementwise() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="res",
                program_code="a ← matrix([[2], [3], [4]])\nb ← matrix([[10], [20], [30]])\nvectorize(a * b)",
            ),
            Region(id="r2", kind="math", page=1, x=10, y=40, expression="res[2, 0]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 120.0) < 1e-9


def test_ton_alias_matches_mathcad_short_ton() -> None:
    ws = Worksheet(
        regions=[
            Region(id="r1", kind="math", page=1, x=10, y=10, expression="x := 166 * kg / ton"),
            Region(
                id="r2",
                kind="math",
                page=1,
                x=10,
                y=30,
                expression="(x * (25 * kN / m**3) / g_0) / (kg / m**3)",
            ),
            Region(id="r3", kind="math", page=1, x=10, y=50, expression="1 * tonne / kg"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok
    assert abs(float(ev.regions[1].result.value) - 466.47855693189922) < 1e-2
    assert ev.regions[2].result.ok
    assert abs(float(ev.regions[2].result.value) - 1000.0) < 1e-6


def test_stack_mixed_object_and_quantity_vectors() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="out",
                program_code=(
                    "a ← matrix([[matrix([[1, 2], [3, 4]])], [5]])\n"
                    "f ← matrix([[10 * kN], [20 * __om_unit__('kN*m')]])\n"
                    "stack(a, f, 1e-3)"
                ),
            ),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok


def test_program_inverts_array_of_square_matrices() -> None:
    ws = Worksheet(
        regions=[
            Region(
                id="r1",
                kind="program",
                page=1,
                x=10,
                y=10,
                program_lang="mathcad",
                program_target="out",
                program_code=(
                    "t[0] ← matrix([[1, 0], [0, 2]])\n"
                    "t[1] ← matrix([[1, 0], [0, 4]])\n"
                    "((t)**(-1))[1]"
                ),
            ),
            Region(id="r2", kind="math", page=1, x=10, y=50, expression="out[0, 1]"),
            Region(id="r3", kind="math", page=1, x=10, y=70, expression="out[1, 1]"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result.ok
    assert ev.regions[1].result.ok and abs(float(ev.regions[1].result.value) - 0.0) < 1e-9
    assert ev.regions[2].result.ok and abs(float(ev.regions[2].result.value) - 0.25) < 1e-9


def test_mcdx_reader_skips_dynamic_page_number_header_and_parses_if_program(tmp_path) -> None:
    import zipfile

    from openmath.mcdx.reader import read_mcdx

    mcdx_path = tmp_path / "sample.mcdx"
    header_xml = (
        '<header xmlns="http://schemas.mathsoft.com/worksheet50"><regions>'
        '<region region-id="1" top="10" left="10"><fieldText>'
        '<text><FlowDocument xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation">'
        "<Paragraph>Page 66 of 66</Paragraph></FlowDocument></text>"
        '<pageNumber template="Page_@PageNo_of_@PagesTotal" />'
        "</fieldText></region></regions></header>"
    )
    ws_xml = (
        '<worksheet xmlns="http://schemas.mathsoft.com/worksheet50" '
        'xmlns:ml="http://schemas.mathsoft.com/math50"><regions>'
        '<region region-id="10" top="10" left="10"><math><ml:define>'
        '<ml:function><ml:id labels="VARIABLE">VF</ml:id>'
        '<ml:boundVars><ml:id labels="VARIABLE">L</ml:id></ml:boundVars></ml:function>'
        "<ml:if><ml:test><ml:apply><ml:lessThan/>"
        '<ml:id labels="VARIABLE">L</ml:id><ml:real>10</ml:real>'
        "</ml:apply></ml:test>"
        '<ml:then><ml:program><ml:localDefine><ml:id labels="VARIABLE">VF</ml:id><ml:real>2</ml:real></ml:localDefine></ml:program></ml:then>'
        '<ml:else><ml:program><ml:localDefine><ml:id labels="VARIABLE">VF</ml:id><ml:real>5</ml:real></ml:localDefine>'
        '<ml:id labels="VARIABLE">VF</ml:id></ml:program></ml:else>'
        "</ml:if></ml:define></math></region>"
        '<region region-id="11" top="40" left="10"><math><ml:eval><ml:apply>'
        '<ml:id labels="VARIABLE">VF</ml:id><ml:sequence><ml:real>3</ml:real></ml:sequence>'
        "</ml:apply></ml:eval></math></region>"
        '<region region-id="12" top="70" left="10"><math><ml:eval><ml:apply>'
        '<ml:id labels="VARIABLE">VF</ml:id><ml:sequence><ml:real>12</ml:real></ml:sequence>'
        "</ml:apply></ml:eval></math></region>"
        "</regions></worksheet>"
    )
    with zipfile.ZipFile(mcdx_path, "w") as zf:
        zf.writestr("mathcad/header.xml", header_xml)
        zf.writestr("mathcad/worksheet.xml", ws_xml)

    ws = read_mcdx(mcdx_path)
    assert ws.page_settings.header_text == ""
    assert ws.regions[0].kind == "program"
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result.ok and float(ev.regions[1].result.value) == 2.0
    assert ev.regions[2].result.ok and float(ev.regions[2].result.value) == 5.0

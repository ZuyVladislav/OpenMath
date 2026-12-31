"""Unit and round-trip tests for Milestone 51 (v0.9.4) systemic Prime 10 parity fixes.

Covers:
1. Float64 vectorized 1D range arithmetic without int64 wrap-around overflow.
2. Native Mathcad Prime <solveblock> export (matrix destructuring, solve_target, KEYWORD label, vertical clearance).
3. Solve block variable-scope isolation (bare eval and named target do not overwrite existing outer variables).
4. Native ORIGIN / system-variable & <ml:globalDefine> export without invalid <ml:eval> wrappers.
5. Indexed/function program targets (`N[t, p]`, `f(x)`) exported with <ml:indexer>/<ml:function> and registered as VARIABLE.
6. Inline math inside <text> regions: prose-only .mcdx mentions skipped, parent `left` inherited, .xmcd own `top` preserved.
7. Row-order preservation in write_mcdx for tightly compressed collapsed-area rows.
8. Numerically stable linear solve for `(A)^(-1) * B` on ill-conditioned matrices with Pint unit preservation.
"""

from __future__ import annotations

import math
import pathlib
import zipfile

from lxml import etree

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet
from openmath.xmcd.reader import parse_xmcd_xml


def test_vectorized_mrange_float64_no_int64_overflow() -> None:
    """Large integer range expressions (e.g. 10^7 * w * (-w^2 + 5e8) for w=1..50000) must use float64, never int64."""
    ws = Worksheet(
        title="Vectorized Float64 Range",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="w := mrange(1, 6000)", operator="define"),
            Region(
                id="r2",
                kind="math",
                x=10,
                y=25,
                expression="Z[w] := ((10)**(7) * w * (-((w)**(2)) + 5 * (10)**(8))) / (3.3 * (-((w)**(2)) + 2.961 * (10)**(7)) * (-((w)**(2)) + 56.22 * (10)**(7)))",
                operator="define",
            ),
            Region(id="r3", kind="math", x=10, y=40, expression="Z[5000]", operator="eval"),
            Region(id="r4", kind="math", x=10, y=55, expression="((10)**(7) * w * (-((w)**(2)) + 5 * (10)**(8)))", operator="eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    r3 = next(r for r in ev.regions if r.id == "r3")
    assert r3.result is not None and r3.result.ok
    w = 5000.0
    expected = ((10.0**7) * w * (-(w**2) + 5e8)) / (3.3 * (-(w**2) + 2.961e7) * (-(w**2) + 56.22e7))
    assert math.isclose(float(r3.result.value), expected, rel_tol=1e-10)

    r4 = next(r for r in ev.regions if r.id == "r4")
    assert r4.result is not None and r4.result.ok
    assert isinstance(r4.result.value, list) and len(r4.result.value) == 6000
    assert math.isclose(float(r4.result.value[4999]), (10.0**7) * 5000.0 * (-(5000.0**2) + 5e8), rel_tol=1e-10)


def test_solve_block_destructuring_and_target_mcdx_export_xsd(tmp_path: pathlib.Path) -> None:
    """Solve blocks with matrix destructuring or named solve_target export valid <ml:define> XML even if integration alias is cleared."""
    ws = Worksheet(
        title="Solve Block Export",
        regions=[
            Region(id="g1", kind="math", x=10, y=10, expression="x := 0", operator="define"),
            Region(id="g2", kind="math", x=40, y=10, expression="y := 0", operator="define"),
            Region(
                id="sb1",
                kind="solve",
                x=10,
                y=25,
                solve_mode="find",
                solve_func_name="matrix",
                solve_func_params=["[[x]", "[y]]"],
                guesses={"x": "0", "y": "0"},
                constraints=["x + y = 23", "x - y = -1"],
                targets=["x", "y"],
            ),
            Region(id="after1", kind="math", x=10, y=35, expression="x", operator="eval"),
            Region(
                id="sb2",
                kind="solve",
                x=10,
                y=90,
                solve_mode="find",
                solve_target="c",
                alias=None,
                alias_role=None,
                guesses={"z": "1"},
                constraints=["z^2 = 16"],
                targets=["z"],
            ),
            Region(id="after2", kind="math", x=10, y=100, expression="c", operator="eval"),
        ],
    )
    out = tmp_path / "solve_export.mcdx"
    write_mcdx(ws, out)

    val = validate_mcdx_archive(out)
    assert val["valid"], f"XSD errors: {val['errors']}"

    with zipfile.ZipFile(out, "r") as zf:
        root = etree.fromstring(zf.read("mathcad/worksheet.xml"))
    regs = root.xpath("./*[local-name()='regions']/*[local-name()='region']")
    sb_regs = [r for r in regs if r.xpath("./*[local-name()='solveblock']")]
    assert len(sb_regs) == 2

    # First solve block: matrix destructuring LHS + KEYWORD Find + vertical clearance before `after1`
    sb1_xml = etree.tostring(sb_regs[0], encoding="unicode")
    assert 'labels="KEYWORD"' in sb1_xml
    assert "<ml:matrix" in sb1_xml and 'rows="2" cols="1"' in sb1_xml
    assert sb_regs[0].get("height") is not None
    sb1_bottom = float(sb_regs[0].get("top")) + float(sb_regs[0].get("height"))
    after1_el = regs[3]
    assert float(after1_el.get("top")) >= sb1_bottom + 15.0

    # Second solve block: solve_target `c` preserved even with alias=None, and `c` after it is VARIABLE (not CONSTANT speed of light)
    sb2_xml = etree.tostring(sb_regs[1], encoding="unicode")
    assert ">c<" in sb2_xml and "<ml:define>" in sb2_xml
    after2_xml = etree.tostring(regs[5], encoding="unicode")
    assert 'labels="VARIABLE"' in after2_xml and 'labels="CONSTANT"' not in after2_xml

    # Full round-trip evaluation
    ws_rt = evaluate_worksheet(read_mcdx(out))
    ev_by_expr = {r.expression: r.result for r in ws_rt.regions if r.kind == "math"}
    assert math.isclose(float(ev_by_expr["x"].value), 11.0, rel_tol=1e-5)
    assert math.isclose(float(ev_by_expr["c"].value), 4.0, rel_tol=1e-5)


def test_solve_block_scope_isolation_preserves_outer_vars() -> None:
    """Bare `Find(x) =` (operator='eval') and named `sol := Find(x1, x2)` must not overwrite pre-existing outer variables."""
    ws = Worksheet(
        title="Solve Scope Isolation",
        regions=[
            Region(id="r1", kind="math", x=10, y=10, expression="x := 1.8", operator="define"),
            Region(
                id="sb_eval",
                kind="solve",
                x=10,
                y=25,
                operator="eval",
                solve_mode="find",
                guesses={"x": "1.8"},
                constraints=["ln(x) + (x + 1)^3 = 0"],
                targets=["x"],
            ),
            Region(id="r2", kind="math", x=10, y=50, expression="x_after := x", operator="define_eval"),
            Region(id="r3", kind="math", x=10, y=70, expression="u := 2", operator="define"),
            Region(id="r4", kind="math", x=30, y=70, expression="v := 3", operator="define"),
            Region(
                id="sb_named",
                kind="solve",
                x=10,
                y=85,
                operator="define",
                solve_mode="find",
                solve_target="sol_vec",
                guesses={"u": "2", "v": "3"},
                constraints=["u + v = 10", "u - v = 2"],
                targets=["u", "v"],
            ),
            Region(id="r5", kind="math", x=10, y=110, expression="u", operator="eval"),
            Region(id="r6", kind="math", x=30, y=110, expression="v", operator="eval"),
            Region(id="r7", kind="math", x=50, y=110, expression="sol_vec[0]", operator="eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    assert math.isclose(float(by_id["r2"].value), 1.8, rel_tol=1e-9)
    assert math.isclose(float(by_id["r5"].value), 2.0, rel_tol=1e-9)
    assert math.isclose(float(by_id["r6"].value), 3.0, rel_tol=1e-9)
    assert math.isclose(float(by_id["r7"].value), 6.0, rel_tol=1e-5)


def test_origin_and_global_define_mcdx_export(tmp_path: pathlib.Path) -> None:
    """ORIGIN := 1 and global_define must emit clean <ml:define>/<ml:globalDefine> without <ml:eval> or contextual=true."""
    ws = Worksheet(
        title="ORIGIN and GlobalDefine",
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="ORIGIN := 1", operator="define_eval"),
            Region(id="r1", kind="math", x=10, y=30, expression="v := matrix([[10], [20]])", operator="define"),
            Region(id="r2", kind="math", x=10, y=50, expression="v[1]", operator="eval"),
            Region(id="r3", kind="math", x=10, y=70, expression="k * 3", operator="eval"),
            Region(id="r4", kind="math", x=10, y=90, expression="k := 2", operator="global_define"),
        ],
    )
    out = tmp_path / "origin_global.mcdx"
    write_mcdx(ws, out)
    assert validate_mcdx_archive(out)["valid"]

    with zipfile.ZipFile(out, "r") as zf:
        root = etree.fromstring(zf.read("mathcad/worksheet.xml"))
    regs = root.xpath("./*[local-name()='regions']/*[local-name()='region']")
    orig_xml = etree.tostring(regs[0], encoding="unicode")
    assert 'labels="SYSTEM"' in orig_xml
    assert 'label-is-contextual="true"' not in orig_xml
    assert "<ml:eval>" not in orig_xml

    k_use_xml = etree.tostring(regs[3], encoding="unicode")
    assert 'labels="VARIABLE"' in k_use_xml
    gdef_xml = etree.tostring(regs[4], encoding="unicode")
    assert "<ml:globalDefine>" in gdef_xml and "<ml:eval>" not in gdef_xml

    ws_rt = evaluate_worksheet(read_mcdx(out))
    vals = {r.expression: r.result.value for r in ws_rt.regions if r.kind == "math" and r.result and r.result.ok}
    assert math.isclose(float(vals["v[1]"]), 10.0, rel_tol=1e-9)
    assert math.isclose(float(vals["k * 3"]), 6.0, rel_tol=1e-9)


def test_program_indexed_and_function_target_mcdx_export(tmp_path: pathlib.Path) -> None:
    """Indexed program target `N[t, p]` must emit <ml:indexer> and register `N` as VARIABLE (not Newton UNIT)."""
    ws = Worksheet(
        title="Program Indexed Target",
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="t := mrange(0, 2)", operator="define"),
            Region(id="r1", kind="math", x=40, y=10, expression="p := mrange(0, 2)", operator="define"),
            Region(
                id="p1",
                kind="program",
                x=10,
                y=25,
                program_lang="mathcad",
                program_target="N[t, p]",
                program_code="if t == p\n    10 + t\nelse\n    t + p",
            ),
            Region(id="r2", kind="math", x=10, y=60, expression="det(N)", operator="eval"),
            Region(
                id="p2",
                kind="program",
                x=10,
                y=80,
                program_lang="mathcad",
                program_target="f_step(u)",
                program_code="s ← u\nif s < 0\n    return -1\nelse\n    return 1",
            ),
            Region(id="r3", kind="math", x=10, y=110, expression="f_step(5)", operator="eval"),
        ],
    )
    out = tmp_path / "prog_idx.mcdx"
    write_mcdx(ws, out)
    assert validate_mcdx_archive(out)["valid"]

    with zipfile.ZipFile(out, "r") as zf:
        root = etree.fromstring(zf.read("mathcad/worksheet.xml"))
    regs = root.xpath("./*[local-name()='regions']/*[local-name()='region']")
    p1_xml = etree.tostring(regs[2], encoding="unicode")
    assert "<ml:indexer/>" in p1_xml
    assert ">N[t, p]<" not in p1_xml
    det_xml = etree.tostring(regs[3], encoding="unicode")
    assert 'labels="VARIABLE"' in det_xml and 'labels="UNIT"' not in det_xml
    p2_xml = etree.tostring(regs[4], encoding="unicode")
    assert "<ml:function>" in p2_xml and "<ml:boundVars>" in p2_xml

    ws_rt = evaluate_worksheet(read_mcdx(out))
    vals = {r.expression: r.result.value for r in ws_rt.regions if r.kind == "math" and r.result and r.result.ok}
    assert math.isclose(float(vals["det(N)"]), 1186.0, rel_tol=1e-6)
    assert math.isclose(float(vals["f_step(5)"]), 1.0, rel_tol=1e-9)


def test_mcdx_inline_prose_math_skipped_and_left_inherited(tmp_path: pathlib.Path) -> None:
    """Bare inline <ml:id> inside <text> without eval/define is skipped, while real inline eval inherits parent left."""
    ws_xml = """<?xml version="1.0" encoding="utf-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet50"
           xmlns:ml="http://schemas.mathsoft.com/math50">
  <regions>
    <region region-id="1" top="100" left="10" width="80">
      <math resultRef="0"><ml:define><ml:id labels="VARIABLE">α</ml:id><ml:real>1.1</ml:real></ml:define></math>
    </region>
    <region region-id="2" top="100" left="140" width="200">
      <text>
        <regions>
          <region region-id="3" text-caret-position="12">
            <math resultRef="1"><ml:id>α</ml:id></math>
          </region>
          <region region-id="4" text-caret-position="24">
            <math resultRef="2"><ml:eval><ml:id labels="VARIABLE">α</ml:id></ml:eval></math>
          </region>
        </regions>
      </text>
    </region>
  </regions>
</worksheet>"""
    mcdx = tmp_path / "inline_text.mcdx"
    with zipfile.ZipFile(mcdx, "w") as zf:
        zf.writestr("mathcad/worksheet.xml", ws_xml.encode("utf-8"))

    ws = read_mcdx(mcdx)
    math_regs = [r for r in ws.regions if r.kind == "math"]
    assert len(math_regs) == 2
    assert math_regs[0].expression == "α := 1.1"
    assert math_regs[1].expression == "α"
    # Inline eval must inherit parent text `left=140` (x > 35 mm), strictly right of `α := 1.1` (x ~ 2.65 mm)
    assert math_regs[1].x > math_regs[0].x + 25.0


def test_xmcd_inline_text_math_preserves_own_top_and_writer_row_order(tmp_path: pathlib.Path) -> None:
    """Mathcad 15 inline math inside <text> keeps its own `top`, and write_mcdx separates compressed rows vertically."""
    xmcd_xml = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.mathsoft.com/worksheet30" xmlns:ml="http://schemas.mathsoft.com/math30">
  <regions>
    <region region-id="1" left="114" top="77.25" width="300" height="60">
      <text>
        <p>Mass <region region-id="2" left="272.25" top="78" align-y="90">
          <math><ml:define><ml:id>a_var</ml:id><ml:real>5</ml:real></ml:define></math>
        </region> and <region region-id="3" left="114" top="95.25" align-y="111.75">
          <math><ml:define><ml:id>b_var</ml:id><ml:apply><ml:mult/><ml:real>4</ml:real><ml:id>a_var</ml:id></ml:apply></ml:define></math>
        </region></p>
      </text>
    </region>
  </regions>
</worksheet>"""
    ws = parse_xmcd_xml(xmcd_xml)
    sorted_math = [r for r in ws.sorted_regions() if r.kind == "math"]
    assert [r.expression for r in sorted_math] == ["a_var := 5", "b_var := 4 * a_var"]
    assert sorted_math[1].y > sorted_math[0].y + 5.0

    # Also verify write_mcdx enforces vertical separation when a lower row sits left of a prior row
    ws_tight = Worksheet(
        title="Tight Collapsed Rows",
        regions=[
            Region(id="r1", kind="math", x=2.0, y=30.44, expression="f(x) := -x - 1", operator="define"),
            Region(id="r2", kind="math", x=210.0, y=30.46, expression="f(0)", operator="eval"),
            Region(id="r3", kind="math", x=15.0, y=30.81, expression="f(x) := x + 8", operator="define"),
            Region(id="r4", kind="math", x=210.0, y=30.82, expression="f(0)", operator="eval"),
        ],
    )
    out = tmp_path / "tight_rows.mcdx"
    write_mcdx(ws_tight, out)
    with zipfile.ZipFile(out, "r") as zf:
        root = etree.fromstring(zf.read("mathcad/worksheet.xml"))
    tops = [float(r.get("top")) for r in root.xpath("./*[local-name()='regions']/*[local-name()='region']")]
    # r3 (left=15mm) must be pushed >= 30px below r2 (left=210mm) so Prime 10 does not evaluate r3 before r2
    assert tops[2] >= tops[1] + 29.9


def test_matrix_inverse_times_vector_uses_stable_linear_solve() -> None:
    """`(A)^(-1) * B` must solve via LU factorization (`linalg.solve`), preserving accuracy on ill-conditioned Vandermonde systems and Pint units."""
    ws = Worksheet(
        title="Stable Matrix Inverse Solve",
        regions=[
            Region(id="r0", kind="math", x=10, y=10, expression="x := matrix([[1.7], [1.8], [1.9], [2.0], [2.1], [2.2], [2.3], [2.4], [2.5], [2.6]])", operator="define"),
            Region(id="r1", kind="math", x=10, y=25, expression="y := matrix([[92], [52], [36], [26], [18], [12], [8], [6], [4], [4]])", operator="define"),
            Region(id="r2", kind="math", x=10, y=40, expression="X := augment(x^0, x^1, x^2, x^3, x^4, x^5)", operator="define"),
            Region(id="r3", kind="math", x=10, y=55, expression="b := ((transpose(X) * X))^(-1) * (transpose(X) * y)", operator="define"),
            Region(id="r4", kind="math", x=10, y=70, expression="sy := abs(X * b - y) / sqrt(10 - 6)", operator="define_eval"),
            Region(id="r5", kind="math", x=10, y=90, expression="K := matrix([[2, 1], [1, 3]]) * kN / m", operator="define"),
            Region(id="r6", kind="math", x=10, y=105, expression="F := matrix([[5], [10]]) * kN", operator="define"),
            Region(id="r7", kind="math", x=10, y=120, expression="u := (K)^(-1) * F", operator="define_eval"),
        ],
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    # True 60-digit exact residual norm is 1.09884449; explicit inv gives 1.09885419 (8.8e-6 error)
    assert math.isclose(float(by_id["r4"].value), 1.09884449, rel_tol=5e-7)
    # Unit-bearing `(K)^(-1) * F` -> [1, 3] m
    u_val = by_id["r7"].value
    assert math.isclose(float(u_val[0][0]), 1.0, rel_tol=1e-9)
    assert math.isclose(float(u_val[1][0]), 3.0, rel_tol=1e-9)
    assert by_id["r7"].unit == "m"

    # Mixed-unit object-dtype matrix `(M_mix)^(-1) * rhs` and complex `(Z)^(-1) * E` must fall back to `_inv_fn`, not elementwise 1/M
    ws_obj = Worksheet(
        title="Object-Dtype Matrix Inverse",
        regions=[
            Region(id="m1", kind="math", x=10, y=10, expression="M_mix := matrix([[1, 2 * V], [1, 4 * V]])", operator="define"),
            Region(id="m2", kind="math", x=10, y=25, expression="rhs := matrix([[5 * mA], [9 * mA]])", operator="define"),
            Region(id="m3", kind="math", x=10, y=40, expression="c_vec := (M_mix)^(-1) * rhs", operator="define"),
            Region(id="m4", kind="math", x=10, y=55, expression="c0 := c_vec[0]", operator="define_eval", result_unit="mA"),
            Region(id="m5", kind="math", x=10, y=70, expression="Z := matrix([[1, -1j], [0, 2]])", operator="define"),
            Region(id="m6", kind="math", x=10, y=85, expression="E := matrix([[2], [4]])", operator="define"),
            Region(id="m7", kind="math", x=10, y=100, expression="I := (Z)^(-1) * E", operator="define_eval"),
        ],
    )
    ev_obj = evaluate_worksheet(ws_obj)
    obj_by_id = {r.id: r.result for r in ev_obj.regions}
    assert obj_by_id["m4"].ok and math.isclose(float(obj_by_id["m4"].value), 1.0, rel_tol=1e-9)
    assert obj_by_id["m7"].ok
    v0 = obj_by_id["m7"].value[0]
    i0 = v0[0] if isinstance(v0, list) else v0
    assert isinstance(i0, dict) and math.isclose(float(i0["real"]), 2.0, rel_tol=1e-9) and math.isclose(float(i0["imag"]), 2.0, rel_tol=1e-9)

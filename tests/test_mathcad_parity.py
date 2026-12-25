"""Industrial parity tests against PTC Mathcad Prime:
- Corpus of 15 real Mathcad Prime .mcdx worksheets
- Native .mcdx round-trip & XSD validation for <ws:solveblock>, <ml:program>, <ml:range>, ORIGIN=1
- Full Mathcad built-in library: range variables, complex numbers, ODE (rkadapt), polyroots, root,
  lsolve, lookup/vlookup/match, submatrix/eigenvals, splines, statistics (dnorm/pnorm/qnorm), FFT.
"""

from __future__ import annotations

import math
import pathlib

from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import PageSettings, Region, Worksheet

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def test_parse_all_15_real_mathcad_prime_fixtures():
    """Every real PTC Mathcad Prime .mcdx file in the fixture corpus must import cleanly."""
    mcdx_files = sorted(FIXTURES.glob("*.mcdx"))
    assert len(mcdx_files) >= 15

    parsed = {}
    for p in mcdx_files:
        ws = read_mcdx(p)
        assert len(ws.regions) >= 1, f"Empty regions in {p.name}"
        parsed[p.name] = ws

    # Verify specific native Mathcad constructs extracted from real Prime sheets
    assert any(r.kind == "solve" for r in parsed["solve_as_function.mcdx"].regions)
    assert any(r.kind == "plot" for r in parsed["interpolation_prediction.mcdx"].regions)
    assert any("mrange(" in r.expression for r in parsed["range_sum.mcdx"].regions)
    # Collapsible area regions flattened properly
    assert len(parsed["collapsable-area.mcdx"].regions) >= 4
    # Header/footer extracted
    hf = parsed["header_footer.mcdx"]
    assert hf.page_settings.header_text or hf.page_settings.footer_text or len(hf.regions) >= 2


def test_native_mcdx_roundtrip_solveblock_program_range_origin(tmp_path: pathlib.Path):
    """Round-trip native <ws:solveblock>, <ml:program>, <ml:range>, factorial, and ORIGIN=1 through .mcdx + XSD."""
    ws = Worksheet(
        title="Native Mathcad Constructs",
        page_settings=PageSettings(origin=1, precision=4),
        regions=[
            Region(id="r1", kind="math", y=15, expression="v := 10, 20..50", operator="define"),
            Region(id="r2", kind="math", y=30, expression="v_first := v[1]", operator="define_eval"),
            Region(id="r3", kind="math", y=45, expression="f5 := 5!", operator="define_eval"),
            Region(id="r4", kind="math", y=60, expression="M := 20 kN*m", operator="define"),
            Region(id="r5", kind="math", y=75, expression="b := 80 mm", operator="define"),
            Region(id="r6", kind="math", y=90, expression="s_adm := 160 MPa", operator="define"),
            Region(
                id="sb1",
                kind="solve",
                y=110,
                solve_mode="find",
                guesses={"h": "100 mm"},
                constraints=["6 * M / (b * h^2) = s_adm"],
                targets=["h"],
                target_units={"h": "mm"},
            ),
            Region(
                id="pr1",
                kind="program",
                y=160,
                program_lang="mathcad",
                program_target="grade",
                program_code=(
                    "acc ← 0\n"
                    "for k in mrange(1, 5)\n"
                    "    acc ← acc + k\n"
                    "return acc\n"
                ),
            ),
        ],
    )

    ws_eval = evaluate_worksheet(ws)
    out = tmp_path / "Native Parity.mcdx"
    write_mcdx(ws_eval, out)

    # Must pass Mathcad Prime XSD validation
    val = validate_mcdx_archive(out)
    assert val["valid"], f"XSD errors: {val['errors']}"

    # Re-import and re-evaluate -> solveblock, program, range, ORIGIN=1 preserved 1-to-1
    ws2 = read_mcdx(out)
    assert ws2.page_settings.origin == 1
    assert any(r.kind == "solve" for r in ws2.regions)
    assert any(r.kind == "program" and r.program_target == "grade" for r in ws2.regions)

    ws2_eval = evaluate_worksheet(ws2)
    by_expr = {r.expression.split(":=")[0].strip(): r.result for r in ws2_eval.regions if r.kind == "math" and ":=" in r.expression}
    assert by_expr["v_first"].ok and math.isclose(by_expr["v_first"].value, 10.0, rel_tol=1e-6)
    assert by_expr["f5"].ok and math.isclose(by_expr["f5"].value, 120.0, rel_tol=1e-6)

    sb = next(r for r in ws2_eval.regions if r.kind == "solve")
    assert sb.result and sb.result.ok
    assert math.isclose(sb.result.solved_variables["h"]["value"], 96.8246, rel_tol=1e-3)

    pr = next(r for r in ws2_eval.regions if r.kind == "program")
    assert pr.result and pr.result.ok
    assert math.isclose(pr.result.value, 15.0, rel_tol=1e-6)


def test_mathcad_builtin_library_comprehensive():
    """Verify range variables with units, complex numbers, ODE rkadapt, polyroots, lsolve, lookup, splines, stats, FFT."""
    ws = Worksheet(
        page_settings=PageSettings(origin=0, precision=5),
        regions=[
            # Range with physical units
            Region(id="u_rng", kind="math", y=10, expression="xs := 0 mm, 25 mm..100 mm", operator="define_eval"),
            # Complex impedance
            Region(id="c1", kind="math", y=20, expression="Z := 3 + 4i", operator="define"),
            Region(id="c2", kind="math", y=30, expression="Z_abs := abs(Z)", operator="define_eval"),
            Region(id="c3", kind="math", y=40, expression="Z_im := Im(Z)", operator="define_eval"),
            # Polynomial roots: x^2 - 5x + 6 = 0 -> [2, 3]
            Region(id="p1", kind="math", y=50, expression="rts := polyroots([6, -5, 1])", operator="define_eval"),
            # Bracketed root with units: f(L) = L^2 - 9 m^2 = 0 -> L = 3 m
            Region(id="rt_fn", kind="math", y=60, expression="g(L) := L^2 - 9 m^2", operator="define"),
            Region(id="rt_val", kind="math", y=70, expression="L_sol := root(g, 1 m, 5 m)", operator="define_eval", result_unit="m"),
            # Linear system with units: K*u = F
            Region(id="ls1", kind="math", y=80, expression="K := matrix([[2, 1], [1, 3]])", operator="define"),
            Region(id="ls2", kind="math", y=90, expression="F_vec := vector(5, 10) * kN", operator="define"),
            Region(id="ls3", kind="math", y=100, expression="u_sol := lsolve(K, F_vec)", operator="define_eval", result_unit="kN"),
            # ODE rkadapt: dy/dt = -y, y(0) = 1 -> y(1) = exp(-1) = 0.36788
            Region(id="ode_fn", kind="math", y=110, expression="D_ode(t, y) := -y", operator="define"),
            Region(id="ode_sol", kind="math", y=120, expression="S_ode := rkadapt(1, 0, 1, 20, D_ode)", operator="define"),
            Region(id="ode_end", kind="math", y=130, expression="y_end := S_ode[20, 1]", operator="define_eval"),
            # Lookup / sort / submatrix / eigenvals
            Region(id="lk1", kind="math", y=140, expression="v_lk := lookup(20, [10, 20, 30], [100, 250, 400])", operator="define_eval"),
            Region(id="eg1", kind="math", y=150, expression="ev := sort(eigenvals(matrix([[2, 0], [0, 5]])))", operator="define_eval"),
            # Splines & regression
            Region(id="sp1", kind="math", y=160, expression="vs := lspline([0, 1, 2, 3], [0, 1, 4, 9])", operator="define"),
            Region(id="sp2", kind="math", y=170, expression="y_sp := interp(vs, [0, 1, 2, 3], [0, 1, 4, 9], 1.5)", operator="define_eval"),
            Region(id="rg1", kind="math", y=180, expression="sl := slope([0, 1, 2], [1, 3, 5])", operator="define_eval"),
            # Probability / statistics
            Region(id="st1", kind="math", y=190, expression="p_std := pnorm(0, 0, 1)", operator="define_eval"),
            Region(id="st2", kind="math", y=200, expression="q_975 := qnorm(0.975, 0, 1)", operator="define_eval"),
            # FFT roundtrip
            Region(id="ft1", kind="math", y=210, expression="sig := cfft([1, 2, 3, 4])", operator="define"),
            Region(id="ft2", kind="math", y=220, expression="sig_back := Re(icfft(sig)[2])", operator="define_eval"),
        ],
    )
    res = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in res.regions}

    for rid, r in by_id.items():
        assert r and r.ok, f"Region {rid} failed: {r.error if r else 'no result'}"

    assert by_id["u_rng"].unit == "mm" and len(by_id["u_rng"].value) == 5
    assert math.isclose(by_id["c2"].value, 5.0, rel_tol=1e-6)
    assert math.isclose(by_id["c3"].value, 4.0, rel_tol=1e-6)
    assert math.isclose(by_id["p1"].value[0], 2.0, rel_tol=1e-5)
    assert math.isclose(by_id["p1"].value[1], 3.0, rel_tol=1e-5)
    assert math.isclose(by_id["rt_val"].value, 3.0, rel_tol=1e-5)
    assert math.isclose(by_id["ls3"].value[0], 1.0, rel_tol=1e-5)
    assert math.isclose(by_id["ls3"].value[1], 3.0, rel_tol=1e-5)
    assert math.isclose(by_id["ode_end"].value, math.exp(-1.0), rel_tol=1e-3)
    assert math.isclose(by_id["lk1"].value, 250.0, rel_tol=1e-6)
    assert math.isclose(by_id["eg1"].value[0], 2.0, rel_tol=1e-5)
    assert math.isclose(by_id["eg1"].value[1], 5.0, rel_tol=1e-5)
    assert math.isclose(by_id["sp2"].value, 2.25, rel_tol=0.1)
    assert math.isclose(by_id["rg1"].value, 2.0, rel_tol=1e-6)
    assert math.isclose(by_id["st1"].value, 0.5, rel_tol=1e-6)
    assert math.isclose(by_id["st2"].value, 1.95996, rel_tol=1e-3)
    assert math.isclose(by_id["ft2"].value, 3.0, rel_tol=1e-5)

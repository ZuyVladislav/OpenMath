"""Pre-release security, parser, solver, .mcdx round-trip, and quadrature audit tests for v0.9.2."""

from __future__ import annotations

import pathlib

import numpy as np
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.program import ProgramLimitError, SecurityError, execute_program_block
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.models import Region, Worksheet


def test_program_on_error_handles_2d_matrix_indexing_and_quoted_commas() -> None:
    ws = Worksheet(
        title="Program on_error Delimiter Audit",
        regions=[
            Region(id="r1", kind="math", expression="M := matrix([[10, 20], [30, 40]])", y=10),
            Region(
                id="r2",
                kind="program",
                program_lang="mathcad",
                program_target="probe_mat(i, j)",
                program_code=(
                    'tag ← "literal on_error(1, 0) stays intact"\n'
                    "v ← on_error(M[i, j], -1)\n"
                    'msg ← on_error(1 / 0, "fallback, (ok)")\n'
                    'if msg == "fallback, (ok)" and tag == "literal on_error(1, 0) stays intact"\n'
                    "    return v\n"
                    "return -999"
                ),
                y=30,
            ),
            Region(id="r3", kind="math", expression="a := probe_mat(1, 0)", y=80),
            Region(id="r4", kind="math", expression="b := probe_mat(9, 9)", y=100),
        ],
    )
    ev = evaluate_worksheet(ws)
    res_map = {r.id: r.result for r in ev.regions}
    assert res_map["r3"] is not None and res_map["r3"].ok and res_map["r3"].value == pytest.approx(30.0)
    assert res_map["r4"] is not None and res_map["r4"].ok and res_map["r4"].value == pytest.approx(-1.0)


def test_program_sandbox_prevents_on_error_security_and_loop_limit_bypass() -> None:
    # 1. Runtime SecurityError from blocked NumPy attributes cannot be swallowed by inline `on_error`
    sec_inline = Region(
        id="p_sec1",
        kind="program",
        program_lang="mathcad",
        program_target="out",
        program_code="x ← on_error(np.testing, 42)\nreturn x",
    )
    with pytest.raises(SecurityError):
        execute_program_block(sec_inline, {})

    # 2. Block-form `try ... on error` in Mathcad or `try ... except Exception:` in Python cannot swallow SecurityError
    sec_try_py = Region(
        id="p_sec2",
        kind="program",
        program_lang="python",
        program_target="out",
        program_code="try:\n    out = getattr(np, 'loadtxt')\nexcept Exception:\n    out = 0",
    )
    with pytest.raises(SecurityError):
        execute_program_block(sec_try_py, {})

    # 3. Direct mutation/definition of internal dunder counters/guards is blocked at AST validation
    for payload in (
        "__om_steps__ = 0\nout = 1",
        "__om_check_time__ = lambda t: None\nout = 1",
        "def __evil__():\n    return 1\nout = __evil__()",
    ):
        reg_dunder = Region(
            id="p_dunder",
            kind="program",
            program_lang="python",
            program_target="out",
            program_code=payload,
        )
        with pytest.raises(SecurityError):
            execute_program_block(reg_dunder, {})

    # 4. Infinite loop inside Python program block (even wrapped in try/except) hits ProgramLimitError (RuntimeError)
    inf_py = Region(
        id="p_inf",
        kind="program",
        program_lang="python",
        program_target="out",
        program_code="out = 0\ntry:\n    while True:\n        out += 1\nexcept Exception:\n    out = -1",
    )
    with pytest.raises(ProgramLimitError, match="iteration limit"):
        execute_program_block(inf_py, {})


def test_solver_labeled_large_scale_and_chained_constraints() -> None:
    ws = Worksheet(
        title="Labeled Constraints Scaling & Chained Bounds",
        regions=[
            Region(
                id="s1",
                kind="solve",
                solve_mode="find",
                guesses={"x": "0.5", "y": "0.5"},
                constraints=[
                    "eq1 := 10^9 * x + 10^9 * y = 5 * 10^9",
                    "eq2 := 2 * 10^9 * x - 10^9 * y = 10^9",
                    "bnd := 0 <= x <= 4",
                ],
                targets=["x", "y"],
                y=20,
            ),
        ],
    )
    ev = evaluate_worksheet(ws)
    res = ev.regions[0].result
    assert res is not None and res.ok, res
    assert res.value["x"]["value"] == pytest.approx(2.0, rel=1e-6)
    assert res.value["y"]["value"] == pytest.approx(3.0, rel=1e-6)


def test_mcdx_unicode_function_unit_shadowed_params_and_g_context(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Unicode Function & Contextual Gravity Roundtrip",
        regions=[
            Region(id="r1", kind="math", expression="Поток(T, S) := 2 * T * S", y=15),
            Region(id="r2", kind="math", expression="res_f := Поток(3, 4)", y=35),
            Region(id="r3", kind="math", expression='lbl := "unit g stays g in string"', y=55),
            Region(
                id="r4",
                kind="program",
                program_lang="mathcad",
                program_target="loc_fn(x)",
                program_code="g ← x + 5\nreturn g * 2",
                y=75,
            ),
            Region(id="r5", kind="math", expression="res_loc := loc_fn(3)", y=115),
            Region(id="r6", kind="math", expression="W := 10 * kg * g_0", result_unit="N", y=135),
        ],
    )
    mcdx_path = tmp_path / "audit_roundtrip.mcdx"
    write_mcdx(ws, mcdx_path)
    report = validate_mcdx_archive(mcdx_path)
    assert report["valid"] is True, report

    ws_rt = evaluate_worksheet(read_mcdx(mcdx_path))
    vals = [r.result.value for r in ws_rt.regions if r.result and r.result.ok]
    assert any(isinstance(v, (int, float)) and abs(float(v) - 24.0) < 1e-9 for v in vals)
    assert any(v == "unit g stays g in string" for v in vals)
    assert any(isinstance(v, (int, float)) and abs(float(v) - 16.0) < 1e-9 for v in vals)
    assert any(isinstance(v, (int, float)) and abs(float(v) - 98.0665) < 1e-4 for v in vals)


def test_vectorized_gl_quadrature_propagates_context_into_user_functions() -> None:
    ws = Worksheet(
        title="Vectorized Quadrature Context Propagation",
        regions=[
            Region(id="r1", kind="math", expression="N := 15", y=10),
            Region(id="r2", kind="math", expression="k := mrange(1, N)", y=25),
            Region(id="r3", kind="math", expression="V(n, x) := sin(π * n * x) * sqrt(2)", y=40),
            Region(id="r4", kind="math", expression="U(x) := summation((1 / n) * V(n, x), n, 1, N)", y=55),
            Region(id="r5", kind="math", expression="y(x) := U(x)", y=70),
            Region(id="r6", kind="math", expression="cy[k] := integrate(y(x) * V(k, x), x, 0, 1)", y=85),
            Region(id="r7", kind="math", expression="cy[3]", y=105),
        ],
    )
    ev = evaluate_worksheet(ws)
    r7 = next(r for r in ev.regions if r.id == "r7")
    assert r7.result is not None and r7.result.ok
    assert float(r7.result.value) == pytest.approx(1.0 / 3.0, rel=1e-5)

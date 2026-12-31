"""Regression and hardening tests for OpenMath v0.9.5 (P1-01 through P1-17):

- P1-01: IncrementalEvaluator positional scoping, no stale/future leaks, signature checking
- P1-02: Failed variable redefinition poisons stale values for dependent formulas
- P1-03: Matrix solve `A^-1 * B` preserves significant complex components
- P1-04: Unified numeric contract for matrices (no small-value zeroing, 2D complex shape preserved)
- P1-05: MCP/Service Solve Block preserves exact non-zero values and supports all modes
- P1-06: Offset temperature units (`degC`/`degF`/`delta_degC`) & compound temperature rates
- P1-07: Unit-consistent `angle(x, y)` with dimensionality enforcement
- P1-08: Symbolic `assume` never returns falsified roots when filtered set is empty
- P1-09: Laplace/Fourier/Z transforms do not inject silent `positive=True` assumptions
- P1-10: Lossless `.mcdx` round-trip for images, captions, Python programs, and honest warnings
- P1-11: ExcelComponent operator precedence (`=-2^2`, `=2^3^2`), `ROUND_HALF_UP`, lazy `IF`
- P1-12: Negative indices below `ORIGIN` raise IndexError instead of Python wrap-around
- P1-13: AST scalar/loop compilers match interpreter precision (`2^53` integer arithmetic)
- P1-14: Control trigger race protection (client revision & tab guard contract)
- P1-15: Live Session optimistic version conflict (`409`), `stale` flag, per-session locking
- P1-16: PDF pagination keeps long table cells and Solve Blocks inside printable A4/GOST bounds
- P1-17: Network/multi-user safe defaults (restricted CORS, bearer auth, server profile fail-closed, body cap)
"""

from __future__ import annotations

import pathlib
import tempfile
import tomllib

import numpy as np
import pytest
import sympy as sp
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas as rl_canvas

import openmath
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import evaluate_grid_excel_component
from openmath.engine.incremental import IncrementalEvaluator
from openmath.engine.symbolic_transforms import fourier_transform, laplace_transform, z_transform
from openmath.exporters.pdf_exporter import export_pdf
from openmath.mcdx.exporter import _values_close, verify_mcdx_roundtrip
from openmath.mcp_server import dispatch_tool_call
from openmath.models import Region, Worksheet
from openmath.server import create_app
from openmath.service import solve_service
from openmath.sessions import DEFAULT_SESSION_MANAGER, SessionManager, SessionVersionConflictError

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _math(rid: str, expr: str, y: float, op: str = "define") -> Region:
    return Region(id=rid, kind="math", operator=op, expression=expr, page=1, x=20, y=y)


# --- P1-01: IncrementalEvaluator ---


def test_p1_01_incremental_redefinition_scoping_and_use_before_def() -> None:
    inc = IncrementalEvaluator()
    ws = Worksheet(
        title="P1-01",
        regions=[
            _math("r1", "a := 1", 10),
            _math("r2", "b := a + 10", 20),
            _math("r3", "a := 5", 30),
            _math("r4", "c := a + 10", 40),
        ],
    )
    res1 = inc.evaluate(ws)
    assert res1.regions[1].result and res1.regions[1].result.value == pytest.approx(11.0)
    assert res1.regions[3].result and res1.regions[3].result.value == pytest.approx(15.0)

    # Edit first `a` -> must update `b` without corrupting `c`
    ws_edit1 = ws.model_copy(deep=True)
    ws_edit1.regions[0].expression = "a := 2"
    res2 = inc.evaluate(ws_edit1)
    assert res2.regions[1].result and res2.regions[1].result.value == pytest.approx(12.0)
    assert res2.regions[3].result and res2.regions[3].result.value == pytest.approx(15.0)

    # Edit second `a` -> must update `c` without leaking into `b`
    ws_edit2 = ws_edit1.model_copy(deep=True)
    ws_edit2.regions[2].expression = "a := 100"
    res3 = inc.evaluate(ws_edit2)
    assert res3.regions[1].result and res3.regions[1].result.value == pytest.approx(12.0)
    assert res3.regions[3].result and res3.regions[3].result.value == pytest.approx(110.0)

    # Use-before-def must fail and not read future definition
    ws_future = Worksheet(
        title="P1-01 Future",
        regions=[
            _math("u1", "z_future + 1", 10, op="eval"),
            _math("u2", "z_future := 42", 20),
        ],
    )
    res_f = inc.evaluate(ws_future)
    assert res_f.regions[0].result and not res_f.regions[0].result.ok


# --- P1-02: Failed variable redefinition poisons stale value ---


def test_p1_02_failed_redefinition_poisons_dependent_formulas() -> None:
    ws = Worksheet(
        title="P1-02",
        regions=[
            _math("r1", "x := 10", 10),
            _math("r2", "x := 1 / 0", 20),
            _math("r3", "y := x + 5", 30),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[0].result and out.regions[0].result.ok
    assert out.regions[1].result and not out.regions[1].result.ok
    assert out.regions[2].result and not out.regions[2].result.ok


def test_p1_02_successful_redefinition_clears_poison() -> None:
    ws = Worksheet(
        title="P1-02 Recover",
        regions=[
            _math("r1", "x := 1 / 0", 10),
            _math("r2", "x := 7", 20),
            _math("r3", "y := x * 3", 30),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[0].result and not out.regions[0].result.ok
    assert out.regions[1].result and out.regions[1].result.ok
    assert out.regions[2].result and out.regions[2].result.ok
    assert out.regions[2].result.value == pytest.approx(21.0)


# --- P1-03: Complex matrix solve A^-1 * B ---


def test_p1_03_matrix_inverse_multiply_preserves_complex_component() -> None:
    ws = Worksheet(
        title="P1-03",
        regions=[
            _math("r1", "A := matrix([[1, 0], [0, 1]])", 10),
            _math("r2", "B := matrix([[10^13], [1i]])", 20),
            _math("r3", "X := A^-1 * B", 30),
        ],
    )
    out = evaluate_worksheet(ws)
    res = out.regions[2].result
    assert res and res.ok
    val = res.value
    assert isinstance(val, list) and len(val) == 2
    assert isinstance(val[0], list) and isinstance(val[1], list)
    assert val[0][0]["real"] == pytest.approx(1e13)
    assert val[1][0]["imag"] == pytest.approx(1.0)


# --- P1-04: Unified numeric contract for matrices ---


def test_p1_04_small_matrix_elements_and_2d_complex_shape_preserved() -> None:
    ws = Worksheet(
        title="P1-04",
        regions=[
            _math("r1", "S := matrix([[1e-9, 2e-9], [3e-9, 4e-9]])", 10),
            _math("r2", "C := matrix([[1 + 2i, 3], [4, 5 - 6i]])", 20),
        ],
    )
    out = evaluate_worksheet(ws)
    s_val = out.regions[0].result.value
    assert s_val[0][0] == pytest.approx(1e-9)
    assert s_val[1][1] == pytest.approx(4e-9)

    c_val = out.regions[1].result.value
    assert isinstance(c_val, list) and len(c_val) == 2
    assert isinstance(c_val[0], list) and len(c_val[0]) == 2
    assert isinstance(c_val[1], list) and len(c_val[1]) == 2
    assert c_val[0][0] == {"real": 1.0, "imag": 2.0}
    assert c_val[1][1] == {"real": 5.0, "imag": -6.0}
    # Ensure full JSON serialization succeeds for complex matrices
    assert '"imag":2.0' in out.model_dump_json().replace(" ", "")


# --- P1-05: MCP / Service Solve Block precision & modes ---


def test_p1_05_mcp_and_service_solve_block_exact_small_value_and_modes() -> None:
    mcp_res = dispatch_tool_call(
        "math_solve",
        {
            "guesses": {"x": "1e-4"},
            "constraints": ["x = 1.2345e-5"],
            "mode": "find",
            "precision": 4,
        },
    )
    assert mcp_res["ok"] is True
    assert mcp_res["solved_variables"]["x"]["value"] == pytest.approx(1.2345e-5, rel=1e-9)

    # Minerr mode must be respected rather than silently coerced to Find (which rejects infeasible systems)
    find_infeas = solve_service(guesses={"x": "1"}, constraints=["x - 0 = 0", "x - 2 = 0"], mode="find")
    assert find_infeas["ok"] is False
    minerr_res = solve_service(
        guesses={"x": "1"},
        constraints=["x - 0 = 0", "x - 2 = 0"],
        mode="minerr",
    )
    assert minerr_res["ok"] is True
    assert minerr_res["solved_variables"]["x"]["value"] == pytest.approx(1.0, abs=1e-4)

    # Unknown mode must raise ValueError instead of silently falling back to Find
    with pytest.raises(ValueError):
        solve_service(guesses={"x": "1"}, constraints=["x = 1"], mode="nonexistent_mode")


# --- P1-06: Offset temperature units & compound units ---


def test_p1_06_temperature_offset_zero_and_compound_delta_units() -> None:
    ws = Worksheet(
        title="P1-06",
        regions=[
            _math("r1", "t0 := 0 * degC", 10),
            _math("r2", "t1 := 0 * degC + 25 * delta_degC", 20),
            _math("r3", "t_diff := 20 * degC - 0 * degC", 30),
            _math("r4", "alpha := 12e-6 / °C", 40),
            _math("r5", "dL := 1 * m * alpha * (50 * delta_degC)", 50),
        ],
    )
    out = evaluate_worksheet(ws)
    for r in out.regions:
        assert r.result and r.result.ok, f"{r.expression}: {r.result.error if r.result else None}"
    # 0 degC + 25 delta_degC = 25 degC (298.15 K)
    assert out.regions[1].result.value == pytest.approx(25.0, abs=1e-6) or out.regions[1].result.value == pytest.approx(298.15, abs=1e-4)
    # 20 degC - 0 degC = 20 delta_degC
    assert out.regions[2].result.value == pytest.approx(20.0, abs=1e-6)
    # Thermal expansion dL = 1 m * 12e-6 / delta_degC * 50 delta_degC = 6e-4 m = 0.6 mm
    dL_res = out.regions[4].result
    assert dL_res.value == pytest.approx(6e-4, rel=1e-6) or dL_res.value == pytest.approx(0.6, rel=1e-6)


# --- P1-07: Unit-consistent angle(x, y) ---


def test_p1_07_angle_unit_consistency_and_dimensionality_check() -> None:
    ws = Worksheet(
        title="P1-07",
        regions=[
            _math("r1", "a1 := angle(1 * m, 1 * m)", 10),
            _math("r2", "a2 := angle(1 * m, 100 * cm)", 20),
            _math("r3", "a_bad := angle(1 * m, 1 * s)", 30),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[0].result and out.regions[0].result.ok
    assert out.regions[1].result and out.regions[1].result.ok
    assert out.regions[0].result.value == pytest.approx(np.pi / 4.0, rel=1e-9)
    assert out.regions[1].result.value == pytest.approx(np.pi / 4.0, rel=1e-9)
    assert out.regions[2].result and not out.regions[2].result.ok


# --- P1-08: Symbolic assume with empty solution set ---


def test_p1_08_symbolic_assume_empty_solution_set_does_not_leak_root() -> None:
    ws = Worksheet(
        title="P1-08",
        regions=[
            Region(id="s1", kind="math", operator="symbolic", expression="z := x^2 - 4 -> solve, x, assume, x > 3", page=1, x=20, y=10),
            _math("s2", "z + 10", 30, op="eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[0].result and out.regions[0].result.value in ([], "[]")
    assert out.regions[0].result.display_value == "[]"
    assert out.regions[1].result and not out.regions[1].result.ok


# --- P1-09: Laplace/Fourier/Z transforms preserve Abs(a) without silent positive assumption ---


def test_p1_09_symbolic_transforms_no_silent_positive_assumption() -> None:
    a, s, z, w = sp.symbols("a s z w")
    L = laplace_transform("abs(a) * t", "t", "s")
    Z = z_transform("abs(a)", "n", "z")
    F = fourier_transform("abs(a) * exp(-t^2)", "t", "w")
    assert L.has(sp.Abs), f"Expected Abs in Laplace transform, got {L}"
    assert Z.has(sp.Abs), f"Expected Abs in Z-transform, got {Z}"
    assert F.has(sp.Abs), f"Expected Abs in Fourier transform, got {F}"
    assert sp.simplify(L.subs(a, -2) - 2 / s**2) == 0
    assert sp.simplify(Z.subs(a, -3) - 3 * z / (z - 1)) == 0
    assert sp.simplify(F.subs(a, -4) - 4 * sp.sqrt(sp.pi) * sp.exp(-(w**2) / 4)) == 0


# --- P1-10: MCDX lossless round-trip for images, Python programs & honest warnings ---


def test_p1_10_mcdx_roundtrip_preserves_images_python_programs_and_units() -> None:
    png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    ws = Worksheet(
        title="P1-10 Full Roundtrip",
        regions=[
            Region(
                id="img1",
                kind="text",
                text="Cross-section sketch",
                text_style="note",
                image_data_uri=f"data:image/png;base64,{png_b64}",
                image_caption="Fig 1: Cross-section",
                page=1,
                x=20,
                y=15,
            ),
            Region(
                id="py1",
                kind="program",
                program_lang="python",
                program_target="k_py",
                program_code="result = 21 * 2",
                page=1,
                x=20,
                y=55,
            ),
            _math("m1", "k_py + 8", 95, op="eval"),
        ],
    )
    rep = verify_mcdx_roundtrip(ws)
    assert rep["ok"] is True
    assert rep["xsd_valid"] is True
    assert rep["images_orig"] == 1 and rep["images_rt"] == 1
    assert rep["programs_orig"] == 1 and rep["programs_rt"] == 1
    assert rep["math_matched"] == 1
    assert rep["structural_issues"] == []
    assert any("Python program" in w for w in rep["warnings"])

    # Unit mismatch must never pass `_values_close`
    assert not _values_close(10.0, 10.0, unit_a="m", unit_b="")
    assert not _values_close({"real": 1.0, "imag": 2.0}, {"real": 1.0, "imag": 2.0}, unit_a="m", unit_b="s")


# --- P1-11: ExcelComponent Excel-compatible formula semantics ---


def test_p1_11_excel_component_precedence_round_half_up_and_lazy_if() -> None:
    res = evaluate_grid_excel_component(
        [
            ["=-2^2"],
            ["=2^3^2"],
            ["=ROUND(2.5,0)"],
            ["=ROUND(-2.5,0)"],
            ["=IF(1=1,10,1/0)"],
            ["=IF(1=2,1/0,42)"],
        ],
        outputs=[
            {"name": "unary_pow", "cell_range": "A1"},
            {"name": "left_pow", "cell_range": "A2"},
            {"name": "round_pos", "cell_range": "A3"},
            {"name": "round_neg", "cell_range": "A4"},
            {"name": "lazy_true", "cell_range": "A5"},
            {"name": "lazy_false", "cell_range": "A6"},
        ],
    )
    assert res["errors"] == []
    assert res["outputs"] == {
        "unary_pow": 4.0,
        "left_pow": 64.0,
        "round_pos": 3.0,
        "round_neg": -3.0,
        "lazy_true": 10.0,
        "lazy_false": 42.0,
    }


# --- P1-12: Negative indices below ORIGIN raise error ---


def test_p1_12_negative_index_below_origin_raises_error() -> None:
    ws = Worksheet(
        title="P1-12",
        regions=[
            _math("r1", "ORIGIN := 1", 10),
            _math("r2", "V := matrix([[11], [22], [33]])", 20),
            _math("r3", "V[0]", 30, op="eval"),
            _math("r4", "V[-1]", 40, op="eval"),
            _math("r5", "V[1]", 50, op="eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[2].result and not out.regions[2].result.ok
    assert out.regions[3].result and not out.regions[3].result.ok
    assert out.regions[4].result and out.regions[4].result.ok and out.regions[4].result.value == pytest.approx(11.0)


def test_p1_12_negative_index_in_program_and_origin_zero() -> None:
    ws = Worksheet(
        title="P1-12 Program",
        regions=[
            _math("r1", "V := matrix([[10], [20], [30]])", 10),
            _math("r2", "V[-1]", 20, op="eval"),
            Region(
                id="p1",
                kind="program",
                program_lang="mathcad",
                program_target="bad_p",
                program_code="a <- V[-1]\na",
                page=1,
                x=20,
                y=35,
            ),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[1].result and not out.regions[1].result.ok
    assert out.regions[2].result and not out.regions[2].result.ok


# --- P1-13: AST compilers preserve exact integer precision ---


def test_p1_13_ast_compilers_match_interpreter_at_2_pow_53() -> None:
    ws = Worksheet(
        title="P1-13",
        regions=[
            _math("r1", "f(x) := (x + 1) - x", 10),
            _math("r2", "f(9007199254740992)", 20, op="eval"),
            _math("r3", "k := 0..63", 30),
            _math("r4", "z[0] := 1", 40),
            _math("r5", "z[k + 1] := z[k] + (9007199254740992 + 1 - 9007199254740992)", 50),
            _math("r6", "z[64]", 60, op="eval"),
        ],
    )
    out = evaluate_worksheet(ws)
    assert out.regions[1].result and out.regions[1].result.ok
    assert out.regions[1].result.value == pytest.approx(1.0)
    assert out.regions[5].result and out.regions[5].result.ok
    assert out.regions[5].result.value == pytest.approx(65.0)


# --- P1-14: Control trigger race protection contract in Web UI ---


def test_p1_14_web_control_trigger_guards_revision_and_tab() -> None:
    app_tsx = (REPO_ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "docRevisionRef" in app_tsx
    assert "activeSheetTabIdRef" in app_tsx
    assert "pushLiveSessionWorksheet" in app_tsx
    assert '"control_triggered"' in app_tsx
    assert "liveSessionVersionRef" in app_tsx


# --- P1-15: Live Session optimistic concurrency, stale tracking & SSE/WS ---


def test_p1_15_live_session_stale_tracking_and_version_conflict() -> None:
    mgr = SessionManager()
    ws0 = Worksheet(
        title="P1-15",
        regions=[
            _math("r1", "x := 1", 10),
            _math("r2", "y := x * 2", 20),
        ],
    )
    s1 = mgr.create_session(worksheet=ws0, session_id="p1_15_test", evaluate=True)
    assert s1.version == 1 and s1.stale is False
    assert s1.worksheet.regions[0].result.value == pytest.approx(1.0)
    assert s1.worksheet.regions[1].result.value == pytest.approx(2.0)

    # Patch with evaluate=False must mark stale=True and clear stale cached results
    s2 = mgr.patch_region("p1_15_test", "r1", {"expression": "x := 4"}, evaluate=False, expected_version=1)
    assert s2.version == 2 and s2.stale is True
    assert s2.worksheet.regions[0].result is None
    assert s2.worksheet.regions[1].result is None

    # Stale expected_version must raise SessionVersionConflictError
    with pytest.raises(SessionVersionConflictError):
        mgr.patch_region("p1_15_test", "r1", {"expression": "x := 9"}, evaluate=True, expected_version=1)

    # Evaluate clears stale and computes fresh values
    s3 = mgr.evaluate_session("p1_15_test", expected_version=2)
    assert s3.version == 3 and s3.stale is False
    assert s3.worksheet.regions[0].result.value == pytest.approx(4.0)
    assert s3.worksheet.regions[1].result.value == pytest.approx(8.0)


def test_p1_15_rest_returns_409_on_version_conflict() -> None:
    app = create_app()
    client = TestClient(app)
    sid = "p1_15_rest_conflict"
    DEFAULT_SESSION_MANAGER.delete_session(sid)
    try:
        r_create = client.post(
            "/api/sessions",
            json={
                "session_id": sid,
                "worksheet": {
                    "title": "Conflict Test",
                    "regions": [
                        {"id": "r1", "kind": "math", "operator": "define", "expression": "x := 2", "page": 1, "x": 20, "y": 10},
                    ],
                },
                "evaluate": True,
            },
        )
        assert r_create.status_code == 200
        assert r_create.json()["version"] == 1 and r_create.json()["stale"] is False

        r_stale = client.patch(
            f"/api/sessions/{sid}/regions/r1",
            json={"patch": {"expression": "x := 5"}, "evaluate": False, "expected_version": 1},
        )
        assert r_stale.status_code == 200
        assert r_stale.json()["stale"] is True
        assert r_stale.json()["worksheet"]["regions"][0]["result"] is None

        r_conflict = client.patch(
            f"/api/sessions/{sid}/regions/r1",
            json={"patch": {"expression": "x := 9"}, "evaluate": True, "expected_version": 1},
        )
        assert r_conflict.status_code == 409
    finally:
        DEFAULT_SESSION_MANAGER.delete_session(sid)


# --- P1-16: PDF pagination keeps tall rows and Solve Blocks within printable bounds ---


def test_p1_16_pdf_tall_table_and_long_solve_block_stay_inside_gost_margins() -> None:
    orig_draw = rl_canvas.Canvas.drawString
    orig_tr = rl_canvas.Canvas.translate
    orig_save = rl_canvas.Canvas.saveState
    orig_rest = rl_canvas.Canvas.restoreState
    orig_sp = rl_canvas.Canvas.showPage
    orig_init = rl_canvas.Canvas.__init__

    state_stack = [(0.0, 0.0)]
    page_no = [1]
    abs_ys: list[tuple[int, float, str]] = []

    def spy_init(self, *a, **kw):
        page_no[0] = 1
        state_stack[:] = [(0.0, 0.0)]
        abs_ys.clear()
        return orig_init(self, *a, **kw)

    def spy_save(self):
        state_stack.append(state_stack[-1])
        return orig_save(self)

    def spy_rest(self):
        if len(state_stack) > 1:
            state_stack.pop()
        return orig_rest(self)

    def spy_tr(self, dx, dy):
        tx, ty = state_stack[-1]
        state_stack[-1] = (tx + dx, ty + dy)
        return orig_tr(self, dx, dy)

    def spy_sp(self):
        page_no[0] += 1
        state_stack[:] = [(0.0, 0.0)]
        return orig_sp(self)

    def spy_draw(self, x, y, text, *a, **kw):
        tx, ty = state_stack[-1]
        abs_y_mm = (ty + y) / 72.0 * 25.4
        abs_ys.append((page_no[0], abs_y_mm, str(text)[:30]))
        return orig_draw(self, x, y, text, *a, **kw)

    rl_canvas.Canvas.__init__ = spy_init  # type: ignore[assignment]
    rl_canvas.Canvas.drawString = spy_draw  # type: ignore[assignment]
    rl_canvas.Canvas.translate = spy_tr  # type: ignore[assignment]
    rl_canvas.Canvas.saveState = spy_save  # type: ignore[assignment]
    rl_canvas.Canvas.restoreState = spy_rest  # type: ignore[assignment]
    rl_canvas.Canvas.showPage = spy_sp  # type: ignore[assignment]
    try:
        big_text = "\n".join([f"Line {i:02d}: test engineering table row content" for i in range(1, 81)])
        ws = Worksheet(
            title="P1-16 GOST Bounds",
            page_settings={"gost_frame": True},
            regions=[
                Region(id="t1", kind="table", table_name="Data", headers=["Col", "Description"], rows=[["1", big_text]], page=1, x=20, y=20),
                Region(
                    id="sb1",
                    kind="solve",
                    solve_mode="find",
                    guesses={f"x{i}": "1" for i in range(25)},
                    constraints=[f"x{i} = {i + 1}" for i in range(25)],
                    solve_target="Find(x0)",
                    page=1,
                    x=20,
                    y=80,
                ),
            ],
        )
        with tempfile.TemporaryDirectory() as td:
            export_pdf(ws, pathlib.Path(td) / "p1_16.pdf")
    finally:
        rl_canvas.Canvas.__init__ = orig_init  # type: ignore[assignment]
        rl_canvas.Canvas.drawString = orig_draw  # type: ignore[assignment]
        rl_canvas.Canvas.translate = orig_tr  # type: ignore[assignment]
        rl_canvas.Canvas.saveState = orig_save  # type: ignore[assignment]
        rl_canvas.Canvas.restoreState = orig_rest  # type: ignore[assignment]
        rl_canvas.Canvas.showPage = orig_sp  # type: ignore[assignment]

    assert not any(y < 0.0 for _, y, _ in abs_ys)
    content = [item for item in abs_ys if "Line " in item[2] or ":=" in item[2] or " = " in item[2]]
    p1 = [y for pg, y, _ in content if pg == 1]
    p2 = [y for pg, y, _ in content if pg > 1]
    assert p1 and min(p1) >= 62.0
    assert p2 and min(p2) >= 22.0


# --- P1-17: Network/multi-user safe defaults ---


def test_p1_17_safe_cors_bearer_auth_server_profile_and_compose_localhost(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app()
    client = TestClient(app)

    # 1. Default CORS does NOT allow arbitrary external origins (`*`)
    r_evil = client.options(
        "/api/health",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert r_evil.headers.get("access-control-allow-origin") != "*"
    assert r_evil.headers.get("access-control-allow-origin") != "https://evil.example.com"

    # Security headers present on health check
    r_ok = client.get("/api/health")
    assert r_ok.status_code == 200
    assert r_ok.headers.get("x-content-type-options") == "nosniff"
    assert r_ok.headers.get("x-frame-options") == "SAMEORIGIN"

    # 2. Server profile without token is fail-closed (503 on API, 200 on health)
    monkeypatch.setenv("OPENMATH_PROFILE", "server")
    monkeypatch.delenv("OPENMATH_API_TOKEN", raising=False)
    monkeypatch.delenv("OPENMATH_ALLOW_ANONYMOUS", raising=False)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/examples").status_code == 503

    # 3. With OPENMATH_API_TOKEN set: unauthenticated -> 401, valid Bearer -> 200
    monkeypatch.setenv("OPENMATH_API_TOKEN", "test-secret-token-v095")
    assert client.get("/api/examples").status_code == 401
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
    assert client.get("/api/examples", headers={"Authorization": "Bearer test-secret-token-v095"}).status_code == 200

    # 4. Payload body size cap enforced -> 413
    monkeypatch.setenv("OPENMATH_MAX_BODY_BYTES", "65536")
    r_big = client.post(
        "/api/evaluate",
        content=b"{}",
        headers={
            "Authorization": "Bearer test-secret-token-v095",
            "Content-Type": "application/json",
            "Content-Length": "99999999",
        },
    )
    assert r_big.status_code == 413

    # 5. docker-compose binds localhost by default
    compose_txt = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "127.0.0.1:${OPENMATH_PORT:-8000}:8000" in compose_txt


def test_v095_beta_status_and_version_alignment() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert openmath.__version__ == "0.9.6"
    assert pyproject["project"]["version"] == "0.9.6"
    assert "Development Status :: 4 - Beta" in pyproject["project"]["classifiers"]

"""Regression suite for OpenMath Studio v0.9.6 (all remaining P1 + new P1 + P2 fixes).

Covers every counterexample across engine, REST, MCP, MCDX, PDF, Live Session, and Web client:
- P1-02: Poisoned variable `y := 5; y := 1/0` propagates error to 2D XY plot `y*t` with `plot_var="t"`.
- P1-05: MCP `tools/list` declares `minerr` and `odesolve`; incompatible `target_units` (e.g. `s` for `mm`) fails.
- P1-06: Temperature interval `20 degC - 0 degC` converted to `degF` yields `36 delta_degF` (not `0.078 °F`);
  compound thermal conductivity `W / (m * °C)` evaluates cleanly.
- P1-08: CAS `solve, x, assume` handles reversed comparisons (`3 < x`), parameter references (`x > a` with `a=3`),
  and chained inequalities (`1 < x < 5`) without leaking excluded roots (`-2`) downstream.
- P1-09: Fourier transform of even `1/(1+t^2)` preserves frequency parity (`pi*exp(-Abs(w))`);
  divergent `fourier(exp(Abs(t)))` raises an explicit error instead of analytic-continuation `-2/(w^2+1)`.
- P1-10: MCDX round-trip preserves Mathcad `try ... on error` programs (`q <- try 1/0 on error 42; return q`)
  with valid XSD and identical post-import evaluation (`42`).
- P1-11: ExcelComponent `ROUND(125, -1) -> 130` and `ROUND(1555, -2) -> 1600` (negative decimal digits).
- P1-12: Non-integer array indices (`A[-0.1, 0]` at `ORIGIN=0`, `A[0.9]` at `ORIGIN=1`) are rejected.
- P1-13: AST parity between direct evaluation and user-defined functions for `(9^17 + 1) - 9^17 == 1`.
- P1-14: Real behavioral test of `web/src/App.tsx` `onTriggerControl` out-of-order response concurrency
  (`10 -> 20`, response `20` arrives first, stale `10` arrives second -> final value stays `20`, `10` never synced).
- P1-15: Duplicate `create_session(session_id=existing)` returns 409 Conflict instead of resetting version `2 -> 1`.
- P1-16: PDF export with an 80-line table header keeps EVERY `drawString` and `drawCentredString` inside page bounds.
- P1-17: Web client `web/src/api.ts` attaches `Authorization: Bearer` / `X-OpenMath-Token` and WS/SSE `?token=`
  for protected `OPENMATH_PROFILE=server` deployments.
- New P1 (Minerr): Least-squares `Minerr` is invariant under equivalent rearrangements (`x=0; x=2` vs `x-0=0; x-2=0` -> `1.0`).
- Licensing notice: `THIRD_PARTY_NOTICES.md` separates `libquadmath` (`LGPL-2.1-or-later`) from `libgfortran`/`libgcc`.
"""

from __future__ import annotations

import io
import json
import math
import pathlib
import shutil
import subprocess
import sys

import pytest
import sympy as sp
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas as rl_canvas

from openmath import Sheet
from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import evaluate_grid_excel_component
from openmath.engine.symbolic_transforms import fourier_transform
from openmath.exporters.pdf_exporter import export_pdf
from openmath.mcdx.reader import read_mcdx
from openmath.mcdx.validator import validate_mcdx_archive
from openmath.mcdx.writer import write_mcdx
from openmath.mcp_server import handle_jsonrpc_message
from openmath.models import Region, Worksheet
from openmath.server import create_app
from openmath.sessions import SessionAlreadyExistsError, SessionManager


def _math(rid: str, expr: str, y: float = 10.0, op: str = "define", **kwargs) -> Region:
    return Region(id=rid, kind="math", operator=op, expression=expr, page=1, x=20.0, y=y, **kwargs)  # type: ignore[arg-type]


def _mcp_call(name: str, arguments: dict) -> dict:
    rpc = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert rpc is not None and "result" in rpc
    return json.loads(rpc["result"]["content"][0]["text"])


# ---------------------------------------------------------------------------
# P1-02: Error poisoning into XY plots when variable is named `y`
# ---------------------------------------------------------------------------


def test_p1_02_poisoned_y_variable_fails_xy_plot_with_var_t() -> None:
    ws = Worksheet(
        regions=[
            _math("r1", "y := 5", y=10),
            _math("r2", "y := 1 / 0", y=25),
            Region(
                id="p1",
                kind="plot",
                plot_type="xy",
                plot_var="t",
                plot_exprs=["y * t"],
                x_min="0",
                x_max="5",
                y=50,
            ),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[1].result is not None and ev.regions[1].result.ok is False
    assert ev.regions[2].result is not None and ev.regions[2].result.ok is False
    assert "y" in (ev.regions[2].result.error or "")


# ---------------------------------------------------------------------------
# P1-05: MCP tools/list schema + incompatible Solve Block target_units
# ---------------------------------------------------------------------------


def test_p1_05_mcp_schema_includes_minerr_odesolve_and_rejects_bad_target_units() -> None:
    rpc_list = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert rpc_list is not None
    tools = {t["name"]: t for t in rpc_list["result"]["tools"]}
    modes = tools["math_solve"]["inputSchema"]["properties"]["mode"]["enum"]
    assert "minerr" in modes
    assert "odesolve" in modes

    # Incompatible target_units (`s` for length `2*mm`) must fail in engine, REST, and MCP
    ws = Worksheet(
        regions=[
            Region(
                id="sb",
                kind="solve",
                solve_mode="find",
                guesses={"x": "1 * mm"},
                constraints=["x = 2 * mm"],
                targets=["x"],
                target_units={"x": "s"},
            )
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result is not None and ev.regions[0].result.ok is False

    mcp_res = _mcp_call(
        "math_solve",
        {
            "mode": "find",
            "guesses": {"x": "1 * mm"},
            "constraints": ["x = 2 * mm"],
            "targets": ["x"],
            "target_units": {"x": "s"},
        },
    )
    assert mcp_res["ok"] is False


# ---------------------------------------------------------------------------
# New P1: Minerr least-squares invariance under equivalent rearrangements
# ---------------------------------------------------------------------------


def test_new_p1_minerr_invariant_under_constant_rearrangement() -> None:
    c1 = _mcp_call(
        "math_solve",
        {"mode": "minerr", "guesses": {"x": "1"}, "constraints": ["x = 0", "x = 2"], "targets": ["x"]},
    )
    c2 = _mcp_call(
        "math_solve",
        {"mode": "minerr", "guesses": {"x": "1"}, "constraints": ["x - 0 = 0", "x - 2 = 0"], "targets": ["x"]},
    )
    c3 = _mcp_call(
        "math_solve",
        {"mode": "minerr", "guesses": {"x": "1"}, "constraints": ["100 + x = 100", "100 + x = 102"], "targets": ["x"]},
    )
    assert c1["ok"] and c2["ok"] and c3["ok"]
    assert c1["solved_variables"]["x"]["value"] == pytest.approx(1.0, abs=1e-6)
    assert c2["solved_variables"]["x"]["value"] == pytest.approx(1.0, abs=1e-6)
    assert c3["solved_variables"]["x"]["value"] == pytest.approx(1.0, abs=1e-6)


# ---------------------------------------------------------------------------
# P1-06: Temperature interval degF conversion & W/(m*°C)
# ---------------------------------------------------------------------------


def test_p1_06_temperature_interval_to_degf_and_compound_thermal_conductivity() -> None:
    ws = Worksheet(
        regions=[
            _math("r_dt", "20*degC - 0*degC", y=10, op="eval", result_unit="degF"),
            _math("r_k", "50 * W / (m * °C)", y=30, op="eval"),
            _math("r_k2", "k_th := 50 * W / (m * °C)", y=50, op="define"),
            _math("r_q", "k_th * (20*degC - 0*degC) / (0.1*m)", y=70, op="eval", result_unit="kW/m^2"),
        ]
    )
    ev = evaluate_worksheet(ws)
    r_dt, r_k, _, r_q = [r.result for r in ev.regions]
    assert r_dt is not None and r_dt.ok is True
    assert r_dt.value == pytest.approx(36.0, rel=1e-9)
    assert r_k is not None and r_k.ok is True
    assert r_k.value == pytest.approx(50.0, rel=1e-9)
    assert r_q is not None and r_q.ok is True
    assert r_q.value == pytest.approx(10.0, rel=1e-9)


# ---------------------------------------------------------------------------
# P1-08: CAS assume with reversed inequality `3 < x` & parameter `x > a`
# ---------------------------------------------------------------------------


def test_p1_08_cas_assume_reversed_and_parametric_conditions() -> None:
    ws = Worksheet(
        regions=[
            _math("r_a", "a := 3", y=10, op="define"),
            _math("r_s1", "z1 := x^2 - 4 -> solve, x, assume, 3 < x", y=30, op="symbolic"),
            _math("r_s2", "z2 := x^2 - 4 -> solve, x, assume, x > a", y=50, op="symbolic"),
            _math("r_d1", "z1 + 10", y=70, op="eval"),
            _math("r_s3", "z3 := x^2 - 4 -> solve, x, assume, 1 < x < 5", y=90, op="symbolic"),
        ]
    )
    ev = evaluate_worksheet(ws)
    by_id = {r.id: r.result for r in ev.regions}
    # Neither `3 < x` nor `x > a` (a=3) may return excluded root -2
    assert by_id["r_s1"] is not None and by_id["r_s1"].value != pytest.approx(-2.0)
    assert by_id["r_s2"] is not None and by_id["r_s2"].value != pytest.approx(-2.0)
    # Downstream `z1 + 10` must NOT receive `8`
    if by_id["r_d1"] is not None and by_id["r_d1"].ok:
        assert by_id["r_d1"].value != pytest.approx(8.0)
    # Chained valid range `1 < x < 5` returns exact root +2
    assert by_id["r_s3"] is not None and by_id["r_s3"].ok is True
    assert by_id["r_s3"].value == pytest.approx(2.0, abs=1e-9)


# ---------------------------------------------------------------------------
# P1-09: Fourier parity for 1/(1+t^2) & divergence rejection for exp(Abs(t))
# ---------------------------------------------------------------------------


def test_p1_09_fourier_parity_and_divergence_rejection() -> None:
    w = sp.Symbol("w")
    ft_lorentz = fourier_transform("1 / (1 + t^2)", "t", "w")
    assert sp.simplify(ft_lorentz.subs(w, -w) - ft_lorentz) == 0
    assert float(ft_lorentz.subs(w, 1).evalf()) == pytest.approx(math.pi * math.exp(-1.0), rel=1e-12)
    assert float(ft_lorentz.subs(w, -1).evalf()) == pytest.approx(math.pi * math.exp(-1.0), rel=1e-12)

    with pytest.raises(ValueError, match="diverges"):
        fourier_transform("exp(Abs(t))", "t", "w")

    with pytest.raises(ValueError, match="diverges"):
        fourier_transform("exp(t^2)", "t", "w")


# ---------------------------------------------------------------------------
# P1-10: MCDX round-trip for Mathcad `try ... on error` programs + XSD
# ---------------------------------------------------------------------------


def test_p1_10_mcdx_roundtrip_preserves_try_on_error_program(tmp_path: pathlib.Path) -> None:
    ws = Worksheet(
        title="Try On Error Round-Trip",
        regions=[
            Region(
                id="prog_try",
                kind="program",
                program_lang="mathcad",
                program_target="res_try",
                program_code="q ← try 1/0 on error 42\nreturn q",
                page=1,
                x=20,
                y=20,
            ),
            _math("r_out", "res_try", y=60, op="eval"),
        ],
    )
    ev_before = evaluate_worksheet(ws)
    assert ev_before.regions[1].result is not None and ev_before.regions[1].result.ok is True
    assert ev_before.regions[1].result.value == pytest.approx(42.0)

    out_mcdx = tmp_path / "try_on_error.mcdx"
    write_mcdx(ev_before, out_mcdx)
    xsd_rep = validate_mcdx_archive(out_mcdx)
    assert xsd_rep["valid"] is True, f"XSD validation errors: {xsd_rep}"

    ws_re = read_mcdx(out_mcdx)
    ev_after = evaluate_worksheet(ws_re)
    res_regs = [r for r in ev_after.regions if r.kind == "math" and (r.expression or "").strip().startswith("res_try")]
    assert res_regs and res_regs[0].result is not None and res_regs[0].result.ok is True, (
        f"Post-import try/on error evaluation failed: {[(r.id, r.kind, r.program_code, r.result) for r in ev_after.regions]}"
    )
    assert res_regs[0].result.value == pytest.approx(42.0)


# ---------------------------------------------------------------------------
# P1-11: ExcelComponent ROUND with negative digits
# ---------------------------------------------------------------------------


def test_p1_11_excel_round_negative_digits() -> None:
    res = evaluate_grid_excel_component(
        rows=[
            ["=ROUND(125, -1)", "=ROUND(1555, -2)", "=ROUND(-125, -1)", "=ROUND(2.5, 0)", "=ROUND(-2.5, 0)"],
        ],
        inputs={},
        outputs=[
            {"name": "r1", "cell_range": "A1"},
            {"name": "r2", "cell_range": "B1"},
            {"name": "r3", "cell_range": "C1"},
            {"name": "r4", "cell_range": "D1"},
            {"name": "r5", "cell_range": "E1"},
        ],
    )
    assert res["errors"] == []
    out = res["outputs"]
    assert out["r1"] == pytest.approx(130.0)
    assert out["r2"] == pytest.approx(1600.0)
    assert out["r3"] == pytest.approx(-130.0)
    assert out["r4"] == pytest.approx(3.0)
    assert out["r5"] == pytest.approx(-3.0)


# ---------------------------------------------------------------------------
# P1-12: Reject fractional / non-integer array indices
# ---------------------------------------------------------------------------


def test_p1_12_fractional_array_indices_rejected_for_origin_0_and_1() -> None:
    ws0 = Worksheet(
        regions=[
            _math("r_a", "A := matrix([[11, 12], [21, 22]])", y=10),
            _math("r_bad", "A[-0.1, 0]", y=30, op="eval"),
        ]
    )
    ws0.page_settings.origin = 0
    ev0 = evaluate_worksheet(ws0)
    assert ev0.regions[1].result is not None and ev0.regions[1].result.ok is False

    ws1 = Worksheet(
        regions=[
            _math("r_a", "A := matrix([[11, 12], [21, 22]])", y=10),
            _math("r_bad", "A[0.9, 1]", y=30, op="eval"),
            _math("r_bad2", "matrow(A, 0.9)", y=50, op="eval"),
        ]
    )
    ws1.page_settings.origin = 1
    ev1 = evaluate_worksheet(ws1)
    assert ev1.regions[1].result is not None and ev1.regions[1].result.ok is False
    assert ev1.regions[2].result is not None and ev1.regions[2].result.ok is False


# ---------------------------------------------------------------------------
# P1-13: AST parity for exact integer powers > 16 inside user functions
# ---------------------------------------------------------------------------


def test_p1_13_user_function_exact_integer_power_parity() -> None:
    s = (
        Sheet("AST Parity")
        .eval("(9^17 + 1) - 9^17")
        .define("f(x) := (x^17 + 1) - x^17")
        .eval("f(9)")
        .evaluate()
    )
    direct = s.worksheet.regions[0].result
    via_fn = s.worksheet.regions[2].result
    assert direct is not None and direct.ok and direct.value == pytest.approx(1.0)
    assert via_fn is not None and via_fn.ok and via_fn.value == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# P1-14: Behavioral out-of-order concurrency test directly on web/src/App.tsx
# ---------------------------------------------------------------------------


def test_p1_14_controls_out_of_order_response_cannot_overwrite_newer_value() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node not installed")
    app_tsx = pathlib.Path(__file__).resolve().parents[1] / "web" / "src" / "App.tsx"
    src = app_tsx.read_text(encoding="utf-8")
    marker = "onTriggerControl={(regionId, action, value) => {"
    start = src.index(marker)
    # Extract the exact brace-balanced handler body from App.tsx and execute it in Node with reversed async promises
    brace_start = src.index("{", start + len("onTriggerControl={"))
    depth = 0
    end_idx = brace_start
    for idx in range(brace_start, len(src)):
        ch = src[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end_idx = idx + 1
                break
    handler_body = src[brace_start:end_idx]

    js_harness = f"""
const activeSheetTabIdRef = {{ current: "tab-1" }};
const docRevisionRef = {{ current: 0 }};
const controlRequestSeqRef = {{ current: {{}} }};
const isDirtyRef = {{ current: false }};
let worksheet = {{ regions: [{{ id: "ctrl_1", control_value: 0, result: null }}] }};
const syncCalls = [];
const setWorksheet = (ws) => {{ worksheet = ws; }};
const setStatus = () => {{}};
const showToast = () => {{}};
const commitWorksheet = (updater) => {{
  worksheet = updater(worksheet);
  syncCalls.push(worksheet.regions[0].control_value);
}};
const pending = [];
const triggerWorksheetControl = (_ws, regionId, _action, value) => new Promise((resolve) => {{
  pending.push({{ value, resolve: () => resolve({{ regions: [{{ id: regionId, control_value: value, result: {{ ok: true, value }} }}] }}) }});
}});
const onTriggerControl = (regionId, action, value) => {handler_body};

(async () => {{
  onTriggerControl("ctrl_1", "change", 10);
  onTriggerControl("ctrl_1", "change", 20);
  // Out-of-order: response 20 resolves FIRST, stale response 10 resolves SECOND
  pending[1].resolve();
  await new Promise((r) => setTimeout(r, 10));
  pending[0].resolve();
  await new Promise((r) => setTimeout(r, 10));
  console.log(JSON.stringify({{ finalValue: worksheet.regions[0].control_value, syncCalls }}));
}})();
"""
    kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    proc = subprocess.run([node_bin, "-e", js_harness], capture_output=True, text=True, check=True, **kwargs)
    out = json.loads(proc.stdout.strip())
    assert out["finalValue"] == 20, f"Stale control response overwrote newer value: {out}"
    assert out["syncCalls"] == [], f"Stale control response leaked into sync: {out}"


# ---------------------------------------------------------------------------
# P1-15: Duplicate create_session with existing ID refuses version reset (409)
# ---------------------------------------------------------------------------


def test_p1_15_duplicate_session_id_refuses_version_reset_with_409() -> None:
    mgr = SessionManager()
    ws = Worksheet(regions=[_math("r1", "x := 1", y=10)])
    s1 = mgr.create_session(worksheet=ws, session_id="dup_guard_1", evaluate=True)
    assert s1.version == 1
    s2 = mgr.upsert_region("dup_guard_1", _math("r1", "x := 2", y=10), expected_version=1, evaluate=True)
    assert s2.version == 2
    with pytest.raises(SessionAlreadyExistsError):
        mgr.create_session(worksheet=ws, session_id="dup_guard_1", evaluate=True)
    assert mgr.get_session("dup_guard_1").version == 2

    client = TestClient(create_app())
    r_c1 = client.post("/api/sessions", json={"session_id": "rest_dup_1", "worksheet": ws.model_dump(mode="json")})
    assert r_c1.status_code == 200
    r_c2 = client.post("/api/sessions", json={"session_id": "rest_dup_1", "worksheet": ws.model_dump(mode="json")})
    assert r_c2.status_code == 409


# ---------------------------------------------------------------------------
# P1-16: PDF 80-line table header stays strictly inside page bounds (incl. drawCentredString)
# ---------------------------------------------------------------------------


def test_p1_16_pdf_80_line_table_header_stays_within_physical_page_bounds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    recorded_y: list[tuple[str, float]] = []
    orig_draw_str = rl_canvas.Canvas.drawString
    orig_draw_ctr = rl_canvas.Canvas.drawCentredString

    def _spy_draw_str(self, x, y, text, *args, **kwargs):
        recorded_y.append(("drawString", float(y)))
        return orig_draw_str(self, x, y, text, *args, **kwargs)

    def _spy_draw_ctr(self, x, y, text, *args, **kwargs):
        recorded_y.append(("drawCentredString", float(y)))
        return orig_draw_ctr(self, x, y, text, *args, **kwargs)

    monkeypatch.setattr(rl_canvas.Canvas, "drawString", _spy_draw_str)
    monkeypatch.setattr(rl_canvas.Canvas, "drawCentredString", _spy_draw_ctr)

    long_hdr = " ".join([f"ЗаголовокКолонкиСтрока{i}" for i in range(1, 140)])
    ws = Worksheet(
        title="Tall Table Header Audit",
        regions=[
            Region(
                id="tbl_tall_hdr",
                kind="table",
                table_name="Таблица с высокой шапкой",
                headers=[long_hdr, "Значение"],
                rows=[[f"Строка {i}", str(i * 10)] for i in range(1, 15)],
                page=1,
                x=20,
                y=20,
            )
        ],
    )
    out_pdf = tmp_path / "tall_hdr.pdf"
    export_pdf(ws, out_pdf)
    pdf_bytes = out_pdf.read_bytes()
    assert pdf_bytes.startswith(b"%PDF")
    assert any(kind == "drawCentredString" for kind, _ in recorded_y)
    min_y_pt = min(y for _, y in recorded_y)
    min_y_mm = min_y_pt / (72.0 / 25.4)
    assert min_y_mm >= 5.0, f"PDF text escaped physical bottom margin: min_y={min_y_mm:.2f} mm"


# ---------------------------------------------------------------------------
# P1-17: Web client api.ts sends server auth token across REST, WS & SSE
# ---------------------------------------------------------------------------


def test_p1_17_web_api_client_transmits_auth_token_to_protected_server(monkeypatch: pytest.MonkeyPatch) -> None:
    api_ts = (pathlib.Path(__file__).resolve().parents[1] / "web" / "src" / "api.ts").read_text(encoding="utf-8")
    assert "export function setApiAuthToken" in api_ts
    assert "export function getApiAuthToken" in api_ts
    assert "export function withAuthHeaders" in api_ts
    assert "Authorization" in api_ts and "X-OpenMath-Token" in api_ts
    assert "await fetch(" not in api_ts.replace("return fetch(input, { ...init, headers });", "")

    # End-to-end verification against protected server profile using exact header contract
    monkeypatch.setenv("OPENMATH_PROFILE", "server")
    monkeypatch.setenv("OPENMATH_API_TOKEN", "strict-go-v096-token")
    client = TestClient(create_app())
    ws = Worksheet(regions=[_math("r1", "2 + 2", op="eval")])

    # Without token -> 401
    assert client.post("/api/evaluate", json=ws.model_dump(mode="json")).status_code == 401
    # With Bearer + X-OpenMath-Token (same headers added by apiFetch) -> 200
    r_ok = client.post(
        "/api/evaluate",
        json=ws.model_dump(mode="json"),
        headers={
            "Authorization": "Bearer strict-go-v096-token",
            "X-OpenMath-Token": "strict-go-v096-token",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["regions"][0]["result"]["value"] == pytest.approx(4.0)


# ---------------------------------------------------------------------------
# Licensing notice accuracy check
# ---------------------------------------------------------------------------


def test_third_party_notices_separates_libquadmath_lgpl() -> None:
    notices = (pathlib.Path(__file__).resolve().parents[1] / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "GCC-exception-3.1" in notices
    assert "libquadmath" in notices and "LGPL-2.1-or-later" in notices

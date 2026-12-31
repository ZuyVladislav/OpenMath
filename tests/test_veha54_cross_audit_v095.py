"""Pre-release cross-audit regression suite for OpenMath Studio v0.9.5.

Covers bypass and edge-case hardening across:
- Dimensional micro-scale Solve Block feasibility (`um`, `cm^4`, `mm^2`) and chained inequalities.
- Built-in `root()` residual verification across all arities (`root(expr, x)`, `root(expr, x, a, b)`, `root(fn, x0)`).
- Normative Design Checks for Russian violation phrases (`нарушено`, `брак`, `неудовлетворительно`) and `operator="define"` precision checks.
- Error-poisoned variable propagation into Plot regions.
- Elementwise complex preservation in `lsolve(A, B)` and matrix inversion `A^(-1)` / `inv(A)`.
- Physical dimensionality alignment in `atan2(x, y)`.
- Symbolic `solve` with keyword `assume` modifiers (`positive`, `negative`, `odd`, `x=positive`).
- Unified `ORIGIN` lower/upper index bounds in `submatrix`, `matcol`, `matrow`, `csort`, `rsort`, `vlookup`, `hlookup`.
- Standalone HTTP MCP server (`create_http_mcp_app`) authentication, server-profile fail-closed guard, body-size cap, and CORS headers.
"""

from __future__ import annotations

import json
import math

import pytest
from fastapi.testclient import TestClient

from openmath import Sheet
from openmath.audit_sheet import audit_worksheet
from openmath.checks import extract_design_checks
from openmath.engine.evaluator import evaluate_worksheet
from openmath.mcp_server import create_http_mcp_app, handle_jsonrpc_message
from openmath.models import Region, Worksheet
from openmath.server import create_app


def _math(rid: str, expr: str, y: float = 10.0, op: str = "define") -> Region:
    return Region(id=rid, kind="math", operator=op, expression=expr, page=1, x=20.0, y=y)  # type: ignore[arg-type]


def test_solve_block_micro_unit_infeasible_rejected_and_feasible_solved() -> None:
    app = create_app()
    client = TestClient(app)

    infeasible_cases = [
        ("find", "", {"w": "1.5 * um"}, ["w >= 2 * um", "w <= 1 * um"], ["w"]),
        ("minimize", "w", {"w": "1.5 * um"}, ["w >= 2 * um", "w <= 1 * um"], ["w"]),
        ("maximize", "w", {"w": "1.5 * um"}, ["w >= 2 * um", "w <= 1 * um"], ["w"]),
        ("find", "", {"Ix": "30 * cm^4"}, ["Ix >= 50 * cm^4", "Ix <= 10 * cm^4"], ["Ix"]),
        ("find", "", {"x": "0 * mm"}, ["x^2 + (0.1 * mm)^2 = 0 * mm^2"], ["x"]),
        ("find", "", {"x": "0"}, ["x^2 + 1e-7 = 0"], ["x"]),
        ("find", "", {"x": "-2"}, ["0 <= x <= -1"], ["x"]),
        ("find", "", {"x": "0"}, ["2 <= x <= 1"], ["x"]),
    ]
    for mode, obj, guesses, constrs, targets in infeasible_cases:
        ws = Worksheet(
            regions=[
                Region(
                    id="sb",
                    kind="solve",
                    solve_mode=mode,  # type: ignore[arg-type]
                    objective=obj,
                    guesses=guesses,
                    constraints=constrs,
                    targets=targets,
                )
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.ok is False, (
            f"Expected ok=False for infeasible {mode} {constrs}, got {ev.regions[0].result}"
        )

        # Verify via REST /api/evaluate
        r_rest = client.post("/api/evaluate", json=ws.model_dump(mode="json"))
        assert r_rest.status_code == 200
        assert r_rest.json()["regions"][0]["result"]["ok"] is False

        # Verify via MCP JSON-RPC tools/call -> math_solve
        rpc = handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "math_solve",
                    "arguments": {
                        "mode": mode,
                        "objective": obj,
                        "guesses": guesses,
                        "constraints": constrs,
                        "targets": targets,
                    },
                },
            }
        )
        assert rpc is not None
        assert rpc["result"]["structuredContent"]["ok"] is False

    # Valid micro-scale constrained optimization MUST still succeed accurately
    ws_ok = Worksheet(
        regions=[
            Region(
                id="sb_ok",
                kind="solve",
                solve_mode="minimize",
                objective="w",
                guesses={"w": "1.5 * um"},
                constraints=["w >= 1 * um", "w <= 2 * um"],
                targets=["w"],
                target_units={"w": "um"},
            )
        ]
    )
    ev_ok = evaluate_worksheet(ws_ok)
    res_ok = ev_ok.regions[0].result
    assert res_ok is not None and res_ok.ok is True
    assert res_ok.solved_variables is not None
    assert float(res_ok.solved_variables["w"]["value"]) == pytest.approx(1.0, rel=1e-3)


def test_builtin_root_rejects_unsolvable_equations_all_arities() -> None:
    s_bad = (
        Sheet("Root Negative Tests")
        .define("x0 := 0")
        .define_eval("r2_zero := root(x0^2 + 0.001, x0)")
        .define("x_far := 1000")
        .define_eval("r2_far := root(x_far^2 + 0.001, x_far)")
        .define_eval("r4_bracket := root(u^2 + 0.001, u, -2, 2)")
        .define("f_pos(z) := z^2 + 0.001")
        .define_eval("r_fn := root(f_pos, 0)")
        .evaluate()
    )
    by_id = {r.expression.split(":=")[0].strip(): r.result for r in s_bad.worksheet.regions if ":=" in r.expression}
    for key in ("r2_zero", "r2_far", "r4_bracket", "r_fn"):
        assert by_id[key] is not None and by_id[key].ok is False, f"{key} must reject unsolvable real root"

    s_good = (
        Sheet("Root Positive Tests")
        .define("x := 1.5")
        .define_eval("r2 := root(x^2 - 4, x)")
        .define_eval("r4 := root(u^2 - 9, u, 0, 5)")
        .define("g(z) := z^3 - 8")
        .define_eval("rf := root(g, 1.5)")
        .evaluate()
    )
    assert float(s_good["r2"]) == pytest.approx(2.0, rel=1e-6)
    assert float(s_good["r4"]) == pytest.approx(3.0, rel=1e-6)
    assert float(s_good["rf"]) == pytest.approx(2.0, rel=1e-6)


@pytest.mark.parametrize(
    "bad_phrase",
    [
        "Условие прочности нарушено",
        "Требование устойчивости нарушено",
        "Проверка: неудовлетворительно",
        "Результат контроля: брак",
    ],
)
def test_design_checks_violation_phrases_and_define_operator_precision(bad_phrase: str) -> None:
    ws_txt = Worksheet(regions=[_math("r1", f'state := "{bad_phrase}"', op="define")])
    chk = extract_design_checks(ws_txt)
    aud = audit_worksheet(ws_txt)
    assert chk.ok is False and chk.failed == 1 and chk.passed == 0
    assert chk.checks[0].status == "FAIL"
    assert aud.ok is False and aud.checks_failed == 1

    # Default `operator="define"` on explicit `util` and `k_safety` must enforce unrounded float64 checks
    ws_num = Worksheet(
        regions=[
            _math("r_u", "util := 1.0000004", y=10, op="define"),
            _math("r_k", "k_safety := 0.9999996", y=30, op="define"),
            _math("r_stiff", "k_fl := 18000000", y=50, op="define"),
        ]
    )
    chk_num = extract_design_checks(ws_num)
    aud_num = audit_worksheet(ws_num)
    assert chk_num.total_checks == 2
    assert chk_num.failed == 2 and chk_num.passed == 0 and chk_num.ok is False
    assert aud_num.ok is False and aud_num.checks_failed == 2


def test_poisoned_variable_blocks_plot_evaluation() -> None:
    ws = Worksheet(
        regions=[
            _math("r1", "x := 5", y=10),
            _math("r2", "x := 1 / 0", y=25),
            Region(
                id="p1",
                kind="plot",
                plot_type="xy",
                plot_exprs=["x * t"],
                plot_var="t",
                x_min="0",
                x_max="1",
                y=50,
            ),
        ]
    )
    ev = evaluate_worksheet(ws)
    plot_res = ev.regions[2].result
    assert plot_res is not None and plot_res.ok is False
    assert "invalid due to an earlier error" in (plot_res.error or "")


def test_lsolve_and_matrix_inverse_preserve_complex_components() -> None:
    ws = Worksheet(
        regions=[
            _math("r1", "A := matrix([[1, 0], [0, 1]])", y=10),
            _math("r2", "k := 0..1", y=25),
            _math("r3", "B[k] := 10^13 * (1 - k) + 1j * k", y=40),
            _math("r4", "X_ls := lsolve(A, B)", y=55, op="define_eval"),
            _math("r5", "D := matrix([[10^(-13), 0], [0, -1i]])", y=75),
            _math("r6", "D_inv := D^(-1)", y=95, op="define_eval"),
            _math("r7", "D_inv2 := inv(D)", y=115, op="define_eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    ls_json = json.dumps(ev.regions[3].result.value)  # type: ignore[union-attr]
    inv1_val = ev.regions[5].result.value  # type: ignore[union-attr]
    inv2_val = ev.regions[6].result.value  # type: ignore[union-attr]
    assert '"imag": 1.0' in ls_json
    assert inv1_val[0][0]["real"] == pytest.approx(1e13)
    assert inv1_val[1][1]["imag"] == pytest.approx(1.0)
    assert inv2_val[1][1]["imag"] == pytest.approx(1.0)


def test_atan2_enforces_physical_unit_compatibility() -> None:
    ws = Worksheet(
        regions=[
            _math("r1", "atan2(1 * m, 100 * cm)", y=10, op="eval"),
            _math("r2", "atan2(1 * m, 1 * s)", y=30, op="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[0].result is not None and ev.regions[0].result.ok is True
    assert math.isclose(float(ev.regions[0].result.value), math.pi / 4.0, rel_tol=1e-9)
    assert ev.regions[1].result is not None and ev.regions[1].result.ok is False


def test_symbolic_assume_keyword_modifiers_never_leak_invalid_roots() -> None:
    for expr_empty in (
        "z := x + 2 -> solve, x, assume, positive",
        "z := x + 2 -> solve, x, assume, x=positive",
    ):
        ws = Worksheet(
            regions=[
                Region(id="s1", kind="math", operator="symbolic", expression=expr_empty, y=10),
                _math("s2", "z + 10", y=35, op="eval"),
            ]
        )
        ev = evaluate_worksheet(ws)
        assert ev.regions[0].result is not None and ev.regions[0].result.display_value == "[]"
        assert ev.regions[1].result is not None and ev.regions[1].result.ok is False

    ws_ok = Worksheet(
        regions=[
            Region(id="s_neg", kind="math", operator="symbolic", expression="a := x^2 - 9 -> solve, x, assume, negative", y=10),
            _math("e_neg", "a + 10", y=30, op="eval"),
            Region(id="s_odd", kind="math", operator="symbolic", expression="b := (x - 2)*(x - 3) -> solve, x, assume, odd", y=50),
            _math("e_odd", "b * 2", y=70, op="eval"),
        ]
    )
    ev_ok = evaluate_worksheet(ws_ok)
    assert ev_ok.regions[1].result is not None and ev_ok.regions[1].result.value == pytest.approx(7.0)
    assert ev_ok.regions[3].result is not None and ev_ok.regions[3].result.value == pytest.approx(6.0)


@pytest.mark.parametrize(
    "bad_call",
    [
        "submatrix(M, 0, 1, 1, 2)",
        "submatrix(M, 1, 2, 0, 1)",
        "matcol(M, 0)",
        "matrow(M, 0)",
        "csort(M, 0)",
        "rsort(M, 0)",
        "vlookup(10, M, 0)",
        "hlookup(10, M, 0)",
    ],
)
def test_origin_bounds_enforced_across_matrix_slice_and_lookup_builtins(bad_call: str) -> None:
    ws = Worksheet(
        regions=[
            _math("r0", "ORIGIN := 1", y=10),
            _math("r1", "M := matrix([[10, 20], [30, 40]])", y=25),
            _math("r2", bad_call, y=45, op="eval"),
        ]
    )
    ev = evaluate_worksheet(ws)
    assert ev.regions[2].result is not None and ev.regions[2].result.ok is False, (
        f"Expected IndexError (ok=False) for {bad_call} with ORIGIN:=1, got {ev.regions[2].result}"
    )


def test_standalone_http_mcp_app_enforces_server_profile_auth_and_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = TestClient(create_http_mcp_app())

    # Restricted CORS & security headers
    r_cors = client.options(
        "/mcp",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "POST"},
    )
    assert r_cors.headers.get("access-control-allow-origin") not in ("*", "https://evil.example.com")

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.headers.get("x-content-type-options") == "nosniff"
    assert r_health.headers.get("x-frame-options") == "SAMEORIGIN"

    # Server profile without token is fail-closed (503)
    monkeypatch.setenv("OPENMATH_PROFILE", "server")
    monkeypatch.delenv("OPENMATH_API_TOKEN", raising=False)
    monkeypatch.delenv("OPENMATH_ALLOW_ANONYMOUS", raising=False)
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 503

    # Token enforcement (401 without token, 200 with Bearer token)
    monkeypatch.setenv("OPENMATH_API_TOKEN", "mcp-standalone-test-token")
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).status_code == 401
    r_authed = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        headers={"Authorization": "Bearer mcp-standalone-test-token"},
    )
    assert r_authed.status_code == 200
    assert "tools" in r_authed.json()["result"]

    # Request payload cap (413)
    monkeypatch.setenv("OPENMATH_MAX_BODY_BYTES", "65536")
    r_big = client.post(
        "/mcp",
        content=b"{}",
        headers={
            "Authorization": "Bearer mcp-standalone-test-token",
            "Content-Type": "application/json",
            "Content-Length": "99999999",
        },
    )
    assert r_big.status_code == 413

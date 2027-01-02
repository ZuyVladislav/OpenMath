"""Milestone 58 (OM-M58): Independent pre-release cross-audit regression suite for v0.9.7.

Covers:
1. ExcelComponent error propagation (#DIV/0!, #REF!, #NAME?, #VALUE!, #CIRC!, and out-of-bounds
   sheet references like Sheet99!Z9999999): never binds 0 or raw error strings as ok=True variables,
   and poisons stale upstream definitions.
2. Full semantic parity between native Rust (`rust_ironcalc`) and pure-Python (`python`) backends
   on multi-sheet formulas, Cyrillic `Ё`/`ё` functions & sheet names (`СЧЁТЕСЛИ`, `Расчёт`),
   `ИСТИНА`/`ЛОЖЬ`, `ROUND(125, -1) == 130`, Russian decimal commas (`0,126` with `;`),
   `DefinedName`, and `StructuredTable` (`Loads[@Qty]`, `Loads[LineTotal]`).
3. Bounded O(1) LRU + TTL memory in `_SlidingWindowRateLimiter` under high-cardinality IP floods,
   streaming chunked-body `413` enforcement without `Content-Length` (and invalid `Content-Length`
   rejection) across both FastAPI and standalone HTTP MCP, and duplicate-slash URL auth hardening.
4. Isolated subprocess worker timeout termination (`0` orphan processes) and stdio IPC isolation.
5. `MathRegionCard.tsx` KaTeX fallback HTML escaping / `React.memo` `worksheetVars` sync and exact
   transitive Rust crate SPDX licenses in CycloneDX 1.5 SBOM.
"""

from __future__ import annotations

import base64
import os
import pathlib
import time
from typing import Iterator

from fastapi.testclient import TestClient
import pytest

from openmath.engine.evaluator import evaluate_worksheet
from openmath.engine.excel_component import (
    evaluate_grid_excel_component,
    evaluate_workbook_excel,
    grid_to_xlsx_bytes,
    is_rust_excel_available,
    recalculate_embedded_xlsx,
    workbook_to_xlsx_bytes,
)
from openmath.mcp_server import create_http_mcp_app
from openmath.models import Region, Worksheet
from openmath.sbom import generate_sbom, summarize_sbom
from openmath.server import _SlidingWindowRateLimiter, create_app
from openmath.server_worker import IsolatedEvalWorker, WorkerConfig, WorkerTimeoutError

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_BACKENDS = ("rust_ironcalc", "python") if is_rust_excel_available() else ("python",)


@pytest.mark.parametrize("backend", _BACKENDS)
@pytest.mark.parametrize(
    "bad_formula",
    [
        "=1/0",
        "=Sheet99!Z9999999",
        "=Sheet1!Z9999999",
        "=Sheet99!A1",
        "=NONEXISTENT_FN(42)",
        '=VALUE("abc")',
    ],
)
def test_excel_component_errors_never_return_ok_zero_or_error_string(
    backend: str,
    bad_formula: str,
) -> None:
    # 1. Grid evaluation must record error and omit poisoned output from `outputs`
    res_grid = evaluate_grid_excel_component(
        [[bad_formula]],
        outputs=[{"name": "y_out", "cell_range": "A1"}],
        backend=backend,
    )
    assert res_grid["errors"], f"Expected error for {bad_formula} on {backend}"
    assert "y_out" not in res_grid["outputs"]

    # 2. Embedded .xlsx recalculation must also record error and never emit 0.0
    xlsx_raw = workbook_to_xlsx_bytes({"Sheet1": [[bad_formula]]})
    res_xlsx = recalculate_embedded_xlsx(
        xlsx_raw,
        outputs=[{"name": "y_out", "cell_range": "A1"}],
        backend=backend,
    )
    assert res_xlsx["errors"], f"Expected .xlsx error for {bad_formula} on {backend}"
    assert "y_out" not in res_xlsx["outputs"]


@pytest.mark.parametrize(
    "bad_formula",
    [
        "=1/0",
        "=Sheet99!Z9999999",
        "=Sheet99!A1",
        "=NONEXISTENT_FN(42)",
        '=VALUE("abc")',
    ],
)
def test_worksheet_excel_component_poisons_downstream_math_regions(bad_formula: str) -> None:
    # Define `y := 100 * kN` upstream, then fail to redefine `y` in ExcelComponent:
    # downstream `y =` and `z := y + 5 * kN` MUST fail (ok=False), never returning 0 or 100 kN!
    xlsx_raw = workbook_to_xlsx_bytes({"Sheet1": [[bad_formula]]})
    for use_embedded in (False, True):
        xl_reg = (
            Region(
                id="r_xl",
                kind="table",
                y=30,
                headers=["A"],
                rows=[["0"]],
                excel_xlsx_b64=base64.b64encode(xlsx_raw).decode("ascii"),
                excel_outputs=[{"name": "y", "cell_range": "A1", "unit": "kN"}],
            )
            if use_embedded
            else Region(
                id="r_xl",
                kind="table",
                y=30,
                headers=["A"],
                rows=[[bad_formula]],
                excel_outputs=[{"name": "y", "cell_range": "A1", "unit": "kN"}],
            )
        )
        ws = Worksheet(
            regions=[
                Region(id="r_up", kind="math", y=10, expression="y := 100 * kN", operator="define"),
                xl_reg,
                Region(id="r_eval", kind="math", y=60, expression="y =", operator="eval"),
                Region(id="r_use", kind="math", y=80, expression="z := y + 5 * kN", operator="define_eval"),
            ]
        )
        ev = evaluate_worksheet(ws)
        by_id = {r.id: r for r in ev.regions}
        assert by_id["r_xl"].result is not None and not by_id["r_xl"].result.ok
        assert by_id["r_eval"].result is not None and not by_id["r_eval"].result.ok
        assert by_id["r_use"].result is not None and not by_id["r_use"].result.ok

    # Verify IFERROR(Sheet99!Z9999999; 42) recovers cleanly in Excel
    ok_res = evaluate_grid_excel_component(
        [["=ЕСЛИОШИБКА(Sheet99!Z9999999; 42)"]],
        outputs=[{"name": "safe_y", "cell_range": "A1"}],
    )
    assert ok_res["errors"] == []
    assert ok_res["outputs"]["safe_y"] == pytest.approx(42.0)


@pytest.mark.skipif(not is_rust_excel_available(), reason="Requires native openmath_excel module")
def test_rust_and_python_excel_backend_full_semantic_parity() -> None:
    sheets = {
        "Sheet1": [
            ["Code", "Qty", "Price", "Group"],
            ["Ст3", 2.0, 150.0, "A"],
            ["09Г2С", 4.0, 200.0, "B"],
            ["10ХСНД", 3.0, 100.0, "A"],
        ],
        "Расчёт": [
            ["Item", "Qty", "Price", "LineTotal"],
            ["Beam", 2.0, 150.0, "=Loads[@Qty]*Loads[@Price]"],
            ["Col", 4.0, 200.0, "=Loads[@Qty]*Loads[@Price]"],
            ["SumTable", "=СУММ(Loads[LineTotal])*GammaF", "", ""],
            ["CountYo", '=СЧЁТЕСЛИ(Sheet1!D2:D4; "A")', "", ""],
            ["VlookupFalse", '=ВПР("09Г2С"; Sheet1!A2:C4; 3; ЛОЖЬ)', "", ""],
            ["IfError", '=ЕСЛИОШИБКА(ВПР("НЕТ"; Sheet1!A2:C4; 2; ЛОЖЬ); -77)', "", ""],
            ["RoundNeg", "=ROUND(125, -1)", "=ОКРУГЛ(125; -1)", ""],
            ["RussianDec", "=ОКРУГЛ(КОРЕНЬ(СТЕПЕНЬ(3; 2) + СТЕПЕНЬ(4; 2)) + 0,126; 2)", "", ""],
            ["Booleans", "=ИСТИНА", "=ЛОЖЬ", "=ЕСЛИ(ИСТИНА(); 11; 22)"],
            ["SumIfs", '=СУММЕСЛИМН(Sheet1!C2:C4; Sheet1!D2:D4; "A"; Sheet1!B2:B4; ">=3")', "", ""],
            ["CrossYo", "=Расчёт!B5 + Расчёт!B6", "", ""],
        ],
    }
    tables = {
        "Расчёт": [
            {
                "name": "Loads",
                "range": "A1:D3",
                "columns": ["Item", "Qty", "Price", "LineTotal"],
                "header_rows": 1,
                "totals_rows": 0,
            }
        ]
    }
    defined_names = [{"name": "GammaF", "scope": None, "expression": "1.2"}]
    outputs = [
        {"name": "sum_tbl", "cell_range": "Расчёт!B4"},
        {"name": "cnt_yo", "cell_range": "Расчёт!B5"},
        {"name": "vpr_v", "cell_range": "Расчёт!B6"},
        {"name": "iferr_v", "cell_range": "Расчёт!B7"},
        {"name": "rnd_en", "cell_range": "Расчёт!B8"},
        {"name": "rnd_ru", "cell_range": "Расчёт!C8"},
        {"name": "ru_dec", "cell_range": "Расчёт!B9"},
        {"name": "b_true", "cell_range": "Расчёт!B10"},
        {"name": "b_false", "cell_range": "Расчёт!C10"},
        {"name": "b_call", "cell_range": "Расчёт!D10"},
        {"name": "sumifs_v", "cell_range": "Расчёт!B11"},
        {"name": "cross_yo", "cell_range": "Расчёт!B12"},
    ]

    r_rust = evaluate_workbook_excel(
        sheets,
        defined_names=defined_names,
        tables=tables,
        outputs=outputs,
        backend="rust_ironcalc",
    )
    r_py = evaluate_workbook_excel(
        sheets,
        defined_names=defined_names,
        tables=tables,
        outputs=outputs,
        backend="python",
    )
    assert r_rust["errors"] == []
    assert r_py["errors"] == []
    for key in r_rust["outputs"]:
        v_r = r_rust["outputs"][key]
        v_p = r_py["outputs"][key]
        if isinstance(v_r, bool):
            assert v_p is v_r, f"Boolean mismatch for {key}: {v_r} != {v_p}"
        else:
            assert v_p == pytest.approx(v_r, rel=1e-9), f"Numeric mismatch for {key}: {v_r} != {v_p}"


def test_rate_limiter_bounded_lru_memory_under_high_cardinality_ip_flood() -> None:
    limiter = _SlidingWindowRateLimiter(window_sec=60.0, max_buckets=256)
    t0 = time.perf_counter()
    for idx in range(25_000):
        allowed, _rem, _retry = limiter.check(f"ip:10.{(idx >> 16) & 255}.{(idx >> 8) & 255}.{idx & 255}", 5)
        assert allowed is True
    elapsed = time.perf_counter() - t0
    assert len(limiter._buckets) <= 256
    assert elapsed < 1.0, f"LRU rate limiter took too long ({elapsed:.3f}s) for 25k unique IPs"

    # Active IP still hits 429 cleanly after reaching limit
    for _ in range(5):
        assert limiter.check("ip:192.0.2.99", 5)[0] is True
    allowed_6, rem_6, retry_6 = limiter.check("ip:192.0.2.99", 5)
    assert allowed_6 is False
    assert rem_6 == 0
    assert retry_6 >= 1


def test_streaming_body_limit_413_chunked_invalid_cl_and_multipart(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    monkeypatch.setenv("OPENMATH_PROFILE", "server")
    monkeypatch.setenv("OPENMATH_API_TOKEN", "stream-secret")
    monkeypatch.setenv("OPENMATH_ISOLATED_WORKER", "0")
    monkeypatch.setenv("OPENMATH_RATE_LIMIT_RPM", "0")
    monkeypatch.setenv("OPENMATH_MAX_BODY_BYTES", "1024")

    headers = {"Authorization": "Bearer stream-secret"}
    yielded_chunks = 0

    def _chunked_stream() -> Iterator[bytes]:
        nonlocal yielded_chunks
        for _ in range(20):
            yielded_chunks += 1
            yield b"A" * 256

    app = create_app(data_root=tmp_path)
    with TestClient(app) as client:
        # 1. Chunked transfer (no Content-Length) aborts with HTTP 413
        r_chunked = client.post(
            "/api/evaluate",
            content=_chunked_stream(),
            headers={**headers, "Content-Type": "application/json"},
        )
        assert r_chunked.status_code == 413

        # 2. Malformed Content-Length cannot bypass body limit (returns HTTP 400)
        r_bad_cl = client.post(
            "/api/evaluate",
            content=b"{}",
            headers={**headers, "Content-Type": "application/json", "Content-Length": "not-a-number"},
        )
        assert r_bad_cl.status_code == 400

        # 3. Valid multipart UploadFile still works when body fits within OPENMATH_MAX_BODY_BYTES
        monkeypatch.setenv("OPENMATH_MAX_BODY_BYTES", "65536")
        xlsx_bytes = grid_to_xlsx_bytes([["X", "Y"], [2, "=A2*5"]], sheet_name="S1")
        r_up = client.post(
            "/api/excel-component/import-xlsx",
            headers=headers,
            files={
                "file": (
                    "S1.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert r_up.status_code == 200
        assert r_up.json()["formula_count"] == 1

    # 4. Standalone HTTP MCP also enforces chunked 413
    monkeypatch.setenv("OPENMATH_MAX_BODY_BYTES", "512")
    mcp_app = create_http_mcp_app()
    with TestClient(mcp_app) as mcp_client:
        r_mcp_big = mcp_client.post(
            "/mcp",
            content=(b"X" * 256 for _ in range(6)),
            headers={**headers, "Content-Type": "application/json"},
        )
        assert r_mcp_big.status_code == 413


def test_server_profile_auth_blocks_duplicate_slashes_and_dot_segments(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    monkeypatch.setenv("OPENMATH_PROFILE", "server")
    monkeypatch.setenv("OPENMATH_API_TOKEN", "strict-server-tok")
    monkeypatch.setenv("OPENMATH_ISOLATED_WORKER", "0")

    app = create_app(data_root=tmp_path)
    with TestClient(app, follow_redirects=False) as client:
        for method, path in [
            ("GET", "/api/sbom"),
            ("GET", "http://testserver//api/sbom"),
            ("GET", "/api//sbom"),
            ("GET", "http://testserver///api//sbom"),
            ("GET", "/api/../api/sbom"),
            ("POST", "/api/evaluate"),
            ("POST", "http://testserver//api/evaluate"),
            ("POST", "/api//evaluate"),
            ("POST", "/mcp"),
            ("POST", "http://testserver//mcp"),
            ("POST", "/mcp/"),
        ]:
            r_no_tok = client.request(method, path, json={"title": "T", "regions": []} if method == "POST" else None)
            assert r_no_tok.status_code == 401, f"Auth bypass on {method} {path}: got {r_no_tok.status_code}"
            r_bad_tok = client.request(
                method,
                path,
                headers={"Authorization": "Bearer wrong-token"},
                json={"title": "T", "regions": []} if method == "POST" else None,
            )
            assert r_bad_tok.status_code == 401, f"Bad token accepted on {method} {path}: got {r_bad_tok.status_code}"


def _is_pid_running(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return int(exit_code.value) == 259  # STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def test_isolated_worker_kills_timed_out_pid_without_orphans(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMATH_WORKER_TEST_OPS", "1")
    worker = IsolatedEvalWorker(WorkerConfig(timeout_sec=5.0, pool_size=1))
    try:
        ping1 = worker.ping()
        old_pid = int(ping1["pid"])
        assert old_pid > 0
        assert _is_pid_running(old_pid) is True

        with worker._lock:
            with pytest.raises(WorkerTimeoutError):
                worker._roundtrip_locked({"op": "sleep", "seconds": 10.0}, timeout_sec=0.25)

        # Verify old child process is genuinely terminated (not left running in background)
        alive_after_kill = True
        for _ in range(10):
            if not _is_pid_running(old_pid):
                alive_after_kill = False
                break
            time.sleep(0.05)
        assert alive_after_kill is False, f"Timed-out worker PID {old_pid} still alive!"

        # Next request automatically spawns a fresh worker process and preserves UTF-8 Cyrillic IPC
        ping2 = worker.ping()
        assert int(ping2["pid"]) != old_pid
        ws_cyr = Worksheet(
            title="Пояснительная записка: Расчёт",
            regions=[
                Region(
                    id="xl_ru",
                    kind="table",
                    y=10,
                    headers=["А", "Б"],
                    rows=[["15", "=СУММ(A1; 5)*2"]],
                    excel_outputs=[{"name": "Р_вых", "cell_range": "B1", "unit": "kN"}],
                ),
                Region(id="m_ru", kind="math", y=40, expression="Р_вых", operator="eval", result_unit="kN"),
            ],
        )
        ev_cyr = worker.evaluate(ws_cyr)
        assert ev_cyr.title == "Пояснительная записка: Расчёт"
        m_ru = next(r for r in ev_cyr.regions if r.id == "m_ru")
        assert m_ru.result is not None and m_ru.result.ok
        assert float(m_ru.result.value) == pytest.approx(40.0)
    finally:
        worker.shutdown()


def test_math_region_card_xss_guard_memo_vars_and_exact_sbom_spdx() -> None:
    tsx = (REPO_ROOT / "web" / "src" / "components" / "MathRegionCard.tsx").read_text(encoding="utf-8")
    assert "escapeHtmlFallback(tex)" in tsx
    assert "trust: false" in tsx
    assert "sameVarsList(prev.worksheetVars, next.worksheetVars)" in tsx

    maturin_toml = (REPO_ROOT / "crates" / "openmath-excel" / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.maturin.sbom]" in maturin_toml and "rust = false" in maturin_toml

    sbom = generate_sbom(REPO_ROOT, include_dev=False)
    by_name = {c["name"]: c for c in sbom["components"]}
    assert by_name["approx"]["licenses"][0]["license"]["id"] == "Apache-2.0"
    assert by_name["foldhash"]["licenses"][0]["license"]["id"] == "Zlib"
    assert by_name["aho-corasick"]["licenses"][0]["expression"] == "Unlicense OR MIT"
    assert by_name["OpenBLAS"]["licenses"][0]["license"]["id"] == "BSD-3-Clause"
    assert by_name["libgfortran"]["licenses"][0]["expression"] == "GPL-3.0-or-later WITH GCC-exception-3.1"
    assert by_name["libquadmath"]["licenses"][0]["license"]["id"] == "LGPL-2.1-or-later"
    assert by_name["ironcalc_base"]["licenses"][0]["expression"] == "MIT OR Apache-2.0"
    summary = summarize_sbom(sbom)
    assert summary["copyleft_in_source_deps"] == []

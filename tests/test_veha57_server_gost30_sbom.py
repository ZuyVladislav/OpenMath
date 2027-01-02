"""Milestone 57 PR #2:
- Multi-user server hardening (`OPENMATH_PROFILE=server`): isolated subprocess evaluation
  workers with hard timeout & auto-restart, per-IP/per-token rate limiting (HTTP 429 + Retry-After),
  session quotas (`OPENMATH_MAX_SESSIONS`, `OPENMATH_SESSION_TTL_SEC`), payload size guard
  (`OPENMATH_MAX_BODY_BYTES`), hardened Docker/Compose & SECURITY_DEPLOYMENT.md audit.
- 30+ page GOST 2.104 engineering calculation report stress test (Form 2 on p. 1, Form 2a on p. 2..30+,
  long multi-page tables, large matrices, 2D/3D plots, collapsible Areas, 0 PDF stamp/margin overlaps,
  Word 365 compatible DOCX with shd=0 and valid OMML).
- CycloneDX 1.5 SBOM generation (`openmath.sbom`, CLI `openmath sbom`, `GET /api/sbom`) and
  accurate third-party license separation (`Apache-2.0`, `ironcalc_base`, `OpenBLAS`,
  `libgfortran`, `libquadmath`).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import base64
import json
import math
import pathlib
import re
import time
import zlib

from fastapi.testclient import TestClient
import pytest
import yaml

from openmath.cli import main as cli_main
from openmath.engine.evaluator import evaluate_worksheet
from openmath.exporters.docx_exporter import export_docx, validate_docx_ooxml
from openmath.exporters.pdf_exporter import export_pdf
from openmath.models import GostStamp, PageSettings, Region, Worksheet
from openmath.sbom import format_sbom_summary_text, generate_sbom, summarize_sbom
from openmath.server import create_app
from openmath.server_worker import (
    IsolatedEvalWorker,
    IsolatedEvalWorkerPool,
    WorkerConfig,
    WorkerCrashError,
    WorkerTimeoutError,
)
from openmath.sessions import SessionManager

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
MM_TO_PT = 72.0 / 25.4


# ---------------------------------------------------------------------------
# 1. Isolated Evaluation Worker & Pool (Timeout, Crash Recovery, Isolation)
# ---------------------------------------------------------------------------


def test_isolated_worker_timeout_crash_and_auto_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMATH_WORKER_TEST_OPS", "1")
    cfg = WorkerConfig(timeout_sec=10.0, memory_mb=1024, max_iterations=50_000, pool_size=1)
    worker = IsolatedEvalWorker(cfg)
    try:
        # 1. Normal evaluation in isolated child process
        ws = Worksheet(
            title="Worker Smoke",
            regions=[
                Region(id="r1", kind="math", y=10, expression="F := 25 * kN", operator="define"),
                Region(id="r2", kind="math", y=24, expression="A := 500 * mm^2", operator="define"),
                Region(
                    id="r3",
                    kind="math",
                    y=38,
                    expression="sigma := F / A",
                    operator="define_eval",
                    result_unit="MPa",
                ),
            ],
        )
        ev = worker.evaluate(ws)
        by_id = {r.id: r for r in ev.regions}
        assert by_id["r3"].result is not None and by_id["r3"].result.ok
        assert float(by_id["r3"].result.value) == pytest.approx(50.0, rel=1e-6)
        pid_1 = worker.pid
        assert pid_1 is not None and worker.completed == 1

        # 2. Hard timeout kills hung child process and next request auto-restarts a fresh PID
        with worker._lock:
            with pytest.raises(WorkerTimeoutError, match="timed out"):
                worker._roundtrip_locked({"op": "sleep", "seconds": 5.0}, timeout_sec=0.35)
        assert worker.timeouts == 1
        assert worker.alive is False

        ev2 = worker.evaluate(ws)
        assert float(ev2.regions[2].result.value) == pytest.approx(50.0, rel=1e-6)
        pid_2 = worker.pid
        assert pid_2 is not None and pid_2 != pid_1
        assert worker.restarts >= 1

        # 3. Unexpected worker crash triggers WorkerCrashError and auto-restarts cleanly
        with worker._lock:
            with pytest.raises(WorkerCrashError):
                worker._roundtrip_locked({"op": "crash"}, timeout_sec=5.0)
        assert worker.crashes == 1

        ev3 = worker.evaluate(ws)
        assert float(ev3.regions[2].result.value) == pytest.approx(50.0, rel=1e-6)
        assert worker.pid is not None and worker.pid != pid_2
        assert worker.restarts >= 2
    finally:
        worker.shutdown()


def test_isolated_worker_pool_keeps_other_users_responsive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMATH_WORKER_TEST_OPS", "1")
    pool = IsolatedEvalWorkerPool(WorkerConfig(timeout_sec=10.0, pool_size=2))
    try:
        ws_fast = Worksheet(
            title="Fast User",
            regions=[Region(id="a", kind="math", y=10, expression="x := 6 * 7", operator="define_eval")],
        )
        # Warm up both workers
        assert float(pool.evaluate(ws_fast).regions[0].result.value) == pytest.approx(42.0)

        # Stall worker 0 directly while another user evaluates through the remaining pool worker
        stalled_worker = pool._pool.get(timeout=5.0)

        def _stall_task() -> None:
            try:
                with stalled_worker._lock:
                    stalled_worker._roundtrip_locked({"op": "sleep", "seconds": 4.0}, timeout_sec=0.4)
            except WorkerTimeoutError:
                pass
            finally:
                pool._pool.put(stalled_worker)

        with ThreadPoolExecutor(max_workers=2) as ex:
            fut_stall = ex.submit(_stall_task)
            t0 = time.perf_counter()
            ev_other = pool.evaluate(ws_fast, timeout_sec=5.0)
            elapsed = time.perf_counter() - t0
            fut_stall.result(timeout=5.0)

        assert float(ev_other.regions[0].result.value) == pytest.approx(42.0)
        assert elapsed < 3.0
        st = pool.stats()
        assert st["timeouts"] == 1
        assert st["completed"] >= 2
    finally:
        pool.shutdown()


# ---------------------------------------------------------------------------
# 2. Multi-User Server Hardening (Auth, Rate Limit 429, Session Quotas, Body Cap, Docker)
# ---------------------------------------------------------------------------


def test_server_profile_rate_limit_429_worker_eval_and_body_cap(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: pathlib.Path,
) -> None:
    monkeypatch.setenv("OPENMATH_PROFILE", "server")
    monkeypatch.setenv("OPENMATH_API_TOKEN", "sec-token-alpha")
    monkeypatch.setenv("OPENMATH_ISOLATED_WORKER", "1")
    monkeypatch.setenv("OPENMATH_WORKER_POOL_SIZE", "1")
    monkeypatch.setenv("OPENMATH_RATE_LIMIT_RPM", "3")
    monkeypatch.setenv("OPENMATH_RATE_LIMIT_WINDOW_SEC", "30")
    monkeypatch.setenv("OPENMATH_MAX_BODY_BYTES", "4096")

    app = create_app(data_root=tmp_path)
    headers = {"Authorization": "Bearer sec-token-alpha"}

    with TestClient(app) as client:
        # /api/health is exempt from auth and rate limits
        h = client.get("/api/health")
        assert h.status_code == 200
        h_json = h.json()
        assert h_json["profile"] == "server"
        assert h_json["auth_enabled"] is True
        assert h_json["worker_isolation"] is True
        assert h_json["rate_limit_rpm"] == 3

        # Request exceeding OPENMATH_MAX_BODY_BYTES returns HTTP 413
        oversized = {"title": "Big", "regions": [{"id": "t1", "kind": "text", "text": "X" * 6000}]}
        r_big = client.post("/api/evaluate", json=oversized, headers=headers)
        assert r_big.status_code == 413

        # First 3 API requests succeed with X-RateLimit headers (and evaluate inside isolated worker)
        small_ws = Worksheet(
            title="Server Eval",
            regions=[Region(id="m1", kind="math", y=10, expression="z := 11 + 31", operator="define_eval")],
        ).model_dump()
        r1 = client.post("/api/evaluate", json=small_ws, headers=headers)
        assert r1.status_code == 200
        assert float(r1.json()["regions"][0]["result"]["value"]) == pytest.approx(42.0)
        assert r1.headers.get("X-RateLimit-Limit") == "3"
        assert r1.headers.get("X-RateLimit-Remaining") == "2"

        r2 = client.get("/api/sbom?format=summary", headers=headers)
        assert r2.status_code == 200
        assert r2.json()["project_license"] == "Apache-2.0"

        r3 = client.get("/api/units/catalog", headers=headers)
        assert r3.status_code == 200
        assert r3.headers.get("X-RateLimit-Remaining") == "0"

        # 4th request inside the window triggers HTTP 429 with Retry-After
        r4 = client.get("/api/units/catalog", headers=headers)
        assert r4.status_code == 429
        assert int(r4.headers.get("Retry-After", "0")) >= 1
        assert r4.headers.get("X-RateLimit-Remaining") == "0"

        # /api/health still succeeds despite 429
        assert client.get("/api/health").status_code == 200


def test_session_quotas_max_sessions_and_ttl_eviction(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMATH_MAX_SESSIONS", "2")
    monkeypatch.setenv("OPENMATH_SESSION_TTL_SEC", "60")
    mgr = SessionManager()
    mgr.create_session(session_id="s1", title="One", evaluate=False)
    time.sleep(0.01)
    mgr.create_session(session_id="s2", title="Two", evaluate=False)
    time.sleep(0.01)
    mgr.create_session(session_id="s3", title="Three", evaluate=False)

    ids = {s.session_id for s in mgr.list_sessions()}
    assert len(ids) == 2
    assert "s1" not in ids
    assert ids == {"s2", "s3"}

    # TTL eviction removes idle sessions automatically
    monkeypatch.setenv("OPENMATH_SESSION_TTL_SEC", "0.05")
    time.sleep(0.08)
    assert mgr.list_sessions() == []


def test_hardened_docker_compose_and_security_deployment_doc() -> None:
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM rust:" in dockerfile and "crates/openmath-excel" in dockerfile
    assert "USER openmath" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "OPENMATH_PROFILE=server" in dockerfile
    assert "OPENMATH_ISOLATED_WORKER=1" in dockerfile

    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    svc = compose["services"]["openmath"]
    assert svc["read_only"] is True
    assert svc["mem_limit"]
    assert svc["cpus"]
    assert "no-new-privileges:true" in svc["security_opt"]
    assert "ALL" in svc["cap_drop"]
    assert any(str(t).startswith("/tmp") for t in svc["tmpfs"])

    sec_doc = (REPO_ROOT / "docs" / "SECURITY_DEPLOYMENT.md").read_text(encoding="utf-8")
    for kw in ("OPENMATH_PROFILE=server", "server_worker.py", "HTTP 429", "Retry-After", "OPENMATH_MAX_SESSIONS", "openmath sbom"):
        assert kw in sec_doc


# ---------------------------------------------------------------------------
# 3. 30+ Page GOST 2.104 Stress Test (PDF Geometry Audit + Word 365 DOCX)
# ---------------------------------------------------------------------------


def _extract_pdf_page_streams(pdf_bytes: bytes) -> list[str]:
    """Decompress all ReportLab page content streams (ASCII85 + FlateDecode) from a PDF."""
    streams: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, flags=re.DOTALL):
        raw = m.group(1).strip()
        dec: bytes | None = None
        if raw.endswith(b"~>"):
            try:
                dec = zlib.decompress(base64.a85decode(raw[:-2], ignorechars=b" \t\r\n"))
            except Exception:
                dec = None
        if dec is None:
            try:
                dec = zlib.decompress(raw)
            except Exception:
                dec = raw
        text = dec.decode("latin-1", errors="ignore")
        if "BT" in text and " re" in text:
            streams.append(text)
    return streams


def _audit_gost_pdf_streams(pdf_bytes: bytes) -> dict[str, object]:
    """Verify GOST 2.104 Form 2 (p.1) / Form 2a (p.2+) stamps and zero content overlaps."""
    streams = _extract_pdf_page_streams(pdf_bytes)
    a4_w_pt = 210.0 * MM_TO_PT
    a4_h_pt = 297.0 * MM_TO_PT
    overlaps: list[str] = []
    form2_ok = False
    form2a_pages = 0

    re_rect = re.compile(r"(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+re\b")
    re_tm = re.compile(r"1\s+0\s+0\s+1\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+Tm\b")
    re_cm = re.compile(
        r"(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+cm\b"
    )

    for page_idx, stream in enumerate(streams, start=1):
        rects = [(float(x), float(y), float(w), float(h)) for x, y, w, h in re_rect.findall(stream)]
        # Verify GOST border (20mm, 5mm, 185mm, 287mm) and Form 2 / Form 2a title block
        if page_idx == 1:
            if any(abs(y - 5.0 * MM_TO_PT) < 1.5 and abs(h - 55.0 * MM_TO_PT) < 1.5 for _, y, _, h in rects):
                form2_ok = True
        else:
            if any(abs(y - 5.0 * MM_TO_PT) < 1.5 and abs(h - 15.0 * MM_TO_PT) < 1.5 for _, y, _, h in rects):
                form2a_pages += 1

        # Separate the leading `_draw_gost_frame` `q ... Q` block from page body content.
        tokens = stream.splitlines()
        depth = 0
        started_gost = False
        gost_block_done = False
        body_lines: list[str] = []
        for ln in tokens:
            s = ln.strip()
            if not gost_block_done:
                if s == "q":
                    depth += 1
                    started_gost = True
                elif s == "Q":
                    depth = max(0, depth - 1)
                    if started_gost and depth == 0:
                        gost_block_done = True
                continue
            body_lines.append(s)

        stamp_top_pt = (60.0 if page_idx == 1 else 20.0) * MM_TO_PT
        min_x_pt = 19.0 * MM_TO_PT
        max_x_pt = a4_w_pt - 4.0 * MM_TO_PT
        max_y_pt = a4_h_pt - 4.0 * MM_TO_PT

        # Track CTM translations (`q`/`Q`/`cm`) so rotated or translated axis labels are checked in page coords
        ctm_stack: list[tuple[float, float, float, float, float, float]] = [(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)]

        def _xform(px: float, py: float) -> tuple[float, float]:
            a, b, c_m, d_m, e_m, f_m = ctm_stack[-1]
            return (a * px + c_m * py + e_m, b * px + d_m * py + f_m)

        for ln in body_lines:
            if ln == "q":
                ctm_stack.append(ctm_stack[-1])
                continue
            if ln == "Q":
                if len(ctm_stack) > 1:
                    ctm_stack.pop()
                continue
            m_cm = re_cm.search(ln)
            if m_cm:
                a2, b2, c2, d2, e2, f2 = (float(m_cm.group(i)) for i in range(1, 7))
                a1, b1, c1, d1, e1, f1 = ctm_stack[-1]
                ctm_stack[-1] = (
                    a1 * a2 + c1 * b2,
                    b1 * a2 + d1 * b2,
                    a1 * c2 + c1 * d2,
                    b1 * c2 + d1 * d2,
                    a1 * e2 + c1 * f2 + e1,
                    b1 * e2 + d1 * f2 + f1,
                )

            for tx_s, ty_s in re_tm.findall(ln):
                px, py = _xform(float(tx_s), float(ty_s))
                if py < stamp_top_pt - 0.5:
                    overlaps.append(
                        f"p.{page_idx}: text y={py / MM_TO_PT:.1f}mm invades GOST stamp (<{stamp_top_pt / MM_TO_PT:.1f}mm)"
                    )
                if px < min_x_pt or px > max_x_pt or py > max_y_pt:
                    overlaps.append(
                        f"p.{page_idx}: text ({px / MM_TO_PT:.1f}mm, {py / MM_TO_PT:.1f}mm) outside GOST frame"
                    )

            for rx_s, ry_s, rw_s, rh_s in re_rect.findall(ln):
                rx, ry, rw, rh = float(rx_s), float(ry_s), float(rw_s), float(rh_s)
                corners = [_xform(rx, ry), _xform(rx + rw, ry), _xform(rx, ry + rh), _xform(rx + rw, ry + rh)]
                x_lo = min(p[0] for p in corners)
                x_hi = max(p[0] for p in corners)
                y_lo = min(p[1] for p in corners)
                y_hi = max(p[1] for p in corners)
                if y_lo < stamp_top_pt - 0.5:
                    overlaps.append(
                        f"p.{page_idx}: rect y_lo={y_lo / MM_TO_PT:.1f}mm invades GOST stamp (<{stamp_top_pt / MM_TO_PT:.1f}mm)"
                    )
                if x_lo < min_x_pt or x_hi > max_x_pt or y_hi > max_y_pt:
                    overlaps.append(
                        f"p.{page_idx}: rect x=[{x_lo / MM_TO_PT:.1f},{x_hi / MM_TO_PT:.1f}] y_hi={y_hi / MM_TO_PT:.1f}mm outside frame"
                    )

    return {
        "page_count": len(streams),
        "form2_page1": form2_ok,
        "form2a_pages": form2a_pages,
        "overlaps": overlaps,
    }


def _build_30_page_gost_worksheet() -> Worksheet:
    """Construct a realistic multi-section 30+ page GOST 2.104 engineering calculation report."""
    regions: list[Region] = []
    y = 10.0

    def add(reg: Region, step: float = 14.0) -> None:
        nonlocal y
        reg.y = y
        regions.append(reg)
        y += step

    add(
        Region(
            id="sec_intro",
            kind="text",
            text=(
                "# Пояснительная записка: комплексный расчет несущего каркаса и балочной клетки\n"
                "Документ сформирован для стресс-проверки многостраничного экспорта ГОСТ 2.104-2006 "
                "(Форма 2 на листе 1, Форма 2а на листах 2..30+), длинных таблиц, крупных матриц, "
                "2D/3D графиков и сворачиваемых областей Area."
            ),
        ),
        22.0,
    )

    # Core physical parameters and Pint unit formulas
    base_formulas = [
        ("p_q", "q_load := 18.5 * kN / m", "define", ""),
        ("p_L", "L_span := 7.2 * m", "define", ""),
        ("p_E", "E_st := 206 * GPa", "define", ""),
        ("p_I", "I_x := 18400 * cm^4", "define", ""),
        ("p_W", "W_x := 920 * cm^3", "define", ""),
        ("p_Ry", "R_y := 245 * MPa", "define", ""),
        ("p_M", "M_max := q_load * L_span^2 / 8", "define_eval", "kN*m"),
        ("p_Q", "Q_max := q_load * L_span / 2", "define_eval", "kN"),
        ("p_sig", "sigma_max := M_max / W_x", "define_eval", "MPa"),
        ("p_f", "f_def := 5 * q_load * L_span^4 / (384 * E_st * I_x)", "define_eval", "mm"),
        ("p_k", "k_util := sigma_max / R_y", "define_eval", ""),
    ]
    for rid, expr, op, unit in base_formulas:
        add(Region(id=rid, kind="math", expression=expr, operator=op, result_unit=unit), 12.0)

    # Large 6x6 stiffness matrix and 8-element load vector
    add(Region(id="hdr_mat", kind="text", text="## 1. Глобальная матрица жесткости системы (6x6)"), 12.0)
    add(
        Region(
            id="mat_K",
            kind="math",
            expression=(
                "K_sys := matrix(["
                "[12, -6, 0, 0, 0, 0],"
                "[-6, 24, -6, 0, 0, 0],"
                "[0, -6, 24, -6, 0, 0],"
                "[0, 0, -6, 24, -6, 0],"
                "[0, 0, 0, -6, 24, -6],"
                "[0, 0, 0, 0, -6, 12]])"
            ),
            operator="define_eval",
        ),
        34.0,
    )
    add(Region(id="mat_det", kind="math", expression="det_K := det(K_sys)", operator="define_eval"), 12.0)
    add(
        Region(
            id="mat_inv",
            kind="math",
            expression="K_inv := inv(K_sys)",
            operator="define_eval",
        ),
        34.0,
    )

    # Collapsible Area #1 (expanded — encloses 2D + 3D plots)
    add(
        Region(
            id="area1",
            kind="area",
            area_title="Раздел 2. Подробный расчет эпюр и 3D поверхности (раскрытая область)",
            area_collapsed=False,
            area_height_mm=170.0,
        ),
        12.0,
    )
    add(
        Region(
            id="plot_2d_M",
            kind="plot",
            plot_type="xy",
            plot_title="Эпюра изгибающего момента M(x), кН*м",
            plot_exprs=["18.5 * x * (7.2 - x) / 2"],
            plot_var="x",
            x_min="0",
            x_max="7.2",
            samples=60,
            x_label="Координата x, м",
            y_label="M(x), кН*м",
        ),
        75.0,
    )
    add(
        Region(
            id="plot_3d_surf",
            kind="plot",
            plot_type="surface3d",
            plot_title="Поверхность прогиба плиты w(x, y), мм",
            plot_exprs=["12 * sin(pi * x / 6) * sin(pi * y / 4)"],
            plot_var="x",
            plot_var_y="y",
            x_min="0",
            x_max="6",
            y_min="0",
            y_max="4",
            samples=16,
            x_label="x, м",
            y_label="y, м",
            z_label="w, мм",
        ),
        85.0,
    )

    # Collapsible Area #2 (collapsed — hides inner auxiliary checks on export)
    add(
        Region(
            id="area2",
            kind="area",
            area_title="Скрытые вспомогательные проверки (свернутая область)",
            area_collapsed=True,
            area_height_mm=24.0,
            area_hide_on_export=True,
        ),
        10.0,
    )
    add(Region(id="hidden_calc", kind="math", expression="aux_chk := 2 + 2", operator="define_eval"), 12.0)

    # Generate 18 multi-page engineering calculation sections (tables + formulas + plots -> 32+ pages in PDF)
    for sec in range(1, 19):
        add(
            Region(
                id=f"sec_{sec}_hdr",
                kind="text",
                text=(
                    f"## Раздел {sec + 2}. Расчетная схема и проверка сечений блока №{sec}\n"
                    f"Выполняется пошаговая проверка прочности, жесткости и местной устойчивости "
                    f"несущих элементов пролета №{sec} при коэффициенте надежности по нагрузке 1.2."
                ),
            ),
            18.0,
        )
        add(
            Region(
                id=f"sec_{sec}_f1",
                kind="math",
                expression=f"M_b{sec} := M_max * (1 + 0.03 * {sec})",
                operator="define_eval",
                result_unit="kN*m",
            ),
            12.0,
        )
        add(
            Region(
                id=f"sec_{sec}_f2",
                kind="math",
                expression=f"sig_b{sec} := M_b{sec} / W_x",
                operator="define_eval",
                result_unit="MPa",
            ),
            12.0,
        )

        # Long 55-row engineering table per section (forces multi-page splits across 30+ pages!)
        tbl_rows = [
            [
                str(idx),
                f"Сечение B{sec}-{idx:02d}",
                f"{idx * 0.12:.2f}",
                f"{18.5 * (idx * 0.12) * max(0.1, 7.2 - idx * 0.12) / 2.0:.2f}",
                f"{110.0 + sec * 3.5 + (idx % 9) * 4.2:.1f}",
                "OK",
            ]
            for idx in range(1, 56)
        ]
        add(
            Region(
                id=f"sec_{sec}_tbl",
                kind="table",
                table_name=f"Ведомость усилий и напряжений блока №{sec}",
                headers=["№", "Элемент", "x", "M_x", "sigma", "Статус"],
                column_units=["", "", "м", "кН*м", "МПа", ""],
                rows=tbl_rows,
            ),
            160.0,
        )

        if sec in (2, 5, 8):
            add(
                Region(
                    id=f"sec_{sec}_plot2d",
                    kind="plot",
                    plot_type="xy",
                    plot_title=f"График прогиба балки блока №{sec}",
                    plot_exprs=[f"(1 + 0.05 * {sec}) * sin(pi * x / 7.2) * 14"],
                    plot_var="x",
                    x_min="0",
                    x_max="7.2",
                    samples=50,
                    x_label="x, м",
                    y_label="w(x), мм",
                ),
                75.0,
            )
        if sec == 6:
            add(
                Region(
                    id="sec_6_plot3d",
                    kind="plot",
                    plot_type="surface3d",
                    plot_title="Поле эквивалентных напряжений по Мизесу, МПа",
                    plot_exprs=["180 * exp(-((x-2)^2 + (y-2)^2)/4)"],
                    plot_var="x",
                    plot_var_y="y",
                    x_min="0",
                    x_max="4",
                    y_min="0",
                    y_max="4",
                    samples=14,
                    x_label="x, м",
                    y_label="y, м",
                    z_label="sigma, МПа",
                ),
                85.0,
            )

    return Worksheet(
        title="Пояснительная записка: многопролетный расчет каркаса",
        author="Иванов И.И.",
        page_settings=PageSettings(
            size="A4",
            orientation="portrait",
            gost_frame=True,
            gost_stamp=GostStamp(
                document_code="ОМ-КМ-057-ПЗ",
                title="Многопролетный расчет каркаса",
                organization="КБ Строймеханика",
                author="Иванов И.И.",
                checker="Петров П.П.",
            ),
        ),
        regions=regions,
    )


def test_gost_2104_30_plus_page_pdf_and_word365_docx_stress(tmp_path: pathlib.Path) -> None:
    ws = evaluate_worksheet(_build_30_page_gost_worksheet())
    math_regions = [r for r in ws.regions if r.kind == "math"]
    assert all(r.result is not None and r.result.ok for r in math_regions)

    # 1. PDF GOST 2.104 export (30+ pages, Form 2 on p.1, Form 2a on p.2..N, zero stamp/margin overlaps)
    pdf_path = tmp_path / "gost30_stress.pdf"
    export_pdf(ws, pdf_path)
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-")

    pdf_audit = _audit_gost_pdf_streams(pdf_bytes)
    assert pdf_audit["page_count"] >= 30, f"Expected >=30 pages, got {pdf_audit['page_count']}"
    assert pdf_audit["form2_page1"] is True
    assert pdf_audit["form2a_pages"] == pdf_audit["page_count"] - 1
    assert pdf_audit["overlaps"] == [], f"GOST stamp/frame overlaps detected: {pdf_audit['overlaps'][:10]}"

    # 2. DOCX export with Word 365 compatibility, shd=0, valid native OMML
    docx_path = tmp_path / "gost30_stress.docx"
    export_docx(ws, docx_path)
    docx_info = validate_docx_ooxml(docx_path)
    assert docx_info["ok"] is True, docx_info["errors"]
    assert docx_info["word365_compatible"] is True
    assert docx_info["shading_count"] == 0
    assert docx_info["omath_count"] >= 20
    assert docx_info["table_count"] >= 10
    assert docx_info["tables_with_blank_after"] == docx_info["table_count"]
    assert docx_info["tbl_header_count"] == docx_info["table_count"]
    assert docx_info["figure_count"] >= 5
    assert docx_info["figures_with_blank_after"] == docx_info["figure_count"]


# ---------------------------------------------------------------------------
# 4. CycloneDX 1.5 SBOM Generator, CLI (`openmath sbom`), and Honest Licenses
# ---------------------------------------------------------------------------


def test_sbom_generator_cli_and_honest_third_party_notices(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sbom = generate_sbom(REPO_ROOT, include_dev=False)
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert sbom["metadata"]["component"]["name"] == "openmath-studio"
    assert sbom["metadata"]["component"]["licenses"][0]["license"]["id"] == "Apache-2.0"

    by_name = {c["name"]: c for c in sbom["components"]}
    assert "numpy" in by_name
    assert "scipy" in by_name
    assert "openmath-excel" in by_name
    assert "ironcalc_base" in by_name
    assert "react" in by_name
    assert "mathlive" in by_name
    assert "OpenBLAS" in by_name
    assert "libgfortran" in by_name
    assert "libquadmath" in by_name

    # Verify exact honest license separation
    assert by_name["openmath-excel"]["licenses"][0]["license"]["id"] == "Apache-2.0"
    assert by_name["ironcalc_base"]["licenses"][0]["expression"] == "MIT OR Apache-2.0"
    assert by_name["OpenBLAS"]["licenses"][0]["license"]["id"] == "BSD-3-Clause"
    assert "GCC-exception-3.1" in by_name["libgfortran"]["licenses"][0]["expression"]
    assert by_name["libquadmath"]["licenses"][0]["license"]["id"] == "LGPL-2.1-or-later"

    summary = summarize_sbom(sbom)
    assert summary["copyleft_in_source_deps"] == []
    assert {"python", "rust", "web", "binary-runtime"}.issubset(summary["by_ecosystem"].keys())
    txt = format_sbom_summary_text(summary)
    assert "Apache-2.0" in txt and "GCC-exception-3.1" in txt and "LGPL-2.1-or-later" in txt

    # CLI `openmath sbom`
    out_file = tmp_path / "openmath-sbom.cdx.json"
    rc1 = cli_main(["sbom", "--format", "cyclonedx", "--output", str(out_file)])
    assert rc1 == 0
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded["bomFormat"] == "CycloneDX"
    assert len(loaded["components"]) == len(sbom["components"])

    rc2 = cli_main(["sbom", "--format", "summary", "--json"])
    assert rc2 == 0
    out_str = capsys.readouterr().out
    assert '"copyleft_in_source_deps": []' in out_str

    # THIRD_PARTY_NOTICES.md reflects Rust engine and exact runtime exceptions
    notices = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for token in ("openmath-excel", "ironcalc_base", "MIT OR Apache-2.0", "OpenBLAS", "BSD-3-Clause", "GCC-exception-3.1", "libquadmath", "LGPL-2.1-or-later"):
        assert token in notices

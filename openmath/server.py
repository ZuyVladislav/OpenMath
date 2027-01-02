"""FastAPI REST API and static frontend host for OpenMath (Web & Tauri desktop ready)."""

from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import math
import os
import pathlib
import posixpath
import re
import sys
import tempfile
import threading
import time
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from openmath import __version__
from openmath.area_crypto import AreaDecryptionError, lock_worksheet_area, unlock_worksheet_area
from openmath.engine.excel_component import get_excel_backend_info
from openmath.sbom import generate_sbom, summarize_sbom
from openmath.server_worker import (
    IsolatedEvalWorkerPool,
    WorkerConfig,
    WorkerCrashError,
    WorkerTimeoutError,
    request_deadline_context,
)
from openmath.sessions import (
    DEFAULT_SESSION_MANAGER,
    SessionAlreadyExistsError,
    SessionSnapshot,
    SessionSummary,
    SessionVersionConflictError,
)
from openmath.audit_sheet import AuditReport, audit_worksheet
from openmath.batch import batch_variants_zip_bytes
from openmath.cad.api import router as cad_router
from openmath.checks import DesignChecksReport, extract_design_checks
from openmath.diff import diff_to_html, diff_to_markdown, diff_to_pdf, diff_worksheets
from openmath.doctor import DoctorReport, run_doctor
from openmath.engine.evaluator import evaluate_worksheet, isolated_eval_hook_context
from openmath.engine.excel_io import excel_sandbox_context, parse_uploaded_table
from openmath.engine.cas_rust import cas_backend_info
from openmath.engine.fem_rust import get_fem_backend_info
from openmath.engine.num_rust import num_backend_info
from openmath.engine.units_rust import units_backend_info
from openmath.exporters.bom_exporter import bom_to_csv, bom_to_docx_bytes, bom_to_xlsx_bytes, extract_bom
from openmath.exporters.docx_exporter import export_docx
from openmath.exporters.gallery_exporter import render_gallery_html_string
from openmath.exporters.html_exporter import worksheet_to_html
from openmath.exporters.ipynb_exporter import worksheet_to_ipynb
from openmath.exporters.latex_exporter import worksheet_to_latex
from openmath.exporters.markdown_exporter import worksheet_to_markdown
from openmath.exporters.matlab_exporter import worksheet_to_matlab
from openmath.exporters.pdf_exporter import export_pdf
from openmath.exporters.python_exporter import worksheet_to_python
from openmath.exporters.xlsx_exporter import worksheet_to_xlsx_bytes
from openmath.importers.csv_reader import parse_csv_bytes
from openmath.importers.matlab_reader import parse_matlab_script
from openmath.importers.smath_reader import parse_smath_xml
from openmath.importers.xlsx_reader import parse_xlsx_bytes
from openmath.linter import LintReport, lint_worksheet
from openmath.mcdx.reader import inspect_mcdx, read_mcdx
from openmath.mcdx.writer import write_mcdx
from openmath.xmcd.reader import inspect_xmcd, parse_xmcd_xml
from openmath.mcp_server import handle_jsonrpc_message
from openmath.models import Region, Worksheet
from openmath.optimize_sheet import OptimizeRequest, OptimizeResult, optimize_worksheet
from openmath.portfolio import build_project_bundle
from openmath.scaffold import SCAFFOLD_CATALOG, _build_template_sheet, list_scaffold_templates
from openmath.sdk import import_jupyter_notebook
from openmath.sheet_tester import SheetTestSuiteReport, run_inline_sheet_tests, run_sheet_tests
from openmath.signoff import sign_worksheet, verify_worksheet
from openmath.unit_converter import convert_unit_expression, get_units_catalog
from openmath.verification import VerificationBookReport, run_verification_benchmarks

def _resolve_root_dir() -> pathlib.Path:
    env_root = os.environ.get("OPENMATH_ROOT")
    if env_root:
        cand = pathlib.Path(env_root)
        if cand.is_dir():
            return cand
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return pathlib.Path(getattr(sys, "_MEIPASS"))
    pkg_parent = pathlib.Path(__file__).resolve().parent.parent
    if (pkg_parent / "examples").is_dir() or (pkg_parent / "web" / "dist").is_dir():
        return pkg_parent
    cwd = pathlib.Path.cwd()
    if (cwd / "examples").is_dir() or (cwd / "web" / "dist").is_dir():
        return cwd
    return pkg_parent


ROOT_DIR = _resolve_root_dir()
EXAMPLES_DIR = ROOT_DIR / "examples"
WEB_DIST_DIR = ROOT_DIR / "web" / "dist"


class BatchRequest(BaseModel):
    worksheet: Worksheet
    variants: list[dict[str, Any]] = Field(default_factory=list)
    outputs: list[str] | None = None
    formats: list[str] = Field(default_factory=lambda: ["omath", "mcdx", "pdf", "docx"])


class SheetTestRunRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)
    cases: list[dict[str, Any]] = Field(default_factory=list)


class DiffRequest(BaseModel):
    old_worksheet: Worksheet
    new_worksheet: Worksheet
    include_unchanged: bool = True
    format: str = "json"


class SignRequest(BaseModel):
    worksheet: Worksheet
    author: str = ""
    role: str = "Инженер-расчетчик"
    comment: str = ""


class VerifyRequest(BaseModel):
    worksheet: Worksheet
    strict: bool = False


class ScaffoldCreateRequest(BaseModel):
    template: str = "gost-report"
    title: str | None = None
    author: str | None = None
    organization: str | None = None
    document_code: str | None = None


class PortfolioBundleRequest(BaseModel):
    worksheets: list[Worksheet] = Field(default_factory=list)
    include_pdf: bool = False
    strict: bool = False
    project_title: str = "Реестр инженерных расчетов OpenMath"


class AreaLockRequest(BaseModel):
    worksheet: Worksheet
    area_id: str
    password: str = Field(..., min_length=1)
    hide_on_export: bool = True


class AreaUnlockRequest(BaseModel):
    worksheet: Worksheet
    area_id: str
    password: str = Field(..., min_length=1)


class SessionCreateRequest(BaseModel):
    session_id: str | None = None
    title: str = "Live Engineering Session"
    worksheet: Worksheet | None = None
    evaluate: bool = True


class SessionWorksheetRequest(BaseModel):
    worksheet: Worksheet
    evaluate: bool = True
    expected_version: int | None = None


class SessionRegionUpsertRequest(BaseModel):
    region: Region
    evaluate: bool = True
    expected_version: int | None = None


class SessionRegionPatchRequest(BaseModel):
    patch: dict[str, Any] = Field(default_factory=dict)
    evaluate: bool = True
    expected_version: int | None = None


class SessionEvaluateRequest(BaseModel):
    inputs: dict[str, Any] | None = None
    expected_version: int | None = None


class ExcelComponentExportRequest(BaseModel):
    rows: list[list[Any]] = Field(default_factory=list)
    headers: list[str] = Field(default_factory=list)
    sheet_name: str = "Sheet1"
    include_headers_row: bool = False


class ControlTriggerRequest(BaseModel):
    worksheet: Worksheet
    region_id: str
    action: str = "change"
    value: Any = None


class SessionControlTriggerRequest(BaseModel):
    action: str = "change"
    value: Any = None
    expected_version: int | None = None


class EfiRegisterRequest(BaseModel):
    name: str
    wasm_base64: str
    export_name: str = ""
    runtime: str = "wasm"
    param_units: list[str] = Field(default_factory=list)
    return_unit: str = ""
    description: str = ""
    max_fuel: int = 100_000


class EfiCallRequest(BaseModel):
    name: str
    args: list[Any] = Field(default_factory=list)


class SymbolicEvalRequest(BaseModel):
    expression: str
    modifiers: list[str] | str | None = None
    variables: dict[str, Any] | None = None
    precision: int = 6


class UnitConvertRequest(BaseModel):
    expr: str
    to: str


_DEFAULT_LOCAL_CORS_ORIGINS: list[str] = [
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:8012",
    "http://localhost:8012",
    "tauri://localhost",
    "http://tauri.localhost",
]

_HEAVY_COMPUTE_PATHS: tuple[str, ...] = (
    "/api/evaluate",
    "/api/batch",
    "/api/controls/trigger",
    "/api/optimize",
    "/mcp",
)


def _resolve_cors_origins() -> list[str]:
    raw = os.environ.get("OPENMATH_CORS_ORIGINS", "").strip()
    if raw:
        origins = [o.strip() for o in raw.split(",") if o.strip()]
        if origins:
            return origins
    return list(_DEFAULT_LOCAL_CORS_ORIGINS)


def _extract_auth_token(headers: Any, query_params: Any) -> str:
    auth_hdr = str(headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    x_tok = str(headers.get("x-openmath-token") or "").strip()
    if x_tok:
        return x_tok
    if query_params is not None:
        q_tok = str(query_params.get("token") or "").strip()
        if q_tok:
            return q_tok
    return ""


def _normalize_api_path(path: str) -> str:
    """Collapse duplicate slashes and normalize dot segments before auth / rate-limit checks."""
    collapsed = re.sub(r"/+", "/", path or "/")
    norm = posixpath.normpath(collapsed)
    if not norm.startswith("/"):
        norm = "/" + norm
    return norm


def _is_protected_api_path(norm_path: str) -> bool:
    if norm_path == "/api/health":
        return False
    return (
        norm_path == "/api"
        or norm_path.startswith("/api/")
        or norm_path == "/mcp"
        or norm_path.startswith("/mcp/")
    )


def _check_request_auth(path: str, headers: Any, query_params: Any) -> tuple[int, str] | None:
    """Enforce bearer/API-key auth when `OPENMATH_API_TOKEN` is set or in `OPENMATH_PROFILE=server`."""
    norm_path = _normalize_api_path(path)
    if not _is_protected_api_path(norm_path):
        return None
    profile = os.environ.get("OPENMATH_PROFILE", "desktop").strip().lower()
    expected_token = os.environ.get("OPENMATH_API_TOKEN", "").strip()
    allow_anon = os.environ.get("OPENMATH_ALLOW_ANONYMOUS", "").strip().lower() in ("1", "true", "yes")
    if expected_token:
        provided = _extract_auth_token(headers, query_params)
        if not provided or not hmac.compare_digest(provided, expected_token):
            return 401, "Unauthorized: valid Authorization Bearer token or X-OpenMath-Token header required."
        return None
    if profile == "server" and not allow_anon:
        return (
            503,
            "Server profile requires OPENMATH_API_TOKEN to be configured (or explicit OPENMATH_ALLOW_ANONYMOUS=1).",
        )
    return None


async def _enforce_streaming_body_limit(request: Request, max_body: int) -> JSONResponse | None:
    """Stream-validate request payload size chunk-by-chunk without buffering unbounded streams."""
    cl_hdr = request.headers.get("content-length")
    if cl_hdr is not None:
        try:
            cl_val = int(cl_hdr.strip())
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length header."})
        if cl_val < 0:
            return JSONResponse(status_code=400, content={"detail": "Invalid negative Content-Length header."})
        if cl_val > max_body:
            return JSONResponse(
                status_code=413,
                content={"detail": f"Request payload exceeds limit of {max_body} bytes."},
            )

    has_body = (
        request.method in ("POST", "PUT", "PATCH", "DELETE")
        or cl_hdr is not None
        or request.headers.get("transfer-encoding") is not None
    )
    if has_body:
        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
            if total > max_body:
                return JSONResponse(
                    status_code=413,
                    content={"detail": f"Request payload exceeds limit of {max_body} bytes."},
                )
            chunks.append(chunk)
        request._body = b"".join(chunks)
    return None


class _SlidingWindowRateLimiter:
    """Thread-safe per-IP / per-token sliding-window rate limiter with O(1) TTL & bounded LRU memory."""

    def __init__(self, window_sec: float = 60.0, max_buckets: int = 4096) -> None:
        self._window_sec = max(1.0, float(window_sec))
        self._max_buckets = max(16, int(max_buckets))
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def check(self, key: str, limit: int) -> tuple[bool, int, int]:
        """Return `(allowed, remaining, retry_after_sec)` for `key` under `limit` reqs/window."""
        if limit <= 0:
            return True, 0, 0
        now = time.monotonic()
        cutoff = now - self._window_sec
        with self._lock:
            # 1. Amortized O(1) TTL eviction from oldest OrderedDict head
            while self._buckets:
                _oldest_k, oldest_dq = next(iter(self._buckets.items()))
                if not oldest_dq or oldest_dq[-1] <= cutoff:
                    self._buckets.popitem(last=False)
                else:
                    break

            q = self._buckets.get(key)
            if q is not None:
                while q and q[0] <= cutoff:
                    q.popleft()
                if len(q) >= limit:
                    retry_after = max(1, int(math.ceil((q[0] + self._window_sec) - now)))
                    return False, 0, retry_after
                q.append(now)
                self._buckets.move_to_end(key)
                remaining = max(0, limit - len(q))
                return True, remaining, 0

            # 2. Hard O(1) LRU cap so million-IP floods never grow memory unboundedly
            while len(self._buckets) >= self._max_buckets:
                self._buckets.popitem(last=False)
            q = deque([now])
            self._buckets[key] = q
            remaining = max(0, limit - 1)
            return True, remaining, 0


def _rate_limit_key(request: Request) -> str:
    tok = _extract_auth_token(request.headers, request.query_params)
    if tok:
        digest = hashlib.sha256(tok.encode("utf-8")).hexdigest()[:16]
        return f"token:{digest}"
    trust_proxy = os.environ.get("OPENMATH_TRUST_PROXY", "").strip().lower() in ("1", "true", "yes")
    if trust_proxy:
        xff = str(request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            return f"ip:{xff.split(',')[0].strip()}"
    host = request.client.host if request.client is not None else "unknown"
    return f"ip:{host}"


def _effective_rate_limit_rpm() -> int:
    raw = os.environ.get("OPENMATH_RATE_LIMIT_RPM", "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    profile = os.environ.get("OPENMATH_PROFILE", "desktop").strip().lower()
    return 120 if profile == "server" else 0


def _worker_isolation_enabled() -> bool:
    raw = os.environ.get("OPENMATH_ISOLATED_WORKER", "").strip().lower()
    if raw in ("1", "true", "yes"):
        return True
    if raw in ("0", "false", "no"):
        return False
    profile = os.environ.get("OPENMATH_PROFILE", "desktop").strip().lower()
    return profile == "server"


def create_app(data_root: pathlib.Path | None = None) -> FastAPI:
    worker_pool_holder: dict[str, IsolatedEvalWorkerPool | None] = {"pool": None}
    worker_pool_lock = threading.Lock()

    def _effective_sandbox_root() -> pathlib.Path:
        env_root = os.environ.get("OPENMATH_DATA_ROOT", "").strip()
        return (data_root or (pathlib.Path(env_root) if env_root else pathlib.Path.cwd())).resolve()

    def _get_worker_pool() -> IsolatedEvalWorkerPool:
        with worker_pool_lock:
            pool = worker_pool_holder["pool"]
            if pool is None:
                cfg = WorkerConfig.from_env(sandbox_root=_effective_sandbox_root())
                pool = IsolatedEvalWorkerPool(cfg)
                worker_pool_holder["pool"] = pool
            return pool

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        try:
            yield
        finally:
            pool = worker_pool_holder.get("pool")
            if pool is not None:
                pool.shutdown()
                worker_pool_holder["pool"] = None

    app = FastAPI(
        title="OpenMath API",
        version=__version__,
        description="Open-source PTC Mathcad Prime (.mcdx) compatible calculation engine and exporter.",
        lifespan=_lifespan,
    )
    app.state.worker_pool_holder = worker_pool_holder

    @app.exception_handler(WorkerTimeoutError)
    async def _handle_worker_timeout(_request: Request, exc: WorkerTimeoutError) -> JSONResponse:
        return JSONResponse(status_code=504, content={"detail": str(exc)})

    @app.exception_handler(WorkerCrashError)
    async def _handle_worker_crash(_request: Request, exc: WorkerCrashError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    def _isolated_eval_runner(ws: Worksheet) -> Worksheet:
        pool = _get_worker_pool()
        return pool.evaluate(ws, sandbox_root=_effective_sandbox_root())

    def _isolated_symbolic_runner(args: dict[str, Any]) -> dict[str, Any]:
        pool = _get_worker_pool()
        return pool.evaluate_symbolic(args, sandbox_root=_effective_sandbox_root())

    cors_origins = _resolve_cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-OpenMath-Token"],
    )

    max_conc = max(1, int(os.environ.get("OPENMATH_MAX_CONCURRENT_EVALS", "16") or "16"))
    eval_semaphore = asyncio.Semaphore(max_conc)
    rate_window_sec = float(os.environ.get("OPENMATH_RATE_LIMIT_WINDOW_SEC", "60") or "60")
    rate_max_buckets = int(os.environ.get("OPENMATH_RATE_LIMIT_MAX_BUCKETS", "4096") or "4096")
    rate_limiter = _SlidingWindowRateLimiter(window_sec=rate_window_sec, max_buckets=rate_max_buckets)

    @app.middleware("http")
    async def _security_and_sandbox_middleware(request: Request, call_next: Any) -> Response:
        norm_path = _normalize_api_path(request.url.path)

        # 1. Authentication check first (skip CORS preflight OPTIONS) so unauthenticated clients
        # cannot probe or stream large bodies before failing auth
        if request.method != "OPTIONS":
            auth_err = _check_request_auth(norm_path, request.headers, request.query_params)
            if auth_err is not None:
                code, msg = auth_err
                return JSONResponse(status_code=code, content={"detail": msg})

        # 2. Streaming request body size guard (default 32 MiB; validates both Content-Length and chunked streams)
        max_body = max(
            256,
            int(os.environ.get("OPENMATH_MAX_BODY_BYTES", str(32 * 1024 * 1024)) or str(32 * 1024 * 1024)),
        )
        body_err = await _enforce_streaming_body_limit(request, max_body)
        if body_err is not None:
            return body_err

        # 3. Per-IP / per-token rate limiting (skip OPTIONS and /api/health)
        rl_limit = _effective_rate_limit_rpm()
        rl_remaining: int | None = None
        if rl_limit > 0 and request.method != "OPTIONS" and _is_protected_api_path(norm_path):
            allowed, remaining, retry_after = rate_limiter.check(_rate_limit_key(request), rl_limit)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={"detail": f"Rate limit exceeded ({rl_limit} requests per window). Retry later."},
                    headers={
                        "Retry-After": str(retry_after),
                        "X-RateLimit-Limit": str(rl_limit),
                        "X-RateLimit-Remaining": "0",
                    },
                )
            rl_remaining = remaining

        # 4. Concurrency cap for compute-heavy endpoints + sandbox context + full worker isolation hook
        # Single end-to-end wall-clock deadline covers BOTH semaphore wait AND worker execution.
        is_heavy = request.method == "POST" and any(norm_path.startswith(p) for p in _HEAVY_COMPUTE_PATHS)
        iso_on = _worker_isolation_enabled()
        eval_hook = _isolated_eval_runner if iso_on else None
        sym_hook = _isolated_symbolic_runner if iso_on else None
        _pool_obj = worker_pool_holder.get("pool")
        _pool_cfg = getattr(_pool_obj, "config", None)
        req_timeout_s = (
            float(_pool_cfg.timeout_sec)
            if _pool_cfg is not None
            else WorkerConfig.from_env().timeout_sec
        )
        req_deadline = (time.monotonic() + max(0.05, req_timeout_s)) if iso_on else None
        if is_heavy:
            if req_deadline is not None:
                rem_sem = req_deadline - time.monotonic()
                if rem_sem <= 0.0:
                    return JSONResponse(
                        status_code=504,
                        content={"detail": f"Evaluation request timed out after {req_timeout_s:.2f}s."},
                    )
                try:
                    await asyncio.wait_for(eval_semaphore.acquire(), timeout=rem_sem)
                except asyncio.TimeoutError:
                    return JSONResponse(
                        status_code=504,
                        content={
                            "detail": (
                                f"Evaluation request timed out after {req_timeout_s:.2f}s "
                                "waiting for concurrency slot."
                            )
                        },
                    )
            else:
                await eval_semaphore.acquire()
            try:
                with (
                    excel_sandbox_context(_effective_sandbox_root()),
                    isolated_eval_hook_context(eval_hook, sym_hook),
                    request_deadline_context(req_deadline),
                ):
                    resp = await call_next(request)
            finally:
                eval_semaphore.release()
        else:
            with (
                excel_sandbox_context(_effective_sandbox_root()),
                isolated_eval_hook_context(eval_hook, sym_hook),
                request_deadline_context(req_deadline),
            ):
                resp = await call_next(request)

        # 5. Baseline HTTP security & rate-limit headers
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if rl_remaining is not None:
            resp.headers["X-RateLimit-Limit"] = str(rl_limit)
            resp.headers["X-RateLimit-Remaining"] = str(rl_remaining)
        return resp

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        profile = os.environ.get("OPENMATH_PROFILE", "desktop").strip().lower() or "desktop"
        auth_enabled = bool(os.environ.get("OPENMATH_API_TOKEN", "").strip())
        excel_info = get_excel_backend_info()
        fem_info = get_fem_backend_info()
        units_info = units_backend_info()
        cas_info = cas_backend_info()
        num_info = num_backend_info()
        return {
            "status": "ok",
            "version": __version__,
            "profile": profile,
            "auth_enabled": auth_enabled,
            "worker_isolation": _worker_isolation_enabled(),
            "rate_limit_rpm": _effective_rate_limit_rpm(),
            "excel_backend": excel_info["backend"],
            "fem_backend": fem_info["backend"],
            "units_backend": units_info["backend"],
            "cas_backend": cas_info["backend"],
            "num_backend": num_info["backend"],
        }

    @app.get("/api/sbom")
    def api_sbom(format: str = "cyclonedx", include_dev: bool = False) -> dict[str, Any]:
        sbom_doc = generate_sbom(include_dev=include_dev)
        if format.strip().lower() == "summary":
            return summarize_sbom(sbom_doc)
        return sbom_doc

    @app.get("/api/doctor", response_model=DoctorReport)
    def api_doctor() -> DoctorReport:
        return run_doctor()

    @app.get("/api/verify-benchmarks", response_model=VerificationBookReport)
    def api_verify_benchmarks() -> VerificationBookReport:
        return run_verification_benchmarks()

    initial_file_holder: dict[str, str | None] = {
        "path": os.environ.get("OPENMATH_INITIAL_FILE") or None
    }

    @app.get("/api/initial-file")
    def api_initial_file() -> dict[str, Any]:
        fpath = initial_file_holder.get("path")
        if not fpath:
            return {"has_file": False, "worksheet": None}
        initial_file_holder["path"] = None
        p = pathlib.Path(fpath)
        if not p.is_file():
            return {"has_file": False, "worksheet": None}
        try:
            if p.suffix.lower() == ".mcdx":
                ws = evaluate_worksheet(read_mcdx(p))
            else:
                ws = evaluate_worksheet(Worksheet.from_json(p.read_text(encoding="utf-8")))
            return {"has_file": True, "filename": p.name, "worksheet": ws.model_dump()}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to open initial file: {exc}") from exc

    @app.post("/api/evaluate", response_model=Worksheet)
    async def api_evaluate(worksheet: Worksheet) -> Worksheet:
        if _worker_isolation_enabled():
            pool = _get_worker_pool()
            try:
                return await asyncio.to_thread(
                    pool.evaluate,
                    worksheet,
                    sandbox_root=_effective_sandbox_root(),
                )
            except WorkerTimeoutError as exc:
                raise HTTPException(status_code=504, detail=str(exc)) from exc
            except WorkerCrashError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        return evaluate_worksheet(worksheet)

    @app.post("/api/lint", response_model=LintReport)
    def api_lint(worksheet: Worksheet, strict: bool = False) -> LintReport:
        return lint_worksheet(worksheet, strict=strict)

    @app.post("/api/checks", response_model=DesignChecksReport)
    def api_checks(worksheet: Worksheet) -> DesignChecksReport:
        return extract_design_checks(worksheet, auto_evaluate=True)

    @app.post("/api/audit", response_model=AuditReport)
    def api_audit(worksheet: Worksheet) -> AuditReport:
        return audit_worksheet(worksheet)

    @app.get("/api/units/catalog")
    def api_units_catalog() -> dict[str, Any]:
        return {"catalog": get_units_catalog()}

    @app.post("/api/units/convert")
    def api_units_convert(req: UnitConvertRequest) -> dict[str, Any]:
        try:
            return convert_unit_expression(req.expr, req.to)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/optimize", response_model=OptimizeResult)
    def api_optimize(req: OptimizeRequest) -> OptimizeResult:
        try:
            return optimize_worksheet(
                req.worksheet,
                objective=req.objective,
                variables=req.variables,
                sense=req.sense,
                constraints=req.constraints,
                method=req.method,
                max_iter=req.max_iter,
                seed=req.seed,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/portfolio/bundle")
    def api_portfolio_bundle(req: PortfolioBundleRequest) -> Response:
        if not req.worksheets:
            raise HTTPException(status_code=400, detail="worksheets list must not be empty")
        with tempfile.TemporaryDirectory(prefix="openmath_portfolio_api_") as tmp:
            tmp_dir = pathlib.Path(tmp)
            sheet_files: list[pathlib.Path] = []
            for idx, ws in enumerate(req.worksheets, start=1):
                fpath = tmp_dir / f"sheet_{idx:02d}.omath.json"
                fpath.write_text(ws.to_json(indent=2), encoding="utf-8")
                sheet_files.append(fpath)
            zip_out = tmp_dir / "OpenMath Project Bundle.zip"
            build_project_bundle(
                sheet_files,
                zip_out,
                include_pdf=req.include_pdf,
                strict=req.strict,
                project_title=req.project_title,
            )
            return Response(
                content=zip_out.read_bytes(),
                media_type="application/zip",
                headers={"Content-Disposition": 'attachment; filename="OpenMath Project Bundle.zip"'},
            )

    @app.post("/api/diff")
    def api_diff(req: DiffRequest) -> Any:
        rep = diff_worksheets(
            req.old_worksheet,
            req.new_worksheet,
            include_unchanged=req.include_unchanged,
        )
        fmt = (req.format or "json").strip().lower()
        if fmt == "html":
            return Response(
                content=diff_to_html(rep).encode("utf-8"),
                media_type="text/html; charset=utf-8",
            )
        if fmt in ("md", "markdown"):
            return Response(
                content=diff_to_markdown(rep).encode("utf-8"),
                media_type="text/markdown; charset=utf-8",
            )
        if fmt == "pdf":
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                tmp_pdf = pathlib.Path(tf.name)
            try:
                diff_to_pdf(rep, tmp_pdf)
                pdf_bytes = tmp_pdf.read_bytes()
            finally:
                tmp_pdf.unlink(missing_ok=True)
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": 'attachment; filename="OpenMath Diff Report.pdf"'},
            )
        return rep.model_dump()

    @app.post("/api/diff/pdf")
    def api_diff_pdf(req: DiffRequest) -> Response:
        rep = diff_worksheets(
            req.old_worksheet,
            req.new_worksheet,
            include_unchanged=req.include_unchanged,
        )
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tmp_pdf = pathlib.Path(tf.name)
        try:
            diff_to_pdf(rep, tmp_pdf)
            pdf_bytes = tmp_pdf.read_bytes()
        finally:
            tmp_pdf.unlink(missing_ok=True)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="OpenMath Diff Report.pdf"'},
        )

    @app.post("/api/sign")
    def api_sign(req: SignRequest) -> dict[str, Any]:
        ws_signed, stamp, _sig = sign_worksheet(
            req.worksheet,
            author=req.author,
            role=req.role,
            comment=req.comment,
            embed=True,
            save_sheet=False,
            write_sidecar=False,
        )
        return {
            "worksheet": ws_signed.model_dump(),
            "signoff": stamp.model_dump(),
        }

    @app.post("/api/verify")
    def api_verify(req: VerifyRequest) -> dict[str, Any]:
        rep = verify_worksheet(req.worksheet, strict=req.strict)
        return rep.model_dump()

    @app.get("/api/scaffold/templates")
    def api_scaffold_templates() -> list[dict[str, Any]]:
        return list_scaffold_templates()

    @app.get("/api/templates")
    def api_list_templates() -> list[dict[str, Any]]:
        return list_scaffold_templates()

    @app.post("/api/templates/{name}", response_model=Worksheet)
    def api_create_template_by_name(name: str, req: ScaffoldCreateRequest | None = None) -> Worksheet:
        key = name.strip().lower()
        opts = req or ScaffoldCreateRequest(template=key)
        if key == "blank":
            ws = Worksheet(
                title=(opts.title or "Новый инженерный расчет").strip(),
                author=(opts.author or "").strip(),
            )
            return evaluate_worksheet(ws)
        if key not in SCAFFOLD_CATALOG:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown template '{name}'. Available: {', '.join(SCAFFOLD_CATALOG.keys())}",
            )
        sheet = _build_template_sheet(key, title=opts.title, author=opts.author)
        ws = sheet.worksheet
        if opts.organization:
            ws.page_settings.gost_stamp.organization = opts.organization.strip()
        if opts.document_code:
            ws.page_settings.gost_stamp.document_code = opts.document_code.strip()
        return evaluate_worksheet(ws)

    @app.post("/api/scaffold/create", response_model=Worksheet)
    def api_scaffold_create(req: ScaffoldCreateRequest) -> Worksheet:
        key = (req.template or "gost-report").strip().lower()
        if key == "blank":
            ws = Worksheet(
                title=(req.title or "Новый инженерный расчет").strip(),
                author=(req.author or "").strip(),
            )
            if req.organization:
                ws.page_settings.gost_stamp.organization = req.organization.strip()
            if req.document_code:
                ws.page_settings.gost_stamp.document_code = req.document_code.strip()
            return evaluate_worksheet(ws)
        if key not in SCAFFOLD_CATALOG:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown scaffold template '{req.template}'. Available: {', '.join(SCAFFOLD_CATALOG.keys())}",
            )
        sheet = _build_template_sheet(key, title=req.title, author=req.author)
        ws = sheet.worksheet
        if req.organization:
            ws.page_settings.gost_stamp.organization = req.organization.strip()
        if req.document_code:
            ws.page_settings.gost_stamp.document_code = req.document_code.strip()
        return evaluate_worksheet(ws)

    @app.post("/api/import/ipynb", response_model=Worksheet)
    async def api_import_ipynb(file: UploadFile = File(...)) -> Worksheet:
        data = await file.read()
        with tempfile.NamedTemporaryFile(suffix=".ipynb", delete=False) as tf:
            tf.write(data)
            tmp_path = pathlib.Path(tf.name)
        try:
            ws = import_jupyter_notebook(tmp_path)
            if not ws.title or ws.title == tmp_path.stem:
                ws.title = pathlib.Path(file.filename or "Notebook").stem
            return evaluate_worksheet(ws)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to import .ipynb: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.get("/api/examples")
    def api_list_examples() -> list[dict[str, str]]:
        if not EXAMPLES_DIR.exists():
            return []
        items: list[dict[str, str]] = []
        for p in sorted(EXAMPLES_DIR.glob("*.omath.json")):
            try:
                ws = Worksheet.from_json(p.read_text(encoding="utf-8"))
                items.append({"id": p.stem.replace(".omath", ""), "title": ws.title, "description": ws.description})
            except Exception:
                continue
        # Keep the canonical starter sheet first regardless of alphabetical additions
        items.sort(key=lambda item: (0 if item["id"] == "beam_bending_sopromat" else 1, item["id"]))
        return items

    @app.get("/api/examples/{example_id}", response_model=Worksheet)
    def api_get_example(example_id: str) -> Worksheet:
        safe_id = pathlib.Path(example_id).name
        target = EXAMPLES_DIR / f"{safe_id}.omath.json"
        if not target.exists():
            raise HTTPException(status_code=404, detail=f"Example '{safe_id}' not found")
        ws = Worksheet.from_json(target.read_text(encoding="utf-8"))
        return evaluate_worksheet(ws)

    @app.post("/api/import/mcdx", response_model=Worksheet)
    async def api_import_mcdx(file: UploadFile = File(...)) -> Worksheet:
        data = await file.read()
        with tempfile.NamedTemporaryFile(suffix=".mcdx", delete=False) as tf:
            tf.write(data)
            tmp_path = pathlib.Path(tf.name)
        try:
            ws = read_mcdx(tmp_path)
            if not ws.title or ws.title == tmp_path.stem:
                ws.title = pathlib.Path(file.filename or "Sheet").stem
            return evaluate_worksheet(ws)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse .mcdx: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.post("/api/import/xmcd", response_model=Worksheet)
    async def api_import_xmcd(file: UploadFile = File(...)) -> Worksheet:
        data = await file.read()
        try:
            fname = file.filename or "sheet.xmcd"
            stem = pathlib.Path(fname).stem
            ws = parse_xmcd_xml(data, title=stem, source_file=fname)
            return evaluate_worksheet(ws)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse Mathcad 15 .xmcd: {exc}") from exc

    @app.post("/api/inspect/xmcd")
    async def api_inspect_xmcd(file: UploadFile = File(...)) -> dict[str, Any]:
        data = await file.read()
        with tempfile.NamedTemporaryFile(suffix=".xmcd", delete=False) as tf:
            tf.write(data)
            tmp_path = pathlib.Path(tf.name)
        try:
            return inspect_xmcd(tmp_path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to inspect .xmcd: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.post("/api/import/table")
    async def api_import_table(file: UploadFile = File(...), sheet: str = "") -> dict[str, Any]:
        data = await file.read()
        try:
            return parse_uploaded_table(file.filename or "table.csv", data, sheet=sheet)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse table file: {exc}") from exc

    @app.post("/api/table/parse-clipboard")
    async def api_table_parse_clipboard(payload: dict[str, Any]) -> dict[str, Any]:
        from openmath.engine.excel_component import parse_clipboard_table

        return parse_clipboard_table(
            text=str(payload.get("text") or ""),
            html_text=str(payload.get("html") or ""),
        )

    @app.post("/api/table/format-clipboard")
    async def api_table_format_clipboard(payload: dict[str, Any]) -> dict[str, str]:
        from openmath.engine.excel_component import format_table_clipboard

        return format_table_clipboard(
            headers=[str(h) for h in (payload.get("headers") or [])],
            rows=list(payload.get("rows") or []),
            column_units=[str(u) for u in (payload.get("column_units") or [])],
            include_units_in_header=bool(payload.get("include_units_in_header", True)),
        )

    @app.get("/api/bridge/info")
    async def api_bridge_info() -> dict[str, Any]:
        from openmath.bridge_sdk import BRIDGE_PROTOCOL_VERSION, list_bridge_connectors
        from openmath.plugins import list_plugins

        return {
            "protocol_version": BRIDGE_PROTOCOL_VERSION,
            "open_core": True,
            "connectors": [c.model_dump() for c in list_bridge_connectors()],
            "plugins_count": len(list_plugins()),
        }

    @app.post("/api/bridge/sync")
    async def api_bridge_sync(payload: dict[str, Any]) -> dict[str, Any]:
        from openmath.bridge_sdk import BridgeSyncRequest, run_bridge_sync

        try:
            req = BridgeSyncRequest.model_validate(payload)
            return run_bridge_sync(req).model_dump()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Bridge sync failed: {exc}") from exc

    @app.get("/api/plugins")
    async def api_plugins_list() -> dict[str, Any]:
        from openmath.plugins import list_plugins

        return {"plugins": list_plugins()}

    @app.post("/api/import/smath", response_model=Worksheet)
    async def api_import_smath(file: UploadFile = File(...)) -> Worksheet:
        data = await file.read()
        try:
            stem = pathlib.Path(file.filename or "smath_sheet.sm").stem
            ws = parse_smath_xml(data, title=stem)
            return evaluate_worksheet(ws)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse SMath Studio .sm file: {exc}") from exc

    @app.post("/api/import/matlab", response_model=Worksheet)
    async def api_import_matlab(file: UploadFile = File(...)) -> Worksheet:
        data = await file.read()
        try:
            stem = pathlib.Path(file.filename or "script.m").stem
            ws = parse_matlab_script(data.decode("utf-8", errors="replace"), title=stem)
            return evaluate_worksheet(ws)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse MATLAB .m script: {exc}") from exc

    @app.post("/api/import/xlsx", response_model=Worksheet)
    async def api_import_xlsx(file: UploadFile = File(...)) -> Worksheet:
        data = await file.read()
        try:
            stem = pathlib.Path(file.filename or "workbook.xlsx").stem
            ws = parse_xlsx_bytes(data, title=stem)
            return evaluate_worksheet(ws)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse Excel .xlsx file: {exc}") from exc

    @app.post("/api/import/csv", response_model=Worksheet)
    async def api_import_csv(file: UploadFile = File(...)) -> Worksheet:
        data = await file.read()
        try:
            fname = file.filename or "sensor_data.csv"
            p = pathlib.Path(fname)
            sep = "\t" if p.suffix.lower() == ".tsv" else None
            ws = parse_csv_bytes(data, title=p.stem.replace("_", " "), delimiter=sep)
            return evaluate_worksheet(ws)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse CSV/TSV file: {exc}") from exc

    @app.post("/api/inspect/mcdx")
    async def api_inspect_mcdx(file: UploadFile = File(...)) -> dict[str, Any]:
        data = await file.read()
        with tempfile.NamedTemporaryFile(suffix=".mcdx", delete=False) as tf:
            tf.write(data)
            tmp_path = pathlib.Path(tf.name)
        try:
            return inspect_mcdx(tmp_path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to inspect .mcdx: {exc}") from exc
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.post("/api/export/mcdx")
    def api_export_mcdx(worksheet: Worksheet) -> Response:
        ws_eval = evaluate_worksheet(worksheet)
        with tempfile.NamedTemporaryFile(suffix=".mcdx", delete=False) as tf:
            tmp_path = pathlib.Path(tf.name)
        try:
            write_mcdx(ws_eval, tmp_path)
            return Response(
                content=tmp_path.read_bytes(),
                media_type="application/octet-stream",
                headers={"Content-Disposition": 'attachment; filename="OpenMath Sheet.mcdx"'},
            )
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.post("/api/export/pdf")
    def api_export_pdf(worksheet: Worksheet, signed: bool = False) -> Response:
        ws_eval = evaluate_worksheet(worksheet)
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tmp_path = pathlib.Path(tf.name)
        try:
            export_pdf(ws_eval, tmp_path, signed=signed)
            return Response(
                content=tmp_path.read_bytes(),
                media_type="application/pdf",
                headers={"Content-Disposition": 'attachment; filename="OpenMath Report.pdf"'},
            )
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.post("/api/export/docx")
    def api_export_docx(worksheet: Worksheet) -> Response:
        ws_eval = evaluate_worksheet(worksheet)
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tf:
            tmp_path = pathlib.Path(tf.name)
        try:
            export_docx(ws_eval, tmp_path)
            return Response(
                content=tmp_path.read_bytes(),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": 'attachment; filename="OpenMath Report.docx"'},
            )
        finally:
            tmp_path.unlink(missing_ok=True)

    @app.post("/api/export/latex")
    def api_export_latex(worksheet: Worksheet, template: str = "article") -> Response:
        try:
            tex_src, _figs = worksheet_to_latex(worksheet, template=template, auto_evaluate=True)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return Response(
            content=tex_src.encode("utf-8"),
            media_type="application/x-tex; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="OpenMath Report.tex"'},
        )

    @app.post("/api/export/markdown")
    def api_export_markdown(worksheet: Worksheet) -> Response:
        md_src, _figs = worksheet_to_markdown(worksheet, embed_svg_mode="data_uri", auto_evaluate=True)
        return Response(
            content=md_src.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="OpenMath Report.md"'},
        )

    @app.post("/api/export/html")
    def api_export_html(worksheet: Worksheet, signed: bool = False) -> Response:
        html_src = worksheet_to_html(worksheet, auto_evaluate=True, signed=signed)
        return Response(
            content=html_src.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="OpenMath Report.html"'},
        )

    @app.post("/api/export/xlsx")
    def api_export_xlsx(worksheet: Worksheet) -> Response:
        xlsx_bytes = worksheet_to_xlsx_bytes(worksheet, auto_evaluate=True)
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="OpenMath Report.xlsx"'},
        )

    @app.post("/api/export/python")
    def api_export_python(worksheet: Worksheet) -> Response:
        py_src = worksheet_to_python(worksheet)
        return Response(
            content=py_src.encode("utf-8"),
            media_type="text/x-python; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="openmath_calc.py"'},
        )

    @app.post("/api/export/ipynb")
    def api_export_ipynb(worksheet: Worksheet) -> Response:
        nb_src = worksheet_to_ipynb(worksheet, auto_evaluate=True)
        return Response(
            content=nb_src.encode("utf-8"),
            media_type="application/x-ipynb+json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="OpenMath Notebook.ipynb"'},
        )

    @app.post("/api/export/matlab")
    def api_export_matlab(worksheet: Worksheet) -> Response:
        m_src = worksheet_to_matlab(worksheet, auto_evaluate=True)
        return Response(
            content=m_src.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="openmath_calc.m"'},
        )

    @app.post("/api/export/bom")
    def api_export_bom(worksheet: Worksheet, format: str = "xlsx") -> Response:
        fmt = (format or "xlsx").strip().lower()
        rep = extract_bom(worksheet, auto_evaluate=True)
        if fmt == "json":
            return JSONResponse(content=rep.model_dump())
        if fmt == "csv":
            csv_bytes = ("\ufeff" + bom_to_csv(rep)).encode("utf-8")
            return Response(
                content=csv_bytes,
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="OpenMath BOM.csv"'},
            )
        if fmt == "xlsx":
            return Response(
                content=bom_to_xlsx_bytes(rep),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": 'attachment; filename="OpenMath BOM.xlsx"'},
            )
        if fmt == "docx":
            return Response(
                content=bom_to_docx_bytes(rep, author=worksheet.author or ""),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": 'attachment; filename="OpenMath BOM.docx"'},
            )
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported BOM format '{format}'. Expected 'xlsx', 'docx', 'csv', or 'json'.",
        )

    @app.post("/api/batch/zip")
    def api_batch_zip(req: BatchRequest) -> Response:
        if not req.variants:
            raise HTTPException(status_code=400, detail="Variants list must not be empty")
        zip_bytes, _summary = batch_variants_zip_bytes(
            template=req.worksheet,
            variants=req.variants,
            outputs=req.outputs,
            formats=tuple(req.formats),
        )
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="OpenMath Batch.zip"'},
        )

    @app.post("/api/batch/preview")
    def api_batch_preview(req: BatchRequest) -> list[dict[str, Any]]:
        if not req.variants:
            raise HTTPException(status_code=400, detail="Variants list must not be empty")
        _zip_bytes, summary = batch_variants_zip_bytes(
            template=req.worksheet,
            variants=req.variants,
            outputs=req.outputs,
            formats=(),
        )
        return summary

    @app.get("/api/gallery/html")
    def api_gallery_html(title: str = "OpenMath Engineering Calculations Gallery") -> Response:
        if not EXAMPLES_DIR.is_dir():
            raise HTTPException(status_code=404, detail="Examples directory not found")
        html_doc, _meta = render_gallery_html_string(EXAMPLES_DIR, title=title)
        return Response(
            content=html_doc.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={"Content-Disposition": 'inline; filename="OpenMath Gallery.html"'},
        )

    @app.post("/api/test/run", response_model=SheetTestSuiteReport)
    def api_test_run(req: SheetTestRunRequest) -> SheetTestSuiteReport:
        allowed_roots = [EXAMPLES_DIR.resolve(), _effective_sandbox_root()]

        def _ensure_within_roots(raw_p: str, base_dir: pathlib.Path) -> pathlib.Path:
            norm = raw_p.replace("\\", "/")
            if ".." in pathlib.PurePosixPath(norm).parts:
                raise HTTPException(status_code=403, detail=f"Access denied: path traversal in '{raw_p}'")
            cand = pathlib.Path(norm)
            resolved = cand.resolve() if cand.is_absolute() else (base_dir / cand).resolve()
            if not any(resolved.is_relative_to(r) for r in allowed_roots):
                raise HTTPException(status_code=403, detail=f"Access denied: path '{raw_p}' outside allowed roots")
            return resolved

        if req.cases:
            for c_item in req.cases:
                sh_ref = str(c_item.get("sheet") or "").strip()
                if sh_ref and c_item.get("worksheet") is None:
                    _ensure_within_roots(sh_ref, EXAMPLES_DIR.resolve())
            return run_inline_sheet_tests(req.cases, base_dir=EXAMPLES_DIR)
        if req.paths:
            safe_paths = [str(_ensure_within_roots(p, _effective_sandbox_root())) for p in req.paths]
            try:
                return run_sheet_tests(safe_paths)
            except (FileNotFoundError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        default_suite = EXAMPLES_DIR / "official_suite.omath.test.json"
        if default_suite.is_file():
            return run_sheet_tests([default_suite])
        raise HTTPException(status_code=400, detail="Provide 'cases' or 'paths' to run engineering regression tests.")

    @app.get("/api/gost/handbook")
    def api_gost_handbook(
        category: str = "",
        q: str = "",
        nominal_mm: float = 50.0,
        limit: int = 120,
    ) -> dict[str, Any]:
        from openmath.gost_handbook import get_gost_handbook

        if nominal_mm <= 0 or nominal_mm > 500:
            raise HTTPException(status_code=400, detail="nominal_mm must be in (0, 500] mm")
        return get_gost_handbook(category=category, q=q, nominal_mm=nominal_mm, limit=limit)

    @app.get("/api/gost/fit")
    def api_gost_fit(nominal_mm: float = 50.0, hole: str = "H7", shaft: str = "g6") -> dict[str, Any]:
        from openmath.gost_handbook import compute_gost_fit

        try:
            return compute_gost_fit(nominal_mm=nominal_mm, hole=hole, shaft=shaft)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/area/lock", response_model=Worksheet)
    def api_area_lock(req: AreaLockRequest) -> Worksheet:
        try:
            locked_ws = lock_worksheet_area(
                req.worksheet,
                area_id=req.area_id,
                password=req.password,
                hide_on_export=req.hide_on_export,
            )
            return evaluate_worksheet(locked_ws)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/area/unlock", response_model=Worksheet)
    def api_area_unlock(req: AreaUnlockRequest) -> Worksheet:
        try:
            unlocked_ws = unlock_worksheet_area(
                req.worksheet,
                area_id=req.area_id,
                password=req.password,
            )
            return evaluate_worksheet(unlocked_ws)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except AreaDecryptionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/excel-component/export-xlsx")
    def api_excel_component_export_xlsx(req: ExcelComponentExportRequest) -> Response:
        from openmath.engine.excel_component import grid_to_xlsx_bytes

        try:
            data = grid_to_xlsx_bytes(
                req.rows,
                headers=req.headers or None,
                sheet_name=req.sheet_name or "Sheet1",
                include_headers_row=req.include_headers_row,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="ExcelComponent.xlsx"'},
        )

    @app.post("/api/excel-component/import-xlsx")
    async def api_excel_component_import_xlsx(file: UploadFile = File(...), sheet_name: str | None = None) -> dict[str, Any]:
        import base64 as _b64

        from openmath.engine.excel_component import xlsx_bytes_to_grid

        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Empty file uploaded.")
        try:
            parsed = xlsx_bytes_to_grid(raw, sheet_name=sheet_name)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse ExcelComponent .xlsx: {exc}") from exc
        return {
            **parsed,
            "filename": file.filename or "ExcelComponent.xlsx",
            "excel_xlsx_b64": _b64.b64encode(raw).decode("ascii"),
        }

    # --- Stateful Live Session API (REST + SSE + WebSocket) ---

    @app.post("/api/sessions", response_model=SessionSnapshot)
    def api_session_create(req: SessionCreateRequest) -> SessionSnapshot:
        try:
            return DEFAULT_SESSION_MANAGER.create_session(
                worksheet=req.worksheet,
                title=req.title,
                session_id=req.session_id,
                evaluate=req.evaluate,
            )
        except SessionAlreadyExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/sessions", response_model=list[SessionSummary])
    def api_session_list() -> list[SessionSummary]:
        return DEFAULT_SESSION_MANAGER.list_sessions()

    @app.get("/api/sessions/{session_id}", response_model=SessionSnapshot)
    def api_session_get(session_id: str) -> SessionSnapshot:
        try:
            return DEFAULT_SESSION_MANAGER.get_session(session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.delete("/api/sessions/{session_id}")
    def api_session_delete(session_id: str) -> dict[str, Any]:
        deleted = DEFAULT_SESSION_MANAGER.delete_session(session_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
        return {"ok": True, "session_id": session_id, "deleted": True}

    @app.put("/api/sessions/{session_id}/worksheet", response_model=SessionSnapshot)
    def api_session_replace_worksheet(session_id: str, req: SessionWorksheetRequest) -> SessionSnapshot:
        try:
            return DEFAULT_SESSION_MANAGER.replace_worksheet(
                session_id,
                req.worksheet,
                evaluate=req.evaluate,
                expected_version=req.expected_version,
                source="rest",
            )
        except SessionVersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/regions", response_model=SessionSnapshot)
    def api_session_upsert_region(session_id: str, req: SessionRegionUpsertRequest) -> SessionSnapshot:
        try:
            return DEFAULT_SESSION_MANAGER.upsert_region(
                session_id,
                req.region,
                evaluate=req.evaluate,
                expected_version=req.expected_version,
                source="rest",
            )
        except SessionVersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.patch("/api/sessions/{session_id}/regions/{region_id}", response_model=SessionSnapshot)
    def api_session_patch_region(session_id: str, region_id: str, req: SessionRegionPatchRequest) -> SessionSnapshot:
        try:
            return DEFAULT_SESSION_MANAGER.patch_region(
                session_id,
                region_id,
                req.patch,
                evaluate=req.evaluate,
                expected_version=req.expected_version,
                source="rest",
            )
        except SessionVersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/sessions/{session_id}/regions/{region_id}", response_model=SessionSnapshot)
    def api_session_delete_region(
        session_id: str,
        region_id: str,
        evaluate: bool = True,
        expected_version: int | None = None,
    ) -> SessionSnapshot:
        try:
            return DEFAULT_SESSION_MANAGER.delete_region(
                session_id,
                region_id,
                evaluate=evaluate,
                expected_version=expected_version,
                source="rest",
            )
        except SessionVersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/controls/trigger", response_model=Worksheet)
    def api_controls_trigger(req: ControlTriggerRequest) -> Worksheet:
        import copy as _copy
        from openmath.engine.controls import ControlSandboxError, trigger_control

        ws_next = _copy.deepcopy(req.worksheet)
        target = next((r for r in ws_next.regions if r.id == req.region_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail=f"Control region '{req.region_id}' not found.")
        try:
            trigger_control(target, action=req.action, value=req.value)
            return evaluate_worksheet(ws_next)
        except ControlSandboxError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/controls/{region_id}/trigger", response_model=SessionSnapshot)
    def api_session_trigger_control(
        session_id: str,
        region_id: str,
        req: SessionControlTriggerRequest,
    ) -> SessionSnapshot:
        from openmath.engine.controls import ControlSandboxError

        try:
            return DEFAULT_SESSION_MANAGER.trigger_control(
                session_id,
                region_id,
                action=req.action,
                value=req.value,
                expected_version=req.expected_version,
                source="rest",
            )
        except SessionVersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ControlSandboxError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/evaluate", response_model=SessionSnapshot)
    def api_session_evaluate(session_id: str, req: SessionEvaluateRequest | None = None) -> SessionSnapshot:
        try:
            inputs = req.inputs if req is not None else None
            exp_ver = req.expected_version if req is not None else None
            return DEFAULT_SESSION_MANAGER.evaluate_session(
                session_id, inputs=inputs, expected_version=exp_ver, source="rest"
            )
        except SessionVersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/undo", response_model=SessionSnapshot)
    def api_session_undo(session_id: str, expected_version: int | None = None) -> SessionSnapshot:
        try:
            return DEFAULT_SESSION_MANAGER.undo(session_id, expected_version=expected_version)
        except SessionVersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/sessions/{session_id}/redo", response_model=SessionSnapshot)
    def api_session_redo(session_id: str, expected_version: int | None = None) -> SessionSnapshot:
        try:
            return DEFAULT_SESSION_MANAGER.redo(session_id, expected_version=expected_version)
        except SessionVersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/sessions/{session_id}/events")
    async def api_session_sse(session_id: str, once: bool = False) -> StreamingResponse:
        loop = asyncio.get_running_loop()
        try:
            snap, sub = DEFAULT_SESSION_MANAGER.subscribe(session_id, loop=loop)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        async def _event_stream():
            try:
                init_ev = {
                    "type": "snapshot",
                    "session_id": snap.session_id,
                    "version": snap.version,
                    "stale": snap.stale,
                    "updated_at": snap.updated_at,
                    "worksheet": snap.worksheet.model_dump(mode="json"),
                }
                yield f"event: snapshot\ndata: {json.dumps(init_ev, ensure_ascii=False)}\n\n"
                if once:
                    return
                while True:
                    try:
                        ev = await asyncio.wait_for(sub.queue.get(), timeout=15.0)
                        ev_type = str(ev.get("type") or "update")
                        yield f"event: {ev_type}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                        if ev_type == "session_deleted":
                            break
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                DEFAULT_SESSION_MANAGER.unsubscribe(session_id, sub)

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.websocket("/api/sessions/{session_id}/ws")
    async def api_session_ws(websocket: WebSocket, session_id: str) -> None:
        auth_err = _check_request_auth(f"/api/sessions/{session_id}/ws", websocket.headers, websocket.query_params)
        if auth_err is not None:
            await websocket.close(code=4401, reason="Unauthorized")
            return
        loop = asyncio.get_running_loop()
        try:
            snap, sub = DEFAULT_SESSION_MANAGER.subscribe(session_id, loop=loop)
        except KeyError:
            await websocket.close(code=4404, reason="Session not found")
            return

        await websocket.accept()
        await websocket.send_json(
            {
                "type": "snapshot",
                "session_id": snap.session_id,
                "version": snap.version,
                "stale": snap.stale,
                "updated_at": snap.updated_at,
                "worksheet": snap.worksheet.model_dump(mode="json"),
            }
        )

        async def _pump_outbound() -> None:
            while True:
                ev = await sub.queue.get()
                await websocket.send_json(ev)
                if ev.get("type") == "session_deleted":
                    await websocket.close(code=1000)
                    break

        pump_task = asyncio.create_task(_pump_outbound())
        try:
            while True:
                msg = await websocket.receive_json()
                action = str(msg.get("action") or "").strip().lower()
                exp_v = msg.get("expected_version")
                exp_ver_int = int(exp_v) if isinstance(exp_v, int) else None
                try:
                    ws_iso = _worker_isolation_enabled()
                    ws_hook = _isolated_eval_runner if ws_iso else None
                    ws_sym_hook = _isolated_symbolic_runner if ws_iso else None
                    with excel_sandbox_context(_effective_sandbox_root()), isolated_eval_hook_context(ws_hook, ws_sym_hook):
                        if action == "ping":
                            await websocket.send_json({"type": "pong", "session_id": session_id})
                        elif action == "sync":
                            cur = DEFAULT_SESSION_MANAGER.get_session(session_id)
                            await websocket.send_json(
                                {
                                    "type": "snapshot",
                                    "session_id": cur.session_id,
                                    "version": cur.version,
                                    "stale": cur.stale,
                                    "updated_at": cur.updated_at,
                                    "worksheet": cur.worksheet.model_dump(mode="json"),
                                }
                            )
                        elif action == "replace_worksheet" and msg.get("worksheet"):
                            ws_obj = Worksheet.model_validate(msg["worksheet"])
                            DEFAULT_SESSION_MANAGER.replace_worksheet(
                                session_id,
                                ws_obj,
                                evaluate=bool(msg.get("evaluate", True)),
                                expected_version=exp_ver_int,
                                source="ws",
                            )
                        elif action == "upsert_region" and msg.get("region"):
                            reg_obj = Region.model_validate(msg["region"])
                            DEFAULT_SESSION_MANAGER.upsert_region(
                                session_id,
                                reg_obj,
                                evaluate=bool(msg.get("evaluate", True)),
                                expected_version=exp_ver_int,
                                source="ws",
                            )
                        elif action == "delete_region" and msg.get("region_id"):
                            DEFAULT_SESSION_MANAGER.delete_region(
                                session_id,
                                str(msg["region_id"]),
                                evaluate=bool(msg.get("evaluate", True)),
                                expected_version=exp_ver_int,
                                source="ws",
                            )
                        elif action == "evaluate":
                            DEFAULT_SESSION_MANAGER.evaluate_session(
                                session_id,
                                inputs=msg.get("inputs"),
                                expected_version=exp_ver_int,
                                source="ws",
                            )
                        elif action == "trigger_control" and msg.get("region_id"):
                            DEFAULT_SESSION_MANAGER.trigger_control(
                                session_id,
                                str(msg["region_id"]),
                                action=str(msg.get("control_action") or "change"),
                                value=msg.get("value"),
                                expected_version=exp_ver_int,
                                source="ws",
                            )
                except SessionVersionConflictError as exc:
                    await websocket.send_json(
                        {
                            "type": "conflict",
                            "session_id": session_id,
                            "expected_version": exc.expected_version,
                            "current_version": exc.current_version,
                            "detail": str(exc),
                        }
                    )
        except (WebSocketDisconnect, Exception):
            pass
        finally:
            pump_task.cancel()
            DEFAULT_SESSION_MANAGER.unsubscribe(session_id, sub)

    app.include_router(cad_router)

    # --- Open Sandboxed UserEFI (C / Rust / WebAssembly) REST API ---

    @app.get("/api/efi/functions")
    def api_efi_list():
        from openmath.engine.user_efi import DEFAULT_EFI_REGISTRY

        return {"ok": True, "functions": DEFAULT_EFI_REGISTRY.list_functions()}

    @app.post("/api/efi/register")
    def api_efi_register(req: EfiRegisterRequest):
        from openmath.engine.user_efi import DEFAULT_EFI_REGISTRY, WasmSandboxError

        try:
            spec = DEFAULT_EFI_REGISTRY.register_wasm_base64(
                req.name,
                req.wasm_base64,
                export_name=req.export_name,
                runtime=req.runtime,
                param_units=req.param_units,
                return_unit=req.return_unit,
                description=req.description,
                max_fuel=req.max_fuel,
            )
            return {"ok": True, "function": spec.to_dict()}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, WasmSandboxError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/efi/call")
    def api_efi_call(req: EfiCallRequest):
        import pint as _pint

        from openmath.engine.user_efi import DEFAULT_EFI_REGISTRY, WasmSandboxError

        try:
            res = DEFAULT_EFI_REGISTRY.call(req.name, *req.args)
            if isinstance(res, _pint.Quantity):
                return {"ok": True, "name": req.name, "value": float(res.magnitude), "unit": str(res.units)}
            return {"ok": True, "name": req.name, "value": res, "unit": ""}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (ValueError, TypeError, WasmSandboxError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/efi/functions/{name}")
    def api_efi_unregister(name: str):
        from openmath.engine.user_efi import DEFAULT_EFI_REGISTRY

        removed = DEFAULT_EFI_REGISTRY.unregister(name)
        if not removed:
            raise HTTPException(status_code=404, detail=f"UserEFI function '{name}' not found")
        return {"ok": True, "name": name, "removed": True}

    @app.post("/api/symbolic")
    async def api_symbolic_eval(req: SymbolicEvalRequest):
        from openmath.service import symbolic_eval_service

        try:
            return await asyncio.to_thread(
                symbolic_eval_service,
                req.expression,
                modifiers=req.modifiers,
                variables=req.variables,
                precision=req.precision,
            )
        except (WorkerTimeoutError, WorkerCrashError):
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/mcp")
    async def mcp_streamable_http(request: Request):
        body = await request.json()
        if isinstance(body, list):
            responses = []
            for item in body:
                r = await asyncio.to_thread(handle_jsonrpc_message, item)
                if r is not None:
                    responses.append(r)
            return JSONResponse(content=responses, status_code=200 if responses else 202)
        resp = await asyncio.to_thread(handle_jsonrpc_message, body)
        if resp is None:
            return Response(status_code=202)
        return JSONResponse(content=resp)

    # Serve built Vite frontend if present
    if WEB_DIST_DIR.exists() and (WEB_DIST_DIR / "index.html").exists():
        assets_dir = WEB_DIST_DIR / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            norm_rel = full_path.replace("\\", "/").lstrip("/")
            if norm_rel and ".." not in pathlib.PurePosixPath(norm_rel).parts:
                web_root = WEB_DIST_DIR.resolve()
                candidate = (web_root / norm_rel).resolve()
                if candidate.is_relative_to(web_root) and candidate.is_file():
                    return FileResponse(str(candidate))
            return FileResponse(str(WEB_DIST_DIR / "index.html"))

    return app


app = create_app()

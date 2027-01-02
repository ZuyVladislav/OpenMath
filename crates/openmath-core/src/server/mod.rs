//! Layer 3b: Native Rust Axum HTTP + WebSocket + JSON-RPC 2.0 MCP server (0% Python).
//!
//! Supports `OPENMATH_PROFILE=server` hardening:
//! - Constant-time Bearer / `X-OpenMath-Token` authentication (`401` / `503`)
//! - O(1) bounded LRU sliding-window rate limiter (`429 Too Many Requests`)
//! - Strict request body size limit (`413 Payload Too Large`)
//! - Optional static Web UI serving (`--web-dir`)

use std::collections::{HashMap, VecDeque};
use std::net::SocketAddr;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use axum::body::{Body, to_bytes};
use axum::extract::ws::{Message, WebSocket, WebSocketUpgrade};
use axum::extract::{ConnectInfo, State};
use axum::http::{HeaderMap, HeaderValue, Request, StatusCode, header};
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use base64::{Engine as _, engine::general_purpose::STANDARD as B64};
use serde::{Deserialize, Serialize};
use serde_json::{Value as JsonValue, json};
use subtle::ConstantTimeEq;
use tower_http::cors::{Any, CorsLayer};
use tower_http::services::ServeDir;

use crate::engine::{
    DesignChecksReport, IncrementalSession, evaluate_worksheet, extract_design_checks,
};
use crate::export::{export_gost_docx_bytes, export_gost_pdf_bytes};
use crate::mcdx::{
    DEFAULT_KDF_ITERATIONS, McdxLimits, lock_worksheet_area, read_mcdx_with_report,
    unlock_worksheet_area,
};
use crate::model::WorksheetDoc;

pub mod bench;

/// Runtime security & serving configuration for `openmath-server`.
#[derive(Clone, Debug)]
pub struct ServerConfig {
    pub profile: String,
    pub api_token: Option<String>,
    pub allow_anonymous: bool,
    pub max_body_bytes: usize,
    pub rate_limit_per_min: usize,
    pub max_rate_buckets: usize,
    pub web_dir: Option<PathBuf>,
}

impl Default for ServerConfig {
    fn default() -> Self {
        let profile = std::env::var("OPENMATH_PROFILE")
            .unwrap_or_else(|_| "desktop".to_owned())
            .trim()
            .to_ascii_lowercase();
        let api_token = std::env::var("OPENMATH_API_TOKEN")
            .ok()
            .map(|s| s.trim().to_owned())
            .filter(|s| !s.is_empty());
        let allow_anonymous = matches!(
            std::env::var("OPENMATH_ALLOW_ANONYMOUS")
                .unwrap_or_default()
                .trim()
                .to_ascii_lowercase()
                .as_str(),
            "1" | "true" | "yes"
        );
        let max_body_bytes = std::env::var("OPENMATH_MAX_BODY_BYTES")
            .ok()
            .and_then(|s| s.parse().ok())
            .unwrap_or(16 * 1024 * 1024);
        let default_rl = if profile == "server" { 120 } else { 0 };
        let rate_limit_per_min = std::env::var("OPENMATH_RATE_LIMIT_PER_MIN")
            .ok()
            .and_then(|s| s.parse().ok())
            .unwrap_or(default_rl);

        Self {
            profile,
            api_token,
            allow_anonymous,
            max_body_bytes,
            rate_limit_per_min,
            max_rate_buckets: 4_096,
            web_dir: None,
        }
    }
}

/// Bounded O(1) amortized LRU sliding-window rate limiter.
struct LruRateLimiter {
    window: Duration,
    max_buckets: usize,
    entries: HashMap<String, (u64, VecDeque<Instant>)>,
    order: VecDeque<(u64, String)>,
    seq: u64,
}

impl LruRateLimiter {
    fn new(window_secs: u64, max_buckets: usize) -> Self {
        Self {
            window: Duration::from_secs(window_secs.max(1)),
            max_buckets: max_buckets.max(16),
            entries: HashMap::new(),
            order: VecDeque::new(),
            seq: 0,
        }
    }

    fn check(&mut self, key: &str, limit: usize) -> (bool, u64) {
        if limit == 0 {
            return (true, 0);
        }
        let now = Instant::now();
        self.seq = self.seq.wrapping_add(1);
        let cur_seq = self.seq;

        // Evict oldest buckets when over capacity (amortized O(1))
        while self.entries.len() >= self.max_buckets && !self.entries.contains_key(key) {
            if let Some((ev_seq, ev_key)) = self.order.pop_front() {
                let stale = self
                    .entries
                    .get(&ev_key)
                    .is_some_and(|(s, _)| *s == ev_seq);
                if stale {
                    self.entries.remove(&ev_key);
                }
            } else {
                break;
            }
        }

        let entry = self
            .entries
            .entry(key.to_owned())
            .or_insert_with(|| (cur_seq, VecDeque::new()));
        entry.0 = cur_seq;
        while let Some(&front) = entry.1.front() {
            if now.duration_since(front) >= self.window {
                entry.1.pop_front();
            } else {
                break;
            }
        }
        if entry.1.len() >= limit {
            let retry = entry
                .1
                .front()
                .map(|&f| self.window.saturating_sub(now.duration_since(f)).as_secs().max(1))
                .unwrap_or(1);
            return (false, retry);
        }
        entry.1.push_back(now);
        self.order.push_back((cur_seq, key.to_owned()));
        // Bound stale order queue growth
        if self.order.len() > self.max_buckets * 4 {
            let entries = &self.entries;
            self.order
                .retain(|(s, k)| entries.get(k).is_some_and(|(cs, _)| cs == s));
        }
        (true, 0)
    }
}

#[derive(Clone)]
pub struct AppState {
    pub config: ServerConfig,
    limiter: Arc<Mutex<LruRateLimiter>>,
}

impl AppState {
    pub fn new(config: ServerConfig) -> Self {
        let cap = config.max_rate_buckets;
        Self {
            config,
            limiter: Arc::new(Mutex::new(LruRateLimiter::new(60, cap))),
        }
    }
}

fn is_protected_path(path: &str) -> bool {
    if path == "/api/health" {
        return false;
    }
    path == "/api"
        || path.starts_with("/api/")
        || path == "/mcp"
        || path.starts_with("/mcp/")
        || path.starts_with("/ws/")
}

fn extract_token(headers: &HeaderMap) -> Option<String> {
    if let Some(auth) = headers.get(header::AUTHORIZATION).and_then(|v| v.to_str().ok())
        && auth.len() > 7
        && auth.is_char_boundary(7)
        && auth[..7].eq_ignore_ascii_case("bearer ")
    {
        let t = auth[7..].trim();
        if !t.is_empty() {
            return Some(t.to_owned());
        }
    }
    if let Some(x) = headers.get("x-openmath-token").and_then(|v| v.to_str().ok()) {
        let t = x.trim();
        if !t.is_empty() {
            return Some(t.to_owned());
        }
    }
    None
}

fn constant_time_eq(a: &str, b: &str) -> bool {
    a.len() == b.len() && bool::from(a.as_bytes().ct_eq(b.as_bytes()))
}

async fn security_middleware(
    State(state): State<AppState>,
    req: Request<Body>,
    next: Next,
) -> Response {
    let path = req.uri().path().to_owned();

    // 1. Body size check via Content-Length header
    if let Some(cl) = req
        .headers()
        .get(header::CONTENT_LENGTH)
        .and_then(|v| v.to_str().ok())
        .and_then(|s| s.trim().parse::<usize>().ok())
        && cl > state.config.max_body_bytes
    {
        return (
            StatusCode::PAYLOAD_TOO_LARGE,
            Json(json!({
                "detail": format!("Payload exceeds limit of {} bytes", state.config.max_body_bytes)
            })),
        )
            .into_response();
    }

    // 2. Auth enforcement on protected endpoints
    if is_protected_path(&path) {
        if let Some(expected) = &state.config.api_token {
            let provided = extract_token(req.headers());
            let valid = provided
                .as_deref()
                .is_some_and(|p| constant_time_eq(p, expected));
            if !valid {
                return (
                    StatusCode::UNAUTHORIZED,
                    Json(json!({ "detail": "Unauthorized: valid Bearer token required" })),
                )
                    .into_response();
            }
        } else if state.config.profile == "server" && !state.config.allow_anonymous {
            return (
                StatusCode::SERVICE_UNAVAILABLE,
                Json(json!({
                    "detail": "OPENMATH_PROFILE=server requires OPENMATH_API_TOKEN (or OPENMATH_ALLOW_ANONYMOUS=1)"
                })),
            )
                .into_response();
        }
    }

    // 3. Sliding-window O(1) LRU rate limiter
    if is_protected_path(&path) && state.config.rate_limit_per_min > 0 {
        let bucket_key = extract_token(req.headers())
            .map(|t| format!("tok:{}", t.len()))
            .or_else(|| {
                req.extensions()
                    .get::<ConnectInfo<SocketAddr>>()
                    .map(|ci| format!("ip:{}", ci.0.ip()))
            })
            .unwrap_or_else(|| "client:local".to_owned());
        let (allowed, retry_after) = match state.limiter.lock() {
            Ok(mut lim) => lim.check(&bucket_key, state.config.rate_limit_per_min),
            Err(_) => (true, 0),
        };
        if !allowed {
            let mut resp = (
                StatusCode::TOO_MANY_REQUESTS,
                Json(json!({
                    "detail": "Rate limit exceeded",
                    "retry_after_sec": retry_after
                })),
            )
                .into_response();
            if let Ok(hv) = HeaderValue::from_str(&retry_after.to_string()) {
                resp.headers_mut().insert(header::RETRY_AFTER, hv);
            }
            return resp;
        }
    }

    // 4. Enforce streaming body byte limit (protects against chunked transfer without Content-Length)
    let (parts, body) = req.into_parts();
    let max_b = state.config.max_body_bytes;
    let bytes = match to_bytes(body, max_b).await {
        Ok(b) => b,
        Err(_) => {
            return (
                StatusCode::PAYLOAD_TOO_LARGE,
                Json(json!({
                    "detail": format!("Payload exceeds limit of {max_b} bytes")
                })),
            )
                .into_response();
        }
    };
    let req = Request::from_parts(parts, Body::from(bytes));
    next.run(req).await
}

/// Build the complete Axum `Router` (usable both in production binary and integration tests).
pub fn build_router(config: ServerConfig) -> Router {
    let web_dir = config.web_dir.clone();
    let state = AppState::new(config);

    let mut router = Router::new()
        .route("/api/health", get(handle_health))
        .route("/api/evaluate", post(handle_evaluate))
        .route("/api/checks", post(handle_checks))
        .route("/api/mcdx/evaluate", post(handle_mcdx_evaluate))
        .route("/api/export/pdf", post(handle_export_pdf))
        .route("/api/export/docx", post(handle_export_docx))
        .route("/api/area/lock", post(handle_area_lock))
        .route("/api/area/unlock", post(handle_area_unlock))
        .route("/mcp", post(handle_mcp))
        .route("/ws/session", get(handle_ws_session))
        .layer(middleware::from_fn_with_state(
            state.clone(),
            security_middleware,
        ))
        .layer(CorsLayer::new().allow_origin(Any).allow_methods(Any).allow_headers(Any))
        .with_state(state);

    if let Some(dir) = web_dir
        && dir.is_dir()
    {
        router = router.fallback_service(ServeDir::new(dir));
    }
    router
}

async fn handle_health(State(state): State<AppState>) -> Json<JsonValue> {
    Json(json!({
        "status": "ok",
        "engine": "openmath-core-rust",
        "python_required": false,
        "version": env!("CARGO_PKG_VERSION"),
        "profile": state.config.profile,
        "unsafe_code": "forbidden",
        "active_rust_kernels": [
            "openmath-core",
            "openmath-excel",
            "openmath-fem",
            "iapws-if97",
            "gost-2104-pdf",
            "gost-omml-docx",
            "aes-256-gcm-protect-area"
        ]
    }))
}

#[derive(Serialize)]
struct EvaluateResponse {
    #[serde(flatten)]
    worksheet: WorksheetDoc,
    design_checks: DesignChecksReport,
}

async fn handle_evaluate(Json(doc): Json<WorksheetDoc>) -> Json<EvaluateResponse> {
    let evaluated = evaluate_worksheet(&doc);
    let checks = extract_design_checks(&evaluated);
    Json(EvaluateResponse {
        worksheet: evaluated,
        design_checks: checks,
    })
}

async fn handle_checks(Json(doc): Json<WorksheetDoc>) -> Json<DesignChecksReport> {
    let evaluated = evaluate_worksheet(&doc);
    Json(extract_design_checks(&evaluated))
}

async fn handle_mcdx_evaluate(body: axum::body::Bytes) -> Response {
    match read_mcdx_with_report(&body, McdxLimits::default()) {
        Ok((doc, mcdx_report)) => {
            let evaluated = evaluate_worksheet(&doc);
            let checks = extract_design_checks(&evaluated);
            (
                StatusCode::OK,
                Json(json!({
                    "ok": true,
                    "worksheet": evaluated,
                    "design_checks": checks,
                    "mcdx_report": mcdx_report
                })),
            )
                .into_response()
        }
        Err(err) => (
            StatusCode::BAD_REQUEST,
            Json(json!({ "ok": false, "error": err.to_string() })),
        )
            .into_response(),
    }
}

async fn handle_export_pdf(Json(doc): Json<WorksheetDoc>) -> Response {
    let evaluated = evaluate_worksheet(&doc);
    let pdf_bytes = export_gost_pdf_bytes(&evaluated);
    (
        StatusCode::OK,
        [
            (header::CONTENT_TYPE, "application/pdf"),
            (
                header::CONTENT_DISPOSITION,
                "attachment; filename=\"openmath_gost.pdf\"",
            ),
        ],
        pdf_bytes,
    )
        .into_response()
}

async fn handle_export_docx(Json(doc): Json<WorksheetDoc>) -> Response {
    let evaluated = evaluate_worksheet(&doc);
    match export_gost_docx_bytes(&evaluated) {
        Ok(bytes) => (
            StatusCode::OK,
            [
                (
                    header::CONTENT_TYPE,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
                (
                    header::CONTENT_DISPOSITION,
                    "attachment; filename=\"openmath_gost.docx\"",
                ),
            ],
            bytes,
        )
            .into_response(),
        Err(err) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "error": err })),
        )
            .into_response(),
    }
}

#[derive(Deserialize)]
struct AreaCryptoReq {
    worksheet: WorksheetDoc,
    area_id: String,
    password: String,
    #[serde(default = "default_true")]
    hide_on_export: bool,
}

fn default_true() -> bool {
    true
}

async fn handle_area_lock(Json(req): Json<AreaCryptoReq>) -> Response {
    match lock_worksheet_area(
        &req.worksheet,
        &req.area_id,
        &req.password,
        req.hide_on_export,
        DEFAULT_KDF_ITERATIONS,
    ) {
        Ok(ws) => (StatusCode::OK, Json(ws)).into_response(),
        Err(e) => (
            StatusCode::BAD_REQUEST,
            Json(json!({ "detail": e.to_string() })),
        )
            .into_response(),
    }
}

async fn handle_area_unlock(Json(req): Json<AreaCryptoReq>) -> Response {
    match unlock_worksheet_area(&req.worksheet, &req.area_id, &req.password) {
        Ok(ws) => (StatusCode::OK, Json(ws)).into_response(),
        Err(e) => (
            StatusCode::BAD_REQUEST,
            Json(json!({ "detail": e.to_string() })),
        )
            .into_response(),
    }
}

/// JSON-RPC 2.0 MCP endpoint (`initialize`, `tools/list`, `tools/call`).
async fn handle_mcp(Json(req): Json<JsonValue>) -> Json<JsonValue> {
    let id = req.get("id").cloned().unwrap_or(JsonValue::Null);
    let method = req.get("method").and_then(|v| v.as_str()).unwrap_or("");
    let params = req.get("params").cloned().unwrap_or_else(|| json!({}));

    match method {
        "initialize" => Json(json!({
            "jsonrpc": "2.0",
            "id": id,
            "result": {
                "protocolVersion": "2025-03-26",
                "serverInfo": {
                    "name": "openmath-core-rust",
                    "version": env!("CARGO_PKG_VERSION")
                },
                "capabilities": { "tools": {} }
            }
        })),
        "tools/list" => Json(json!({
            "jsonrpc": "2.0",
            "id": id,
            "result": {
                "tools": [
                    {
                        "name": "math_evaluate",
                        "description": "Evaluate an OpenMath worksheet JSON in Pure Rust with physical units, Solve Blocks, Excel, FEM, and IF97.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "worksheet": { "type": "object" }
                            },
                            "required": ["worksheet"]
                        }
                    },
                    {
                        "name": "math_check",
                        "description": "Run fail-closed engineering Design Checks audit on an OpenMath worksheet.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "worksheet": { "type": "object" }
                            },
                            "required": ["worksheet"]
                        }
                    },
                    {
                        "name": "math_mcdx_eval",
                        "description": "Parse and evaluate a base64-encoded PTC Mathcad Prime (.mcdx) archive in Pure Rust.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "mcdx_base64": { "type": "string" }
                            },
                            "required": ["mcdx_base64"]
                        }
                    }
                ]
            }
        })),
        "tools/call" => {
            let tool_name = params.get("name").and_then(|v| v.as_str()).unwrap_or("");
            let args = params.get("arguments").cloned().unwrap_or_else(|| json!({}));
            match dispatch_mcp_tool(tool_name, &args) {
                Ok(payload) => Json(json!({
                    "jsonrpc": "2.0",
                    "id": id,
                    "result": {
                        "content": [{
                            "type": "text",
                            "text": payload.to_string()
                        }],
                        "structuredContent": payload
                    }
                })),
                Err(msg) => Json(json!({
                    "jsonrpc": "2.0",
                    "id": id,
                    "error": { "code": -32602, "message": msg }
                })),
            }
        }
        other => Json(json!({
            "jsonrpc": "2.0",
            "id": id,
            "error": { "code": -32601, "message": format!("Method not found: {other}") }
        })),
    }
}

fn dispatch_mcp_tool(name: &str, args: &JsonValue) -> Result<JsonValue, String> {
    match name {
        "math_evaluate" => {
            let ws_val = args
                .get("worksheet")
                .ok_or_else(|| "Missing 'worksheet' argument".to_owned())?;
            let doc: WorksheetDoc =
                serde_json::from_value(ws_val.clone()).map_err(|e| e.to_string())?;
            let evaluated = evaluate_worksheet(&doc);
            let checks = extract_design_checks(&evaluated);
            Ok(json!({ "worksheet": evaluated, "design_checks": checks }))
        }
        "math_check" => {
            let ws_val = args
                .get("worksheet")
                .ok_or_else(|| "Missing 'worksheet' argument".to_owned())?;
            let doc: WorksheetDoc =
                serde_json::from_value(ws_val.clone()).map_err(|e| e.to_string())?;
            let evaluated = evaluate_worksheet(&doc);
            let checks = extract_design_checks(&evaluated);
            Ok(serde_json::to_value(checks).map_err(|e| e.to_string())?)
        }
        "math_mcdx_eval" => {
            let b64 = args
                .get("mcdx_base64")
                .and_then(|v| v.as_str())
                .ok_or_else(|| "Missing 'mcdx_base64' string argument".to_owned())?;
            let raw = B64.decode(b64.trim()).map_err(|e| e.to_string())?;
            let (doc, mcdx_report) =
                read_mcdx_with_report(&raw, McdxLimits::default()).map_err(|e| e.to_string())?;
            let evaluated = evaluate_worksheet(&doc);
            let checks = extract_design_checks(&evaluated);
            Ok(json!({
                "worksheet": evaluated,
                "design_checks": checks,
                "mcdx_report": mcdx_report
            }))
        }
        other => Err(format!("Unknown MCP tool '{other}'")),
    }
}

async fn handle_ws_session(ws: WebSocketUpgrade) -> Response {
    ws.on_upgrade(run_ws_session)
}

async fn run_ws_session(mut socket: WebSocket) {
    let mut session: Option<IncrementalSession> = None;
    while let Some(Ok(msg)) = socket.recv().await {
        let Message::Text(text) = msg else {
            continue;
        };
        let reply = match serde_json::from_str::<JsonValue>(&text) {
            Ok(cmd) => {
                let op = cmd.get("op").and_then(|v| v.as_str()).unwrap_or("");
                match op {
                    "load" => match serde_json::from_value::<WorksheetDoc>(
                        cmd.get("worksheet").cloned().unwrap_or(JsonValue::Null),
                    ) {
                        Ok(doc) => {
                            let s = IncrementalSession::new(doc);
                            let out = json!({
                                "ok": true,
                                "worksheet": s.doc(),
                                "design_checks": extract_design_checks(s.doc())
                            });
                            session = Some(s);
                            out
                        }
                        Err(e) => json!({ "ok": false, "error": e.to_string() }),
                    },
                    "update" => {
                        if let Some(s) = session.as_mut() {
                            let rid = cmd.get("region_id").and_then(|v| v.as_str()).unwrap_or("");
                            let expr = cmd.get("expression").and_then(|v| v.as_str()).unwrap_or("");
                            match s.update_region_expression(rid, expr) {
                                Ok(stats) => json!({
                                    "ok": true,
                                    "stats": stats,
                                    "worksheet": s.doc(),
                                    "design_checks": extract_design_checks(s.doc())
                                }),
                                Err(e) => json!({ "ok": false, "error": e }),
                            }
                        } else {
                            json!({ "ok": false, "error": "Session not initialized; send op='load' first" })
                        }
                    }
                    _ => json!({ "ok": false, "error": format!("Unsupported ws op '{op}'") }),
                }
            }
            Err(e) => json!({ "ok": false, "error": e.to_string() }),
        };
        if socket.send(Message::Text(reply.to_string().into())).await.is_err() {
            break;
        }
    }
}

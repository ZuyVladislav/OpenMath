#![cfg(feature = "server")]
#![forbid(unsafe_code)]

use std::net::SocketAddr;

use base64::{Engine as _, engine::general_purpose::STANDARD as B64};
use openmath_core::mcdx::write_mcdx_bytes;
use openmath_core::model::{Region, WorksheetDoc};
use openmath_core::server::{ServerConfig, build_router};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};

async fn spawn_server(cfg: ServerConfig) -> SocketAddr {
    let router = build_router(cfg);
    let listener = TcpListener::bind("127.0.0.1:0").await.expect("bind");
    let addr = listener.local_addr().expect("addr");
    tokio::spawn(async move {
        let _ = axum::serve(
            listener,
            router.into_make_service_with_connect_info::<SocketAddr>(),
        )
        .await;
    });
    addr
}

async fn http_request(
    addr: SocketAddr,
    method: &str,
    path: &str,
    headers: &[(&str, &str)],
    body: &[u8],
) -> (u16, Vec<u8>) {
    let mut stream = TcpStream::connect(addr).await.expect("connect");
    let mut req = format!(
        "{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\nContent-Length: {}\r\n",
        body.len()
    );
    for (k, v) in headers {
        req.push_str(&format!("{k}: {v}\r\n"));
    }
    req.push_str("\r\n");
    stream.write_all(req.as_bytes()).await.expect("write hdr");
    if !body.is_empty() {
        stream.write_all(body).await.expect("write body");
    }
    let mut buf = Vec::new();
    stream.read_to_end(&mut buf).await.expect("read resp");

    let split = buf
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .expect("http header separator");
    let head = String::from_utf8_lossy(&buf[..split]);
    let status: u16 = head
        .lines()
        .next()
        .unwrap_or("")
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    (status, buf[split + 4..].to_vec())
}

fn sample_doc() -> WorksheetDoc {
    WorksheetDoc {
        title: "HTTP Smoke Sheet".to_owned(),
        regions: vec![
            Region {
                id: "r1".to_owned(),
                kind: "math".to_owned(),
                y: 10.0,
                expression: "F := 12 kN".to_owned(),
                operator: "define".to_owned(),
                ..Default::default()
            },
            Region {
                id: "r2".to_owned(),
                kind: "math".to_owned(),
                y: 25.0,
                expression: "A := 100 mm^2".to_owned(),
                operator: "define".to_owned(),
                ..Default::default()
            },
            Region {
                id: "r3".to_owned(),
                kind: "math".to_owned(),
                y: 40.0,
                expression: "sigma := F / A".to_owned(),
                operator: "define_eval".to_owned(),
                result_unit: "MPa".to_owned(),
                ..Default::default()
            },
            Region {
                id: "r4".to_owned(),
                kind: "math".to_owned(),
                y: 55.0,
                expression: "util_stress := sigma / (240 MPa)".to_owned(),
                operator: "define_eval".to_owned(),
                ..Default::default()
            },
        ],
        ..Default::default()
    }
}

#[tokio::test]
async fn test_http_endpoints_mcp_and_gost_exports() {
    let cfg = ServerConfig {
        profile: "desktop".to_owned(),
        api_token: None,
        allow_anonymous: true,
        max_body_bytes: 2 * 1024 * 1024,
        rate_limit_per_min: 0,
        max_rate_buckets: 128,
        web_dir: None,
    };
    let addr = spawn_server(cfg).await;

    // 1. GET /api/health
    let (st, body) = http_request(addr, "GET", "/api/health", &[], &[]).await;
    assert_eq!(st, 200);
    let health: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(health["engine"], "openmath-core-rust");
    assert_eq!(health["python_required"], false);

    // 2. POST /api/evaluate
    let doc = sample_doc();
    let doc_bytes = serde_json::to_vec(&doc).unwrap();
    let (st, body) = http_request(
        addr,
        "POST",
        "/api/evaluate",
        &[("Content-Type", "application/json")],
        &doc_bytes,
    )
    .await;
    assert_eq!(st, 200);
    let eval_json: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert!((eval_json["regions"][2]["result"]["value"].as_f64().unwrap() - 120.0).abs() < 1e-6);
    assert_eq!(eval_json["design_checks"]["ok"], true);
    assert_eq!(eval_json["design_checks"]["passed"], 1);

    // 3. POST /api/mcdx/evaluate (raw .mcdx bytes)
    let mcdx = write_mcdx_bytes(&doc).unwrap();
    let (st, body) = http_request(
        addr,
        "POST",
        "/api/mcdx/evaluate",
        &[("Content-Type", "application/octet-stream")],
        &mcdx,
    )
    .await;
    assert_eq!(st, 200);
    let mcdx_resp: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(mcdx_resp["ok"], true);
    assert_eq!(mcdx_resp["design_checks"]["ok"], true);

    // 4. POST /api/export/pdf & /api/export/docx
    let (st, pdf) = http_request(
        addr,
        "POST",
        "/api/export/pdf",
        &[("Content-Type", "application/json")],
        &doc_bytes,
    )
    .await;
    assert_eq!(st, 200);
    assert!(pdf.starts_with(b"%PDF-1.4\n"));

    let (st, docx) = http_request(
        addr,
        "POST",
        "/api/export/docx",
        &[("Content-Type", "application/json")],
        &doc_bytes,
    )
    .await;
    assert_eq!(st, 200);
    assert!(docx.starts_with(b"PK\x03\x04"));

    // 5. POST /mcp (tools/list + tools/call math_mcdx_eval)
    let list_req = serde_json::to_vec(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/list"
    }))
    .unwrap();
    let (st, body) = http_request(
        addr,
        "POST",
        "/mcp",
        &[("Content-Type", "application/json")],
        &list_req,
    )
    .await;
    assert_eq!(st, 200);
    let list_resp: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(list_resp["result"]["tools"].as_array().unwrap().len(), 3);

    let call_req = serde_json::to_vec(&serde_json::json!({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "math_mcdx_eval",
            "arguments": { "mcdx_base64": B64.encode(&mcdx) }
        }
    }))
    .unwrap();
    let (st, body) = http_request(
        addr,
        "POST",
        "/mcp",
        &[("Content-Type", "application/json")],
        &call_req,
    )
    .await;
    assert_eq!(st, 200);
    let call_resp: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(call_resp["result"]["structuredContent"]["design_checks"]["ok"], true);
}

#[tokio::test]
async fn test_server_profile_auth_rate_limit_and_body_cap() {
    let cfg = ServerConfig {
        profile: "server".to_owned(),
        api_token: Some("secret-bearer-token-99".to_owned()),
        allow_anonymous: false,
        max_body_bytes: 256,
        rate_limit_per_min: 2,
        max_rate_buckets: 32,
        web_dir: None,
    };
    let addr = spawn_server(cfg).await;

    // Health stays open without token
    let (st, _) = http_request(addr, "GET", "/api/health", &[], &[]).await;
    assert_eq!(st, 200);

    // Missing token -> 401
    let (st, _) = http_request(
        addr,
        "POST",
        "/api/evaluate",
        &[("Content-Type", "application/json")],
        b"{}",
    )
    .await;
    assert_eq!(st, 401);

    // Oversized body -> 413
    let big = vec![b' '; 512];
    let (st, _) = http_request(
        addr,
        "POST",
        "/api/evaluate",
        &[
            ("Content-Type", "application/json"),
            ("Authorization", "Bearer secret-bearer-token-99"),
        ],
        &big,
    )
    .await;
    assert_eq!(st, 413);

    // Valid token: first 2 succeed, 3rd triggers O(1) LRU rate-limiter 429
    for expected in [200_u16, 200, 429] {
        let (st, _) = http_request(
            addr,
            "POST",
            "/api/evaluate",
            &[
                ("Content-Type", "application/json"),
                ("Authorization", "Bearer secret-bearer-token-99"),
            ],
            b"{}",
        )
        .await;
        assert_eq!(st, expected);
    }
}

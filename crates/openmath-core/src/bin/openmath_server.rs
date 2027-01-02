//! Native standalone binary `openmath-server` (0% Python).
//!
//! Usage:
//! - `openmath-server [--host 127.0.0.1] [--port 8080] [--web-dir path/to/web/dist]`
//! - `openmath-server --eval-mcdx path/to/file.mcdx`
//! - `openmath-server --eval-json path/to/sheet.omath.json`
//! - `openmath-server --info`

#![forbid(unsafe_code)]

use std::net::SocketAddr;
use std::path::PathBuf;
use std::process::ExitCode;

use openmath_core::core_info;
use openmath_core::engine::{evaluate_worksheet, extract_design_checks};
use openmath_core::mcdx::{McdxLimits, read_mcdx_with_report};
use openmath_core::model::WorksheetDoc;
use openmath_core::server::{ServerConfig, build_router};

#[tokio::main]
async fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().collect();
    let mut host = "127.0.0.1".to_owned();
    let mut port: u16 = 8080;
    let mut web_dir: Option<PathBuf> = None;

    let mut i = 1;
    while i < args.len() {
        match args[i].as_str() {
            "--info" => {
                println!(
                    "{}",
                    serde_json::to_string_pretty(&core_info()).unwrap_or_default()
                );
                return ExitCode::SUCCESS;
            }
            "--eval-mcdx" => {
                let Some(path) = args.get(i + 1) else {
                    eprintln!("--eval-mcdx requires a file path");
                    return ExitCode::FAILURE;
                };
                match std::fs::read(path)
                    .map_err(|e| e.to_string())
                    .and_then(|b| {
                        read_mcdx_with_report(&b, McdxLimits::default()).map_err(|e| e.to_string())
                    }) {
                    Ok((doc, report)) => {
                        let eval = evaluate_worksheet(&doc);
                        let checks = extract_design_checks(&eval);
                        let out = serde_json::json!({
                            "ok": true,
                            "mcdx_report": report,
                            "worksheet": eval,
                            "design_checks": checks
                        });
                        println!("{out}");
                        return ExitCode::SUCCESS;
                    }
                    Err(err) => {
                        eprintln!("Error: {err}");
                        return ExitCode::FAILURE;
                    }
                }
            }
            "--eval-json" => {
                let Some(path) = args.get(i + 1) else {
                    eprintln!("--eval-json requires a file path");
                    return ExitCode::FAILURE;
                };
                match std::fs::read_to_string(path)
                    .map_err(|e| e.to_string())
                    .and_then(|s| WorksheetDoc::from_json(&s).map_err(|e| e.to_string()))
                {
                    Ok(doc) => {
                        let eval = evaluate_worksheet(&doc);
                        let checks = extract_design_checks(&eval);
                        let out = serde_json::json!({
                            "ok": true,
                            "worksheet": eval,
                            "design_checks": checks
                        });
                        println!("{out}");
                        return ExitCode::SUCCESS;
                    }
                    Err(err) => {
                        eprintln!("Error: {err}");
                        return ExitCode::FAILURE;
                    }
                }
            }
            "--host" => {
                if let Some(h) = args.get(i + 1) {
                    host = h.clone();
                    i += 1;
                }
            }
            "--port" => {
                if let Some(p) = args.get(i + 1).and_then(|s| s.parse().ok()) {
                    port = p;
                    i += 1;
                }
            }
            "--web-dir" => {
                if let Some(w) = args.get(i + 1) {
                    web_dir = Some(PathBuf::from(w));
                    i += 1;
                }
            }
            _ => {}
        }
        i += 1;
    }

    let cfg = ServerConfig {
        web_dir,
        ..Default::default()
    };
    let router = build_router(cfg);

    let addr: SocketAddr = match format!("{host}:{port}").parse() {
        Ok(a) => a,
        Err(err) => {
            eprintln!("Invalid bind address {host}:{port}: {err}");
            return ExitCode::FAILURE;
        }
    };

    let listener = match tokio::net::TcpListener::bind(addr).await {
        Ok(l) => l,
        Err(err) => {
            eprintln!("Failed to bind {addr}: {err}");
            return ExitCode::FAILURE;
        }
    };
    eprintln!("openmath-server (Pure Rust v{}) listening on http://{addr}", env!("CARGO_PKG_VERSION"));
    if let Err(err) = axum::serve(
        listener,
        router.into_make_service_with_connect_info::<SocketAddr>(),
    )
    .await
    {
        eprintln!("Server error: {err}");
        return ExitCode::FAILURE;
    }
    ExitCode::SUCCESS
}

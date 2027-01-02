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
use openmath_core::server::bench::{run_bench_ex40, run_bench_mcdx};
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
            "bench-mcdx" | "--bench-mcdx" => {
                let Some(dir_str) = args.get(i + 1) else {
                    eprintln!("bench-mcdx requires <dir>");
                    return ExitCode::FAILURE;
                };
                let mut out_path: Option<PathBuf> = None;
                let mut threads: Option<usize> = None;
                let mut k = i + 2;
                while k < args.len() {
                    match args[k].as_str() {
                        "--out" => {
                            if let Some(p) = args.get(k + 1) {
                                out_path = Some(PathBuf::from(p));
                                k += 1;
                            }
                        }
                        "--threads" => {
                            if let Some(t) = args.get(k + 1).and_then(|s| s.parse().ok()) {
                                threads = Some(t);
                                k += 1;
                            }
                        }
                        _ => {}
                    }
                    k += 1;
                }
                let report = run_bench_mcdx(std::path::Path::new(dir_str), threads);
                if let Some(p) = out_path
                    && let Ok(json_s) = serde_json::to_string_pretty(&report)
                {
                    let _ = std::fs::write(&p, json_s);
                }
                println!(
                    "bench-mcdx: files={}/{} (parse_err={}, panics={}) | cached={} det={} stoch_skip={} | ok={} err={} | match@1e-6={}/{} ({:.2}%) | match@1e-4={}/{} ({:.2}%) | elapsed={:.3}s ({}T)",
                    report.files_opened,
                    report.files_total,
                    report.files_parse_err,
                    report.files_panicked,
                    report.formulas_total_cached,
                    report.formulas_det_scalar,
                    report.formulas_stochastic_skipped,
                    report.formulas_actual_ok,
                    report.formulas_actual_err,
                    report.matched_1e6,
                    report.formulas_det_scalar,
                    report.pct_1e6,
                    report.matched_1e4,
                    report.formulas_det_scalar,
                    report.pct_1e4,
                    report.elapsed_sec,
                    report.threads,
                );
                for (idx, r) in report.top_reasons.iter().take(25).enumerate() {
                    let sample = r
                        .samples
                        .first()
                        .map(|s| format!("ex: {} => {} (exp {})", s.expr, s.actual, s.expected))
                        .unwrap_or_default();
                    let sample_short: String = sample.chars().take(120).collect();
                    println!("  {:>2}. [{:>5}] {:<42} | {}", idx + 1, r.count, r.reason, sample_short);
                }
                return ExitCode::SUCCESS;
            }
            "bench-ex40" | "--bench-ex40" => {
                let (Some(ex_dir), Some(raw_json)) = (args.get(i + 1), args.get(i + 2)) else {
                    eprintln!("bench-ex40 requires <examples_dir> <ex40_prime10_raw.json>");
                    return ExitCode::FAILURE;
                };
                let mut out_path: Option<PathBuf> = None;
                let mut k = i + 3;
                while k < args.len() {
                    if args[k] == "--out"
                        && let Some(p) = args.get(k + 1)
                    {
                        out_path = Some(PathBuf::from(p));
                        k += 1;
                    }
                    k += 1;
                }
                match run_bench_ex40(std::path::Path::new(ex_dir), std::path::Path::new(raw_json)) {
                    Ok(rep) => {
                        if let Some(p) = out_path
                            && let Ok(js) = serde_json::to_string_pretty(&rep)
                        {
                            let _ = std::fs::write(&p, js);
                        }
                        println!(
                            "bench-ex40: files={}/{} | match@1e-6={}/{} ({:.2}%) | match@1e-4={}/{} ({:.2}%) | elapsed={:.3}s",
                            rep.files_evaluated,
                            rep.files_total,
                            rep.prime10_matched_1e6,
                            rep.prime10_checked,
                            rep.pct_1e6,
                            rep.prime10_matched_1e4,
                            rep.prime10_checked,
                            rep.pct_1e4,
                            rep.elapsed_sec
                        );
                        for m in rep.mismatches.iter().take(20) {
                            println!("  MISS [{}] {} :: {} | exp={} | act={} | {}", m.file, m.region_id, m.expr, m.expected, m.actual, m.detail);
                        }
                        return ExitCode::SUCCESS;
                    }
                    Err(e) => {
                        eprintln!("bench-ex40 error: {e}");
                        return ExitCode::FAILURE;
                    }
                }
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

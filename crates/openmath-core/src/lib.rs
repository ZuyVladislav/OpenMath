//! OpenMath Studio v2.0 — 100% Pure Rust + WASM Core Engine (`0%` Python).
//!
//! Three strictly separated architectural layers:
//! 1. [`mcdx`]: `.mcdx` / `.xmcd` ZIP+XML reader/writer + AES-256-GCM `Protect Area`
//! 2. [`engine`]: Canonical Unicode parser, DAG & incremental evaluator, Solve Blocks,
//!    IAPWS-IF97, native `openmath-excel` & `openmath-fem` bridges, fail-closed `Design Checks`
//! 3. [`export`] & [`server`] / [`wasm`]: Vector GOST 2.104 PDF & OMML DOCX, Axum HTTP/WS/MCP
//!    server binary, and browser WASM exports.

#![forbid(unsafe_code)]

pub mod backends;
pub mod engine;
pub mod export;
pub mod mcdx;
pub mod model;

#[cfg(feature = "server")]
pub mod server;

#[cfg(feature = "wasm")]
pub mod wasm;

use serde::Serialize;

/// Diagnostic metadata for the OpenMath v2.0 Pure Rust core.
#[derive(Clone, Debug, Serialize)]
pub struct CoreInfo {
    pub name: &'static str,
    pub version: &'static str,
    pub license: &'static str,
    pub python_required: bool,
    pub unsafe_code: &'static str,
    pub excel_backend: &'static str,
    pub fem_backend: &'static str,
}

pub fn core_info() -> CoreInfo {
    CoreInfo {
        name: "openmath-core",
        version: env!("CARGO_PKG_VERSION"),
        license: "Apache-2.0",
        python_required: false,
        unsafe_code: "forbidden",
        excel_backend: "openmath-excel (ironcalc_base)",
        fem_backend: openmath_fem::engine_info().name,
    }
}

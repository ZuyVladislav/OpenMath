//! Browser WASM bindings (`--target wasm32-unknown-unknown --features wasm`).
//!
//! Enables 100% client-side worksheet evaluation, `.mcdx` reading, fail-closed Design Checks,
//! and vector GOST 2.104 PDF/DOCX export directly inside the browser with zero server.

use serde_json::json;
use wasm_bindgen::prelude::*;

use crate::engine::{evaluate_worksheet, extract_design_checks};
use crate::export::{export_gost_docx_bytes, export_gost_pdf_bytes};
use crate::mcdx::{McdxLimits, read_mcdx_with_report};
use crate::model::WorksheetDoc;

#[wasm_bindgen]
pub fn core_info_wasm() -> String {
    json!({
        "engine": "openmath-core-rust-wasm",
        "version": env!("CARGO_PKG_VERSION"),
        "python_required": false,
        "unsafe_code": "forbidden",
        "capabilities": [
            "evaluate_worksheet",
            "evaluate_mcdx",
            "design_checks_fail_closed",
            "export_gost_pdf",
            "export_gost_docx",
            "openmath_excel",
            "openmath_fem",
            "iapws_if97",
            "aes_256_gcm_protect_area"
        ]
    })
    .to_string()
}

#[wasm_bindgen]
pub fn evaluate_worksheet_wasm(worksheet_json: &str) -> String {
    match WorksheetDoc::from_json(worksheet_json) {
        Ok(doc) => {
            let evaluated = evaluate_worksheet(&doc);
            let checks = extract_design_checks(&evaluated);
            json!({
                "ok": true,
                "worksheet": evaluated,
                "design_checks": checks
            })
            .to_string()
        }
        Err(err) => json!({
            "ok": false,
            "error": err.to_string()
        })
        .to_string(),
    }
}

#[wasm_bindgen]
pub fn evaluate_mcdx_wasm(mcdx_bytes: &[u8]) -> String {
    match read_mcdx_with_report(mcdx_bytes, McdxLimits::default()) {
        Ok((doc, report)) => {
            let evaluated = evaluate_worksheet(&doc);
            let checks = extract_design_checks(&evaluated);
            json!({
                "ok": true,
                "worksheet": evaluated,
                "design_checks": checks,
                "mcdx_report": report
            })
            .to_string()
        }
        Err(err) => json!({
            "ok": false,
            "error": err.to_string()
        })
        .to_string(),
    }
}

#[wasm_bindgen]
pub fn export_gost_pdf_wasm(worksheet_json: &str) -> Vec<u8> {
    match WorksheetDoc::from_json(worksheet_json) {
        Ok(doc) => {
            let evaluated = evaluate_worksheet(&doc);
            export_gost_pdf_bytes(&evaluated)
        }
        Err(_) => Vec::new(),
    }
}

#[wasm_bindgen]
pub fn export_gost_docx_wasm(worksheet_json: &str) -> Vec<u8> {
    match WorksheetDoc::from_json(worksheet_json) {
        Ok(doc) => {
            let evaluated = evaluate_worksheet(&doc);
            export_gost_docx_bytes(&evaluated).unwrap_or_default()
        }
        Err(_) => Vec::new(),
    }
}

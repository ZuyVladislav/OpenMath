use serde::Serialize;
use wasm_bindgen::prelude::*;

use crate::global_registry;

#[derive(Serialize)]
struct WasmQuantityOut {
    value: f64,
    unit: String,
    signature: String,
    si_value: f64,
    si_unit: String,
}

#[derive(Serialize)]
struct WasmUnitOut {
    symbol: String,
    scale: f64,
    offset: f64,
    is_offset: bool,
    is_delta: bool,
    is_dimensionless: bool,
    signature: String,
    si_unit: String,
}

#[wasm_bindgen]
pub fn wasm_engine_info_json() -> String {
    crate::engine_info_json()
}

#[wasm_bindgen]
pub fn wasm_convert(value: f64, from_unit: &str, to_unit: &str) -> Result<f64, JsValue> {
    global_registry()
        .convert(value, from_unit, to_unit)
        .map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn wasm_convert_batch(
    values: &[f64],
    from_unit: &str,
    to_unit: &str,
) -> Result<Vec<f64>, JsValue> {
    global_registry()
        .convert_batch(values, from_unit, to_unit)
        .map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn wasm_is_compatible(unit_a: &str, unit_b: &str) -> Result<bool, JsValue> {
    global_registry()
        .is_compatible(unit_a, unit_b)
        .map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn wasm_dimension_signature(unit_expr: &str) -> Result<String, JsValue> {
    global_registry()
        .dimension_signature(unit_expr)
        .map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn wasm_parse_unit_json(unit_expr: &str) -> Result<String, JsValue> {
    let u = global_registry()
        .parse_unit(unit_expr)
        .map_err(|e| JsValue::from_str(&e.to_string()))?;
    let payload = WasmUnitOut {
        symbol: u.symbol_str().to_owned(),
        scale: u.scale,
        offset: u.offset,
        is_offset: u.is_offset(),
        is_delta: u.is_delta(),
        is_dimensionless: u.is_dimensionless(),
        signature: u.dim.signature(),
        si_unit: u.coherent_si().symbol_str().to_owned(),
    };
    serde_json::to_string(&payload).map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn wasm_eval_unit_expr_json(
    expr: &str,
    target_unit: Option<String>,
) -> Result<String, JsValue> {
    let reg = global_registry();
    let q = match target_unit.as_deref() {
        Some(t) if !t.trim().is_empty() => reg.eval_expr_to(expr, t),
        _ => reg.eval_expr(expr),
    }
    .map_err(|e| JsValue::from_str(&e.to_string()))?;
    let si = q.to_si().map_err(|e| JsValue::from_str(&e.to_string()))?;
    let payload = WasmQuantityOut {
        value: q.value,
        unit: q.unit.symbol_str().to_owned(),
        signature: q.unit.dim.signature(),
        si_value: si.value,
        si_unit: si.unit.symbol_str().to_owned(),
    };
    serde_json::to_string(&payload).map_err(|e| JsValue::from_str(&e.to_string()))
}

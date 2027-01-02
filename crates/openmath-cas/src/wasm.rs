use wasm_bindgen::prelude::*;

use crate::{
    api_cancel, api_diff, api_eval_float, api_evaluate_symbolic, api_expand, api_factor,
    api_fourier, api_integrate, api_invfourier, api_invlaplace, api_invztrans, api_laplace,
    api_limit, api_matrix_det, api_matrix_eigenvals, api_matrix_inv, api_parfrac, api_rewrite,
    api_series, api_simplify, api_solve, api_to_latex, api_ztrans, engine_info_json,
};

fn js_err(e: crate::CasError) -> JsValue {
    JsValue::from_str(&e.to_string())
}

#[wasm_bindgen]
pub fn cas_engine_info() -> String {
    engine_info_json()
}

#[wasm_bindgen]
pub fn cas_evaluate_symbolic(expr: &str) -> Result<String, JsValue> {
    let out = api_evaluate_symbolic(expr, None, None, false).map_err(js_err)?;
    serde_json::to_string(&out).map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn cas_simplify(expr: &str) -> Result<String, JsValue> {
    api_simplify(expr, None).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_expand(expr: &str) -> Result<String, JsValue> {
    api_expand(expr).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_factor(expr: &str) -> Result<String, JsValue> {
    api_factor(expr).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_cancel(expr: &str) -> Result<String, JsValue> {
    api_cancel(expr).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_parfrac(expr: &str, var: &str) -> Result<String, JsValue> {
    api_parfrac(expr, var).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_rewrite(expr: &str, target: &str) -> Result<String, JsValue> {
    api_rewrite(expr, target).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_diff(expr: &str, var: &str, order: u32) -> Result<String, JsValue> {
    api_diff(expr, var, order).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_integrate(expr: &str, var: &str) -> Result<String, JsValue> {
    api_integrate(expr, var, None, None, None).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_limit(expr: &str, var: &str, point: &str, dir: &str) -> Result<String, JsValue> {
    api_limit(expr, var, point, dir).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_series(expr: &str, var: &str, x0: &str, order: usize) -> Result<String, JsValue> {
    api_series(expr, var, x0, order).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_solve(expr: &str, var: &str) -> Result<String, JsValue> {
    let sols = api_solve(expr, var, None).map_err(js_err)?;
    serde_json::to_string(&sols).map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn cas_laplace(expr: &str, t: &str, s: &str) -> Result<String, JsValue> {
    api_laplace(expr, t, s).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_invlaplace(expr: &str, s: &str, t: &str) -> Result<String, JsValue> {
    api_invlaplace(expr, s, t).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_fourier(expr: &str, t: &str, w: &str) -> Result<String, JsValue> {
    api_fourier(expr, t, w).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_invfourier(expr: &str, w: &str, t: &str) -> Result<String, JsValue> {
    api_invfourier(expr, w, t).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_ztrans(expr: &str, n: &str, z: &str) -> Result<String, JsValue> {
    api_ztrans(expr, n, z).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_invztrans(expr: &str, z: &str, n: &str) -> Result<String, JsValue> {
    api_invztrans(expr, z, n).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_matrix_det(mat_expr: &str) -> Result<String, JsValue> {
    api_matrix_det(mat_expr).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_matrix_inv(mat_expr: &str) -> Result<String, JsValue> {
    api_matrix_inv(mat_expr).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_matrix_eigenvals(mat_expr: &str) -> Result<String, JsValue> {
    let vals = api_matrix_eigenvals(mat_expr).map_err(js_err)?;
    serde_json::to_string(&vals).map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn cas_to_latex(expr: &str) -> Result<String, JsValue> {
    api_to_latex(expr).map_err(js_err)
}

#[wasm_bindgen]
pub fn cas_eval_float(expr: &str, digits: usize) -> Result<String, JsValue> {
    api_eval_float(expr, digits).map_err(js_err)
}

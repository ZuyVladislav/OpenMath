#![forbid(unsafe_code)]

//! # `openmath-cas` — Native Rust Engineering Computer Algebra System
//!
//! Pure Rust (`Apache-2.0`, `#![forbid(unsafe_code)]`, zero GPL/AGPL dependencies)
//! symbolic algebra engine designed for OpenMath Studio with Python (`PyO3`) and
//! WebAssembly (`wasm-bindgen`) targets.
//!
//! ## Quick Example
//!
//! ```rust
//! use openmath_cas::{api_simplify, api_parfrac, api_invlaplace, api_diff};
//!
//! // Exact arbitrary-precision rational cancellation (zero float64 cancellation loss!)
//! assert_eq!(api_simplify("10^12 + x^2 + 0.0005 - 10^12", None).unwrap(), "x**2 + 1/2000");
//!
//! // Symbolic differentiation
//! assert_eq!(api_diff("x^3 * sin(x)", "x", 1).unwrap(), "x**3*cos(x) + 3*x**2*sin(x)");
//!
//! // Partial fraction decomposition & inverse Laplace transform
//! let pf = api_parfrac("1 / (s * (s + 2))", "s").unwrap();
//! assert!(pf.contains("2*s") && pf.contains("s + 2"));
//! let il = api_invlaplace("1 / (s * (s + 2))", "s", "t").unwrap();
//! assert!(il.contains("exp(-2*t)"));
//! ```

use std::collections::BTreeMap;

use serde_json::json;

pub mod calculus;
pub mod error;
pub mod expr;
pub mod matrix;
pub mod parser;
pub mod pipeline;
pub mod poly;
pub mod printer;
pub mod rational;
pub mod simplify;
pub mod solve;
pub mod transforms;

#[cfg(feature = "python")]
mod python;

#[cfg(feature = "wasm")]
mod wasm;

pub use error::{CasError, CasLimits, CasResult};
pub use expr::{Assumptions, ConstKind, Expr, FuncKind, LimitDir, VarFlags};
pub use parser::{ParserConfig, parse_expr, parse_expr_with_config};
pub use pipeline::{PipelineOutput, evaluate_symbolic};
pub use printer::{to_latex, to_mathcad_string, to_sympy_string};

/// Return JSON metadata describing the native Rust CAS engine.
pub fn engine_info_json() -> String {
    json!({
        "name": "openmath-cas",
        "version": env!("CARGO_PKG_VERSION"),
        "license": "Apache-2.0",
        "unsafe_code": "forbidden",
        "arithmetic": "exact_big_rational",
        "targets": ["rust", "pyo3-abi3", "wasm32-unknown-unknown"],
        "operations": [
            "simplify", "expand", "factor", "collect", "coeffs", "cancel",
            "parfrac", "rewrite", "substitute", "assume", "float",
            "diff", "integrate", "limit", "series", "solve", "solve_system",
            "laplace", "invlaplace", "fourier", "invfourier", "ztrans", "invztrans",
            "matrix_det", "matrix_inv", "matrix_eigenvals", "matrix_rref", "matrix_solve",
            "to_latex"
        ]
    })
    .to_string()
}

pub fn api_evaluate_symbolic(
    expr_str: &str,
    modifiers: Option<&[String]>,
    env: Option<&BTreeMap<String, String>>,
    mathcad_mode: bool,
) -> CasResult<PipelineOutput> {
    pipeline::evaluate_symbolic(expr_str, modifiers, env, mathcad_mode)
}

pub fn api_simplify(expr_str: &str, assumptions: Option<&[String]>) -> CasResult<String> {
    let e = parse_expr(expr_str)?;
    let mut assump = assumptions
        .map(Assumptions::parse_conditions)
        .unwrap_or_default();
    assump.protected_abs_vars = e.abs_protected_vars();
    Ok(to_sympy_string(&simplify::simplify(&e, &assump)))
}

pub fn api_expand(expr_str: &str) -> CasResult<String> {
    let e = parse_expr(expr_str)?;
    Ok(to_sympy_string(&simplify::expand_checked(
        &e,
        &CasLimits::default(),
    )?))
}

pub fn api_factor(expr_str: &str) -> CasResult<String> {
    let e = parse_expr(expr_str)?;
    Ok(to_sympy_string(&poly::factor(&e)))
}

pub fn api_collect(expr_str: &str, var: &str) -> CasResult<String> {
    let cfg = ParserConfig::default().with_symbol_overrides(&[var]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&poly::collect(&e, var)))
}

pub fn api_coeffs(expr_str: &str, var: &str) -> CasResult<Vec<String>> {
    let cfg = ParserConfig::default().with_symbol_overrides(&[var]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(poly::coeffs(&e, var)?
        .iter()
        .map(to_sympy_string)
        .collect())
}

pub fn api_cancel(expr_str: &str) -> CasResult<String> {
    let e = parse_expr(expr_str)?;
    Ok(to_sympy_string(&poly::cancel(&e)))
}

pub fn api_parfrac(expr_str: &str, var: &str) -> CasResult<String> {
    let cfg = ParserConfig::default().with_symbol_overrides(&[var]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&poly::parfrac(&e, var)?))
}

pub fn api_rewrite(expr_str: &str, target: &str) -> CasResult<String> {
    let e = parse_expr(expr_str)?;
    Ok(to_sympy_string(&simplify::rewrite(&e, target)?))
}

pub fn api_diff(expr_str: &str, var: &str, order: u32) -> CasResult<String> {
    let cfg = ParserConfig::default().with_symbol_overrides(&[var]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&calculus::diff(&e, var, order)?))
}

pub fn api_integrate(
    expr_str: &str,
    var: &str,
    lower: Option<&str>,
    upper: Option<&str>,
    assumptions: Option<&[String]>,
) -> CasResult<String> {
    let cfg = ParserConfig::default().with_symbol_overrides(&[var]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    let res = match (lower, upper) {
        (Some(lo), Some(hi)) => {
            let a = parse_expr_with_config(lo, &cfg)?;
            let b = parse_expr_with_config(hi, &cfg)?;
            let assump = assumptions
                .map(Assumptions::parse_conditions)
                .unwrap_or_default();
            calculus::integrate_definite(&e, var, &a, &b, &assump)?
        }
        (None, None) => calculus::integrate(&e, var)?,
        _ => {
            return Err(CasError::InvalidInput(
                "Both lower and upper bounds must be provided for definite integration".to_owned(),
            ));
        }
    };
    Ok(to_sympy_string(&res))
}

pub fn api_limit(expr_str: &str, var: &str, point: &str, dir: &str) -> CasResult<String> {
    let cfg = ParserConfig::default().with_symbol_overrides(&[var]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    let pt = parse_expr_with_config(point, &cfg)?;
    let d = match dir.trim().to_ascii_lowercase().as_str() {
        "+" | "plus" | "right" => LimitDir::Plus,
        "-" | "minus" | "left" => LimitDir::Minus,
        _ => LimitDir::Both,
    };
    Ok(to_sympy_string(&calculus::limit(&e, var, &pt, d)?))
}

pub fn api_series(expr_str: &str, var: &str, x0: &str, order: usize) -> CasResult<String> {
    let cfg = ParserConfig::default().with_symbol_overrides(&[var]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    let center = parse_expr_with_config(x0, &cfg)?;
    Ok(to_sympy_string(&calculus::series(&e, var, &center, order)?))
}

pub fn api_solve(
    expr_str: &str,
    var: &str,
    assumptions: Option<&[String]>,
) -> CasResult<Vec<String>> {
    let cfg = ParserConfig::default().with_symbol_overrides(&[var]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    let assump = assumptions
        .map(Assumptions::parse_conditions)
        .unwrap_or_default();
    Ok(solve::solve(&e, var, &assump)?
        .iter()
        .map(to_sympy_string)
        .collect())
}

pub fn api_solve_system(
    eqs: &[String],
    vars: &[String],
    assumptions: Option<&[String]>,
) -> CasResult<String> {
    let var_refs: Vec<&str> = vars.iter().map(String::as_str).collect();
    let cfg = ParserConfig::default().with_symbol_overrides(&var_refs);
    let mut parsed_eqs = Vec::with_capacity(eqs.len());
    for eq in eqs {
        parsed_eqs.push(parse_expr_with_config(eq, &cfg)?);
    }
    let assump = assumptions
        .map(Assumptions::parse_conditions)
        .unwrap_or_default();
    let sols = solve::solve_system(&parsed_eqs, vars, &assump)?;
    let json_sols: Vec<BTreeMap<String, String>> = sols
        .into_iter()
        .map(|m| {
            m.into_iter()
                .map(|(k, v)| (k, to_sympy_string(&v)))
                .collect()
        })
        .collect();
    serde_json::to_string(&json_sols).map_err(|e| CasError::InvalidInput(e.to_string()))
}

pub fn api_laplace(expr_str: &str, t: &str, s: &str) -> CasResult<String> {
    let cfg = ParserConfig::for_transforms(&[t, s]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&transforms::laplace(&e, t, s)?))
}

pub fn api_invlaplace(expr_str: &str, s: &str, t: &str) -> CasResult<String> {
    let cfg = ParserConfig::for_transforms(&[s, t]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&transforms::invlaplace(&e, s, t)?))
}

pub fn api_fourier(expr_str: &str, t: &str, w: &str) -> CasResult<String> {
    let cfg = ParserConfig::for_transforms(&[t, w]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&transforms::fourier(&e, t, w)?))
}

pub fn api_invfourier(expr_str: &str, w: &str, t: &str) -> CasResult<String> {
    let cfg = ParserConfig::for_transforms(&[w, t]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&transforms::invfourier(&e, w, t)?))
}

pub fn api_ztrans(expr_str: &str, n: &str, z: &str) -> CasResult<String> {
    let cfg = ParserConfig::for_transforms(&[n, z]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&transforms::ztrans(&e, n, z)?))
}

pub fn api_invztrans(expr_str: &str, z: &str, n: &str) -> CasResult<String> {
    let cfg = ParserConfig::for_transforms(&[z, n]);
    let e = parse_expr_with_config(expr_str, &cfg)?;
    Ok(to_sympy_string(&transforms::invztrans(&e, z, n)?))
}

pub fn api_matrix_det(mat_expr: &str) -> CasResult<String> {
    let e = parse_expr(mat_expr)?;
    Ok(to_sympy_string(&matrix::mat_det(&e)?))
}

pub fn api_matrix_inv(mat_expr: &str) -> CasResult<String> {
    let e = parse_expr(mat_expr)?;
    Ok(to_sympy_string(&matrix::mat_inv(&e)?))
}

pub fn api_matrix_eigenvals(mat_expr: &str) -> CasResult<Vec<String>> {
    let e = parse_expr(mat_expr)?;
    Ok(matrix::mat_eigenvals(&e)?
        .iter()
        .map(to_sympy_string)
        .collect())
}

pub fn api_matrix_rref(mat_expr: &str) -> CasResult<String> {
    let e = parse_expr(mat_expr)?;
    Ok(to_sympy_string(&matrix::mat_rref(&e)?))
}

pub fn api_matrix_solve(a_expr: &str, b_expr: &str) -> CasResult<String> {
    let a = parse_expr(a_expr)?;
    let b = parse_expr(b_expr)?;
    let Expr::Matrix(a_rows) = a else {
        return Err(CasError::MatrixError("First argument must be a square matrix".to_owned()));
    };
    let b_vec: Vec<Expr> = match b {
        Expr::List(v) => v,
        Expr::Matrix(rows) => {
            if rows.len() == 1 {
                rows.into_iter().next().unwrap()
            } else {
                rows.into_iter()
                    .map(|r| r.into_iter().next().unwrap_or_else(Expr::zero))
                    .collect()
            }
        }
        other => vec![other],
    };
    let sol = matrix::solve_linear_system(&a_rows, &b_vec)?;
    Ok(to_sympy_string(&Expr::List(sol)))
}

pub fn api_to_latex(expr_str: &str) -> CasResult<String> {
    let e = parse_expr(expr_str)?;
    Ok(to_latex(&e))
}

pub fn api_eval_float(expr_str: &str, digits: usize) -> CasResult<String> {
    let e = parse_expr(expr_str)?;
    Ok(to_sympy_string(&simplify::eval_float(&e, digits)))
}

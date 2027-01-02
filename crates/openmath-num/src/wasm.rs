use num_complex::Complex64;
use serde::{Deserialize, Serialize};
use wasm_bindgen::prelude::*;

use crate::{
    NumError, engine_info,
    expr::{CompiledExpr, CompiledVectorExpr},
    fft::{ConvolveMode, convolve, dct, fft, idct, ifft, irfft, rfft},
    integrate::{QuadOptions, QuadRule, quad},
    interp::{SplineBoundary, akima, cubic_spline, pchip},
    linalg::{Matrix, NormKind, cholesky, cond, det, eig_general, eig_symmetric, inv, lstsq, norm, pinv, qr, rank, solve, svd},
    ode::{OdeEvent, OdeMethod, OdeOptions, solve_ivp},
    optimize::{OptimizeOptions, l_bfgs_b, nelder_mead, slsqp},
    roots::{LmOptions, brentq, hybr, levenberg_marquardt, poly_roots},
    special,
    stats::{Distribution, linregress, mean, median, pearsonr, polyfit, quantile, std_dev, variance},
};

type WasmEventCb = Box<dyn FnMut(f64, &[f64]) -> Result<f64, NumError>>;

fn to_js_err(e: NumError) -> JsValue {
    JsValue::from_str(&e.to_string())
}

fn to_json<T: Serialize>(v: &T) -> Result<String, JsValue> {
    serde_json::to_string(v).map_err(|e| JsValue::from_str(&e.to_string()))
}

fn from_json<'a, T: Deserialize<'a>>(s: &'a str) -> Result<T, JsValue> {
    serde_json::from_str(s).map_err(|e| JsValue::from_str(&e.to_string()))
}

#[wasm_bindgen]
pub fn wasm_engine_info() -> Result<String, JsValue> {
    to_json(&engine_info())
}

#[derive(Deserialize)]
struct SolveReq {
    rows: usize,
    cols: usize,
    a: Vec<f64>,
    b: Vec<f64>,
    #[serde(default = "default_tol")]
    tol: f64,
}

fn default_tol() -> f64 {
    1e-6
}

#[wasm_bindgen]
pub fn wasm_linalg_solve(payload_json: &str) -> Result<String, JsValue> {
    let req: SolveReq = from_json(payload_json)?;
    let mat = Matrix::new(req.rows, req.cols, req.a).map_err(to_js_err)?;
    let x = solve(&mat, &req.b, req.tol).map_err(to_js_err)?;
    to_json(&x)
}

#[derive(Deserialize)]
struct MatReq {
    rows: usize,
    cols: usize,
    a: Vec<f64>,
    #[serde(default)]
    option: String,
}

#[derive(Serialize)]
struct SvdOut {
    u: Matrix,
    s: Vec<f64>,
    vt: Matrix,
}

#[derive(Serialize)]
struct QrOut {
    q: Matrix,
    r: Matrix,
}

#[derive(Serialize)]
struct EigOut {
    values: Vec<[f64; 2]>,
    vectors_re: Vec<f64>,
    vectors_im: Vec<f64>,
    n: usize,
}

#[wasm_bindgen]
pub fn wasm_linalg_op(op: &str, payload_json: &str) -> Result<String, JsValue> {
    let req: MatReq = from_json(payload_json)?;
    let mat = Matrix::new(req.rows, req.cols, req.a).map_err(to_js_err)?;
    match op.trim().to_ascii_lowercase().as_str() {
        "det" => to_json(&det(&mat).map_err(to_js_err)?),
        "inv" => to_json(&inv(&mat).map_err(to_js_err)?),
        "cholesky" => to_json(&cholesky(&mat).map_err(to_js_err)?),
        "qr" => {
            let res = qr(&mat, req.option != "full").map_err(to_js_err)?;
            to_json(&QrOut { q: res.q, r: res.r })
        }
        "svd" => {
            let res = svd(&mat, req.option == "full").map_err(to_js_err)?;
            to_json(&SvdOut {
                u: res.u,
                s: res.s,
                vt: res.vt,
            })
        }
        "eigh" => {
            let res = eig_symmetric(&mat).map_err(to_js_err)?;
            #[derive(Serialize)]
            struct SymOut {
                values: Vec<f64>,
                vectors: Matrix,
            }
            to_json(&SymOut {
                values: res.values,
                vectors: res.vectors,
            })
        }
        "eig" => {
            let res = eig_general(&mat).map_err(to_js_err)?;
            let values: Vec<[f64; 2]> = res.values.iter().map(|c| [c.re, c.im]).collect();
            let vectors_re: Vec<f64> = res.vectors.data.iter().map(|c| c.re).collect();
            let vectors_im: Vec<f64> = res.vectors.data.iter().map(|c| c.im).collect();
            to_json(&EigOut {
                values,
                vectors_re,
                vectors_im,
                n: mat.rows,
            })
        }
        "cond" => {
            let kind = NormKind::parse(if req.option.is_empty() { "2" } else { &req.option })
                .map_err(to_js_err)?;
            to_json(&cond(&mat, kind).map_err(to_js_err)?)
        }
        "rank" => to_json(&rank(&mat, None).map_err(to_js_err)?),
        "pinv" => to_json(&pinv(&mat, None).map_err(to_js_err)?),
        "norm" => {
            let kind = NormKind::parse(&req.option).map_err(to_js_err)?;
            to_json(&norm(&mat, kind).map_err(to_js_err)?)
        }
        other => Err(JsValue::from_str(&format!("Unknown linalg op '{other}'"))),
    }
}

#[wasm_bindgen]
pub fn wasm_linalg_lstsq(payload_json: &str) -> Result<String, JsValue> {
    let req: SolveReq = from_json(payload_json)?;
    let mat = Matrix::new(req.rows, req.cols, req.a).map_err(to_js_err)?;
    let res = lstsq(&mat, &req.b, None, false, req.tol).map_err(to_js_err)?;
    #[derive(Serialize)]
    struct Out {
        x: Vec<f64>,
        residual_norm: f64,
        rank: usize,
        singular_values: Vec<f64>,
    }
    to_json(&Out {
        x: res.x,
        residual_norm: res.residual_norm,
        rank: res.rank,
        singular_values: res.singular_values,
    })
}

#[derive(Deserialize)]
struct OdeExprReq {
    rhs: Vec<String>,
    t0: f64,
    t1: f64,
    y0: Vec<f64>,
    #[serde(default)]
    method: String,
    #[serde(default = "default_ode_rtol")]
    rtol: f64,
    #[serde(default)]
    atol: Vec<f64>,
    #[serde(default)]
    max_step: Option<f64>,
    #[serde(default)]
    t_eval: Option<Vec<f64>>,
    #[serde(default)]
    events: Vec<(String, bool, f64)>,
}

fn default_ode_rtol() -> f64 {
    1e-6
}

#[wasm_bindgen]
pub fn wasm_ode_solve(payload_json: &str) -> Result<String, JsValue> {
    let req: OdeExprReq = from_json(payload_json)?;
    let dim = req.y0.len();
    let mut vars = Vec::with_capacity(dim + 1);
    vars.push("t".to_owned());
    if dim == 1 {
        vars.push("y".to_owned());
    } else {
        for i in 0..dim {
            vars.push(format!("y{i}"));
        }
    }
    let compiled = CompiledVectorExpr::compile(&req.rhs, &vars).map_err(to_js_err)?;
    let method = OdeMethod::parse(&req.method).map_err(to_js_err)?;
    let opts = OdeOptions {
        method,
        rtol: req.rtol,
        atol: if req.atol.is_empty() {
            vec![1e-9]
        } else {
            req.atol
        },
        max_step: req.max_step.unwrap_or(f64::INFINITY),
        first_step: None,
        t_eval: req.t_eval,
        max_steps: 200_000,
    };

    let mut ev_compiled = Vec::with_capacity(req.events.len());
    for (expr_s, term, dir) in &req.events {
        ev_compiled.push((CompiledExpr::compile(expr_s, &vars).map_err(to_js_err)?, *term, *dir));
    }

    let mut env = vec![0.0_f64; dim + 1];
    let mut stack = Vec::with_capacity(64);
    let mut ev_closures: Vec<(WasmEventCb, bool, f64)> = ev_compiled
        .into_iter()
        .map(|(ce, term, dir)| {
            let mut e_env = vec![0.0_f64; dim + 1];
            let mut e_stack = Vec::with_capacity(64);
            let cb: WasmEventCb = Box::new(move |t: f64, y: &[f64]| {
                        e_env[0] = t;
                        e_env[1..].copy_from_slice(y);
                        ce.eval_with_stack(&e_env, &mut e_stack)
                    });
                (cb, term, dir)
            })
            .collect();

    let ev_refs: Vec<OdeEvent<'_>> = ev_closures
        .iter_mut()
        .map(|(cb, term, dir)| OdeEvent {
            func: cb.as_mut(),
            terminal: *term,
            direction: *dir,
        })
        .collect();

    let sol = solve_ivp(
        |t, y| {
            env[0] = t;
            env[1..].copy_from_slice(y);
            compiled.eval_into(&env, &mut stack)
        },
        (req.t0, req.t1),
        &req.y0,
        &opts,
        None::<fn(f64, &[f64]) -> Result<Vec<f64>, NumError>>,
        ev_refs,
    )
    .map_err(to_js_err)?;
    to_json(&sol)
}

#[wasm_bindgen]
pub fn wasm_quad_expr(expr: &str, var: &str, a: f64, b: f64, epsrel: f64) -> Result<String, JsValue> {
    let vars = vec![var.to_owned()];
    let ce = CompiledExpr::compile(expr, &vars).map_err(to_js_err)?;
    let mut stack = Vec::with_capacity(64);
    let opts = QuadOptions {
        epsabs: epsrel,
        epsrel,
        limit: 200,
        rule: QuadRule::G10K21,
        points: Vec::new(),
    };
    let res = quad(|x| ce.eval_with_stack(&[x], &mut stack), a, b, &opts).map_err(to_js_err)?;
    to_json(&res)
}

#[wasm_bindgen]
pub fn wasm_brentq_expr(expr: &str, var: &str, a: f64, b: f64, tol: f64) -> Result<String, JsValue> {
    let vars = vec![var.to_owned()];
    let ce = CompiledExpr::compile(expr, &vars).map_err(to_js_err)?;
    let mut stack = Vec::with_capacity(64);
    let res = brentq(|x| ce.eval_with_stack(&[x], &mut stack), a, b, tol, tol, 200)
        .map_err(to_js_err)?;
    to_json(&res)
}

#[wasm_bindgen]
pub fn wasm_poly_roots(coeffs_json: &str) -> Result<String, JsValue> {
    let coeffs: Vec<f64> = from_json(coeffs_json)?;
    let r = poly_roots(&coeffs).map_err(to_js_err)?;
    let pairs: Vec<[f64; 2]> = r.into_iter().map(|c| [c.re, c.im]).collect();
    to_json(&pairs)
}

#[derive(Deserialize)]
struct OptExprReq {
    expr: String,
    vars: Vec<String>,
    x0: Vec<f64>,
    #[serde(default)]
    method: String,
    #[serde(default)]
    bounds: Option<Vec<[Option<f64>; 2]>>,
    #[serde(default)]
    eq: Vec<String>,
    #[serde(default)]
    ineq: Vec<String>,
}

#[wasm_bindgen]
pub fn wasm_minimize_expr(payload_json: &str) -> Result<String, JsValue> {
    let req: OptExprReq = from_json(payload_json)?;
    let obj = CompiledExpr::compile(&req.expr, &req.vars).map_err(to_js_err)?;
    let eq_c = CompiledVectorExpr::compile(&req.eq, &req.vars).map_err(to_js_err)?;
    let ineq_c = CompiledVectorExpr::compile(&req.ineq, &req.vars).map_err(to_js_err)?;
    let bounds: Option<Vec<(f64, f64)>> = req.bounds.map(|b| {
        b.into_iter()
            .map(|[lo, hi]| (lo.unwrap_or(f64::NEG_INFINITY), hi.unwrap_or(f64::INFINITY)))
            .collect()
    });
    let opts = OptimizeOptions::default();
    let mut stack = Vec::with_capacity(64);
    let res = match req.method.trim().to_ascii_lowercase().as_str() {
        "nelder-mead" | "nelder_mead" => {
            nelder_mead(|x| obj.eval_with_stack(x, &mut stack), &req.x0, &opts)
        }
        "slsqp" => {
            let mut s1 = Vec::with_capacity(64);
            let mut s2 = Vec::with_capacity(64);
            slsqp(
                |x| obj.eval_with_stack(x, &mut stack),
                &req.x0,
                bounds.as_deref(),
                |x| eq_c.eval_into(x, &mut s1),
                |x| ineq_c.eval_into(x, &mut s2),
                &opts,
            )
        }
        _ => l_bfgs_b(
            |x| obj.eval_with_stack(x, &mut stack),
            None::<fn(&[f64]) -> Result<Vec<f64>, NumError>>,
            &req.x0,
            bounds.as_deref(),
            &opts,
        ),
    }
    .map_err(to_js_err)?;
    to_json(&res)
}

#[derive(Deserialize)]
struct MultiRootReq {
    exprs: Vec<String>,
    vars: Vec<String>,
    x0: Vec<f64>,
    #[serde(default)]
    method: String,
}

#[wasm_bindgen]
pub fn wasm_roots_system(payload_json: &str) -> Result<String, JsValue> {
    let req: MultiRootReq = from_json(payload_json)?;
    let sys = CompiledVectorExpr::compile(&req.exprs, &req.vars).map_err(to_js_err)?;
    let mut stack = Vec::with_capacity(64);
    let res = if req.method.eq_ignore_ascii_case("lm") {
        levenberg_marquardt(|x| sys.eval_into(x, &mut stack), &req.x0, &LmOptions::default())
    } else {
        hybr(|x| sys.eval_into(x, &mut stack), &req.x0, 1e-10, 500)
    }
    .map_err(to_js_err)?;
    to_json(&res)
}

#[wasm_bindgen]
pub fn wasm_fft_real(x_json: &str) -> Result<String, JsValue> {
    let xs: Vec<f64> = from_json(x_json)?;
    let spec = rfft(&xs).map_err(to_js_err)?;
    let pairs: Vec<[f64; 2]> = spec.into_iter().map(|c| [c.re, c.im]).collect();
    to_json(&pairs)
}

#[wasm_bindgen]
pub fn wasm_fft_complex(re_im_json: &str, inverse: bool) -> Result<String, JsValue> {
    let pairs: Vec<[f64; 2]> = from_json(re_im_json)?;
    let cin: Vec<Complex64> = pairs.into_iter().map(|[r, i]| Complex64::new(r, i)).collect();
    let res = if inverse {
        ifft(&cin)
    } else {
        fft(&cin)
    }
    .map_err(to_js_err)?;
    let out: Vec<[f64; 2]> = res.into_iter().map(|c| [c.re, c.im]).collect();
    to_json(&out)
}

#[wasm_bindgen]
pub fn wasm_dct_convolve(op: &str, a_json: &str, b_json: &str) -> Result<String, JsValue> {
    let a: Vec<f64> = from_json(a_json)?;
    match op {
        "dct" => to_json(&dct(&a, false).map_err(to_js_err)?),
        "idct" => to_json(&idct(&a, false).map_err(to_js_err)?),
        "irfft" => {
            let pairs: Vec<[f64; 2]> = from_json(a_json)?;
            let cin: Vec<Complex64> = pairs.into_iter().map(|[r, i]| Complex64::new(r, i)).collect();
            to_json(&irfft(&cin, None).map_err(to_js_err)?)
        }
        _ => {
            let b: Vec<f64> = from_json(b_json)?;
            let mode = ConvolveMode::parse(op).map_err(to_js_err)?;
            to_json(&convolve(&a, &b, mode).map_err(to_js_err)?)
        }
    }
}

#[wasm_bindgen]
pub fn wasm_interp1d(kind: &str, x_json: &str, y_json: &str, xq_json: &str) -> Result<String, JsValue> {
    let x: Vec<f64> = from_json(x_json)?;
    let y: Vec<f64> = from_json(y_json)?;
    let xq: Vec<f64> = from_json(xq_json)?;
    let sp = match kind.trim().to_ascii_lowercase().as_str() {
        "pchip" => pchip(&x, &y),
        "akima" => akima(&x, &y, false),
        "natural" => cubic_spline(&x, &y, SplineBoundary::Natural),
        _ => cubic_spline(&x, &y, SplineBoundary::NotAKnot),
    }
    .map_err(to_js_err)?;
    to_json(&sp.eval_many(&xq))
}

#[wasm_bindgen]
pub fn wasm_special(name: &str, x: f64, param: f64) -> f64 {
    match name {
        "gamma" => special::gamma(x),
        "lgamma" => special::lgamma(x),
        "digamma" => special::digamma(x),
        "erf" => special::erf(x),
        "erfc" => special::erfc(x),
        "erfinv" => special::erfinv(x),
        "erfcinv" => special::erfcinv(x),
        "j0" => special::j0(x),
        "j1" => special::j1(x),
        "jv" => special::jv(param, x),
        "y0" => special::y0(x),
        "y1" => special::y1(x),
        "yv" => special::yv(param, x),
        "i0" => special::i0(x),
        "i1" => special::i1(x),
        "iv" => special::iv(param, x),
        "k0" => special::k0(x),
        "k1" => special::k1(x),
        "kv" => special::kv(param, x),
        "ai" => special::ai(x),
        "bi" => special::bi(x),
        _ => f64::NAN,
    }
}

#[wasm_bindgen]
pub fn wasm_dist_eval(dist_json: &str, op: &str, x: f64) -> Result<f64, JsValue> {
    let dist: Distribution = from_json(dist_json)?;
    let res = match op {
        "pdf" => dist.pdf(x),
        "cdf" => dist.cdf(x),
        "sf" => dist.sf(x),
        "ppf" => dist.ppf(x),
        "mean" => dist.mean(),
        "var" => dist.var(),
        other => Err(NumError::InvalidInput(format!("Unknown dist op '{other}'"))),
    }
    .map_err(to_js_err)?;
    Ok(res)
}

#[wasm_bindgen]
pub fn wasm_stats_summary(x_json: &str, y_json: &str, deg: usize) -> Result<String, JsValue> {
    let x: Vec<f64> = from_json(x_json)?;
    #[derive(Serialize)]
    struct Summary {
        mean: f64,
        var: f64,
        std: f64,
        median: f64,
        q25: f64,
        q75: f64,
        pearsonr: Option<(f64, f64)>,
        polyfit: Option<Vec<f64>>,
        linregress_slope: Option<f64>,
    }
    let (pr, pf, slope) = if !y_json.is_empty() {
        let y: Vec<f64> = from_json(y_json)?;
        let pr_v = pearsonr(&x, &y).ok();
        let pf_v = polyfit(&x, &y, deg).ok();
        let lr_v = linregress(&x, &y).ok().map(|r| r.slope);
        (pr_v, pf_v, lr_v)
    } else {
        (None, None, None)
    };
    to_json(&Summary {
        mean: mean(&x).map_err(to_js_err)?,
        var: variance(&x, 1).map_err(to_js_err)?,
        std: std_dev(&x, 1).map_err(to_js_err)?,
        median: median(&x).map_err(to_js_err)?,
        q25: quantile(&x, 0.25).map_err(to_js_err)?,
        q75: quantile(&x, 0.75).map_err(to_js_err)?,
        pearsonr: pr,
        polyfit: pf,
        linregress_slope: slope,
    })
}

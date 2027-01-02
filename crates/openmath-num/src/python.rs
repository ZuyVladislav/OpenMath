use num_complex::Complex64;
use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyBytes, PyDict, PyList},
};

use crate::{
    NumError, engine_info,
    expr::{CompiledExpr, CompiledVectorExpr},
    fft::{self, ConvolveMode},
    integrate::{self, QuadOptions, QuadRule},
    interp::{self, Bicubic2D, Bilinear2D, Linear1D, SplineBoundary},
    linalg::{self, ComplexMatrix, Matrix, NormKind},
    ode::{self, OdeEvent, OdeMethod, OdeOptions, OdeSolution},
    optimize::{self, OptimizeOptions, OptimizeResult},
    roots::{self, LmOptions, MultiRootResult, RootResult},
    special,
    stats::{self, Distribution},
};

type OwnedEventCb = Box<dyn FnMut(f64, &[f64]) -> Result<f64, NumError>>;
type BorrowedEventCb<'a> = Box<dyn FnMut(f64, &[f64]) -> Result<f64, NumError> + 'a>;

fn py_err(e: NumError) -> PyErr {
    PyValueError::new_err(e.to_string())
}

fn decode_f64_le(raw: &[u8], label: &str) -> Result<Vec<f64>, NumError> {
    let (chunks, rem) = raw.as_chunks::<8>();
    if !rem.is_empty() {
        return Err(NumError::InvalidInput(format!(
            "{label} byte length {} is not a multiple of 8",
            raw.len()
        )));
    }
    Ok(chunks.iter().map(|&arr| f64::from_le_bytes(arr)).collect())
}

fn decode_c64_le(raw: &[u8], label: &str) -> Result<Vec<Complex64>, NumError> {
    let (chunks, rem) = raw.as_chunks::<16>();
    if !rem.is_empty() {
        return Err(NumError::InvalidInput(format!(
            "{label} byte length {} is not a multiple of 16",
            raw.len()
        )));
    }
    Ok(chunks
        .iter()
        .map(|arr| {
            let re = f64::from_le_bytes([
                arr[0], arr[1], arr[2], arr[3], arr[4], arr[5], arr[6], arr[7],
            ]);
            let im = f64::from_le_bytes([
                arr[8], arr[9], arr[10], arr[11], arr[12], arr[13], arr[14], arr[15],
            ]);
            Complex64::new(re, im)
        })
        .collect())
}

fn encode_f64_le(vals: &[f64]) -> Vec<u8> {
    let mut buf = Vec::with_capacity(vals.len() * 8);
    for &v in vals {
        buf.extend_from_slice(&v.to_le_bytes());
    }
    buf
}

fn encode_c64_le(vals: &[Complex64]) -> Vec<u8> {
    let mut buf = Vec::with_capacity(vals.len() * 16);
    for c in vals {
        buf.extend_from_slice(&c.re.to_le_bytes());
        buf.extend_from_slice(&c.im.to_le_bytes());
    }
    buf
}

fn pack_ode(py: Python<'_>, sol: &OdeSolution) -> PyResult<Py<PyDict>> {
    let d = PyDict::new(py);
    let dim = sol.y.first().map(|v| v.len()).unwrap_or(0);
    let n_pts = sol.t.len();
    let mut y_flat = Vec::with_capacity(n_pts * dim);
    for row in &sol.y {
        y_flat.extend_from_slice(row);
    }
    d.set_item("method", &sol.method)?;
    d.set_item("t", PyBytes::new(py, &encode_f64_le(&sol.t)))?;
    d.set_item("y", PyBytes::new(py, &encode_f64_le(&y_flat)))?;
    d.set_item("n_points", n_pts)?;
    d.set_item("dim", dim)?;
    d.set_item("t_events", &sol.t_events)?;
    d.set_item("y_events", &sol.y_events)?;
    d.set_item("nfev", sol.nfev)?;
    d.set_item("njev", sol.njev)?;
    d.set_item("nlu", sol.nlu)?;
    d.set_item("nsteps", sol.nsteps)?;
    d.set_item("status", sol.status)?;
    d.set_item("success", sol.success)?;
    d.set_item("message", &sol.message)?;
    Ok(d.unbind())
}

fn pack_root(py: Python<'_>, res: &RootResult) -> PyResult<Py<PyDict>> {
    let d = PyDict::new(py);
    d.set_item("root", res.root)?;
    d.set_item("fval", res.fval)?;
    d.set_item("iterations", res.iterations)?;
    d.set_item("function_calls", res.function_calls)?;
    d.set_item("converged", res.converged)?;
    Ok(d.unbind())
}

fn pack_multi_root(py: Python<'_>, res: &MultiRootResult) -> PyResult<Py<PyDict>> {
    let d = PyDict::new(py);
    d.set_item("x", &res.x)?;
    d.set_item("residual", &res.residual)?;
    d.set_item("cost", res.cost)?;
    d.set_item("max_abs_residual", res.max_abs_residual)?;
    d.set_item("iterations", res.iterations)?;
    d.set_item("function_calls", res.function_calls)?;
    d.set_item("converged", res.converged)?;
    Ok(d.unbind())
}

fn pack_opt(py: Python<'_>, res: &OptimizeResult) -> PyResult<Py<PyDict>> {
    let d = PyDict::new(py);
    d.set_item("x", &res.x)?;
    d.set_item("fun", res.fun)?;
    d.set_item("grad_norm", res.grad_norm)?;
    d.set_item("max_constraint_violation", res.max_constraint_violation)?;
    d.set_item("iterations", res.iterations)?;
    d.set_item("function_calls", res.function_calls)?;
    d.set_item("converged", res.converged)?;
    d.set_item("message", &res.message)?;
    Ok(d.unbind())
}

fn eval_special_single(name: &str, x: f64, p1: f64, p2: f64) -> Result<f64, NumError> {
    let val = match name {
        "gamma" => special::gamma(x),
        "lgamma" => special::lgamma(x),
        "digamma" => special::digamma(x),
        "beta" => special::beta(x, p1),
        "lbeta" => special::lbeta(x, p1),
        "betainc" => special::betainc(p1, p2, x),
        "gammainc" => special::gammainc(p1, x),
        "gammaincc" => special::gammaincc(p1, x),
        "erf" => special::erf(x),
        "erfc" => special::erfc(x),
        "erfinv" => special::erfinv(x),
        "erfcinv" => special::erfcinv(x),
        "j0" => special::j0(x),
        "j1" => special::j1(x),
        "jn" => special::jn(p1.round() as i32, x),
        "jv" => special::jv(p1, x),
        "y0" => special::y0(x),
        "y1" => special::y1(x),
        "yn" => special::yn(p1.round() as i32, x),
        "yv" => special::yv(p1, x),
        "i0" => special::i0(x),
        "i1" => special::i1(x),
        "iv" => special::iv(p1, x),
        "k0" => special::k0(x),
        "k1" => special::k1(x),
        "kv" => special::kv(p1, x),
        "ai" => special::ai(x),
        "aip" => special::aip(x),
        "bi" => special::bi(x),
        "bip" => special::bip(x),
        "legendre_p" => special::legendre_p(p1.max(0.0).round() as usize, x),
        "chebyshev_t" => special::chebyshev_t(p1.max(0.0).round() as usize, x),
        "chebyshev_u" => special::chebyshev_u(p1.max(0.0).round() as usize, x),
        "hermite_h" => special::hermite_h(p1.max(0.0).round() as usize, x),
        "hermite_he" => special::hermite_he(p1.max(0.0).round() as usize, x),
        "laguerre_l" => special::laguerre_l(p1.max(0.0).round() as usize, x),
        "laguerre_gen" => special::laguerre_gen(p1.max(0.0).round() as usize, p2, x),
        other => {
            return Err(NumError::InvalidInput(format!(
                "Unknown special function '{other}'"
            )));
        }
    };
    Ok(val)
}

#[pyo3::pymodule]
mod openmath_num {
    use super::*;

    #[pyfunction]
    fn engine_info_json() -> PyResult<String> {
        serde_json::to_string(&engine_info()).map_err(|e| PyValueError::new_err(e.to_string()))
    }

    // -----------------------------------------------------------------------
    // 1. Linear Algebra (GIL released via py.detach)
    // -----------------------------------------------------------------------

    #[pyfunction]
    #[pyo3(signature=(a_bytes, n, b_bytes, residual_tol=1e-6))]
    fn linalg_solve_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        n: usize,
        b_bytes: &[u8],
        residual_tol: f64,
    ) -> PyResult<Py<PyBytes>> {
        let ab = a_bytes.to_vec();
        let bb = b_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let a = Matrix::new(n, n, decode_f64_le(&ab, "A")?)?;
                let b = decode_f64_le(&bb, "b")?;
                let x = linalg::solve(&a, &b, residual_tol)?;
                Ok(encode_f64_le(&x))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, n, b_bytes, k, residual_tol=1e-6))]
    fn linalg_solve_multi_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        n: usize,
        b_bytes: &[u8],
        k: usize,
        residual_tol: f64,
    ) -> PyResult<Py<PyBytes>> {
        let ab = a_bytes.to_vec();
        let bb = b_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let a = Matrix::new(n, n, decode_f64_le(&ab, "A")?)?;
                let b = Matrix::new(n, k, decode_f64_le(&bb, "B")?)?;
                let x = linalg::solve_multi(&a, &b, residual_tol)?;
                Ok(encode_f64_le(&x.data))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, n, b_bytes, residual_tol=1e-6))]
    fn linalg_solve_complex_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        n: usize,
        b_bytes: &[u8],
        residual_tol: f64,
    ) -> PyResult<Py<PyBytes>> {
        let ab = a_bytes.to_vec();
        let bb = b_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let a = ComplexMatrix::new(n, n, decode_c64_le(&ab, "A")?)?;
                let b = decode_c64_le(&bb, "b")?;
                let x = linalg::solve_complex(&a, &b, residual_tol)?;
                Ok(encode_c64_le(&x))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    fn linalg_det_bytes(py: Python<'_>, a_bytes: &[u8], n: usize) -> PyResult<f64> {
        let ab = a_bytes.to_vec();
        py.detach(move || {
            let a = Matrix::new(n, n, decode_f64_le(&ab, "A")?)?;
            linalg::det(&a)
        })
        .map_err(py_err)
    }

    #[pyfunction]
    fn linalg_det_complex_bytes(py: Python<'_>, a_bytes: &[u8], n: usize) -> PyResult<(f64, f64)> {
        let ab = a_bytes.to_vec();
        let c = py
            .detach(move || {
                let a = ComplexMatrix::new(n, n, decode_c64_le(&ab, "A")?)?;
                linalg::det_complex(&a)
            })
            .map_err(py_err)?;
        Ok((c.re, c.im))
    }

    #[pyfunction]
    fn linalg_inv_bytes(py: Python<'_>, a_bytes: &[u8], n: usize) -> PyResult<Py<PyBytes>> {
        let ab = a_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let a = Matrix::new(n, n, decode_f64_le(&ab, "A")?)?;
                let inv = linalg::inv(&a)?;
                Ok(encode_f64_le(&inv.data))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    fn linalg_cholesky_bytes(py: Python<'_>, a_bytes: &[u8], n: usize) -> PyResult<Py<PyBytes>> {
        let ab = a_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let a = Matrix::new(n, n, decode_f64_le(&ab, "A")?)?;
                let l = linalg::cholesky(&a)?;
                Ok(encode_f64_le(&l.data))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, m, n, reduced=true))]
    fn linalg_qr_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        m: usize,
        n: usize,
        reduced: bool,
    ) -> PyResult<Py<PyDict>> {
        let ab = a_bytes.to_vec();
        let res = py
            .detach(move || {
                let a = Matrix::new(m, n, decode_f64_le(&ab, "A")?)?;
                linalg::qr(&a, reduced)
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("q", PyBytes::new(py, &encode_f64_le(&res.q.data)))?;
        d.set_item("q_shape", (res.q.rows, res.q.cols))?;
        d.set_item("r", PyBytes::new(py, &encode_f64_le(&res.r.data)))?;
        d.set_item("r_shape", (res.r.rows, res.r.cols))?;
        Ok(d.unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, m, n, full_matrices=false))]
    fn linalg_svd_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        m: usize,
        n: usize,
        full_matrices: bool,
    ) -> PyResult<Py<PyDict>> {
        let ab = a_bytes.to_vec();
        let res = py
            .detach(move || {
                let a = Matrix::new(m, n, decode_f64_le(&ab, "A")?)?;
                linalg::svd(&a, full_matrices)
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("u", PyBytes::new(py, &encode_f64_le(&res.u.data)))?;
        d.set_item("u_shape", (res.u.rows, res.u.cols))?;
        d.set_item("s", PyBytes::new(py, &encode_f64_le(&res.s)))?;
        d.set_item("vt", PyBytes::new(py, &encode_f64_le(&res.vt.data)))?;
        d.set_item("vt_shape", (res.vt.rows, res.vt.cols))?;
        Ok(d.unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, m, n, b_bytes, rcond=None, require_consistent=false, tol=1e-6))]
    #[allow(clippy::too_many_arguments)]
    fn linalg_lstsq_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        m: usize,
        n: usize,
        b_bytes: &[u8],
        rcond: Option<f64>,
        require_consistent: bool,
        tol: f64,
    ) -> PyResult<Py<PyDict>> {
        let ab = a_bytes.to_vec();
        let bb = b_bytes.to_vec();
        let res = py
            .detach(move || {
                let a = Matrix::new(m, n, decode_f64_le(&ab, "A")?)?;
                let b = decode_f64_le(&bb, "b")?;
                linalg::lstsq(&a, &b, rcond, require_consistent, tol)
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("x", PyBytes::new(py, &encode_f64_le(&res.x)))?;
        d.set_item("residual_norm", res.residual_norm)?;
        d.set_item("max_row_residual", res.max_row_residual)?;
        d.set_item("rank", res.rank)?;
        d.set_item(
            "singular_values",
            PyBytes::new(py, &encode_f64_le(&res.singular_values)),
        )?;
        Ok(d.unbind())
    }

    #[pyfunction]
    fn linalg_eigh_bytes(py: Python<'_>, a_bytes: &[u8], n: usize) -> PyResult<Py<PyDict>> {
        let ab = a_bytes.to_vec();
        let res = py
            .detach(move || {
                let a = Matrix::new(n, n, decode_f64_le(&ab, "A")?)?;
                linalg::eig_symmetric(&a)
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("values", PyBytes::new(py, &encode_f64_le(&res.values)))?;
        d.set_item("vectors", PyBytes::new(py, &encode_f64_le(&res.vectors.data)))?;
        Ok(d.unbind())
    }

    #[pyfunction]
    fn linalg_eig_bytes(py: Python<'_>, a_bytes: &[u8], n: usize) -> PyResult<Py<PyDict>> {
        let ab = a_bytes.to_vec();
        let res = py
            .detach(move || {
                let a = Matrix::new(n, n, decode_f64_le(&ab, "A")?)?;
                linalg::eig_general(&a)
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("values", PyBytes::new(py, &encode_c64_le(&res.values)))?;
        d.set_item("vectors", PyBytes::new(py, &encode_c64_le(&res.vectors.data)))?;
        Ok(d.unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, m, n, kind="2"))]
    fn linalg_cond_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        m: usize,
        n: usize,
        kind: &str,
    ) -> PyResult<f64> {
        let ab = a_bytes.to_vec();
        let ks = kind.to_owned();
        py.detach(move || {
            let a = Matrix::new(m, n, decode_f64_le(&ab, "A")?)?;
            let nk = NormKind::parse(&ks)?;
            linalg::cond(&a, nk)
        })
        .map_err(py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, m, n, tol=None))]
    fn linalg_rank_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        m: usize,
        n: usize,
        tol: Option<f64>,
    ) -> PyResult<usize> {
        let ab = a_bytes.to_vec();
        py.detach(move || {
            let a = Matrix::new(m, n, decode_f64_le(&ab, "A")?)?;
            linalg::rank(&a, tol)
        })
        .map_err(py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, m, n, rcond=None))]
    fn linalg_pinv_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        m: usize,
        n: usize,
        rcond: Option<f64>,
    ) -> PyResult<Py<PyBytes>> {
        let ab = a_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let a = Matrix::new(m, n, decode_f64_le(&ab, "A")?)?;
                let p = linalg::pinv(&a, rcond)?;
                Ok(encode_f64_le(&p.data))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, m, n, kind="fro"))]
    fn linalg_norm_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        m: usize,
        n: usize,
        kind: &str,
    ) -> PyResult<f64> {
        let ab = a_bytes.to_vec();
        let ks = kind.to_owned();
        py.detach(move || {
            let a = Matrix::new(m, n, decode_f64_le(&ab, "A")?)?;
            let nk = NormKind::parse(&ks)?;
            linalg::norm(&a, nk)
        })
        .map_err(py_err)
    }

    // -----------------------------------------------------------------------
    // 2. ODE Solvers (Native Expression GIL-free + Python Callable)
    // -----------------------------------------------------------------------

    #[pyfunction]
    #[pyo3(signature=(rhs_exprs, t0, t1, y0, method="RK45", rtol=1e-6, atol=None, max_step=f64::INFINITY, first_step=None, t_eval=None, max_steps=200_000, events=None, var_names=None))]
    #[allow(clippy::too_many_arguments)]
    fn ode_solve_expr(
        py: Python<'_>,
        rhs_exprs: Vec<String>,
        t0: f64,
        t1: f64,
        y0: Vec<f64>,
        method: &str,
        rtol: f64,
        atol: Option<Vec<f64>>,
        max_step: f64,
        first_step: Option<f64>,
        t_eval: Option<Vec<f64>>,
        max_steps: usize,
        events: Option<Vec<(String, bool, f64)>>,
        var_names: Option<Vec<String>>,
    ) -> PyResult<Py<PyDict>> {
        let method_s = method.to_owned();
        let sol = py
            .detach(move || -> Result<OdeSolution, NumError> {
                let dim = y0.len();
                let vars = match var_names {
                    Some(v) => v,
                    None => {
                        let mut v = Vec::with_capacity(dim + 1);
                        v.push("t".to_owned());
                        if dim == 1 {
                            v.push("y".to_owned());
                        } else {
                            for i in 0..dim {
                                v.push(format!("y{i}"));
                            }
                        }
                        v
                    }
                };
                let compiled = CompiledVectorExpr::compile(&rhs_exprs, &vars)?;
                let m = OdeMethod::parse(&method_s)?;
                let opts = OdeOptions {
                    method: m,
                    rtol,
                    atol: atol.unwrap_or_else(|| vec![1e-9]),
                    max_step,
                    first_step,
                    t_eval,
                    max_steps,
                };
                let ev_specs = events.unwrap_or_default();
                let mut ev_compiled = Vec::with_capacity(ev_specs.len());
                for (expr_s, term, dir) in ev_specs {
                    ev_compiled.push((CompiledExpr::compile(&expr_s, &vars)?, term, dir));
                }
                let mut ev_closures: Vec<(OwnedEventCb, bool, f64)> = ev_compiled
                    .into_iter()
                    .map(|(ce, term, dir)| {
                        let mut e_env = vec![0.0_f64; dim + 1];
                        let mut e_stack = Vec::with_capacity(64);
                        let cb: OwnedEventCb =
                            Box::new(move |t: f64, y: &[f64]| {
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
                let mut env = vec![0.0_f64; dim + 1];
                let mut stack = Vec::with_capacity(64);
                ode::solve_ivp(
                    |t, y| {
                        env[0] = t;
                        env[1..].copy_from_slice(y);
                        compiled.eval_into(&env, &mut stack)
                    },
                    (t0, t1),
                    &y0,
                    &opts,
                    None::<fn(f64, &[f64]) -> Result<Vec<f64>, NumError>>,
                    ev_refs,
                )
            })
            .map_err(py_err)?;
        pack_ode(py, &sol)
    }

    #[pyfunction]
    #[pyo3(signature=(rhs_fn, t0, t1, y0, method="RK45", rtol=1e-6, atol=None, max_step=f64::INFINITY, first_step=None, t_eval=None, max_steps=200_000, jac_fn=None, events=None))]
    #[allow(clippy::too_many_arguments)]
    fn ode_solve_py(
        py: Python<'_>,
        rhs_fn: Py<PyAny>,
        t0: f64,
        t1: f64,
        y0: Vec<f64>,
        method: &str,
        rtol: f64,
        atol: Option<Vec<f64>>,
        max_step: f64,
        first_step: Option<f64>,
        t_eval: Option<Vec<f64>>,
        max_steps: usize,
        jac_fn: Option<Py<PyAny>>,
        events: Option<Vec<(Py<PyAny>, bool, f64)>>,
    ) -> PyResult<Py<PyDict>> {
        let m = OdeMethod::parse(method).map_err(py_err)?;
        let opts = OdeOptions {
            method: m,
            rtol,
            atol: atol.unwrap_or_else(|| vec![1e-9]),
            max_step,
            first_step,
            t_eval,
            max_steps,
        };
        let rhs_bound = rhs_fn.bind(py);
        let jac_bound = jac_fn.as_ref().map(|j| j.bind(py));
        let ev_list = events.unwrap_or_default();
        let mut ev_closures: Vec<(BorrowedEventCb<'_>, bool, f64)> = ev_list
            .iter()
            .map(|(efn, term, dir)| {
                let bound = efn.bind(py);
                let cb: BorrowedEventCb<'_> =
                    Box::new(move |t: f64, y: &[f64]| {
                        let ylist = PyList::new(py, y)
                            .map_err(|e| NumError::InvalidInput(e.to_string()))?;
                        let res = bound
                            .call1((t, ylist))
                            .map_err(|e| NumError::InvalidInput(e.to_string()))?;
                        res.extract::<f64>()
                            .map_err(|e| NumError::InvalidInput(e.to_string()))
                    });
                (cb, *term, *dir)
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

        let jac_cb = jac_bound.map(|jb| {
            move |t: f64, y: &[f64]| -> Result<Vec<f64>, NumError> {
                let ylist =
                    PyList::new(py, y).map_err(|e| NumError::InvalidInput(e.to_string()))?;
                let res = jb
                    .call1((t, ylist))
                    .map_err(|e| NumError::InvalidInput(e.to_string()))?;
                if let Ok(rows) = res.extract::<Vec<Vec<f64>>>() {
                    Ok(rows.into_iter().flatten().collect())
                } else {
                    res.extract::<Vec<f64>>()
                        .map_err(|e| NumError::InvalidInput(e.to_string()))
                }
            }
        });

        let sol = ode::solve_ivp(
            |t, y| {
                let ylist =
                    PyList::new(py, y).map_err(|e| NumError::InvalidInput(e.to_string()))?;
                let res = rhs_bound
                    .call1((t, ylist))
                    .map_err(|e| NumError::InvalidInput(e.to_string()))?;
                res.extract::<Vec<f64>>()
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            },
            (t0, t1),
            &y0,
            &opts,
            jac_cb,
            ev_refs,
        )
        .map_err(py_err)?;
        pack_ode(py, &sol)
    }

    // -----------------------------------------------------------------------
    // 3. Roots & Nonlinear Systems
    // -----------------------------------------------------------------------

    #[pyfunction]
    #[pyo3(signature=(expr, var, a, b, xtol=1e-12, rtol=1e-12, maxiter=200))]
    #[allow(clippy::too_many_arguments)]
    fn brentq_expr(
        py: Python<'_>,
        expr: &str,
        var: &str,
        a: f64,
        b: f64,
        xtol: f64,
        rtol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let es = expr.to_owned();
        let vs = var.to_owned();
        let res = py
            .detach(move || {
                let ce = CompiledExpr::compile(&es, &[vs])?;
                let mut stack = Vec::with_capacity(64);
                roots::brentq(|x| ce.eval_with_stack(&[x], &mut stack), a, b, xtol, rtol, maxiter)
            })
            .map_err(py_err)?;
        pack_root(py, &res)
    }

    #[pyfunction]
    #[pyo3(signature=(fn_py, a, b, xtol=1e-12, rtol=1e-12, maxiter=200))]
    fn brentq_py(
        py: Python<'_>,
        fn_py: Py<PyAny>,
        a: f64,
        b: f64,
        xtol: f64,
        rtol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let bound = fn_py.bind(py);
        let res = roots::brentq(
            |x| {
                bound
                    .call1((x,))
                    .and_then(|r| r.extract::<f64>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            },
            a,
            b,
            xtol,
            rtol,
            maxiter,
        )
        .map_err(py_err)?;
        pack_root(py, &res)
    }

    #[pyfunction]
    #[pyo3(signature=(fn_py, a, b, xtol=1e-12, rtol=1e-12, maxiter=200))]
    fn bisect_py(
        py: Python<'_>,
        fn_py: Py<PyAny>,
        a: f64,
        b: f64,
        xtol: f64,
        rtol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let bound = fn_py.bind(py);
        let res = roots::bisect(
            |x| {
                bound
                    .call1((x,))
                    .and_then(|r| r.extract::<f64>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            },
            a,
            b,
            xtol,
            rtol,
            maxiter,
        )
        .map_err(py_err)?;
        pack_root(py, &res)
    }

    #[pyfunction]
    #[pyo3(signature=(fn_py, x0, df_py=None, tol=1e-12, maxiter=100))]
    fn newton_py(
        py: Python<'_>,
        fn_py: Py<PyAny>,
        x0: f64,
        df_py: Option<Py<PyAny>>,
        tol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let fb = fn_py.bind(py);
        let dfb = df_py.as_ref().map(|d| d.bind(py));
        let df_cb = dfb.map(|b| {
            move |x: f64| {
                b.call1((x,))
                    .and_then(|r| r.extract::<f64>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            }
        });
        let res = roots::newton(
            |x| {
                fb.call1((x,))
                    .and_then(|r| r.extract::<f64>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            },
            df_cb,
            x0,
            tol,
            maxiter,
        )
        .map_err(py_err)?;
        pack_root(py, &res)
    }

    #[pyfunction]
    #[pyo3(signature=(fn_py, x0, df_py=None, d2f_py=None, tol=1e-12, maxiter=100))]
    fn halley_py(
        py: Python<'_>,
        fn_py: Py<PyAny>,
        x0: f64,
        df_py: Option<Py<PyAny>>,
        d2f_py: Option<Py<PyAny>>,
        tol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let fb = fn_py.bind(py);
        let dfb = df_py.as_ref().map(|d| d.bind(py));
        let d2fb = d2f_py.as_ref().map(|d| d.bind(py));
        let df_cb = dfb.map(|b| {
            move |x: f64| {
                b.call1((x,))
                    .and_then(|r| r.extract::<f64>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            }
        });
        let d2f_cb = d2fb.map(|b| {
            move |x: f64| {
                b.call1((x,))
                    .and_then(|r| r.extract::<f64>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            }
        });
        let res = roots::halley(
            |x| {
                fb.call1((x,))
                    .and_then(|r| r.extract::<f64>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            },
            df_cb,
            d2f_cb,
            x0,
            tol,
            maxiter,
        )
        .map_err(py_err)?;
        pack_root(py, &res)
    }

    #[pyfunction]
    fn poly_roots_bytes(py: Python<'_>, coeffs_bytes: &[u8]) -> PyResult<Py<PyBytes>> {
        let cb = coeffs_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let c = decode_f64_le(&cb, "coeffs")?;
                let r = roots::poly_roots(&c)?;
                Ok(encode_c64_le(&r))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(exprs, vars, x0, tol=1e-10, maxiter=500))]
    fn hybr_expr(
        py: Python<'_>,
        exprs: Vec<String>,
        vars: Vec<String>,
        x0: Vec<f64>,
        tol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let res = py
            .detach(move || {
                let sys = CompiledVectorExpr::compile(&exprs, &vars)?;
                let mut stack = Vec::with_capacity(64);
                roots::hybr(|x| sys.eval_into(x, &mut stack), &x0, tol, maxiter)
            })
            .map_err(py_err)?;
        pack_multi_root(py, &res)
    }

    #[pyfunction]
    #[pyo3(signature=(fn_py, x0, tol=1e-10, maxiter=500))]
    fn hybr_py(
        py: Python<'_>,
        fn_py: Py<PyAny>,
        x0: Vec<f64>,
        tol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let fb = fn_py.bind(py);
        let res = roots::hybr(
            |x| {
                let xl = PyList::new(py, x).map_err(|e| NumError::InvalidInput(e.to_string()))?;
                fb.call1((xl,))
                    .and_then(|r| r.extract::<Vec<f64>>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            },
            &x0,
            tol,
            maxiter,
        )
        .map_err(py_err)?;
        pack_multi_root(py, &res)
    }

    #[pyfunction]
    #[pyo3(signature=(exprs, vars, x0, ftol=1e-10, xtol=1e-10, gtol=1e-10, maxiter=500))]
    #[allow(clippy::too_many_arguments)]
    fn lm_expr(
        py: Python<'_>,
        exprs: Vec<String>,
        vars: Vec<String>,
        x0: Vec<f64>,
        ftol: f64,
        xtol: f64,
        gtol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let opts = LmOptions {
            ftol,
            xtol,
            gtol,
            maxiter,
        };
        let res = py
            .detach(move || {
                let sys = CompiledVectorExpr::compile(&exprs, &vars)?;
                let mut stack = Vec::with_capacity(64);
                roots::levenberg_marquardt(|x| sys.eval_into(x, &mut stack), &x0, &opts)
            })
            .map_err(py_err)?;
        pack_multi_root(py, &res)
    }

    #[pyfunction]
    #[pyo3(signature=(fn_py, x0, ftol=1e-10, xtol=1e-10, gtol=1e-10, maxiter=500))]
    fn lm_py(
        py: Python<'_>,
        fn_py: Py<PyAny>,
        x0: Vec<f64>,
        ftol: f64,
        xtol: f64,
        gtol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let fb = fn_py.bind(py);
        let opts = LmOptions {
            ftol,
            xtol,
            gtol,
            maxiter,
        };
        let res = roots::levenberg_marquardt(
            |x| {
                let xl = PyList::new(py, x).map_err(|e| NumError::InvalidInput(e.to_string()))?;
                fb.call1((xl,))
                    .and_then(|r| r.extract::<Vec<f64>>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            },
            &x0,
            &opts,
        )
        .map_err(py_err)?;
        pack_multi_root(py, &res)
    }

    // -----------------------------------------------------------------------
    // 4. Optimization (Nelder-Mead, L-BFGS-B, SLSQP)
    // -----------------------------------------------------------------------

    #[pyfunction]
    #[pyo3(signature=(expr, vars, x0, method="L-BFGS-B", bounds=None, eq_exprs=None, ineq_exprs=None, ftol=1e-11, xtol=1e-10, gtol=1e-9, constraint_tol=1e-7, maxiter=1000))]
    #[allow(clippy::too_many_arguments)]
    fn minimize_expr(
        py: Python<'_>,
        expr: &str,
        vars: Vec<String>,
        x0: Vec<f64>,
        method: &str,
        bounds: Option<Vec<(f64, f64)>>,
        eq_exprs: Option<Vec<String>>,
        ineq_exprs: Option<Vec<String>>,
        ftol: f64,
        xtol: f64,
        gtol: f64,
        constraint_tol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let es = expr.to_owned();
        let ms = method.to_owned();
        let opts = OptimizeOptions {
            ftol,
            xtol,
            gtol,
            constraint_tol,
            maxiter,
        };
        let res = py
            .detach(move || -> Result<OptimizeResult, NumError> {
                let obj = CompiledExpr::compile(&es, &vars)?;
                let mut stack = Vec::with_capacity(64);
                match ms.trim().to_ascii_lowercase().as_str() {
                    "nelder-mead" | "nelder_mead" => {
                        optimize::nelder_mead(|x| obj.eval_with_stack(x, &mut stack), &x0, &opts)
                    }
                    "slsqp" => {
                        let eq_c = CompiledVectorExpr::compile(&eq_exprs.unwrap_or_default(), &vars)?;
                        let ineq_c =
                            CompiledVectorExpr::compile(&ineq_exprs.unwrap_or_default(), &vars)?;
                        let mut s1 = Vec::with_capacity(64);
                        let mut s2 = Vec::with_capacity(64);
                        optimize::slsqp(
                            |x| obj.eval_with_stack(x, &mut stack),
                            &x0,
                            bounds.as_deref(),
                            |x| eq_c.eval_into(x, &mut s1),
                            |x| ineq_c.eval_into(x, &mut s2),
                            &opts,
                        )
                    }
                    "" | "l-bfgs-b" | "l_bfgs_b" | "lbfgsb" | "bfgs" => optimize::l_bfgs_b(
                        |x| obj.eval_with_stack(x, &mut stack),
                        None::<fn(&[f64]) -> Result<Vec<f64>, NumError>>,
                        &x0,
                        bounds.as_deref(),
                        &opts,
                    ),
                    other => Err(NumError::InvalidInput(format!(
                        "Unknown optimize method '{other}'"
                    ))),
                }
            })
            .map_err(py_err)?;
        pack_opt(py, &res)
    }

    #[pyfunction]
    #[pyo3(signature=(fn_py, x0, method="L-BFGS-B", bounds=None, eq_fn=None, ineq_fn=None, ftol=1e-11, xtol=1e-10, gtol=1e-9, constraint_tol=1e-7, maxiter=1000))]
    #[allow(clippy::too_many_arguments)]
    fn minimize_py(
        py: Python<'_>,
        fn_py: Py<PyAny>,
        x0: Vec<f64>,
        method: &str,
        bounds: Option<Vec<(f64, f64)>>,
        eq_fn: Option<Py<PyAny>>,
        ineq_fn: Option<Py<PyAny>>,
        ftol: f64,
        xtol: f64,
        gtol: f64,
        constraint_tol: f64,
        maxiter: usize,
    ) -> PyResult<Py<PyDict>> {
        let fb = fn_py.bind(py);
        let eqb = eq_fn.as_ref().map(|e| e.bind(py));
        let ineqb = ineq_fn.as_ref().map(|e| e.bind(py));
        let opts = OptimizeOptions {
            ftol,
            xtol,
            gtol,
            constraint_tol,
            maxiter,
        };
        let eval_f = |x: &[f64]| -> Result<f64, NumError> {
            let xl = PyList::new(py, x).map_err(|e| NumError::InvalidInput(e.to_string()))?;
            fb.call1((xl,))
                .and_then(|r| r.extract::<f64>())
                .map_err(|e| NumError::InvalidInput(e.to_string()))
        };
        let res = match method.trim().to_ascii_lowercase().as_str() {
            "nelder-mead" | "nelder_mead" => optimize::nelder_mead(eval_f, &x0, &opts),
            "slsqp" => optimize::slsqp(
                eval_f,
                &x0,
                bounds.as_deref(),
                |x| {
                    if let Some(eb) = eqb {
                        let xl =
                            PyList::new(py, x).map_err(|e| NumError::InvalidInput(e.to_string()))?;
                        eb.call1((xl,))
                            .and_then(|r| r.extract::<Vec<f64>>())
                            .map_err(|e| NumError::InvalidInput(e.to_string()))
                    } else {
                        Ok(Vec::new())
                    }
                },
                |x| {
                    if let Some(ib) = ineqb {
                        let xl =
                            PyList::new(py, x).map_err(|e| NumError::InvalidInput(e.to_string()))?;
                        ib.call1((xl,))
                            .and_then(|r| r.extract::<Vec<f64>>())
                            .map_err(|e| NumError::InvalidInput(e.to_string()))
                    } else {
                        Ok(Vec::new())
                    }
                },
                &opts,
            ),
            "" | "l-bfgs-b" | "l_bfgs_b" | "lbfgsb" | "bfgs" => optimize::l_bfgs_b(
                eval_f,
                None::<fn(&[f64]) -> Result<Vec<f64>, NumError>>,
                &x0,
                bounds.as_deref(),
                &opts,
            ),
            other => Err(NumError::InvalidInput(format!(
                "Unknown optimize method '{other}'"
            ))),
        }
        .map_err(py_err)?;
        pack_opt(py, &res)
    }

    // -----------------------------------------------------------------------
    // 5. Integration (quad, dblquad, trapezoid, simpson)
    // -----------------------------------------------------------------------

    #[pyfunction]
    #[pyo3(signature=(expr, var, a, b, epsabs=1.49e-8, epsrel=1.49e-8, limit=200, rule="g10k21", points=None))]
    #[allow(clippy::too_many_arguments)]
    fn quad_expr(
        py: Python<'_>,
        expr: &str,
        var: &str,
        a: f64,
        b: f64,
        epsabs: f64,
        epsrel: f64,
        limit: usize,
        rule: &str,
        points: Option<Vec<f64>>,
    ) -> PyResult<Py<PyDict>> {
        let es = expr.to_owned();
        let vs = var.to_owned();
        let rs = rule.to_owned();
        let res = py
            .detach(move || {
                let ce = CompiledExpr::compile(&es, &[vs])?;
                let r = QuadRule::parse(&rs)?;
                let opts = QuadOptions {
                    epsabs,
                    epsrel,
                    limit,
                    rule: r,
                    points: points.unwrap_or_default(),
                };
                let mut stack = Vec::with_capacity(64);
                integrate::quad(|x| ce.eval_with_stack(&[x], &mut stack), a, b, &opts)
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("value", res.value)?;
        d.set_item("abserr", res.abserr)?;
        d.set_item("neval", res.neval)?;
        d.set_item("subdivisions", res.subdivisions)?;
        Ok(d.unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(fn_py, a, b, epsabs=1.49e-8, epsrel=1.49e-8, limit=200, rule="g10k21", points=None))]
    #[allow(clippy::too_many_arguments)]
    fn quad_py(
        py: Python<'_>,
        fn_py: Py<PyAny>,
        a: f64,
        b: f64,
        epsabs: f64,
        epsrel: f64,
        limit: usize,
        rule: &str,
        points: Option<Vec<f64>>,
    ) -> PyResult<Py<PyDict>> {
        let fb = fn_py.bind(py);
        let r = QuadRule::parse(rule).map_err(py_err)?;
        let opts = QuadOptions {
            epsabs,
            epsrel,
            limit,
            rule: r,
            points: points.unwrap_or_default(),
        };
        let res = integrate::quad(
            |x| {
                fb.call1((x,))
                    .and_then(|v| v.extract::<f64>())
                    .map_err(|e| NumError::InvalidInput(e.to_string()))
            },
            a,
            b,
            &opts,
        )
        .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("value", res.value)?;
        d.set_item("abserr", res.abserr)?;
        d.set_item("neval", res.neval)?;
        d.set_item("subdivisions", res.subdivisions)?;
        Ok(d.unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(expr, x_var, y_var, a, b, y_lo_expr, y_hi_expr, epsabs=1.49e-8, epsrel=1.49e-8, limit=100))]
    #[allow(clippy::too_many_arguments)]
    fn dblquad_expr(
        py: Python<'_>,
        expr: &str,
        x_var: &str,
        y_var: &str,
        a: f64,
        b: f64,
        y_lo_expr: &str,
        y_hi_expr: &str,
        epsabs: f64,
        epsrel: f64,
        limit: usize,
    ) -> PyResult<Py<PyDict>> {
        let es = expr.to_owned();
        let xv = x_var.to_owned();
        let yv = y_var.to_owned();
        let lo_s = y_lo_expr.to_owned();
        let hi_s = y_hi_expr.to_owned();
        let res = py
            .detach(move || {
                let ce = CompiledExpr::compile(&es, &[xv.clone(), yv])?;
                let c_lo = CompiledExpr::compile(&lo_s, std::slice::from_ref(&xv))?;
                let c_hi = CompiledExpr::compile(&hi_s, &[xv])?;
                let opts = QuadOptions {
                    epsabs,
                    epsrel,
                    limit,
                    rule: QuadRule::G10K21,
                    points: Vec::new(),
                };
                let mut s_f = Vec::with_capacity(64);
                let mut s_lo = Vec::with_capacity(32);
                let mut s_hi = Vec::with_capacity(32);
                integrate::dblquad(
                    |x, y| ce.eval_with_stack(&[x, y], &mut s_f),
                    a,
                    b,
                    |x| c_lo.eval_with_stack(&[x], &mut s_lo).unwrap_or(f64::NAN),
                    |x| c_hi.eval_with_stack(&[x], &mut s_hi).unwrap_or(f64::NAN),
                    &opts,
                )
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("value", res.value)?;
        d.set_item("abserr", res.abserr)?;
        d.set_item("neval", res.neval)?;
        Ok(d.unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(y_bytes, x_bytes=None, dx=1.0))]
    fn trapezoid_bytes(
        py: Python<'_>,
        y_bytes: &[u8],
        x_bytes: Option<&[u8]>,
        dx: f64,
    ) -> PyResult<f64> {
        let yb = y_bytes.to_vec();
        let xb = x_bytes.map(|b| b.to_vec());
        py.detach(move || {
            let y = decode_f64_le(&yb, "y")?;
            let x = match xb {
                Some(b) => Some(decode_f64_le(&b, "x")?),
                None => None,
            };
            integrate::trapezoid(&y, x.as_deref(), dx)
        })
        .map_err(py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(y_bytes, x_bytes=None, dx=1.0))]
    fn simpson_bytes(
        py: Python<'_>,
        y_bytes: &[u8],
        x_bytes: Option<&[u8]>,
        dx: f64,
    ) -> PyResult<f64> {
        let yb = y_bytes.to_vec();
        let xb = x_bytes.map(|b| b.to_vec());
        py.detach(move || {
            let y = decode_f64_le(&yb, "y")?;
            let x = match xb {
                Some(b) => Some(decode_f64_le(&b, "x")?),
                None => None,
            };
            integrate::simpson(&y, x.as_deref(), dx)
        })
        .map_err(py_err)
    }

    // -----------------------------------------------------------------------
    // 6. Interpolation (Linear, CubicSpline, PCHIP, Akima, 2D Bilinear/Bicubic)
    // -----------------------------------------------------------------------

    #[pyfunction]
    #[pyo3(signature=(kind, x_bytes, y_bytes, xq_bytes, bc="not-a-knot", bc_left=0.0, bc_right=0.0, deriv=0, extrapolate=true))]
    #[allow(clippy::too_many_arguments)]
    fn interp1d_bytes(
        py: Python<'_>,
        kind: &str,
        x_bytes: &[u8],
        y_bytes: &[u8],
        xq_bytes: &[u8],
        bc: &str,
        bc_left: f64,
        bc_right: f64,
        deriv: usize,
        extrapolate: bool,
    ) -> PyResult<Py<PyBytes>> {
        let ks = kind.to_owned();
        let bcs = bc.to_owned();
        let xb = x_bytes.to_vec();
        let yb = y_bytes.to_vec();
        let xqb = xq_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let x = decode_f64_le(&xb, "x")?;
                let y = decode_f64_le(&yb, "y")?;
                let xq = decode_f64_le(&xqb, "xq")?;
                let vals = match ks.trim().to_ascii_lowercase().as_str() {
                    "linear" => Linear1D::new(x, y, extrapolate)?.eval_many(&xq),
                    "pchip" => {
                        let sp = interp::pchip(&x, &y)?;
                        if deriv == 0 {
                            sp.eval_many(&xq)
                        } else {
                            xq.iter().map(|&t| sp.derivative(deriv, t)).collect()
                        }
                    }
                    "akima" => {
                        let sp = interp::akima(&x, &y, false)?;
                        if deriv == 0 {
                            sp.eval_many(&xq)
                        } else {
                            xq.iter().map(|&t| sp.derivative(deriv, t)).collect()
                        }
                    }
                    "makima" => {
                        let sp = interp::akima(&x, &y, true)?;
                        if deriv == 0 {
                            sp.eval_many(&xq)
                        } else {
                            xq.iter().map(|&t| sp.derivative(deriv, t)).collect()
                        }
                    }
                    "" | "cubic" | "cspline" | "cubic_spline" => {
                        let boundary = SplineBoundary::parse(&bcs, bc_left, bc_right)?;
                        let sp = interp::cubic_spline(&x, &y, boundary)?;
                        if deriv == 0 {
                            sp.eval_many(&xq)
                        } else {
                            xq.iter().map(|&t| sp.derivative(deriv, t)).collect()
                        }
                    }
                    other => {
                        return Err(NumError::InvalidInput(format!(
                            "Unknown interp1d kind '{other}'"
                        )));
                    }
                };
                Ok(encode_f64_le(&vals))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(x_bytes, y_bytes, a, b, bc="not-a-knot", bc_left=0.0, bc_right=0.0))]
    #[allow(clippy::too_many_arguments)]
    fn spline_integrate_bytes(
        py: Python<'_>,
        x_bytes: &[u8],
        y_bytes: &[u8],
        a: f64,
        b: f64,
        bc: &str,
        bc_left: f64,
        bc_right: f64,
    ) -> PyResult<f64> {
        let xb = x_bytes.to_vec();
        let yb = y_bytes.to_vec();
        let bcs = bc.to_owned();
        py.detach(move || {
            let x = decode_f64_le(&xb, "x")?;
            let y = decode_f64_le(&yb, "y")?;
            let boundary = SplineBoundary::parse(&bcs, bc_left, bc_right)?;
            let sp = interp::cubic_spline(&x, &y, boundary)?;
            Ok(sp.integrate(a, b))
        })
        .map_err(py_err)
    }

    #[pyfunction]
    fn interp2d_bytes(
        py: Python<'_>,
        kind: &str,
        xs_bytes: &[u8],
        ys_bytes: &[u8],
        z_bytes: &[u8],
        xq_bytes: &[u8],
        yq_bytes: &[u8],
    ) -> PyResult<Py<PyBytes>> {
        let ks = kind.to_owned();
        let xsb = xs_bytes.to_vec();
        let ysb = ys_bytes.to_vec();
        let zb = z_bytes.to_vec();
        let xqb = xq_bytes.to_vec();
        let yqb = yq_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let xs = decode_f64_le(&xsb, "xs")?;
                let ys = decode_f64_le(&ysb, "ys")?;
                let z = decode_f64_le(&zb, "z")?;
                let xq = decode_f64_le(&xqb, "xq")?;
                let yq = decode_f64_le(&yqb, "yq")?;
                if xq.len() != yq.len() {
                    return Err(NumError::InvalidInput(
                        "interp2d xq and yq must have equal length".to_owned(),
                    ));
                }
                let mut res = Vec::with_capacity(xq.len());
                match ks.trim().to_ascii_lowercase().as_str() {
                    "bilinear" | "linear" => {
                        let grid = Bilinear2D::new(xs, ys, z)?;
                        for (&x, &y) in xq.iter().zip(yq.iter()) {
                            res.push(grid.eval(x, y));
                        }
                    }
                    "bicubic" | "cubic" => {
                        let grid = Bicubic2D::new(xs, ys, &z)?;
                        for (&x, &y) in xq.iter().zip(yq.iter()) {
                            res.push(grid.eval(x, y)?);
                        }
                    }
                    other => {
                        return Err(NumError::InvalidInput(format!(
                            "Unknown interp2d kind '{other}'"
                        )));
                    }
                }
                Ok(encode_f64_le(&res))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    // -----------------------------------------------------------------------
    // 7. FFT / IFFT / RFFT / IRFFT / FFT2 / DCT / Convolve
    // -----------------------------------------------------------------------

    #[pyfunction]
    fn fft_bytes(py: Python<'_>, data_bytes: &[u8]) -> PyResult<Py<PyBytes>> {
        let db = data_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let c = decode_c64_le(&db, "fft_in")?;
                Ok(encode_c64_le(&fft::fft(&c)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    fn ifft_bytes(py: Python<'_>, data_bytes: &[u8]) -> PyResult<Py<PyBytes>> {
        let db = data_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let c = decode_c64_le(&db, "ifft_in")?;
                Ok(encode_c64_le(&fft::ifft(&c)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    fn rfft_bytes(py: Python<'_>, data_bytes: &[u8]) -> PyResult<Py<PyBytes>> {
        let db = data_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let x = decode_f64_le(&db, "rfft_in")?;
                Ok(encode_c64_le(&fft::rfft(&x)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(data_bytes, n=None))]
    fn irfft_bytes(py: Python<'_>, data_bytes: &[u8], n: Option<usize>) -> PyResult<Py<PyBytes>> {
        let db = data_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let c = decode_c64_le(&db, "irfft_in")?;
                Ok(encode_f64_le(&fft::irfft(&c, n)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    fn fft2_bytes(
        py: Python<'_>,
        data_bytes: &[u8],
        rows: usize,
        cols: usize,
    ) -> PyResult<Py<PyBytes>> {
        let db = data_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let c = decode_c64_le(&db, "fft2_in")?;
                Ok(encode_c64_le(&fft::fft2(&c, rows, cols)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    fn ifft2_bytes(
        py: Python<'_>,
        data_bytes: &[u8],
        rows: usize,
        cols: usize,
    ) -> PyResult<Py<PyBytes>> {
        let db = data_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let c = decode_c64_le(&db, "ifft2_in")?;
                Ok(encode_c64_le(&fft::ifft2(&c, rows, cols)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(data_bytes, ortho=false))]
    fn dct_bytes(py: Python<'_>, data_bytes: &[u8], ortho: bool) -> PyResult<Py<PyBytes>> {
        let db = data_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let x = decode_f64_le(&db, "dct_in")?;
                Ok(encode_f64_le(&fft::dct(&x, ortho)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(data_bytes, ortho=false))]
    fn idct_bytes(py: Python<'_>, data_bytes: &[u8], ortho: bool) -> PyResult<Py<PyBytes>> {
        let db = data_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let x = decode_f64_le(&db, "idct_in")?;
                Ok(encode_f64_le(&fft::idct(&x, ortho)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(a_bytes, b_bytes, mode="full"))]
    fn convolve_bytes(
        py: Python<'_>,
        a_bytes: &[u8],
        b_bytes: &[u8],
        mode: &str,
    ) -> PyResult<Py<PyBytes>> {
        let ab = a_bytes.to_vec();
        let bb = b_bytes.to_vec();
        let ms = mode.to_owned();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let a = decode_f64_le(&ab, "a")?;
                let b = decode_f64_le(&bb, "b")?;
                let cm = ConvolveMode::parse(&ms)?;
                Ok(encode_f64_le(&fft::convolve(&a, &b, cm)?))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    // -----------------------------------------------------------------------
    // 8. Special Functions (Scalar & Vectorized GIL-free)
    // -----------------------------------------------------------------------

    #[pyfunction]
    #[pyo3(signature=(name, x, param=0.0, param2=0.0))]
    fn special_scalar(name: &str, x: f64, param: f64, param2: f64) -> PyResult<f64> {
        eval_special_single(name, x, param, param2).map_err(py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(name, x_bytes, param=0.0, param2=0.0))]
    fn special_array_bytes(
        py: Python<'_>,
        name: &str,
        x_bytes: &[u8],
        param: f64,
        param2: f64,
    ) -> PyResult<Py<PyBytes>> {
        let ns = name.to_owned();
        let xb = x_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let xs = decode_f64_le(&xb, "x")?;
                let mut vals = Vec::with_capacity(xs.len());
                for x in xs {
                    vals.push(eval_special_single(&ns, x, param, param2)?);
                }
                Ok(encode_f64_le(&vals))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    fn airy_scalar(x: f64) -> (f64, f64, f64, f64) {
        special::airy(x)
    }

    // -----------------------------------------------------------------------
    // 9. Probability Distributions & Descriptive/Regression Statistics
    // -----------------------------------------------------------------------

    #[pyfunction]
    fn dist_scalar(dist_json: &str, op: &str, x: f64) -> PyResult<f64> {
        let dist: Distribution =
            serde_json::from_str(dist_json).map_err(|e| PyValueError::new_err(e.to_string()))?;
        let res = match op {
            "pdf" | "pmf" => dist.pdf(x),
            "cdf" => dist.cdf(x),
            "sf" => dist.sf(x),
            "ppf" => dist.ppf(x),
            "mean" => dist.mean(),
            "var" => dist.var(),
            other => Err(NumError::InvalidInput(format!("Unknown dist op '{other}'"))),
        }
        .map_err(py_err)?;
        Ok(res)
    }

    #[pyfunction]
    fn dist_array_bytes(
        py: Python<'_>,
        dist_json: &str,
        op: &str,
        x_bytes: &[u8],
    ) -> PyResult<Py<PyBytes>> {
        let dj = dist_json.to_owned();
        let ops = op.to_owned();
        let xb = x_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let dist: Distribution = serde_json::from_str(&dj)
                    .map_err(|e| NumError::InvalidInput(e.to_string()))?;
                dist.validate()?;
                let xs = decode_f64_le(&xb, "x")?;
                let mut res = Vec::with_capacity(xs.len());
                for x in xs {
                    let v = match ops.as_str() {
                        "pdf" | "pmf" => dist.pdf(x)?,
                        "cdf" => dist.cdf(x)?,
                        "sf" => dist.sf(x)?,
                        "ppf" => dist.ppf(x)?,
                        other => {
                            return Err(NumError::InvalidInput(format!(
                                "Unknown dist op '{other}'"
                            )));
                        }
                    };
                    res.push(v);
                }
                Ok(encode_f64_le(&res))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(x_bytes, ddof=1))]
    fn stats_describe_bytes(py: Python<'_>, x_bytes: &[u8], ddof: usize) -> PyResult<Py<PyDict>> {
        let xb = x_bytes.to_vec();
        let (m, v, s, med) = py
            .detach(move || -> Result<(f64, f64, f64, f64), NumError> {
                let x = decode_f64_le(&xb, "x")?;
                Ok((
                    stats::mean(&x)?,
                    stats::variance(&x, ddof)?,
                    stats::std_dev(&x, ddof)?,
                    stats::median(&x)?,
                ))
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("mean", m)?;
        d.set_item("var", v)?;
        d.set_item("std", s)?;
        d.set_item("median", med)?;
        Ok(d.unbind())
    }

    #[pyfunction]
    fn stats_quantile_bytes(py: Python<'_>, x_bytes: &[u8], q: f64) -> PyResult<f64> {
        let xb = x_bytes.to_vec();
        py.detach(move || {
            let x = decode_f64_le(&xb, "x")?;
            stats::quantile(&x, q)
        })
        .map_err(py_err)
    }

    #[pyfunction]
    fn stats_pearsonr_bytes(
        py: Python<'_>,
        x_bytes: &[u8],
        y_bytes: &[u8],
    ) -> PyResult<(f64, f64)> {
        let xb = x_bytes.to_vec();
        let yb = y_bytes.to_vec();
        py.detach(move || {
            let x = decode_f64_le(&xb, "x")?;
            let y = decode_f64_le(&yb, "y")?;
            stats::pearsonr(&x, &y)
        })
        .map_err(py_err)
    }

    #[pyfunction]
    fn stats_linregress_bytes(
        py: Python<'_>,
        x_bytes: &[u8],
        y_bytes: &[u8],
    ) -> PyResult<Py<PyDict>> {
        let xb = x_bytes.to_vec();
        let yb = y_bytes.to_vec();
        let r = py
            .detach(move || {
                let x = decode_f64_le(&xb, "x")?;
                let y = decode_f64_le(&yb, "y")?;
                stats::linregress(&x, &y)
            })
            .map_err(py_err)?;
        let d = PyDict::new(py);
        d.set_item("slope", r.slope)?;
        d.set_item("intercept", r.intercept)?;
        d.set_item("r_value", r.r_value)?;
        d.set_item("p_value", r.p_value)?;
        d.set_item("std_err", r.std_err)?;
        d.set_item("intercept_stderr", r.intercept_stderr)?;
        Ok(d.unbind())
    }

    #[pyfunction]
    fn stats_polyfit_bytes(
        py: Python<'_>,
        x_bytes: &[u8],
        y_bytes: &[u8],
        deg: usize,
    ) -> PyResult<Py<PyBytes>> {
        let xb = x_bytes.to_vec();
        let yb = y_bytes.to_vec();
        let out = py
            .detach(move || -> Result<Vec<u8>, NumError> {
                let x = decode_f64_le(&xb, "x")?;
                let y = decode_f64_le(&yb, "y")?;
                let c = stats::polyfit(&x, &y, deg)?;
                Ok(encode_f64_le(&c))
            })
            .map_err(py_err)?;
        Ok(PyBytes::new(py, &out).unbind())
    }
}

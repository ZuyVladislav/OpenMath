use std::collections::BTreeMap;

use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::PyDict,
};

use crate::{
    api_cancel, api_coeffs, api_collect, api_diff, api_eval_float, api_evaluate_symbolic,
    api_expand, api_factor, api_fourier, api_integrate, api_invfourier, api_invlaplace,
    api_invztrans, api_laplace, api_limit, api_matrix_det, api_matrix_eigenvals, api_matrix_inv,
    api_matrix_rref, api_matrix_solve, api_parfrac, api_rewrite, api_series, api_simplify,
    api_solve, api_solve_system, api_to_latex, api_ztrans, engine_info_json,
};

fn to_py_err(e: crate::CasError) -> PyErr {
    PyValueError::new_err(e.to_string())
}

#[pyo3::pymodule]
mod openmath_cas {
    use super::*;

    #[pyfunction]
    fn engine_info() -> PyResult<String> {
        Ok(engine_info_json())
    }

    #[pyfunction]
    #[pyo3(signature=(expr, modifiers=None, env_json=None, mathcad_mode=false))]
    fn evaluate_symbolic(
        py: Python<'_>,
        expr: &str,
        modifiers: Option<Vec<String>>,
        env_json: Option<&str>,
        mathcad_mode: bool,
    ) -> PyResult<Py<PyDict>> {
        let expr_owned = expr.to_owned();
        let env_map: Option<BTreeMap<String, String>> = match env_json {
            Some(j) if !j.trim().is_empty() => {
                let parsed: BTreeMap<String, String> = serde_json::from_str(j)
                    .map_err(|e| PyValueError::new_err(format!("Invalid env_json: {e}")))?;
                Some(parsed)
            }
            _ => None,
        };
        let out = py
            .detach(|| {
                api_evaluate_symbolic(
                    &expr_owned,
                    modifiers.as_deref(),
                    env_map.as_ref(),
                    mathcad_mode,
                )
            })
            .map_err(to_py_err)?;

        let d = PyDict::new(py);
        d.set_item("result_str", out.result_str)?;
        d.set_item("mathcad_str", out.mathcad_str)?;
        d.set_item("latex", out.latex)?;
        d.set_item("numeric_json", out.numeric_json)?;
        d.set_item("is_empty_list", out.is_empty_list)?;
        d.set_item("is_list", out.is_list)?;
        d.set_item("is_matrix", out.is_matrix)?;
        d.set_item("backend", out.backend)?;
        Ok(d.unbind())
    }

    #[pyfunction]
    #[pyo3(signature=(expr, assumptions=None))]
    fn simplify(py: Python<'_>, expr: &str, assumptions: Option<Vec<String>>) -> PyResult<String> {
        let owned = expr.to_owned();
        py.detach(|| api_simplify(&owned, assumptions.as_deref()))
            .map_err(to_py_err)
    }

    #[pyfunction]
    fn expand(py: Python<'_>, expr: &str) -> PyResult<String> {
        let owned = expr.to_owned();
        py.detach(|| api_expand(&owned)).map_err(to_py_err)
    }

    #[pyfunction]
    fn factor(py: Python<'_>, expr: &str) -> PyResult<String> {
        let owned = expr.to_owned();
        py.detach(|| api_factor(&owned)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, var="x"))]
    fn collect(py: Python<'_>, expr: &str, var: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let v = var.to_owned();
        py.detach(|| api_collect(&e, &v)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, var="x"))]
    fn coeffs(py: Python<'_>, expr: &str, var: &str) -> PyResult<Vec<String>> {
        let e = expr.to_owned();
        let v = var.to_owned();
        py.detach(|| api_coeffs(&e, &v)).map_err(to_py_err)
    }

    #[pyfunction]
    fn cancel(py: Python<'_>, expr: &str) -> PyResult<String> {
        let owned = expr.to_owned();
        py.detach(|| api_cancel(&owned)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, var="s"))]
    fn parfrac(py: Python<'_>, expr: &str, var: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let v = var.to_owned();
        py.detach(|| api_parfrac(&e, &v)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, target="exp"))]
    fn rewrite(py: Python<'_>, expr: &str, target: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let t = target.to_owned();
        py.detach(|| api_rewrite(&e, &t)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, var="x", order=1))]
    fn diff(py: Python<'_>, expr: &str, var: &str, order: u32) -> PyResult<String> {
        let e = expr.to_owned();
        let v = var.to_owned();
        py.detach(|| api_diff(&e, &v, order)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, var="x", lower=None, upper=None, assumptions=None))]
    fn integrate(
        py: Python<'_>,
        expr: &str,
        var: &str,
        lower: Option<&str>,
        upper: Option<&str>,
        assumptions: Option<Vec<String>>,
    ) -> PyResult<String> {
        let e = expr.to_owned();
        let v = var.to_owned();
        let lo = lower.map(ToOwned::to_owned);
        let hi = upper.map(ToOwned::to_owned);
        py.detach(|| {
            api_integrate(
                &e,
                &v,
                lo.as_deref(),
                hi.as_deref(),
                assumptions.as_deref(),
            )
        })
        .map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, var="x", point="0", dir="both"))]
    fn limit(py: Python<'_>, expr: &str, var: &str, point: &str, dir: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let v = var.to_owned();
        let p = point.to_owned();
        let d = dir.to_owned();
        py.detach(|| api_limit(&e, &v, &p, &d)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, var="x", x0="0", order=6))]
    fn series(py: Python<'_>, expr: &str, var: &str, x0: &str, order: usize) -> PyResult<String> {
        let e = expr.to_owned();
        let v = var.to_owned();
        let p = x0.to_owned();
        py.detach(|| api_series(&e, &v, &p, order))
            .map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, var="x", assumptions=None))]
    fn solve(
        py: Python<'_>,
        expr: &str,
        var: &str,
        assumptions: Option<Vec<String>>,
    ) -> PyResult<Vec<String>> {
        let e = expr.to_owned();
        let v = var.to_owned();
        py.detach(|| api_solve(&e, &v, assumptions.as_deref()))
            .map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(eqs, vars, assumptions=None))]
    fn solve_system(
        py: Python<'_>,
        eqs: Vec<String>,
        vars: Vec<String>,
        assumptions: Option<Vec<String>>,
    ) -> PyResult<String> {
        py.detach(|| api_solve_system(&eqs, &vars, assumptions.as_deref()))
            .map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, t="t", s="s"))]
    fn laplace(py: Python<'_>, expr: &str, t: &str, s: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let tv = t.to_owned();
        let sv = s.to_owned();
        py.detach(|| api_laplace(&e, &tv, &sv)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, s="s", t="t"))]
    fn invlaplace(py: Python<'_>, expr: &str, s: &str, t: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let sv = s.to_owned();
        let tv = t.to_owned();
        py.detach(|| api_invlaplace(&e, &sv, &tv))
            .map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, t="t", w="w"))]
    fn fourier(py: Python<'_>, expr: &str, t: &str, w: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let tv = t.to_owned();
        let wv = w.to_owned();
        py.detach(|| api_fourier(&e, &tv, &wv)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, w="w", t="t"))]
    fn invfourier(py: Python<'_>, expr: &str, w: &str, t: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let wv = w.to_owned();
        let tv = t.to_owned();
        py.detach(|| api_invfourier(&e, &wv, &tv))
            .map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, n="n", z="z"))]
    fn ztrans(py: Python<'_>, expr: &str, n: &str, z: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let nv = n.to_owned();
        let zv = z.to_owned();
        py.detach(|| api_ztrans(&e, &nv, &zv)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, z="z", n="n"))]
    fn invztrans(py: Python<'_>, expr: &str, z: &str, n: &str) -> PyResult<String> {
        let e = expr.to_owned();
        let zv = z.to_owned();
        let nv = n.to_owned();
        py.detach(|| api_invztrans(&e, &zv, &nv)).map_err(to_py_err)
    }

    #[pyfunction]
    fn matrix_det(py: Python<'_>, mat_expr: &str) -> PyResult<String> {
        let e = mat_expr.to_owned();
        py.detach(|| api_matrix_det(&e)).map_err(to_py_err)
    }

    #[pyfunction]
    fn matrix_inv(py: Python<'_>, mat_expr: &str) -> PyResult<String> {
        let e = mat_expr.to_owned();
        py.detach(|| api_matrix_inv(&e)).map_err(to_py_err)
    }

    #[pyfunction]
    fn matrix_eigenvals(py: Python<'_>, mat_expr: &str) -> PyResult<Vec<String>> {
        let e = mat_expr.to_owned();
        py.detach(|| api_matrix_eigenvals(&e)).map_err(to_py_err)
    }

    #[pyfunction]
    fn matrix_rref(py: Python<'_>, mat_expr: &str) -> PyResult<String> {
        let e = mat_expr.to_owned();
        py.detach(|| api_matrix_rref(&e)).map_err(to_py_err)
    }

    #[pyfunction]
    fn matrix_solve(py: Python<'_>, a_expr: &str, b_expr: &str) -> PyResult<String> {
        let a = a_expr.to_owned();
        let b = b_expr.to_owned();
        py.detach(|| api_matrix_solve(&a, &b)).map_err(to_py_err)
    }

    #[pyfunction]
    fn to_latex(py: Python<'_>, expr: &str) -> PyResult<String> {
        let e = expr.to_owned();
        py.detach(|| api_to_latex(&e)).map_err(to_py_err)
    }

    #[pyfunction]
    #[pyo3(signature=(expr, digits=15))]
    fn eval_float(py: Python<'_>, expr: &str, digits: usize) -> PyResult<String> {
        let e = expr.to_owned();
        py.detach(|| api_eval_float(&e, digits)).map_err(to_py_err)
    }
}

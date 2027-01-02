use faer::{
    Mat, Side,
    linalg::solvers::{DenseSolveCore, Solve},
};
use num_complex::Complex64;
use serde::{Deserialize, Serialize};

use crate::NumError;

/// Row-major dense real matrix (`f64`).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Matrix {
    pub rows: usize,
    pub cols: usize,
    pub data: Vec<f64>,
}

impl Matrix {
    pub fn new(rows: usize, cols: usize, data: Vec<f64>) -> Result<Self, NumError> {
        let expected = rows
            .checked_mul(cols)
            .ok_or_else(|| NumError::InvalidInput("Matrix dimensions overflow".to_owned()))?;
        if data.len() != expected {
            return Err(NumError::InvalidInput(format!(
                "Matrix data length {} does not match {}x{} ({expected})",
                data.len(),
                rows,
                cols
            )));
        }
        Ok(Self { rows, cols, data })
    }

    pub fn zeros(rows: usize, cols: usize) -> Self {
        Self {
            rows,
            cols,
            data: vec![0.0; rows * cols],
        }
    }

    pub fn identity(n: usize) -> Self {
        let mut data = vec![0.0; n * n];
        for i in 0..n {
            data[i * n + i] = 1.0;
        }
        Self {
            rows: n,
            cols: n,
            data,
        }
    }

    #[inline]
    pub fn get(&self, r: usize, c: usize) -> f64 {
        self.data[r * self.cols + c]
    }

    #[inline]
    pub fn set(&mut self, r: usize, c: usize, val: f64) {
        self.data[r * self.cols + c] = val;
    }

    pub fn validate_finite(&self, name: &str) -> Result<(), NumError> {
        if self.rows == 0 || self.cols == 0 {
            return Err(NumError::InvalidInput(format!("{name} must be non-empty")));
        }
        if let Some((idx, &v)) = self.data.iter().enumerate().find(|(_, v)| !v.is_finite()) {
            return Err(NumError::InvalidInput(format!(
                "{name} contains non-finite value {v} at flat index {idx}"
            )));
        }
        Ok(())
    }

    pub fn to_faer(&self) -> Mat<f64> {
        Mat::from_fn(self.rows, self.cols, |r, c| self.data[r * self.cols + c])
    }

    pub fn from_faer(m: faer::MatRef<'_, f64>) -> Self {
        let rows = m.nrows();
        let cols = m.ncols();
        let mut data = Vec::with_capacity(rows * cols);
        for r in 0..rows {
            for c in 0..cols {
                data.push(m[(r, c)]);
            }
        }
        Self { rows, cols, data }
    }

    pub fn mul(&self, other: &Self) -> Result<Self, NumError> {
        if self.cols != other.rows {
            return Err(NumError::InvalidInput(format!(
                "Matrix multiply dimension mismatch: {}x{} and {}x{}",
                self.rows, self.cols, other.rows, other.cols
            )));
        }
        let a = self.to_faer();
        let b = other.to_faer();
        let c = &a * &b;
        Ok(Self::from_faer(c.as_ref()))
    }

    pub fn matvec(&self, x: &[f64]) -> Result<Vec<f64>, NumError> {
        if self.cols != x.len() {
            return Err(NumError::InvalidInput(format!(
                "Matrix-vector mismatch: {}x{} vs len {}",
                self.rows,
                self.cols,
                x.len()
            )));
        }
        let mut y = vec![0.0; self.rows];
        for (r, yr) in y.iter_mut().enumerate() {
            let row = &self.data[r * self.cols..(r + 1) * self.cols];
            let mut sum = 0.0;
            for (&a_rc, &xc) in row.iter().zip(x.iter()) {
                sum += a_rc * xc;
            }
            *yr = sum;
        }
        Ok(y)
    }

    pub fn transpose(&self) -> Self {
        let mut out = vec![0.0; self.rows * self.cols];
        for r in 0..self.rows {
            for c in 0..self.cols {
                out[c * self.rows + r] = self.data[r * self.cols + c];
            }
        }
        Self {
            rows: self.cols,
            cols: self.rows,
            data: out,
        }
    }
}

/// Row-major dense complex matrix (`Complex64`).
#[derive(Clone, Debug, PartialEq)]
pub struct ComplexMatrix {
    pub rows: usize,
    pub cols: usize,
    pub data: Vec<Complex64>,
}

impl ComplexMatrix {
    pub fn new(rows: usize, cols: usize, data: Vec<Complex64>) -> Result<Self, NumError> {
        let expected = rows
            .checked_mul(cols)
            .ok_or_else(|| NumError::InvalidInput("Complex matrix dimensions overflow".to_owned()))?;
        if data.len() != expected {
            return Err(NumError::InvalidInput(format!(
                "Complex matrix data length {} does not match {}x{} ({expected})",
                data.len(),
                rows,
                cols
            )));
        }
        Ok(Self { rows, cols, data })
    }

    pub fn validate_finite(&self, name: &str) -> Result<(), NumError> {
        if self.rows == 0 || self.cols == 0 {
            return Err(NumError::InvalidInput(format!("{name} must be non-empty")));
        }
        for (idx, v) in self.data.iter().enumerate() {
            if !v.re.is_finite() || !v.im.is_finite() {
                return Err(NumError::InvalidInput(format!(
                    "{name} contains non-finite complex value ({}, {}) at flat index {idx}",
                    v.re, v.im
                )));
            }
        }
        Ok(())
    }

    pub fn to_faer(&self) -> Mat<faer::c64> {
        Mat::from_fn(self.rows, self.cols, |r, c| {
            let v = self.data[r * self.cols + c];
            faer::c64::new(v.re, v.im)
        })
    }

    pub fn from_faer(m: faer::MatRef<'_, faer::c64>) -> Self {
        let rows = m.nrows();
        let cols = m.ncols();
        let mut data = Vec::with_capacity(rows * cols);
        for r in 0..rows {
            for c in 0..cols {
                let v = m[(r, c)];
                data.push(Complex64::new(v.re, v.im));
            }
        }
        Self { rows, cols, data }
    }

    pub fn matvec(&self, x: &[Complex64]) -> Result<Vec<Complex64>, NumError> {
        if self.cols != x.len() {
            return Err(NumError::InvalidInput(format!(
                "Complex matrix-vector mismatch: {}x{} vs len {}",
                self.rows,
                self.cols,
                x.len()
            )));
        }
        let mut y = vec![Complex64::new(0.0, 0.0); self.rows];
        for (r, yr) in y.iter_mut().enumerate() {
            let row = &self.data[r * self.cols..(r + 1) * self.cols];
            let mut sum = Complex64::new(0.0, 0.0);
            for (&a_rc, &xc) in row.iter().zip(x.iter()) {
                sum += a_rc * xc;
            }
            *yr = sum;
        }
        Ok(y)
    }
}

/// Matrix / vector norm kind.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum NormKind {
    Frobenius,
    L1,
    L2,
    Inf,
    Max,
    Nuclear,
}

impl NormKind {
    pub fn parse(s: &str) -> Result<Self, NumError> {
        match s.trim().to_ascii_lowercase().as_str() {
            "" | "fro" | "frobenius" => Ok(Self::Frobenius),
            "1" | "l1" => Ok(Self::L1),
            "2" | "l2" | "spectral" => Ok(Self::L2),
            "inf" | "infinity" => Ok(Self::Inf),
            "max" => Ok(Self::Max),
            "nuc" | "nuclear" => Ok(Self::Nuclear),
            other => Err(NumError::InvalidInput(format!(
                "Unknown norm kind '{other}' (expected 'fro', '1', '2', 'inf', 'max', or 'nuc')"
            ))),
        }
    }
}

/// QR decomposition result (`A = Q * R`).
#[derive(Clone, Debug)]
pub struct QrResult {
    pub q: Matrix,
    pub r: Matrix,
}

/// SVD decomposition result (`A = U * diag(s) * Vt`).
#[derive(Clone, Debug)]
pub struct SvdResult {
    pub u: Matrix,
    pub s: Vec<f64>,
    pub vt: Matrix,
}

/// Least-squares result (`min ||A x - b||_2`).
#[derive(Clone, Debug)]
pub struct LstsqResult {
    pub x: Vec<f64>,
    pub residual_norm: f64,
    pub max_row_residual: f64,
    pub rank: usize,
    pub singular_values: Vec<f64>,
}

/// Symmetric eigendecomposition (`A = V * diag(values) * V^T`, ascending eigenvalues).
#[derive(Clone, Debug)]
pub struct SymEigResult {
    pub values: Vec<f64>,
    pub vectors: Matrix,
}

/// General eigendecomposition (`A * V = V * diag(values)`).
#[derive(Clone, Debug)]
pub struct GeneralEigResult {
    pub values: Vec<Complex64>,
    pub vectors: ComplexMatrix,
}

/// Row-wise residual verification for real `A * x = b` so large rows never mask inconsistent rows.
pub fn verify_rowwise_residual_real(
    a: &Matrix,
    x: &[f64],
    b: &[f64],
    tol: f64,
) -> Result<f64, NumError> {
    if a.rows != b.len() || a.cols != x.len() {
        return Err(NumError::InvalidInput(
            "Residual check dimension mismatch".to_owned(),
        ));
    }
    if x.iter().any(|v| !v.is_finite()) {
        return Err(NumError::SingularMatrix(
            "Linear solve produced non-finite solution".to_owned(),
        ));
    }
    let ax = a.matvec(x)?;
    let x_norm = x.iter().map(|v| v * v).sum::<f64>().sqrt();
    let mut max_rel = 0.0_f64;

    for i in 0..a.rows {
        let r_i = ax[i] - b[i];
        if !r_i.is_finite() {
            return Err(NumError::SingularMatrix(format!(
                "Linear solve produced non-finite residual at row {i}"
            )));
        }
        let row = &a.data[i * a.cols..(i + 1) * a.cols];
        let row_norm = row.iter().map(|v| v * v).sum::<f64>().sqrt();
        if row_norm == 0.0 {
            // Strict zero-row check: 0*x = b_i is consistent ONLY when b_i == 0.
            if b[i].abs() > 0.0 || r_i.abs() > 0.0 {
                return Err(NumError::SingularMatrix(format!(
                    "Inconsistent linear system at zero row {i}: 0 = {} (residual={r_i:.3e})",
                    b[i]
                )));
            }
            continue;
        }
        let row_scale = row_norm * x_norm + b[i].abs();
        let abs_r = r_i.abs();
        if abs_r > tol * row_scale {
            return Err(NumError::SingularMatrix(format!(
                "Inconsistent linear system at row {i}: |residual|={abs_r:.3e} > tol={:.3e}",
                tol * row_scale
            )));
        }
        if row_scale > 0.0 {
            max_rel = max_rel.max(abs_r / row_scale);
        }
    }
    Ok(max_rel)
}

/// Row-wise & Re/Im componentwise residual verification for complex `A * x = b`.
pub fn verify_rowwise_residual_complex(
    a: &ComplexMatrix,
    x: &[Complex64],
    b: &[Complex64],
    tol: f64,
) -> Result<f64, NumError> {
    if a.rows != b.len() || a.cols != x.len() {
        return Err(NumError::InvalidInput(
            "Complex residual check dimension mismatch".to_owned(),
        ));
    }
    if x.iter().any(|v| !v.re.is_finite() || !v.im.is_finite()) {
        return Err(NumError::SingularMatrix(
            "Complex linear solve produced non-finite solution".to_owned(),
        ));
    }
    let ax = a.matvec(x)?;
    let x_norm = x.iter().map(|v| v.norm_sqr()).sum::<f64>().sqrt();
    let x_re_norm = x.iter().map(|v| v.re * v.re).sum::<f64>().sqrt();
    let x_im_norm = x.iter().map(|v| v.im * v.im).sum::<f64>().sqrt();
    let mut max_rel = 0.0_f64;

    for i in 0..a.rows {
        let r_i = ax[i] - b[i];
        if !r_i.re.is_finite() || !r_i.im.is_finite() {
            return Err(NumError::SingularMatrix(format!(
                "Complex linear solve produced non-finite residual at row {i}"
            )));
        }
        let row = &a.data[i * a.cols..(i + 1) * a.cols];
        let row_norm = row.iter().map(|v| v.norm_sqr()).sum::<f64>().sqrt();
        if row_norm == 0.0 {
            if b[i].norm() > 0.0 || r_i.norm() > 0.0 {
                return Err(NumError::SingularMatrix(format!(
                    "Inconsistent complex linear system at zero row {i}: 0 = {}+{}i",
                    b[i].re, b[i].im
                )));
            }
            continue;
        }
        let row_scale = row_norm * x_norm + b[i].norm();
        if r_i.norm() > tol * row_scale {
            return Err(NumError::SingularMatrix(format!(
                "Inconsistent complex linear system at row {i}: |r|={:.3e} > tol={:.3e}",
                r_i.norm(),
                tol * row_scale
            )));
        }
        let ar_n = row.iter().map(|v| v.re * v.re).sum::<f64>().sqrt();
        let ai_n = row.iter().map(|v| v.im * v.im).sum::<f64>().sqrt();
        let re_scale = ar_n * x_re_norm + ai_n * x_im_norm + b[i].re.abs();
        let im_scale = ar_n * x_im_norm + ai_n * x_re_norm + b[i].im.abs();
        if r_i.re.abs() > tol * re_scale && (re_scale > 0.0 || r_i.re.abs() > 0.0) {
            return Err(NumError::SingularMatrix(format!(
                "Inconsistent complex linear system (real part) at row {i}: |Re(r)|={:.3e} > tol={:.3e}",
                r_i.re.abs(),
                tol * re_scale
            )));
        }
        if r_i.im.abs() > tol * im_scale && (im_scale > 0.0 || r_i.im.abs() > 0.0) {
            return Err(NumError::SingularMatrix(format!(
                "Inconsistent complex linear system (imag part) at row {i}: |Im(r)|={:.3e} > tol={:.3e}",
                r_i.im.abs(),
                tol * im_scale
            )));
        }
        if row_scale > 0.0 {
            max_rel = max_rel.max(r_i.norm() / row_scale);
        }
    }
    Ok(max_rel)
}

/// Solve square real linear system `A * x = b` via LU (partial + full pivoting fallback),
/// one step of iterative refinement, and strict row-wise residual verification.
pub fn solve(a: &Matrix, b: &[f64], residual_tol: f64) -> Result<Vec<f64>, NumError> {
    a.validate_finite("Matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "solve requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let n = a.rows;
    if b.len() != n {
        return Err(NumError::InvalidInput(format!(
            "RHS vector length {} does not match matrix dimension {n}",
            b.len()
        )));
    }
    if b.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "RHS vector contains non-finite values".to_owned(),
        ));
    }

    let af = a.to_faer();
    let bf = Mat::from_fn(n, 1, |r, _| b[r]);

    // 1. Try Partial Pivoting LU first (fast O(n^3/3) BLAS-3 path)
    let plu = af.partial_piv_lu();
    let u_mat = plu.U();
    let mut min_u = f64::INFINITY;
    let mut max_u = 0.0_f64;
    for i in 0..n {
        let d = u_mat[(i, i)].abs();
        if !d.is_finite() {
            min_u = 0.0;
            break;
        }
        min_u = min_u.min(d);
        max_u = max_u.max(d);
    }

    let mut x_cand: Option<Vec<f64>> = None;
    if max_u > 0.0 && min_u > 0.0 {
        let xf = plu.solve(&bf);
        let mut x: Vec<f64> = (0..n).map(|i| xf[(i, 0)]).collect();
        if x.iter().all(|v| v.is_finite()) {
            // One iterative refinement step when residual is non-zero
            let ax = a.matvec(&x)?;
            let res0: Vec<f64> = (0..n).map(|i| b[i] - ax[i]).collect();
            let max_r0 = res0.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
            if max_r0 > 0.0 {
                let rf = Mat::from_fn(n, 1, |r, _| res0[r]);
                let dxf = plu.solve(&rf);
                let x_ref: Vec<f64> = (0..n).map(|i| x[i] + dxf[(i, 0)]).collect();
                if x_ref.iter().all(|v| v.is_finite()) {
                    let ax_ref = a.matvec(&x_ref)?;
                    let max_r1 = (0..n)
                        .map(|i| (b[i] - ax_ref[i]).abs())
                        .fold(0.0_f64, f64::max);
                    if max_r1 < max_r0 {
                        x = x_ref;
                    }
                }
            }
            if verify_rowwise_residual_real(a, &x, b, residual_tol).is_ok() {
                return Ok(x);
            }
            x_cand = Some(x);
        }
    }

    // 2. Try Full Pivoting LU (handles rank-revealing / near-singular reordering)
    let flu = af.full_piv_lu();
    let x_flu_mat = flu.solve(&bf);
    let x_flu: Vec<f64> = (0..n).map(|i| x_flu_mat[(i, 0)]).collect();
    if x_flu.iter().all(|v| v.is_finite())
        && verify_rowwise_residual_real(a, &x_flu, b, residual_tol).is_ok()
    {
        return Ok(x_flu);
    }

    // 3. Fallback to SVD minimum-norm least squares, accepted ONLY if row-wise consistent!
    let ls = lstsq(a, b, None, true, residual_tol)?;
    if verify_rowwise_residual_real(a, &ls.x, b, residual_tol).is_ok() {
        return Ok(ls.x);
    }

    if let Some(x_prev) = x_cand {
        verify_rowwise_residual_real(a, &x_prev, b, residual_tol)?;
    }
    Err(NumError::SingularMatrix(
        "Linear system is singular or inconsistent".to_owned(),
    ))
}

/// Solve square real linear system `A * X = B` for multiple right-hand sides `B` (`n x k`).
pub fn solve_multi(a: &Matrix, b: &Matrix, residual_tol: f64) -> Result<Matrix, NumError> {
    a.validate_finite("Matrix A")?;
    b.validate_finite("Matrix B")?;
    if a.rows != a.cols || a.rows != b.rows {
        return Err(NumError::InvalidInput(format!(
            "solve_multi mismatch: A is {}x{}, B is {}x{}",
            a.rows, a.cols, b.rows, b.cols
        )));
    }
    let n = a.rows;
    let k = b.cols;
    let af = a.to_faer();
    let bf = b.to_faer();
    let plu = af.partial_piv_lu();
    let xf = plu.solve(&bf);
    let mut out = Matrix::zeros(n, k);

    for col in 0..k {
        let mut x_col: Vec<f64> = (0..n).map(|r| xf[(r, col)]).collect();
        let b_col: Vec<f64> = (0..n).map(|r| b.get(r, col)).collect();
        if x_col.iter().any(|v| !v.is_finite())
            || verify_rowwise_residual_real(a, &x_col, &b_col, residual_tol).is_err()
        {
            x_col = solve(a, &b_col, residual_tol)?;
        }
        for (r, &val) in x_col.iter().enumerate() {
            out.set(r, col, val);
        }
    }
    Ok(out)
}

/// Solve square complex linear system `A * x = b` with Re/Im decoupling when `Im(A) == 0`
/// and strict row-wise Re/Im residual verification.
pub fn solve_complex(
    a: &ComplexMatrix,
    b: &[Complex64],
    residual_tol: f64,
) -> Result<Vec<Complex64>, NumError> {
    a.validate_finite("Complex matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "solve_complex requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let n = a.rows;
    if b.len() != n {
        return Err(NumError::InvalidInput(format!(
            "Complex RHS vector length {} does not match dimension {n}",
            b.len()
        )));
    }
    if b.iter().any(|v| !v.re.is_finite() || !v.im.is_finite()) {
        return Err(NumError::InvalidInput(
            "Complex RHS contains non-finite values".to_owned(),
        ));
    }

    // Real coefficient matrix A with complex RHS: solve Re and Im independently so huge Re
    // entries (e.g. 1e14) never contaminate or cancel tiny Im entries (e.g. 1e-16i).
    if a.data.iter().all(|v| v.im == 0.0) {
        let a_re = Matrix::new(n, n, a.data.iter().map(|v| v.re).collect())?;
        let b_re: Vec<f64> = b.iter().map(|v| v.re).collect();
        let b_im: Vec<f64> = b.iter().map(|v| v.im).collect();
        let x_re = solve(&a_re, &b_re, residual_tol)?;
        let x_im = solve(&a_re, &b_im, residual_tol)?;
        let x: Vec<Complex64> = x_re
            .into_iter()
            .zip(x_im)
            .map(|(re, im)| Complex64::new(re, im))
            .collect();
        verify_rowwise_residual_complex(a, &x, b, residual_tol)?;
        return Ok(x);
    }

    let af = a.to_faer();
    let bf = Mat::from_fn(n, 1, |r, _| faer::c64::new(b[r].re, b[r].im));
    let plu = af.partial_piv_lu();
    let xf = plu.solve(&bf);
    let mut x: Vec<Complex64> = (0..n)
        .map(|i| {
            let v = xf[(i, 0)];
            Complex64::new(v.re, v.im)
        })
        .collect();

    if x.iter().all(|v| v.re.is_finite() && v.im.is_finite()) {
        let ax = a.matvec(&x)?;
        let res0: Vec<Complex64> = (0..n).map(|i| b[i] - ax[i]).collect();
        let max_r0 = res0.iter().map(|v| v.norm()).fold(0.0_f64, f64::max);
        if max_r0 > 0.0 {
            let rf = Mat::from_fn(n, 1, |r, _| faer::c64::new(res0[r].re, res0[r].im));
            let dxf = plu.solve(&rf);
            let x_ref: Vec<Complex64> = (0..n)
                .map(|i| {
                    let d = dxf[(i, 0)];
                    x[i] + Complex64::new(d.re, d.im)
                })
                .collect();
            if x_ref.iter().all(|v| v.re.is_finite() && v.im.is_finite()) {
                let ax_ref = a.matvec(&x_ref)?;
                let max_r1 = (0..n)
                    .map(|i| (b[i] - ax_ref[i]).norm())
                    .fold(0.0_f64, f64::max);
                if max_r1 < max_r0 {
                    x = x_ref;
                }
            }
        }
        if verify_rowwise_residual_complex(a, &x, b, residual_tol).is_ok() {
            return Ok(x);
        }
    }

    // Fallback to Full Pivoting LU
    let flu = af.full_piv_lu();
    let x_flu_mat = flu.solve(&bf);
    let x_flu: Vec<Complex64> = (0..n)
        .map(|i| {
            let v = x_flu_mat[(i, 0)];
            Complex64::new(v.re, v.im)
        })
        .collect();
    verify_rowwise_residual_complex(a, &x_flu, b, residual_tol)?;
    Ok(x_flu)
}

/// Matrix determinant (`det(A)`).
pub fn det(a: &Matrix) -> Result<f64, NumError> {
    a.validate_finite("Matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "det requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    Ok(a.to_faer().determinant())
}

/// Complex matrix determinant (`det(A)`).
pub fn det_complex(a: &ComplexMatrix) -> Result<Complex64, NumError> {
    a.validate_finite("Complex matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "det_complex requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let d = a.to_faer().determinant();
    Ok(Complex64::new(d.re, d.im))
}

/// Matrix inverse (`inv(A)`) with singularity check.
pub fn inv(a: &Matrix) -> Result<Matrix, NumError> {
    a.validate_finite("Matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "inv requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let n = a.rows;
    let af = a.to_faer();
    let flu = af.full_piv_lu();
    let u = flu.U();
    let mut max_u = 0.0_f64;
    let mut min_u = f64::INFINITY;
    for i in 0..n {
        let d = u[(i, i)].abs();
        max_u = max_u.max(d);
        min_u = min_u.min(d);
    }
    if max_u == 0.0 || min_u <= f64::EPSILON * (n as f64) * max_u * 0.25 {
        return Err(NumError::SingularMatrix(
            "Matrix is singular and cannot be inverted".to_owned(),
        ));
    }
    let inv_mat = flu.inverse();
    let out = Matrix::from_faer(inv_mat.as_ref());
    if out.data.iter().any(|v| !v.is_finite()) {
        return Err(NumError::SingularMatrix(
            "Matrix inversion produced non-finite entries".to_owned(),
        ));
    }
    Ok(out)
}

/// Complex matrix inverse (`inv_complex(A)`).
pub fn inv_complex(a: &ComplexMatrix) -> Result<ComplexMatrix, NumError> {
    a.validate_finite("Complex matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "inv_complex requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let n = a.rows;
    let af = a.to_faer();
    let flu = af.full_piv_lu();
    let u = flu.U();
    let mut max_u = 0.0_f64;
    let mut min_u = f64::INFINITY;
    for i in 0..n {
        let d = u[(i, i)].re.hypot(u[(i, i)].im);
        max_u = max_u.max(d);
        min_u = min_u.min(d);
    }
    if max_u == 0.0 || min_u <= f64::EPSILON * (n as f64) * max_u * 0.25 {
        return Err(NumError::SingularMatrix(
            "Complex matrix is singular and cannot be inverted".to_owned(),
        ));
    }
    let inv_mat = flu.inverse();
    let out = ComplexMatrix::from_faer(inv_mat.as_ref());
    if out.data.iter().any(|v| !v.re.is_finite() || !v.im.is_finite()) {
        return Err(NumError::SingularMatrix(
            "Complex matrix inversion produced non-finite entries".to_owned(),
        ));
    }
    Ok(out)
}

/// Lower-triangular Cholesky decomposition (`A = L * L^T`) for SPD matrices.
pub fn cholesky(a: &Matrix) -> Result<Matrix, NumError> {
    a.validate_finite("Matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "cholesky requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let n = a.rows;
    let max_abs = a.data.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
    let sym_tol = 1e-10 * max_abs.max(1.0);
    for i in 0..n {
        for j in (i + 1)..n {
            if (a.get(i, j) - a.get(j, i)).abs() > sym_tol {
                return Err(NumError::InvalidInput(format!(
                    "cholesky requires a symmetric matrix (|A[{i},{j}] - A[{j},{i}]| > {sym_tol:.3e})"
                )));
            }
        }
    }
    let af = a.to_faer();
    let llt = af
        .llt(Side::Lower)
        .map_err(|_| NumError::SingularMatrix("Matrix is not positive definite".to_owned()))?;
    let l_ref = llt.L();
    let mut out = Matrix::zeros(n, n);
    for r in 0..n {
        for c in 0..=r {
            out.set(r, c, l_ref[(r, c)]);
        }
    }
    Ok(out)
}

/// QR decomposition (`A = Q * R`). When `reduced` is true, returns economy/thin `(Q, R)`.
pub fn qr(a: &Matrix, reduced: bool) -> Result<QrResult, NumError> {
    a.validate_finite("Matrix A")?;
    let af = a.to_faer();
    let decomp = af.qr();
    let (q_mat, r_mat) = if reduced {
        let q = decomp.compute_thin_Q();
        let r_ref = decomp.thin_R();
        let mut r = Matrix::zeros(r_ref.nrows(), r_ref.ncols());
        for i in 0..r.rows {
            for j in i..r.cols {
                r.set(i, j, r_ref[(i, j)]);
            }
        }
        (Matrix::from_faer(q.as_ref()), r)
    } else {
        let q = decomp.compute_Q();
        let r_ref = decomp.R();
        let mut r = Matrix::zeros(r_ref.nrows(), r_ref.ncols());
        for i in 0..r.rows {
            for j in i..r.cols {
                r.set(i, j, r_ref[(i, j)]);
            }
        }
        (Matrix::from_faer(q.as_ref()), r)
    };
    Ok(QrResult { q: q_mat, r: r_mat })
}

/// Singular Value Decomposition (`A = U * diag(s) * Vt`).
pub fn svd(a: &Matrix, full_matrices: bool) -> Result<SvdResult, NumError> {
    a.validate_finite("Matrix A")?;
    let af = a.to_faer();
    let decomp = if full_matrices {
        af.svd()
    } else {
        af.thin_svd()
    }
    .map_err(|_| NumError::ConvergenceFailed("SVD did not converge".to_owned()))?;
    let u = Matrix::from_faer(decomp.U());
    let s_diag = decomp.S();
    let k = a.rows.min(a.cols);
    let mut s = Vec::with_capacity(k);
    for i in 0..k {
        s.push(s_diag[i]);
    }
    let v = Matrix::from_faer(decomp.V());
    let vt = v.transpose();
    Ok(SvdResult { u, s, vt })
}

/// Linear least squares (`min ||A x - b||_2`) via SVD with optional strict row-wise consistency check.
pub fn lstsq(
    a: &Matrix,
    b: &[f64],
    rcond: Option<f64>,
    require_consistent: bool,
    consistency_tol: f64,
) -> Result<LstsqResult, NumError> {
    a.validate_finite("Matrix A")?;
    if a.rows != b.len() {
        return Err(NumError::InvalidInput(format!(
            "lstsq RHS length {} does not match matrix rows {}",
            b.len(),
            a.rows
        )));
    }
    if b.iter().any(|v| !v.is_finite()) {
        return Err(NumError::InvalidInput(
            "lstsq RHS contains non-finite values".to_owned(),
        ));
    }
    let decomp = svd(a, false)?;
    let k = decomp.s.len();
    let s_max = decomp.s.first().copied().unwrap_or(0.0);
    let cutoff = match rcond {
        Some(rc) if rc >= 0.0 => rc * s_max,
        _ => (a.rows.max(a.cols) as f64) * f64::EPSILON * s_max,
    };

    // y = U^T * b (length k)
    let mut ut_b = vec![0.0; k];
    for (j, slot) in ut_b.iter_mut().enumerate() {
        let mut sum = 0.0;
        for (i, &bi) in b.iter().enumerate() {
            sum += decomp.u.get(i, j) * bi;
        }
        *slot = sum;
    }

    let mut rank = 0usize;
    let mut w = vec![0.0; k];
    for j in 0..k {
        if decomp.s[j] > cutoff && decomp.s[j] > 0.0 {
            rank += 1;
            w[j] = ut_b[j] / decomp.s[j];
        }
    }

    // x = Vt^T * w = V * w (length a.cols)
    let mut x = vec![0.0; a.cols];
    for j in 0..k {
        let wj = w[j];
        if wj == 0.0 {
            continue;
        }
        let row_vt = &decomp.vt.data[j * a.cols..(j + 1) * a.cols];
        for (xi, &v_ji) in x.iter_mut().zip(row_vt.iter()) {
            *xi += v_ji * wj;
        }
    }

    let ax = a.matvec(&x)?;
    let mut res_sq = 0.0;
    let mut max_row_residual = 0.0_f64;
    for i in 0..a.rows {
        let ri = ax[i] - b[i];
        res_sq += ri * ri;
        max_row_residual = max_row_residual.max(ri.abs());
    }

    if require_consistent {
        verify_rowwise_residual_real(a, &x, b, consistency_tol)?;
    }

    Ok(LstsqResult {
        x,
        residual_norm: res_sq.sqrt(),
        max_row_residual,
        rank,
        singular_values: decomp.s,
    })
}

/// Symmetric matrix eigendecomposition (`A = V * diag(values) * V^T`), sorted ascending.
pub fn eig_symmetric(a: &Matrix) -> Result<SymEigResult, NumError> {
    a.validate_finite("Matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "eig_symmetric requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let n = a.rows;
    let max_abs = a.data.iter().map(|v| v.abs()).fold(0.0_f64, f64::max);
    let sym_tol = 1e-10 * max_abs.max(1.0);
    for i in 0..n {
        for j in (i + 1)..n {
            if (a.get(i, j) - a.get(j, i)).abs() > sym_tol {
                return Err(NumError::InvalidInput(format!(
                    "eig_symmetric requires a symmetric matrix (asymmetry at ({i},{j}))"
                )));
            }
        }
    }
    let af = a.to_faer();
    let evd = af
        .self_adjoint_eigen(Side::Lower)
        .map_err(|_| NumError::ConvergenceFailed("Symmetric EVD did not converge".to_owned()))?;
    let s = evd.S();
    let u = evd.U();

    let mut pairs: Vec<(usize, f64)> = (0..n).map(|i| (i, s[i])).collect();
    pairs.sort_by(|a_p, b_p| a_p.1.total_cmp(&b_p.1));

    let mut values = Vec::with_capacity(n);
    let mut vectors = Matrix::zeros(n, n);
    for (new_c, &(old_c, val)) in pairs.iter().enumerate() {
        values.push(val);
        // Canonical sign: largest-magnitude element positive
        let mut max_idx = 0usize;
        let mut max_v = -1.0_f64;
        for r in 0..n {
            let av = u[(r, old_c)].abs();
            if av > max_v {
                max_v = av;
                max_idx = r;
            }
        }
        let sign = if u[(max_idx, old_c)] < 0.0 { -1.0 } else { 1.0 };
        for r in 0..n {
            vectors.set(r, new_c, sign * u[(r, old_c)]);
        }
    }
    Ok(SymEigResult { values, vectors })
}

/// General (possibly non-symmetric) real matrix eigendecomposition returning complex eigenvalues/vectors.
pub fn eig_general(a: &Matrix) -> Result<GeneralEigResult, NumError> {
    a.validate_finite("Matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "eig_general requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let n = a.rows;
    let af = a.to_faer();
    let evd = af
        .eigen()
        .map_err(|_| NumError::ConvergenceFailed("General EVD did not converge".to_owned()))?;
    let s = evd.S();
    let u = evd.U();

    let mut values = Vec::with_capacity(n);
    for i in 0..n {
        let v = s[i];
        values.push(Complex64::new(v.re, v.im));
    }
    let vectors = ComplexMatrix::from_faer(u);
    Ok(GeneralEigResult { values, vectors })
}

/// General real matrix eigenvalues only (useful for companion matrix root-finding).
pub fn eigvals_general(a: &Matrix) -> Result<Vec<Complex64>, NumError> {
    a.validate_finite("Matrix A")?;
    if a.rows != a.cols {
        return Err(NumError::InvalidInput(format!(
            "eigvals_general requires a square matrix, got {}x{}",
            a.rows, a.cols
        )));
    }
    let af = a.to_faer();
    let vals = af
        .eigenvalues()
        .map_err(|_| NumError::ConvergenceFailed("Eigenvalue solver did not converge".to_owned()))?;
    Ok(vals
        .into_iter()
        .map(|v| Complex64::new(v.re, v.im))
        .collect())
}

/// Numerical matrix rank via SVD (`s_i > tol`).
pub fn rank(a: &Matrix, tol: Option<f64>) -> Result<usize, NumError> {
    a.validate_finite("Matrix A")?;
    let af = a.to_faer();
    let s = af
        .singular_values()
        .map_err(|_| NumError::ConvergenceFailed("Singular values failed to converge".to_owned()))?;
    let s_max = s.first().copied().unwrap_or(0.0);
    let cutoff = match tol {
        Some(t) if t >= 0.0 => t,
        _ => s_max * (a.rows.max(a.cols) as f64) * f64::EPSILON,
    };
    Ok(s.iter().filter(|&&v| v > cutoff).count())
}

/// Moore-Penrose pseudoinverse `A+` via thin SVD.
pub fn pinv(a: &Matrix, rcond: Option<f64>) -> Result<Matrix, NumError> {
    a.validate_finite("Matrix A")?;
    let decomp = svd(a, false)?;
    let k = decomp.s.len();
    let s_max = decomp.s.first().copied().unwrap_or(0.0);
    let cutoff = match rcond {
        Some(rc) if rc >= 0.0 => rc * s_max,
        _ => 1e-15 * (a.rows.max(a.cols) as f64) * s_max,
    };
    // A+ = V * diag(1/s_i) * U^T  (shape cols x rows)
    let mut out = Matrix::zeros(a.cols, a.rows);
    for m in 0..k {
        let sm = decomp.s[m];
        if sm <= cutoff || sm == 0.0 {
            continue;
        }
        let inv_s = 1.0 / sm;
        for c in 0..a.cols {
            let v_cm = decomp.vt.get(m, c) * inv_s;
            for r in 0..a.rows {
                let cur = out.get(c, r);
                out.set(c, r, cur + v_cm * decomp.u.get(r, m));
            }
        }
    }
    Ok(out)
}

/// Matrix norm (`Fro`, `1`, `2`, `Inf`, `Max`, `Nuclear`).
pub fn norm(a: &Matrix, kind: NormKind) -> Result<f64, NumError> {
    a.validate_finite("Matrix A")?;
    match kind {
        NormKind::Frobenius => Ok(a.data.iter().map(|v| v * v).sum::<f64>().sqrt()),
        NormKind::Max => Ok(a.data.iter().map(|v| v.abs()).fold(0.0_f64, f64::max)),
        NormKind::L1 => {
            let mut best = 0.0_f64;
            for c in 0..a.cols {
                let mut sum = 0.0;
                for r in 0..a.rows {
                    sum += a.get(r, c).abs();
                }
                best = best.max(sum);
            }
            Ok(best)
        }
        NormKind::Inf => {
            let mut best = 0.0_f64;
            for r in 0..a.rows {
                let mut sum = 0.0;
                for c in 0..a.cols {
                    sum += a.get(r, c).abs();
                }
                best = best.max(sum);
            }
            Ok(best)
        }
        NormKind::L2 => {
            let s = a
                .to_faer()
                .singular_values()
                .map_err(|_| NumError::ConvergenceFailed("SVD failed for L2 norm".to_owned()))?;
            Ok(s.first().copied().unwrap_or(0.0))
        }
        NormKind::Nuclear => {
            let s = a
                .to_faer()
                .singular_values()
                .map_err(|_| NumError::ConvergenceFailed("SVD failed for nuclear norm".to_owned()))?;
            Ok(s.iter().sum())
        }
    }
}

/// Condition number `cond(A, kind)`.
pub fn cond(a: &Matrix, kind: NormKind) -> Result<f64, NumError> {
    a.validate_finite("Matrix A")?;
    match kind {
        NormKind::L2 => {
            let s = a
                .to_faer()
                .singular_values()
                .map_err(|_| NumError::ConvergenceFailed("SVD failed for cond".to_owned()))?;
            let s_max = s.first().copied().unwrap_or(0.0);
            let s_min = s.last().copied().unwrap_or(0.0);
            if s_min == 0.0 {
                Ok(f64::INFINITY)
            } else {
                Ok(s_max / s_min)
            }
        }
        other => {
            if a.rows != a.cols {
                return Err(NumError::InvalidInput(
                    "Non-2-norm condition number requires a square matrix".to_owned(),
                ));
            }
            match inv(a) {
                Ok(a_inv) => Ok(norm(a, other)? * norm(&a_inv, other)?),
                Err(_) => Ok(f64::INFINITY),
            }
        }
    }
}

use num_traits::One;

use crate::error::{CasError, CasLimits, CasResult};
use crate::expr::{Assumptions, Expr};
use crate::poly::{ExprPoly, cancel, factor};
use crate::simplify::{expand, simplify};

fn as_rows(m: &Expr) -> CasResult<&Vec<Vec<Expr>>> {
    match m {
        Expr::Matrix(rows) if !rows.is_empty() && !rows[0].is_empty() => {
            let ncols = rows[0].len();
            if rows.iter().any(|r| r.len() != ncols) {
                return Err(CasError::MatrixError("Ragged matrix rows".to_owned()));
            }
            let limits = CasLimits::default();
            if rows.len() > limits.max_matrix_dim || ncols > limits.max_matrix_dim {
                return Err(CasError::LimitExceeded(format!(
                    "Matrix dimension {}x{} exceeds limit {}",
                    rows.len(),
                    ncols,
                    limits.max_matrix_dim
                )));
            }
            Ok(rows)
        }
        _ => Err(CasError::MatrixError("Expected a non-empty symbolic matrix".to_owned())),
    }
}

fn require_square(m: &Expr) -> CasResult<&Vec<Vec<Expr>>> {
    let rows = as_rows(m)?;
    if rows.len() != rows[0].len() {
        return Err(CasError::MatrixError(format!(
            "Expected a square matrix, got {}x{}",
            rows.len(),
            rows[0].len()
        )));
    }
    Ok(rows)
}

pub fn mat_add(a: &Expr, b: &Expr) -> CasResult<Expr> {
    let ra = as_rows(a)?;
    let rb = as_rows(b)?;
    if ra.len() != rb.len() || ra[0].len() != rb[0].len() {
        return Err(CasError::MatrixError(format!(
            "Matrix dimension mismatch: {}x{} vs {}x{}",
            ra.len(),
            ra[0].len(),
            rb.len(),
            rb[0].len()
        )));
    }
    let out = ra
        .iter()
        .zip(rb.iter())
        .map(|(row_a, row_b)| {
            row_a
                .iter()
                .zip(row_b.iter())
                .map(|(x, y)| simplify(&Expr::add(x.clone(), y.clone()), &Assumptions::new()))
                .collect()
        })
        .collect();
    Ok(Expr::Matrix(out))
}

pub fn mat_sub(a: &Expr, b: &Expr) -> CasResult<Expr> {
    let ra = as_rows(a)?;
    let rb = as_rows(b)?;
    if ra.len() != rb.len() || ra[0].len() != rb[0].len() {
        return Err(CasError::MatrixError(format!(
            "Matrix dimension mismatch: {}x{} vs {}x{}",
            ra.len(),
            ra[0].len(),
            rb.len(),
            rb[0].len()
        )));
    }
    let out = ra
        .iter()
        .zip(rb.iter())
        .map(|(row_a, row_b)| {
            row_a
                .iter()
                .zip(row_b.iter())
                .map(|(x, y)| simplify(&Expr::sub(x.clone(), y.clone()), &Assumptions::new()))
                .collect()
        })
        .collect();
    Ok(Expr::Matrix(out))
}

pub fn mat_mul(a: &Expr, b: &Expr) -> CasResult<Expr> {
    let ra = as_rows(a)?;
    let rb = as_rows(b)?;
    let m = ra.len();
    let k = ra[0].len();
    if rb.len() != k {
        return Err(CasError::MatrixError(format!(
            "Incompatible matrix dimensions for multiplication: {}x{} * {}x{}",
            m,
            k,
            rb.len(),
            rb[0].len()
        )));
    }
    let n = rb[0].len();
    let mut out = vec![vec![Expr::zero(); n]; m];
    for i in 0..m {
        for j in 0..n {
            let mut sum = Vec::with_capacity(k);
            for p in 0..k {
                sum.push(Expr::mul(ra[i][p].clone(), rb[p][j].clone()));
            }
            out[i][j] = simplify(&Expr::add_many(sum), &Assumptions::new());
        }
    }
    Ok(Expr::Matrix(out))
}

pub fn mat_transpose(m: &Expr) -> CasResult<Expr> {
    let rows = as_rows(m)?;
    let nr = rows.len();
    let nc = rows[0].len();
    let mut out = vec![vec![Expr::zero(); nr]; nc];
    for r in 0..nr {
        for c in 0..nc {
            out[c][r] = rows[r][c].clone();
        }
    }
    Ok(Expr::Matrix(out))
}

pub fn mat_trace(m: &Expr) -> CasResult<Expr> {
    let rows = require_square(m)?;
    let diag: Vec<Expr> = (0..rows.len()).map(|i| rows[i][i].clone()).collect();
    Ok(simplify(&Expr::add_many(diag), &Assumptions::new()))
}

fn is_expr_zero(e: &Expr) -> bool {
    if e.is_exact_zero() {
        return true;
    }
    let s = simplify(&expand(e), &Assumptions::new());
    s.is_exact_zero()
}

/// Exact symbolic determinant using direct formulas for `1..=3` and fraction-free Bareiss /
/// sparsity-aware Laplace expansion for `n >= 4`.
pub fn mat_det(m: &Expr) -> CasResult<Expr> {
    let rows = require_square(m)?;
    Ok(simplify(&det_rows(rows), &Assumptions::new()))
}

pub fn det_rows(rows: &[Vec<Expr>]) -> Expr {
    let n = rows.len();
    match n {
        0 => Expr::one(),
        1 => rows[0][0].clone(),
        2 => expand(&Expr::sub(
            Expr::mul(rows[0][0].clone(), rows[1][1].clone()),
            Expr::mul(rows[0][1].clone(), rows[1][0].clone()),
        )),
        3 => {
            let a = &rows[0];
            let b = &rows[1];
            let c = &rows[2];
            let t1 = Expr::mul(
                a[0].clone(),
                Expr::sub(
                    Expr::mul(b[1].clone(), c[2].clone()),
                    Expr::mul(b[2].clone(), c[1].clone()),
                ),
            );
            let t2 = Expr::mul(
                a[1].clone(),
                Expr::sub(
                    Expr::mul(b[0].clone(), c[2].clone()),
                    Expr::mul(b[2].clone(), c[0].clone()),
                ),
            );
            let t3 = Expr::mul(
                a[2].clone(),
                Expr::sub(
                    Expr::mul(b[0].clone(), c[1].clone()),
                    Expr::mul(b[1].clone(), c[0].clone()),
                ),
            );
            expand(&Expr::add_many(vec![t1, Expr::neg(t2), t3]))
        }
        _ => {
            // Check triangular shortcuts first (O(n))
            if is_upper_triangular(rows) || is_lower_triangular(rows) {
                let diag: Vec<Expr> = (0..n).map(|i| rows[i][i].clone()).collect();
                return expand(&Expr::mul_many(diag));
            }
            // For small matrices (n <= 5) or sparse matrices, Laplace expansion along sparsest row is division-free!
            if n <= 5 {
                return det_laplace(rows);
            }
            // Fraction-free Bareiss elimination for larger matrices (n >= 6)
            det_bareiss(rows)
        }
    }
}

fn det_laplace(rows: &[Vec<Expr>]) -> Expr {
    let n = rows.len();
    // Pick row with most zeros to minimize recursion
    let mut best_row = 0usize;
    let mut max_zeros = 0usize;
    for (r_idx, row) in rows.iter().enumerate() {
        let zc = row.iter().filter(|el| is_expr_zero(el)).count();
        if zc > max_zeros {
            max_zeros = zc;
            best_row = r_idx;
        }
    }
    let mut acc = Vec::new();
    for c_idx in 0..n {
        if is_expr_zero(&rows[best_row][c_idx]) {
            continue;
        }
        let minor = submatrix_excluding(rows, best_row, c_idx);
        let sub_det = det_rows(&minor);
        let term = Expr::mul(rows[best_row][c_idx].clone(), sub_det);
        if (best_row + c_idx) % 2 == 1 {
            acc.push(Expr::neg(term));
        } else {
            acc.push(term);
        }
    }
    expand(&Expr::add_many(acc))
}

fn det_bareiss(rows: &[Vec<Expr>]) -> Expr {
    let n = rows.len();
    let mut a: Vec<Vec<Expr>> = rows.to_vec();
    let mut prev_pivot = Expr::one();
    let mut sign = 1i64;

    for k in 0..(n - 1) {
        // Pivot selection: prefer simple numeric non-zero pivot, else first non-zero
        let mut pivot_row = None;
        for (r, row_r) in a.iter().enumerate().skip(k) {
            if !is_expr_zero(&row_r[k]) {
                if row_r[k].is_number() {
                    pivot_row = Some(r);
                    break;
                }
                if pivot_row.is_none() {
                    pivot_row = Some(r);
                }
            }
        }
        let Some(pr) = pivot_row else {
            return Expr::zero();
        };
        if pr != k {
            a.swap(k, pr);
            sign = -sign;
        }
        let pivot = a[k][k].clone();
        for i in (k + 1)..n {
            for j in (k + 1)..n {
                let num = expand(&Expr::sub(
                    Expr::mul(pivot.clone(), a[i][j].clone()),
                    Expr::mul(a[i][k].clone(), a[k][j].clone()),
                ));
                a[i][j] = if prev_pivot.is_one() {
                    num
                } else {
                    cancel(&Expr::div(num, prev_pivot.clone()))
                };
            }
        }
        prev_pivot = pivot;
    }

    let res = a[n - 1][n - 1].clone();
    if sign < 0 {
        expand(&Expr::neg(res))
    } else {
        expand(&res)
    }
}

fn submatrix_excluding(rows: &[Vec<Expr>], skip_r: usize, skip_c: usize) -> Vec<Vec<Expr>> {
    let n = rows.len();
    let mut out = Vec::with_capacity(n - 1);
    for (r, row) in rows.iter().enumerate() {
        if r == skip_r {
            continue;
        }
        let mut nr = Vec::with_capacity(n - 1);
        for (c, el) in row.iter().enumerate() {
            if c == skip_c {
                continue;
            }
            nr.push(el.clone());
        }
        out.push(nr);
    }
    out
}

fn is_upper_triangular(rows: &[Vec<Expr>]) -> bool {
    for (r, row) in rows.iter().enumerate().skip(1) {
        if row.iter().take(r).any(|el| !is_expr_zero(el)) {
            return false;
        }
    }
    true
}

fn is_lower_triangular(rows: &[Vec<Expr>]) -> bool {
    for (r, row) in rows.iter().enumerate() {
        if row.iter().skip(r + 1).any(|el| !is_expr_zero(el)) {
            return false;
        }
    }
    true
}

/// Exact symbolic reduced row echelon form (Gauss-Jordan with polynomial cancellation).
pub fn mat_rref(m: &Expr) -> CasResult<Expr> {
    let rows = as_rows(m)?;
    let nr = rows.len();
    let nc = rows[0].len();
    let mut a: Vec<Vec<Expr>> = rows.to_vec();
    let mut lead = 0usize;

    for r in 0..nr {
        if lead >= nc {
            break;
        }
        let mut i = r;
        while is_expr_zero(&a[i][lead]) {
            i += 1;
            if i == nr {
                i = r;
                lead += 1;
                if lead == nc {
                    return Ok(Expr::Matrix(a));
                }
            }
        }
        a.swap(i, r);
        let pivot = a[r][lead].clone();
        for el in &mut a[r] {
            *el = cancel(&Expr::div(el.clone(), pivot.clone()));
        }
        for k in 0..nr {
            if k != r && !is_expr_zero(&a[k][lead]) {
                let factor_k = a[k][lead].clone();
                for c in 0..nc {
                    let sub = Expr::mul(factor_k.clone(), a[r][c].clone());
                    a[k][c] = cancel(&Expr::sub(a[k][c].clone(), sub));
                }
            }
        }
        lead += 1;
    }

    Ok(Expr::Matrix(a))
}

/// Exact symbolic solution of square linear system `A * x = b`.
pub fn solve_linear_system(a_rows: &[Vec<Expr>], b_vec: &[Expr]) -> CasResult<Vec<Expr>> {
    let n = a_rows.len();
    if n == 0 || a_rows.iter().any(|r| r.len() != n) || b_vec.len() != n {
        return Err(CasError::MatrixError(
            "solve_linear_system requires matching square matrix A and vector b".to_owned(),
        ));
    }
    let mut aug: Vec<Vec<Expr>> = Vec::with_capacity(n);
    for r in 0..n {
        let mut row = a_rows[r].clone();
        row.push(b_vec[r].clone());
        aug.push(row);
    }

    for col in 0..n {
        // Choose simplest non-zero pivot in column `col`
        let mut piv = None;
        for (r, row_r) in aug.iter().enumerate().skip(col) {
            if !is_expr_zero(&row_r[col]) {
                if row_r[col].is_number() {
                    piv = Some(r);
                    break;
                }
                if piv.is_none() {
                    piv = Some(r);
                }
            }
        }
        let Some(p_row) = piv else {
            return Err(CasError::MatrixError(
                "Linear system is singular (zero pivot)".to_owned(),
            ));
        };
        aug.swap(col, p_row);
        let pivot_val = aug[col][col].clone();
        if !pivot_val.is_one() {
            for el in aug[col].iter_mut().skip(col) {
                if !el.is_exact_zero() {
                    *el = cancel(&Expr::div(el.clone(), pivot_val.clone()));
                }
            }
        }
        for r in 0..n {
            if r != col && !is_expr_zero(&aug[r][col]) {
                let fac = aug[r][col].clone();
                for c in col..=n {
                    if aug[col][c].is_exact_zero() {
                        continue;
                    }
                    let sub = Expr::mul(fac.clone(), aug[col][c].clone());
                    aug[r][c] = cancel(&Expr::sub(aug[r][c].clone(), sub));
                }
            }
        }
    }

    Ok((0..n)
        .map(|i| simplify(&aug[i][n], &Assumptions::new()))
        .collect())
}

/// Exact symbolic matrix inverse `A^-1`.
pub fn mat_inv(m: &Expr) -> CasResult<Expr> {
    let rows = require_square(m)?;
    let n = rows.len();

    if n == 1 {
        if is_expr_zero(&rows[0][0]) {
            return Err(CasError::MatrixError("Matrix is singular (det = 0)".to_owned()));
        }
        return Ok(Expr::Matrix(vec![vec![cancel(&Expr::div(
            Expr::one(),
            rows[0][0].clone(),
        ))]]));
    }

    // Fast diagonal matrix inverse (preserves clean `1/a`, `1/(2*MPa)` forms!)
    if is_upper_triangular(rows) && is_lower_triangular(rows) {
        let mut out = vec![vec![Expr::zero(); n]; n];
        for i in 0..n {
            if is_expr_zero(&rows[i][i]) {
                return Err(CasError::MatrixError("Diagonal matrix is singular".to_owned()));
            }
            out[i][i] = cancel(&Expr::div(Expr::one(), rows[i][i].clone()));
        }
        return Ok(Expr::Matrix(out));
    }

    // Direct adjugate formula for 2x2 and 3x3 (avoids intermediate rational expression swell!)
    if n <= 3 {
        let d = det_rows(rows);
        if is_expr_zero(&d) {
            return Err(CasError::MatrixError("Matrix is singular (det = 0)".to_owned()));
        }
        let mut out = vec![vec![Expr::zero(); n]; n];
        for (c, out_col) in out.iter_mut().enumerate() {
            for (r, slot) in out_col.iter_mut().enumerate() {
                let minor = submatrix_excluding(rows, r, c);
                let mut cof = det_rows(&minor);
                if (r + c) % 2 == 1 {
                    cof = Expr::neg(cof);
                }
                // Transpose: adj[c][r] = cof(r, c)
                *slot = simplify(&cancel(&Expr::div(cof, d.clone())), &Assumptions::new());
            }
        }
        return Ok(Expr::Matrix(out));
    }

    // Gauss-Jordan elimination on `[A | I]` for `n >= 4`
    let mut aug: Vec<Vec<Expr>> = Vec::with_capacity(n);
    for (r, src_row) in rows.iter().enumerate() {
        let mut row = src_row.clone();
        for c in 0..n {
            row.push(if r == c { Expr::one() } else { Expr::zero() });
        }
        aug.push(row);
    }

    for col in 0..n {
        let mut piv = None;
        for (r, row_r) in aug.iter().enumerate().skip(col) {
            if !is_expr_zero(&row_r[col]) {
                if row_r[col].is_number() {
                    piv = Some(r);
                    break;
                }
                if piv.is_none() {
                    piv = Some(r);
                }
            }
        }
        let Some(pr) = piv else {
            return Err(CasError::MatrixError("Matrix is singular (det = 0)".to_owned()));
        };
        aug.swap(col, pr);
        let pv = aug[col][col].clone();
        if !pv.is_one() {
            for el in aug[col].iter_mut().skip(col) {
                if !el.is_exact_zero() {
                    *el = cancel(&Expr::div(el.clone(), pv.clone()));
                }
            }
        }
        for r in 0..n {
            if r != col && !is_expr_zero(&aug[r][col]) {
                let fac = aug[r][col].clone();
                for c in col..(2 * n) {
                    if aug[col][c].is_exact_zero() {
                        continue;
                    }
                    let sub = Expr::mul(fac.clone(), aug[col][c].clone());
                    aug[r][c] = cancel(&Expr::sub(aug[r][c].clone(), sub));
                }
            }
        }
    }

    let inv_rows: Vec<Vec<Expr>> = aug
        .into_iter()
        .map(|row| {
            row[n..]
                .iter()
                .map(|el| simplify(el, &Assumptions::new()))
                .collect()
        })
        .collect();
    Ok(Expr::Matrix(inv_rows))
}

/// Characteristic polynomial `det(var * I - A)`.
pub fn mat_charpoly(m: &Expr, var: &str) -> CasResult<Expr> {
    let rows = require_square(m)?;
    let n = rows.len();
    let lam = Expr::sym(var);
    let mut shifted = vec![vec![Expr::zero(); n]; n];
    for r in 0..n {
        for c in 0..n {
            shifted[r][c] = if r == c {
                Expr::sub(lam.clone(), rows[r][c].clone())
            } else {
                Expr::neg(rows[r][c].clone())
            };
        }
    }
    Ok(expand(&det_rows(&shifted)))
}

/// Symbolic eigenvalues repeated by algebraic multiplicity.
/// Supports diagonal/triangular matrices of any dimension, arbitrary `2x2` and `3x3`,
/// and higher-dimensional matrices whose characteristic polynomial factors cleanly.
pub fn mat_eigenvals(m: &Expr) -> CasResult<Vec<Expr>> {
    let rows = require_square(m)?;
    let n = rows.len();

    // 1. Triangular or diagonal matrix: eigenvalues are exact diagonal entries (with multiplicity!)
    if is_upper_triangular(rows) || is_lower_triangular(rows) {
        return Ok((0..n)
            .map(|i| simplify(&rows[i][i], &Assumptions::new()))
            .collect());
    }

    // 2. General 2x2: lambda^2 - tr*lambda + det = 0
    if n == 2 {
        let tr = simplify(&Expr::add(rows[0][0].clone(), rows[1][1].clone()), &Assumptions::new());
        let d = simplify(&det_rows(rows), &Assumptions::new());
        let disc = simplify(
            &expand(&Expr::sub(
                Expr::pow(tr.clone(), Expr::int(2)),
                Expr::mul(Expr::int(4), d),
            )),
            &Assumptions::new(),
        );
        // Check if disc is an exact symbolic square (e.g. `4*k^2` -> `2*k` even without positive assumptions, since +-sqrt cancels sign!)
        let sqrt_d = simplify_pm_sqrt(&disc);
        let l1 = simplify(&cancel(&Expr::div(Expr::add(tr.clone(), sqrt_d.clone()), Expr::int(2))), &Assumptions::new());
        let l2 = simplify(&cancel(&Expr::div(Expr::sub(tr, sqrt_d), Expr::int(2))), &Assumptions::new());
        return Ok(vec![l1, l2]);
    }

    // 3. General n >= 3: compute characteristic polynomial and solve with multiplicity preservation
    let lam_var = "__om_lam__";
    let cp = mat_charpoly(m, lam_var)?;
    let factored = factor(&cp);

    let mut out = Vec::new();
    for fac in factored.mul_factors() {
        if !fac.contains_var(lam_var) {
            continue;
        }
        let (base, mult) = match fac {
            Expr::Pow(b, e) if e.as_i64().is_some_and(|k| k >= 1) => {
                (*b, e.as_i64().unwrap() as usize)
            }
            other => (other, 1usize),
        };
        let roots = solve_charpoly_factor(&base, lam_var)?;
        for _ in 0..mult {
            out.extend(roots.clone());
        }
    }

    if out.len() != n {
        // Fallback: direct `solve` on full characteristic polynomial
        let direct = crate::solve::solve(&cp, lam_var, &Assumptions::new())?;
        if !direct.is_empty() {
            return Ok(direct);
        }
        return Err(CasError::Unsupported(format!(
            "Could not compute closed-form eigenvalues for {n}x{n} matrix"
        )));
    }
    Ok(out)
}

fn solve_charpoly_factor(poly_expr: &Expr, var: &str) -> CasResult<Vec<Expr>> {
    if let Some(ep) = ExprPoly::from_expr(poly_expr, var) {
        if ep.degree() == 1 {
            let root = simplify(
                &cancel(&Expr::div(Expr::neg(ep.coeffs[0].clone()), ep.coeffs[1].clone())),
                &Assumptions::new(),
            );
            return Ok(vec![root]);
        }
        if ep.degree() == 2 {
            let a = &ep.coeffs[2];
            let b = &ep.coeffs[1];
            let c = &ep.coeffs[0];
            let disc = simplify(
                &expand(&Expr::sub(
                    Expr::pow(b.clone(), Expr::int(2)),
                    Expr::mul_many(vec![Expr::int(4), a.clone(), c.clone()]),
                )),
                &Assumptions::new(),
            );
            let sq = simplify_pm_sqrt(&disc);
            let two_a = Expr::mul(Expr::int(2), a.clone());
            let r1 = simplify(&cancel(&Expr::div(Expr::add(Expr::neg(b.clone()), sq.clone()), two_a.clone())), &Assumptions::new());
            let r2 = simplify(&cancel(&Expr::div(Expr::sub(Expr::neg(b.clone()), sq), two_a)), &Assumptions::new());
            return Ok(vec![r1, r2]);
        }
    }
    crate::solve::solve(poly_expr, var, &Assumptions::new())
}

/// For `+- sqrt(disc)` where sign ambiguity cancels between `+` and `-` roots,
/// extract exact algebraic square root of monomial or polynomial squares (e.g. `4*k^2/m^2 -> 2*k/m`).
pub fn simplify_pm_sqrt(disc: &Expr) -> Expr {
    if disc.is_exact_zero() {
        return Expr::zero();
    }
    // Single term `c * prod f_i^(2*k_i)`
    let (coeff, rest) = disc.split_coeff();
    if coeff.is_positive() {
        let (sq_c, rem_c) = coeff.extract_square_root();
        let mut out_facs = vec![Expr::Num(sq_c)];
        let mut rem_facs = Vec::new();
        if !rem_c.is_one() {
            rem_facs.push(Expr::Num(crate::rational::Rat::from_bigint(rem_c)));
        }
        if !rest.is_one() {
            for f in rest.mul_factors() {
                if let Expr::Pow(ref b, ref e) = f
                    && let Some(k) = e.as_i64()
                    && k % 2 == 0
                {
                    out_facs.push(Expr::pow((**b).clone(), Expr::int(k / 2)));
                } else {
                    rem_facs.push(f);
                }
            }
        }
        if rem_facs.is_empty() {
            return Expr::mul_many(out_facs);
        }
        let inner = Expr::mul_many(rem_facs);
        out_facs.push(Expr::sqrt(inner));
        return Expr::mul_many(out_facs);
    }
    // Check factored form `(A)^2`
    let f = factor(disc);
    if let Expr::Pow(b, e) = &f
        && e.as_i64() == Some(2)
    {
        return (**b).clone();
    }
    Expr::sqrt(disc.clone())
}

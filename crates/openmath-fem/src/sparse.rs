use rayon::prelude::*;

/// Symmetric sparse matrix in Compressed Sparse Row (CSR) format.
///
/// Stores both lower and upper triangles with sorted column indices per row and
/// precomputed diagonal entry positions for fast SpMV, RCM ordering, and SSOR-PCG.
#[derive(Clone, Debug)]
pub struct CsrMatrix {
    pub n: usize,
    pub row_ptr: Vec<usize>,
    pub col_idx: Vec<usize>,
    pub values: Vec<f64>,
    pub diag_pos: Vec<usize>,
    pub diag: Vec<f64>,
}

impl CsrMatrix {
    /// Assemble a CSR matrix from per-row `(column, value)` accumulator buckets.
    ///
    /// Duplicate columns within each row are summed and sorted in ascending order.
    /// Rows with `n >= 256` are sorted and deduplicated in parallel with Rayon.
    pub fn from_row_buckets(n: usize, mut buckets: Vec<Vec<(u32, f64)>>) -> Self {
        debug_assert_eq!(buckets.len(), n);

        let collapse_row = |row: &mut Vec<(u32, f64)>| {
            if row.is_empty() {
                return;
            }
            row.sort_unstable_by_key(|&(c, _)| c);
            let mut write = 0usize;
            for read in 1..row.len() {
                if row[read].0 == row[write].0 {
                    row[write].1 += row[read].1;
                } else {
                    write += 1;
                    row[write] = row[read];
                }
            }
            row.truncate(write + 1);
        };

        if n >= 256 {
            buckets.par_iter_mut().for_each(collapse_row);
        } else {
            buckets.iter_mut().for_each(collapse_row);
        }

        let mut row_ptr = Vec::with_capacity(n + 1);
        row_ptr.push(0);
        for row in &buckets {
            row_ptr.push(row_ptr.last().copied().unwrap_or(0) + row.len());
        }
        let nnz = *row_ptr.last().unwrap_or(&0);
        let mut col_idx = Vec::with_capacity(nnz);
        let mut values = Vec::with_capacity(nnz);
        let mut diag_pos = vec![usize::MAX; n];
        let mut diag = vec![0.0_f64; n];

        for (r, row) in buckets.into_iter().enumerate() {
            let base = row_ptr[r];
            for (offset, (c, v)) in row.into_iter().enumerate() {
                let col = c as usize;
                col_idx.push(col);
                values.push(v);
                if col == r {
                    diag_pos[r] = base + offset;
                    diag[r] = v;
                }
            }
        }

        Self {
            n,
            row_ptr,
            col_idx,
            values,
            diag_pos,
            diag,
        }
    }

    /// Assemble a purely diagonal CSR matrix (e.g., lumped mass matrix).
    pub fn from_diagonal(diag_vals: Vec<f64>) -> Self {
        let n = diag_vals.len();
        let row_ptr: Vec<usize> = (0..=n).collect();
        let col_idx: Vec<usize> = (0..n).collect();
        let diag_pos: Vec<usize> = (0..n).collect();
        Self {
            n,
            row_ptr,
            col_idx,
            values: diag_vals.clone(),
            diag_pos,
            diag: diag_vals,
        }
    }

    #[inline]
    pub fn nnz(&self) -> usize {
        self.values.len()
    }

    /// Sparse matrix-vector product `y = A * x`.
    pub fn spmv(&self, x: &[f64], y: &mut [f64]) {
        debug_assert_eq!(x.len(), self.n);
        debug_assert_eq!(y.len(), self.n);

        if self.n >= 2048 {
            let row_ptr = &self.row_ptr;
            let col_idx = &self.col_idx;
            let values = &self.values;
            y.par_iter_mut().enumerate().for_each(|(r, yr)| {
                let start = row_ptr[r];
                let end = row_ptr[r + 1];
                let mut sum = 0.0_f64;
                for idx in start..end {
                    sum += values[idx] * x[col_idx[idx]];
                }
                *yr = sum;
            });
        } else {
            for (r, yr) in y.iter_mut().enumerate() {
                let start = self.row_ptr[r];
                let end = self.row_ptr[r + 1];
                let mut sum = 0.0_f64;
                for idx in start..end {
                    sum += self.values[idx] * x[self.col_idx[idx]];
                }
                *yr = sum;
            }
        }
    }

    /// Convenience helper returning a newly allocated `A * x`.
    pub fn mul_vec(&self, x: &[f64]) -> Vec<f64> {
        let mut y = vec![0.0_f64; self.n];
        self.spmv(x, &mut y);
        y
    }

    /// Compute quadratic form `x^T * A * y` using SpMV.
    pub fn bilinear_form(&self, x: &[f64], y: &[f64]) -> f64 {
        let mut sum = 0.0_f64;
        for (r, &xr) in x.iter().enumerate() {
            if xr == 0.0 {
                continue;
            }
            let start = self.row_ptr[r];
            let end = self.row_ptr[r + 1];
            let mut row_dot = 0.0_f64;
            for idx in start..end {
                row_dot += self.values[idx] * y[self.col_idx[idx]];
            }
            sum += xr * row_dot;
        }
        sum
    }

    /// Convert to a row-major dense matrix (intended only for small reduced systems).
    pub fn to_dense(&self) -> Vec<f64> {
        let mut dense = vec![0.0_f64; self.n * self.n];
        for r in 0..self.n {
            let start = self.row_ptr[r];
            let end = self.row_ptr[r + 1];
            let row_base = r * self.n;
            for idx in start..end {
                dense[row_base + self.col_idx[idx]] = self.values[idx];
            }
        }
        dense
    }
}

/// Scatter local dense symmetric `d x d` element matrices into free-DOF row buckets.
///
/// Each element provides `(global_dofs, flat_row_major_ke)`. Only entries where both
/// row and column map to free DOFs (`dof_to_free[d] >= 0`) are inserted.
pub fn assemble_free_csr<const D: usize>(
    n_free: usize,
    dof_to_free: &[i32],
    elem_blocks: &[([usize; D], [[f64; D]; D])],
    est_nnz_per_row: usize,
) -> CsrMatrix {
    let mut buckets: Vec<Vec<(u32, f64)>> = (0..n_free)
        .map(|r| {
            let mut row = Vec::with_capacity(est_nnz_per_row.max(1));
            // Always reserve the diagonal slot so `diag_pos[r]` is valid even when `rho == 0.0`
            // (allowing `added_masses` on massless structures and catching disconnected DOFs).
            row.push((r as u32, 0.0));
            row
        })
        .collect();

    for (dofs, ke) in elem_blocks {
        let mut free_map = [-1i32; D];
        for a in 0..D {
            free_map[a] = dof_to_free[dofs[a]];
        }
        for a in 0..D {
            let ra = free_map[a];
            if ra < 0 {
                continue;
            }
            let row_bucket = &mut buckets[ra as usize];
            let ke_row = &ke[a];
            for b in 0..D {
                let cb = free_map[b];
                if cb < 0 {
                    continue;
                }
                let val = ke_row[b];
                if val != 0.0 {
                    row_bucket.push((cb as u32, val));
                }
            }
        }
    }

    CsrMatrix::from_row_buckets(n_free, buckets)
}

/// Assemble a lumped diagonal CSR matrix from per-element nodal diagonal contributions.
pub fn assemble_free_lumped_mass<const D: usize>(
    n_free: usize,
    dof_to_free: &[i32],
    elem_diags: &[([usize; D], [f64; D])],
    added_dof_masses: &[(usize, f64)],
) -> CsrMatrix {
    let mut diag = vec![0.0_f64; n_free];
    for (dofs, me_diag) in elem_diags {
        for a in 0..D {
            let ra = dof_to_free[dofs[a]];
            if ra >= 0 {
                diag[ra as usize] += me_diag[a];
            }
        }
    }
    for &(dof, mass) in added_dof_masses {
        if dof < dof_to_free.len() {
            let ra = dof_to_free[dof];
            if ra >= 0 {
                diag[ra as usize] += mass;
            }
        }
    }
    CsrMatrix::from_diagonal(diag)
}

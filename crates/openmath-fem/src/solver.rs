use std::collections::VecDeque;

use crate::sparse::CsrMatrix;
use crate::{FemError, SolverMethod};

/// Unrolled safe dot product allowing LLVM to vectorize/pipeline FMA operations.
#[inline]
pub fn dot_slice(a: &[f64], b: &[f64]) -> f64 {
    debug_assert_eq!(a.len(), b.len());
    let mut s0 = 0.0_f64;
    let mut s1 = 0.0_f64;
    let mut s2 = 0.0_f64;
    let mut s3 = 0.0_f64;

    let (a_chunks, a_rem) = a.as_chunks::<4>();
    let (b_chunks, b_rem) = b.as_chunks::<4>();
    for (ax, bx) in a_chunks.iter().zip(b_chunks.iter()) {
        s0 += ax[0] * bx[0];
        s1 += ax[1] * bx[1];
        s2 += ax[2] * bx[2];
        s3 += ax[3] * bx[3];
    }
    let mut tail = 0.0_f64;
    for (&x, &y) in a_rem.iter().zip(b_rem.iter()) {
        tail += x * y;
    }
    (s0 + s1) + (s2 + s3) + tail
}

#[inline]
pub fn norm2(v: &[f64]) -> f64 {
    let mut scale = 0.0_f64;
    for &x in v {
        let ax = x.abs();
        if !ax.is_finite() {
            return ax;
        }
        if ax > scale {
            scale = ax;
        }
    }
    if scale == 0.0 {
        return 0.0;
    }
    let inv = 1.0 / scale;
    let mut sum_sq = 0.0_f64;
    for &x in v {
        let t = x * inv;
        sum_sq += t * t;
    }
    scale * sum_sq.sqrt()
}

/// Compute Reverse Cuthill-McKee (RCM) bandwidth-reducing permutation `(perm, inv_perm)`.
///
/// `perm[new_idx] = old_idx`, `inv_perm[old_idx] = new_idx`.
pub fn rcm_ordering(a: &CsrMatrix) -> (Vec<usize>, Vec<usize>) {
    let n = a.n;
    if n == 0 {
        return (Vec::new(), Vec::new());
    }

    let deg: Vec<usize> = (0..n).map(|r| a.row_ptr[r + 1] - a.row_ptr[r]).collect();
    let mut visited = vec![false; n];
    let mut perm = Vec::with_capacity(n);
    let mut level_buf = vec![0usize; n];
    let mut queue = VecDeque::new();
    let mut neighbors = Vec::new();

    // Find a pseudo-peripheral start node in the unvisited component containing `seed` (George-Liu).
    let find_start = |seed: usize, visited: &[bool], level_buf: &mut [usize]| -> usize {
        let mut curr = seed;
        let mut best_depth = 0usize;
        let mut q = VecDeque::new();
        let mut touched = Vec::new();

        for _ in 0..4 {
            touched.clear();
            q.clear();
            q.push_back(curr);
            level_buf[curr] = 1;
            touched.push(curr);

            let mut max_lvl = 1usize;
            while let Some(u) = q.pop_front() {
                let lu = level_buf[u];
                for &v in &a.col_idx[a.row_ptr[u]..a.row_ptr[u + 1]] {
                    if !visited[v] && level_buf[v] == 0 {
                        let lv = lu + 1;
                        level_buf[v] = lv;
                        if lv > max_lvl {
                            max_lvl = lv;
                        }
                        touched.push(v);
                        q.push_back(v);
                    }
                }
            }

            let mut next_node = curr;
            let mut min_deg = usize::MAX;
            for &u in &touched {
                if level_buf[u] == max_lvl && deg[u] < min_deg {
                    min_deg = deg[u];
                    next_node = u;
                }
            }
            for &u in &touched {
                level_buf[u] = 0;
            }
            if max_lvl <= best_depth || next_node == curr {
                break;
            }
            best_depth = max_lvl;
            curr = next_node;
        }
        curr
    };

    for start_scan in 0..n {
        if visited[start_scan] {
            continue;
        }
        // Pick minimum-degree node in remaining unvisited scan or refine via George-Liu.
        let seed = find_start(start_scan, &visited, &mut level_buf);
        let comp_start = perm.len();
        visited[seed] = true;
        queue.push_back(seed);

        while let Some(u) = queue.pop_front() {
            perm.push(u);
            neighbors.clear();
            for &v in &a.col_idx[a.row_ptr[u]..a.row_ptr[u + 1]] {
                if !visited[v] {
                    neighbors.push(v);
                }
            }
            neighbors.sort_unstable_by_key(|&v| (deg[v], v));
            for &v in &neighbors {
                if !visited[v] {
                    visited[v] = true;
                    queue.push_back(v);
                }
            }
        }
        // Reverse each connected component (Reverse Cuthill-McKee)
        perm[comp_start..].reverse();
    }

    let mut inv_perm = vec![0usize; n];
    for (new_idx, &old_idx) in perm.iter().enumerate() {
        inv_perm[old_idx] = new_idx;
    }
    (perm, inv_perm)
}

/// Profile statistics for a symmetric matrix under permutation `perm`/`inv_perm`.
pub fn skyline_profile_stats(a: &CsrMatrix, perm: &[usize], inv_perm: &[usize]) -> (Vec<usize>, usize, usize) {
    let n = a.n;
    let mut col_start = vec![0usize; n];
    let mut total_nnz = 0usize;
    let mut max_bw = 0usize;

    for new_r in 0..n {
        let old_r = perm[new_r];
        let mut min_c = new_r;
        for &old_c in &a.col_idx[a.row_ptr[old_r]..a.row_ptr[old_r + 1]] {
            let new_c = inv_perm[old_c];
            if new_c < min_c {
                min_c = new_c;
            }
        }
        col_start[new_r] = min_c;
        let bw = new_r - min_c;
        if bw > max_bw {
            max_bw = bw;
        }
        total_nnz = total_nnz.saturating_add(bw + 1);
    }
    (col_start, total_nnz, max_bw)
}

/// Exact Row-Skyline (Profile) Cholesky factorization `P * K * P^T = L * L^T`.
#[derive(Clone, Debug)]
pub struct SkylineCholesky {
    pub n: usize,
    pub perm: Vec<usize>,
    pub inv_perm: Vec<usize>,
    pub col_start: Vec<usize>,
    pub row_offset: Vec<usize>,
    /// Lower-triangular factor `L` stored row-by-row from `col_start[i]` to `i` inclusive.
    pub data: Vec<f64>,
}

impl SkylineCholesky {
    /// Factorize symmetric positive definite `a` using RCM ordering and profile Cholesky.
    pub fn factorize(a: &CsrMatrix) -> Result<Self, FemError> {
        let (perm, inv_perm) = rcm_ordering(a);
        let (col_start, total_nnz, _max_bw) = skyline_profile_stats(a, &perm, &inv_perm);
        Self::factorize_with_profile(a, perm, inv_perm, col_start, total_nnz)
    }

    /// Factorize with precomputed RCM ordering and skyline profile.
    pub fn factorize_with_profile(
        a: &CsrMatrix,
        perm: Vec<usize>,
        inv_perm: Vec<usize>,
        col_start: Vec<usize>,
        total_nnz: usize,
    ) -> Result<Self, FemError> {
        let n = a.n;
        const MAX_SKYLINE_NNZ: usize = 24_000_000;
        if total_nnz > MAX_SKYLINE_NNZ {
            return Err(FemError::LimitExceeded(format!(
                "Skyline Cholesky profile size ({total_nnz} entries) exceeds direct solver memory cap ({MAX_SKYLINE_NNZ}); use 'auto' or 'ssor_pcg'"
            )));
        }
        let mut row_offset = Vec::with_capacity(n + 1);
        row_offset.push(0);
        for i in 0..n {
            row_offset.push(row_offset[i] + (i - col_start[i] + 1));
        }
        debug_assert_eq!(row_offset[n], total_nnz);

        let mut data = vec![0.0_f64; total_nnz];
        let mut max_diag = 0.0_f64;

        // Scatter lower triangle of P * A * P^T into row skyline buffer.
        for new_r in 0..n {
            let old_r = perm[new_r];
            let ci = col_start[new_r];
            let base = row_offset[new_r];
            let start = a.row_ptr[old_r];
            let end = a.row_ptr[old_r + 1];
            for idx in start..end {
                let new_c = inv_perm[a.col_idx[idx]];
                if new_c <= new_r {
                    let v = a.values[idx];
                    data[base + (new_c - ci)] = v;
                    if new_c == new_r {
                        if !v.is_finite() || v <= 0.0 {
                            return Err(FemError::SingularSystem(
                                "Stiffness matrix has non-positive or non-finite diagonal entry (unconstrained or disconnected DOF)".to_owned(),
                            ));
                        }
                        if v > max_diag {
                            max_diag = v;
                        }
                    }
                }
            }
        }

        if max_diag <= 0.0 || !max_diag.is_finite() {
            return Err(FemError::SingularSystem(
                "Stiffness matrix is identically zero or non-finite".to_owned(),
            ));
        }

        // Row-oriented Cholesky L * L^T = A_perm without unsafe code (via split_at_mut).
        for i in 0..n {
            let ci = col_start[i];
            let off_i = row_offset[i];
            let len_i = i - ci + 1;
            let (prev, curr_and_rest) = data.split_at_mut(off_i);
            let row_i = &mut curr_and_rest[..len_i];

            for j in ci..i {
                let cj = col_start[j];
                let off_j = row_offset[j];
                let len_j = j - cj + 1;
                let row_j = &prev[off_j..off_j + len_j];
                let l_jj = row_j[len_j - 1];

                let k_start = ci.max(cj);
                let sum = if k_start < j {
                    let a_slice = &row_i[(k_start - ci)..(j - ci)];
                    let b_slice = &row_j[(k_start - cj)..(j - cj)];
                    dot_slice(a_slice, b_slice)
                } else {
                    0.0
                };
                row_i[j - ci] = (row_i[j - ci] - sum) / l_jj;
            }

            let off_diag_slice = &row_i[..(len_i - 1)];
            let sum_sq = dot_slice(off_diag_slice, off_diag_slice);
            let a_ii = row_i[len_i - 1];
            let pivot = a_ii - sum_sq;
            let tol_pivot = 1e-12 * a_ii.abs().max(max_diag * 1e-14);
            if !pivot.is_finite() || pivot <= tol_pivot {
                return Err(FemError::SingularSystem(format!(
                    "Stiffness matrix is singular or indefinite at permuted row {i} (pivot={pivot:.3e} <= {tol_pivot:.3e}; possible unconstrained rigid-body mode)"
                )));
            }
            row_i[len_i - 1] = pivot.sqrt();
        }

        Ok(Self {
            n,
            perm,
            inv_perm,
            col_start,
            row_offset,
            data,
        })
    }

    /// Solve `K * x = rhs` in the original (unpermuted) DOF ordering.
    pub fn solve(&self, rhs: &[f64]) -> Vec<f64> {
        let mut x = vec![0.0_f64; self.n];
        self.solve_into(rhs, &mut x);
        x
    }

    /// Solve `K * out = rhs` using pre-allocated workspace.
    pub fn solve_into(&self, rhs: &[f64], out: &mut [f64]) {
        let n = self.n;
        debug_assert_eq!(rhs.len(), n);
        debug_assert_eq!(out.len(), n);

        let mut work = vec![0.0_f64; n];
        for i in 0..n {
            work[i] = rhs[self.perm[i]];
        }

        // Forward substitution: L * y = P * rhs
        for i in 0..n {
            let ci = self.col_start[i];
            let off_i = self.row_offset[i];
            let len_i = i - ci + 1;
            let row_i = &self.data[off_i..off_i + len_i];
            let sum = if ci < i {
                dot_slice(&row_i[..(len_i - 1)], &work[ci..i])
            } else {
                0.0
            };
            work[i] = (work[i] - sum) / row_i[len_i - 1];
        }

        // Backward substitution: L^T * z = y
        for i in (0..n).rev() {
            let ci = self.col_start[i];
            let off_i = self.row_offset[i];
            let len_i = i - ci + 1;
            let row_i = &self.data[off_i..off_i + len_i];
            let zi = work[i] / row_i[len_i - 1];
            work[i] = zi;
            if ci < i && zi != 0.0 {
                let target = &mut work[ci..i];
                for (wk, &lik) in target.iter_mut().zip(&row_i[..(len_i - 1)]) {
                    *wk -= lik * zi;
                }
            }
        }

        for i in 0..n {
            out[self.perm[i]] = work[i];
        }
    }
}

/// Apply symmetric SSOR preconditioner (`omega = 0.0` reduces to Jacobi) on scaled CSR matrix `A`.
fn apply_ssor_precond(a: &CsrMatrix, omega: f64, r: &[f64], z: &mut [f64], y: &mut [f64]) {
    let n = a.n;
    if omega <= 0.0 {
        for i in 0..n {
            z[i] = r[i] / a.diag[i];
        }
        return;
    }

    // Forward sweep: (D + omega * L) * y = r
    for i in 0..n {
        let start = a.row_ptr[i];
        let dpos = a.diag_pos[i];
        let mut sum = 0.0_f64;
        for idx in start..dpos {
            sum += a.values[idx] * y[a.col_idx[idx]];
        }
        y[i] = (r[i] - omega * sum) / a.diag[i];
    }

    // Backward sweep: (D + omega * U) * z = D * y
    for i in (0..n).rev() {
        let dpos = a.diag_pos[i];
        let end = a.row_ptr[i + 1];
        let mut sum = 0.0_f64;
        for idx in (dpos + 1)..end {
            sum += a.values[idx] * z[a.col_idx[idx]];
        }
        z[i] = (a.diag[i] * y[i] - omega * sum) / a.diag[i];
    }
}

/// Solve SPD system `A * x = b` via Jacobi- or SSOR-preconditioned Conjugate Gradient
/// on the symmetrically diagonally-scaled system `D^{-1/2} A D^{-1/2}`.
pub fn solve_pcg(
    a: &CsrMatrix,
    b: &[f64],
    omega: f64,
    tol: f64,
    max_iters: usize,
) -> Result<(Vec<f64>, usize, f64), FemError> {
    let n = a.n;
    if n == 0 {
        return Ok((Vec::new(), 0, 0.0));
    }

    // Validate positive diagonal entries and build symmetric diagonal scaling D^{-1/2}.
    let mut inv_sqrt_d = vec![0.0_f64; n];
    for i in 0..n {
        let d = a.diag[i];
        if a.diag_pos[i] == usize::MAX || !d.is_finite() || d <= 0.0 {
            return Err(FemError::SingularSystem(format!(
                "Stiffness matrix has non-positive or missing diagonal at free DOF {i}"
            )));
        }
        inv_sqrt_d[i] = 1.0 / d.sqrt();
    }

    let b_norm = norm2(b);
    if !b_norm.is_finite() {
        return Err(FemError::InvalidInput(
            "Load vector norm is not finite".to_owned(),
        ));
    }
    if b_norm == 0.0 {
        return Ok((vec![0.0_f64; n], 0, 0.0));
    }

    // Build diagonally scaled matrix A_s = D^{-1/2} A D^{-1/2} (unit diagonal).
    let mut scaled_values = vec![0.0_f64; a.values.len()];
    for r in 0..n {
        let sr = inv_sqrt_d[r];
        let start = a.row_ptr[r];
        let end = a.row_ptr[r + 1];
        for idx in start..end {
            scaled_values[idx] = a.values[idx] * sr * inv_sqrt_d[a.col_idx[idx]];
        }
    }
    let a_s = CsrMatrix {
        n,
        row_ptr: a.row_ptr.clone(),
        col_idx: a.col_idx.clone(),
        values: scaled_values,
        diag_pos: a.diag_pos.clone(),
        diag: vec![1.0_f64; n],
    };

    // Scale RHS to unit norm so inner dot products never overflow/underflow on extreme loads.
    let inv_b_norm = 1.0 / b_norm;
    let bs_raw: Vec<f64> = (0..n).map(|i| (b[i] * inv_b_norm) * inv_sqrt_d[i]).collect();
    let bs_scale = norm2(&bs_raw);
    if !bs_scale.is_finite() || bs_scale == 0.0 {
        return Err(FemError::SolverFailed(
            "Scaled load vector norm is degenerate or non-finite".to_owned(),
        ));
    }
    let bs: Vec<f64> = bs_raw.iter().map(|&v| v / bs_scale).collect();
    let bs_norm = 1.0_f64;
    let inner_tol = (tol * 0.25).clamp(1e-13, 1e-4);

    let mut x = vec![0.0_f64; n];
    let mut r = bs;
    let mut z = vec![0.0_f64; n];
    let mut y_tmp = vec![0.0_f64; n];
    let mut p = vec![0.0_f64; n];
    let mut ap = vec![0.0_f64; n];

    apply_ssor_precond(&a_s, omega, &r, &mut z, &mut y_tmp);
    p.copy_from_slice(&z);
    let mut rz = dot_slice(&r, &z);
    if !rz.is_finite() || rz < 0.0 {
        return Err(FemError::SingularSystem(
            "Preconditioner breakdown (matrix is not positive definite)".to_owned(),
        ));
    }

    let mut iters = 0usize;
    let mut converged = false;
    for iter in 1..=max_iters {
        iters = iter;
        a_s.spmv(&p, &mut ap);
        let pap = dot_slice(&p, &ap);
        if !pap.is_finite() || pap <= 1e-30 * dot_slice(&p, &p).max(1e-30) {
            return Err(FemError::SingularSystem(
                "PCG detected non-positive curvature p^T K p <= 0 (singular or unconstrained structure)".to_owned(),
            ));
        }
        let alpha = rz / pap;
        for i in 0..n {
            x[i] += alpha * p[i];
            r[i] -= alpha * ap[i];
        }
        let r_norm = norm2(&r);
        if !r_norm.is_finite() {
            return Err(FemError::SolverFailed(
                "PCG diverged to non-finite residual".to_owned(),
            ));
        }
        if r_norm <= inner_tol * bs_norm {
            converged = true;
            break;
        }
        apply_ssor_precond(&a_s, omega, &r, &mut z, &mut y_tmp);
        let rz_new = dot_slice(&r, &z);
        if !rz_new.is_finite() || rz_new <= 0.0 {
            // Recompute exact residual to check if we actually converged.
            break;
        }
        let beta = rz_new / rz;
        for i in 0..n {
            p[i] = z[i] + beta * p[i];
        }
        rz = rz_new;
    }

    // Unscale x_orig = b_norm * bs_scale * D^{-1/2} * x
    let mut u = Vec::with_capacity(n);
    for i in 0..n {
        let val = (x[i] * bs_scale) * inv_sqrt_d[i] * b_norm;
        if !val.is_finite() {
            return Err(FemError::SolverFailed(
                "PCG produced non-finite displacement (overflow)".to_owned(),
            ));
        }
        u.push(val);
    }

    // True unscaled residual verification ||K u - f||_2 / ||f||_2 (overflow-safe)
    let mut ku = vec![0.0_f64; n];
    a.spmv(&u, &mut ku);
    let diff: Vec<f64> = (0..n).map(|i| ku[i] - b[i]).collect();
    let rel_res = norm2(&diff) / b_norm;
    if !rel_res.is_finite() {
        return Err(FemError::SolverFailed(
            "PCG produced non-finite solution".to_owned(),
        ));
    }
    if rel_res > tol && !converged {
        return Err(FemError::SolverFailed(format!(
            "PCG failed to converge within {max_iters} iterations (rel_residual={rel_res:.3e} > tol={tol:.3e})"
        )));
    }
    if rel_res > tol * 10.0 {
        return Err(FemError::SolverFailed(format!(
            "PCG true residual {rel_res:.3e} exceeds tolerance {tol:.3e} (ill-conditioned or unconstrained system)"
        )));
    }

    Ok((u, iters, rel_res))
}

/// Result of solving `K_ff * u_f = f_f`.
pub struct LinearSolveOutcome {
    pub u: Vec<f64>,
    pub solver_used: &'static str,
    pub iterations: usize,
    pub rel_residual: f64,
}

/// Auto-selecting SPD solver: RCM Skyline Cholesky for small/medium-bandwidth systems,
/// SSOR-PCG / Jacobi-PCG for huge or explicitly requested iterative systems.
pub fn solve_spd(
    k: &CsrMatrix,
    f: &[f64],
    method: SolverMethod,
    tol: f64,
    max_pcg_iters: usize,
) -> Result<LinearSolveOutcome, FemError> {
    let n = k.n;
    if n == 0 {
        return Ok(LinearSolveOutcome {
            u: Vec::new(),
            solver_used: "trivial",
            iterations: 0,
            rel_residual: 0.0,
        });
    }

    let f_norm = norm2(f);

    let run_direct = |k: &CsrMatrix,
                      perm: Vec<usize>,
                      inv_perm: Vec<usize>,
                      col_start: Vec<usize>,
                      total_nnz: usize|
     -> Result<LinearSolveOutcome, FemError> {
        let chol = SkylineCholesky::factorize_with_profile(k, perm, inv_perm, col_start, total_nnz)?;
        if !f_norm.is_finite() {
            return Err(FemError::InvalidInput(
                "Load vector norm is not finite".to_owned(),
            ));
        }
        if f_norm == 0.0 {
            return Ok(LinearSolveOutcome {
                u: vec![0.0_f64; n],
                solver_used: "skyline_cholesky",
                iterations: 1,
                rel_residual: 0.0,
            });
        }
        // Solve on unit-scaled RHS to prevent intermediate overflow/underflow on extreme loads.
        let inv_f_norm = 1.0 / f_norm;
        let f_unit: Vec<f64> = f.iter().map(|&v| v * inv_f_norm).collect();
        let mut u_unit = chol.solve(&f_unit);
        let mut ku = vec![0.0_f64; n];
        k.spmv(&u_unit, &mut ku);
        let mut r: Vec<f64> = (0..n).map(|i| f_unit[i] - ku[i]).collect();
        let mut rel_res = norm2(&r);

        // One step of iterative refinement when condition number is elevated
        if rel_res > 1e-12 && rel_res.is_finite() {
            let du = chol.solve(&r);
            for i in 0..n {
                u_unit[i] += du[i];
            }
            k.spmv(&u_unit, &mut ku);
            for i in 0..n {
                r[i] = f_unit[i] - ku[i];
            }
            rel_res = norm2(&r);
        }

        let mut u = Vec::with_capacity(n);
        for &val in &u_unit {
            let scaled = val * f_norm;
            if !scaled.is_finite() {
                return Err(FemError::SolverFailed(
                    "Skyline Cholesky displacement overflowed to non-finite value".to_owned(),
                ));
            }
            u.push(scaled);
        }

        if !rel_res.is_finite() || rel_res > tol.max(1e-6) {
            return Err(FemError::SolverFailed(format!(
                "Skyline Cholesky residual {rel_res:.3e} exceeded tolerance {tol:.3e}"
            )));
        }

        Ok(LinearSolveOutcome {
            u,
            solver_used: "skyline_cholesky",
            iterations: 1,
            rel_residual: rel_res,
        })
    };

    match method {
        SolverMethod::DirectCholesky => {
            let (perm, inv_perm) = rcm_ordering(k);
            let (col_start, total_nnz, _bw) = skyline_profile_stats(k, &perm, &inv_perm);
            run_direct(k, perm, inv_perm, col_start, total_nnz)
        }
        SolverMethod::SsorPcg => {
            if f_norm == 0.0 {
                // Still validate positive definiteness on small systems or diagonal check
                if n <= 2000 {
                    let _ = SkylineCholesky::factorize(k)?;
                } else {
                    for i in 0..n {
                        if k.diag_pos[i] == usize::MAX || k.diag[i] <= 0.0 || !k.diag[i].is_finite() {
                            return Err(FemError::SingularSystem(
                                "Non-positive stiffness diagonal".to_owned(),
                            ));
                        }
                    }
                }
                return Ok(LinearSolveOutcome {
                    u: vec![0.0_f64; n],
                    solver_used: "ssor_pcg",
                    iterations: 0,
                    rel_residual: 0.0,
                });
            }
            let (u, iters, rel_res) = solve_pcg(k, f, 1.15, tol, max_pcg_iters)?;
            Ok(LinearSolveOutcome {
                u,
                solver_used: "ssor_pcg",
                iterations: iters,
                rel_residual: rel_res,
            })
        }
        SolverMethod::JacobiPcg => {
            if f_norm == 0.0 {
                if n <= 2000 {
                    let _ = SkylineCholesky::factorize(k)?;
                }
                return Ok(LinearSolveOutcome {
                    u: vec![0.0_f64; n],
                    solver_used: "jacobi_pcg",
                    iterations: 0,
                    rel_residual: 0.0,
                });
            }
            let (u, iters, rel_res) = solve_pcg(k, f, 0.0, tol, max_pcg_iters)?;
            Ok(LinearSolveOutcome {
                u,
                solver_used: "jacobi_pcg",
                iterations: iters,
                rel_residual: rel_res,
            })
        }
        SolverMethod::Auto => {
            let (perm, inv_perm) = rcm_ordering(k);
            let (col_start, total_nnz, max_bw) = skyline_profile_stats(k, &perm, &inv_perm);
            // Skyline Cholesky uses O(total_nnz) memory and O(sum_i bw_i^2) ops; fast up to ~12M profile entries.
            if total_nnz <= 12_000_000 && max_bw <= 1_800 {
                run_direct(k, perm, inv_perm, col_start, total_nnz)
            } else {
                let (u, iters, rel_res) = solve_pcg(k, f, 1.15, tol, max_pcg_iters)?;
                Ok(LinearSolveOutcome {
                    u,
                    solver_used: "ssor_pcg",
                    iterations: iters,
                    rel_residual: rel_res,
                })
            }
        }
    }
}

use std::f64::consts::TAU;

use rayon::prelude::*;

use crate::solver::{SkylineCholesky, dot_slice, norm2, rcm_ordering, skyline_profile_stats, solve_pcg};
use crate::sparse::CsrMatrix;
use crate::FemError;

/// Cyclic Jacobi eigensolver for a real symmetric `n x n` matrix (row-major).
///
/// Returns `(eigenvalues, eigenvectors)` sorted in ascending order of eigenvalues.
/// `eigenvectors` is stored row-major (`v[row * n + col]` is component `row` of eigenvector `col`).
pub fn jacobi_symmetric_eigen(a_in: &[f64], n: usize) -> (Vec<f64>, Vec<f64>) {
    if n == 0 {
        return (Vec::new(), Vec::new());
    }
    let mut a = a_in.to_vec();
    // Enforce exact symmetry and find scale for overflow/underflow-free Jacobi sweeps.
    let mut scale = 0.0_f64;
    for i in 0..n {
        scale = scale.max(a[i * n + i].abs());
        for j in (i + 1)..n {
            let avg = 0.5 * (a[i * n + j] + a[j * n + i]);
            a[i * n + j] = avg;
            a[j * n + i] = avg;
            scale = scale.max(avg.abs());
        }
    }

    let mut v = vec![0.0_f64; n * n];
    for i in 0..n {
        v[i * n + i] = 1.0;
    }

    if scale == 0.0 || !scale.is_finite() {
        let eigs: Vec<f64> = (0..n).map(|i| a[i * n + i]).collect();
        return (eigs, v);
    }

    let inv_scale = 1.0 / scale;
    for val in &mut a {
        *val *= inv_scale;
    }

    let max_sweeps = 100usize;
    for _sweep in 0..max_sweeps {
        let mut max_off = 0.0_f64;
        let mut max_diag = 0.0_f64;
        for i in 0..n {
            let d = a[i * n + i].abs();
            if d > max_diag {
                max_diag = d;
            }
            for j in (i + 1)..n {
                let off = a[i * n + j].abs();
                if off > max_off {
                    max_off = off;
                }
            }
        }
        if max_off <= 1e-15 * max_diag.max(1e-300) {
            break;
        }

        let thresh = max_off * 1e-3;
        for p in 0..n {
            for q in (p + 1)..n {
                let apq = a[p * n + q];
                if apq.abs() <= thresh && apq.abs() <= 1e-15 * max_diag.max(1e-300) {
                    continue;
                }
                if apq == 0.0 {
                    continue;
                }
                let app = a[p * n + p];
                let aqq = a[q * n + q];
                let tau = (aqq - app) / (2.0 * apq);
                let t = if tau >= 0.0 {
                    1.0 / (tau + (1.0 + tau * tau).sqrt())
                } else {
                    -1.0 / (-tau + (1.0 + tau * tau).sqrt())
                };
                let c = 1.0 / (1.0 + t * t).sqrt();
                let s = t * c;

                a[p * n + p] = app - t * apq;
                a[q * n + q] = aqq + t * apq;
                a[p * n + q] = 0.0;
                a[q * n + p] = 0.0;

                for r in 0..n {
                    if r == p || r == q {
                        continue;
                    }
                    let arp = a[r * n + p];
                    let arq = a[r * n + q];
                    let nrp = c * arp - s * arq;
                    let nrq = s * arp + c * arq;
                    a[r * n + p] = nrp;
                    a[p * n + r] = nrp;
                    a[r * n + q] = nrq;
                    a[q * n + r] = nrq;
                }

                for r in 0..n {
                    let vrp = v[r * n + p];
                    let vrq = v[r * n + q];
                    v[r * n + p] = c * vrp - s * vrq;
                    v[r * n + q] = s * vrp + c * vrq;
                }
            }
        }
    }

    let mut pairs: Vec<(f64, usize)> = (0..n).map(|i| (a[i * n + i] * scale, i)).collect();
    pairs.sort_by(|x, y| x.0.total_cmp(&y.0));

    let mut eigs = Vec::with_capacity(n);
    let mut vecs = vec![0.0_f64; n * n];
    for (new_col, &(val, old_col)) in pairs.iter().enumerate() {
        eigs.push(val);
        for row in 0..n {
            vecs[row * n + new_col] = v[row * n + old_col];
        }
    }
    (eigs, vecs)
}

/// Exact Guyan-Schur dynamic flexibility modal solver for symmetric SPD `K` and PSD `M`.
///
/// Factorizes the active mass subspace `M = S_m S_m^T` (`S_m` is `n x r`, `r = rank(M)`),
/// computes exact static condensation `X = K^{-1} S_m`, and solves the reduced symmetric
/// eigenproblem `G u = mu u` where `G = S_m^T K^{-1} S_m` (`mu = 1 / lambda`).
/// Full mode shapes `phi = X u` automatically recover exact massless slave-DOF displacements.
fn solve_schur_guyan_from_factors(
    k_inv: &KInvOp,
    s_cols: &[Vec<f64>],
    n_modes_req: usize,
) -> Result<(Vec<f64>, Vec<Vec<f64>>), FemError> {
    let r = s_cols.len();
    if r == 0 {
        return Err(FemError::InvalidInput(
            "Mass matrix has no positive eigenvalues on free DOFs".to_owned(),
        ));
    }
    if n_modes_req > r {
        return Err(FemError::InvalidInput(format!(
            "Mass matrix rank ({r}) is smaller than requested n_modes={n_modes_req} (check rho or added_masses)"
        )));
    }
    let n = s_cols[0].len();

    // Solve K * X_c = S_c (exact Guyan-Schur condensation of all massless DOFs)
    let x_cols: Vec<Vec<f64>> = if n >= 400 && r >= 4 {
        s_cols
            .par_iter()
            .map(|sc| k_inv.apply(sc))
            .collect::<Result<Vec<_>, _>>()?
    } else {
        s_cols
            .iter()
            .map(|sc| k_inv.apply(sc))
            .collect::<Result<Vec<_>, _>>()?
    };

    // Assemble symmetric dynamic flexibility matrix G = S_m^T * K^{-1} * S_m (r x r)
    let mut g_mat = vec![0.0_f64; r * r];
    for a in 0..r {
        for b in a..r {
            let gab = 0.5 * (dot_slice(&s_cols[a], &x_cols[b]) + dot_slice(&s_cols[b], &x_cols[a]));
            if !gab.is_finite() {
                return Err(FemError::SolverFailed(
                    "Condensed dynamic flexibility matrix contains non-finite entry".to_owned(),
                ));
            }
            g_mat[a * r + b] = gab;
            g_mat[b * r + a] = gab;
        }
    }

    let (mu_asc, u_g) = jacobi_symmetric_eigen(&g_mat, r);
    let mu_max = mu_asc.last().copied().unwrap_or(0.0);
    if !mu_max.is_finite() || mu_max <= 0.0 {
        return Err(FemError::SolverFailed(
            "Condensed flexibility matrix has no positive eigenvalues".to_owned(),
        ));
    }

    // Largest mu_k correspond to the lowest natural frequencies lambda_k = 1 / mu_k
    let mut lambdas = Vec::with_capacity(n_modes_req);
    let mut phis = Vec::with_capacity(n_modes_req);
    for k in 0..n_modes_req {
        let col = r - 1 - k;
        let mu = mu_asc[col];
        if !mu.is_finite() || mu <= 1e-15 * mu_max {
            return Err(FemError::SolverFailed(format!(
                "Condensed flexibility eigenvalue #{k} is degenerate or non-positive ({mu:.3e})"
            )));
        }
        lambdas.push(1.0 / mu);
        let mut phi = vec![0.0_f64; n];
        for (c, x_col) in x_cols.iter().enumerate() {
            let coeff = u_g[c * r + col];
            if coeff == 0.0 {
                continue;
            }
            for i in 0..n {
                phi[i] += coeff * x_col[i];
            }
        }
        phis.push(phi);
    }

    Ok((lambdas, phis))
}

/// Result of generalized modal eigenproblem `K_ff * phi = omega^2 * M_ff * phi`.
pub struct ModalCoreOutcome {
    pub eigenvalues: Vec<f64>,
    pub omega_rad_s: Vec<f64>,
    pub freqs_hz: Vec<f64>,
    pub periods_s: Vec<f64>,
    /// Free-DOF mode shapes normalized to unit max amplitude (`max_i |phi_i| = 1.0`).
    pub free_modes: Vec<Vec<f64>>,
    pub max_eigen_residual: f64,
    pub iterations: usize,
    pub solver_used: &'static str,
}

enum KInvOp {
    Cholesky(SkylineCholesky),
    Pcg { k: CsrMatrix, tol: f64, max_iters: usize },
}

impl KInvOp {
    fn apply(&self, rhs: &[f64]) -> Result<Vec<f64>, FemError> {
        match self {
            Self::Cholesky(chol) => Ok(chol.solve(rhs)),
            Self::Pcg { k, tol, max_iters } => {
                let (sol, _, _) = solve_pcg(k, rhs, 1.15, *tol, *max_iters)?;
                Ok(sol)
            }
        }
    }
}

/// Deterministic xorshift64 PRNG for reproducible subspace starting vectors.
struct XorShift64(u64);

impl XorShift64 {
    fn next_f64(&mut self) -> f64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        // Map to [-1.0, 1.0]
        ((x >> 11) as f64) * (2.0 / ((1u64 << 53) as f64)) - 1.0
    }
}

/// Solve `K_ff * phi = omega^2 * M_ff * phi` for the `n_modes` lowest natural modes.
pub fn solve_generalized_modal(
    k_ff: &CsrMatrix,
    m_ff: &CsrMatrix,
    n_modes_req: usize,
    max_pcg_iters: usize,
) -> Result<ModalCoreOutcome, FemError> {
    let n = k_ff.n;
    if n == 0 {
        return Err(FemError::InvalidInput(
            "Modal analysis has no free DOFs".to_owned(),
        ));
    }
    let m_max_diag = m_ff.diag.iter().copied().fold(0.0_f64, f64::max);
    if !m_max_diag.is_finite() || m_max_diag <= 1e-30 {
        return Err(FemError::InvalidInput(
            "Mass matrix on free DOFs is zero (provide positive rho or added_masses)".to_owned(),
        ));
    }

    if n_modes_req == 0 {
        return Err(FemError::InvalidInput(
            "Requested n_modes must be at least 1".to_owned(),
        ));
    }
    if n_modes_req > n {
        return Err(FemError::InvalidInput(format!(
            "Requested n_modes={n_modes_req} exceeds number of free DOFs ({n})"
        )));
    }
    let n_modes = n_modes_req;

    // Small systems (n <= 48): exact Guyan-Schur condensation G = S_m^T K^{-1} S_m + Jacobi.
    if n <= 48 {
        let chol = SkylineCholesky::factorize(k_ff)?;
        let m_dense = m_ff.to_dense();
        let (m_eigs, v_m) = jacobi_symmetric_eigen(&m_dense, n);
        let max_m = m_eigs.iter().copied().fold(0.0_f64, f64::max);
        if !max_m.is_finite() || max_m <= 1e-30 {
            return Err(FemError::InvalidInput(
                "Mass matrix on free DOFs is zero or non-positive (check rho or added_masses)".to_owned(),
            ));
        }
        let active_cols: Vec<usize> = (0..n)
            .filter(|&j| m_eigs[j] > 1e-13 * max_m)
            .collect();
        let mut s_cols = Vec::with_capacity(active_cols.len());
        for &orig in &active_cols {
            let sqrt_m = m_eigs[orig].sqrt();
            let col: Vec<f64> = (0..n).map(|row| v_m[row * n + orig] * sqrt_m).collect();
            s_cols.push(col);
        }
        let k_inv = KInvOp::Cholesky(chol);
        let (lambdas, phis) = solve_schur_guyan_from_factors(&k_inv, &s_cols, n_modes)?;
        return finalize_modal_output(
            k_ff,
            m_ff,
            &lambdas,
            &phis,
            1,
            "dense_jacobi",
        );
    }

    // Factorize K_ff via RCM Skyline Cholesky when profile fits comfortably in memory.
    let (perm, inv_perm) = rcm_ordering(k_ff);
    let (col_start, total_nnz, max_bw) = skyline_profile_stats(k_ff, &perm, &inv_perm);
    let (k_inv, solver_used) = if total_nnz <= 12_000_000 && max_bw <= 1_800 {
        let chol = SkylineCholesky::factorize_with_profile(k_ff, perm, inv_perm, col_start, total_nnz)?;
        (KInvOp::Cholesky(chol), "subspace_cholesky")
    } else {
        (
            KInvOp::Pcg {
                k: k_ff.clone(),
                tol: 1e-11,
                max_iters: max_pcg_iters,
            },
            "subspace_ssor_pcg",
        )
    };

    // Semi-definite sparse mass matrix with low active DOF count (e.g. rho == 0 + concentrated masses
    // on a large mesh): exact Guyan-Schur condensation gives machine-precision frequencies and exact rank check.
    let nz_mass_dofs: Vec<usize> = (0..n)
        .filter(|&i| m_ff.diag[i] > 1e-13 * m_max_diag)
        .collect();
    if !nz_mass_dofs.is_empty() && nz_mass_dofs.len() <= 48 && nz_mass_dofs.len() < n {
        let m_dim = nz_mass_dofs.len();
        let mut dof_to_sub = vec![usize::MAX; n];
        for (sub_i, &dof) in nz_mass_dofs.iter().enumerate() {
            dof_to_sub[dof] = sub_i;
        }
        let mut m_sub = vec![0.0_f64; m_dim * m_dim];
        for (sub_r, &r_dof) in nz_mass_dofs.iter().enumerate() {
            for idx in m_ff.row_ptr[r_dof]..m_ff.row_ptr[r_dof + 1] {
                let c_dof = m_ff.col_idx[idx];
                let sub_c = dof_to_sub[c_dof];
                if sub_c != usize::MAX {
                    m_sub[sub_r * m_dim + sub_c] = m_ff.values[idx];
                }
            }
        }
        let (m_eigs, v_m) = jacobi_symmetric_eigen(&m_sub, m_dim);
        let max_m = m_eigs.iter().copied().fold(0.0_f64, f64::max);
        if !max_m.is_finite() || max_m <= 1e-30 {
            return Err(FemError::InvalidInput(
                "Mass matrix on free DOFs is zero or non-positive (check rho or added_masses)".to_owned(),
            ));
        }
        let active_cols: Vec<usize> = (0..m_dim)
            .filter(|&j| m_eigs[j] > 1e-13 * max_m)
            .collect();
        let mut s_cols = Vec::with_capacity(active_cols.len());
        for &orig in &active_cols {
            let sqrt_m = m_eigs[orig].sqrt();
            let mut full_col = vec![0.0_f64; n];
            for (sub_r, &dof) in nz_mass_dofs.iter().enumerate() {
                full_col[dof] = v_m[sub_r * m_dim + orig] * sqrt_m;
            }
            s_cols.push(full_col);
        }
        let (lambdas, phis) = solve_schur_guyan_from_factors(&k_inv, &s_cols, n_modes)?;
        return finalize_modal_output(
            k_ff,
            m_ff,
            &lambdas,
            &phis,
            1,
            "sparse_schur_jacobi",
        );
    }

    // Subspace dimension q: wide enough to resolve clustered/repeated eigenvalues rapidly.
    let q = n.min((2 * n_modes).max(n_modes + 8).min(n_modes + 20));

    // Build initial subspace X (q vectors of length n) using Bathe's strategy:
    // 1) uniform vector (1, 1, ..., 1)
    // 2) unit impulses at DOFs with largest M_ii / K_ii
    // 3) deterministic pseudo-random vectors
    let mut ratios: Vec<(f64, usize)> = (0..n)
        .map(|i| {
            let kii = k_ff.diag[i].max(1e-30);
            let mii = m_ff.diag[i].max(0.0);
            (mii / kii, i)
        })
        .collect();
    ratios.sort_by(|a, b| b.0.total_cmp(&a.0));

    let mut x_basis: Vec<Vec<f64>> = Vec::with_capacity(q);
    // Vector 0: constant vector
    x_basis.push(vec![1.0_f64; n]);

    let n_peak = (q - 1).min(ratios.len()).min(n_modes + 4);
    for &(_, dof_idx) in ratios.iter().take(n_peak) {
        let mut v = vec![0.0_f64; n];
        v[dof_idx] = 1.0;
        x_basis.push(v);
    }

    let mut rng = XorShift64(0x9E37_79B9_7F4A_7C15);
    while x_basis.len() < q {
        let v: Vec<f64> = (0..n).map(|_| rng.next_f64()).collect();
        x_basis.push(v);
    }

    // M-orthonormalize initial basis (two-pass Modified Gram-Schmidt).
    orthonormalize_m(m_ff, &mut x_basis, &mut rng);

    let max_subspace_iters = 60usize;
    let mut prev_lambdas = vec![0.0_f64; n_modes];
    let mut cur_lambdas = vec![0.0_f64; n_modes];
    let mut iters_done = 0usize;

    for iter in 1..=max_subspace_iters {
        iters_done = iter;

        // Y_j = M * X_j
        let y_vecs: Vec<Vec<f64>> = x_basis.iter().map(|xj| m_ff.mul_vec(xj)).collect();

        // X_bar_j = K^{-1} * Y_j (parallel across subspace vectors for medium/large meshes)
        let mut x_bar: Vec<Vec<f64>> = if n >= 400 && x_basis.len() >= 4 {
            y_vecs
                .par_iter()
                .map(|yj| k_inv.apply(yj))
                .collect::<Result<Vec<_>, _>>()?
        } else {
            y_vecs
                .iter()
                .map(|yj| k_inv.apply(yj))
                .collect::<Result<Vec<_>, _>>()?
        };

        // M-orthonormalize X_bar -> Q so Q^T M Q = I (avoids (lambda_q / lambda_1)^2 squaring).
        // Stop immediately when M is positive semi-definite (rank(M) < q, e.g. rho=0 + concentrated masses)
        // and random vectors no longer expand the M-orthonormal subspace.
        orthonormalize_m(m_ff, &mut x_bar, &mut rng);
        let mut fill_attempts = 0usize;
        while x_bar.len() < q && fill_attempts < 8 {
            let prev_len = x_bar.len();
            let v: Vec<f64> = (0..n).map(|_| rng.next_f64()).collect();
            x_bar.push(v);
            orthonormalize_m(m_ff, &mut x_bar, &mut rng);
            if x_bar.len() <= prev_len {
                fill_attempts += 1;
                if fill_attempts >= 2 {
                    break;
                }
            }
        }
        let cur_q = x_bar.len();
        if cur_q < n_modes {
            return Err(FemError::InvalidInput(format!(
                "Mass matrix rank ({cur_q}) is smaller than requested n_modes={n_modes} (check rho or added_masses)"
            )));
        }

        // Standard Rayleigh-Ritz projection on M-orthonormal basis Q:
        // K_r = Q^T * (K * Q), with M_r = Q^T * M * Q = I
        let kx_vecs: Vec<Vec<f64>> = x_bar.iter().map(|q_vec| k_ff.mul_vec(q_vec)).collect();
        let mut k_r = vec![0.0_f64; cur_q * cur_q];
        for a in 0..cur_q {
            for b in a..cur_q {
                let kab = 0.5 * (dot_slice(&x_bar[a], &kx_vecs[b]) + dot_slice(&x_bar[b], &kx_vecs[a]));
                k_r[a * cur_q + b] = kab;
                k_r[b * cur_q + a] = kab;
            }
        }

        let (lambdas_r, u_r) = jacobi_symmetric_eigen(&k_r, cur_q);

        // Update Ritz vectors X_next = Q * U_r (automatically M-orthonormal)
        let mut next_basis: Vec<Vec<f64>> = Vec::with_capacity(cur_q);
        for mode in 0..cur_q {
            let mut vec_new = vec![0.0_f64; n];
            for (j, xb) in x_bar.iter().enumerate() {
                let coeff = u_r[j * cur_q + mode];
                if coeff == 0.0 {
                    continue;
                }
                for i in 0..n {
                    vec_new[i] += coeff * xb[i];
                }
            }
            next_basis.push(vec_new);
        }
        cur_lambdas.copy_from_slice(&lambdas_r[..n_modes]);

        let converged = if iter >= 2 {
            let mut max_rel_change = 0.0_f64;
            for i in 0..n_modes {
                let denom = cur_lambdas[i].abs().max(1e-12);
                let rel = (cur_lambdas[i] - prev_lambdas[i]).abs() / denom;
                if rel > max_rel_change {
                    max_rel_change = rel;
                }
            }
            max_rel_change <= 1e-10
                && compute_max_eigen_residual(k_ff, m_ff, &cur_lambdas, &next_basis[..n_modes]) <= 1e-6
        } else {
            false
        };

        x_basis = next_basis;
        if converged {
            break;
        }
        prev_lambdas.copy_from_slice(&cur_lambdas);
    }

    finalize_modal_output(
        k_ff,
        m_ff,
        &cur_lambdas,
        &x_basis[..n_modes],
        iters_done,
        solver_used,
    )
}

fn orthonormalize_m(m_ff: &CsrMatrix, basis: &mut Vec<Vec<f64>>, rng: &mut XorShift64) {
    let n = m_ff.n;
    let mut kept: Vec<Vec<f64>> = Vec::with_capacity(basis.len());
    let mut m_kept: Vec<Vec<f64>> = Vec::with_capacity(basis.len());

    for mut v in basis.drain(..) {
        let mut success = false;
        for attempt in 0..3 {
            if attempt > 0 {
                v = (0..n).map(|_| rng.next_f64()).collect();
            }
            // Two passes of Modified Gram-Schmidt in the M-inner product
            for _pass in 0..2 {
                for j in 0..kept.len() {
                    let proj = dot_slice(&v, &m_kept[j]);
                    let kj = &kept[j];
                    for i in 0..n {
                        v[i] -= proj * kj[i];
                    }
                }
            }
            let mv = m_ff.mul_vec(&v);
            let m_norm_sq = dot_slice(&v, &mv);
            if m_norm_sq.is_finite() && m_norm_sq > 1e-28 {
                let inv_norm = 1.0 / m_norm_sq.sqrt();
                for val in &mut v {
                    *val *= inv_norm;
                }
                let mv_scaled: Vec<f64> = mv.into_iter().map(|val| val * inv_norm).collect();
                kept.push(v);
                m_kept.push(mv_scaled);
                success = true;
                break;
            }
        }
        if !success {
            // Skip degenerate direction
            continue;
        }
    }
    *basis = kept;
}

fn compute_max_eigen_residual(
    k_ff: &CsrMatrix,
    m_ff: &CsrMatrix,
    lambdas: &[f64],
    modes: &[Vec<f64>],
) -> f64 {
    let mut max_res = 0.0_f64;
    for (lam, phi) in lambdas.iter().zip(modes.iter()) {
        if !lam.is_finite() {
            return f64::NAN;
        }
        let k_phi = k_ff.mul_vec(phi);
        let m_phi = m_ff.mul_vec(phi);
        let k_norm = norm2(&k_phi);
        if !k_norm.is_finite() {
            return f64::NAN;
        }
        let denom = k_norm.max(1e-30);
        let diff: Vec<f64> = (0..phi.len()).map(|i| k_phi[i] - (*lam) * m_phi[i]).collect();
        let diff_norm = norm2(&diff);
        if !diff_norm.is_finite() {
            return f64::NAN;
        }
        let rel = diff_norm / denom;
        if rel > max_res {
            max_res = rel;
        }
    }
    max_res
}

fn finalize_modal_output(
    k_ff: &CsrMatrix,
    m_ff: &CsrMatrix,
    lambdas: &[f64],
    raw_modes: &[Vec<f64>],
    iterations: usize,
    solver_used: &'static str,
) -> Result<ModalCoreOutcome, FemError> {
    let count = lambdas.len();
    let max_eigen_residual = compute_max_eigen_residual(k_ff, m_ff, lambdas, raw_modes);
    if !max_eigen_residual.is_finite() || max_eigen_residual > 1e-6 {
        return Err(FemError::SolverFailed(format!(
            "Modal solver eigenresidual too large or non-finite: max_eigen_residual={max_eigen_residual:.3e} (limit 1e-6)"
        )));
    }

    let mut eigenvalues = Vec::with_capacity(count);
    let mut omega_rad_s = Vec::with_capacity(count);
    let mut freqs_hz = Vec::with_capacity(count);
    let mut periods_s = Vec::with_capacity(count);
    let mut free_modes = Vec::with_capacity(count);

    for (lam_raw, phi) in lambdas.iter().zip(raw_modes.iter()) {
        if !lam_raw.is_finite() {
            return Err(FemError::SolverFailed(
                "Modal solver produced non-finite eigenvalue".to_owned(),
            ));
        }
        if !phi.iter().all(|v| v.is_finite()) {
            return Err(FemError::SolverFailed(
                "Modal solver produced non-finite eigenvector component".to_owned(),
            ));
        }
        let lam = lam_raw.max(0.0);
        let omega = lam.sqrt();
        let freq = omega / TAU;
        if !omega.is_finite() || !freq.is_finite() {
            return Err(FemError::SolverFailed(
                "Modal solver produced non-finite frequency".to_owned(),
            ));
        }
        let period = if freq > 1e-12 { 1.0 / freq } else { f64::INFINITY };

        // Normalize mode shape to max |amplitude| = 1.0 (consistent with OpenMath conventions)
        let max_amp = phi.iter().fold(0.0_f64, |acc, &v| acc.max(v.abs()));
        let norm_phi: Vec<f64> = if max_amp > 1e-15 {
            phi.iter().map(|&v| v / max_amp).collect()
        } else {
            phi.clone()
        };
        if !norm_phi.iter().all(|v| v.is_finite()) {
            return Err(FemError::SolverFailed(
                "Modal solver normalized mode shape is non-finite".to_owned(),
            ));
        }

        eigenvalues.push(lam);
        omega_rad_s.push(omega);
        freqs_hz.push(freq);
        periods_s.push(period);
        free_modes.push(norm_phi);
    }

    Ok(ModalCoreOutcome {
        eigenvalues,
        omega_rad_s,
        freqs_hz,
        periods_s,
        free_modes,
        max_eigen_residual,
        iterations,
        solver_used,
    })
}
